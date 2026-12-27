# it-leadership-playbooks

> Vendor-neutral operating notes and templates for running enterprise IT: infrastructure, security, service management, budget and governance.

**Planning a Microsoft 365 weekend migration?** Start here: [Microsoft 365 Weekend Migration Kit](kits/microsoft-365-weekend-migration/README.md) (runbook, tolerance matrix, parity checklist, user announcement, rollback decision). Turkish: [README.tr.md](README.tr.md).

**In plain words.** These are working notes and fill-in templates from my IT work since 2004, full time since 2010: how to plan a migration, answer an audit, set a budget or run a recovery test. Everything is generic. Copy a page and adapt it to your own environment.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/assets/weekend-migration-narrow-dark.svg">
  <source media="(max-width: 600px)" srcset="docs/assets/weekend-migration-narrow-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/weekend-migration-dark.svg">
  <img alt="Days before: fill in the business-unit tolerance matrix, compare the old and the new service with the parity checklist, time a rehearsal, run window_plan.py to see whether the data fits the window and when the latest go or no-go time is, tell users twice, and fill in the cutover runbook. In the window: move mail and files in batches and verify them, then one named person decides. Go: switch the MX record and support users. No-go: roll back to the old service." src="docs/assets/weekend-migration-light.svg" width="880">
</picture>

## What it is

Short, practical documents. Each one states the goal, the method, the measures and how to prove it works. They are written fresh and generalized: no organization, supplier, system or amount is described.

## Templates

Downloadable files in [templates/](templates/): an IT budget sheet, a KPI sheet, a change request, a vendor review checklist, a major incident runbook, a post-incident review, a disaster recovery [test plan](templates/disaster-recovery-test-plan.md) and [test report](templates/disaster-recovery-test-report.md), and the migration set (cutover runbook, tolerance matrix, parity checklist, user announcement).

## Method notes

| Note | What it covers |
|---|---|
| [Disaster recovery test](case-studies/01-disaster-recovery-test.md) | Planning, running and reporting a full recovery test |
| [IT scorecard](case-studies/02-it-kpi-scorecard.md) | Building a KPI card on independent evidence |
| [Network renewal](case-studies/03-office-network-renewal.md) | Making the decision and running the cut-over |
| [Responding to an IT audit](case-studies/04-responding-to-an-it-audit.md) | Turning an audit report into one tracked plan with owners and dates |
| [Managed-services cost review](case-studies/05-reviewing-a-managed-services-model.md) | Keeping per-unit service costs visible and negotiable |
| [Awareness program design](case-studies/06-security-awareness-program-design.md) | Training and phishing simulation that an auditor accepts |
| [Logging and guest Wi-Fi design](case-studies/07-compliance-logging-and-guest-wifi-design.md) | Designing a firewall edge under a logging law |
| [Comparing sites](case-studies/08-comparing-sites-to-set-an-infrastructure-baseline.md) | Using your own sites as a benchmark to set a baseline |
| [Weekend mail and file migration](case-studies/09-weekend-mail-and-file-migration.md) | Moving a group of users between suites over one weekend, and what we learned |
| [Post-implementation review](case-studies/10-post-implementation-review-after-a-data-read-fix.md) | Checking that a fix changed what it was meant to, with a prediction written first |

## Playbooks

| Playbook | What it covers |
|---|---|
| [it-budget-model](playbooks/it-budget-model.md) | OPEX and CAPEX structure, drivers, unit costs, negotiation levers |
| [itsm-and-service-desk](playbooks/itsm-and-service-desk.md) | Incident, request, change, problem and asset processes, service levels |
| [daily-operations-checklist](playbooks/daily-operations-checklist.md) | A daily routine for a small IT team |
| [endpoint-operations](playbooks/endpoint-operations.md) | Device lifecycle, device management, travel kits, records |
| [patch-management](playbooks/patch-management.md) | Rings, target times, exceptions, evidence |
| [vulnerability-management-and-testing](playbooks/vulnerability-management-and-testing.md) | Scanning, ranking, managing penetration tests |
| [security-hardening-baseline](playbooks/security-hardening-baseline.md) | Layered baseline controls and rollout |
| [audit-readiness](playbooks/audit-readiness.md) | Evidence map, answering questions, tracking actions |
| [it-process-internal-audit-checklist](playbooks/it-process-internal-audit-checklist.md) | Auditing IT processes and documents |
| [it-kpi-catalog](playbooks/it-kpi-catalog.md) | KPI fields and example indicators |
| [vendor-management](playbooks/vendor-management.md) | Supplier lifecycle, tiers, register, reviews |
| [infrastructure-project-workplan](playbooks/infrastructure-project-workplan.md) | Work plan and team roster for a multi-week change |
| [it-separation-for-a-divested-asset](playbooks/it-separation-for-a-divested-asset.md) | Rebuilding IT as a standalone environment |
| [multi-site-standardization](playbooks/multi-site-standardization.md) | Bringing several sites onto one standard stack |
| [planned-shutdown-and-startup](playbooks/planned-shutdown-and-startup.md) | Safe order for switching an environment off and on |
| [project-migration-method](playbooks/project-migration-method.md) | Planning migrations by business-unit tolerance: tiers, waves, windows, rollback |
| [file-server-and-dfs-migration](playbooks/file-server-and-dfs-migration.md) | Moving shares behind a namespace with owner-reviewed permissions |
| [file-access-review-by-owner](playbooks/file-access-review-by-owner.md) | Business owners confirming who has access to their folders |
| [mail-and-collaboration-migration](playbooks/mail-and-collaboration-migration.md) | Moving mail and files between suites without losing users |
| [telephony-cutover](playbooks/telephony-cutover.md) | Splitting or replacing a telephone system |
| [migration-project-catalog](playbooks/migration-project-catalog.md) | Twenty migration project types with tolerance, window and rollback idea |
| [migration-frameworks-and-perspectives](playbooks/migration-frameworks-and-perspectives.md) | The method against ITIL, COBIT, PMBOK, CISSP and ISO 27001, from four viewpoints |
| [migration-automation-and-llm-operations](playbooks/migration-automation-and-llm-operations.md) | Removing human traffic with automation; running AI under human gates |
| [private-ai-and-data-security-for-listed-companies](playbooks/private-ai-and-data-security-for-listed-companies.md) | Closed-environment AI and data classes for listed companies |
| [references](playbooks/references.md) | Frameworks and standards used as vocabulary |

## Academic work

Coursework from an MSc in Computer Engineering, presented as such: [academic](academic/README.md).

## Related

- [enterprise-infrastructure-lab](https://github.com/UmutBecan/enterprise-infrastructure-lab): short reference designs and a restore drill you can run in a minute. Its [backup capacity incident](https://github.com/UmutBecan/enterprise-infrastructure-lab/blob/main/docs/backup-capacity-incident.md) is a worked incident example.
- [security-operations-toolkit](https://github.com/UmutBecan/security-operations-toolkit): defensive, read-only checks for a domain's external security posture.
- [Korantix](https://korantix.io): domain and e-mail security monitoring.

## About

Umut Becan. IT infrastructure, security and service operations. Questions or work enquiries: [LinkedIn](https://www.linkedin.com/in/umutbecan).

## Sanitization

See [REDACTION.md](REDACTION.md).

## License
Documents: [CC BY 4.0](LICENSE). **Attribution is required**, see [ATTRIBUTION.md](ATTRIBUTION.md) for the wording.
Software (`scripts/`, `tests/`, `kits/microsoft-365-weekend-migration/tools/`, `academic/computer-service-records/`): [MIT](LICENSE-CODE).
