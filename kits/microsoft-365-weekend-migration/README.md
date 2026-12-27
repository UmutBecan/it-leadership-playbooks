# Microsoft 365 Weekend Migration Kit

One entry page for planning a mail and file move to Microsoft 365 over a single weekend. Four plain templates, in the order you use them, plus one method note. No organization data; adapt and reuse.

## Use this when

- You are an IT manager, or an MSP engineer, moving a group of users to a Microsoft 365 tenant from another hosted mail and file suite.
- The business gave you one fixed window (for example Friday evening to Monday morning) and the rule that nobody loses mail or files.
- You need a runbook, a go/no-go rule and a user notice by the end of the week, not a framework to study.

Not for: very large migrations that need several waves over months. For those, start from the [project migration method](../../playbooks/project-migration-method.md).

## The path at a glance

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="../../docs/assets/weekend-migration-narrow-dark.svg">
  <source media="(max-width: 600px)" srcset="../../docs/assets/weekend-migration-narrow-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/assets/weekend-migration-dark.svg">
  <img alt="Days before: fill in the business-unit tolerance matrix, compare the old and the new service with the parity checklist, time a rehearsal, run window_plan.py to see whether the data fits the window and when the latest go or no-go time is, tell users twice, and fill in the cutover runbook. In the window: move mail and files in batches and verify them, then one named person decides. Go: switch the MX record and support users. No-go: roll back to the old service." src="../../docs/assets/weekend-migration-light.svg" width="880">
</picture>

## First minute

1. Open the [cutover runbook template](../../templates/cutover-runbook-template.md) and copy it.
2. Fill in the header table and the point-of-no-return line first. Everything else follows from those.

## Copy before the weekend

If your migration tool supports incremental sync, start the mail batches and file copies days before the window, while MX still points to the old service. Then only the changes have to move in the window. In that case give `window_plan.py` the size still to be copied in the window, not the full mailbox and drive sizes.

## Check file shares before you plan

If files move from a Windows file share, run [`Test-ShareForSharePoint.ps1`](file-share-check.md) first. It lists the paths and names SharePoint and OneDrive refuse, and shows size and age for each top-level folder so owners can leave old data out. The size that remains is the `drive_gb` for `window_plan.py` below.

## Mail records before and after the MX change

The [cutover runbook](../../templates/cutover-runbook-template.md) has a block named "Mail moves only": what to prepare in DNS before the window, and what to check after the MX change. Some of it depends on the migration method, so read the Microsoft page for yours:

- [IMAP migration from Gmail](https://learn.microsoft.com/en-us/exchange/mailbox-migration/migrating-imap-mailboxes/migrate-g-suite-mailboxes): moves mail only, not calendars or contacts. Microsoft wrote this page for consumer Gmail accounts; from Google Workspace, use the Google Workspace batch below. The page recommends an MX TTL of 3,600 seconds or less before the migration starts, and says to wait at least 72 hours after the MX change before you delete the batch.
- [Completing a Google Workspace batch](https://learn.microsoft.com/en-us/exchange/mailbox-migration/completion-gspace-migration-batch-neweac): completion runs one more incremental sync and forwards mail from Google Workspace to Microsoft 365. Because it changes where mail goes, set the batch to complete manually and complete it after the go decision. If you roll back later, remove that forwarding too; changing MX back does not. Assign the Exchange license only after the batch has started, and within 30 days.
- [DKIM for your own domain](https://learn.microsoft.com/en-us/defender-office-365/email-authentication-dkim-configure): Microsoft 365 needs two CNAME records per sending domain. Take the values from your own tenant.

To check the published records from outside: `npx github:UmutBecan/security-operations-toolkit mail yourdomain.com` (Node.js 20 or later and Git).

## Plan the window in one command

[`tools/window_plan.py`](tools/window_plan.py) answers the question you cannot answer by feel before Friday: does the data fit the window, which batch runs when, and by what time must the go/no-go decision be made. Python 3.10+, standard library only. Get the files first:

```bash
git clone https://github.com/UmutBecan/it-leadership-playbooks
cd it-leadership-playbooks/kits/microsoft-365-weekend-migration
```

The tool reads a CSV of mailboxes and drives (`id,business_unit,mailbox_gb,items,drive_gb`), the [tolerance matrix](../../templates/business-unit-tolerance-matrix.csv) (tier, wave and maximum outage per unit), and your own numbers.

**The throughput numbers must come from your own rehearsal.** The tool has no built-in speed and quotes no vendor figure. Run a timed rehearsal with a representative sample, at the concurrency you intend to use on the night, and pass the measured aggregate GB/hour for mail and for files. The 10 and 20 below are placeholders for the sample, not a benchmark and not a Microsoft number.

```
python tools/window_plan.py tools/sample-mailboxes.csv \
    --tolerance ../../templates/business-unit-tolerance-matrix.csv \
    --window-start 2026-11-20T18:00 --window-end 2026-11-23T06:00 \
    --mail-gb-per-hour 10 --files-gb-per-hour 20 --concurrency 4 \
    --safety-margin-pct 20 --dns-ttl-min 30 \
    --validation-min 240 --rollback-min 60
```

In PowerShell, put the command on one line without the `\` characters.

Output of that command on the synthetic sample (`tools/sample-mailboxes.csv`, invented ids and sizes), run from this directory:

```
VERDICT: FITS

Window:            2026-11-20 18:00 -> 2026-11-23 06:00 (60.0 h)
Data:              16 mailboxes/drives, 125.0 GB mail, 400.8 GB files
Transfer:          38.28 h, ends 2026-11-22 08:16
Validation ends:   2026-11-22 12:16
Latest go/no-go:   2026-11-23 04:30  (window end - rollback - DNS TTL)
Slack:             16.22 h (required for FITS: 7.66 h)

Batches (business-unit priority, then size):
  1. HR: 6 items, 33.2 GB mail, 78.0 GB files, 2026-11-20 18:00 -> 2026-11-21 08:00
  2. Finance: 10 items, 91.8 GB mail, 322.8 GB files, 2026-11-20 20:28 -> 2026-11-22 08:16
```

Add `--markdown` for a table to paste into the runbook (or `--json` for scripts). The same run:

```
**Verdict: FITS** | Window 2026-11-20 18:00 to 2026-11-23 06:00 | Latest go/no-go: **2026-11-23 04:30** | Slack 16.22 h

| # | Business unit | Items | Mail GB | Files GB | Start | End |
|---|---|---|---|---|---|---|
| 1 | HR | 6 | 33.2 | 78.0 | 2026-11-20 18:00 | 2026-11-21 08:00 |
| 2 | Finance | 10 | 91.8 | 322.8 | 2026-11-20 20:28 | 2026-11-22 08:16 |

Transfer ends 2026-11-22 08:16; validation ends 2026-11-22 12:16.
```

Exit codes: `0` FITS, `1` AT RISK, `2` DOES NOT FIT, `3` bad input (for example zero throughput or a missing column). A script can therefore stop a plan that does not fit.

How the numbers are decided:

- **Order.** Units sort by wave, then by tier with the most tolerant first (T3 down to T0), both from the tolerance matrix, then by unit name, then largest item first. With several lanes, items of different units can overlap. A unit without a tier or a wave runs after those. A unit missing from the matrix runs last and the verdict is at best AT RISK. A unit with several service rows is planned by its strictest row: the lowest tier, the smallest maximum outage and the latest wave found in any of them. Remove rows for services that do not move in this window from the copy you give the tool. The matrix's `Example:` prefix is ignored when matching names.
- **Latest go/no-go = window end - rollback duration - MX TTL.** After that time a rollback can no longer finish, and the old MX value could not be back in resolvers' caches, before the window ends. Transfer plus validation must end before it; the gap is the slack.
- **Verdict.** DOES NOT FIT: negative slack, a window shorter than validation + rollback + TTL, or one item alone longer than the window. AT RISK: slack under the safety margin (a percentage of transfer time), a unit not in the matrix, a tier or wave that is blank or cannot be read (write tiers as T0 to T3, waves as whole numbers), a tier T0 unit in the plan (it needs a parallel run, not a cutover window), or a rollback (rollback time + TTL) longer than a unit's maximum outage. Otherwise FITS.

**Feeding the runbook.** Copy the `Latest go/no-go` time into the [cutover runbook](../../templates/cutover-runbook-template.md) line `Point of no return` as the hard limit for `Time:`, name the decision maker in `Decision by:`, and paste the `--markdown` table under the steps. Most teams will set the working decision time earlier than the computed latest time; the tool tells you where the cliff is, not where you want to stand.

What the tool does **not** model:

- Microsoft service throttling, tenant or mailbox limits, and anything else that changes speed during the night. It uses one constant rate per kind of data.
- Network variance, source-side load, retries, and per-item overhead (the `items` column is only totalled; large counts of small items can run slower than the GB figure suggests).
- Mail and files running as a single sequence per item; real tools may run them in parallel or in separate passes.
- Delta (incremental) synchronization, pre-seeding before the window, or work that happens outside the window.
- Concurrency effects: the rates are treated as the aggregate measured at your stated concurrency and divided equally across lanes.
- The business outage of the MX switch itself. The maximum outage in the matrix is compared only with the rollback exposure (rollback time + TTL).

Treat the verdict as arithmetic on your rehearsal numbers, not a guarantee.

## Decision, validation, rollback (read before the cutover)

These come before the case study on purpose. The MX record change is the moment mail starts flowing to the new suite; decide what "stop" means before you get there.

| | What to write down | Where it lives in the kit |
|---|---|---|
| **Decision** | One named person makes the go/no-go call. Name them and the time in the runbook header. | Runbook: "Change approver / decision maker", "Point of no return" |
| **Validation step** | Before the MX change: counts, sizes and permissions checked, and a smoke test with named users from several business units. | Runbook steps 4, 5 and 6; [parity checklist](../../templates/parity-checklist.md) |
| **Rollback condition** | Set the criteria and a point-of-no-return time before the window opens. If a criterion is missed, roll back; do not extend hoping. | Runbook: "Point of no return", "Rollback steps"; [project migration method](../../playbooks/project-migration-method.md) |

Go/no-go before the MX cutover. Suggested criteria to adapt (these are template guidance, not results from a past project). Go only if all are true:

- [ ] Parity checklist complete and the rehearsal done and timed
- [ ] Test accounts sent and received mail on the new side
- [ ] Largest mailboxes checked against size and archive limits
- [ ] Final backup taken and the restore point recorded
- [ ] Rollback steps written, reviewed, and the DNS change can be reverted by a named person
- [ ] Users told twice, and the help channel is staffed

No-go (roll back, or do not start) if any is false at the decision time written in the runbook. Roll back before the point of no return; after it, you carry on forward and use the known-issue notes.

Source of the method: [Weekend mail and file migration](../../case-studies/09-weekend-mail-and-file-migration.md). It states the five requirements agreed up front, a Friday-to-the-following-week schedule, four surprises (archive limits, leftover test data, provider notifications, lost sharing links) and a closing checklist. It reports no numbers, so this kit adds none. In that move the DNS change came on Friday evening and mail caught up over the weekend; personal files went to a company file server the following week. This kit instead validates first and changes MX after the go decision, and it can plan files inside the window. If your files move later, set `drive_gb` to 0 and plan them separately.

## The four templates, Friday to Monday

| When | Template | Use |
|---|---|---|
| Days before | [Business-unit tolerance matrix](../../templates/business-unit-tolerance-matrix.csv) | Record each unit's maximum outage, blackout dates and decision contact. The strictest unit sets your rollback criteria. |
| Days before | [Parity checklist](../../templates/parity-checklist.md) | Compare old and new point by point: certificates, names, network, mail relay, integrations, monitoring, backup. |
| Twice: early notice and reminder | [User announcement](../../templates/user-announcement-template.md) | Window, what is unavailable, what users must do, what changes, where to get help. Say plainly that old sharing links stop working. |
| Friday evening to Monday | [Cutover runbook](../../templates/cutover-runbook-template.md) | Entry criteria, timed steps, point of no return, rollback steps, hypercare. |

## Next step

Adapt the templates to your tenant and your window. Keep one shared migration table (user, mailbox status, drive status, device status, open problem) as the single source of truth, as the case study describes.

For advice or a review of your plan, message me on [LinkedIn](https://www.linkedin.com/in/umutbecan) (see the root [README](../../README.md) for the author).

Related: [mail and collaboration migration playbook](../../playbooks/mail-and-collaboration-migration.md), [migration project catalog](../../playbooks/migration-project-catalog.md). Turkish overview: [README.tr.md](../../README.tr.md).
