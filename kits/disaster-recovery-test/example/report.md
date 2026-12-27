# Disaster recovery test report (invented example)

**Result: ERP missed its 120 min recovery target by 10 min. Not proven: Document archive.**

Disaster declared: 2026-11-14 09:00 (+03:00). Made by dr_report.py from sample-dr-log.csv. The report is only as true as the log.

## What was confirmed

| System | What was shown to work | Verifier | Evidence |
|---|---|---|---|
| Network and name service | A laptop at the recovery site opens the sign-in page by name | Service desk | EV-01 screenshot |
| Directory | A test user signs in with a password and second factor | Service desk | EV-02 screenshot |
| Database | The newest order in the database matches the order list printed before the test | Finance key user | EV-03 query result |
| Mail | A test user sends a message to an outside address and gets the reply | Service desk | EV-04 message headers |
| ERP | A clerk opens today's orders and posts a test invoice | Finance key user | EV-05 test invoice |

## What was NOT confirmed

| System | What happened | Effect in a real disaster |
|---|---|---|
| Document archive | came up, but nobody validated it |  |

## Recovery time against target

Minutes after the declaration. "Usable" is the time the business check passed.

| System | Target | Up | Usable | Difference | Result |
|---|---|---|---|---|---|
| Network and name service | none | 30 | 35 |  | No target |
| Directory | none | 46 | 50 |  | No target |
| Database | none | 82 | 90 |  | No target |
| Mail | 240 | 69 | 75 | 165 under | Met |
| Document archive | 240 | 100 | not confirmed |  | Not confirmed |
| ERP | 120 | 122 | 130 | 10 over | Missed |

- What set the time for ERP: Network and name service 35 > Directory 15 > Database 40 > ERP 40.

## Data loss against target

Minutes between the last good copy and the declaration.

| System | Target | Measured | Result |
|---|---|---|---|
| Network and name service | none | not measured | No target |
| Directory | none | 10 | No target |
| Database | 15 | 5 | Met |
| Mail | 60 | 20 | Met |
| Document archive | 1440 | not measured | Not measured |
| ERP | 15 | 5 | Met |

## Where the time went

Minutes.

| System | Waiting after its dependencies were ready | Recovery work | Business check |
|---|---|---|---|
| Network and name service | 0 | 30 | 5 |
| Directory | 0 | 11 | 4 |
| Database | 0 | 32 | 8 |
| Mail | 0 | 19 | 6 |
| Document archive | 25 | 25 | not measured |
| ERP | 0 | 32 | 8 |

## What if

Calculated, not tested: Network and name service takes 10 min instead of 35. All other steps keep their measured length.

| System | Target | Measured | Calculated | Result |
|---|---|---|---|---|
| Network and name service | none | 35 | 10 | No target |
| Directory | none | 50 | 25 | No target |
| Database | none | 90 | 65 | No target |
| Mail | 240 | 75 | 50 | Would meet the target |
| Document archive | 240 | 100 | 75 | Still not confirmed |
| ERP | 120 | 130 | 105 | Would meet the target |

## Actions

Give each action one owner and a date.

| Action | Owner | Date |
|---|---|---|
| Decide whether to make this change: Network and name service takes 10 min instead of 35. By calculation ERP would be usable after 105 min. Repeat the test to prove it. |  |  |
| Document archive: name a verifier and repeat the check |  |  |
| Document archive: record the time of the last good copy in the next test |  |  |
