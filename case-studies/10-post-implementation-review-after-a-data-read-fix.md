# Method note 10: A post-implementation review after a database read fix

*Written from my own experience of reviewing a fix to a small hosted product. No organization, customer or date is described. The numbers are the measured ones.*

## The situation

A small web product on a managed PostgreSQL service was using far more outbound data (egress) than its plan allowed. A review of the database statistics pointed at one table that a status page read in full on many requests. The fix changed the code so that page read only the rows it needed and went live as one release.

A release going live is not the end of the change. The question that matters is whether the thing you wanted to change actually changed. A post-implementation review (PIR) is the short, written answer to that question.

## What I decided to measure before looking

The hypothesis was specific: after the release, full-table scans of that table should stop. I wrote the expected result next to each counter before reading any value, so I could not talk myself into a pass afterwards.

| Counter | What it shows | Expected after the fix |
|---|---|---|
| sequential scans | whole-table reads | no increase |
| rows read by sequential scans | volume of those reads | no increase |
| index scans per hour | normal, targeted reads | steady |
| rows updated per hour | how much the job writes | steady |
| egress per day (billing) | the original problem | falling |

I read the cumulative counters at three points: just before the review window, a few hours later, and about a day later. Counters only grow, so the useful number is the difference between two readings divided by the hours between them.

## What the numbers said

- Sequential scans: **0 new** across the whole window. The rows read by sequential scans also did not move. The full reads had stopped.
- Updates per hour: about 417 in the first window and about 419 in the last. Steady.
- Index scans per hour: about 1,660 and about 1,760. Steady.
- Rows fetched through the index per hour: about 24,000 and about 26,600. Steady, not growing. I had not written an expected value for this counter, so I could not say whether it was high or low (see the lessons below).
- Egress per day: **not measured.** The token I had could not read the usage analytics (a 403).

## How I wrote the verdict

The status was **Amber**, not Green, and the report said why in the first lines:

- The database side was green: the cause I had named had stopped.
- The outcome I actually cared about, less egress, was not confirmed from billing data. The sequential scans stopping makes a drop likely; it does not prove one.

The verdict sentence I used: full-table scans have stopped since the release; an egress reduction is likely but not yet confirmed from billing data.

I added one open risk (rows read through the index may still be more than the page needs; probability medium, impact low) with a proposed next measurement and no code change, one assumption to confirm in the billing panel, and a decision with a date: do not upgrade the paid plan now; reopen the decision on a fixed date if the daily egress does not fall.

## What I would do the same way

- **Write the expected result first, for every counter.** A review that only reports numbers can be bent to fit. A review that compares numbers with a prediction cannot. I broke this rule once: the index-read counter had no prediction, so its value could not be judged either way.
- **Use rates, not totals.** Cumulative counters look huge. Per-hour differences compare two windows of different length fairly.
- **Say UNKNOWN out loud.** The missing billing number stays in the table as "not measured". An empty cell reads as a hidden problem; "not measured, because of this" reads as honest.
- **Keep a decision date.** "Reopen on this day if X" turns a worry into a scheduled check.

## What I would check earlier

- Confirm before the release that the token used for review can read the billing analytics. Finding that out afterwards cost the one number the review needed most.
- Record the counter values immediately before the release, so the baseline is not a guess.

## Checklist

- [ ] Hypothesis and expected value per counter written before reading
- [ ] Baseline counters recorded before the release
- [ ] At least two later readings, with hours between them
- [ ] Rates computed, not totals compared
- [ ] The business outcome measured, or marked UNKNOWN with the reason
- [ ] Status colour that reflects the unconfirmed outcome
- [ ] One open risk, one assumption, one dated decision
