# AI Lead Conversion Platform — Build Specification

## Project Purpose
Multi-tenant AI Lead Conversion + Customer Support Agent platform.
Production-grade. Used by real businesses (clinics, colleges, 
real estate, coaching centers).
NOT a demo. Every component must be secure, tested, and deployable.

## What It Does
- Auto-reply to customer enquiries 24/7 via Website Chatbot + WhatsApp
- Answer questions from business uploaded documents (RAG)
- Capture leads (name, phone, requirement) automatically
- Notify business owners of new leads
- Track all interactions and measure performance
- Multiple businesses on one backend (fully isolated tenants)

## Tech Stack — Fixed Decisions
Backend:      FastAPI async, Python 3.11+
LLM:          Groq API (model configurable via env)
Embeddings:   sentence-transformers local (all-MiniLM-L6-v2)
Vector Store: FAISS per tenant, LRU cache max 50 indexes in memory
Database:     SQLAlchemy + Alembic migrations
              SQLite for local dev, PostgreSQL for production
              Switched via DATABASE_URL env var only
Cache:        Redis for rate limiting + session TTL
              App must start without Redis in dev (warn, degrade)
Jobs:         ARQ async Redis-backed task queue
Auth:         JWT (access 15min + refresh 7days) for dashboard users
              HMAC-SHA256 API keys for chatbot widget calls
WhatsApp:     Meta Cloud API with HMAC-SHA256 signature verification
Containers:   Docker + docker-compose

## Project Structure
app/
  main.py
  core/
    config.py          # pydantic-settings, all env vars
    security.py        # JWT, API key hashing, HMAC verify
    logging.py         # structlog JSON logging
    dependencies.py    # shared FastAPI dependencies
  api/
    v1/
      auth.py          # login, refresh, register
      clients.py       # tenant CRUD (admin only)
      chat.py          # chat endpoint (widget + whatsapp)
      documents.py     # upload, list, delete documents
      leads.py         # list, export, update status
      analytics.py     # per-tenant usage stats
      webhooks.py      # whatsapp webhook
      health.py        # /health and /ready
  agents/
    orchestrator.py    # main agent loop
    intent.py          # intent classifier
    lead_fsm.py        # lead capture finite state machine
    tools.py           # tool definitions
    prompts.py         # ALL prompt templates (nowhere else)
  rag/
    ingestion.py       # document parsing + chunking
    embeddings.py      # sentence-transformers wrapper
    vector_store.py    # FAISS load/save/search + LRU cache
    retriever.py       # top-k retrieval + context builder
  services/
    llm.py             # Groq client wrapper, retry, token guard
    whatsapp.py        # send message via Cloud API
    notifications.py   # lead notification dispatch
    document_store.py  # file storage abstraction
  db/
    models.py          # all SQLAlchemy models
    session.py         # async session factory
  schemas/
    client.py
    chat.py
    lead.py
    document.py
    user.py
  workers/
    ingestion_worker.py
    cleanup_worker.py
  utils/
    text.py
    chunking.py
    csv_export.py

data/
  documents/{client_id}/
  vector_store/{client_id}/

tests/
  conftest.py
  test_chat.py
  test_rag.py
  test_lead_fsm.py
  test_auth.py
  test_tenant_isolation.py

docker/
  Dockerfile
  docker-compose.yml
  docker-compose.prod.yml

scripts/
  seed_demo.py
  create_admin.py

.env.example
alembic.ini
requirements.txt
requirements-dev.txt
README.md

## Database Models
User(id, email, hashed_password, role[admin|owner|viewer],
     client_id FK nullable, is_active, created_at)

Client(id UUID, name, slug, api_key_hash, system_prompt,
       bot_tone, lead_capture_mode[always|intent|disabled],
       required_lead_fields JSON, working_hours JSON,
       language, fallback_message, notification_config JSON,
       is_active, created_at, updated_at)

Document(id, client_id FK, filename, file_type, 
         status[pending|processing|ready|failed],
         chunk_count, error_message, uploaded_at, processed_at)

ChatSession(id UUID, client_id FK, channel[web|whatsapp],
            external_id, lead_fsm_state, context_data JSON,
            created_at, last_active_at)

ChatMessage(id, session_id FK, role[user|assistant|system],
            content, tokens_used, created_at)

Lead(id, client_id FK, session_id FK nullable, name,
     phone, email, requirement, source[web|whatsapp],
     status[new|contacted|converted|rejected],
     captured_at, updated_at, notes)

Analytics(id, client_id FK, date DATE, total_chats,
          leads_captured, total_tokens, created_at)

## AI Agent Design
Intent classes: INFO, LEAD, SUPPORT, CHITCHAT, FALLBACK

Lead FSM States:
  IDLE → COLLECTING_NAME → COLLECTING_PHONE 
       → COLLECTING_REQUIREMENT → COMPLETE
  FSM state persisted in ChatSession.lead_fsm_state (JSON)
  On COMPLETE: write Lead record, trigger notification

Tools:
  search_knowledge(query, client_id, top_k=5)
  capture_lead_field(session_id, field, value)
  get_business_info(client_id)

Prompt Rules:
  - ALL prompts in agents/prompts.py ONLY — nowhere else
  - System prompt must say: answer ONLY from provided context
  - Anti-hallucination enforced
  - Prompt injection defense: strip <system> [INST] patterns
    from all user inputs before LLM call

Token Budget:
  Max context chunks: 5
  Max history messages: 10 (sliding window)
  Max response tokens: 500
  Hard abort if prompt > 6000 tokens
  Retry: max 2 retries, 1 second backoff
  On failure: return client fallback_message

## RAG Pipeline
Ingestion (as ARQ background job):
  1. Validate file type (PDF, TXT, HTML only)
  2. Parse (pdfplumber for PDF, BeautifulSoup for HTML)
  3. Clean and normalize text
  4. Chunk: 512 tokens, 100 token overlap
  5. Embed: all-MiniLM-L6-v2 local model
  6. Build/update FAISS index per client
  7. Save to data/vector_store/{client_id}/
  8. Update Document.status in DB

Retrieval:
  top_k = 5, min similarity threshold = 0.3
  If 0 results above threshold: return fallback, skip LLM

Vector Store LRU Cache:
  Max 50 indexes in memory
  asyncio.Lock per client_id (thread safe)
  Evict least recently used when full

## Chat Endpoint
POST /api/v1/chat/{client_id}
  Auth: X-API-Key header (HMAC validated)
  Rate limit: 30 req/min per client via Redis
  Input: sanitize to max 1000 chars, strip injection patterns
  Flow: validate → load session → classify intent →
        FSM check → RAG retrieval → LLM call →
        save messages → return response

## Security (all non-negotiable)
  API Key: SHA-256 hash in DB, raw key shown once on creation
  JWT: access 15min, refresh 7 days
  CORS: whitelist per client from Client.allowed_origins
  Rate limiting: per client_id via Redis, 429 on breach
  Input validation: Pydantic on all endpoints
  WhatsApp: HMAC-SHA256 signature verification on every webhook
  Secrets: env vars only, nothing hardcoded
  Tenant isolation: client_id filter on every DB query

## Failure Handling
  No documents uploaded    → safe fallback message
  Empty FAISS retrieval    → safe fallback message  
  Low similarity score     → fallback + offer human handoff
  LLM timeout/error        → client's fallback_message from DB
  Invalid client_id        → 404
  Invalid API key          → 401
  Rate limit exceeded      → 429 with Retry-After header
  WhatsApp HMAC invalid    → 403, log attempt
  FSM unknown state        → reset to IDLE, log warning

## Build Rules (follow always)
1. All prompts in agents/prompts.py only — never inline
2. Type hints on every single function
3. Async all the way — no sync DB calls in async context
4. Alembic migration for every model change from day one
5. No hardcoded strings or secrets anywhere
6. No business logic in route handlers — use service layer
7. Every background job has retry + failure logging
8. Tenant isolation enforced as base dependency not per-route
9. test_tenant_isolation.py must pass before marking complete
10. README must have setup, env vars, curl examples, architecture

## Generation Order
1.  Project scaffold + requirements.txt
2.  core/config.py
3.  core/logging.py
4.  db/models.py + alembic init + first migration
5.  core/security.py
6.  rag/ingestion.py + embeddings.py + vector_store.py
7.  rag/retriever.py
8.  agents/prompts.py + intent.py + lead_fsm.py
9.  agents/tools.py + orchestrator.py
10. services/llm.py + whatsapp.py + notifications.py
11. api/v1/ all route files
12. workers/ ARQ jobs
13. tests/ all test files
14. Docker files + .env.example
15. scripts/seed_demo.py
16. README.md

## Current Build Phase
Phase 0: Foundation — NOT STARTED
Update this line every time a phase completes.

## Environment Variables Needed
DATABASE_URL=sqlite+aiosqlite:///./data/dev.db
SECRET_KEY=long-random-string
GROQ_API_KEY=get-from-console.groq.com
REDIS_URL=redis://localhost:6379
WHATSAPP_VERIFY_TOKEN=any-string-you-choose
WHATSAPP_APP_SECRET=from-meta-developer-console
WHATSAPP_API_TOKEN=from-meta-developer-console
WHATSAPP_PHONE_NUMBER_ID=from-meta-developer-console
ADMIN_EMAIL=admin@yourdomain.com
ADMIN_PASSWORD=strong-password
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your@gmail.com
SMTP_PASSWORD=your-app-password