# Project Production-Readiness & Sync Audit

## Verdict

**Current status: NOT fully production-grade yet.**

The repository has strong test coverage for selected flows, but there are architecture drift and synchronization issues between runtime routers and tested modules.

## What was checked

- Ran full test suite (`PYTHONPATH=. pytest -q`) — all tests pass.
- Generated OpenAPI from runtime app object.
- Manually reviewed API routers, schemas, DB models, and migration structure.
- Reviewed root/repo hygiene for accidental artifacts.

## Key findings

### 1) Runtime router/schema mismatch in auth flow (high severity)

`app.main` wires `app.routers.auth`, not `app.api.v1.auth`.

In `app.routers.auth`, the register/login flow references fields that are not defined in `RegisterRequest`:
- `payload.role`
- `payload.client_name`
- `payload.client_slug`

But `RegisterRequest` only defines:
- `email`
- `password`
- `company_name`

This means registration logic on the runtime router can fail at runtime with attribute errors or incorrect behavior.

### 2) Tests target legacy API module, not runtime routers (high severity)

Tests import and exercise `app.api.v1.auth`, while the running app includes routers from `app/routers/*`.

Result: test suite gives a false sense of safety; it does not fully validate the production-routed code paths.

### 3) Duplicate API layer increases drift risk (medium severity)

Both `app/api/v1/*` and `app/routers/*` exist with overlapping concerns.

This duplication is a maintenance hazard and likely root cause of sync drift.

### 4) Repository hygiene issue: stray root file named `'` (low severity)

A root file named `'` exists and contains terminal-style git log output. This appears to be an accidental artifact and should be removed from production repositories.

### 5) Positive signal: broad unit/integration coverage exists (medium positive)

With `PYTHONPATH=.`, all tests pass (33 tests), indicating good baseline behavior in covered areas.

## API / schema / model synchronization status

- **Models ↔ active routers:** partially aligned.
- **Schemas ↔ active routers:** **not fully aligned** (auth register/login mismatch).
- **Tests ↔ active routers:** **not fully aligned** (tests primarily validate legacy module).

## Production-grade checklist summary

- ✅ Test suite passes in current environment.
- ✅ OpenAPI builds successfully.
- ⚠️ Runtime/test-path divergence exists.
- ❌ Auth runtime request contract appears broken.
- ⚠️ Duplicate API stacks add long-term reliability risk.
- ⚠️ Repository contains accidental artifact file.

## Recommended next actions

1. Consolidate to one API implementation (`app/routers` OR `app/api/v1`) and delete the other.
2. Fix `app/routers/auth.py` to use schema fields that actually exist, or update schema/contracts consistently.
3. Point tests at the same modules the app mounts in `app.main`.
4. Remove accidental root artifact file `'`.
5. Add CI contract tests that assert critical request/response schema parity for mounted routes.
