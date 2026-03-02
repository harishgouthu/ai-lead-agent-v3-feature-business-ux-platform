# Production Readiness Audit (API/Schema/Model Sync)

## Verdict
**Not fully production-grade yet.**

The active runtime path (`app/main.py` + `app/routers/*`) is in relatively good shape and passes tests, but the repository contains a parallel, stale API layer (`app/api/v1/*`) that is not schema-synchronized and is currently not import-clean.

## What was checked
- Runtime entrypoint and mounted routers.
- SQLAlchemy models and Alembic migration coverage.
- Pydantic schemas against API handlers.
- Full test suite execution.
- Import sweep across all `app.*` modules.

## Key findings

### 1) Duplicate API surfaces are out of sync
- `app/main.py` mounts `app/routers/*` (plus health), not most of `app/api/v1/*`.
- `app/api/v1/documents.py` imports `DocumentOut`, which does not exist in `app/schemas/document.py`.
- `app/api/v1/leads.py` imports `LeadOut`, which does not exist in `app/schemas/lead.py`.

**Risk:** Two divergent API implementations increase drift and maintenance risk; one path is stale/broken.

### 2) Schema/model sync is strong on active routers, weak in stale API files
- Active router layer (`app/routers`) uses current schema names (`DocumentResponse`, `DocumentListResponse`, `LeadResponse`, etc.).
- Stale API layer uses removed schema names (`DocumentOut`, `LeadOut`).

**Risk:** Refactors can silently break depending on which module gets imported or reused.

### 3) Migrations appear aligned with expanded model set (baseline)
- Current migration includes extended tables and enums (e.g., `document_chunks`, `ingestion_jobs`, `lead_flow_events`, observability tables).
- No immediate model-vs-migration break observed during tests.

**Risk:** Only one migration exists; future schema evolution without additive migrations can regress production deploy safety.

### 4) Test health is good for active behavior
- `PYTHONPATH=. pytest -q` passed (`33 passed`).

**Risk:** Passing tests do not cover stale `app/api/v1/*` import integrity by default.

### 5) Module import sweep revealed concrete breakage
- Import sweep over `app.*` fails for:
  - `app.api.v1.documents` (`DocumentOut` missing)
  - `app.api.v1.leads` (`LeadOut` missing)
- Worker module imports also failed in this environment due Redis DSN configuration, not necessarily code defects.

## Production-grade gap assessment
- **APIs/Schemas/Models fully synced?** **No (repo-wide).**
- **Deployable active path?** **Mostly yes** (given tests pass), but repository hygiene is below production standard due to stale, broken modules.

## Recommended remediation (priority order)
1. **Choose one API surface** and deprecate/remove the other:
   - Prefer keeping `app/routers/*` + `app/main.py` wiring.
   - Remove or fully update `app/api/v1/*` to current schemas.
2. Add a CI gate that imports all `app.*` modules (or remove dead modules).
3. Add OpenAPI/schema snapshot tests for active routes.
4. Add migration-drift check in CI (`alembic revision --autogenerate --sql` diff policy).
5. Keep env validation strict for worker DSN configuration at startup.
