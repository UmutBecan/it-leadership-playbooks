# Support team week: capacity and coverage

Does this week's IT support work fit the people who are here? If not, how much backlog is added, and is it better to move project work, bring in help or let tickets wait? This kit answers that from three short lists, for service desk and IT support teams. It also shows which critical task depends on one person, or on somebody who is on leave.

**Download the workbook: [support-team-week.xlsx](support-team-week.xlsx).** No macros, no add-ins. Or run the script with Python 3.10 or later, without other packages:

```
git clone https://github.com/UmutBecan/it-leadership-playbooks
cd it-leadership-playbooks/kits/support-team-week
python tools/week_plan.py sample --backlog 45 --external-hours 16
```

Output for the sample. All figures are an invented example.

```
RESULT: DOES NOT FIT, 15.5 h short

Hours for support  84.0 = 160.0 contract - 40.0 leave - 12.0 meetings - 24.0 project
Work this week     99.5 = 77.5 tickets + 22.0 scheduled
Tickets waiting    45 now, 75 at the end of the week (+30), 31.0 minutes each on average
Clearing them      the 45 now, this week's hours: it does not shrink
                   the 75 left, next week's hours: 1.9 weeks

Which assumption matters most (each one moved by 20%, alone)
                                                 effect    zero at
  User requests: number or minutes each          +/-8.0       -39%
  Incidents: number or minutes each              +/-7.5       -41%
  Project hours                                  +/-4.8       -65%
  New starter set-up: number or minutes each     +/-2.4  not alone
  Meetings and administration share              +/-2.4  not alone
  Routine checks: number or minutes each         +/-2.0  not alone
  No single 20% change makes the week fit.

Options                                       this week        next week
                                              hours waiting    hours waiting
  Accept the backlog and tell users           -15.5      75    +20.5      35
  Move this week's project work to next week   +8.5      29     -3.5      35
  Bring in 16.0 external hours                 +0.5      44    +20.5       4
  To close the gap this week: move 15.5 of the 24.0 project hours, or add 15.5 hours of help.

Critical tasks at risk this week
  Restore files from backup: nobody here can do it (away: Technician D)
  Change call routing on the phone system: only Technician B is here
```

"Zero at" is how far that one assumption must move before hours and work are equal.

The same week in the workbook:

![Result sheet of the example week: the work does not fit, 15.5 hours short, tickets waiting rise from 45 to 75, three options compared, the assumptions that matter most, and two critical tasks at risk](result-sheet.png)

## Not for ranking people

This kit plans team hours. **It must not be used to rank, rate or compare people.** It takes no tickets per person, no speed and no rating. The only figures for a person are planned hours: contract, leave, meetings and project work. A mark in the skills list means "can do this task without help", nothing more.

Leave is personal data. Use roles or labels instead of names, keep your copy private and never write the reason for leave.

## What the example shows

- The team is 15.5 hours short, so 30 tickets are added to the queue.
- Moving the project work solves this week, but next week is then short. After two weeks the backlog is the same as when you accept it now. Moving work adds no hours; it changes who waits, and when.
- User requests are the assumption to check first. No single 20% error changes the answer.
- One critical task has nobody here this week. Hours alone would not show that.

## Use your own week

In the workbook, clear the yellow cells and fill in yours. It holds 10 people, 12 types of work and 15 tasks. The script has no such limit; copy the `sample` folder and change the files:

| File | Columns |
|---|---|
| [people.csv](sample/people.csv) | person, contract, leave and project hours, meetings and administration as a percentage of the hours here; leave and project hours for next week |
| [demand.csv](sample/demand.csv) | work type, `queue` or `scheduled`, number per week, minutes each |
| [skills.csv](sample/skills.csv) | task, critical (yes or no), one column for each person with an `x` |

**An empty figure is unknown, not zero.** Write `0` when there is none. The script names the empty cell and gives no result. The workbook says `CHECK INPUT` instead of a verdict, shows `Unknown` in every figure that depends on the cell, and says which sheet to correct. If you run the script without `--backlog`, it still answers whether the week fits, and shows waiting tickets as a minimum (`>=30`).

**People are matched by name, not by order.** The names at the top of the Coverage sheet, or the columns of `skills.csv`, must be the same as the names in the people list. If you replace somebody, change the name in both places and check that person's marks. A name without a match is reported and there is no verdict until you correct it.

**Use only the yellow rows.** The sheets are protected without a password, so rows cannot be added or deleted and formulas cannot be overwritten. If you unprotect a sheet (Review, Unprotect Sheet), the workbook still compares the rows you filled in with the rows it calculated. When a row is added, deleted or written outside the list, or a cell holds an error value, Result says `CHECK INPUT` and names the sheet, for example `Demand: 5 rows filled, 4 calculated: use yellow rows`. Copy cells, or paste values; do not cut or drag them.

**To sort a list,** first select all its yellow cells: `A5:G14` on People, `A5:D16` on Demand or `A6:L20` on Coverage. Then choose Data, Sort, and clear "My data has headers". Excel refuses to sort when the selection includes other cells.

List at least one `queue` row with a number and minutes, and at least one task. The kit needs the minutes to turn hours into tickets.

Files saved by Excel with semicolons and decimal commas are accepted. In such a file, `1.200` could mean 1200 or 1.2, so the script stops and asks you to write it without a thousands separator. The same rule holds for `--backlog` and `--external-hours`. `--swing 30` moves each assumption by 30% instead of 20%, `--markdown` prints a table to paste, and `--json` gives all figures.

Exit codes: `0` fits, `1` tight (one assumption alone can change the answer) or a critical task without two people here, `2` does not fit, `3` input error.

## How it is calculated

- Hours for support = (contract - leave) x (1 - meetings share) - project hours, added up for the team.
- Hours of work = number x minutes / 60. Scheduled work is done first; tickets get the hours that are left.
- When scheduled work alone needs more than the hours for support, the rest is not done and is not part of the ticket figures. The script and the Result sheet then show it for each option, in hours over the two weeks.
- Tickets added = hours short x 60 / average minutes per ticket.
- Weeks to clear, with next week's hours = tickets left at the end of this week / tickets the spare hours of next week can take.
- Next week uses its own leave and project hours, and the same demand as this week.

## What it does not show

- **Waiting time.** It works with weekly totals. A week that fits can still have a bad Monday.
- **Live phone calls.** It is for tickets that can wait. Calls need a call-centre staffing method.
- **Who can take which ticket.** Hours are added up as if everyone can take every ticket. The skills list covers only the tasks you write in it.
- **Errors that share a cause.** Each assumption moves alone. In the example, if all ticket handling times are 20% too high, the gap closes completely.
- **Days of leave.** When everyone who can do a task has some leave, it says so. You compare the days.
- **Working days of part-time staff.** Two part-time people count as two people here, also when they never work on the same day. Check this yourself.
- **Outside help at work.** External hours count as full hours from the first day, without time for access or hand-over.
- **Cost.** The options are compared in hours and tickets, not money.

Take handling minutes from your own ticket records. The minutes in the sample are not a benchmark.

## Checked with

The workbook results were calculated by desktop Excel 2021 on Windows and compared with the script and with a calculation by hand in [the tests](../../tests/test_support_team_week.py). [More tests](../../tests/test_support_team_week_unknowns_excel.py) empty, misspell or reorder one input at a time and check that the workbook does not give a verdict it cannot support. [A third set](../../tests/test_support_team_week_rows_excel.py) inserts, deletes, moves and sorts rows in Excel, with and without the protection. Other spreadsheet programs were not tested. [`build/`](build/) holds the script that makes the workbook; you need it only to change the design.

Related: [ITSM and service desk](../../playbooks/itsm-and-service-desk.md), [IT KPI catalog](../../playbooks/it-kpi-catalog.md).
