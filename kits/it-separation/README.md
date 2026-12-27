# IT separation workbook: transition service exit dates and extension cost

A business unit has been sold and the seller still runs some of its IT under a transition service agreement (TSA). This kit answers the questions that follow: which services can leave the seller by the end date, which dependency holds them back, what a delay costs, and when is the last day to ask for an extension.

**[Download the workbook](https://github.com/UmutBecan/it-leadership-playbooks/raw/main/kits/it-separation/it-separation-workbook.xlsx)** (xlsx, no macros). It opens with a completed example. Replace the yellow cells with your own data.

![The What-if slip sheet. Identity is ready 21 days late. Identity, ERP, file service and remote access leave on 2027-07-20, 20 days after the transition ends. The extension costs 22,500; keeping the date costs 9,000. Notice must be given by 2027-05-31. Payroll is in time with a small margin of 3 days.](../../docs/assets/it-separation-slip.png)

*Example data. Every name, date and amount on this page and in the files is invented.*

**What the example shows.** ERP is ready on 2027-06-01, but it needs identity, which is ready on 2027-06-15. With 14 days of validation it leaves on 2027-06-29, one day before the transition ends: in time, but marked as a small margin. If identity slips three weeks, four services are 20 days late and three of them bill an extra month with a 25% surcharge: 15,000 + 5,000 + 2,500 = 22,500. Extra help to keep the identity date costs 9,000, so it is the cheaper choice. Decide before 2027-05-31, the last day to give 30 days' notice.

## Limits

- **A general method, not legal advice.** Your agreement decides how notice, months and surcharges are counted. Read it before you use a date from here.
- **The extension cost is a general method too.** It counts the fee only: no staff time, business delay or penalties. It assumes that the money spent on keeping the date really keeps it.
- A dependency means "must be ready before validation can start". If a service must wait until the other one is *validated*, enter that later date.
- The seller has dependencies as well. Its own sign-in service, for example, usually has to run until the last service that uses it has left. Check that side by hand.
- Calendar days, not working days. Employee transfer, tax and competition questions are out of scope.
- The workbook holds 30 services, three dependencies each, in chains of up to 9 links. The script has no such limit.

## A blank is unknown

A blank or unmatched value is never read as zero or as "in time". It is named in its row and counted in the totals and in the verdict, for example `4 SERVICES LATE, 1 WITH UNKNOWNS`. If nothing is late but something is unknown, the verdict is `INCOMPLETE`.

- Type `0` when you mean zero, also for validation days, monthly cost and surcharge.
- A service that the seller does not provide needs the word `none` as its transition end. A blank there means "No end date" and makes the plan `INCOMPLETE`. `none` next to notice days, a cost or the decision Keep in transition is a contradiction and is flagged. If every service says `none`, nothing can be compared, and the verdict says so.
- A late service without a monthly cost shows "Cost unknown", never zero.
- When a transition end has passed, the service counts as unknown until its exit criteria are met and the seller's copy is removed. The same holds for a ready date in the past while exit criteria are open: confirm the date, or enter the new one.
- A blank dependency means "waits for nothing". The kit cannot tell this from a dependency you forgot.

## What is in the workbook

| Sheet | What it tells you |
|---|---|
| Service register | The only sheet with service data: decision, owner on each side, dependencies, exit criteria, and the terms of the transition service on the same row. Flags unknown names, duplicates, loops, missing values, values that are not allowed and a dependency on a retired service |
| Transition and exit | Earliest exit, days of margin or days late, months billed, extension cost, last day to ask, also for services with a small margin, and which service sets the date |
| What-if slip | The same after one service slips, and whether to pay for speed or for an extension. Says so when a notice date has passed or is unknown |
| Day 1 readiness | Ready or Not ready for the few services the new company cannot work without, with the blocking item. No percentage |
| Contracts and licences | Transfer, new contract or end; supplier consent, date, owner |
| Access | Who has access to which side, and what is past its end date |
| Decision log | The decision, the alternative and the reason |
| Calculation | How dependencies are followed, and whether every filled row was calculated. Nothing to fill in |

### Adding, removing and sorting rows

Every sheet is protected without a password. Only the yellow cells can be changed, and rows cannot be inserted or deleted.

- **Add a service:** type in the next empty yellow row. **Remove one:** clear its yellow cells.
- **Sort the register** with its filter arrows; whole rows move together. **Sort another list:** select the yellow rows from the first to the last yellow column, then Data > Sort. Day 1 readiness cannot be sorted, because it has calculated columns between the yellow ones.
- Copy and paste values. Do not cut or drag cells: the formatting and the lock move with them.
- If you unprotect a sheet and a filled row ends up outside the calculation, the headline says `INCOMPLETE: 1 SERVICE NOT CALCULATED`. If cells were moved or hold an error value, it says `CHECK INPUT`. A formula that you overwrite with a value is not detected.

## The same calculation as a script

For more services, or to keep the register in version control, use [`tools/exit_dates.py`](tools/exit_dates.py). Python 3.10+, standard library only; it reads one CSV and writes nothing.

```
git clone https://github.com/UmutBecan/it-leadership-playbooks
cd it-leadership-playbooks/kits/it-separation
python tools/exit_dates.py example-service-register.csv --as-of 2027-03-22 --slip "Identity=21" --keep-date-cost 9000
```

Output on the example register:

```
VERDICT: 4 SERVICES LATE
As of 2027-03-22. Case: Identity is ready 21 days later

Service            Earliest exit  Transition end  Margin  Days late  Months billed  Extension cost  Last day to ask  Extension                 Date set by
-----------------  -------------  --------------  ------  ---------  -------------  --------------  ---------------  ------------------------  -----------
Identity           2027-07-20     2027-06-30         -20         20              1               0  2027-05-31       Ask by this date          own date
Office network     2027-03-29     -                    -          -              -               -  -                No transition service     own date
Mail               2027-07-16     2027-07-31          15          0              0               0  2027-07-01       Not needed                Identity
ERP                2027-07-20     2027-06-30         -20         20              1          15,000  2027-05-31       Ask by this date          Identity
Invoice scanning   2027-07-13     2027-07-31          18          0              0               0  2027-07-01       Not needed                Identity
File service       2027-07-20     2027-06-30         -20         20              1           5,000  2027-05-31       Ask by this date          Identity
Remote access      2027-07-20     2027-06-30         -20         20              1           2,500  2027-05-31       Ask by this date          Identity
Payroll            2027-06-27     2027-06-30           3          0              0               0  2027-05-01       Not needed, small margin  own date
Phones             2027-05-05     2027-06-30          56          0              0               0  2027-05-31       Not needed                own date
Reporting archive  2027-05-24     2027-06-30          37          0              0               0  2027-05-31       Not needed                own date

Extension cost: 22,500
Next notice date: 2027-05-31 (70 days left)
No transition service, so no end date to meet: Office network
Small margin, 14 days or less: Payroll 3
Last day to ask for small-margin services: Payroll 2027-05-01
The slip adds 22,500 to the plan
Keeping the date costs less: 9,000 to keep it, 22,500 to extend, difference 13,500
```

- Leave out `--slip` to see the plan as written. `--markdown` gives a table for a report, `--json` feeds other scripts. Without `--as-of` it uses today.
- Exit codes: `0` everything leaves in time, `1` a service is late, `2` nothing is late but something is unknown or there is no end date to compare, `3` bad input.
- The CSV needs `service`, `ready_date` and `validation_days`. It also uses `depends_on` (names separated by `;`), `transition_end` (a date, or `none`), `notice_days`, `monthly_cost`, `surcharge_pct`, `min_extension_months`, `decision` (Copy, Rebuild, Keep in transition or Retire), `exit_criteria`, `criteria_met` and `seller_copy_removed` (Yes or No). Other columns are ignored, but a name that looks like a misspelled one, such as `transition end`, is refused. Write dates as `YYYY-MM-DD` and amounts without thousands separators; anything else is refused, not guessed. That includes `12.000`, which is twelve thousand in some countries and twelve in others: write `12000`.

## How the numbers are decided

- **Earliest exit** = the latest ready date of the service and everything it depends on, directly or through another service, plus its validation days.
- **Margin** = transition end minus earliest exit, in days. 14 days or less is marked as a small margin; below zero the service is late.
- **Months billed** = whole months after the end date needed to reach the exit, and never less than the minimum extension. An end date on the last day of a month stays on the last day of a month: from 30 June, one month covers up to 31 July.
- **Extension cost** = months billed x monthly cost x (1 + surcharge).
- **Last day to ask** = transition end minus notice days.
- A total that leaves out an unknown says "known part only", and the kit then refuses to compare the two choices.
- **Retired service**: its ready date means that nobody needs it any more. A service that depends on one is flagged, because the two contradict each other.

## Five rules behind it

1. Decide per service: copy, rebuild, keep in transition or retire. Write down who decided.
2. Inventory contracts and licences like systems.
3. Give every access across the two companies an end date.
4. Finish or restart open workflows before the switch.
5. Remove the seller's copy of the data, and sign it off.

The full method is in [IT separation for a divested asset](../../playbooks/it-separation-for-a-divested-asset.md).

## How it was checked

The tests compare the values stored in the workbook with the script and with a second calculation written separately. Optional tests fill the workbook in desktop Excel with random registers, registers with blanks and re-sorted registers, and compare the results with the script. They also insert and delete rows, type below the table, drag cells, and put text and error values in number cells (`tests/test_it_separation_excel*.py`). Not tested in LibreOffice or Google Sheets.

The workbook is generated by [`build/build_workbook.py`](build/build_workbook.py), for maintainers only: it needs Windows, Excel and openpyxl. You need none of these to use the kit.
