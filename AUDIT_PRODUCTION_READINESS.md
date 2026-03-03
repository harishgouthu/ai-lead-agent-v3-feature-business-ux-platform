# Production Readiness Audit (per `pytest.md`)

## Overall production-readiness score

**6.2 / 10**

This system has solid foundations (typed async stack, tenancy-aware auth paths, Alembic presence, structured logging, and meaningful domain tests), but still has material risks around async blocking behavior, observability depth, deployment hardening, and test execution reliability.

## What is strong

### 1) Architecture quality
- Clear layering exists across routers (`app/routers/*`), service orchestration (`app/services/*`), and data models (`app/db/models.py`), which supports maintainability.
- FastAPI lifespan includes DB readiness checks and controlled startup/shutdown lifecycle with engine disposal.
- Multi-tenant scoping appears consistently enforced in key routes and dependencies.

### 2) Security
- JWT and API-key verification use explicit claim checks and constant-time comparisons.
- Production config validation blocks weak secrets, sqlite-in-prod, insecure CORS origins, and wildcard trusted hosts.
- Security headers middleware is present; trusted hosts middleware is enabled.

### 3) Database layer
- Async SQLAlchemy engine/session setup uses `pool_pre_ping`, recycle policy, and rollback-on-error semantics.
- Alembic is configured with async→sync URL conversion for migrations.

### 4) Observability
- Request logging includes request id + latency and uses structured JSON logs.
- Domain-level traces are persisted (`RetrievalTrace`, `IntentDecisionLog`) and exposed via session-scoped APIs.

### 5) Test quality (at design level)
- Test suite includes unit/functional/e2e/performance folders and markers.
- Hardening and production config tests cover key security controls.

## What is risky

### 1) Async correctness and scalability risk (high)
- CPU/IO-heavy operations run inline from async flows: embedding generation (`sentence-transformers`), FAISS read/write/search, PDF parsing, and HTML parsing are all synchronous operations currently called in request/worker paths.
- Startup performs per-tenant FAISS index loads serially in lifespan; this can increase cold-start time and block readiness on larger tenant counts.

### 2) Security robustness gaps (medium)
- Access/chat tokens are stateless with no revocation list/jti replay controls after issue.
- Dynamic CORS middleware swallows exceptions silently (`except Exception: pass`), reducing auditability of policy failures.
- API-key fallback path (when `client_id` absent) iterates all active clients and compares hashes, which is both inefficient and broadens attack surface for timing/abuse patterns.

### 3) Database/session consistency risk (medium)
- Mixed transaction ownership exists (dependency auto-commit plus explicit commits inside service/router paths), which increases risk of partial writes and difficult rollback semantics.
- No explicit startup guard ensuring Alembic head matches runtime schema.

### 4) Observability maturity gap (medium)
- Strong logging exists, but no native metrics/SLI export (Prometheus/OpenTelemetry metrics endpoint absent).
- No explicit distributed trace propagation beyond request-id logging.

### 5) Deployment readiness gaps (medium-high)
- Production compose is minimal: no healthcheck, no resource constraints, no sidecars for metrics/log shipping, and no explicit secret manager integration.
- Container image runs default user (no non-root hardening in Dockerfile).
- `requirements.txt` appears malformed (UTF-16/garbled encoding + VCS editable line), which directly impacts reproducible builds and CI environment bootstrapping.

### 6) Test execution confidence risk (high)
- In this environment, tests could not be executed due to dependency/bootstrap issues (`pytest_asyncio` missing and package installation path failures). This reduces confidence in current green status.

## What is missing

- Enterprise auth controls: token revocation store, optional key rotation policy + audit trail, optional device/session-bound claims.
- Production observability stack: metrics endpoint, dashboards, SLOs/error budgets, alert rules, and trace correlation across external dependencies.
- Performance controls: threadpool offloading (`run_in_executor` / worker queue boundaries) for embedding/PDF/FAISS operations and startup warmup strategy.
- Deployment hardening: non-root container, healthchecks, tighter image supply-chain policy, pinned and reproducible dependency lock process.
- Reliability controls: circuit breakers and backpressure for LLM and Redis dependencies, plus explicit degradation modes.

## Concrete improvements required to reach enterprise-grade

1. **Move blocking workloads off the event loop**
   - Offload embedding, FAISS IO/search, and PDF parsing to dedicated worker processes or threadpool executors.
   - Keep API path non-blocking and return job handles for long-running ingestion.

2. **Harden token lifecycle and auth controls**
   - Add jti revocation (Redis/DB), rotation policy, and explicit invalidation on password reset/role change.
   - Enforce stricter chat-token binding (tenant + session + nonce) and optional audience/issuer claims.

3. **Unify transaction boundaries**
   - Pick one transaction owner per request path (dependency OR service), remove double-commit patterns, and codify with tests for rollback behavior.

4. **Upgrade observability to SRE-grade**
   - Add Prometheus metrics (`request_count`, latency histograms, DB/Redis/LLM error rates).
   - Add OpenTelemetry tracing and correlation IDs to downstream calls.

5. **Strengthen deployment artifacts**
   - Fix dependency encoding/build reproducibility (`requirements.txt`/lockfile strategy).
   - Add Docker healthcheck, run as non-root, and document production-ready compose/k8s manifests with probes and limits.

6. **Increase failure-path testing and CI gate reliability**
   - Ensure deterministic test bootstrap (dev dependencies install cleanly).
   - Add explicit tests for retry storms, DB failover behavior, token revocation, and large-tenant startup performance.

## Commands run during this audit

- `cat pytest.md`
- `rg --files`
- `sed -n ...` / `cat ...` across core modules, routers, DB/session/config, tests, and deployment files.
- `pytest -q` (failed: missing `pytest_asyncio`)
- `pip install -r requirements-dev.txt` (failed due to package/build metadata issue)
- `pip install pytest pytest-asyncio` (failed for `pytest-asyncio` due to network/proxy restriction)
