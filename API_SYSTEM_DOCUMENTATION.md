# Backend API System Documentation (Full Route + Flow Analysis)

## Scope and method
This document is derived from live router/service/model code under `app/` and reflects implemented behavior (not aspirational docs).

---

## STEP 1) Full API inventory (all active endpoints)

### Core health/ops
| Endpoint | Method | Module |
|---|---|---|
| `/health` | GET | Platform Health |
| `/ready` | GET | Platform Readiness |
| `/metrics` | GET | Observability |

### Auth
| Endpoint | Method | Module |
|---|---|---|
| `/api/v1/auth/login` | POST | Auth |
| `/api/v1/auth/refresh` | POST | Auth |
| `/api/v1/auth/logout` | POST | Auth |
| `/api/v1/auth/logout-all` | POST | Auth |
| `/api/v1/auth/me` | GET | Auth |
| `/api/v1/auth/invite` | POST | Auth |
| `/api/v1/auth/accept-invite` | POST | Auth |
| `/api/v1/auth/{user_id}/deactivate` | PATCH | Auth |

### Chat
| Endpoint | Method | Module |
|---|---|---|
| `/api/v1/chat/{client_id}/token` | POST | Chat |
| `/api/v1/chat/{client_id}` | POST | Chat |

### Clients (tenants)
| Endpoint | Method | Module |
|---|---|---|
| `/api/v1/clients` | POST | Clients |
| `/api/v1/clients` | GET | Clients |
| `/api/v1/clients/{client_id}` | GET | Clients |
| `/api/v1/clients/{client_id}` | PATCH | Clients |
| `/api/v1/clients/{client_id}/rotate-key` | POST | Clients |
| `/api/v1/clients/{client_id}/deactivate` | PATCH | Clients |

### Documents
| Endpoint | Method | Module |
|---|---|---|
| `/api/v1/documents/upload` | POST | Documents |
| `/api/v1/documents` | GET | Documents |
| `/api/v1/documents/{document_id}` | GET | Documents |
| `/api/v1/documents/{document_id}` | DELETE | Documents |
| `/api/v1/documents/{document_id}/chunks` | GET | Documents |
| `/api/v1/documents/{document_id}/ingest/status` | GET | Documents |
| `/api/v1/documents/{document_id}/ingest/retry` | POST | Documents |

### Leads
| Endpoint | Method | Module |
|---|---|---|
| `/api/v1/leads/{client_id}` | GET | Leads |
| `/api/v1/leads/{client_id}/export` | GET | Leads |
| `/api/v1/leads/{client_id}/{lead_id}/status` | PATCH | Leads |
| `/api/v1/leads/{client_id}/{lead_id}/flow` | GET | Leads |

### Analytics
| Endpoint | Method | Module |
|---|---|---|
| `/api/v1/analytics/{client_id}` | GET | Analytics |
| `/api/v1/analytics/{client_id}/intent-breakdown` | GET | Analytics |
| `/api/v1/analytics/{client_id}/summary` | GET | Analytics |

### Notifications
| Endpoint | Method | Module |
|---|---|---|
| `/api/v1/notifications/{client_id}` | GET | Notifications |
| `/api/v1/notifications/{delivery_id}/retry` | POST | Notifications |

### Sessions / Observability
| Endpoint | Method | Module |
|---|---|---|
| `/api/v1/sessions/{session_id}/messages` | GET | Sessions |
| `/api/v1/sessions/{session_id}/traces` | GET | Sessions |
| `/api/v1/sessions/{session_id}/lead-flow` | GET | Sessions |
| `/api/v1/sessions/{session_id}/intent-decisions` | GET | Sessions |

### Webhooks
| Endpoint | Method | Module |
|---|---|---|
| `/api/v1/webhooks/whatsapp` | GET | Webhooks |
| `/api/v1/webhooks/whatsapp` | POST | Webhooks |

---

## STEP 2–7) Endpoint-by-endpoint purpose, flow, features, examples, dependencies, and errors

> Legend used below:
> - **Used by**: admin / owner(client admin) / viewer / public chat user / webhook provider
> - **Security**: JWT bearer, X-API-Key, X-Chat-Token, HMAC

### A) Core health/ops

#### `GET /health`
- **Purpose/problem**: liveness probe for deployment and load balancers.
- **Used by**: infra/public.
- **Flow**: no body → no DB → returns `{status:"ok"}`.
- **Features/security**: unauthenticated.
- **Dependencies**: none.
- **Errors**: none expected (200 only).
- **Example response**: `{ "status": "ok" }`.

#### `GET /ready`
- **Purpose/problem**: readiness gate that verifies DB connectivity (and migration head in production).
- **Used by**: infra.
- **Flow**: DB `SELECT 1` + optional alembic head check.
- **Features/security**: unauthenticated.
- **Dependencies**: DB + alembic metadata.
- **Errors**: `503 NOT_READY` when DB/schema not ready.

#### `GET /metrics`
- **Purpose/problem**: exposes request counters for scraping.
- **Used by**: observability stack.
- **Flow**: returns text/plain counters from in-process metric counter.
- **Errors**: none expected.

### B) Auth

#### `POST /api/v1/auth/login`
- **Purpose**: unified login for admin/owner/viewer.
- **Used by**: dashboard users.
- **Input**: `email`, `password`, optional `client_slug`.
- **Validation**: email normalized; admin path requires no slug, owner/viewer path requires tenant lookup; password verify.
- **Business logic/DB**: lookup `users`, `clients`; create `access` + `refresh`; persist hashed refresh token into `refresh_tokens`.
- **Response**: token pair.
- **Security**: password + JWT issuance.
- **Errors**: `401 invalid credentials`, `403 deactivated`.

#### `POST /api/v1/auth/refresh`
- **Purpose**: rotate refresh token.
- **Used by**: logged-in dashboards.
- **Flow**: decode refresh token → verify token type/sub → verify stored hash not revoked/expired → revoke old row → issue new pair.
- **Tables**: `refresh_tokens`, `users`.
- **Errors**: `401` for invalid/expired/revoked payload.

#### `POST /api/v1/auth/logout`
- **Purpose**: revoke one refresh token.
- **Security**: JWT access token + ownership check on refresh token.
- **Output**: `204`.
- **Errors**: `401` invalid/revoked token.

#### `POST /api/v1/auth/logout-all`
- **Purpose**: revoke all refresh tokens for caller.
- **DB**: bulk update `refresh_tokens.revoked=true` by `user_id`.
- **Output**: `204`.

#### `GET /api/v1/auth/me`
- **Purpose**: current user profile + tenant summary.
- **Security**: JWT.
- **DB**: read `users` and optionally `clients`.
- **Output**: `{ user, client|null }`.

#### `POST /api/v1/auth/invite`
- **Purpose/problem**: owner invites tenant viewer.
- **Used by**: owner.
- **Flow**: create inactive viewer user → create invite JWT → send email invite.
- **Tables/services**: `users`, `clients`, `email_service`.
- **Errors**: `403 only owner`, `404 tenant`, `409 USER_ALREADY_EXISTS`.

#### `POST /api/v1/auth/accept-invite?token=...`
- **Purpose**: activate invited viewer and set password.
- **Flow**: validate invite token type/client match → set hashed password, `is_active=true` → issue access/refresh.
- **Tables**: `users`, `refresh_tokens`.
- **Errors**: `400 invalid token`, `403 tenant mismatch`, `404 user`, `409 already accepted`.

#### `PATCH /api/v1/auth/{user_id}/deactivate`
- **Purpose**: disable user and revoke sessions.
- **Used by**: admin or owner (owner only viewer in same tenant).
- **Flow**: authorization matrix check → set user inactive → revoke all refresh tokens.
- **Errors**: `400 self-deactivate`, `403 scope/role`, `404 user`.

### C) Chat

#### `POST /api/v1/chat/{client_id}/token`
- **Purpose**: issue short-lived chat JWT for widget sessions.
- **Used by**: admin/owner backend.
- **Flow**: role check + tenant scope check + active client existence → mint chat token with session_external_id.
- **Errors**: `403 role/scope`, `404 client`.

#### `POST /api/v1/chat/{client_id}`
- **Purpose/problem**: core conversational endpoint powering lead capture.
- **Used by**: public chat widget/API.
- **Headers**: `X-API-Key` or `X-Chat-Token`; optional `X-Chat-Token` replay check.
- **Input**: `{message, session_external_id, channel}`.
- **Validation/security**:
  - API key or chat token validation.
  - per-tenant rate limit (Redis; fallback in-memory).
  - distributed lock for session and pipeline lock in orchestrator.
  - message sanitization and empty-message early return.
- **Business logic**:
  1) load/create chat session,
  2) persist user message,
  3) classify intent,
  4) run lead FSM transitions,
  5) log intent decision,
  6) run retrieval with trace (except lead collection/confirm short-circuit),
  7) create `leads` row when FSM captured and required fields complete,
  8) create notification delivery row,
  9) build prompt from system prompt + history + RAG chunks,
  10) call LLM for assistant message,
  11) persist assistant message,
  12) aggregate daily analytics.
- **External integrations**: Redis, retriever/vector store, LLM.
- **Tables**: `chat_sessions`, `chat_messages`, `intent_decision_logs`, `retrieval_traces`, `lead_flow_events`, `leads`, `notification_deliveries`, `analytics`.
- **Errors**: `401` auth token/key invalid, `403` tenant/session mismatch, `429` rate limit/lock busy, `500` pipeline failure.
- **Sample request**:
  ```json
  {"message":"I need braces pricing","session_external_id":"web-abc-1","channel":"web"}
  ```
- **Sample response**:
  ```json
  {"session_id":"...","message":"...assistant text...","intent":"general","lead_fsm_state":"IDLE","retrieved_chunk_ids":[101,102],"retrieval_trace_id":55}
  ```

### D) Clients (tenants)

#### `POST /api/v1/clients`
- **Purpose**: create tenant + owner bootstrap invite + API key.
- **Used by**: admin.
- **Flow**: validate slug uniqueness and owner uniqueness → create client with hashed API key → create inactive owner user → commit → send owner invite.
- **Returns**: `client`, one-time plaintext `api_key`, owner identity.
- **Errors**: `403`, `409 slug/email conflicts`.

#### `GET /api/v1/clients`
- **Purpose**: paginated tenant list.
- **Used by**: admin.
- **DB**: `count + select order by created_at desc`.

#### `GET /api/v1/clients/{client_id}`
- **Purpose**: tenant details.
- **Used by**: admin or scoped owner.
- **Errors**: `403`, `404`.

#### `PATCH /api/v1/clients/{client_id}`
- **Purpose**: tenant config update (prompt, lead settings, notification config, origins, etc.).
- **Security**: admin/scoped owner.
- **Errors**: `404`, `409 slug conflict`.

#### `POST /api/v1/clients/{client_id}/rotate-key`
- **Purpose**: rotate tenant API key (old key invalid immediately).
- **Returns**: new one-time plaintext key.

#### `PATCH /api/v1/clients/{client_id}/deactivate`
- **Purpose**: soft deactivate tenant and revoke all tenant refresh sessions.
- **Used by**: admin only.
- **Errors**: `404`, `409 already deactivated`.

### E) Documents

#### `POST /api/v1/documents/upload`
- **Purpose/problem**: ingest knowledge docs for RAG.
- **Used by**: owner/admin.
- **Input**: multipart file (`pdf|txt|html`), optional `client_id` for admin scope.
- **Validation**: extension allowlist, filename presence, non-empty, max 10MB.
- **Flow**: save file → insert `documents(pending)` → create and enqueue `ingestion_jobs(queued)` via ARQ Redis.
- **Response**: `202` with `document_id`, `job_id`, status.
- **Errors**: `400` validation, `403` scope, `404` client.

#### `GET /api/v1/documents`
- **Purpose**: list non-deleted docs per tenant.
- **Used by**: owner/admin.

#### `GET /api/v1/documents/{document_id}`
- **Purpose**: document details and processing state.
- **Feature**: explicit DB refresh before returning to avoid stale status mismatch.

#### `DELETE /api/v1/documents/{document_id}`
- **Purpose**: soft-delete document and soft-delete its chunks.
- **DB**: set `deleted_at` on `documents` + `document_chunks`.

#### `GET /api/v1/documents/{document_id}/chunks`
- **Purpose**: inspect parsed chunks for QA/observability.

#### `GET /api/v1/documents/{document_id}/ingest/status`
- **Purpose**: latest ingestion job state (queued/chunking/embedding/indexing/done/failed).

#### `POST /api/v1/documents/{document_id}/ingest/retry`
- **Purpose**: re-queue ingestion only if latest job failed (or none).
- **Errors**: `409 INGESTION_NOT_FAILED` when retry not allowed.

### F) Leads

#### `GET /api/v1/leads/{client_id}`
- **Purpose**: paginated lead list with optional status/date filters.
- **Used by**: owner/admin.
- **Validation**: `date_from <= date_to`.

#### `GET /api/v1/leads/{client_id}/export`
- **Purpose**: CSV export for CRM use.
- **Special behavior**: CSV formula-injection mitigation and export truncation headers at 10k rows.

#### `PATCH /api/v1/leads/{client_id}/{lead_id}/status`
- **Purpose**: operational lifecycle updates (`new/contacted/converted/rejected`) + notes.

#### `GET /api/v1/leads/{client_id}/{lead_id}/flow`
- **Purpose**: return append-only FSM transition history for this lead.

### G) Analytics

#### `GET /api/v1/analytics/{client_id}`
- **Purpose**: daily KPI rollups (`total_chats`, `leads_captured`, token usage, retrieval latency) with optional date range.

#### `GET /api/v1/analytics/{client_id}/intent-breakdown`
- **Purpose**: grouped classifier distribution by day + avg confidence.

#### `GET /api/v1/analytics/{client_id}/summary`
- **Purpose**: aggregated KPI cards over lookback window.

### H) Notifications

#### `GET /api/v1/notifications/{client_id}`
- **Purpose**: monitor delivery outcomes (`pending/sent/failed/bounced`).

#### `POST /api/v1/notifications/{delivery_id}/retry`
- **Purpose**: manual retry for failed/bounced deliveries.
- **Rules**: cannot retry sent/pending/non-retryable or max-attempt exceeded.
- **Dependencies**: `notification.retry_delivery -> send_delivery -> email/http webhook/whatsapp`.
- **Errors**: `404`, multiple `409` codes (`ALREADY_DELIVERED`, `DELIVERY_PENDING`, `MAX_RETRIES_REACHED`, `NOT_RETRYABLE`).

### I) Sessions / Observability

#### `GET /api/v1/sessions/{session_id}/messages`
- **Purpose**: transcript view.

#### `GET /api/v1/sessions/{session_id}/traces`
- **Purpose**: RAG retrieval trace audit (filters, chunk ids/scores, latency).

#### `GET /api/v1/sessions/{session_id}/lead-flow`
- **Purpose**: FSM transition timeline; field value masking maintained for owner (admin can see raw stored value).

#### `GET /api/v1/sessions/{session_id}/intent-decisions`
- **Purpose**: intent classifier decision audit trail.

### J) Webhooks

#### `GET /api/v1/webhooks/whatsapp`
- **Purpose**: Meta verification handshake.
- **Errors**: `403` token mismatch.

#### `POST /api/v1/webhooks/whatsapp`
- **Purpose/problem**: process inbound WhatsApp texts through same orchestrator as web chat.
- **Security**: HMAC SHA-256 signature verification (`X-Hub-Signature-256`).
- **Flow**: verify signature → parse payload → resolve client from metadata/phone mapping → dedup message IDs within payload → call chat orchestrator per message → commit per message.
- **Special behavior**: always returns HTTP 200 to avoid provider retry storms; individual message failures are logged and skipped.
- **Errors**: `503` missing secret, `401` invalid signature; malformed JSON returns `{status:"ok"}`.

---

## STEP 8) Critical APIs (core business path)
1. **`POST /api/v1/chat/{client_id}`**: central revenue path (intent + FSM + lead capture + notification enqueue + analytics update).
2. **`POST /api/v1/webhooks/whatsapp`**: alternative ingress that reuses same chat pipeline.
3. **`GET/PATCH /api/v1/leads/...`**: post-capture operations and conversion tracking.
4. **`GET/POST /api/v1/notifications/...`**: delivery reliability and recovery loop.
5. **`POST /api/v1/documents/upload` + ingestion status/retry**: quality of RAG knowledge directly affects conversion quality.

---

## STEP 9) End-to-end system flow (User → Chat → Lead → Notification → Analytics)
1. Visitor sends message to `POST /api/v1/chat/{client_id}` with API key/chat token.
2. Router enforces auth, rate limit, lock, sanitization.
3. Orchestrator loads/creates session and writes user message.
4. Intent classifier predicts intent and logs decision.
5. FSM transitions state and records `lead_flow_events`.
6. Retriever fetches tenant chunks and logs `retrieval_traces` (unless skipped for lead field collection).
7. If FSM reaches captured + required fields complete, `leads` row is created.
8. Notification delivery row is created; sender pipeline dispatches via email/webhook/WhatsApp.
9. Prompt assembled (system prompt + history + retrieved chunks), LLM generates assistant answer, assistant message persisted.
10. Daily `analytics` rollup increments totals and latency/token counters.
11. Ops teams inspect through leads, notifications, analytics, and session-observability APIs.

---

## STEP 10) Summary table

| API | Method | Purpose | Used By | Key Features |
|---|---|---|---|---|
| `/health` | GET | liveness | infra/public | simple heartbeat |
| `/ready` | GET | readiness | infra | DB + migration-head gate |
| `/metrics` | GET | scrape counters | observability | Prometheus text format |
| `/api/v1/auth/login` | POST | authenticate users | admin/owner/viewer | tenant-aware login, refresh issuance |
| `/api/v1/auth/refresh` | POST | rotate refresh | dashboard users | revocation-safe rotation |
| `/api/v1/auth/logout` | POST | revoke one session | dashboard users | ownership-enforced token revoke |
| `/api/v1/auth/logout-all` | POST | revoke all sessions | dashboard users | bulk revoke |
| `/api/v1/auth/me` | GET | profile bootstrap | dashboard users | user+tenant payload |
| `/api/v1/auth/invite` | POST | invite viewer | owner | invite token + email |
| `/api/v1/auth/accept-invite` | POST | activate invited user | invited viewer | token validation + password set |
| `/api/v1/auth/{user_id}/deactivate` | PATCH | disable account | admin/owner | role matrix + token revocation |
| `/api/v1/chat/{client_id}/token` | POST | mint chat token | admin/owner | short-lived widget token |
| `/api/v1/chat/{client_id}` | POST | process conversation | public user/widget | rate-limit, lock, FSM, RAG, LLM, lead+analytics |
| `/api/v1/clients` | POST | create tenant | admin | tenant+owner bootstrap |
| `/api/v1/clients` | GET | list tenants | admin | pagination |
| `/api/v1/clients/{client_id}` | GET | tenant details | admin/owner | scoped auth |
| `/api/v1/clients/{client_id}` | PATCH | tenant config update | admin/owner | slug conflict checks |
| `/api/v1/clients/{client_id}/rotate-key` | POST | rotate API key | admin/owner | immediate key invalidation |
| `/api/v1/clients/{client_id}/deactivate` | PATCH | disable tenant | admin | session revocation |
| `/api/v1/documents/upload` | POST | upload KB file | admin/owner | validation + async ingestion job |
| `/api/v1/documents` | GET | list docs | admin/owner | tenant-scoped filtering |
| `/api/v1/documents/{document_id}` | GET | document details | admin/owner | fresh DB refresh |
| `/api/v1/documents/{document_id}` | DELETE | soft-delete doc | admin/owner | cascading chunk soft-delete |
| `/api/v1/documents/{document_id}/chunks` | GET | inspect chunks | admin/owner | chunk observability |
| `/api/v1/documents/{document_id}/ingest/status` | GET | check ingestion | admin/owner | queued→done/failed state |
| `/api/v1/documents/{document_id}/ingest/retry` | POST | retry failed ingest | admin/owner | status-guarded retry |
| `/api/v1/leads/{client_id}` | GET | list leads | admin/owner | status/date filters |
| `/api/v1/leads/{client_id}/export` | GET | CSV export | admin/owner | injection-safe, truncation headers |
| `/api/v1/leads/{client_id}/{lead_id}/status` | PATCH | lifecycle updates | admin/owner | status + notes |
| `/api/v1/leads/{client_id}/{lead_id}/flow` | GET | FSM history | admin/owner | append-only event audit |
| `/api/v1/analytics/{client_id}` | GET | daily KPIs | admin/owner | date filtering |
| `/api/v1/analytics/{client_id}/intent-breakdown` | GET | intent distribution | admin/owner | classifier drift visibility |
| `/api/v1/analytics/{client_id}/summary` | GET | KPI totals | admin/owner | lookback aggregation |
| `/api/v1/notifications/{client_id}` | GET | list deliveries | admin/owner | delivery health tracking |
| `/api/v1/notifications/{delivery_id}/retry` | POST | retry failed delivery | admin/owner | retry policy checks |
| `/api/v1/sessions/{session_id}/messages` | GET | transcript | admin/owner | ordered chat timeline |
| `/api/v1/sessions/{session_id}/traces` | GET | RAG trace audit | admin/owner | filters/chunk scores/latency |
| `/api/v1/sessions/{session_id}/lead-flow` | GET | FSM audit | admin/owner | state transition history |
| `/api/v1/sessions/{session_id}/intent-decisions` | GET | intent audit | admin/owner | confidence + runner-up logs |
| `/api/v1/webhooks/whatsapp` | GET | webhook verification | webhook provider | token handshake |
| `/api/v1/webhooks/whatsapp` | POST | inbound WhatsApp chat | webhook provider | HMAC verify, dedup, shared orchestrator |

---

## Request/response/header quick reference (cross-cutting)
- **Dashboard secured APIs**: `Authorization: Bearer <access_token>`.
- **Public chat API**: `X-API-Key: <tenant key>` or `X-Chat-Token: <chat jwt>`.
- **Webhook API**: `X-Hub-Signature-256: sha256=...`.
- **Common error format**: `{ code, message, detail, details }` via global exception handlers.
