# More tests for kits/microsoft-365-weekend-migration/tools/Test-ShareForSharePoint.ps1:
# output folder safety, links, unknown input, pasted addresses, and the list command on the page.
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests\test_share_for_sharepoint_extra.ps1
# Builds its own files in a new folder under -WorkDir, removes only that folder. Exit 0 all passed,
# 1 otherwise. Checks that the computer cannot run are printed as SKIPPED. ASCII only, as in the first file.
param([string]$WorkDir = [IO.Path]::GetTempPath())
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath("$PSScriptRoot\..")
$kit = "$repo\kits\microsoft-365-weekend-migration"
$tool = "$kit\tools\Test-ShareForSharePoint.ps1"
$work = [IO.Path]::Combine([IO.Path]::GetFullPath($WorkDir), 'sp-extra-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($work)
$script:pass = 0; $script:fail = 0; $script:skip = 0; $script:n = 0

function Check([string]$What, $Expected, $Actual) {
    if ("$Expected" -ceq "$Actual") { $script:pass++ }
    else { $script:fail++; Write-Output "FAIL: $What`n  expected: $Expected`n  actual:   $Actual" }
}
function Skip([string]$What) { $script:skip++; Write-Output "SKIPPED: $What" }
function Run([hashtable]$Params) {
    $script:n++
    $out = "$work\out$($script:n)"
    if (-not $Params.ContainsKey('TargetPrefix')) { $Params.TargetPrefix = 'sites/P/Docs' }
    $Params.OutDir = $out
    $text = (& $tool @Params) -join "`n"
    $code = $LASTEXITCODE
    $issues = @(); $folders = @()
    if (Test-Path -LiteralPath "$out\folders.csv") {
        $issues = @(Import-Csv -LiteralPath "$out\issues.csv")
        $folders = @(Import-Csv -LiteralPath "$out\folders.csv")
    }
    [pscustomobject]@{ Code = $code; Text = $text; Issues = $issues; Folders = $folders; Out = $out }
}
function RunChild([string[]]$Arguments) {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $text = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $tool @Arguments 2>&1 | ForEach-Object { "$_" }) -join ' '
    $ErrorActionPreference = $old
    [pscustomobject]@{ Code = $LASTEXITCODE; Text = $text -replace '\s+', ' ' }
}
function WriteList([string[]]$Lines) {
    $script:n++
    $f = "$work\list$($script:n).csv"
    [IO.File]::WriteAllText($f, ($Lines -join "`r`n") + "`r`n", (New-Object Text.UTF8Encoding $false))
    $f
}
function RunList([string[]]$Lines, [hashtable]$More = @{}) {
    $p = @{ InputCsv = (WriteList $Lines); SourceRoot = 'D:\s' }
    foreach ($k in $More.Keys) { $p[$k] = $More[$k] }
    Run $p
}
function Tree([string]$Dir) { (@([IO.Directory]::GetFileSystemEntries($Dir, '*', 'AllDirectories')) | Sort-Object) -join '|' }
function Put([string]$File, [string]$Text = 'x') {
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($File)); [IO.File]::WriteAllText($File, $Text)
}

try {
    # --- 1. The output folder is never inside the source, whatever it is called ------------
    $src = "$work\src"
    Put "$src\a\f.txt"
    Put "$src\a long folder name\g.txt"
    $before = Tree $src
    cmd.exe /c mklink /J "$work\jin" "$src\a" | Out-Null
    cmd.exe /c mklink /J "$work\jsrc" "$src" | Out-Null
    $unc = '\\localhost\' + $src[0] + '$' + $src.Substring(2)
    $cases = @(
        @('plain', $src, "$src\out"),
        @('source with \\?\', "\\?\$src", "$src\out1"),
        @('output through a junction', $src, "$work\jin\out2"),
        @('output with \\?\', $src, "\\?\$src\out4"),
        @('output with \\?\ and ..', $src, "\\?\$work\other\..\src\out5"),
        @('output with /', $src, ($src.Replace('\', '/') + '/out6')),
        @('source through a junction', "$work\jsrc", "$src\out7"),
        @('the source itself', $src, $src)
    )
    if ([IO.Directory]::Exists($unc)) {
        $cases += , @('output through \\localhost', $src, "$unc\out3")
        $cases += , @('source through \\localhost', $unc, "$src\out8")
        $cases += , @('both through \\localhost, one with \\?\UNC', $unc, "\\?\UNC\$($unc.Substring(2))\out9")
        $cases += , @('source below the shared folder, by host address', $src, $unc.Replace('localhost', '127.0.0.1') + '\out10')
    }
    else { Skip 'output folder through \\localhost: the administrative share is not reachable here' }
    $short = (New-Object -ComObject Scripting.FileSystemObject).GetFolder("$src\a long folder name").ShortName
    if ($short -like '*~*') { $cases += , @('8.3 name', "$src\a long folder name", "$src\$short\out11") }
    else { Skip '8.3 names are off on this volume' }
    foreach ($c in $cases) {
        $r = RunChild @('-Path', $c[1], '-TargetPrefix', 'x', '-OutDir', $c[2])
        Check "refused: $($c[0])" "3 True" "$($r.Code) $($r.Text -like '*-OutDir is inside the scanned folder*')"
        Check "nothing written: $($c[0])" $before (Tree $src)
    }
    $r = RunChild @('-InputCsv', (WriteList @('Path,Size,Modified', "$src\a\f.txt,1,2026-01-01")), '-SourceRoot', $src, '-TargetPrefix', 'x', '-OutDir', "$work\jin\out12")
    Check 'refused with a file list too, when the source is on this computer' "3 $before" "$($r.Code) $(Tree $src)"

    # Folders that are outside keep working.
    Check 'a sibling whose name starts the same' 0 (RunChild @('-Path', $src, '-TargetPrefix', 'x', '-OutDir', "$work\src-out")).Code
    if ([IO.Directory]::Exists($unc)) {
        Check 'outside, output through \\localhost' 0 (RunChild @('-Path', $src, '-TargetPrefix', 'x', '-OutDir', $unc.Replace('\src', '\unc-out'))).Code
        Check 'outside, source through \\localhost' 0 (RunChild @('-Path', $unc, '-TargetPrefix', 'x', '-OutDir', "$work\local-out")).Code
    }

    # -Force replaces the result file, not a source file it happens to be linked to.
    [void][IO.Directory]::CreateDirectory("$work\linked")
    cmd.exe /c mklink /H "$work\linked\issues.csv" "$src\a\f.txt" | Out-Null
    $r = RunChild @('-Path', $src, '-TargetPrefix', 'x', '-OutDir', "$work\linked", '-Force')
    Check '-Force does not write through a hard link into the source' '0 x' "$($r.Code) $([IO.File]::ReadAllText("$src\a\f.txt"))"

    # --- 2. Links, cloud files and deduplicated files ---------------------------------------
    Put "$work\elsewhere\CONx\bad#.aspx"
    [void][IO.Directory]::CreateDirectory("$work\s2")
    cmd.exe /c mklink /J "$work\s2\Finance" "$work\elsewhere" | Out-Null
    $r = Run @{ Path = "$work\s2" }
    Check 'only folder is a link: incomplete' '2 True LINK' "$($r.Code) $($r.Text -like 'VERDICT: SCAN INCOMPLETE*') $($r.Issues[0].Rule)"
    Check 'its row says unknown' 'no unknown unknown unknown' "$($r.Folders[0].'Fully checked') $($r.Folders[0].Files) $($r.Folders[0].MB) $($r.Folders[0].Blocking)"
    Check 'its total says unknown' $true ($r.Text -like '*Checked: *size unknown*')
    [void][IO.Directory]::CreateDirectory("$work\s3")
    Put "$work\s3\real\a.txt"
    cmd.exe /c mklink /J "$work\s3\again" "$work\s3\real" | Out-Null
    $r = Run @{ Path = "$work\s3" }
    Check 'link to a place inside the source: checked there, so complete' '0 LINKINSIDE' "$($r.Code) $(@($r.Issues | ForEach-Object Rule) -join ' ')"
    cmd.exe /c mklink "$work\s3\file link" "$work\elsewhere\CONx\bad#.aspx" 2>&1 | Out-Null
    if (Test-Path -LiteralPath "$work\s3\file link") {
        $r = Run @{ Path = "$work\s3" }
        Check 'file link to outside: size unknown' '2 LINK 1' "$($r.Code) $(@($r.Issues | Where-Object Rule -eq 'LINK').Rule) $($r.Folders[-1].'Files without size')"
    }
    else { Skip 'file symbolic link: needs administrator rights or developer mode' }
    # Tag values from Microsoft's MS-FSCC 2.1.2.1. The scan above has loaded the type.
    $tags = @{ junction = 'A0000003 True'; symlink = 'A000000C True'; 'WSL symlink' = 'A000001D True'; DFS = '8000000A True'; DFSR = '80000012 True'; 'NFS link' = '80000014 True'
        'unreadable tag' = '00000000 True'; cloud = '9000001A False'; 'cloud 1' = '9000101A False'; 'cloud F' = '9000F01A False'; dedup = '80000013 False'; WOF = '80000017 False' }
    foreach ($k in $tags.Keys) {
        $hex, $want = $tags[$k].Split(' ')
        $got = try { [ShareCheckNative]::IsLinkTag([Convert]::ToUInt32($hex, 16)) } catch { 'no such function' }
        Check "tag of $k is a link" $want $got
    }
    # What the script reads from Windows, against fsutil: a wrong structure layout must show here.
    $real = [ShareCheckNative]::Identify("\\?\$work\s3\real")
    $fileId = [regex]::Match((fsutil.exe file queryfileid "$work\s3\real"), '0x[0-9a-fA-F]{32}').Value
    Check 'file ID equals fsutil' ([Convert]::ToUInt64($fileId.Substring(18), 16)) $real[2].Split(':')[1]
    $volume = (Get-WmiObject Win32_LogicalDisk -Filter "DeviceID='$($work.Substring(0, 2))'").VolumeSerialNumber
    Check 'volume serial equals Windows' ([Convert]::ToUInt32($volume, 16)) $real[1]
    Check 'tag of a real junction' 'A0000003' ([ShareCheckNative]::Tag("\\?\$work\s3\again").ToString('X8'))
    [void][IO.Directory]::CreateDirectory("$work\empty")
    $r = Run @{ Path = "$work\empty" }
    Check 'empty source is not a clean result' '2 True' "$($r.Code) $($r.Text -like 'VERDICT: SCAN INCOMPLETE*nothing was found*')"

    # DFS Replication's own folder, at any depth.
    Put "$work\s4\Team\f.txt"; Put "$work\s4\Team\DfsrPrivate\Staging\CON.aspx"; Put "$work\s4\DfsrPrivate\x.aspx"
    $r = Run @{ Path = "$work\s4" }
    Check 'DfsrPrivate is left out and named' '0 0 1 True' "$($r.Code) $($r.Issues.Count) $($r.Folders[0].Files) $($r.Text -like '*Left out:  *DfsrPrivate*Team\DfsrPrivate*')"

    # A folder that cannot be read below a readable one.
    Put "$work\s5\Mix\open.txt"; Put "$work\s5\Mix\closed\y.txt"; Put "$work\s5\Fine\z.txt"
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    icacls.exe "$work\s5\Mix\closed" /deny "*${sid}:(RD)" | Out-Null
    try { $r = Run @{ Path = "$work\s5" } } finally { icacls.exe "$work\s5\Mix\closed" /remove:d "*$sid" | Out-Null }
    Check 'partly read folder shows at least' 'no unknown (at least 1)' "$($r.Folders[1].'Fully checked') $($r.Folders[1].Files)"
    Check 'the folder beside it stays exact' 'yes 1' "$($r.Folders[0].'Fully checked') $($r.Folders[0].Files)"
    Check 'headline counts it' $true ($r.Text -like '*0 of 2 top-level folders have blocking issues, 1 not fully checked*')

    # --- 3. File lists with blanks -----------------------------------------------------------
    $h = 'Path,Size,Modified'
    $r = RunList @($h, 'D:\s\a\report.pdf,,2026-01-01', 'D:\s\a\b.txt,3145728,2026-01-01')
    Check 'blank size of a file is not an empty folder and not zero' '2 1 unknown (at least 3)' "$($r.Code) $($r.Folders[0].'Files without size') $($r.Folders[0].MB)"
    Check 'blank size in the total' $true ($r.Text -like '*size unknown, at least 0.0 GB*')
    $r = RunList @($h, 'D:\s\a,,2026-01-01', 'D:\s\a\b.txt,3145728,2026-01-01')
    Check 'blank size of a folder with content is normal' '0 3' "$($r.Code) $($r.Folders[0].MB)"
    $r = RunList @("$h,Type", 'D:\s\a,,2026-01-01,folder', 'D:\s\a\v1.2,,2026-01-01,folder')
    Check 'empty folder with a Type column is normal' '0 yes' "$($r.Code) $($r.Folders[0].'Fully checked')"
    $r = RunList @("$h,Type", 'D:\s\a\c.txt,12 KB,2026-01-01,file')
    Check 'bad size counts against its own folder' 'a 1' "$($r.Folders[0].Folder) $($r.Folders[0].'Not checked')"
    $r = RunList @($h, 'D:\s\a\b.txt,3145728,')
    Check 'blank date is unknown in the row, and in the headline' '0 unknown True' "$($r.Code) $($r.Folders[0].'MB not modified 3 years') $($r.Text -like 'VERDICT: NO BLOCKING ISSUE (age unknown for 1 file)*')"
    $r = RunList @("$h,Type", 'D:\s\a,,2026-01-01,folder', 'D:\s\a,,,not read', 'D:\s\b,,2026-01-01,link', 'D:\s\c,,2026-01-01,link', 'D:\s\c\x.txt,1,2026-01-01,file')
    Check 'unread folder and unfollowed link in a list' '2 no no yes' "$($r.Code) $(@($r.Folders | ForEach-Object { $_.'Fully checked' }) -join ' ')"
    $r = RunList @("$h,Type", 'D:\s\Finance,,,not read', 'D:\s\a\b.txt,1,2026-01-01,file')
    Check 'a folder known only as not read has its own row' 'Finance unknown no' "$($r.Folders[1].Folder) $($r.Folders[1].Files) $($r.Folders[1].'Fully checked')"
    $r = RunList @($h, ',5,2026-01-01', 'D:\s\a\b.txt,1,2026-01-01')
    Check 'blank path' '2 True True' "$($r.Code) $($r.Issues[0].Path -eq 'list row 2') $($r.Text -like '*size unknown*')"
    $r = RunChild @('-InputCsv', (WriteList @($h)), '-SourceRoot', 'D:\s', '-TargetPrefix', 'x', '-OutDir', "$work\e1")
    Check 'list with headers only is an input error' '3 True' "$($r.Code) $($r.Text -like '*no usable rows*')"

    # --- 4. Pasted browser addresses ----------------------------------------------------------
    $one = WriteList @($h, 'D:\s\Forms\a.txt,1,2026-01-01')
    $lib = 'https://c.sharepoint.com/sites/P/Shared%20Documents'
    $deep = 'sites/P/Shared Documents/General/Very long channel folder name'
    $id = '%2Fsites%2FP%2FShared%20Documents%2FGeneral%2FVery%20long%20channel%20folder%20name'
    foreach ($q in "id=$id&viewid=1", "viewid=1&RootFolder=$id&FolderCTID=2", "id=$id%2Fplan%2Epdf&parent=$id") {
        $r = Run @{ InputCsv = $one; SourceRoot = 'D:\s'; TargetPrefix = "$lib/Forms/AllItems.aspx?$q" }
        Check "folder in the address: $($q.Split('=')[0])" "$("$deep/Forms/a.txt".Length) 0" "$($r.Folders[0].'Longest path') $($r.Issues.Count)"
        Check 'the target is shown' $true ($r.Text -like "*Target:    https://c.sharepoint.com/$deep*")
    }
    $r = Run @{ InputCsv = $one; SourceRoot = 'D:\s'; TargetPrefix = "$lib/Forms/AllItems.aspx?id=%2Fsites%2FP%2FShared%20Documents&viewid=1" }
    Check 'id is the library itself: root rule stays on' 'FORMS' $r.Issues[0].Rule
    $r = Run @{ InputCsv = $one; SourceRoot = 'D:\s'; TargetPrefix = 'https://c-my.sharepoint.com/personal/u_example/_layouts/15/onedrive.aspx?id=%2Fpersonal%2Fu%5Fexample%2FDocuments%2FWork&view=0' }
    Check 'OneDrive address' "$('personal/u_example/Documents/Work/Forms/a.txt'.Length) 0" "$($r.Folders[0].'Longest path') $($r.Issues.Count)"
    foreach ($bad in 'https://c.sharepoint.com/:f:/s/P/EabcDEF?e=1', 'https://c.sharepoint.com/sites/P/SitePages/Home.aspx', 'https://c-my.sharepoint.com/personal/u/_layouts/15/onedrive.aspx?view=0',
        "$lib/Forms/AllItems.aspx?id=%2Fsites%2FOther%2FDocs%2FX", "$lib/Forms/AllItems.aspx#InplviewHash1=RootFolder%3D%252Fsites") {
        $r = RunChild @('-InputCsv', $one, '-SourceRoot', 'D:\s', '-TargetPrefix', $bad, '-OutDir', "$work\bad")
        Check "stops on an address it cannot use: $bad" '3 True' "$($r.Code) $($r.Text -like '*-TargetPrefix*')"
    }

    # --- 5. Suggestions are names that are allowed --------------------------------------------
    $u = WriteList @('Path,Size,Modified,Type', '/srv/x/a/CON ,1,2026-01-01,file', '/srv/x/Forms /b.txt,1,2026-01-01,file', '/srv/x/a/plan ,1,2026-01-01,file')
    $r = Run @{ InputCsv = $u; SourceRoot = '/srv/x' }
    Check 'space suggestions' 'Rename it|Rename it|Rename to: plan' ((@($r.Issues | Where-Object Rule -eq 'SPACE' | ForEach-Object Suggestion) | Sort-Object) -join '|')

    # --- 6. The list command on the page gives the same result as a scan ----------------------
    $page = [IO.File]::ReadAllText("$kit\file-share-check.md").Replace("`r", '')
    $m = [regex]::Match($page, '(?s)```powershell\n(\$share = .*?)```')
    Check 'page has a list command' $true $m.Success
    if ($m.Success) {
        $big = "$work\s6"
        [void][IO.Directory]::CreateDirectory("\\?\$big\Deep\$('d' * 120)\$('e' * 120)")
        [IO.File]::WriteAllText("\\?\$big\Deep\$('d' * 120)\$('e' * 120)\long file name.txt", 'abc')
        Put "$big\Shut\in\y.txt"; Put "$big\Plain, with comma\z #1.txt"; [void][IO.Directory]::CreateDirectory("$big\Plain, with comma\v1.2")
        cmd.exe /c mklink /J "$big\Link" "$work\elsewhere" | Out-Null
        icacls.exe "$big\Shut\in" /deny "*${sid}:(RD)" | Out-Null
        Push-Location -LiteralPath $work
        try {
            $code = $m.Groups[1].Value
            $code = $code -replace "(?m)^\`$share = '[^']*'.*$", ('$share = ''\\?\' + $big + '''')
            . ([scriptblock]::Create($code)) | Out-Null
            $scan = Run @{ Path = $big }
        }
        finally { Pop-Location; icacls.exe "$big\Shut\in" /remove:d "*$sid" | Out-Null }
        $list = Run @{ InputCsv = "$work\files.csv"; SourceRoot = $big }
        $flat = { param($x) (@($x | ForEach-Object { ($_.PSObject.Properties | ForEach-Object { $_.Value }) -join '~' }) | Sort-Object) -join "`n" }
        Check 'list from the page: exit code' "2 2" "$($scan.Code) $($list.Code)"
        Check 'list from the page: same rows as the scan' (& $flat $scan.Folders) (& $flat $list.Folders)
        Check 'list from the page: same rules and paths' ((@($scan.Issues | ForEach-Object { "$($_.Rule) $($_.Path)" }) | Sort-Object) -join "`n") ((@($list.Issues | ForEach-Object { "$($_.Rule) $($_.Path)" }) | Sort-Object) -join "`n")
    }
}
finally {
    # Links first, so that nothing behind them can be touched; then the one folder made above.
    foreach ($l in 'jin', 'jsrc', 's2\Finance', 's3\again', 's6\Link') { if ([IO.Directory]::Exists("$work\$l")) { [IO.Directory]::Delete("$work\$l") } }
    [IO.Directory]::Delete('\\?\' + $work, $true)
}
Write-Output "passed: $($script:pass), failed: $($script:fail), skipped: $($script:skip)"
if ($script:fail) { exit 1 }
exit 0
