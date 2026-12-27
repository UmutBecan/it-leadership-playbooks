# Disaster recovery test plan (template)

Copy and fill in before a planned failover and fail-back. The method behind it: [Running a full disaster recovery test](../case-studies/01-disaster-recovery-test.md). Record the outcome in the [test report](disaster-recovery-test-report.md).

The [recovery test kit](../kits/disaster-recovery-test/README.md) has a [filled example](../kits/disaster-recovery-test/example/plan-excerpt.md) and a script that works out the start-up order from the "Depends on" column and creates an empty time log.

| Field | Entry |
|---|---|
| Scope: in | |
| Scope: out, and why | |
| Date, start and end | |
| Time zone used in all logs | |
| Test lead | |
| Decision maker (may stop the test) | |
| Timekeeper | |
| Communicator | |
| Technical lead per area | |
| Supplier contacts | |

## Systems

List every system in scope in start-up order. Write "working" as a check a user would recognize, before the test starts.

| Start-up order | System | Owner | Depends on | "Working" means | Verifier | Target time to recover (RTO) | Target data loss (RPO) |
|---|---|---|---|---|---|---|---|
| | | | | | | | |

Check that the "Depends on" column covers: shared logins and databases, license servers, network routes and name services, identity and second factor, file paths and aliases, monitoring and logging.

## Network changes prepared

| Change at the recovery site (route, firewall rule, name record) | Prepared by | Reviewed by | How to undo it |
|---|---|---|---|
| | | | |

## Service accounts and licenses

Do not write passwords here; say where they are stored.

| Account or license | Used by | Works from the recovery site? Checked how | Owner |
|---|---|---|---|
| | | | |

## Communication plan

| When | To whom | Channel | Message | Sender |
|---|---|---|---|---|
| Before the test | | | | |
| Start | | | | |
| Problem or stop | | | | |
| End | | | | |

## Stop criteria and rollback decision

Stop the test if any of these is true:

- [ ] ______
- [ ] ______

Rollback decision point, time: ______  Decision by: ______  Criteria: ______

Rollback steps:

1.
2.
3.

## Ready to start (all must be true)

- [ ] Every system has an owner, a definition of working and a verifier
- [ ] Network changes reviewed
- [ ] Service accounts and licenses checked
- [ ] Current backup of the systems in scope taken, and a restore from it checked
- [ ] Replication state recorded before the failover: ______
- [ ] How writes on the normal site are stopped while the recovery site is live: ______
- [ ] Stop criteria and rollback steps agreed with the decision maker
- [ ] Everyone in the communication plan informed
- [ ] Place for evidence ready: ______

## Failover log

Fill in during the test, not afterwards.

| # | Step or system | Planned time | Actual start | Actual end | Result | Verifier | Evidence (screenshot or log) |
|---|---|---|---|---|---|---|---|
| | | | | | | | |

## Fail-back plan

| Field | Entry |
|---|---|
| Fail-back starts at the latest | |
| Data resynchronization: direction and method | |
| Data resynchronization: estimated time | |
| Check that data changed during the test is kept or discarded as agreed | |
| Decision maker for fail-back | |

| # | Step or system | Planned time | Actual start | Actual end | Result | Verifier | Evidence (screenshot or log) |
|---|---|---|---|---|---|---|---|
| | | | | | | | |

## After the test

- [ ] Every system verified again on the normal site
- [ ] Temporary network changes removed
- [ ] [Report](disaster-recovery-test-report.md) sent the same day
