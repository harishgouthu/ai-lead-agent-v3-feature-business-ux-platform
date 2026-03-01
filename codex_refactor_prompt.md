# CODEX PROMPT — Full Production Refactor
# Paste this entire prompt into Codex / ChatGPT o1 / GPT-4o
# ─────────────────────────────────────────────────────────────

---

## CONTEXT — What this project is

This is a **multi-tenant SaaS platform** where businesses (called "clients") get an
AI chatbot embedded on their website or WhatsApp. The bot:
1. Answers customer questions using RAG (documents → chunks → FAISS vector search → LLM response)
2. Detects buying intent and captures leads via an FSM (finite-state machine)
3. Notifies the sales team when a lead is captured

Stack: **FastAPI + SQLAlchemy 2.x (async) + PostgreSQL + FAISS + Alembic**

---

## WHAT JUST CHANGED — New models.py is now live

The `models.py` file has been **completely replaced** with a new production-grade version.
The existing API code was written against the OLD models. You must refactor every router,
service, schema, and dependency to work with the NEW models.

### New tables that did NOT exist before (need new routers + services):
| New Table | Purpose |
|---|---|
| `document_chunks` | Stores text chunks with `content_type`, `chunk_hash`, `embedding_id` — replaces raw FAISS metadata |
| `ingestion_jobs` | Async pipeline tracker (queued→chunking→embedding→indexing→done) with retries |
| `retrieval_traces` | Logs every FAISS search: query, intent, filters applied, chunk_ids returned, latency_ms |
| `intent_decision_logs` | Logs every intent classifier call: intent, confidence, runner_up, fsm before/after |
| `lead_flow_events` | Append-only FSM event log — replaces implicit ChatSession.lead_fsm_state mutations |
| `notification_deliveries` | Tracks every outbound email/webhook/WhatsApp notification with retry state |

### Existing tables that changed (existing routers need updates):
| Table | What Changed | Impact |
|---|---|---|
| `chat_sessions.lead_fsm_state` | Was raw `String` → now `LeadFSMState` enum (`IDLE/COLLECTING/CONFIRMING/CAPTURED`) | All FSM reads/writes must use the enum |
| `chat_sessions.last_active_at` | Now has `onupdate=utcnow` — auto-updates on flush | Remove any manual last_active_at updates |
| `clients.required_lead_fields` | Was `dict` (`{}`) → now `list[str]` (`[]`) | All Pydantic schemas and service logic must treat this as `list[str]` |
| `analytics` | Added `updated_at`, `avg_retrieval_ms`, `intent_breakdowns` columns | Response schemas and upsert logic need updating |
| `leads.session_id` FK | Now `ON DELETE SET NULL` | Remove any manual nullification before session delete |
| `leads.updated_at` | Now indexed | No code change needed |
| `chat_messages.id` | Now `BigInteger` (was `Integer`) | Check all FK references and Pydantic `int` types |
| `users` | Added partial unique index for admin emails | Handle new `409 Conflict` on duplicate admin email |
| `document.chunks` + `document.ingestion_jobs` | New back-reference relationships added | Use these relationships in document service |

### New enums (use these everywhere, no raw strings):
`IngestionStatus`, `ContentTypeEnum`, `LeadFSMState`, `NotificationChannel`, `NotificationStatus`

---

## EXISTING APIs TO REFACTOR

These are the routes already built. Refactor ALL of them to production grade:

### 00 - Health
- `GET /health`
- `GET /ready`  
  → Add DB connectivity check and FAISS index check to `/ready`

### 01 - Auth (`/api/v1/auth/`)
- `POST /login` → returns `access_token` + `refresh_token`
- `POST /register` → admin creates owner+tenant OR owner creates viewer
- `POST /refresh` → rotates refresh token
- `GET /me` → returns current user info
- `PATCH /{user_id}/deactivate` → soft-deactivate user  
  → Handle new `409 Conflict` when admin registers duplicate email (partial unique index now enforced at DB level)  
  → `required_lead_fields` in registration response must be `list[str]`

### 02 - Clients (`/api/v1/clients/`)
- `GET /` → list all clients (admin only)  
  → Response schema: `required_lead_fields` must be `list[str]`, not `dict`

### 03 - Chat (`/api/v1/chat/`)
- `POST /{client_id}/token` → mint short-lived chat JWT
- `POST /{client_id}` → main message handler (supports `X-Chat-Token` or `X-API-Key`)  
  **CRITICAL REFACTOR — the message handler must now do ALL of the following in one request:**
  1. Save incoming `ChatMessage` (role=user) → flush to get `message.id`
  2. Call intent classifier → save `IntentDecisionLog` row
  3. Run FSM transition → save `LeadFlowEvent` row (append-only, do NOT just mutate `lead_fsm_state`)
  4. Update `ChatSession.lead_fsm_state` as a denormalised cache AFTER writing the event
  5. If intent is not `lead_capture`: call metadata-driven retriever (see retriever refactor below) → save `RetrievalTrace` row
  6. Generate LLM response using retrieved chunks
  7. Save assistant `ChatMessage`
  8. Update `Analytics` row (upsert by client_id + date): increment `total_chats`, `total_tokens`, `avg_retrieval_ms`
  9. Commit everything in one transaction

### 04 - Documents (`/api/v1/documents/`)
- `POST /upload` → upload file, create `Document` row, enqueue `IngestionJob`
- `GET /` → list documents for client (filter `deleted_at IS NULL`)
- `GET /{document_id}` → get document detail
- `DELETE /{document_id}` → soft-delete (set `deleted_at`), also soft-delete all its `DocumentChunks`  
  **NEW — add these endpoints:**
  - `GET /{document_id}/ingest/status` → return latest `IngestionJob` for this document
  - `POST /{document_id}/ingest/retry` → re-queue a failed `IngestionJob`

### 05 - Leads (`/api/v1/leads/`)
- `GET /{client_id}` → list leads with filters (status, date range)
- `PATCH /{client_id}/{lead_id}/status` → update lead status
- `GET /{client_id}/export` → CSV export  
  **NEW — add these endpoints:**
  - `GET /{client_id}/{lead_id}/flow` → return `LeadFlowEvent` history for a lead

### 06 - Analytics (`/api/v1/analytics/`)
- `GET /{client_id}` → return daily analytics  
  → Response now includes `updated_at`, `avg_retrieval_ms`, `intent_breakdowns`  
  **NEW — add:**
  - `GET /{client_id}/intent-breakdown` → intent distribution for last N days from `IntentDecisionLog`

### 07 - WhatsApp Webhooks (`/api/v1/webhooks/whatsapp`)
- `GET /whatsapp` → Meta verification handshake
- `POST /whatsapp` → inbound message handler  
  → Must go through the SAME chat orchestrator as the web channel (step 1–9 above)  
  → Set `channel=ChannelEnum.whatsapp` on ChatSession and Lead

### NEW routers to create:
- `GET /api/v1/sessions/{session_id}/traces` → list `RetrievalTrace` for a session
- `GET /api/v1/sessions/{session_id}/lead-flow` → list `LeadFlowEvent` for a session
- `GET /api/v1/notifications/{client_id}` → list `NotificationDelivery`
- `POST /api/v1/notifications/{delivery_id}/retry` → re-queue failed notification

---

## RETRIEVER REFACTOR (most important service change)

Replace the current heuristic FAISS search with metadata-driven retrieval:

```python
# Intent → content_type filter mapping (hardcode this map)
INTENT_FILTER_MAP = {
    "pricing":         ["pricing"],
    "product_inquiry": ["product_detail", "faq"],
    "support":         ["faq", "policy"],
    "contact":         ["contact"],
    "lead_capture":    [],   # skip retrieval entirely
    "general":         [],   # no filter, search everything
}

# New retrieval flow:
# 1. Get content_type filter from INTENT_FILTER_MAP[intent]
# 2. Query document_chunks table: WHERE client_id=? AND deleted_at IS NULL AND content_type IN (?)
#    LIMIT top_k * 10  (pre-filter candidates)
# 3. If 0 candidates returned, retry with no content_type filter (fallback)
# 4. Run FAISS search scoped ONLY to those candidate embedding_ids
# 5. Hydrate full DocumentChunk objects from DB by returned IDs
# 6. Write RetrievalTrace row (session_id, message_id, client_id, query_text, intent,
#    fsm_state, filters_applied, chunk_ids, scores, top_k, retrieval_ms)
# 7. Return chunks + trace_id
```

---

## INGESTION PIPELINE REFACTOR

Replace the current fire-and-forget ingestion with a tracked pipeline:

```
Upload file
  → Create Document (status=pending)
  → Create IngestionJob (status=queued)
  → Return 202 Accepted with job_id

Background worker picks up job:
  → Update IngestionJob (status=chunking, started_at=now, worker_id=?)
  → Chunk document → for each chunk:
      Create DocumentChunk (chunk_hash, content_type, embedding_id, token_count, ...)
  → Update IngestionJob (status=embedding, processed_chunks=N)
  → Embed all chunks → update embedding_id on each DocumentChunk
  → Update IngestionJob (status=indexing)
  → Add to FAISS index
  → Update IngestionJob (status=done, finished_at=now)
  → Update Document (status=ready, chunk_count=N, processed_at=now)

On any failure:
  → Increment IngestionJob.attempt
  → If attempt < max_attempts: re-queue (status=queued)
  → If attempt >= max_attempts: status=failed, last_error=str(exception)
  → Update Document (status=failed, error_message=str(exception))
```

---

## FSM REFACTOR

The FSM must now write to `LeadFlowEvent` on EVERY state transition.
`ChatSession.lead_fsm_state` is a cache only — never read it as source of truth in new code.

```python
# Every FSM transition must:
db.add(LeadFlowEvent(
    session_id  = session.id,
    client_id   = session.client_id,
    lead_id     = lead.id if lead else None,
    event_type  = "field_collected" | "intent_detected" | "lead_saved" | "fsm_reset" | ...,
    from_state  = old_state.value,
    to_state    = new_state.value,
    field_name  = "phone" | "email" | "name" | None,
    field_value = mask_pii(value),  # "****567" for phone, "j***@g***.com" for email
    payload     = {},
))
session.lead_fsm_state = new_state  # update cache AFTER writing event
```

---

## NOTIFICATION SERVICE (new)

When a lead is captured, create a `NotificationDelivery` row and send async:

```python
# On lead capture:
delivery = NotificationDelivery(
    client_id   = client.id,
    lead_id     = lead.id,
    session_id  = session.id,
    channel     = NotificationChannel.email,  # or webhook or whatsapp
    recipient   = client.notification_config.get("email") or client.notification_config.get("webhook_url"),
    template_id = "lead_captured",
    status      = NotificationStatus.pending,
)
db.add(delivery)

# Background sender:
# → attempt send (email/webhook/whatsapp)
# → on success: status=sent, sent_at=now, provider_msg_id=?, http_status=200
# → on failure: attempt++, last_error=str(e)
# → if attempt >= 5: stop retrying (dead letter)
```

---

## PYDANTIC SCHEMAS — RULES

1. Every response schema must match the new model exactly. Key changes:
   - `required_lead_fields: list[str]` (not dict)
   - `lead_fsm_state: LeadFSMState` (not str)
   - `chat_messages.id: int` (BigInteger — Pydantic handles this fine)
   - `analytics` responses include `updated_at`, `avg_retrieval_ms`, `intent_breakdowns`

2. New response schemas needed:
   - `IngestionJobResponse` (id, status, total_chunks, processed_chunks, attempt, started_at, finished_at, last_error)
   - `DocumentChunkResponse` (id, chunk_index, content_type, section_title, token_count, created_at)
   - `RetrievalTraceResponse` (id, query_text, intent, filters_applied, chunk_ids, scores, retrieval_ms, created_at)
   - `LeadFlowEventResponse` (id, event_type, from_state, to_state, field_name, created_at) — OMIT field_value from API responses (PII)
   - `IntentBreakdownResponse` (date, intent, count, avg_confidence)
   - `NotificationDeliveryResponse` (id, channel, recipient, status, attempt, sent_at, created_at)

3. All list endpoints must support pagination: `?skip=0&limit=50`

4. All client-scoped endpoints must enforce tenant isolation:
   every query must include `WHERE client_id = current_client_id`

---

## SECURITY RULES (enforce in every endpoint)

- `admin` role: can access all clients
- `owner` role: can only access their own `client_id`
- `viewer` role: read-only access to their `client_id`
- Chat endpoints: authenticated via `X-Chat-Token` (short-lived JWT) or `X-API-Key` (hashed, looked up via `api_key_hash`)
- Document/webhook endpoints: authenticated via `X-API-Key`
- Never expose `api_key_hash`, `hashed_password`, or `token_hash` in any response
- All list endpoints scoped by `client_id` — NEVER return cross-tenant data

---

## ERROR HANDLING STANDARDS

Every endpoint must return structured errors:
```json
{ "detail": "human readable message", "code": "MACHINE_READABLE_CODE" }
```

Key error codes to implement:
- `CLIENT_NOT_FOUND`, `DOCUMENT_NOT_FOUND`, `LEAD_NOT_FOUND`, `SESSION_NOT_FOUND`
- `UNAUTHORIZED`, `FORBIDDEN`, `TOKEN_EXPIRED`, `TOKEN_INVALID`
- `EMAIL_ALREADY_REGISTERED` (409 — triggered by new partial unique index)
- `INGESTION_IN_PROGRESS` (409 — if you try to re-ingest while job is running)
- `DOCUMENT_NOT_READY` (422 — if you try to chat before any document is processed)
- `INVALID_FSM_TRANSITION` (422 — invalid state jump)
- `CROSS_TENANT_ACCESS` (403 — if client_id in URL doesn't match token's client_id)

---

## WHAT TO PRODUCE

For every router/service/schema file, produce:

1. **Complete rewritten file** — no partial snippets, no "rest stays the same"
2. **Alembic migration** — for every new table and column change listed above
3. **Updated `__init__` imports** — if you add new routers or models
4. **No print statements** — use Python `logging` throughout
5. **Async everywhere** — all DB calls must use `async with Session` / `await session.execute(...)`
6. **No `session.query()`** — use SQLAlchemy 2.x `select()` style only

Start with this order:
1. `schemas/` — Pydantic models first (everything depends on these)
2. `services/retriever.py` — new metadata-driven retriever
3. `services/ingestion.py` — new tracked ingestion pipeline
4. `services/fsm.py` — FSM with LeadFlowEvent writes
5. `services/notification.py` — new notification service
6. `routers/chat.py` — orchestrator using all new services
7. `routers/documents.py` — with new ingest status/retry endpoints
8. `routers/leads.py` — with new flow history endpoint
9. `routers/analytics.py` — with intent breakdown endpoint
10. `routers/auth.py` — handle new 409 on duplicate admin email
11. `routers/webhooks.py` — WhatsApp through new orchestrator
12. `routers/sessions.py` — NEW: traces + lead-flow endpoints
13. `routers/notifications.py` — NEW: delivery list + retry
14. `alembic/versions/001_production_schema.py` — full migration
