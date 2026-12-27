# Check a file share before moving it to SharePoint or OneDrive: long paths and invalid names

A copy to SharePoint, Teams or OneDrive fails on names and paths that a Windows file server accepts: a folder called `Forms`, a trailing space, a path over 400 characters. [`tools/Test-ShareForSharePoint.ps1`](tools/Test-ShareForSharePoint.ps1) finds them before the weekend. In the same pass it adds up size and age for each top-level folder, so the owner can decide what does not need to move at all.

It runs in Windows PowerShell 5.1, which is already on the server. Nothing to install, no sign-in, and it only reads the share. The results go to a folder outside it; the script stops when it cannot be sure of that.

**When Microsoft's Migration Manager is the better choice:** once the tenant is ready and you will copy with it anyway. Its [scan](https://learn.microsoft.com/en-us/sharepointmigration/mm-scan) reports size, longest path and readiness for each source path, and the same tool then copies the files and, by default, the folder permissions. It needs an [agent on a Windows computer and SharePoint administrator credentials](https://learn.microsoft.com/en-us/sharepointmigration/mm-setup-clients). This script is for the step before that: no tenant, no agent, and size and age for each top-level folder with columns for the owner's decision. It does not replace the Migration Manager scan before the copy.

```powershell
git clone https://github.com/UmutBecan/it-leadership-playbooks
cd it-leadership-playbooks\kits\microsoft-365-weekend-migration
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\Test-ShareForSharePoint.ps1 `
    -Path \\fs01\Projects -TargetPrefix "sites/Projects/Shared Documents" `
    -OutDir C:\Evidence\Projects
```

`-ExecutionPolicy Bypass` applies to this one run only. Read the script first; do not change the policy of the server.

## Example output

This is the output for [`tools/sample-file-list.csv`](tools/sample-file-list.csv), an invented list of 24 files. No real share is behind it. To repeat it:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\Test-ShareForSharePoint.ps1 `
    -InputCsv tools\sample-file-list.csv -SourceRoot \\files.example\Projects `
    -TargetPrefix "https://example.sharepoint.com/sites/Projects/Shared Documents" `
    -AsOf 2026-12-01 -OutDir C:\Evidence\Projects
```

```text
VERDICT: BLOCKING ISSUES
         4 of 7 top-level folders have blocking issues

Source:    \\files.example\Projects (from file list)
Target:    https://example.sharepoint.com/sites/Projects/Shared Documents
Checked:   46 items, 388.9 GB in 7 top-level folders
Issues:    6 blocking, 3 warnings, 2 files to leave behind, 0 not checked

Rule         Severity      Count  Meaning
SPACE        Blocking          1  Name starts or ends with a space
RESERVED     Blocking          1  Name not allowed
FORMS        Blocking          1  File or folder called forms at the root of the library
PATH         Blocking          2  Decoded target path, file name included, is too long
SIZE         Blocking          1  File is larger than the upload limit
PATHENCODED  Warning           1  Target path is too long only when encoded (a space counts as %20)
SCRIPT       Warning           1  File type is refused or does not work while custom script is off, the default
HASHPERCENT  Warning           1  Allowed, but some organizations have not turned on support
LEFTBEHIND   Skip              2  System or Office lock file: not allowed in the library, normally not needed there

Top-level folder                    Files        GB  GB >3 yr  Longest  Blocking  Warnings
Old Servers                             4     310.0     310.0       78         2         1
Harbour Extension                       5      77.8      77.8      445         2         0
Meeting Notes                           3       0.3       0.0       68         1         0
Forms                                   2       0.0       0.0       59         1         0
Bridge Tender                           5       0.4       0.0       93         0         1
Üretim ve İş Güvenliği                  2       0.3       0.0      216         0         1
HR Policies                             2       0.1       0.0       67         0         0
(files in the source folder)            1       0.0       0.0       49         0         0

Written:   issues.csv, folders.csv in C:\Evidence\Projects
Rules:     read from Microsoft's pages on 2026-12-27, not tested against a live tenant. -ListRules shows each source.
```

## Limits

- Checked against Microsoft's published rules on 2026-12-27, not against a live tenant. Test a small sample in your own tenant before the weekend.
- It does not check permissions, links inside documents, open files, blocked file types set by your administrator, or storage quota.
- Reserved names are matched as whole names, as Microsoft lists them: `CON` is reported, `CON.txt` is not.
- Length is counted in UTF-16 units, as Windows does. Microsoft does not say how emoji are counted.
- Junctions, mounted folders, symbolic links and DFS links are listed, not followed. A link that leads outside the source makes the scan incomplete (exit code 2): scan its real folder separately. Cloud files (OneDrive) and deduplicated files are not links and are checked like any other. DFS links and deduplicated volumes were not tested on a real server.
- A folder that the server hides from your account ([access-based enumeration](https://learn.microsoft.com/en-us/windows-server/storage/dfs-namespaces/enable-access-based-enumeration-on-a-namespace)) is not visible to the script either, so it cannot report it as missing.
- `$RECYCLE.BIN`, `System Volume Information` and `DfsrPrivate`, where DFS Replication keeps its own copies, are left out and named in the output.
- Files moved into or out of the share during the scan can be missed. A scan is a snapshot.

## From the output to a decision

`issues.csv` has one row per problem: path, rule, severity, measured value, limit and a suggestion. Give each owner the rows of their own folder. The script never renames anything.

`folders.csv` has one row per top-level folder, with empty columns for the decision, the person and the date. Sizes are whole megabytes (1,024 MB is 1 GB), because Excel misreads decimals from a CSV in some regions. Completed for the example above, with invented roles and decisions, and sizes in GB as on the screen:

| Folder | GB | GB not modified for 3 years | Blocking | Decision | Decided by |
|---|---|---|---|---|---|
| Old Servers | 310.0 | 310.0 | 2 | Archive on the backup server, do not move | IT manager |
| Harbour Extension | 77.8 | 77.8 | 2 | Project closed: archive | Head of projects |
| Meeting Notes | 0.3 | 0.0 | 1 | Keep; rename the folder `2024` that ends with a space | Office manager |
| Forms | 0.0 | 0.0 | 1 | Keep; rename to `Request forms` | HR manager |
| Bridge Tender | 0.4 | 0.0 | 0 | Keep | Tender manager |
| Üretim ve İş Güvenliği | 0.3 | 0.0 | 0 | Keep; shorten two folder names | Production manager |
| HR Policies | 0.1 | 0.0 | 0 | Keep | HR manager |

In this example two decisions take 387.8 GB off the move and leave about 1.2 GB. That remaining figure, not the full size of the share, is what [`window_plan.py`](README.md#plan-the-window-in-one-command) needs as `drive_gb`.

Run the script again after the cleaning, with another `-OutDir`, and keep both results.

## Unknown is not zero

What the script could not read, or was not given, is shown as unknown:

- In `folders.csv` the cell says `unknown (at least 12)`, and `Fully checked` says `no`. On the screen it is `>=12`, or `unknown` when nothing is known.
- The total says `size unknown, at least 1.2 GB`, and the verdict is `SCAN INCOMPLETE` with exit code 2.
- A list row that cannot be used, for example one with a blank path or a stray quote, may belong to any folder. Every folder then says `no` and `unknown (at least ...)` until the row is corrected; `issues.csv` names the row. A row outside `-SourceRoot` is reported but does not change the folders. If no row can be used, the screen says so and counts the rows outside `-SourceRoot`: compare that folder with the paths in the list.
- A file without a modified date does not stop the check of names. Its age is unknown in the row, and the verdict line gives the number of such files.
- In a file list, a row without a size counts as a folder only if the list has something in it, if the type column says so, or if the row also has no date and no extension.

A sum in Excel skips cells with `unknown`, so filter on `Fully checked` before you add up a column. Do not use an `at least` figure as `drive_gb`. Get the missing part read first.

## Make a file list without this script

Use a list when the script may not run on the server. These lines need only Windows PowerShell 5.1. `\\?\` in front of the path lets it read paths over 260 characters.

```powershell
$share = '\\?\UNC\fs01\Projects'   # a local folder: '\\?\D:\Projects'
$type = {
    if (($_.Attributes -band 1024) -and ($_.PSIsContainer -or -not $_.Length)) { 'link' }
    elseif ($_.PSIsContainer) { 'folder' } else { 'file' }
}
$modified = { $_.LastWriteTime.ToString('s') }
Get-ChildItem -LiteralPath $share -Recurse -Force -ErrorAction SilentlyContinue -ErrorVariable missed |
    Select-Object FullName, Length, @{ n = 'Modified'; e = $modified }, @{ n = 'Type'; e = $type } |
    Export-Csv files.csv -NoTypeInformation -Encoding UTF8
$missed | ForEach-Object {
    [pscustomobject]@{ FullName = $_.TargetObject; Length = ''; Modified = ''; Type = 'not read' }
} |
    Export-Csv files.csv -Append -NoTypeInformation -Encoding UTF8
```

The last command adds the folders that could not be read, so the check reports them. Then run the script with `-InputCsv files.csv -SourceRoot \\fs01\Projects`. A list shows a link but not where it leads, so every link in it counts as not checked.

## Why there are two path lengths

Microsoft's pages do not agree on how the 400 characters are counted:

- [SharePoint limits](https://learn.microsoft.com/en-us/office365/servicedescriptions/sharepoint-online-service-description/sharepoint-online-limits) counts the decoded path: a space is one character.
- [File path length limits](https://support.microsoft.com/en-us/onedrive/what-are-file-path-length-limits) gives the decoded path in its table, then says that encoded characters count: a space is three.
- The [Migration Manager scan](https://learn.microsoft.com/en-us/sharepointmigration/mm-scan) counts the encoded path and includes the tenant address.

The script reports both. Over 400 decoded is blocking. Over 400 only when encoded is a warning. The difference is large in languages with accented letters: in the example, one Turkish path is 216 characters decoded and 522 encoded. Give `-TargetPrefix` as a full address to include the tenant in the encoded count.

## Rules

The rules are one table at the top of the script. `-ListRules` prints it with limit, source link and the date each source was read.

| Rule | Reported when |
|---|---|
| **Blocking** | |
| `CHARACTER` | a name contains `" * : < > ? / \ \|` |
| `SPACE` | a name starts or ends with a space |
| `RESERVED` | a name is `.lock`, `CON`, `PRN`, `AUX`, `NUL`, `COM0` to `COM9`, `LPT0` to `LPT9`; or a folder name is `desktop.ini` or starts with `~$` |
| `VTI` | `_vti_` is anywhere in a name |
| `FORMS` | `forms` is at the root of the library |
| `FOLDERSTART` | a folder name starts with U+309B or U+1027 |
| `PATH` | the decoded target path is over 400 characters |
| `SIZE` | a file is over 250 GB |
| `CASE` | two names in one folder differ only by case, possible on Linux and NAS shares |
| `SYNCPATH` | with `-SyncRoot`: the local path is over 520 characters, where the sync app stops |
| **Warning** | |
| `PATHENCODED` | the target path is over 400 characters only when encoded |
| `OFFICEPATH` | with `-SyncRoot`: the local path is over 256 characters, too long for Office desktop apps |
| `NAME255` | a name is over 255 characters |
| `SCRIPT` | the file type needs custom script, which is off by default |
| `HASHPERCENT` | a name contains `#` or `%` |
| `SEMICOLON` | a folder name contains `;` |
| `FOLDERDOT` | a folder name ends with a period |
| `TILDE` | a name starts with `~` |
| `ONENOTE` | a OneNote notebook is present (limit 2 GB each; move it with the OneNote app) |
| `TMP` | the file is a `.tmp` file |
| `LINKINSIDE` | a junction or symbolic link leads to a place inside the source; its content is checked there |
| `ITEMS` | more than 300,000 files and folders in total, Microsoft's recommendation for sync |
| **Not checked** | |
| `LINK` | a junction, mounted folder, symbolic link or DFS link leads outside the source, or the target cannot be found |
| `NOTCHECKED` | a folder could not be read, a list row could not be used, or the source looks empty |
| **Skip (leave behind)** | |
| `LEFTBEHIND` | `desktop.ini` and Office lock files (`~$...`): not allowed in the library and normally not needed there |

Four of these are judgements, not quotes:

- `CASE` is blocking because Microsoft states that OneDrive path names are [not case-sensitive](https://learn.microsoft.com/en-us/onedrive/developer/rest-api/concepts/case-sensitivity). The restrictions page does not mention it.
- `FOLDERDOT` and `TILDE` come only from the [Microsoft Graph page](https://learn.microsoft.com/en-us/graph/onedrive-addressing-driveitems), so they are warnings.
- `SCRIPT` is a warning because one Microsoft page says these files cannot be uploaded and another says some can, but do not work.

Fix blocking issues even when they are few. Microsoft's [migration tool settings page](https://learn.microsoft.com/en-us/sharepointmigration/spmt-settings) says that a package with more than 100 errors is blocked, including the valid files in it.

## Options

| Option | Use |
|---|---|
| `-SyncRoot "C:\Users\longest.username\Contoso\Projects - Documents"` | Checks the local path for people who sync the library. Use the longest profile path you have. |
| `-TargetIsSubfolder` | The target is a folder in the library, such as a Teams channel folder. Put that folder in `-TargetPrefix` too. You can paste the address of the open folder from the browser: the script reads the folder from it and sets this option itself. |
| `-InputCsv files.csv -SourceRoot \\fs01\Projects` | Uses an existing list with path, size in bytes and modified date. Common header names are recognised; others with `-MapColumn "Path=MyHeader"`. For a list from Linux use `/` paths. |
| `-DateFormat "dd.MM.yyyy HH:mm:ss"` | For a list made on a computer with another regional format. |
| `-Delimiter ";"` | Output for Excel in regions where `;` separates CSV columns, such as Turkey and Germany. |
| `-Force` | Replaces earlier results. Without it the script stops, because `folders.csv` may hold decisions. |

Exit codes: `0` no blocking issue, `1` blocking issues, `2` scan incomplete (a folder could not be read, a link was not followed, a list row could not be used, or nothing was found), `3` input error. `2` wins over `1`: a partial scan is never reported as finished.

Run it with an account that can read every folder. Use a server with .NET Framework 4.6.2 or later (Windows Server 2016 or later). A test scan of 226,000 files and folders on the local disk of a desktop PC took 137 seconds; a scan over the network will differ. Age uses the modified date; the last-access date is not used because Windows often does not maintain it.

## Tests

`tests/test_share_for_sharepoint.ps1` at the root of the repository builds its own files, including names such as `CON` and names with a trailing space, and compares the results with robocopy and with a separate file list. It also checks that the example output on this page is current. `tests/test_share_for_sharepoint_extra.ps1` tries to place the output folder inside the source by junction, `\\localhost`, `\\?\` and short name, and covers links, blank values, pasted addresses and the list command above. `tests/test_share_for_sharepoint_lists.ps1` covers lists with unusable rows, names from Linux that Windows does not allow, and a Turkish regional format. `tests/test_share_for_sharepoint_noroot.ps1` covers a list in which no row can be used. Run all four on Windows; the automatic check of this repository runs only the Python tests.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tests\test_share_for_sharepoint.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File tests\test_share_for_sharepoint_extra.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File tests\test_share_for_sharepoint_lists.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File tests\test_share_for_sharepoint_noroot.ps1
```

Next: [plan the window](README.md#plan-the-window-in-one-command) with the cleaned sizes. For the copy itself, see [file server and DFS migration](../../playbooks/file-server-and-dfs-migration.md).
