# Cutover runbook

| Field | Entry |
|---|---|
| Service and wave | |
| Window (start - end) | |
| Strictest unit and tolerance | |
| Change approver / decision maker | |
| Incident lead / communications lead | |

## Entry criteria (all must be true)
- [ ] Parity checklist complete
- [ ] Rehearsal done and timed
- [ ] Final backup taken and restore point recorded
- [ ] Users informed twice; help channel staffed
- [ ] Rollback steps reviewed

## Steps

| # | Step | Owner | Planned start | Planned duration | Actual start | Actual end | Result |
|---|---|---|---|---|---|---|---|
| 1 | Announce start, freeze changes | | | | | | |
| 2 | Make source read-only / stop writes | | | | | | |
| 3 | Final synchronization | | | | | | |
| 4 | Verify counts, sizes, permissions | | | | | | |
| 5 | Smoke test on the new side with named users from several units | | | | | | |
| 6 | Go / no-go decision | | | | | | |
| 7 | Switch (routing, namespace, DNS, trunks) | | | | | | |
| 8 | Check after the switch: real traffic reaches the new service | | | | | | |

## Mail moves only
Delete this block if no mailboxes move.

Before the window:
- [ ] MX record TTL lowered to 3600 seconds or less, at least one old TTL period before the window
- [ ] Current MX, SPF, DKIM, DMARC and Autodiscover values written down for rollback
- [ ] One SPF record that includes the new service and still includes every other service that sends for the domain
- [ ] DKIM records for the new service ready, and who switches signing on: ______
- [ ] License plan checked against the migration method: some methods assign licenses only after the batch has started
- [ ] Checked whether completing the migration batch also changes mail forwarding; if it does, the batch is set to complete manually, after the go decision

After the MX change:
- [ ] Test message sent outside the organization; SPF, DKIM and DMARC results read in its headers
- [ ] Mail that still reaches the old service has a route to the new one: either the sync keeps running, or the old service forwards
- [ ] That route stays in place for at least 72 hours after the MX change. If it is the sync, the migration batch is deleted only after a sync that is later than the last mail delivered to the old side
- [ ] Autodiscover points to the new service

## Point of no return
Time: ______  Decision by: ______  Criteria: ______

## Rollback steps
1.
2.
3.

Mail moves only:
- [ ] Any forwarding from the old service to the new one is removed for every user by: ______ (completing a Google Workspace migration batch adds it)
- [ ] Mail already delivered to the new service after the switch is copied back by: ______

## After the window
- [ ] Hypercare staffed; first-day issue list owner named
- [ ] Old service kept read-only until: ______
- [ ] Review meeting scheduled
