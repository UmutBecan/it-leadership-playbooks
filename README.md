# it-leadership-playbooks

Tools, checklists and working notes for IT managers: recovery tests, audits, budgets, suppliers and migrations. Turkish: [README.tr.md](README.tr.md).

## Tools you can run on your own data

| You need to | Tool |
|---|---|
| **Move** | [Migration window planner](kits/microsoft-365-weekend-migration/README.md#plan-the-window-in-one-command): will the mail and file move fit into the weekend?<br>[File share check](kits/microsoft-365-weekend-migration/file-share-check.md): what will break before a share moves to SharePoint?<br>[File copy check](kits/file-server-migration/README.md): did robocopy copy everything? |
| **Recover** | [Recovery test tools](kits/disaster-recovery-test/README.md): in what order do the servers start, and did the test meet its targets? |
| **Run daily** | [Daily operations check](kits/daily-operations-check/README.md): which report mail did not arrive, what repeats, what runs out?<br>[Patch evidence](kits/patch-evidence/README.md): which Windows, Debian and Ubuntu servers are behind, and which sent no report?<br>[Support team week](kits/support-team-week/README.md): does the work fit the people present? |
| **Decide** | [Budget and contracts](kits/budget-and-contracts/README.md): when must each contract be decided: stay, shrink or change?<br>[IT separation](kits/it-separation/README.md): when can each service leave, and what does a delay cost? |

The file copy check compares the old and the new share: missing and different files and, if you ask for it, file contents (hash) and permissions. It also says what it did not check.

What each tool needs is on its page. The example data is invented.

## Four areas

### Recovery

- [Running a full recovery test](case-studies/01-disaster-recovery-test.md): method and checklist
- [Test plan](templates/disaster-recovery-test-plan.md) and [one-page test report](templates/disaster-recovery-test-report.md) to fill in
- [Planned shutdown and start-up](playbooks/planned-shutdown-and-startup.md)
- [Major incident runbook](templates/major-incident-runbook.md) and [post-incident review](templates/post-incident-review.md)

### Audit

- [Responding to an IT audit](case-studies/04-responding-to-an-it-audit.md): one tracked plan with owners and dates
- [Audit readiness](playbooks/audit-readiness.md): which evidence to have ready
- [File access review by owner](playbooks/file-access-review-by-owner.md)
- [Internal audit checklist for IT processes](playbooks/it-process-internal-audit-checklist.md)

### Budget and suppliers

- [Reviewing a managed-services bill](case-studies/05-reviewing-a-managed-services-model.md): units, owners and exit cost
- [IT budget model](playbooks/it-budget-model.md) and [budget sheet](templates/it-budget-template.csv)
- [Vendor management](playbooks/vendor-management.md) and [contract review checklist](templates/vendor-review-checklist.md)

### Migration and separation

- [Microsoft 365 weekend migration kit](kits/microsoft-365-weekend-migration/README.md) and [what one such weekend taught me](case-studies/09-weekend-mail-and-file-migration.md)
- [Planning a migration by what each business unit can tolerate](playbooks/project-migration-method.md)
- [File server and DFS migration](playbooks/file-server-and-dfs-migration.md)
- [IT separation for a divested business](playbooks/it-separation-for-a-divested-asset.md)

## About these pages

I am Umut Becan, an IT manager, working in IT full time since 2010. Each page is short: the goal, the method and how to check the result. Everything is written fresh and generalized; no organization, supplier or system is described, and example figures are illustrative. How that is checked: [REDACTION.md](REDACTION.md).

Questions or work enquiries: [LinkedIn](https://www.linkedin.com/in/umutbecan).

---

## Everything else

### More method notes

| Note | What it covers |
|---|---|
| [IT scorecard](case-studies/02-it-kpi-scorecard.md) | Building a KPI card on independent evidence |
| [Network renewal](case-studies/03-office-network-renewal.md) | Making the decision and running the cut-over |
| [Awareness program design](case-studies/06-security-awareness-program-design.md) | Training and phishing simulation that an auditor accepts |
| [Logging and guest Wi-Fi design](case-studies/07-compliance-logging-and-guest-wifi-design.md) | Designing a firewall edge under a logging law |
| [Comparing sites](case-studies/08-comparing-sites-to-set-an-infrastructure-baseline.md) | Using your own sites as a benchmark to set a baseline |

### More playbooks

| Playbook | What it covers |
|---|---|
| [Service desk and ITSM](playbooks/itsm-and-service-desk.md) | Incident, request, change, problem and asset processes, service levels |
| [Daily operations checklist](playbooks/daily-operations-checklist.md) | A daily routine for a small IT team |
| [Endpoint operations](playbooks/endpoint-operations.md) | Device lifecycle, device management, travel kits, records |
| [Patch management](playbooks/patch-management.md) | Rings, target times, exceptions, evidence |
| [Vulnerability management](playbooks/vulnerability-management-and-testing.md) | Scanning, ranking, managing penetration tests |
| [Security hardening baseline](playbooks/security-hardening-baseline.md) | Layered baseline controls and rollout |
| [KPI catalog](playbooks/it-kpi-catalog.md) | KPI fields and example indicators |
| [Infrastructure project work plan](playbooks/infrastructure-project-workplan.md) | Work plan and team roster for a multi-week change |
| [Multi-site standardization](playbooks/multi-site-standardization.md) | Bringing several sites onto one standard stack |
| [Mail and collaboration migration](playbooks/mail-and-collaboration-migration.md) | Moving mail and files between suites without losing users |
| [Telephony cutover](playbooks/telephony-cutover.md) | Splitting or replacing a telephone system |
| [Migration project catalog](playbooks/migration-project-catalog.md) | Twenty migration project types with tolerance, window and rollback idea |

### More templates

The full list, with the cutover runbook, change request, KPI sheet, tolerance matrix, parity checklist and user announcement: [templates](templates/README.md).

### Other

- [Post-implementation review of a database fix](case-studies/10-post-implementation-review-after-a-data-read-fix.md): a prediction written before the measurement, from a small hosted product
- [Migration automation and AI operations](playbooks/migration-automation-and-llm-operations.md)
- [Private AI and data security for listed companies](playbooks/private-ai-and-data-security-for-listed-companies.md)
- [The migration method against ITIL, COBIT, PMBOK, CISSP and ISO 27001](playbooks/migration-frameworks-and-perspectives.md) and [references](playbooks/references.md)
- [Academic](academic/README.md): university coursework

### Related

- [enterprise-infrastructure-lab](https://github.com/UmutBecan/enterprise-infrastructure-lab): notes from a small virtualization lab, including a [backup that failed on a full disk](https://github.com/UmutBecan/enterprise-infrastructure-lab/blob/main/docs/backup-capacity-incident.md)
- [security-operations-toolkit](https://github.com/UmutBecan/security-operations-toolkit): read-only checks of a domain's mail, TLS, web and DNS settings

## License

Documents: [CC BY 4.0](LICENSE). **Attribution is required**, see [ATTRIBUTION.md](ATTRIBUTION.md) for the wording.
Software (`scripts/`, `tests/`, the scripts in `kits/` (folders `tools/`, `build/`, `demo/` and `tests/`), `academic/computer-service-records/`): [MIT](LICENSE-CODE).
