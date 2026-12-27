# Changelog

Keep a Changelog format; Semantic Versioning for tagged releases. Dates are Europe/Istanbul.

## [Unreleased]
### Added
- README, English and Turkish: tools first (file copy check, recovery test tools, migration window planner), then four areas (recovery, audit, budget and suppliers, migration and separation), then the full lists.
- Templates: major incident runbook and post-incident review.
- Diagram of the weekend migration with the file for each step, in the kit.
- Cutover runbook: the go/no-go decision comes before the switch, as the migration kit says, and a check follows the switch.
- Templates: disaster recovery test plan and one-page test report, built from method note 1.
- Mail steps for the migration set: a "Mail moves only" block in the cutover runbook, a sender authentication row in the parity checklist, and two sections in the kit (copy before the weekend; mail records before and after the MX change).
### Fixed
- Migration window planner: units are queued by wave, then tolerant tiers before strict ones, as the project migration method says; before, T0 units ran first. A T0 unit in the plan now gives a warning, so the verdict is at best AT RISK. A blank or unreadable tier or wave does the same.
- Migration window planner: a unit with several rows in the tolerance matrix is planned by its strictest values. Before, the last row replaced the others.
### Removed
- IT budget model: the column with a share per category. The numbers had no source.
- README: the Academic section. The folder stays and has one line under "Other".
- Compiled Python files (`__pycache__`), which held absolute paths from the author's machine; a `.gitignore` keeps them out.
### Changed
- Five playbooks: examples and introductions reworded to be more general.
- The three migration notes link to the weekend migration kit, and the template index links each file.
- The migration window planner is listed as MIT software in the license scope, as the v0.1.0 release notes already said. The FAQ names all code and the Turkish overview.
- The experience statement matches the author's profile (in IT full time since 2010). Work enquiries go to LinkedIn; one support address is used everywhere.
- The migration kit says how to get the files before the first command.

## [0.1.0] - 2026-12-13
### Changed
- Documents are now licensed under CC BY 4.0 (attribution required); software stays MIT in `LICENSE-CODE`. Added ATTRIBUTION.md and CITATION.cff. Earlier copies remain under MIT for those who received them.
### Added
- Microsoft 365 weekend migration kit with a window planner (`kits/microsoft-365-weekend-migration/`) and its tests.
- CONTRIBUTING, SECURITY, FAQ and known limitations, MIT license file (where missing), CI workflow draft.
- scripts/check_redaction.py with tests: flags IPv4 addresses outside RFC 5737 ranges and e-mail addresses.
