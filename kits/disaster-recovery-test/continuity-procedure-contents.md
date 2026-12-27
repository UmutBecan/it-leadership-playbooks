# Recovery plan and continuity procedure: what belongs where

*A one-page contents list. Adapt the owners to your organization.*

Two documents are often mixed into one. The **technical recovery plan** says how IT brings systems back. The **continuity procedure** says how the business works until then, and who decides. They have different readers and change for different reasons, so keep them apart and link them.

| | Technical recovery plan | Continuity procedure |
|---|---|---|
| Question it answers | How do we bring the systems back, and in what order? | How do we keep serving customers without them? |
| Reader | Engineers and suppliers on the recovery call | Management, department heads, communications |
| Maintained by | IT operations | The person responsible for business continuity, with each department |
| Approved by | Head of IT | Senior management |
| Changes when | A system, dependency, supplier or network route changes | A process, person, location or legal duty changes |

## Technical recovery plan

1. Systems in scope: owner, dependencies, start-up order, and the check that proves each one works.
2. Failover and fail-back steps, with the network changes prepared and reviewed.
3. Where backups and replicas are, and how to see how old they are.
4. Where credentials and licenses are kept. Never the passwords themselves.
5. Supplier contacts and contract numbers for emergency support.
6. Stop criteria and rollback steps.
7. Last test: date, result, open actions.

## Continuity procedure

1. Who may declare a disaster, their deputies, and how the declaration is recorded.
2. Critical processes, with the longest interruption and data loss the business accepts for each.
3. How each critical process runs by hand, for how long, and who enters the backlog afterwards.
4. Who informs staff, customers, suppliers and authorities, through which channel, with prepared texts.
5. Work locations, equipment and access if the office cannot be used.
6. Who confirms that a recovered system may be used again.
7. Last exercise: date, result, open actions.

## Where the two must agree

- **Targets.** The business sets the RTO and RPO in the continuity procedure. The recovery plan repeats them, and a test shows whether they are met. If they are not, management either pays for a change or accepts a longer target in writing.
- **Names.** Use the same system names in both documents and in the test log.
- **The declaration.** The recovery clock starts when the named person declares, so both documents name the same person.
- **Offline copies.** Both must be readable when the network, the directory and the file shares are down.

## Review

Review both after every test, after every real incident and at least once a year. Record who reviewed them and what changed. A test that changes neither document deserves a second look: either nothing was learned or nobody wrote it down.
