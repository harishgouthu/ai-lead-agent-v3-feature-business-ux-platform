# Production Readiness Audit (Strict SaaS / Multi-tenant / Concurrency Lens)

## Production readiness score

**3.4 / 10**

This codebase has a strong async framework and good domain modeling, but it is **not production-ready for a multi-tenant SaaS threat/performance profile** in its current state.

---

## Explicit verification results

### 1) Blocking CPU/IO calls inside async request paths
**Result: FAIL**

- Password hashing/verification uses synchronous `bcrypt` (`hashpw`, `checkpw`) and is called directly from async auth routes (`/auth/login`, `/auth/register`), which can block the event loop under login bursts.  
- Legacy orchestrator code performs synchronous token counting and commit in async flow; while lightweight, transaction handling there is not isolated.  
- RAG ingestion does correctly offload heavyweight parse/embedding to executors in key places, but event-loop blocking still exists in auth-critical paths.

### 2) No `db.commit()` inside service layers (router-only transaction ownership)
**Result: FAIL**

- There is at least one non-router orchestration/service path that commits directly: `app/agents/orchestrator.py` (`await db.commit()`).  
- Router modules also commit directly, so transaction ownership is not centralized and is inconsistent across modules.

### 3) All secrets are validated and not defaulted
**Result: FAIL**

- Sensitive credentials and tokens are committed in `.env` (DB URL credentials, API keys, SMTP password, secret key).  
- Configuration validates weak defaults only in `production` mode; in non-production modes sensitive defaults/placeholders are accepted and no startup guard enforces "must be set" for integrations.

### 4) No sensitive fields exposed in response schemas
**Result: FAIL (partial exposure)**

- Registration/auth flows intentionally return a raw tenant `client_api_key` in `AccessRefreshTokenResponse`, increasing leakage blast radius if frontend logs/analytics capture response payloads.  
- Lead payloads return full PII (`name`, `phone`, `email`, `requirement`) without role-based field redaction policy.

---

## Top 5 architectural risks

1. **Event-loop starvation risk in auth path**: sync bcrypt in async routes can degrade all tenant traffic under concurrent login/registration spikes.
2. **Transaction boundary drift**: commits occur in routers and non-router orchestration layers, making rollback semantics unpredictable and increasing partial-write risk.
3. **Webhook trust boundary weakness**: WhatsApp webhook processing does not verify HMAC signatures before accepting payloads.
4. **Cold-start/readiness scaling risk**: startup performs per-tenant vector index loading in lifespan; startup latency grows with active tenant count.
5. **Dependency/install reproducibility fragility**: `requirements.txt` appears UTF-16 encoded/garbled in this repo, causing install/runtime fragility in CI/container pipelines.

---

## Top 5 security risks

1. **Hardcoded secrets in VCS** (`.env` contains real-looking credentials/tokens).
2. **Webhook endpoint accepts unsigned payloads** (no HMAC verification despite helper existing in security module).
3. **Raw client API key returned in auth response** (`client_api_key`) creating high-value credential exfiltration risk.
4. **Broad tenant key verification path** in `validate_client_api_key` iterates all active clients when `client_id` absent (abuse surface + timing profile concerns).
5. **Overly broad CORS method/header policy** (`allow_methods=["*"]`, `allow_headers=["*"]`) paired with dynamic CORS mutation and silent exception swallowing.

---

## Additional findings by domain

### Async and concurrency
- Positive: ingestion/retrieval offloads heavy embedding/FAISS/search operations to executors in several critical paths.
- Risk: auth crypto remains synchronous; this path is high-frequency and directly user-facing.

### Transactions and data integrity
- The codebase mixes explicit commits in routers plus commits in non-router orchestration (`agents/orchestrator`), violating a single-owner transaction model.
- `SessionManager.session()` auto-commits, while route dependencies use raw sessions and manual commit; two patterns coexist.

### Security hardening
- JWT handling has proper basic claim checks and typed token categories.
- Missing: webhook signature enforcement, secrets hygiene, explicit secret manager integration, strict startup checks for all critical integration secrets in production.

### Deployment hardening
- Dockerfile runs as root, has no healthcheck, no pinned/base digest strategy, and no explicit runtime user.
- Production compose lacks healthcheck gating and runtime resource constraints.

### Observability
- Structured JSON logging and request-id propagation exist.
- Missing metrics endpoint (Prometheus/OpenTelemetry metrics), no distributed tracing instrumentation, no explicit SLO instrumentation.

### CI / test reliability
- CI matrix is broad, but local reproducibility is weak due to dependency install failure conditions in this environment.
- Dependency installation from `requirements-dev.txt` failed due package resolution/network restrictions; tests could not be executed here.

---

## Ordered remediation plan (highest impact first)

1. **Immediate secret incident response (P0)**
   - Rotate every credential currently present in `.env` (DB, LLM, SMTP, tokens, secret keys).
   - Remove `.env` from VCS history, enforce secret scanning (pre-commit + CI), move runtime secrets to secret manager.

2. **Enforce webhook authenticity (P0)**
   - Require and verify `X-Hub-Signature-256` (or provider equivalent) for WhatsApp webhooks before any payload parsing.
   - Reject unsigned/invalid signatures with 401/403 and structured audit logs.

3. **Fix transaction ownership model (P1)**
   - Adopt one policy: router-owned commit/rollback OR unit-of-work middleware/dependency owned.
   - Remove all commits from service/orchestration layers (`app/agents/orchestrator.py` first), and add tests asserting rollback on downstream failures.

4. **Remove blocking crypto from event loop (P1)**
   - Offload bcrypt hash/verify to threadpool (`run_in_executor`) or use dedicated auth worker pattern for heavy auth bursts.
   - Add concurrency benchmark guardrails for p95/p99 login latency.

5. **Stop returning long-lived high-value credentials in API responses (P1)**
   - Replace `client_api_key` return model with one-time out-of-band provisioning flow.
   - Mask/redact PII in lead APIs by role, and add strict field-level authorization policies.

6. **Deployment hardening baseline (P2)**
   - Docker: non-root user, healthcheck, slim runtime, deterministic lockfile, pinned image digest.
   - Compose/K8s: readiness/liveness probes, resource requests/limits, restart/backoff policy.

7. **Observability upgrade (P2)**
   - Add Prometheus metrics (`http_requests_total`, latency histogram, db/redis/llm errors, queue depth).
   - Add OpenTelemetry tracing across request, DB, Redis, LLM, webhook edges.

8. **CI reproducibility (P2)**
   - Fix `requirements.txt` encoding/format and lock dependency strategy.
   - Add a minimal smoke job that validates env bootstrap + migrations + health/readiness endpoints.

---

## Commands used for this audit

- `find . -maxdepth 3 -type f | sed 's#^./##' | head -n 300`
- `rg -n "db\.commit\(|session\.commit\(|commit\(" app tests | head -n 200`
- `rg -n "time\.sleep|requests\.|subprocess\.|httpx\.|open\(|Path\(.*\)\.read_text|pandas|polars|boto3|smtplib|os\.system|sqlite3|psycopg2|create_engine\(|threading|multiprocessing|jwt\.decode\(" app | head -n 300`
- Multiple `nl -ba ... | sed -n ...` reads across `app/main.py`, `app/core/*`, `app/db/*`, `app/routers/*`, `app/services/*`, `app/rag/*`, `docker/*`, `.github/workflows/ci.yml`, `.env`, `.env.example`, `requirements.txt`, `Makefile`, `pytest.ini`.
- `pytest -q tests/test_hardening.py tests/test_config_production.py tests/test_observability_endpoints.py` (failed: missing `pytest_asyncio` in environment)
- `pip install -r requirements-dev.txt` (failed: proxy/package resolution constraints in this environment)
