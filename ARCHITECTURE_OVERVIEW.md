# Complete System Architecture Overview

## 1) Folder & File Structure (Tree View)

```text
ai-lead-agent-enhance/
├── app/
│   ├── main.py                         # FastAPI app bootstrap, middleware, router wiring
│   ├── agents/                         # Intent classification + lead FSM agent utilities
│   │   ├── intent.py
│   │   ├── lead_fsm.py
│   │   ├── orchestrator.py
│   │   ├── prompts.py
│   │   └── tools.py
│   ├── core/                           # Config, auth deps, security, redis wiring, logging
│   │   ├── config.py
│   │   ├── dependencies.py
│   │   ├── logging.py
│   │   ├── redis.py
│   │   ├── redis_pool.py
│   │   └── security.py
│   ├── db/                             # SQLAlchemy models + async session manager
│   │   ├── models.py
│   │   ├── session.py
│   │   └── __init__.py
│   ├── domain/                         # Business helpers (grading/pricing)
│   │   ├── grading.py
│   │   └── pricing.py
│   ├── rag/                            # Embedding + vector index + retrieval ingestion utils
│   │   ├── embeddings.py
│   │   ├── ingestion.py
│   │   ├── retriever.py
│   │   └── vector_store.py
│   ├── routers/                        # REST/API surface
│   │   ├── auth.py
│   │   ├── chat.py
│   │   ├── clients.py
│   │   ├── documents.py
│   │   ├── leads.py
│   │   ├── analytics.py
│   │   ├── notifications.py
│   │   ├── sessions.py
│   │   └── webhooks.py
│   ├── schemas/                        # Pydantic request/response contracts
│   │   ├── auth.py
│   │   ├── chat.py
│   │   ├── client.py
│   │   ├── document.py
│   │   ├── lead.py
│   │   ├── notification.py
│   │   ├── analytics.py
│   │   └── observability.py
│   ├── services/                       # Core business orchestration layer
│   │   ├── orchestrator.py
│   │   ├── ingestion.py
│   │   ├── retriever.py
│   │   ├── llm.py
│   │   ├── fsm.py
│   │   ├── notification.py
│   │   ├── whatsapp.py
│   │   ├── email.py
│   │   ├── document_store.py
│   │   └── chat_helpers.py
│   ├── utils/                          # Shared utility helpers
│   │   ├── chunking.py
│   │   ├── csv_export.py
│   │   └── text.py
│   └── workers/                        # ARQ background workers
│       ├── ingestion_worker.py
│       └── cleanup_worker.py
├── alembic/                            # DB migrations
│   ├── env.py
│   └── versions/*.py
├── docker/
│   ├── Dockerfile
│   ├── docker-compose.yml
│   └── docker-compose.prod.yml
├── scripts/                            # Admin + local ops scripts
│   ├── create_admin.py
│   ├── reset_db.py
│   ├── seed_demo.py
│   └── testing/load_test.py
├── tests/                              # Unit, functional, e2e, performance tests
├── data/                               # Runtime sqlite/vector/doc artifacts (dev)
├── requirements.txt
├── alembic.ini
├── Makefile
└── API_SYSTEM_DOCUMENTATION.md
```

---

## 2) High-Level Architecture Diagram

```mermaid
graph TD
    U1[Web Chat Client] --> API[FastAPI Application]
    U2[WhatsApp User] --> META[Meta WhatsApp Webhook]
    META --> API
    Ops[Admin/Owner Dashboard] --> API

    API --> DB[(PostgreSQL/SQLite via SQLAlchemy)]
    API --> REDIS[(Redis)]
    API --> VDB[(Per-tenant FAISS Index)]

    API --> ARQ[ARQ Queue]
    ARQ --> IW[Ingestion Worker]
    ARQ --> CW[Cleanup Worker]

    IW --> EMB[SentenceTransformer Embeddings]
    IW --> VDB
    IW --> DB

    API --> LLM[Groq LLM API]
    API --> EMAIL[Brevo Email]
    API --> WA[WhatsApp Send API]
    API --> WH[Client Webhooks]
```

---

## 3) Data Flow Diagram (RAG Pipeline)

```mermaid
sequenceDiagram
    participant User as Owner/Admin
    participant DocAPI as /documents/upload
    participant DB as SQL DB
    participant Q as Redis/ARQ Queue
    participant Worker as ingestion_worker.process_document
    participant Parser as parse+chunk
    participant Embed as embed_texts
    participant FAISS as vector_store

    User->>DocAPI: Upload PDF/TXT/HTML
    DocAPI->>DB: Create Document(status=pending)
    DocAPI->>DB: Create IngestionJob(status=queued)
    DocAPI->>Q: enqueue process_document(job_id, client_id)

    Worker->>DB: lock job + set chunking
    Worker->>Parser: parse_document + sanitize + chunk
    Worker->>DB: insert DocumentChunk rows

    Worker->>Embed: batch embedding
    Worker->>FAISS: add vectors (tenant-scoped)
    Worker->>DB: mark chunks indexed, job done, document ready

    Note over Worker,DB: On failures: set job/document failed, schedule retry, insert FailedJob
```

---

## 4) Chat Flow Diagram

```mermaid
sequenceDiagram
    participant C as User (Web/WhatsApp)
    participant API as Chat/Webhook Router
    participant ORCH as process_chat_message
    participant DB as SQL DB
    participant RET as Retrieval Service
    participant LLM as Groq

    C->>API: message(client_id, session_external_id)
    API->>API: API-key/chat-token + rate limit + lock
    API->>ORCH: process_chat_message(...)

    ORCH->>DB: upsert ChatSession
    ORCH->>DB: insert ChatMessage(role=user)
    ORCH->>ORCH: classify intent
    ORCH->>DB: insert IntentDecisionLog

    ORCH->>RET: retrieve_with_trace(query, intent, fsm)
    RET->>DB: candidate chunks by content_type + client_id
    RET->>LLM: query embedding (if needed)
    RET->>DB: insert RetrievalTrace

    ORCH->>LLM: complete(prompt + context)
    ORCH->>DB: insert ChatMessage(role=assistant)
    ORCH->>DB: update FSM / create Lead / LeadFlowEvent
    API-->>C: response + trace ids
```

---

## 5) Module Responsibility Breakdown

### `app/db` (Data model + persistence)
- **Purpose:** Central source-of-truth for entities and constraints.
- **Key files:** `app/db/models.py`, `app/db/session.py`.
- **Responsibilities:** Multi-tenant relational schema, indexes, FK constraints, async session lifecycle, transaction boundaries.

### `app/routers` (HTTP interface)
- **Purpose:** Public and management API contract.
- **Key files:** `chat.py`, `documents.py`, `auth.py`, `webhooks.py`.
- **Responsibilities:** Validation, auth/dependency enforcement, request shaping, invoking services, HTTP codes.

### `app/services` (Business orchestration)
- **Purpose:** Encapsulates chat, retrieval, ingestion lifecycle, notifications.
- **Key files:** `orchestrator.py`, `retriever.py`, `ingestion.py`, `notification.py`, `llm.py`.
- **Responsibilities:** Intent/FSM coordination, RAG retrieval with tracing, job creation + retry state, outbound integrations.

### `app/rag` (Vector/embedding substrate)
- **Purpose:** Text-to-vector mechanics and FAISS lifecycle.
- **Key files:** `embeddings.py`, `vector_store.py`, `ingestion.py`.
- **Responsibilities:** Embedding model singleton, per-tenant FAISS index + metadata, parsing/chunking/index rebuild helpers.

### `app/workers` (Background execution)
- **Purpose:** Offload long-running/periodic jobs from request path.
- **Key files:** `ingestion_worker.py`, `cleanup_worker.py`.
- **Responsibilities:** Queue-driven ingestion execution, timeout/error handling, failed-job persistence, scheduled cleanup tasks.

---

## 6) Database Schema Mapping (Key Relationships)

```mermaid
erDiagram
    CLIENTS ||--o{ DOCUMENTS : owns
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : contains
    DOCUMENTS ||--o{ INGESTION_JOBS : processed_by
    INGESTION_JOBS ||--o{ FAILED_JOBS : failure_records

    CLIENTS ||--o{ CHAT_SESSIONS : owns
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : has
    CHAT_SESSIONS ||--o{ RETRIEVAL_TRACES : logs
    CHAT_SESSIONS ||--o{ INTENT_DECISION_LOGS : logs

    CHAT_MESSAGES ||--o{ RETRIEVAL_TRACES : traces_for
    CHAT_MESSAGES ||--o{ INTENT_DECISION_LOGS : intent_for

    CLIENTS ||--o{ LEADS : owns
    CHAT_SESSIONS o|--o{ LEADS : source_session
    LEADS ||--o{ LEAD_FLOW_EVENTS : transitions

    CLIENTS ||--o{ NOTIFICATION_DELIVERIES : sends
    LEADS o|--o{ NOTIFICATION_DELIVERIES : about
```

**Critical mappings requested:**
- `Document -> DocumentChunk -> IngestionJob` (document ingest lifecycle).
- `ChatSession -> ChatMessage` (conversation timeline).
- `Lead -> LeadFlowEvent` (FSM event sourcing).
- `RetrievalTrace` and `IntentDecisionLog` tied to both `session_id` and `message_id` for observability.

---

## 7) Worker / Background System Flow

1. **Job creation:** upload route persists `Document` and creates `IngestionJob(status=queued)`; then enqueues `process_document` in Redis/ARQ.
2. **Job execution:** ingestion worker acquires DB row lock (`with_for_update`) to avoid duplicate processing.
3. **Processing stages:** chunking -> embedding -> indexing -> done.
4. **Retry logic:** `attempt` increments at start; failures set `next_retry_at` and persist `FailedJob` records.
5. **Failure durability:** timeout and runtime exceptions both record failures and update Redis status cache.
6. **Cleanup worker:** periodic stale session cleanup + orphan chunk hard-delete.

---

## 8) Multi-Tenant Design Explanation

- **Tenant key:** `client_id` is present across core entities (`documents`, `chunks`, `jobs`, `sessions`, `messages`, `leads`, traces/logs).
- **Auth boundaries:**
  - Dashboard/API users are role-scoped (`admin` cross-tenant, `owner/viewer` tenant-scoped).
  - Public chat uses `X-API-Key` or short-lived `X-Chat-Token`, both validated against path `client_id`.
- **Data isolation strategy:**
  - Query predicates consistently include `client_id` in routers/services.
  - Per-tenant FAISS index path (`data/vector_store/<client_id>/...`) isolates vector data physically.
- **Channel isolation:** WhatsApp webhook resolves tenant by explicit metadata or phone identifier in that tenant’s config.

---

## 9) Performance & Scaling Strategy

### Already implemented
- **Indexing strategy:** Rich SQL indexes for chat history, retrieval, job pickup/retry, observability time-series.
- **Async I/O:** FastAPI async routes, async SQLAlchemy, async Redis, async HTTP clients.
- **Queue offloading:** Ingestion and cleanup decoupled from synchronous request latency using ARQ workers.
- **Caching:**
  - LRU caching for per-tenant FAISS indexes.
  - LRU caching for query embeddings in retrieval service.
  - Redis short-term status/rate-limit keys.

### Bottlenecks / hot spots
- Embedding and reranking are CPU-heavy; single-node workers can saturate quickly.
- FAISS local-disk indexes imply node-affinity; horizontal scaling requires shared storage or distributed vector DB.
- Some background code paths call sync-like routines under async wrappers; needs careful executor isolation under high load.

### Scaling recommendations
1. Move production DB to PostgreSQL (already anticipated in config/tests).
2. Separate API and worker deployments; scale workers by queue depth.
3. Add periodic compaction/rebuild policies for per-tenant FAISS stores.
4. Introduce response caching for repeated FAQ queries per tenant.
5. Add DLQ-like handling for repeated `FailedJob` beyond threshold.

---

## 10) Production Architecture Summary

This system is a **multi-tenant AI lead-conversion backend** with:
- FastAPI API surface (auth, docs, chat, leads, analytics, webhooks),
- SQLAlchemy relational core for transactional state and auditability,
- FAISS-based tenant-isolated vector retrieval,
- ARQ background workers for ingestion and cleanup,
- External connectors for Groq (LLM), Brevo (email), and WhatsApp.

Design strengths are strong tenant scoping, observability entities (`RetrievalTrace`, `IntentDecisionLog`), and staged ingestion with retry metadata. Primary future scale concerns are local FAISS topology and embedding compute throughput.
