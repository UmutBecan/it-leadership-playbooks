# IT operations: daily, weekly, monthly

One page. Each row has one owner, a record that proves it was done, and a next step when it was missed. Rows marked **tool** are answered by [`daily_check.py`](README.md). The others need a person, because no e-mail can prove them.

Write a name in the owner column, not a team. The roles below are examples.

## Every working day, before 09:00

| Check | Owner | Evidence kept | If it was missed or failed |
|---|---|---|---|
| Run the check. Read **Missing** first. **tool** | Person on duty | The `--markdown` file, one per day | Two days not run: the backup person runs it with `--as-of` for each lost day |
| Every STOPPED, MISSED or NEVER SEEN report has a ticket. **tool** | Report owner in `expected.csv` | Ticket number next to the item | Look at the job itself, not at the mailbox. Job ran: repair the mail path. Job did not run: run it, then find out when it last did |
| SMALL reports opened and compared with the day before. **tool** | Report owner | Note in the ticket: what was left out | Treat it as a failed backup until the content is explained |
| Each group under **Act today** has a person, not each message. **tool** | Person on duty | Ticket per group, with the count | Still open on day 3: the service owner decides: fix, accept until a date, or change the alert |
| **Runs out or fills up**: every new notice opened, its date or percentage read by a person. **tool** for the list | Person on duty | The date in a ticket, then the printed line in `rules.csv` | No date in the mail: ask the vendor in writing |
| **Read yourself**: every group opened, then named in `rules.csv` or `expected.csv`, or given a ticket. **tool** for the list | Person on duty | An empty list, or a note per group | The list grows for a week: nobody reads it. Take one hour and name the harmless mail |
| NOT PROVEN lines cleared or accepted. **tool** | Person on duty | Reason written in the daily file | Export was old or too short: export again. Do not write "all good" on a day with exit code 2 |

## Every week, Monday

| Check | Owner | Evidence kept | If it was missed or failed |
|---|---|---|---|
| **Runs out or fills up**: every ticket has an owner and a date. **tool** for the notices | Infrastructure lead | Renewal or capacity ticket with the date | Under 7 days left: renew today, find the owner afterwards |
| Weekly configuration backups arrived, for every device in the inventory. **tool** for the arrival | Network engineer | File list compared with the inventory | Take a manual copy the same day. A new device missing from the list gets a row in `expected.csv` |
| **Still open, quiet**: each item is confirmed as solved by looking at the system. **tool** for the list | Service owner | Note in the ticket: who looked, and when | Reopen it under Act today. No news is not a recovery |
| **Repeated noise**: the largest group is fixed or its alert is changed | Service owner | Change record, or a new row in `rules.csv` | The same group on top three weeks running goes to the monthly review |
| New `info` rows in `rules.csv` read by a second person. **tool** for the suggested lines | Service owner | The changed file, with a date | A row that hides a failure: remove it, and add the wording to an `alert` row the same day |

## Every month, first week

| Check | Owner | Evidence kept | If it was missed or failed |
|---|---|---|---|
| Restore one file and one system or database from backup, and have its user confirm the content | Backup owner | What was restored, from which date, how long it took, who confirmed | A failed restore is an incident, whatever the reports say. Use the [recovery test plan](../../templates/disaster-recovery-test-plan.md) |
| `expected.csv` compared with the list of jobs and systems | Infrastructure lead | The changed file, with a date | A job without a row is not watched. Remove rows of retired systems, so the list stays believed |
| Stop one report on purpose, and see that it shows as missing after its grace time | Person on duty | The daily file of that day | It did not show: the pattern is too wide. Another message is matching it |
| Used capacity written down for every volume that sent a quota notice | Infrastructure lead | Used percentage at month end | Growth that reaches the limit before the next order can arrive: order now |
| Share of working days on which the check was run | IT manager | Count of daily files against working days | Under 90 percent: the routine depends on one person. Name a backup person |

The last row is a suggested target, not a standard. For the wider daily routine (security alerts, service desk, endpoints), see the [daily operations checklist](../../playbooks/daily-operations-checklist.md).
