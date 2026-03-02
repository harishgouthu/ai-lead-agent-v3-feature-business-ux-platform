# Production Readiness Audit (API Coverage vs `app/db/models.py`)

## Verdictcls

**Partially production-grade, but not fully production-ready yet.**

The currently mounted API surface is stable and tested, but model-to-API coverage is incomplete for several operational entities (notably `DocumentChunk`, `ChatMessage`, `IntentDecisionLog`, and full lifecycle endpoints for `Client` and `RefreshToken`).

## Scope checked
- Model inventory from `app/db/models.py`.
- Mounted routers from `app/main.py`.
- Route handlers in `app/routers/*.py`.
- Existing automated tests.

## Model → API coverage matrix

### Fully or reasonably exposed
- `User` → registration/login/me/deactivate via auth routes.
- `Client` → create/list available.
- `Document` → upload/list/get/delete + ingestion status/retry.
- `IngestionJob` → status/retry via document ingestion routes.
- `Lead` → list/status update/export.
- `LeadFlowEvent` → lead flow and session flow endpoints.
- `RetrievalTrace` → session traces endpoint.
- `NotificationDelivery` → list and retry endpoints.
- `Analytics` → analytics listing and intent breakdown.

### Partially exposed / operational gaps
- `Client`: no get-by-id, update, deactivate/delete endpoint.
- `RefreshToken`: no logout/revoke endpoint and no token/session management API.
- `ChatSession`: no list/get endpoint for support tooling (only trace/lead-flow by known session id).

### Not exposed directly (may be intentional, but limits operability)
- `DocumentChunk`: no admin/debug retrieval endpoint.
- `ChatMessage`: no transcript endpoint for operators or audits.
- `IntentDecisionLog`: no endpoint to review classifier outcomes.

## Production-grade assessment

### Strengths
- Active routes are consistently mounted in one place (`app/main.py`).
- Good baseline quality signal from tests passing (`32 passed`).
- Core domains (auth/chat/documents/leads/analytics/notifications) are represented.

### Risks that block a “fully production-grade” call
1. **Operational visibility gaps**: no API for chat transcripts (`ChatMessage`) and intent logs (`IntentDecisionLog`) weakens debugging and compliance workflows.
2. **Tenant/admin lifecycle incompleteness**: `Client` management lacks update/deactivate/get-by-id paths.
3. **Token lifecycle incompleteness**: `RefreshToken` exists in schema but no explicit revoke/logout endpoint.
4. **Knowledge base observability gap**: `DocumentChunk` cannot be inspected via API for quality checks.

## Recommended required APIs (priority)
1. `POST /api/v1/auth/logout` (revoke current refresh token) and optional `POST /api/v1/auth/logout-all`.
2. `GET /api/v1/clients/{client_id}`, `PATCH /api/v1/clients/{client_id}`, and deactivation endpoint.
3. `GET /api/v1/sessions/{session_id}/messages` (or `GET /api/v1/chats/{session_id}/messages`) for `ChatMessage` visibility.
4. `GET /api/v1/sessions/{session_id}/intent-decisions` (or client-scoped query endpoint) for `IntentDecisionLog`.
5. `GET /api/v1/documents/{document_id}/chunks` (admin/auth-scoped) for `DocumentChunk` inspection.

## Checks run
- `PYTHONPATH=. pytest -q` → **passed** (`32 passed`).
