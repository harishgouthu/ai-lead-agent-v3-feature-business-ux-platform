from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.intent import classify_intent
from app.agents.lead_fsm import LeadFSM
from app.agents.prompts import LEAD_QUESTIONS
from app.agents.tools import search_knowledge
from app.db.models import ChatMessage, ChatSession, Client, Lead, MessageRole
from app.services.llm import complete
from app.services.notifications import notify_new_lead
from app.utils.chunking import sliding_window


async def get_or_create_session(db: AsyncSession, client_id: str, external_id: str, channel: str) -> ChatSession:
    result = await db.execute(
        select(ChatSession).where(ChatSession.client_id == client_id, ChatSession.external_id == external_id)
    )
    session = result.scalar_one_or_none()
    if session is None:
        session = ChatSession(client_id=client_id, external_id=external_id, channel=channel)
        db.add(session)
        await db.flush()
    return session


async def process_chat(db: AsyncSession, client_id: str, external_id: str, channel: str, message: str) -> str:
    client = (
        await db.execute(select(Client).where(Client.id == client_id, Client.is_active.is_(True)))
    ).scalar_one_or_none()
    if client is None:
        return 'Client not found'
    session = await get_or_create_session(db, client_id, external_id, channel)
    db.add(ChatMessage(session_id=session.id, role=MessageRole.user, content=message))

    fsm = LeadFSM(state=session.lead_fsm_state, data=session.context_data or {})
    intent = await classify_intent(message)
    if fsm.state != 'COMPLETE' and (intent == 'LEAD' or fsm.state != 'IDLE'):
        state, marker = fsm.transition(message)
        session.lead_fsm_state = state
        session.context_data = fsm.data
        if marker == 'complete':
            lead = Lead(
                client_id=client_id,
                session_id=session.id,
                name=fsm.data.get('name', ''),
                phone=fsm.data.get('phone', ''),
                requirement=fsm.data.get('requirement', ''),
                source=channel,
            )
            db.add(lead)
            await notify_new_lead(client_id, fsm.data)
            reply = 'Thanks! Our team will contact you shortly.'
        else:
            reply = LEAD_QUESTIONS.get(state, 'Please continue.')
    else:
        context_chunks = await search_knowledge(message, client_id=client_id, top_k=5)
        if not context_chunks:
            reply = client.fallback_message
        else:
            context = '\n'.join(sliding_window(context_chunks, 5))
            reply = await complete(f'Context: {context}\nQuestion: {message}', client.fallback_message)

    db.add(ChatMessage(session_id=session.id, role=MessageRole.assistant, content=reply))
    await db.commit()
    return reply
