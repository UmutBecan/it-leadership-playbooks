# Verify a robocopy file server migration: compare files, hashes and NTFS permissions

robocopy has finished and the log looks clean. Did every file arrive, is the content the same, and did the permissions come along? `Compare-FileCopy.ps1` compares the old and the new folder tree, lists every difference in CSV files, and writes a one-page sign-off that also says what was **not** checked. It reads both trees and changes neither.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Compare-FileCopy.ps1 -Source D:\Shares\Finance -Target \\newfs\Finance -OutDir C:\Evidence\Finance -HashSample 5 -Permissions
```

Windows PowerShell 5.1 (`powershell.exe`, not `pwsh`), nothing to install. The script is plain text; read it before you run it on a server.

## What it shows

Output of the demo below, with invented files and planted faults (the folder is shortened to `C:\Temp\copydemo`):

```
RESULT: DIFFERENCES - 11 found
Files:  10 source, 10 target, 9 in both, 7 hashed
        AccountUnknown         1
        ChangedSinceCopy       1
        ContentDiffers         1
        EntryExtra             1
        EntryMissing           3
        Extra                  1
        InheritanceDiffers     1
        Missing                1
        SizeDiffers            1
Report: C:\Temp\copydemo\Report\signoff.md
```

`differences.csv` from the same run:

```
"RelativePath","Kind","SourceSize","TargetSize","SourceTimeUtc","TargetTimeUtc","Detail"
"Budget\actuals-02.txt","ContentDiffers","880","880","2026-01-12T06:30:00Z","2026-01-12T06:30:00Z","same size and time, different SHA-256"
"Budget\plan-2026.txt","ChangedSinceCopy","34","860","2026-03-13T18:05:00Z","2026-01-12T06:30:00Z","size differs; source was written after CopyStarted"
"Contracts\old-copy.txt","Extra","","21","","2026-01-12T06:30:00Z",""
"Contracts\signed-c.txt","SizeDiffers","900","100","2026-01-12T06:30:00Z","2026-01-12T06:30:00Z",""
"Payroll\run-02.txt","Missing","820","","2026-01-12T06:30:00Z","",""
```

The same trees without `-HashAll -Permissions`. The file with a flipped letter is no longer found, and the result line says why:

```
RESULT: DIFFERENCES - 4 found (content was NOT checked)
```

And with `-HashAll` while another program holds one file locked. This is exit code 2, "not proven":

```
RESULT: INCOMPLETE - not proven. 1 items could not be checked, 5 differences found
```

Try it yourself (choose a folder that does not exist yet):

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\demo\New-DemoTrees.ps1 -Path C:\Temp\copydemo
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Compare-FileCopy.ps1 -Source C:\Temp\copydemo\Source -Target C:\Temp\copydemo\Target -OutDir C:\Temp\copydemo\Report -HashAll -Permissions -CopyStarted 2026-03-13T18:00
```

## What it does not check

- **Content, unless you ask.** Without `-HashSample` or `-HashAll` only names, sizes and write times are compared. A sample proves the sample, not the rest.
- **Effective access of a user**, share permissions and audit entries. Test with real users from several units.
- **Whether inherited entries reached every item.** Below the top folder it compares owner, inheritance setting and explicit entries only.
- Alternate data streams, attributes such as read-only and hidden, folder times, creation times, hard links and quotas.
- **Files that change during the run.** Sizes and times come from the folder listing, which can lag for a file that is open for writing. Make the source read-only first.
- What a junction or symbolic link points to. Links are listed, not followed.

If you only need sizes and hashes, [`rclone check`](https://rclone.org/commands/rclone_check/) does that. This script adds permissions, "changed since the copy started" and the sign-off.

## Exit codes

| Code | Meaning | Can users be switched? |
|---|---|---|
| 0 | Match for the checks requested | Yes, as far as these checks go. Read "Not checked" in the sign-off. |
| 1 | Differences; the list is complete for these checks | After each one is fixed or accepted by name. |
| 2 | Incomplete: something could not be checked. Differences may be listed too | Not proven, which is not the same as fine. |
| 3 | Input error, nothing compared | |

If there is no `signoff.md`, the run did not finish. PowerShell itself rejects a mistyped parameter name, with code 1 and no report.

## Options

| Option | Use |
|---|---|
| `-HashSample 5` | Compare the content of about 5% of the files with SHA-256. `-Seed 42` selects the same files again, for example after a repair. Without it a random seed is used and recorded. |
| `-HashAll` | Compare the content of every file. |
| `-Permissions` | Compare owner, inheritance setting and explicit entries. |
| `-CopyStarted 2026-03-13T18:00` | Local time the last copy pass started. Files written on the source after that are reported as `ChangedSinceCopy`: copy them again, the copy was not wrong. |
| `-ExcludeList file.txt` | UTF-8 text file, one wildcard pattern per line, matched against the name and the relative path; `#` starts a comment. An excluded folder is excluded with everything below it. Every pattern and its hits are printed in the sign-off. |
| `-Delimiter ';'` | For Excel in locales that use a semicolon. |

## Before you run it

- Run it once per share, with an account that can read both trees, in an elevated window. What it cannot read is listed as `Unreadable`, never skipped.
- With `-Permissions`, run it **on the new server**. Accounts are looked up on the computer where the script runs, and a local group of the old server still resolves on the old server.
- robocopy does not copy permissions by default (its default is `/COPY:DAT`); `/COPY:DATSO` adds permissions and owner ([Microsoft: robocopy](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/robocopy)).
- `-OutDir` must be outside both trees, and must not hold an earlier report. The check compares path text, so it cannot see that a local path and a network path are the same folder.
- The reports contain file and account names. Treat them as internal. A name that starts with `=`, `+`, `-` or `@` gets a leading `'` in the CSV, so that a spreadsheet does not run it as a formula.

## How to read the kinds

| Kind | Meaning |
|---|---|
| `Missing`, `Extra` | Only on the source, only on the target. A missing folder is listed with every file below it. |
| `SizeDiffers`, `TimeDiffers`, `ContentDiffers`, `TypeDiffers` | In both trees, but not the same. Times may differ by 2 seconds, because some file systems store them that way. |
| `ChangedSinceCopy` | Written or created on the source after `-CopyStarted`. |
| `EntryMissing`, `EntryExtra`, `OwnerDiffers`, `InheritanceDiffers` | Permission differences, in `permissions.csv`. For the top folder, entries inherited from above are compared too, because they decide access for everything below. |
| `AccountUnknown` | An owner or explicit entry on the target names an account that does not resolve here: a deleted account, or a local group of the old server, which means nothing on the new one. Listed even when the source has the same entry. |
| `Unreadable`, `PermissionsUnreadable` | Locked, access denied or gone during the run. Gives exit code 2. |
| `NotHashed` | Offline or cloud-only file. Reading it would recall it. Gives exit code 2. |
| `LinkNotFollowed` | Junction or symbolic link. Gives exit code 2 until you exclude it on purpose; compare the place it points to separately. |
| `NameClash` | Two names in one folder differ only in upper and lower case. Gives exit code 2. |

## How long it takes

Measured once on 50,000 file pairs of 2 KB each (100,000 files in 1,000 folders):

| Checks | Time |
|---|---|
| Names, sizes, times | 37 s |
| `-HashSample 5 -Permissions` | 2 min 27 s |
| `-HashAll` | 7 min 26 s |
| `-HashAll -Permissions` | 8 min 9 s |

One Windows 11 desktop (Ryzen 7 3700X), both trees on the same local NVMe disk, antivirus on, other work running at the same time. This is not a figure for a file server: small files cost mostly the opening, large files the reading, and a network share adds its own delay. Time a run on one of your own shares before you plan it into a cutover window.

## Tests

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\Test-CompareFileCopy.ps1
```

One planted fault per run, no administrator rights needed, no test framework. It covers a flipped byte, locked and denied items, a path over 400 characters, Turkish names, names ending in a space or a dot, a real robocopy run, and the same report under three locales. Two checks need more rights (changed owner, symbolic link to a file) and are printed as `SKIP` when the account does not have them.

Not tested: domain accounts, a NAS or other non-Windows target, deduplicated volumes, Windows Server releases before the one on the CI runner, and a computer with long path support switched off.

## Where it fits

Step 7 of the [file server and DFS migration note](../../playbooks/file-server-and-dfs-migration.md), and the "Verify counts, sizes, permissions" step of the [cutover runbook](../../templates/cutover-runbook-template.md). Attach `signoff.md` to the change record.
