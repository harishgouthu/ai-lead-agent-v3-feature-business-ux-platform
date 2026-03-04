# Security Controls Baseline

This document defines minimum security controls required for this repository.

## CI Security Gates

The CI pipeline must enforce:

1. **Dependency vulnerability audit** (`pip-audit`) on locked dependencies.
2. **Static application security testing** (`bandit`) on `app/`.
3. **Secret scanning** (`gitleaks`) on the repository.

Any HIGH/CRITICAL vulnerability or detected leaked secret should block merges.

## Release Integrity

- Build artifacts/images should be produced only from CI.
- Container images should be scanned before release.
- Lockfile drift is blocked via `make deps-check`.

## Access & Rotation

- Rotate API credentials and service keys quarterly (or immediately on incident).
- Never commit plaintext secrets.
- Use environment-level secret managers for production.

## Incident Expectations

- Use `RUNBOOK_INCIDENT_RESPONSE.md` for Sev triage and comms.
- Create postmortems for Sev-1/Sev-2 incidents within 48 hours.
