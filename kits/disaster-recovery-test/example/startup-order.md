# Start-up order

**Order: VALID, with 1 gap(s) in the plan.** Start a system when everything it depends on has passed its check. A wave lists systems that can start together.

| Wave | System | Owner | Minutes | Working means | Verifier |
|---|---|---|---|---|---|
| 1 | Network and name service | Network team | 20 min | A laptop at the recovery site opens the sign-in page by name | Service desk |
| 2 | Directory | Identity team | 15 min | A test user signs in with a password and second factor | Service desk |
| 3 | Database | Database team | 40 min | The newest order in the database matches the order list printed before the test | Finance key user |
| 3 | Mail | Collaboration team | 25 min | A test user sends a message to an outside address and gets the reply | Service desk |
| 3 | Document archive | Business applications | 20 min | A clerk opens a contract filed last week | MISSING |
| 4 | ERP | Business applications | 40 min | A clerk opens today's orders and posts a test invoice | Finance key user |

## Time and shared dependencies

- Longest chain: Network and name service > Directory > Database > ERP, 115 min. This is a lower bound: real recovery adds waiting, decisions and repairs.
- ERP: target 120 min, chain 115 min, 5 min to spare on paper.
- Mail: target 240 min, chain 60 min, 180 min to spare on paper.
- Document archive: target 240 min, chain 55 min, 185 min to spare on paper.
- Network and name service: 5 of the 5 other systems need it, directly or not.
- Directory: 4 of the 5 other systems need it, directly or not.

## Gaps to close before test day

- No verifier: Document archive.
