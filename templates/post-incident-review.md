# Post-incident review (template)

Purpose: learn and change something. It describes what people knew at the time and what the system allowed. It is not about who is to blame.

## Summary

| | |
|---|---|
| Service | |
| Severity | |
| Started / detected / restored | |
| Time to detect / time to restore | |
| Who was affected, and how | |
| Data lost or exposed | none / yes: / unknown |

**In three sentences.** What happened, why, and what changes now:

## Timeline

All times in one time zone: [ ]. Times from logs where possible. Mark a time that comes from memory.

| Time | What happened | Source |
|---|---|---|
| | | log / monitoring / memory |

## Causes

- **What failed:**
- **Why it could fail:** the conditions that made it possible, not only the last action
- **Why we did not see it earlier:**
- **What we still do not know:**

## What worked, what did not

| Worked | Did not work | Luck |
|---|---|---|
| | | |

The "luck" column matters: it lists what will not help next time.

## Actions

Each action has one owner and one date. An action without a check is a wish.

| Action | Type (prevent / detect / recover) | Owner | Date | How we will know it worked |
|---|---|---|---|---|
| | | | | |

## Check after 30 days

- [ ] Actions done, or a new date with a reason
- [ ] The check in the last column was run, with its result
