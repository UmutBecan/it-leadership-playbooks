# Disaster recovery test plan (excerpt, invented example)

The main parts of the [test plan template](../../../templates/disaster-recovery-test-plan.md), filled in for the [example](README.md).

| Field | Entry |
|---|---|
| Scope: in | Six systems, listed below, failed over to the recovery site |
| Scope: out, and why | File shares: separate test, because their copy method is being changed |
| Date, start | 2026-11-14, declaration at 09:00 |
| Time zone used in all logs | UTC+03:00 |
| Test lead | IT operations manager |
| Decision maker (may stop the test) | Head of IT |
| Timekeeper | Service desk lead |

## Systems

| Start-up order | System | Owner | Depends on | "Working" means | Verifier | Target time to recover (RTO) | Target data loss (RPO) |
|---|---|---|---|---|---|---|---|
| 1 | Network and name service | Network team | | A laptop at the recovery site opens the sign-in page by name | Service desk | | |
| 2 | Directory | Identity team | Network and name service | A test user signs in with a password and second factor | Service desk | | |
| 3 | Database | Database team | Directory | The newest order in the database matches the order list printed before the test | Finance key user | | 15 min |
| 3 | Mail | Collaboration team | Directory | A test user sends a message to an outside address and gets the reply | Service desk | 4 h | 1 h |
| 3 | Document archive | Business applications | Directory | A clerk opens a contract filed last week | **not named** | 4 h | 1 d |
| 4 | ERP | Business applications | Database, Directory | A clerk opens today's orders and posts a test invoice | Finance key user | 2 h | 15 min |

## Network changes prepared

| Change at the recovery site | Prepared by | Reviewed by | How to undo it |
|---|---|---|---|
| Name records for the six systems | Network team | **not reviewed** | Restore the saved zone copy |
| Firewall rules for users and suppliers | **to be written on the day** | | Remove the rule group |

## Stop criteria and rollback decision

- Stop if the database at the recovery site fails its consistency check.
- Stop if users at the normal site lose service because of the test.

Rollback decision point, time: 13:00  Decision by: Head of IT  Criteria: the ERP is not usable by then

Rollback steps: stop the recovery copies, remove the temporary network changes, verify the normal site.
