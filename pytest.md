# Production-Grade Testing Strategy

This repository now supports layered validation so releases are protected by multiple quality gates.

## 1) Unit tests
Fast isolated checks of functions/modules.

```bash
make test-unit
```

## 2) Functional tests
Router and API behavior checks via ASGI test client.

```bash
make test-functional
```

## 3) End-to-end tests
Cross-component flow checks.

```bash
make test-e2e
```

## 4) Performance tests
Automated latency budgets with p95 expectations.

```bash
make test-performance
```

## 5) Coverage gate
Run complete suite with coverage report.

```bash
make test-coverage
```

## 6) Load testing
Run concurrent traffic against a running service.

```bash
make load-test APP_HOST=http://127.0.0.1:8000
```

Important options:

- `--concurrency`: number of concurrent requests (default `25`)
- `--requests`: total requests (default `200`)
- `--p95-ms`: latency SLO threshold in milliseconds
- `--max-error-rate`: acceptable failure ratio

## 7) Production QA gate
Lint, type checks, and coverage before deployment:

```bash
make qa
```

This layered approach provides practical production readiness, though no system can guarantee literal 100% defect elimination.


## Production-grade gaps to close (realistic checklist)
To move closer to production excellence, add/maintain all of the following:

- Reliability: blue/green deploy, DB migration rollback drills, backup/restore tests.
- Security: SAST, dependency scanning, secret scanning, authz negative tests, rate-limit tests.
- Observability: SLO dashboards, alerting, trace sampling, synthetic monitoring.
- Performance: sustained soak tests, spike tests, and per-endpoint budgets.
- Operations: runbooks, incident response game-days, and postmortem automation.

There is no literal "100% bug-free" state, but this checklist plus the automated test layers in this repo provides a strong production baseline.

