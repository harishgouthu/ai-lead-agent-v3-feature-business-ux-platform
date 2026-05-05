import hashlib
from typing import TypedDict, Any
from langgraph.graph import StateGraph

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.models import ChatSession, LeadFSMState, LeadFlowEvent, Lead
from app.services.llm import complete, extract_signals_llm
from app.services.retriever import retrieve_with_trace
import json
from app.core.redis_pool import get_redis_pool

import re
from datetime import datetime
import asyncio
import logging
from functools import wraps

logger = logging.getLogger("chat_flow")

import re

def extract_phone(text: str) -> str | None:
    if not text:
        return None

    # =========================
    # CLEAN NON-DIGITS
    # =========================
    digits = re.sub(r"[^\d]", "", text)

    # =========================
    # HANDLE COUNTRY CODE
    # =========================
    if len(digits) > 10:
        digits = digits[-10:]  # take last 10 digits

    # =========================
    # VALIDATE
    # =========================
    if len(digits) == 10 and digits[0] in {"6", "7", "8", "9"}:
        return digits

    return None



def extract_name(text: str) -> str | None:
    text = text.strip()

    # =========================
    # PATTERN 1: "my name is X"
    # =========================
    match = re.search(r"(my name is|i am|this is)\s+([a-zA-Z ]{2,50})", text, re.IGNORECASE)
    if match:
        name = match.group(2).strip()
        return name.title()

    # =========================
    # PATTERN 2: single short input (likely name)
    # =========================
    words = text.split()
    if 1 <= len(words) <= 3:
        cleaned = " ".join(words)
        return cleaned.title()

    return None




def with_timeout(seconds: float):
    def deco(fn):
        @wraps(fn)
        async def wrapper(*args, **kwargs):
            return await asyncio.wait_for(fn(*args, **kwargs), timeout=seconds)
        return wrapper
    return deco


def with_retries(retries: int = 2, backoff: float = 0.3):
    def deco(fn):
        @wraps(fn)
        async def wrapper(*args, **kwargs):
            last_err = None
            for i in range(retries + 1):
                try:
                    return await fn(*args, **kwargs)
                except Exception as e:
                    last_err = e
                    if i < retries:
                        await asyncio.sleep(backoff * (i + 1))
            raise last_err
        return wrapper
    return deco


def safe_node(default_response: str):
    """Never let a node crash the graph."""
    def deco(fn):
        @wraps(fn)
        async def wrapper(state):
            try:
                return await fn(state)
            except Exception as e:
                logger.exception("Node failed: %s", fn.__name__)
                state["response"] = default_response
                return state
        return wrapper
    return deco


# =========================
# 🔥 SHARED STATE
# =========================
class ChatState(TypedDict):
    message: str
    client_id: str
    session_id: str

    db: AsyncSession  # 🔥 IMPORTANT

    # FROM DB
    fsm_state: LeadFSMState
    context_data: dict[str, Any]

    # COMPUTED
    intent: str
    lead_score: float
    language: str

    # RAG
    retrieved_chunks: list[Any]

    # OUTPUT
    response: str


# =========================
# 🟢 NODE 1: LOAD SESSION
# =========================
async def load_session_node(state: ChatState) -> ChatState:
    db = state["db"]

    result = await db.execute(
        select(ChatSession).where(ChatSession.id == state["session_id"])
    )
    session = result.scalar_one_or_none()
    if not session:
        state["fsm_state"] = LeadFSMState.idle
        state["context_data"] = {}
        return state

    state["fsm_state"] = session.lead_fsm_state
    state["context_data"] = session.context_data or {}

    return state


# =========================
# 🟢 ROUTER: FSM FIRST
# =========================
def fsm_router(state: ChatState) -> str:
    if state["fsm_state"] != LeadFSMState.idle:
        return "lead_flow"
    return "signal"


# =========================
# 🟢 NODE 2: SIGNAL (TEMP)
# =========================
def log_step(state: ChatState, step: str, extra: dict | None = None):
    payload = {
        "session_id": state.get("session_id"),
        "client_id": state.get("client_id"),
        "step": step,
        "fsm": str(state.get("fsm_state")),
        "intent": state.get("intent"),
        "lead_score": state.get("lead_score"),
    }
    if extra:
        payload.update(extra)
    logger.info("flow_step", extra=payload)


def _key(client_id: str, text: str) -> str:
    normalized = text.strip().lower()
    return f"signal:v1:{client_id}:{hashlib.md5(normalized.encode()).hexdigest()}"


@safe_node("Sorry, I couldn't understand that.")
@with_timeout(3.0)
async def signal_node(state: ChatState) -> ChatState:
    log_step(state, "signal:start")

    message = state.get("message", "")
    client_id = state.get("client_id", "")

    k = _key(client_id, message)

    result = {}
    redis = None

    # =========================
    # REDIS CACHE GET (SAFE)
    # =========================
    try:
        redis = await get_redis_pool()
        cached = await redis.get(k)
    except Exception:
        logger.exception("Redis get failed")
        cached = None

    # =========================
    # CACHE HIT
    # =========================
    if cached:
        try:
            result = json.loads(cached.decode())
        except Exception:
            logger.exception("Cache decode failed")
            result = {}

    else:
        # =========================
        # LLM SIGNAL EXTRACTION
        # =========================
        try:
            result = await extract_signals_llm(message)

            if isinstance(result, dict) and redis:
                try:
                    await redis.set(k, json.dumps(result), ex=300)
                except Exception:
                    logger.exception("Redis set failed")

        except Exception:
            logger.exception("Signal extraction failed")
            result = {}

    # =========================
    # SAFE DEFAULTS
    # =========================
    intent = result.get("intent") or "general"

    lead_score = float(result.get("lead_score") or 0.0)
    lead_score = max(0.0, min(lead_score, 1.0))  # 🔥 clamp

    language = result.get("language") or "en"
    entities = result.get("entities") or {}

    # =========================
    # SAFE CONTEXT UPDATE
    # =========================
    context = state.get("context_data") or {}
    context["entities"] = entities

    state["intent"] = intent
    state["lead_score"] = lead_score
    state["language"] = language
    state["context_data"] = context

    log_step(state, "signal:end", {"lead_score": lead_score})

    return state

def decision_node(state: ChatState) -> str:
    lead_score = state["lead_score"]

    if lead_score > 0.6:
        return "lead_flow"

    if 0.3 < lead_score <= 0.6:
        return "lead_flow"  # soft capture (ask follow-up)

    return "retrieval"


async def lead_node(state: ChatState) -> ChatState:
    db = state["db"]
    message = state["message"].strip()
    fsm_state = state["fsm_state"]
    context = state.get("context_data") or {}

    lead_data = context.get("lead_data", {})

    new_state = fsm_state
    response = ""

    # -------------------------
    # 🔧 Helpers
    # -------------------------
    def is_valid_phone(p: str) -> bool:
        return p.isdigit() and len(p) == 10 and p[0] in {"6", "7", "8", "9"}

    def clean_name(n: str) -> str:
        return n.strip()[:60]

    # =========================
    # STATE: IDLE → START FLOW
    # =========================
    if fsm_state == LeadFSMState.idle:
        new_state = LeadFSMState.collecting
        response = "Can I get your name?"

    # =========================
    # STATE: COLLECTING
    # =========================
    elif fsm_state == LeadFSMState.collecting:

        # name
        if "name" not in lead_data:
            name = extract_name(message)
            if name:
                lead_data["name"] = clean_name(name)
                response = "Please share your phone number"
            else:
                response = "May I know your name?"

        # phone
        elif "phone" not in lead_data:
            phone = extract_phone(message)
            if phone and is_valid_phone(phone):
                lead_data["phone"] = phone
                response = "What are you looking for?"
            else:
                response = "Please enter a valid 10-digit phone number"

        # requirement
        elif "requirement" not in lead_data:
            lead_data["requirement"] = message
            new_state = LeadFSMState.confirming

            response = (
                f"Please confirm:\n"
                f"Name: {lead_data['name']}\n"
                f"Phone: {lead_data['phone']}\n"
                f"Requirement: {lead_data['requirement']}\n\n"
                f"Reply YES to confirm"
            )

    # =========================
    # STATE: CONFIRMING
    # =========================
    elif fsm_state == LeadFSMState.confirming:
        if message.lower() in {"yes", "y", "confirm"}:
            try:
                lead = Lead(
                    client_id=state["client_id"],
                    session_id=state["session_id"],
                    name=lead_data.get("name"),
                    phone=lead_data.get("phone"),
                    requirement=lead_data.get("requirement"),
                )
                db.add(lead)

                new_state = LeadFSMState.captured
                response = "Thank you! Our team will contact you soon."

            except Exception:
                logger.exception("Lead creation failed")
                response = "Sorry, we couldn't save your details. Please try again."
                return state

        else:
            new_state = LeadFSMState.collecting
            response = "Let's update your details. Please tell again."

    # =========================
    # SAVE SESSION STATE
    # =========================
    context["lead_data"] = lead_data

    result = await db.execute(
        select(ChatSession).where(ChatSession.id == state["session_id"])
    )
    session = result.scalar_one_or_none()

    if not session:
        logger.warning("Session not found for FSM update")
        state["fsm_state"] = LeadFSMState.idle
        state["context_data"] = {}
        state["response"] = "Session expired. Please start again."
        return state

    session.lead_fsm_state = new_state
    session.context_data = context

    # =========================
    # LOG EVENT
    # =========================
    try:
        event = LeadFlowEvent(
            session_id=state["session_id"],
            client_id=state["client_id"],
            event_type="fsm_transition",
            from_state=fsm_state.value,
            to_state=new_state.value,
            message_snapshot=message,
        )
        db.add(event)
    except Exception:
        logger.exception("Failed to log FSM event")

    # =========================
    # COMMIT (SAFE)
    # =========================
    try:
        await db.commit()
    except Exception:
        await db.rollback()  # 🔥 critical
        logger.exception("DB commit failed")

        state["response"] = "Sorry, something went wrong. Please try again."
        return state

    # =========================
    # FINAL STATE UPDATE
    # =========================
    state["fsm_state"] = new_state
    state["context_data"] = context
    state["response"] = response

    return state




@safe_node("Sorry, something went wrong. Please try again.")
@with_timeout(5.0)
async def response_node(state: ChatState) -> ChatState:
    response = state.get("response")

    # =========================
    # CASE 1: Already has response
    # =========================
    if response and response.strip():
        return state

    message = (state.get("message") or "").strip()
    language = state.get("language") or "en"
    fsm_state = state.get("fsm_state")
    chunks = state.get("retrieved_chunks") or []

    # =========================
    # LIMIT CONTEXT (IMPORTANT)
    # =========================
    safe_chunks = []
    for c in chunks[:5]:
        if isinstance(c, dict):
            safe_chunks.append(c.get("text", ""))
        else:
            safe_chunks.append(str(c))

    context_text = "\n\n".join(safe_chunks)
    context_text = context_text[:2000]  # 🔥 prevent large prompt

    # =========================
    # CORRECT FSM CHECK
    # =========================
    is_fsm_active = fsm_state != LeadFSMState.idle

    # =========================
    # BUILD PROMPT (DYNAMIC)
    # =========================
    prompt = f"""
You are a helpful AI assistant.

User message:
{message}

Detected language: {language}

Context:
{context_text}

System state:
- FSM active: {is_fsm_active}

Instructions:
- Respond naturally and helpfully
- If user intent is unclear → ask a clarification question
- If context exists → guide based on it
- If FSM is active → gently continue the flow
- Keep it short and conversational
- STRICTLY respond in the SAME language as the user
"""

    # =========================
    # LLM CALL (SAFE)
    # =========================
    try:
        answer = await complete(prompt)

        if not answer or not answer.strip():
            answer = "Could you please clarify your requirement?"

        state["response"] = answer.strip()
        return state

    except Exception:
        logger.exception("Response generation failed")

        # 🔥 FINAL SAFE FALLBACK
        state["response"] = "Sorry, I couldn’t process that. Please try again."
        return state

def build_graph():
    builder = StateGraph(ChatState)

    # existing nodes
    builder.add_node("load_session", load_session_node)
    builder.add_node("signal", signal_node)
    builder.add_node("lead_flow", lead_node)

    # 🔥 new / updated
    builder.add_node("retrieval", retrieval_node)
    builder.add_node("llm", llm_node)
    builder.add_node("response", response_node)

    builder.set_entry_point("load_session")

    # FSM-first routing
    builder.add_conditional_edges(
        "load_session",
        fsm_router,
        {
            "lead_flow": "lead_flow",
            "signal": "signal",
        },
    )

    # decision after signals
    builder.add_conditional_edges(
        "signal",
        decision_node,
        {
            "lead_flow": "lead_flow",
            "retrieval": "retrieval",
        },
    )

    # 🔥 flow to LLM
    builder.add_edge("retrieval", "llm")
    builder.add_edge("lead_flow", "response")  # FSM already sets response

    # 🔥 final
    builder.add_edge("llm", "response")
    builder.set_finish_point("response")

    return builder.compile()

def build_prompt(message: str, chunks: list, language: str) -> str:
    context_text = "\n\n".join(
        [c.get("text", "") if isinstance(c, dict) else str(c) for c in chunks[:6]]
    )

    return f"""
You are a helpful sales + support assistant.

Rules:
- Answer using the provided context when relevant
- If user shows buying intent, guide toward next step (but do NOT force)
- Be concise and natural
- Respond in the SAME language as the user: {language}

User:
{message}

Context:
{context_text}

Answer:
"""



@safe_node("Sorry, I couldn't generate a response right now.")
@with_retries(retries=1)
@with_timeout(6.0)
async def llm_node(state: ChatState) -> ChatState:
    log_step(state, "llm:start")

    prompt = build_prompt(
        state["message"],
        state.get("retrieved_chunks", []),
        state.get("language", "en"),
    )

    answer = await complete(prompt)

    # basic guard
    if not answer or len(answer.strip()) == 0:
        answer = "Could you please rephrase your question?"

    state["response"] = answer
    log_step(state, "llm:end")
    return state





@safe_node("Sorry, I couldn't fetch information right now.")
@with_retries(retries=2)
@with_timeout(4.0)
async def retrieval_node(state: ChatState) -> ChatState:
    log_step(state, "retrieval:start")

    db = state["db"]
    result = await retrieve_with_trace(
        db=db,
        client_id=state["client_id"],
        query=state["message"],
    )

    chunks = getattr(result, "chunks", []) if result else []
    state["retrieved_chunks"] = chunks

    log_step(state, "retrieval:end", {"chunks": len(chunks)})
    return state