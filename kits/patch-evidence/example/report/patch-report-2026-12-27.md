# Patch report, 2026-12-27

**2 of 10 expected servers are proven compliant (20%); 4 need work, 3 are unknown, 1 has a valid exception. On 1 compliant server, other updates are pending and their age is unknown.**

Last report (2026-11-27): 6 of 10 proven compliant (60%). Since then: 1 fixed, 4 new, 2 still open, 1 exception ended, 1 exception added.

*Internal only. This list shows which servers are weak and why; limit who can open it.*

## Counts

| Status | Hosts | Share of expected | Meaning |
|---|---|---|---|
| ● compliant | 2 | 20% | Proven by a current report |
| ▲ behind | 3 | 30% | An update is missing, support has ended, or an exception has expired |
| ■ restart needed | 1 | 10% | Updates are installed but not active until the named services or the machine restart |
| ◆ could not check | 1 | 10% | A report arrived, but a needed value could not be read |
| ○ NO REPORT RECEIVED | 1 | 10% | Expected, but nothing arrived |
| ◔ old report | 1 | 10% | The last report is too old to count |
| □ exception | 1 | 10% | Not compliant, accepted until a date |

## Decisions needed

1. Expired exceptions: fix now or approve a new end date? scan-01
2. Past the due date: approve a maintenance window? file-01, db-01
3. No report: still in service, and who makes the collector run? backup-01
4. Exceptions that end within 30 days: will the fix be ready? erp-01
5. Reports from hosts that are not on the server list: add them? test-07

## Actions by owner

### Business applications

| Host | Status | Next step | Due | Open for |
|---|---|---|---|---|
| scan-01 | ▲ behind | Fix it now, or approve a new exception with a new end date | 2026-12-15 (overdue) | 30 days |

### Infrastructure

| Host | Status | Next step | Due | Open for |
|---|---|---|---|---|
| backup-01 | ○ NO REPORT RECEIVED | Run the collector on this host, or remove the host from the list if it is retired | 2026-12-04 (overdue) | 30 days |
| file-01 | ▲ behind | Restart first, then send a new report: installed updates may only be waiting | 2026-12-22 (overdue) | since this report |
| mon-01 | ◆ could not check | Refresh the package lists (apt-get update), then send a new report | 2027-01-03 | since this report |
| print-01 | ◔ old report | Run the collector again | 2027-01-03 | since this report |

### Web team

| Host | Status | Next step | Due | Open for |
|---|---|---|---|---|
| db-01 | ■ restart needed | Restart the machine in an agreed window (this also restarts the services), then send a new report | 2026-12-04 (overdue) | 30 days |
| web-02 | ▲ behind | Install the missing updates, then send a new report | 2027-01-10 | since this report |

## Expired exceptions

| Host | Expired on | Reason given | Owner | Status now |
|---|---|---|---|---|
| scan-01 | 2026-12-15 | Scanner driver does not support the update | Business applications | ▲ behind |

## Not proven

- Nothing is known about: backup-01.
- Only an old report exists for: print-01.
- A needed value could not be read on: mon-01.
- Windows: the minimum revision comes from the policy file. This report does not check that it is current.
- Linux: only updates from the package sources set up on each host are visible, and only sources that mark security updates are counted as security.
- Linux: a package that apt preferences pin to an older version counts as having no update, also when the newer version is a security fix. Pins are not detected.
- Linux: a security fix that is folded into a later regular update is not labelled as security. It is counted under other updates, and there only a known age above the limit or a long time without any package change makes a host behind.
- Linux: other updates are pending on web-01 (4), and their age is unknown, because no older evidence names the ones listed now. An old image with one recent package change looks the same. The next report can follow the listed names with --previous.
- Linux: the age of other updates counts from the first report that named them, not from the day they came out.
- Applications outside the system's update service, firmware and network devices are not covered.

## Change since the last report

1 fixed, 4 new, 2 still open, 1 exception ended, 1 exception added.

| Change | Host | Before | Now | Open for |
|---|---|---|---|---|
| new | file-01 | compliant | behind | since this report |
| new | mon-01 | compliant | could not check | since this report |
| new | print-01 | compliant | old report | since this report |
| new | web-02 | compliant | behind | since this report |
| exception ended | scan-01 | exception | behind | 30 days |
| still open | backup-01 | NO REPORT RECEIVED | NO REPORT RECEIVED | 30 days |
| still open | db-01 | restart needed | restart needed | 30 days |
| fixed | web-01 | behind | compliant, 4 other updates pending, age unknown |  |
| exception added | erp-01 | compliant | exception | since this report |

## All hosts

| Host | Status | Why | Due | System | Owner | Criticality | Last update | Last start | Report from |
|---|---|---|---|---|---|---|---|---|---|
| file-01 | ▲ behind | revision 4900, minimum is 5000; restart the machine: component servicing, Windows Update. Also: pending file renames (often harmless, not judged) | 2026-12-22 (overdue) | Microsoft Windows Server 2022 Standard, revision 4900 | Infrastructure | high | 2026-12-13 | 2026-11-15 | 2026-12-26 |
| web-02 | ▲ behind | 3 security updates pending (openssl, libssl3t64, nginx). Also: 4 other updates pending | 2027-01-10 | Ubuntu 24.04 LTS | Web team | high | 2026-12-02 | 2026-12-02 | 2026-12-26 |
| scan-01 | ▲ behind | exception expired on 2026-12-15; revision 7700, minimum is 8000 | 2026-12-15 (overdue) | Microsoft Windows Server 2019 Standard, revision 7700 | Business applications | medium | 2026-09-20 | 2026-09-20 | 2026-12-26 |
| db-01 | ■ restart needed | restart the machine: kernel (running 6.1.0-39-amd64, installed 6.1.0-41-amd64); restart services: postgresql&#64;15-main.service, ssh.service (they still run replaced files) | 2026-12-04 (overdue) | Debian GNU/Linux 12 (bookworm) | Web team | critical | 2026-12-22 | 2026-10-04 | 2026-12-26 |
| mon-01 | ◆ could not check | package lists are 49 days old, limit 7: 'no updates' is not proven | 2027-01-03 | Debian GNU/Linux 12 (bookworm) | Infrastructure | medium | 2026-11-08 | 2026-12-01 | 2026-12-26 |
| backup-01 | ○ NO REPORT RECEIVED | no evidence file for this host | 2026-12-04 (overdue) |  | Infrastructure | high |  |  |  |
| print-01 | ◔ old report | report is 31 days old, limit 7; it said: behind | 2027-01-03 | Microsoft Windows Server 2022 Standard, revision 4900 | Infrastructure | low | 2026-11-15 | 2026-11-15 | 2026-11-26 |
| erp-01 | □ exception | revision 7900, minimum is 8000; accepted because: Vendor tests the update until January | 2027-01-20 (exception ends) | Microsoft Windows Server 2019 Standard, revision 7900 | Business applications | critical | 2026-11-15 | 2026-11-15 | 2026-12-26 |
| dc-01 | ● compliant | all checks passed |  | Microsoft Windows Server 2022 Standard, revision 5000 | Infrastructure | critical | 2026-12-13 | 2026-12-13 | 2026-12-26 |
| web-01 | ● compliant, 4 other updates pending, age unknown | all checks passed, but the age of the other updates is not known. Also: 4 other updates pending |  | Debian GNU/Linux 12 (bookworm) | Web team | high | 2026-12-20 | 2026-12-20 | 2026-12-26 |
| test-07 | ● compliant | NOT ON THE SERVER LIST, not counted. all checks passed |  | Ubuntu 24.04 LTS |  | not set | 2026-12-10 | 2026-12-10 | 2026-12-26 |
