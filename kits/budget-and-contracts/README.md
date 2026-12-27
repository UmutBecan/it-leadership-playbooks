# Contract renewal dates, whole-term cost and IT budget variance

A contract that ends in December can need a decision in May. Notice days, offers, legal, finance and purchasing all come before the end date. This kit answers three questions with your own data:

1. Which contract must be decided now, and what happens if nobody acts?
2. Over the whole term, is it cheaper to stay, to renew smaller or to change provider?
3. Is an overspend caused by price, by volume or only by timing?

**Download:** [workbook (xlsx)](https://github.com/UmutBecan/it-leadership-playbooks/raw/main/kits/budget-and-contracts/budget-and-contracts.xlsx) · [filled decision paper (docx)](https://github.com/UmutBecan/it-leadership-playbooks/raw/main/kits/budget-and-contracts/renewal-decision-paper-example.docx) · [example contracts (csv)](https://github.com/UmutBecan/it-leadership-playbooks/raw/main/kits/budget-and-contracts/example-contracts.csv)

![Contracts sheet of the filled example. Nine invented contracts with end date, notice days and days needed to decide. The calculated columns show the notice deadline, the start date and the status: Hosting ends on 2027-12-31 but already shows Act now on 2027-05-10.](images/contracts.png)

All figures, services and dates are invented for the example.

## Without Excel

Python 3.10 or later, nothing to install:

```bash
git clone https://github.com/UmutBecan/it-leadership-playbooks
cd it-leadership-playbooks/kits/budget-and-contracts
python tools/contract_decision.py example-contracts.csv --as-of 2027-05-10
```

```
9 contracts on 2027-05-10: 1 notice passed, 2 act now, 2 prepare, 4 on track

STATUS          START BY    NOTICE BY   ENDS            A YEAR  SERVICE
Notice passed   2027-01-31  2027-04-01  2027-06-30       6,528  Endpoint protection (Security lead)
Act now         2027-05-05  2027-10-02  2027-12-31     240,000  Hosting (Infrastructure lead)
Act now         2027-05-08  2027-08-01  2027-09-30      15,456  Backup service (Infrastructure lead)
Prepare         2027-06-12  2027-08-01  2027-08-31       3,360  Service desk tool (Service desk lead)
Prepare         2027-06-18  2027-09-01  2027-10-31      23,400  Internet lines (Network lead)
On track        2027-08-29  2028-01-01  2028-03-31      28,800  Security monitoring (Security lead)
On track        2027-10-17  2027-12-01  2027-12-31       4,560  Printer service (Service desk lead)
On track        2027-11-02  2028-01-01  2028-01-31      18,691  Office licences, entity A (Service desk lead)
On track        2027-11-02  2028-01-01  2028-01-31       6,480  Office licences, entity B (Service desk lead)

WHAT TO DO
- Endpoint protection: notice was due 39 days ago. It renews at 6,920 a year unless the supplier agrees otherwise.
- Hosting: 145 days left to give notice, 150 needed to decide. If nobody acts, it renews at 259,200 a year.
- Backup service: 83 days left to give notice, 85 needed to decide. If nobody acts, the service ends on 2027-09-30.
- Service desk tool: start within 33 days. If nobody acts, it renews at 3,528 a year.
- Internet lines: start within 39 days. If nobody acts, it renews at 24,102 a year.

HOSTING: COST OVER 3 YEARS
                      YEAR 1     YEAR 2     YEAR 3   ONE-OFF  PARALLEL       TOTAL
Stay as is           259,200    279,936    302,331         0         0     841,467
Renew smaller        214,200    224,910    236,156    10,000         0     685,266
Change provider      190,000    199,500    209,475    70,000    64,800     733,775
Lowest over the term: Renew smaller.
Changing beats staying only below 7.99 months of parallel running (planned: 3).
  Running total falls below staying: in year 2.
Changing beats renewing smaller only below 0.75 months of parallel running (planned: 3).
  Running total falls below renewing smaller: not within 3 years.
```

For your own data, copy `example-contracts.csv`, replace the rows and leave out `--as-of` to use today. Columns from `term_years` on are optional: fill them for the contracts where you compare options. The script reads one file, writes nothing and uses no network. Exit code 0 means nothing to do yet, 1 means at least one contract needs action, 3 means an input error; so a scheduled job can use it as a reminder.

## What the example shows

- **The end date is the wrong date to watch.** Hosting ends on 2027-12-31. With 90 days' notice and 150 days for offers, approvals and preparation, the work must start by 2027-05-05.
- **The lowest yearly price is not the lowest cost.** The new provider asks 190,000 a year against 214,200 for a smaller renewal. After migration and three months of paying both, it costs 733,775 over three years against 685,266. It is still cheaper than staying as is, at 841,467.
- **Parallel running decides it.** Changing provider beats the smaller renewal only below 0.75 months of parallel running.
- **One overspend, two owners.** The licence line is 2,851.20 over for the year: 1,699.20 from price, which goes to the contract owner, and 1,152.00 from eight extra users, which goes to the department that asked for them.

## The workbook

| Sheet | What it gives you |
|---|---|
| Contracts | Notice deadline, start date, status, and next year's cost by month before and after the renewal |
| Budget | Plan by price and quantity, actuals by month, forecast with contract price changes |
| Variance | Price, volume and timing effect per line, to date and for the full year |
| Renewal options | Whole-term cost of three options, running total, break-even |
| Revisions | Approved changes to the plan, checked against the Budget sheet |
| One page | Total, forecast, five largest variances, contracts to start soon, decisions requested |

Every sheet has an empty copy with the same formulas, named "My contracts", "My budget" and so on. Type your settings in column D of the Read me sheet first, then fill the blue cells. There are no macros and no links to other files.

![One page for management from the filled example: budget 391,708, forecast 392,337, the five largest variances with cause and reason, five contracts that need a decision soon, the whole-term cost of three hosting options, and three decisions requested.](images/one-page.png)

## Rules it applies, and when to override them

| Rule | Override it when |
|---|---|
| Start by = end date - notice days - days needed to decide | The contract fixes notice to a month or quarter end: enter more notice days |
| Prepare = the start date is 60 days away or less | Your purchasing cycle is slower: change the setting |
| The current provider's increase applies from year 1, the new provider's quote is the year 1 price | The offer says otherwise: change "Increase already in year 1?" |
| Parallel running is paid to the current provider at the renewed price | The extension has its own price: overwrite the cell |
| A late start is timing, not a saving | The service was cancelled: record it under Revisions |
| Cost decides between the options | The cheaper option weakens recovery, security or the exit terms: say so in the paper and choose on that ground |

The [decision paper](https://github.com/UmutBecan/it-leadership-playbooks/raw/main/kits/budget-and-contracts/renewal-decision-paper-example.docx) shows how the figures become a request: the decision and its date, the cost of not deciding, four options with the reason for each, exit and data return, risks and approvals.

## Limits

- No tax, no currency conversion, no discounting of later years, no depreciation. Not accounting or legal advice.
- Notice days are calendar days until the supplier must have the notice. Read the contract for the form and the address.
- Only one renewal is applied per contract. After it, enter the new end date and the next price change.
- Prices and quantities are averages for the period. What they do not explain is shown as "Not explained", not hidden.
- The workbook holds up to 30 contracts and 25 budget lines, and compares up to 5 years. The script has no row limit and compares up to 10 years.
- Recalculated in Excel for Windows. Not tested in LibreOffice or Google Sheets.

## How it was checked

The workbook stores the results Excel calculated. `tests/test_budget_workbook.py` reads the input cells, calculates contracts, options, budget, variance and forecast again in Python and compares. The options and dates are also compared with the script.

Maintainers: the Office files are built from `build/example_data.py` with `build/build_kit.py` (openpyxl, python-docx, Windows with Excel). You do not need it to use the kit.

## Related

[Budget method](../../playbooks/it-budget-model.md) · [Supplier management](../../playbooks/vendor-management.md) · [Contract review checklist](../../templates/vendor-review-checklist.md) · [Reviewing a managed-services bill](../../case-studies/05-reviewing-a-managed-services-model.md)

Documents and Office files: CC BY 4.0. Code in `tools/` and `build/`: MIT.
