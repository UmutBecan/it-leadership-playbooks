# Patch report for Windows and Linux servers: what is behind, what waits for a restart, what sent no report

Which servers are behind, which wait for a restart, and which sent no report at all? The third question is the one most patch reports leave out, and it makes their percentage too good.

Two small collectors read one host each. One report tool compares the results with your server list and your limits. A check that could not be read never counts as good.

```
git clone https://github.com/UmutBecan/it-leadership-playbooks
cd it-leadership-playbooks/kits/patch-evidence
python tools/patch_report.py example/evidence --servers example/servers.csv --policy example/policy.csv --previous example/previous-result.csv --date 2026-12-27 --out-dir example/report
```

Output for the ten invented servers in [`example/`](example/):

```
2 of 10 expected servers are proven compliant (20%); 4 need work, 3 are unknown, 1 has a valid exception. On 1 compliant server, other updates are pending and their age is unknown.

  compliant              2     20%
  behind                 3     30%
  restart needed         1     10%
  could not check        1     10%
  NO REPORT RECEIVED     1     10%
  old report             1     10%
  exception              1     10%

written: example/report/patch-report-2026-12-27.md, .html, .csv
```

The full report for this example: [Markdown](example/report/patch-report-2026-12-27.md), [HTML](example/report/patch-report-2026-12-27.html) (one file, prints on A4), [CSV](example/report/patch-report-2026-12-27.csv). It lists the decisions needed, the actions per owner with due dates, expired exceptions, what was not proven, the change since the last report, and every host.

> **Keep the evidence folder and the report internal.** The merged list shows which servers are weak and why. Limit who can read it, and do not attach it to tickets or mail that leave the company.

## What it does not prove

- **That your minimum revision is current.** You type it into `policy.csv` each month from the vendor's release page.
- **Linux updates outside the package sources of the host**, for example a source that was removed, or updates that need a subscription. Only sources that mark security updates (Debian, Ubuntu) count as security; updates from other sources appear as "other updates".
- **That "0 security updates" means no missing security fix.** A security fix that is folded into a later regular update (Ubuntu `-updates`, a Debian point release) is not labelled as security: apt names only the source of the newest version. The tool cannot see it and counts it under "other updates". Two age limits, on by default, catch only two cases: a host without any package change for more than 60 days, and updates that were already named in an earlier report for more than 45 days. **An old image with one recent package change passes on a first run**, and later as long as no named update gets too old. The report then writes "compliant, 40 other updates pending, age unknown", and its first lines say how many servers this concerns.
- **Updates that apt preferences (pinning) hide.** A package pinned to an older version counts as having no update, also when the newer version is a security fix. The collector does not detect pins. Packages on hold are counted.
- **Applications with their own updater**, containers inside a host, firmware and network devices.
- **That an update works.** Check the service after the restart.
- **How long a server has really been open.** "Open for" counts from the first report that showed it, not from the day the update came out. The age of other updates counts the same way, because apt does not record when an update appeared.

## 1. Collect

The collectors read only. They install nothing, start no update scan, refresh no package list and restart nothing.

Run the commands from this kit folder.

**Debian and Ubuntu**, over SSH, with nothing copied to the server:

```
mkdir -p evidence
ssh root@server1 'sh -s' < tools/patch-evidence.sh > evidence/server1.csv
```

Use a Linux, macOS or Git Bash shell for this; PowerShell has no `<`. With sudo: `ssh server1 'sudo -n sh -s' < tools/patch-evidence.sh > evidence/server1.csv`. A normal user works too, but cannot see which services of other users still run replaced libraries, so the host is reported as "could not check".

**Windows** (Windows PowerShell 5.1), on the host, or remotely if PowerShell remoting is already in use:

```powershell
New-Item -ItemType Directory -Force C:\Evidence\patch, evidence
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\Get-PatchEvidence.ps1 -OutDir C:\Evidence\patch
Invoke-Command -ComputerName server1 -FilePath .\tools\Get-PatchEvidence.ps1 | Set-Content evidence\server1.csv -Encoding UTF8
```

Both print the same columns: `host, collected_utc, collector, check, result, value, detail`. The result is `read`, `yes`, `no`, `not applicable` or `could not check`; the last two carry a reason. Exit codes: 0 everything read, 2 something could not be read, 3 the collector could not work.

| Question | Windows | Debian and Ubuntu |
|---|---|---|
| Is it current? | Build and revision | Pending security updates, from a simulated upgrade; held, kept back and deferred packages count. If apt does not say whether a kept back update is a security update, the host is "could not check" |
| Can "no updates" be trusted? | The minimum in your policy | Age of the package lists, and the publisher's date in the security list |
| Does it wait for a restart? | Component servicing, Windows Update, computer name, domain join | Running kernel against the newest installed one, restart-required flag, services on replaced files |
| Is it an old image? | The minimum in your policy | Time since the last package change, age of other pending updates |
| Shown, not judged | Last update without Defender definitions, Store apps and driver downloads; pending file renames | Other pending updates inside the age limit |

A container has no kernel of its own. Its kernel is "not applicable"; put the host on the list as well.

## 2. Describe what you expect

Copy the two example files and replace the content.

`servers.csv`: one row per expected host. The name column can be `name`, `ComputerName`, `Hostname`, `DNSHostName`, `VM` or `Server`. Optional: `owner`, `criticality` (critical, high, medium, low), `exception_reason`, `exception_expires`. An exception needs both a reason and an end date.

`policy.csv`: your limits.

| Setting | Meaning |
|---|---|
| `minimum_revision` | Lowest accepted revision for a build, for example `windows 20348`. `effective_date` starts the clock for the due date |
| `support_ends` | Last day with security updates, for example `debian 12`. Needed for each Linux release, optional for Windows |
| `max_package_list_age_days` | Older package lists do not prove "no updates" |
| `max_report_age_days` | Older evidence becomes "old report" |
| `max_days_pending_security`, `max_days_pending_restart`, `days_to_send_report` | Time allowed; they set the due dates |
| `max_days_since_last_change` | Linux, 60 if the line is missing. A host without a package installation or upgrade for longer is "behind" if other updates are pending, else "could not check". A quiet but current host can reach this limit; raise it if you have checked that |
| `max_days_pending_other` | Linux, 45 if the line is missing. Other updates that were already named in earlier reports for longer make the host "behind". Needs `--previous`; without it every age is unknown. The collector names up to 15 packages, and only named ones get an age. If the list is cut, earlier names that are no longer shown keep their first date, because they may still be pending; the report says "may". A package that gets a new update before every report looks like one long wait |
| `check_old_libraries` | `no` shows services on replaced files without judging them; the report says so |

Write `off` to switch one of the two Linux age limits off; the report then says so.

A build or release that is missing from the policy is "could not check", not compliant. Semicolon CSV files from Excel work; save them as "CSV UTF-8", other encodings are refused.

## 3. Report

```
python tools/patch_report.py evidence --servers servers.csv --policy policy.csv --previous patch-report-2026-11-27.csv --out-dir reports
```

The first month, leave out `--previous`. Python 3.10 or later, no packages. Keep each month's CSV: it is the `--previous` file of the next month and gives fixed, new and still open. Keep each server name in `servers.csv` written the same way every month; a renamed server starts a new history and a new due date.

How a status is decided:

- **Compliant** needs a current report in which every judged value was read and passed. The percentage is compliant hosts divided by *expected* hosts, rounded down. A Linux host whose other updates have no known age stays compliant and gets the text "compliant, N other updates pending, age unknown"; it does not change the exit code. In the result CSV the status is `compliant` and this text is the reason.
- A known problem comes before an unknown one: **behind**, then **restart needed**, then **could not check**. The time limits set the due date only; a host inside its time limit is still not compliant. A month without a usable report does not restart the clock.
- **Restart needed** names what to restart: the machine (new kernel, restart-required flag) or only the listed services that still run replaced files. On hosts with automatic updates this is common, because the update replaces a library and a long-running service keeps the old one in memory. Services such as `dbus.service` cannot safely be restarted alone; then the next step is the machine.
- A valid **exception** covers "behind" and "restart needed". It does not cover a missing or unreadable report. If single checks could not be read, the report names them and the exit code is at least 2. After its end date the host counts as behind.
- Hosts that send a report but are not on the server list are shown, but not counted in the percentage. If one is behind or waits for a restart, the first lines say so and the exit code is 1.
- If a host has several reports, the newest one is used and the report says so. The host is "could not check" if the reports come from two different full names, or if a clean newer report cannot come from the same machine (for example, pending updates disappeared without an installation). A restored copy with the same name looks like that.
- An evidence file that cannot be read is named in the report. If it is newer than the good file of that host, the host is not compliant.

Exit codes: 0 every expected host is compliant or has a valid exception, and every judged check and evidence file could be read; 1 at least one host, on the list or not, is behind or waits for a restart; 2 none of that, but results are missing, unknown or unreadable; 3 input error.

## Tested, and not tested

- Report tool, shell collector and PowerShell collector have automated tests with invented data (`python -m unittest discover -s tests` from the repository root). The PowerShell tests run on Windows only.
- The Windows collector was run on one Windows 11 PC with a Turkish display language, as a normal user. It was not run on Windows Server.
- The shell collector was tested with fixture folders and a stub `apt-get` and `apt-cache`.
- The shell collector was also run read-only on 11 lab machines: one Debian 13 Proxmox VE host and ten Ubuntu 24.04 LXC containers, as root through `pct exec`. Every run ended with exit code 0 and 22 rows. The file dates of the apt cache, the package lists and the dpkg status were identical before and after.
- The run was repeated with the current collector, with the same result. None of these machines had updates that were kept back or deferred, so that part is tested with stubs only.
- Not tested: Server Core, hosts managed by WSUS, rollout by group policy.

Related: [patch management playbook](../../playbooks/patch-management.md), [audit readiness](../../playbooks/audit-readiness.md). License: [MIT](../../LICENSE-CODE) for the tools.
