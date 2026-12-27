# Example: one recovery test from plan to decision

*Everything here is invented: systems, times, targets and results.*

1. **Plan.** The [plan excerpt](plan-excerpt.md) lists six systems. The same list as a file: [`sample-systems.csv`](../tools/sample-systems.csv).
2. **Order.** `dr_order.py` wrote the [start-up order](startup-order.md). It shows two warnings before test day: the ERP has only 5 minutes to spare on paper, and the document archive has no verifier. In this example the team went ahead without fixing either.
3. **Log.** The [time log](../tools/sample-dr-log.csv) was filled in during the test.
4. **Report.** `dr_report.py` wrote the [report](report.md). The ERP missed its target by 10 minutes, and the archive is not confirmed.

## The calculation by hand

The ERP waits for the database, the database for the directory, and the directory for the network. Each step includes its check.

| Step | Planned | Measured | Network changes prepared beforehand |
|---|---|---|---|
| Network and name service | 20 | 35 | 10 |
| Directory | 15 | 15 | 15 |
| Database | 40 | 40 | 40 |
| ERP | 40 | 40 | 40 |
| **ERP usable after** | **115** | **130** | **105** |
| Target | 120 | 120 | 120 |

Mail is on its own path after the directory and was usable after 75 minutes. Making mail faster changes nothing for the ERP.

## Decision requested from management

- **Approve:** prepare and review the network changes before a disaster, so that this step takes 10 minutes instead of 35. Then repeat the test.
- **Why this step:** it is the only step on the ERP path that ran over its plan, and preparing it saves 25 minutes. That leaves 15 minutes to spare for the ERP.
- **Not now:** faster storage. The database step ran to plan, and a 10-minute gain there would only just reach the target.
- **Also needed:** a named verifier for the document archive, and its last good copy recorded. Until then, nobody can say that the archive is recoverable.
- **If nothing changes:** the business accepts a recovery time of 130 minutes or more for the ERP, and says so in writing.

## Make the files again

Run from [`tools/`](../tools/):

```
python dr_order.py sample-systems.csv --markdown
python dr_report.py sample-dr-log.csv --declared 2026-11-14T09:00 --tz=+03:00 --systems sample-systems.csv --what-if "Network and name service=10" --title "Disaster recovery test report (invented example)" --markdown
```
