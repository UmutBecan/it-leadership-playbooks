# Disaster recovery test: start-up order, and RTO and RPO achieved versus target

In what order do the servers start after a failover? Did the test meet the recovery time (RTO) and data loss (RPO) targets? Two small scripts answer this from two CSV files you keep yourself:

- `dr_order.py` turns a list of systems and what each depends on into a start-up and shutdown order. It also says whether each target is possible on paper.
- `dr_report.py` turns the time log of the test into a report: met, missed, and not proven.

```
git clone https://github.com/UmutBecan/it-leadership-playbooks
cd it-leadership-playbooks/kits/disaster-recovery-test/tools
python dr_report.py sample-dr-log.csv --declared 2026-11-14T09:00 --tz=+03:00
```

First lines of the output, and one of its tables. All sample data is invented:

```
RESULT: ERP missed its 120 min recovery target by 10 min. Not proven: Document archive.

Recovery time against target (Minutes after the declaration. "Usable" is the time the business check passed)
  System                    Target  Up   Usable         Difference  Result
  Network and name service  none    30   35                         No target
  Directory                 none    46   50                         No target
  Database                  none    82   90                         No target
  Mail                      240     69   75             165 under   Met
  Document archive          240     100  not confirmed              Not confirmed
  ERP                       120     122  130            10 over     Missed
```

The archive came up well inside its target, but nobody checked it, so it is not reported as met.

`python dr_order.py sample-systems-loop.csv`, a list that cannot work:

```
ORDER: NOT VALID, no order was made

  - Line 4: 'Directory' depends on 'name service', which is not in the list. Did you mean 'Name service'?
  - Loop: Virtualization host needs Name service needs Virtualization host. Nothing in it can start first. There may be more loops; fix this one and run again.
```

## What they do not check

- **Whether the log is true.** The report repeats what was written down. Late entries and missing evidence are listed, not corrected.
- **Whether the dependency list is complete.** A shared login or license server that nobody listed stays invisible. A server inventory export gives names only; people have to write the dependencies.
- **Real start times.** The longest chain is a lower bound. Waiting, decisions and repairs come on top.
- **Any live system.** The scripts start, stop and contact nothing. They have automated tests, but the printed order has not been tried on real virtual machines yet.

The list and the report describe your environment. Keep them out of public repositories, and keep a printed copy of the start-up order for a power failure.

## Use it for your own test

Python 3.10 or later, nothing to install. Keep both scripts in one folder. In PowerShell, write each command on one line.

1. **List the systems.** Copy [`sample-systems.csv`](tools/sample-systems.csv). Keep the column names. `System` and `Depends on` give an order; `RTO` and `Start minutes` are needed to check a target; separate several dependencies with `;`. The other columns are those of the [test plan](../../templates/disaster-recovery-test-plan.md), plus `Start minutes`.
2. **Get the order and close the gaps** before test day: `python dr_order.py systems.csv`. Add `--shutdown` for the reverse order.
3. **Create the empty time log:** `python dr_order.py systems.csv --log-template --output dr-log.csv`
4. **Fill in the log during the test.** `Actual end` is when the system came up. `Validated` is when a person confirmed that it works; write their name or role under `Verifier`. `Last good copy` is the newest data available at the recovery site.
5. **Make the report the same day:**

```
python dr_report.py dr-log.csv --declared 2026-11-14T09:00 --tz=+03:00 --systems systems.csv --markdown --output report.md
```

With `--systems`, the report also shows which steps set the finish time, how long each system waited, and any system missing from the log. Effects, owners and dates are left blank for you.

### Which step is worth shortening?

```
python dr_report.py dr-log.csv --declared 2026-11-14T09:00 --tz=+03:00 --systems systems.csv --what-if "Network and name service=10"
```

This recalculates every finish time with that step at 10 minutes and leaves the measured result unchanged. In the sample, the ERP goes from 130 to 105 minutes and would meet its target. `--what-if "Mail=5"` leaves the ERP at 130. A calculation is not a test, and the report says so. It also names any target the change would break.

If a system started before the system it depends on was ready, the log cannot show how a change would move it. The report then says "Not certain" instead of promising a result.

## The complete example

[`example/`](example/README.md) follows one invented test from the filled plan to the decision: [plan excerpt](example/plan-excerpt.md), [start-up order](example/startup-order.md), [time log](tools/sample-dr-log.csv), [report](example/report.md). The scripts wrote the order and the report.

[What belongs in the recovery plan and what in the continuity procedure](continuity-procedure-contents.md) covers the two documents a test should update.

## Rules

| Subject | Rule |
|---|---|
| Recovery time | From the declaration to `Validated`. A system that is up but not validated is "Not confirmed", or "Missed" if it was already late when it came up. |
| Verifier | A validation without a named verifier is not proof. The system is "Not confirmed", or "Missed" if it was late, and the first line of the report names it. |
| Column names | Capital letters and spaces do not matter; other spellings are not guessed. Every column that is not used is named near the top ("Columns not used"). |
| Missing columns | Without `Depends on` or `RTO`, `dr_order.py` reports a gap (code 1). Without `Result`, `Actual end`, `Validated`, `Verifier`, `RTO` or `RPO`, `dr_report.py` never gives code 0. The targets may stand in the log or in the system list. If you have no target of one kind, keep the column and leave it blank; the report then says that it was not checked. |
| Data loss | From `Last good copy` to the declaration. Blank is "Not measured", never zero. |
| Result column | Blank, OK, pass, passed, working and yes count as passed. Failed and not ok count as failed. Any other text, such as "skipped" or "partly", is not confirmed. |
| Targets | Minutes, `4h` or `0.5d`. If the log and the system list disagree, the list is used and the report says so. |
| Times | `2026-11-14 09:30`, with an offset or `--tz`. Other formats are refused unless you describe them: `--time-format "%d.%m.%Y %H:%M"`. A time that a clock change makes unclear is refused. |
| Time zones | `--tz=+03:00` works everywhere. Names such as `Europe/Istanbul` need the `tzdata` package on Windows. |
| Host column | If the host is also in the list, the system depends on it. A nearly matching name stops `dr_order.py`; any other unlisted host is shown as a gap. |
| Start rule | A system starts when everything it depends on has passed its check. It does not wait for the rest of the wave. |
| Outside the plan | `--assume-running "Internet line"` accepts a dependency or host that is not in the list. A name that looks like a listed system is refused. |
| Many systems | `--max-parallel 3` starts at most three at a time. Each wave then waits for the whole wave before it, and targets are checked against that slower order. |
| Names | Must match exactly. Near matches are suggested, never merged. |
| Files | Comma, semicolon or tab; UTF-8, or `--encoding cp1254` for files that are not UTF-8. Each file is tried as UTF-8 first, so the two files may differ. `--output` never overwrites a file. |
| One log per run | Keep the failover and the fail-back in separate logs. |

| Exit code | `dr_order.py` | `dr_report.py` |
|---|---|---|
| 0 | Valid order, no gaps | All targets met, and every system validated by a named verifier |
| 1 | An order, but with gaps in the plan | A target was missed or a system failed |
| 2 | No valid order | Not proven |
| 3 | Input error | Input error |

If a test has both a missed target and something not proven, the code is 1 and the first line names both.

## Related

- Method: [Running a full disaster recovery test](../../case-studies/01-disaster-recovery-test.md)
- Blank forms: [test plan](../../templates/disaster-recovery-test-plan.md) and [one-page report](../../templates/disaster-recovery-test-report.md)
- [Planned shutdown and startup](../../playbooks/planned-shutdown-and-startup.md)
- [Responding to an IT audit](../../case-studies/04-responding-to-an-it-audit.md), for following the actions until they are closed
