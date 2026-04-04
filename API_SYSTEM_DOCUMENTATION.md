# Complete Integration-Focused API Documentation

This document maps the **entire active backend API surface** from the implemented FastAPI routers and app entrypoint.

Base URL prefix for versioned APIs: `/api/v1`.

---

## STEP 1) List all APIs (grouped by module)

### Auth
1. `POST /api/v1/auth/login`
2. `POST /api/v1/auth/refresh`
3. `POST /api/v1/auth/logout`
4. `POST /api/v1/auth/logout-all`
5. `GET /api/v1/auth/me`
6. `POST /api/v1/auth/invite`
7. `POST /api/v1/auth/accept-invite`
8. `PATCH /api/v1/auth/{user_id}/deactivate`

### Chat
1. `POST /api/v1/chat/{client_id}/token`
2. `POST /api/v1/chat/{client_id}`

### Clients (tenants)
1. `POST /api/v1/clients`
2. `GET /api/v1/clients`
3. `GET /api/v1/clients/{client_id}`
4. `PATCH /api/v1/clients/{client_id}`
5. `POST /api/v1/clients/{client_id}/rotate-key`
6. `PATCH /api/v1/clients/{client_id}/deactivate`

### Documents
1. `POST /api/v1/documents/upload`
2. `GET /api/v1/documents`
3. `GET /api/v1/documents/{document_id}`
4. `DELETE /api/v1/documents/{document_id}`
5. `GET /api/v1/documents/{document_id}/chunks`
6. `GET /api/v1/documents/{document_id}/ingest/status`
7. `POST /api/v1/documents/{document_id}/ingest/retry`

### Leads
1. `GET /api/v1/leads/{client_id}`
2. `GET /api/v1/leads/{client_id}/export`
3. `PATCH /api/v1/leads/{client_id}/{lead_id}/status`
4. `GET /api/v1/leads/{client_id}/{lead_id}/flow`

### Analytics
1. `GET /api/v1/analytics/{client_id}`
2. `GET /api/v1/analytics/{client_id}/intent-breakdown`
3. `GET /api/v1/analytics/{client_id}/summary`

### Notifications
1. `GET /api/v1/notifications/{client_id}`
2. `POST /api/v1/notifications/{delivery_id}/retry`

### Sessions / Observability
1. `GET /health`
2. `GET /ready`
3. `GET /metrics`
4. `GET /api/v1/sessions/{session_id}/messages`
5. `GET /api/v1/sessions/{session_id}/traces`
6. `GET /api/v1/sessions/{session_id}/lead-flow`
7. `GET /api/v1/sessions/{session_id}/intent-decisions`

### Webhooks
1. `GET /api/v1/webhooks/whatsapp`
2. `POST /api/v1/webhooks/whatsapp`

---

## STEP 2) Purpose of each API + feature + core/optional

> Legend: **Core** = required for core product behavior, **Support** = operational/insight support, **Optional** = advanced/non-critical.

### Auth
- **/auth/login**: user sign-in (admin/owner/viewer), returns access+refresh JWTs. Enables dashboard auth. **Core**.
- **/auth/refresh**: rotate refresh token and issue new token pair. Enables long-lived sessions. **Core**.
- **/auth/logout**: revoke one refresh token (single device). Enables secure sign-out. **Core**.
- **/auth/logout-all**: revoke all refresh tokens for user. Enables account-wide sign-out. **Support**.
- **/auth/me**: fetch current user + scoped client metadata. Enables dashboard bootstrapping/role-aware UI. **Core**.
- **/auth/invite**: owner invites viewer user via email. Enables team collaboration. **Optional**.
- **/auth/accept-invite**: invited viewer sets password + activates account. Enables invite onboarding. **Optional**.
- **/auth/{user_id}/deactivate**: admin/owner deactivates user and revokes sessions. Enables user lifecycle control. **Support**.

### Chat
- **/chat/{client_id}/token**: issue short-lived widget chat token (session-bound). Enables secure browser chat without exposing API key. **Core**.
- **/chat/{client_id}**: primary chat runtime endpoint; performs orchestration, FSM lead capture, retrieval, LLM, analytics, notification enqueue. **Core**.

### Clients
- **POST /clients**: create tenant + owner bootstrap + API key. Enables tenant provisioning. **Core (SaaS)**.
- **GET /clients**: list tenants. Enables platform admin management. **Support**.
- **GET /clients/{id}**: fetch tenant config. Enables settings pages. **Core (dashboard)**.
- **PATCH /clients/{id}**: update tenant config (prompt, capture mode, origins, notifications). Enables customization. **Core**.
- **POST /clients/{id}/rotate-key**: rotate tenant API key. Enables credential hygiene. **Support**.
- **PATCH /clients/{id}/deactivate**: disable tenant and revoke sessions. Enables lifecycle and security controls. **Support**.

### Documents
- **/documents/upload**: upload knowledge file and queue ingestion job. Enables RAG setup. **Core (if knowledge-grounded chat)**.
- **GET /documents**: list tenant docs. Enables document management UI. **Support**.
- **GET /documents/{id}**: document metadata. Enables doc details/status. **Support**.
- **DELETE /documents/{id}**: soft-delete doc and chunks. Enables cleanup. **Support**.
- **GET /documents/{id}/chunks**: inspect chunked content. Enables QA/debug of ingestion. **Optional**.
- **GET /documents/{id}/ingest/status**: ingestion job progress/outcome. Enables polling UX. **Core (for upload UX)**.
- **POST /documents/{id}/ingest/retry**: retry failed ingestion jobs. Enables recovery tooling. **Support**.

### Leads
- **GET /leads/{client_id}**: list/filter leads. Enables CRM-like lead table. **Core (business flow)**.
- **GET /leads/{client_id}/export**: CSV export for leads. Enables ops reporting. **Optional**.
- **PATCH /leads/{client_id}/{lead_id}/status**: update lead status + notes. Enables sales pipeline workflow. **Support**.
- **GET /leads/{client_id}/{lead_id}/flow**: FSM history per lead. Enables auditability/troubleshooting. **Optional**.

### Analytics
- **GET /analytics/{client_id}**: daily analytics rows. Enables trend charts. **Support**.
- **GET /analytics/{client_id}/intent-breakdown**: daily intent distribution + confidence. Enables conversation analytics. **Optional**.
- **GET /analytics/{client_id}/summary**: KPI rollup for period. Enables dashboard cards. **Support**.

### Notifications
- **GET /notifications/{client_id}**: list delivery records and statuses. Enables notification monitoring. **Support**.
- **POST /notifications/{delivery_id}/retry**: retry failed/bounced delivery. Enables operational recovery. **Support**.

### Sessions / Observability
- **GET /health**: liveness probe. **Core (ops)**.
- **GET /ready**: readiness probe (DB + migration head in production). **Core (ops)**.
- **GET /metrics**: Prometheus-style request counters. **Support**.
- **GET /sessions/{id}/messages**: chat transcript by session. **Support**.
- **GET /sessions/{id}/traces**: retrieval traces by session. **Optional**.
- **GET /sessions/{id}/lead-flow**: FSM transition trail by session. **Optional**.
- **GET /sessions/{id}/intent-decisions**: intent classifier logs by session. **Optional**.

### Webhooks
- **GET /webhooks/whatsapp**: Meta webhook verification handshake. **Core (WhatsApp integration)**.
- **POST /webhooks/whatsapp**: receives inbound WhatsApp messages, verifies HMAC, pushes through same chat orchestration path. **Core (if WhatsApp channel enabled)**.

---

## STEP 3) Who uses each API

- **Admin panel (dashboard)**: all Auth (except accept-invite UI link), Clients, Documents, Leads, Analytics, Notifications, Sessions/Observability.
- **Public user (chat widget)**: `POST /chat/{client_id}` (and indirectly uses token minted by dashboard/backend).
- **Internal system**: `/health`, `/ready`, `/metrics`; background worker ecosystem relies on jobs created by documents/chat paths.
- **External system (webhook)**: `GET/POST /webhooks/whatsapp` by Meta WhatsApp platform.

---

## STEP 4) Authentication & authorization matrix

| API | Auth Required | Auth Type | Role Restriction |
|---|---|---|---|
| `/health`, `/ready`, `/metrics` | NO | None | None |
| `/api/v1/auth/login` | NO | None | Any valid user credentials |
| `/api/v1/auth/refresh` | NO | Refresh token in body | Token must be valid refresh |
| `/api/v1/auth/logout` | YES | JWT Bearer + refresh token body | Current authenticated user only |
| `/api/v1/auth/logout-all` | YES | JWT Bearer | Current authenticated user |
| `/api/v1/auth/me` | YES | JWT Bearer | Any authenticated user |
| `/api/v1/auth/invite` | YES | JWT Bearer | Owner only |
| `/api/v1/auth/accept-invite` | NO | Invite token query param | Invite token must match user/client |
| `/api/v1/auth/{user_id}/deactivate` | YES | JWT Bearer | Admin, or owner (viewer in own tenant only) |
| `/api/v1/chat/{client_id}/token` | YES | JWT Bearer | Admin any tenant, owner own tenant |
| `/api/v1/chat/{client_id}` | YES | `X-API-Key` or `X-Chat-Token` | Client must match path + active |
| `/api/v1/clients*` | YES | JWT Bearer | Admin only for create/list/deactivate; admin or scoped owner for get/update/rotate-key |
| `/api/v1/documents*` | YES | JWT Bearer | Admin or owner, with scope rules |
| `/api/v1/leads*` | YES | JWT Bearer | Admin any tenant, owner own tenant |
| `/api/v1/analytics*` | YES | JWT Bearer | Admin any tenant, owner own tenant |
| `/api/v1/notifications*` | YES | JWT Bearer | Admin any tenant, owner own tenant |
| `/api/v1/sessions*` | YES | JWT Bearer | Admin any tenant, owner own tenant |
| `/api/v1/webhooks/whatsapp` GET | NO | Verify token query params | Meta handshake logic |
| `/api/v1/webhooks/whatsapp` POST | YES (integration-level) | `X-Hub-Signature-256` HMAC | Valid signature + resolvable active client |

---

## STEP 5) Frontend integration mapping (when/trigger)

### Login page
- `POST /auth/login` on submit.
- If token expiry occurs, interceptor triggers `POST /auth/refresh`.
- On app bootstrap after login, call `GET /auth/me` to resolve role/client scope.

### Dashboard shell
- `GET /auth/me` at initial page load and on hard refresh.
- `POST /auth/logout` or `POST /auth/logout-all` from user menu security actions.

### Client (tenant) settings pages
- Admin tenant list: `GET /clients`.
- Tenant creation wizard: `POST /clients`.
- Tenant detail/settings: `GET /clients/{client_id}` then `PATCH /clients/{client_id}`.
- Security action in settings: `POST /clients/{client_id}/rotate-key`.
- Admin tenant disable action: `PATCH /clients/{client_id}/deactivate`.

### Chat widget integration
- Dashboard generates short-lived token for embed init: `POST /chat/{client_id}/token`.
- Widget sends each user message to `POST /chat/{client_id}`.
- Trigger: send button/enter key; includes `session_external_id` persisted in browser.

### Leads pages
- Leads table load + filters: `GET /leads/{client_id}`.
- Export action: `GET /leads/{client_id}/export` (download).
- Status dropdown change: `PATCH /leads/{client_id}/{lead_id}/status`.
- Lead detail timeline drawer: `GET /leads/{client_id}/{lead_id}/flow`.

### Analytics page
- Main chart: `GET /analytics/{client_id}`.
- Intent chart tab: `GET /analytics/{client_id}/intent-breakdown`.
- KPI cards: `GET /analytics/{client_id}/summary`.

### Document upload/knowledge base page
- Upload button → `POST /documents/upload` multipart.
- Post-upload polling → `GET /documents/{document_id}/ingest/status` until complete.
- List view → `GET /documents`.
- Detail/chunks inspect pane → `GET /documents/{id}`, `GET /documents/{id}/chunks`.
- Retry button when failed → `POST /documents/{id}/ingest/retry`.
- Delete button → `DELETE /documents/{id}`.

### Notification monitoring page
- Grid load/filter: `GET /notifications/{client_id}`.
- Retry CTA on failed/bounced: `POST /notifications/{delivery_id}/retry`.

### Session observability/debug page
- Transcript tab: `GET /sessions/{session_id}/messages`.
- Retrieval tab: `GET /sessions/{session_id}/traces`.
- FSM tab: `GET /sessions/{session_id}/lead-flow`.
- Intent tab: `GET /sessions/{session_id}/intent-decisions`.

---

## STEP 6) Request/response structure (integration examples)

### Auth examples
- **POST /api/v1/auth/login**
  - Headers: `Content-Type: application/json`
  - Request: `{ "email": "owner@acme.com", "password": "Secret123!", "client_slug": "acme" }`
  - Response 200: `{ "access_token": "...", "refresh_token": "...", "token_type": "bearer" }`

- **POST /api/v1/auth/refresh**
  - Request: `{ "refresh_token": "..." }`
  - Response 200: token pair object (same shape as login).

- **GET /api/v1/auth/me**
  - Headers: `Authorization: Bearer <access_token>`
  - Response 200:
    `{ "user": { "id": 12, "email": "owner@acme.com", "role": "owner", "client_id": "..." }, "client": { "id": "...", "name": "Acme" } }`

### Chat examples
- **POST /api/v1/chat/{client_id}/token**
  - Headers: `Authorization: Bearer <access_token>`
  - Request: `{ "session_external_id": "widget-9f3" }`
  - Response 200: `{ "chat_token": "...", "token_type": "chat", "expires_in_seconds": 900 }`

- **POST /api/v1/chat/{client_id}**
  - Headers: `X-Chat-Token: <chat_token>` **or** `X-API-Key: <tenant_api_key>`
  - Request: `{ "message": "Need pricing", "session_external_id": "widget-9f3", "channel": "web" }`
  - Response 200: `{ "session_id": "...", "message": "...", "intent": "pricing", "lead_fsm_state": "collecting", "retrieved_chunk_ids": [1,2], "retrieval_trace_id": 55 }`

### Clients examples
- **POST /api/v1/clients**
  - Headers: `Authorization: Bearer <admin_token>`
  - Request: `{ "name": "Acme", "owner_email": "owner@acme.com", "allowed_origins": ["https://acme.com"] }`
  - Response 201: `{ "client": {...}, "api_key": "<shown-once>", "owner_id": 77, "owner_email": "owner@acme.com" }`

- **PATCH /api/v1/clients/{client_id}**
  - Headers: `Authorization: Bearer <owner_or_admin_token>`
  - Request: `{ "system_prompt": "You are a dental assistant bot.", "required_lead_fields": ["name", "phone"] }`
  - Response 200: updated `ClientResponse` object.

### Documents examples
- **POST /api/v1/documents/upload**
  - Headers: `Authorization: Bearer <token>`, `Content-Type: multipart/form-data`
  - Request form-data: `file=@faq.pdf`, optional query `client_id=<id>` for admin context.
  - Response 202: `{ "document_id": 123, "job_id": "...", "status": "queued" }`

- **GET /api/v1/documents/{document_id}/ingest/status**
  - Headers: `Authorization: Bearer <token>`
  - Response 200: `{ "id": "...", "status": "processing", "total_chunks": 0, "processed_chunks": 0, ... }`

### Leads examples
- **GET /api/v1/leads/{client_id}?status=new&skip=0&limit=50**
  - Headers: `Authorization: Bearer <token>`
  - Response 200: paginated `LeadListResponse`.

- **PATCH /api/v1/leads/{client_id}/{lead_id}/status**
  - Request: `{ "status": "contacted", "notes": "Called on Monday" }`
  - Response 200: updated `LeadResponse`.

### Analytics examples
- **GET /api/v1/analytics/{client_id}?date_from=2026-03-01&date_to=2026-03-31**
  - Headers: `Authorization: Bearer <token>`
  - Response 200: `{ "items": [{ "date": "2026-03-31", "total_chats": 30, ... }], "total": 31, "skip": 0, "limit": 50 }`

- **GET /api/v1/analytics/{client_id}/summary?days=30**
  - Response 200: `{ "total_chats": 502, "total_leads": 72, "total_tokens": 188320, "avg_retrieval_ms": 132.5, "days_active": 29, "date_from": "2026-03-05", "date_to": "2026-04-04", "window_days": 30 }`

### Notifications examples
- **GET /api/v1/notifications/{client_id}?status=failed**
  - Headers: `Authorization: Bearer <token>`
  - Response 200: paginated notification deliveries.

- **POST /api/v1/notifications/{delivery_id}/retry**
  - Headers: `Authorization: Bearer <token>`
  - Response 202: updated `NotificationDeliveryResponse`.

### Sessions/observability examples
- **GET /api/v1/sessions/{session_id}/messages**
  - Headers: `Authorization: Bearer <token>`
  - Response 200: paginated chat messages.

- **GET /api/v1/sessions/{session_id}/traces**
  - Headers: `Authorization: Bearer <token>`
  - Response 200: paginated retrieval traces.

### Webhook examples
- **GET /api/v1/webhooks/whatsapp?hub_mode=subscribe&hub_verify_token=...&hub_challenge=...**
  - Response 200: plain text `hub_challenge` on success.

- **POST /api/v1/webhooks/whatsapp**
  - Headers: `X-Hub-Signature-256: sha256=<digest>`
  - Body: Meta WhatsApp webhook JSON payload.
  - Response 200: `{ "status": "ok" }` (always after validation/parsing path design).

---

## STEP 7) Core vs support vs optional APIs

### CORE APIs (must-have)
- Auth: login, refresh, logout, me
- Chat: token issuance + chat runtime endpoint
- Client provisioning/config update endpoints (for SaaS onboarding)
- Document upload + ingestion status (for RAG-enabled deployments)
- Leads list endpoint (business output)
- Health/readiness for deploy stability
- WhatsApp webhook endpoints (only if WhatsApp channel is part of go-live scope)

### SUPPORT APIs
- logout-all, deactivate user/client, rotate key
- list clients, document list/get/delete/retry
- lead status update
- analytics summary/daily
- notifications list/retry
- session messages endpoint
- metrics

### OPTIONAL APIs
- invites/accept-invite (if multi-user tenant teams required)
- leads CSV export
- lead flow audit endpoint
- intent breakdown analytics
- session traces / lead-flow / intent-decisions deep observability

---

## STEP 8) End-to-end flows

### A) Visitor Chat → Lead pipeline (primary system flow)
1. Widget is initialized for tenant and obtains `session_external_id`.
2. (Recommended) backend/dashboard issues short-lived chat token via `POST /chat/{client_id}/token`.
3. Widget sends message to `POST /chat/{client_id}` with `X-Chat-Token` (or `X-API-Key`).
4. Chat pipeline validates tenant + rate limit + session constraints.
5. Orchestrator classifies intent and updates lead FSM state.
6. If enough required lead fields are captured, lead record is created/updated.
7. Notification delivery records are queued/logged.
8. Retrieval + LLM response is generated and returned to widget.
9. Analytics aggregates are updated for reporting.

**Simplified chain:**
`User -> Chat Widget -> Chat API -> FSM -> Lead -> Notification -> Analytics`

### B) Admin dashboard flow
1. Admin logs in (`/auth/login`) and hydrates session (`/auth/me`).
2. Admin provisions tenant (`POST /clients`) and configures behavior (`PATCH /clients/{id}`).
3. Admin/owner monitors leads (`/leads/*`), notifications (`/notifications/*`), analytics (`/analytics/*`).
4. Admin audits sessions with observability endpoints (`/sessions/*`).
5. Admin maintains security with key rotation/deactivation endpoints.

### C) Document ingestion flow
1. Owner/admin uploads file (`POST /documents/upload`).
2. System stores file and creates ingestion job.
3. Frontend polls (`GET /documents/{id}/ingest/status`).
4. On success, chunks are available for retrieval (inspect via `/chunks` if needed).
5. On failure, operator retries (`POST /documents/{id}/ingest/retry`).

---

## STEP 9) Summary integration table

| API | Method | Purpose | Used By | Auth Type | Frontend Usage | Core/Optional |
|---|---|---|---|---|---|---|
| `/health` | GET | Liveness | Internal system | None | Infra probe | Core |
| `/ready` | GET | Readiness | Internal system | None | Infra probe | Core |
| `/metrics` | GET | Prom metrics | Internal system | None | Ops monitoring | Support |
| `/api/v1/auth/login` | POST | Sign in | Admin panel | None | Login form submit | Core |
| `/api/v1/auth/refresh` | POST | Refresh JWTs | Admin panel | Refresh token | Token interceptor | Core |
| `/api/v1/auth/logout` | POST | Logout device | Admin panel | JWT Bearer | Profile menu | Core |
| `/api/v1/auth/logout-all` | POST | Logout all sessions | Admin panel | JWT Bearer | Security settings | Support |
| `/api/v1/auth/me` | GET | Current user/context | Admin panel | JWT Bearer | App bootstrap | Core |
| `/api/v1/auth/invite` | POST | Invite viewer | Admin panel | JWT Bearer | Team management | Optional |
| `/api/v1/auth/accept-invite` | POST | Activate invite user | Public user | Invite token | Invite acceptance page | Optional |
| `/api/v1/auth/{user_id}/deactivate` | PATCH | Disable user | Admin panel | JWT Bearer | User admin | Support |
| `/api/v1/chat/{client_id}/token` | POST | Mint widget token | Admin panel/internal | JWT Bearer | Embed/session init | Core |
| `/api/v1/chat/{client_id}` | POST | Main chat processing | Public user/widget | API Key or Chat token | Each user message | Core |
| `/api/v1/clients` | POST | Create tenant | Admin panel | JWT Bearer | Tenant onboarding | Core |
| `/api/v1/clients` | GET | List tenants | Admin panel | JWT Bearer | Tenant list page | Support |
| `/api/v1/clients/{client_id}` | GET | Tenant detail | Admin panel | JWT Bearer | Settings load | Core |
| `/api/v1/clients/{client_id}` | PATCH | Update tenant | Admin panel | JWT Bearer | Settings save | Core |
| `/api/v1/clients/{client_id}/rotate-key` | POST | Rotate API key | Admin panel | JWT Bearer | Security action | Support |
| `/api/v1/clients/{client_id}/deactivate` | PATCH | Deactivate tenant | Admin panel | JWT Bearer | Tenant admin action | Support |
| `/api/v1/documents/upload` | POST | Upload + queue ingestion | Admin panel | JWT Bearer | Document upload | Core |
| `/api/v1/documents` | GET | List docs | Admin panel | JWT Bearer | Document list | Support |
| `/api/v1/documents/{document_id}` | GET | Doc detail | Admin panel | JWT Bearer | Document details | Support |
| `/api/v1/documents/{document_id}` | DELETE | Soft-delete doc | Admin panel | JWT Bearer | Delete action | Support |
| `/api/v1/documents/{document_id}/chunks` | GET | Inspect chunks | Admin panel | JWT Bearer | Debug/QA | Optional |
| `/api/v1/documents/{document_id}/ingest/status` | GET | Job status | Admin panel | JWT Bearer | Polling progress | Core |
| `/api/v1/documents/{document_id}/ingest/retry` | POST | Retry ingestion | Admin panel | JWT Bearer | Retry button | Support |
| `/api/v1/leads/{client_id}` | GET | List leads | Admin panel | JWT Bearer | Leads table | Core |
| `/api/v1/leads/{client_id}/export` | GET | CSV export | Admin panel | JWT Bearer | Export button | Optional |
| `/api/v1/leads/{client_id}/{lead_id}/status` | PATCH | Update lead stage | Admin panel | JWT Bearer | Status update | Support |
| `/api/v1/leads/{client_id}/{lead_id}/flow` | GET | Lead FSM audit | Admin panel | JWT Bearer | Lead timeline | Optional |
| `/api/v1/analytics/{client_id}` | GET | Daily analytics | Admin panel | JWT Bearer | Trend charts | Support |
| `/api/v1/analytics/{client_id}/intent-breakdown` | GET | Intent analytics | Admin panel | JWT Bearer | Intent chart | Optional |
| `/api/v1/analytics/{client_id}/summary` | GET | KPI totals | Admin panel | JWT Bearer | KPI cards | Support |
| `/api/v1/notifications/{client_id}` | GET | Delivery logs | Admin panel | JWT Bearer | Notification log view | Support |
| `/api/v1/notifications/{delivery_id}/retry` | POST | Retry failed delivery | Admin panel | JWT Bearer | Retry action | Support |
| `/api/v1/sessions/{session_id}/messages` | GET | Session transcript | Admin panel | JWT Bearer | Session viewer | Support |
| `/api/v1/sessions/{session_id}/traces` | GET | Retrieval traces | Admin panel | JWT Bearer | Debug panel | Optional |
| `/api/v1/sessions/{session_id}/lead-flow` | GET | FSM events | Admin panel | JWT Bearer | Debug panel | Optional |
| `/api/v1/sessions/{session_id}/intent-decisions` | GET | Intent logs | Admin panel | JWT Bearer | Debug panel | Optional |
| `/api/v1/webhooks/whatsapp` | GET | Meta verify webhook | External system | None (verify params) | Not frontend | Core* |
| `/api/v1/webhooks/whatsapp` | POST | Inbound WhatsApp messages | External system | HMAC signature | Not frontend | Core* |

`*` Core for WhatsApp-enabled deployments.

---

## STEP 10) Priority list for integration

### 1) APIs needed to build Chat Widget (minimum viable)
1. `POST /api/v1/chat/{client_id}` (mandatory)
2. `POST /api/v1/chat/{client_id}/token` (recommended secure mode)
3. `GET /health` (basic availability checks)

If backend-owned token refresh/session strategy is used, also integrate auth/token issuance in admin service layer.

### 2) APIs needed to build Admin Dashboard
1. Auth: `/auth/login`, `/auth/refresh`, `/auth/me`, `/auth/logout`
2. Tenant config: `/clients`, `/clients/{id}` (GET/PATCH), rotate key
3. Leads: `/leads/{client_id}`, status update, optional export/flow
4. Documents: upload, list, details, ingest status, retry, delete
5. Analytics: daily + summary (+ intent breakdown optional)
6. Notifications: list + retry
7. Session observability: messages (+ traces/flow/intent optional)

### 3) APIs needed for full SaaS system (complete)
- All dashboard APIs above
- Tenant lifecycle APIs: create/deactivate tenant, invite/accept-invite, deactivate user
- Operational endpoints: health/ready/metrics
- Webhooks endpoints for WhatsApp channel
- Full observability endpoints for support/debug operations

---

## Integration notes for frontend engineers

1. **Token model is split**:
   - Dashboard uses **JWT Bearer**.
   - Public chat uses **X-Chat-Token** (or fallback X-API-Key).
2. **Tenant scoping is strict**: owners can only access their own tenant resources.
3. **Polling pattern**: document ingestion is asynchronous; implement status polling.
4. **Pagination defaults**: most list endpoints support `skip`/`limit` and reasonable max caps.
5. **Error handling**: handle 401/403/409/429 explicitly in UI.
6. **Webhook endpoints are not browser APIs**: they are for Meta server-to-server integration.
