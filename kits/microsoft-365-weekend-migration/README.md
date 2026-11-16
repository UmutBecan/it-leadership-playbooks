# Microsoft 365 Weekend Migration Kit

One entry page for planning a mail and file move to Microsoft 365 over a single weekend. Four plain templates, in the order you use them, plus one method note. No organization data; adapt and reuse.

## Use this when

- You are an IT manager, or an MSP engineer, moving a group of users to a Microsoft 365 tenant from another hosted mail and file suite.
- The business gave you one fixed window (for example Friday evening to Monday morning) and the rule that nobody loses mail or files.
- You need a runbook, a go/no-go rule and a user notice by the end of the week, not a framework to study.

Not for: very large migrations that need several waves over months. For those, start from the [project migration method](../../playbooks/project-migration-method.md).

## First minute

1. Open the [cutover runbook template](../../templates/cutover-runbook-template.md) and copy it.
2. Fill in the header table and the point-of-no-return line first. Everything else follows from those.

## Decision, validation, rollback (read before the cutover)

These come before the case study on purpose. The MX record change is the moment mail starts flowing to the new suite; decide what "stop" means before you get there.

| | What to write down | Where it lives in the kit |
|---|---|---|
| **Decision** | One named person makes the go/no-go call. Name them and the time in the runbook header. | Runbook: "Change approver / decision maker", "Point of no return" |
| **Validation step** | Before the MX change: counts, sizes and permissions checked, and a smoke test with named users from several business units. | Runbook steps 4, 6 and 7; [parity checklist](../../templates/parity-checklist.md) |
| **Rollback condition** | Set the criteria and a point-of-no-return time before the window opens. If a criterion is missed, roll back; do not extend hoping. | Runbook: "Point of no return", "Rollback steps"; [project migration method](../../playbooks/project-migration-method.md) |

Go/no-go before the MX cutover. Suggested criteria to adapt (these are template guidance, not results from a past project). Go only if all are true:

- [ ] Parity checklist complete and the rehearsal done and timed
- [ ] Test accounts sent and received mail on the new side
- [ ] Largest mailboxes checked against size and archive limits
- [ ] Final backup taken and the restore point recorded
- [ ] Rollback steps written, reviewed, and the DNS change can be reverted by a named person
- [ ] Users told twice, and the help channel is staffed

No-go (roll back, or do not start) if any is false at the decision time written in the runbook. Roll back before the point of no return; after it, you carry on forward and use the known-issue notes.

Source of the method: [Weekend mail and file migration](../../case-studies/09-weekend-mail-and-file-migration.md). It states the five requirements agreed up front, a Friday-to-the-following-week schedule, four surprises (archive limits, leftover test data, provider notifications, lost sharing links) and a closing checklist. It reports no numbers, so this kit adds none.

## The four templates, Friday to Monday

| When | Template | Use |
|---|---|---|
| Days before | [Business-unit tolerance matrix](../../templates/business-unit-tolerance-matrix.csv) | Record each unit's maximum outage, blackout dates and decision contact. The strictest unit sets your rollback criteria. |
| Days before | [Parity checklist](../../templates/parity-checklist.md) | Compare old and new point by point: certificates, names, network, mail relay, integrations, monitoring, backup. |
| Twice: early notice and reminder | [User announcement](../../templates/user-announcement-template.md) | Window, what is unavailable, what users must do, what changes, where to get help. Say plainly that old sharing links stop working. |
| Friday evening to Monday | [Cutover runbook](../../templates/cutover-runbook-template.md) | Entry criteria, timed steps, point of no return, rollback steps, hypercare. |

## Next step

Adapt the templates to your tenant and your window. Keep one shared migration table (user, mailbox status, drive status, device status, open problem) as the single source of truth, as the case study describes.

For advice or a review of your plan, contact: destek@korantix.io (see the root [README](../../README.md) for the author).

Related: [mail and collaboration migration playbook](../../playbooks/mail-and-collaboration-migration.md), [migration project catalog](../../playbooks/migration-project-catalog.md). Turkish overview: [README.tr.md](../../README.tr.md).
