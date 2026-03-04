# Incident Response Runbook

## Severity Levels

- **Sev-1**: Major outage/data risk, customer-impacting.
- **Sev-2**: Significant degradation, partial customer impact.
- **Sev-3**: Localized issue or non-critical failure.

## First 15 Minutes

1. Acknowledge incident in the team channel.
2. Assign incident commander (IC).
3. Capture timeline start and affected systems.
4. Mitigate blast radius (rollback/disable risky path).

## Communication Cadence

- Sev-1: update every 15 minutes.
- Sev-2: update every 30 minutes.
- Sev-3: update every 60 minutes.

Status updates should include:
- current impact
- mitigation status
- ETA/next checkpoint

## Recovery Checklist

- [ ] Service restored and smoke-tested (`/health`, `/ready`).
- [ ] Root cause identified (or narrowed with evidence).
- [ ] Follow-up tasks created with owners and deadlines.
- [ ] Postmortem scheduled/completed.

## Postmortem Minimum Fields

- Incident summary
- Customer impact window
- Root cause
- Detection gap
- Preventive actions (short/long term)
