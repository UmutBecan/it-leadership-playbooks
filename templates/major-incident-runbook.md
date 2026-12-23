# Major incident runbook (template)

Copy, fill in, and keep it where it can be opened when the network is down. Replace the example values.

## When to declare

| Severity | Meaning | Example | Update every |
|---|---|---|---|
| SEV1 | A critical service is down for most users, or data is at risk | Mail or ERP down for everyone | 30 min |
| SEV2 | A critical service is degraded, or down for one team or site; or a smaller fault without a workaround | One office without network | 60 min |
| SEV3 | Limited effect, a workaround exists | One application slow | Normal ticket flow |

If in doubt between two levels, declare the higher one. Lowering it later costs little. Anyone on duty may declare, and leads the incident until someone takes over.

## Roles

| Role | Does | Does not | Name / phone | Backup / phone |
|---|---|---|---|---|
| Incident lead | Decides, assigns, keeps the timeline moving | Fix the fault | | |
| Technical lead | Finds and fixes the fault | Answer calls from users | | |
| Communications | Sends the updates below | Promise a repair time nobody gave | | |
| Note taker | Writes down time, action, result | | | |

One person may hold two roles in a small team, but the incident lead should not also be the one fixing it.

## First 15 minutes

1. Write down the start time and who reported it. Use one time zone for everything: [ ].
2. Set the severity and name the incident lead.
3. Open one channel for the work and one for updates. Use one that still works if mail, chat and sign-in are down: [bridge number].
4. Could this be an attack? If yes or unknown, disconnect affected systems from the network, do not power them off, do not restore over them, and call [security contact].
5. Ask: what changed in the last 24 hours? List changes before guessing causes.
6. Protect the evidence: save logs and screenshots before you restart anything.
7. Send the first update, even if all you can say is that you are looking.

## Update text

Send to: [users / management / list], through: [channel].

```text
[SEV_] [service] - update [n], [time]
What users see:
What we know:
What we are doing now:
Workaround:
Next update at:
```

## Decision points

- **Roll back or fix forward?** Decide at [time]; decider: [name].
- **Call the vendor?** Contract number, phone and support level: [ ].
- **Is personal data involved?** If yes or unknown, call [name] now. Legal reporting periods may already be running.

## Close

The incident is over when all four are true:

- [ ] The service works for users, checked by a user and not only by monitoring.
- [ ] It has been stable for [60] minutes.
- [ ] Workarounds are removed, or each has an owner and a date.
- [ ] The final update is sent and the review is booked within [5] working days ([template](post-incident-review.md)).
