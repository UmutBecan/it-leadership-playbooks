# Disaster recovery test report (template)

One page for management. Send it the same day; put the logs and the details for engineers in an appendix. The plan it refers to: [test plan](disaster-recovery-test-plan.md).

If the times are in a CSV log, the [recovery test kit](../kits/disaster-recovery-test/README.md) can fill most of this report for you. See a [generated example](../kits/disaster-recovery-test/example/report.md).

| Field | Entry |
|---|---|
| Test date | |
| Scope | |
| Not in scope | |
| Test lead / decision maker | |
| Result in one sentence | |

## What was confirmed

| System | What was shown to work | Verifier | Evidence |
|---|---|---|---|
| | | | |

## What was not confirmed

Include what failed, what was skipped and what could not be tested.

| System | What happened | Effect in a real disaster |
|---|---|---|
| | | |

## Time taken against target

Use the times from the log. Leave a field empty if it was not measured.

| System or step | Target | Actual | Difference and reason |
|---|---|---|---|
| Failover, all systems | | | |
| Data loss (RPO) | | | |
| Fail-back, with data resynchronization | | | |

## What will be improved

-

## Actions

| Action | Owner | Date |
|---|---|---|
| | | |

## Next test

Recommended date: ______  Scope: ______  Reason: ______

Appendix: failover and fail-back logs, evidence: ______
