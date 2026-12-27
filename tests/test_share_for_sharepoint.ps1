# Tests for kits/microsoft-365-weekend-migration/tools/Test-ShareForSharePoint.ps1.
# Plain Windows PowerShell 5.1, no module needed:
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests\test_share_for_sharepoint.ps1
# Builds its own files under -WorkDir, removes them at the end. Exit 0 all passed, 1 otherwise.
# ASCII only, on purpose: Windows PowerShell reads a file without BOM in the local code page.
param([string]$WorkDir = [IO.Path]::GetTempPath())
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath("$PSScriptRoot\..")
$kit = "$repo\kits\microsoft-365-weekend-migration"
$tool = "$kit\tools\Test-ShareForSharePoint.ps1"
$work = [IO.Path]::Combine([IO.Path]::GetFullPath($WorkDir), 'sp-check-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($work)
$inv = [Globalization.CultureInfo]::InvariantCulture
$script:pass = 0; $script:fail = 0; $script:n = 0

function Check([string]$What, $Expected, $Actual) {
    if ("$Expected" -ceq "$Actual") { $script:pass++ }
    else { $script:fail++; Write-Output "FAIL: $What`n  expected: $Expected`n  actual:   $Actual" }
}
function Run([hashtable]$Params, [string]$Target = 'sites/P/Docs') {
    # In-process run: returns exit code, console text and both CSV files.
    $script:n++
    $out = "$work\out$($script:n)"
    if (-not $Params.ContainsKey('TargetPrefix')) { $Params.TargetPrefix = $Target }
    $Params.OutDir = $out
    $text = (& $tool @Params) -join "`n"
    $code = $LASTEXITCODE
    $d = if ($Params.Delimiter) { $Params.Delimiter } else { ',' }
    $issues = @(); $folders = @()
    if (Test-Path -LiteralPath "$out\issues.csv") {
        $issues = @(Import-Csv -LiteralPath "$out\issues.csv" -Delimiter $d)
        $folders = @(Import-Csv -LiteralPath "$out\folders.csv" -Delimiter $d)
    }
    [pscustomobject]@{ Code = $code; Text = $text; Issues = $issues; Folders = $folders; Out = $out }
}
function RunChild([string[]]$Arguments) {
    # Separate process: exit code and error text as a user or a scheduled task sees them.
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $text = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $tool @Arguments 2>&1 | ForEach-Object { "$_" }) -join "`n"
    $ErrorActionPreference = $old
    [pscustomobject]@{ Code = $LASTEXITCODE; Text = $text }
}
function WriteList([string[]]$Lines, [Text.Encoding]$Encoding = (New-Object Text.UTF8Encoding $false)) {
    $script:n++
    $f = "$work\list$($script:n).csv"
    [IO.File]::WriteAllText($f, ($Lines -join "`r`n") + "`r`n", $Encoding)
    $f
}
function RulesFor([string]$Rel, [string]$Kind = 'File', [hashtable]$More = @{}) {
    # Rules reported for one invented path given through a file list with / as separator,
    # so that names Windows refuses can be tested as well.
    $f = WriteList @('Path,Size,Modified,Type', ('"/srv/x/' + $Rel.Replace('"', '""') + '",1,2026-01-01,' + $Kind))
    $p = @{ InputCsv = $f; SourceRoot = '/srv/x' }
    foreach ($k in $More.Keys) { $p[$k] = $More[$k] }
    $r = Run $p
    (@($r.Issues | ForEach-Object { $_.Rule }) | Sort-Object -Unique) -join ' '
}
function MakeFile([string]$Long, [int]$Bytes, [datetime]$When) {
    [void][IO.Directory]::CreateDirectory($Long.Substring(0, $Long.LastIndexOf('\')))
    [IO.File]::WriteAllBytes($Long, (New-Object byte[] $Bytes))
    [IO.File]::SetLastWriteTime($Long, $When)
}

try {
    $bytes = [IO.File]::ReadAllBytes($tool)
    Check 'script is ASCII only, so no BOM is needed' 0 @($bytes | Where-Object { $_ -gt 127 }).Count

    # --- 1. One hit and one near miss for each name rule ---------------------
    foreach ($c in '"', '*', ':', '<', '>', '?', '\', '|') { Check "character $c" 'CHARACTER' (RulesFor "a/b${c}c.txt") }
    Check 'plain name' '' (RulesFor "a/b-c_(1) [2] & 'd', e+f=g.txt")
    Check 'leading space' 'SPACE' (RulesFor 'a/ b.txt')
    Check 'trailing space' 'SPACE' (RulesFor 'a/b.txt ')
    Check 'trailing space on a folder that is only part of a path' 'SPACE' (RulesFor 'a /b.txt')
    Check 'space inside' '' (RulesFor 'a/b c.txt')
    foreach ($w in '.lock', 'CON', 'con', 'PRN', 'AUX', 'NUL', 'COM0', 'com9', 'LPT0', 'LPT9') { Check "reserved $w" 'RESERVED' (RulesFor "a/$w") }
    foreach ($w in 'CONTOSO', 'COM10', 'COM', 'file.lock', 'auxiliary', 'desktop.ini.txt') { Check "near miss $w" '' (RulesFor "a/$w") }
    Check '_vti_ inside' 'VTI' (RulesFor 'a/x_VTI_y.txt')
    Check '_vti without the last underscore' '' (RulesFor 'a/x_vti.txt')
    Check 'forms at the library root' 'FORMS' (RulesFor 'Forms/a.txt')
    Check 'forms deeper' '' (RulesFor 'a/Forms/a.txt')
    Check 'forms, target is a folder in the library' '' (RulesFor 'Forms/a.txt' 'File' @{ TargetIsSubfolder = $true })
    Check 'formsheet' '' (RulesFor 'formsheet/a.txt')
    Check 'folder starting with U+309B' 'FOLDERSTART' (RulesFor ([char]0x309B + 'a/b.txt'))
    Check 'folder starting with U+1027' 'FOLDERSTART' (RulesFor ([char]0x1027 + 'a/b.txt'))
    Check 'file starting with U+309B' '' (RulesFor ('a/' + [char]0x309B + 'b.txt'))
    Check 'hash' 'HASHPERCENT' (RulesFor 'a/b#1.txt')
    Check 'percent' 'HASHPERCENT' (RulesFor 'a/50%.txt')
    Check 'semicolon in a folder' 'SEMICOLON' (RulesFor 'a;b/c.txt')
    Check 'semicolon in a file' '' (RulesFor 'a/b;c.txt')
    Check 'folder ends with a period' 'FOLDERDOT' (RulesFor 'a./c.txt')
    Check 'file ends with a period' '' (RulesFor 'a/c.')
    Check 'leading tilde' 'TILDE' (RulesFor 'a/~b.txt')
    Check 'tilde inside' '' (RulesFor 'a/b~1.txt')
    Check 'Office lock file' 'LEFTBEHIND' (RulesFor 'a/~$b.docx')
    Check 'folder starting with ~$' 'RESERVED' (RulesFor 'a/~$b/c.txt')
    Check 'desktop.ini' 'LEFTBEHIND' (RulesFor 'a/DESKTOP.INI')
    foreach ($x in 'asmx', 'ascx', 'aspx', 'htc', 'jar', 'master', 'swf', 'xap', 'XSF') { Check "type $x" 'SCRIPT' (RulesFor "a/b.$x") }
    foreach ($x in 'asp', 'html', 'js', 'aspx.txt') { Check "type $x" '' (RulesFor "a/b.$x") }
    Check 'tmp' 'TMP' (RulesFor 'a/b.TMP')
    Check 'OneNote' 'ONENOTE' (RulesFor 'a/Open Notebook.onetoc2')
    Check 'name of 255' '' (RulesFor ('a/' + 'b' * 255))
    Check 'name of 256' 'NAME255' (RulesFor ('a/' + 'b' * 256))
    function CaseRules([string]$One, [string]$Two) {
        $f = WriteList @('Path,Size,Modified', "/srv/x/a/$One,1,2026-01-01", "/srv/x/a/$Two,1,2026-01-01")
        @((Run @{ InputCsv = $f; SourceRoot = '/srv/x' }).Issues | ForEach-Object Rule) -join ' '
    }
    Check 'two names differing by case' 'CASE' (CaseRules 'Plan.txt' 'PLAN.txt')
    Check 'two different names' '' (CaseRules 'Plan.txt' 'Plan2.txt')

    # The same letters under a Turkish system, where i and I are not a pair.
    $keep = [Threading.Thread]::CurrentThread.CurrentCulture
    try {
        foreach ($cult in 'tr-TR', 'en-US') {
            [Threading.Thread]::CurrentThread.CurrentCulture = $cult
            Check "$cult desktop.ini" 'LEFTBEHIND' (RulesFor 'a/DESKTOP.INI')
            Check "$cult _VTI_" 'VTI' (RulesFor 'a/_VTI_x')
            Check "$cult case pair with i" 'CASE' (CaseRules 'INFO.txt' 'info.txt')
        }
        # Dates in the regional format of the machine, and an explicit format.
        $f = WriteList @('FullName;Length;LastWriteTime', 'D:\s\a\x.bin;1073741824;03.04.2023 10:00:00')
        [Threading.Thread]::CurrentThread.CurrentCulture = 'tr-TR'
        $r = Run @{ InputCsv = $f; SourceRoot = 'D:\s'; AsOf = '2026-04-04'; Delimiter = ';' }
        Check 'tr-TR date, 3 years and a day' '1024' $r.Folders[0].'MB not modified 3 years'
        [Threading.Thread]::CurrentThread.CurrentCulture = 'en-US'
        $r = Run @{ InputCsv = $f; SourceRoot = 'D:\s'; AsOf = '2026-04-04'; DateFormat = 'dd.MM.yyyy HH:mm:ss' }
        Check 'same date with -DateFormat' '1024' $r.Folders[0].'MB not modified 3 years'
        $r = Run @{ InputCsv = $f; SourceRoot = 'D:\s'; AsOf = '2026-04-04'; DateFormat = 'yyyy' }
        Check 'unreadable date is counted, not guessed' '1' $r.Folders[0].'Files without date'
        $half = WriteList @('Path,Size,Modified', 'D:\s\a\x.bin,1610612736,2026-01-01')
        [Threading.Thread]::CurrentThread.CurrentCulture = 'tr-TR'
        Check 'sizes are whole numbers, same in every region' '1536' (Run @{ InputCsv = $half; SourceRoot = 'D:\s' }).Folders[0].MB
        Check 'semicolon output' '1536' (Run @{ InputCsv = $half; SourceRoot = 'D:\s'; Delimiter = ';' }).Folders[0].MB
    }
    finally { [Threading.Thread]::CurrentThread.CurrentCulture = $keep }

    # --- 2. Limits: one under, exact, one over -------------------------------
    # Target 'sites/P/Docs/' is 13 characters, 'a/' is 2, so the rest is filled up.
    function PathOf([int]$Total) { 'a/' + ('d' * 200) + '/' + ('f' * ($Total - 13 - 2 - 201)) }
    Check 'decoded 399' '' (RulesFor (PathOf 399))
    Check 'decoded 400' '' (RulesFor (PathOf 400))
    Check 'decoded 401' 'PATH' (RulesFor (PathOf 401))
    # Encoded: each space adds 2. The tail has 10 characters, 5 of them spaces.
    $tail = ' a a a a a'
    Check 'encoded 400' '' (RulesFor ((PathOf 380) + $tail))
    Check 'encoded 401' 'PATHENCODED' (RulesFor ((PathOf 381) + $tail))
    # One Turkish letter is 1 character decoded and 6 encoded (two UTF-8 bytes).
    $s = [string][char]0x015F
    Check 'encoded 400 with a Turkish letter' '' (RulesFor ((PathOf 394) + $s))
    Check 'encoded 401 with a Turkish letter' 'PATHENCODED' (RulesFor ((PathOf 395) + $s))
    # Independent count: .NET's own encoder, for characters both treat the same.
    $name = 'M' + [char]0xFC + 'h ' + [char]0x0130 + [char]0x015F + ' ' + [char]0x20AC + ' ' + [char]::ConvertFromUtf32(0x1F4C1) + '.txt'
    $f = WriteList @('Path,Size,Modified', "D:\s\a b\$name,1,2026-01-01")
    $r = Run @{ InputCsv = $f; SourceRoot = 'D:\s'; TargetPrefix = 'sites/My Site/Shared Documents' }
    $want = ('sites', 'My Site', 'Shared Documents', 'a b', $name | ForEach-Object { [Uri]::EscapeDataString($_) }) -join '/'
    Check 'encoded length equals .NET' $want.Length $r.Folders[0].'Longest path encoded'
    Check 'decoded length' "sites/My Site/Shared Documents/a b/$name".Length $r.Folders[0].'Longest path'
    $url = 'https://example.sharepoint.com/sites/My%20Site/Shared%20Documents/Forms/AllItems.aspx?id=1'
    $r = Run @{ InputCsv = $f; SourceRoot = 'D:\s'; TargetPrefix = $url }
    Check 'pasted address: decoded length unchanged' "sites/My Site/Shared Documents/a b/$name".Length $r.Folders[0].'Longest path'
    Check 'pasted address: tenant counted in the encoded length' ('https://example.sharepoint.com/'.Length + $want.Length) $r.Folders[0].'Longest path encoded'

    $f = WriteList @('Path,Size,Modified', "D:\s\a\exact.bin,$(250GB),2026-01-01", "D:\s\a\over.bin,$(250GB + 1),2026-01-01")
    $r = Run @{ InputCsv = $f; SourceRoot = 'D:\s' }
    Check '250 GB passes, one byte more does not' 'D:\s\a\over.bin' (@($r.Issues | Where-Object Rule -eq 'SIZE' | ForEach-Object Path) -join '|')

    # Sync folder of 100 characters plus \ ; 'a\' + name.
    $syncRoot = 'C:\' + 'u' * 97
    $short = @{ SyncRoot = $syncRoot; TargetPrefix = 'l' }
    Check 'local path 256' '' (RulesFor ('a/' + 'b' * 153) 'File' $short)
    Check 'local path 257' 'OFFICEPATH' (RulesFor ('a/' + 'b' * 154) 'File' $short)
    $short.SyncRoot = 'C:\' + 'u' * 147   # 151 with \
    Check 'local path 520' 'OFFICEPATH' (RulesFor ('a/' + 'd' * 200 + '/' + 'b' * 166) 'File' $short)
    Check 'local path 521' 'SYNCPATH' (RulesFor ('a/' + 'd' * 200 + '/' + 'b' * 167) 'File' $short)

    # --- 3. Real files, long paths, odd names, both input modes ---------------
    $src = "$work\share [1] * x".Replace('*', 'star')     # [ ] would be a wildcard for -Path cmdlets
    $long = '\\?\' + $src
    $now = [datetime]'2026-06-15T12:00:00'
    MakeFile "$long\Trail \CON" 10 $now
    MakeFile "$long\Trail \end .txt " 20 $now
    MakeFile "$long\Forms\a#1.docx" 30 $now
    MakeFile ("$long\Deep\" + ('d' * 180) + '\' + ('e' * 180) + '\' + ('f' * 60) + '.txt') 40 $now
    MakeFile "$long\Age\new.bin" 3300000 ([datetime]'2025-06-16')
    MakeFile "$long\Age\y1.bin" 2000 ([datetime]'2025-06-14')
    MakeFile "$long\Age\y3.bin" 4000 ([datetime]'2023-06-14')
    MakeFile "$long\Age\y5.bin" 8000 ([datetime]'2021-06-14')
    MakeFile "$long\=1+1\ok.txt" 5 $now
    MakeFile "$long\root file.txt" 7 $now
    [void][IO.Directory]::CreateDirectory("$long\Empty.")
    $scan = Run @{ Path = $src; AsOf = '2026-06-15' }
    Check 'scan exit code' 1 $scan.Code
    $got = (@($scan.Issues | ForEach-Object { $_.Rule }) | Sort-Object) -join ' '
    Check 'scan rules' 'FOLDERDOT FORMS HASHPERCENT PATH RESERVED SPACE SPACE' $got
    Check 'names with a trailing space are reported exactly' "$src\Trail |$src\Trail \end .txt " ((@($scan.Issues | Where-Object Rule -eq 'SPACE' | ForEach-Object Path) | Sort-Object) -join '|')
    Check 'folder name that looks like a formula is quoted' "'=1+1" (@($scan.Folders | Where-Object { $_.Folder -like '*1+1' })[0].Folder)
    Check 'decision columns are empty' '' (@($scan.Folders | ForEach-Object { $_.'Decision (keep / archive / delete)' }) -join '')

    # The same tree as a list made by a separate walk, with the usual Export-Csv headers.
    $rows = New-Object Collections.Generic.List[string]
    $rows.Add('FullName,Length,LastWriteTime')
    $queue = New-Object Collections.Queue; $queue.Enqueue($long)
    while ($queue.Count) {
        $d = $queue.Dequeue()
        foreach ($x in [IO.Directory]::GetDirectories($d)) { $queue.Enqueue($x); $rows.Add('"' + $x.Substring(4) + '",,') }
        foreach ($x in [IO.Directory]::GetFiles($d)) {
            $i = New-Object IO.FileInfo $x
            $rows.Add('"' + $x.Substring(4) + '",' + $i.Length + ',' + $i.LastWriteTime.ToString('yyyy-MM-dd HH:mm:ss', $inv))
        }
    }
    $list = Run @{ InputCsv = (WriteList $rows.ToArray()); SourceRoot = $src; AsOf = '2026-06-15' }
    $flat = { param($x) (@($x | ForEach-Object { ($_.PSObject.Properties | ForEach-Object { $_.Value }) -join '~' }) | Sort-Object) -join "`n" }
    Check 'file list gives the same issues as the scan' (& $flat $scan.Issues) (& $flat $list.Issues)
    Check 'file list gives the same folder summary' (& $flat $scan.Folders) (& $flat $list.Folders)

    # Totals against robocopy, an independent count of the same tree.
    foreach ($row in $scan.Folders | Where-Object { $_.Folder -in 'Age', 'Deep', 'Forms' }) {
        $rc = robocopy.exe "$src\$($row.Folder)" "$work\nowhere" /L /E /BYTES /NFL /NDL /NJH /R:0 /W:0
        $num = @($rc | Where-Object { $_ -match ':\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s*$' } | ForEach-Object { ,([regex]::Matches($_, '\d+') | ForEach-Object Value) })
        Check "robocopy files in $($row.Folder)" $num[1][0] $row.Files
        Check "robocopy MB in $($row.Folder)" ([Math]::Round([double]$num[2][0] / 1MB)) $row.MB
    }
    # Age columns are cumulative; use sizes large enough to show in GB through a list.
    $g = 1GB
    $f = WriteList @('Path,Size,Modified', "D:\s\Age\new,$g,2025-06-16", "D:\s\Age\y1,$(2*$g),2025-06-14", "D:\s\Age\y3,$(4*$g),2023-06-14", "D:\s\Age\y5,$(8*$g),2021-06-14")
    $a = (Run @{ InputCsv = $f; SourceRoot = 'D:\s'; AsOf = '2026-06-15' }).Folders[0]
    Check 'age columns' '15360 14336 12288 8192' "$($a.MB) $($a.'MB not modified 1 year') $($a.'MB not modified 3 years') $($a.'MB not modified 5 years')"

    # Junction: listed, not followed.
    $j = "$work\junction"; [void][IO.Directory]::CreateDirectory("$j\real"); [IO.File]::WriteAllText("$j\real\CON.txt", 'x')
    cmd.exe /c mklink /J "$j\link" "$src" | Out-Null
    $r = Run @{ Path = $j }
    # It leads outside the source, so its content was not checked: exit 2 and 'unknown', not 0 files.
    Check 'junction is reported and not followed' "2 LINK unknown 1" "$($r.Code) $(@($r.Issues | ForEach-Object Rule) -join ' ') $(@($r.Folders | ForEach-Object { $_.Files }) -join ' ')"
    [IO.Directory]::Delete("$j\link")

    # A folder the account cannot read: exit 2, never a clean result.
    $u = "$work\denied"; [void][IO.Directory]::CreateDirectory("$u\open"); [void][IO.Directory]::CreateDirectory("$u\closed")
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    icacls.exe "$u\closed" /deny "*${sid}:(RD)" | Out-Null
    try { $r = Run @{ Path = $u } } finally { icacls.exe "$u\closed" /remove:d "*$sid" | Out-Null }
    Check 'unreadable folder' "2 NOTCHECKED $u\closed" "$($r.Code) $($r.Issues[0].Rule) $($r.Issues[0].Path)"
    Check 'verdict says incomplete' $true ($r.Text -like 'VERDICT: SCAN INCOMPLETE*')

    # --- 4. File list details -------------------------------------------------
    $f = WriteList @('File Path;Size (bytes);Date modified', 'D:\s\a\b.txt;5;2026-01-01')
    Check 'header names, semicolon' 0 (Run @{ InputCsv = $f; SourceRoot = 'D:\s' }).Code
    $f = WriteList @('Name of file,Bytes,Changed', 'D:\s\a\b.txt,5,2026-01-01')
    Check 'mapped columns' 0 (Run @{ InputCsv = $f; SourceRoot = 'D:\s'; MapColumn = 'Path=Name of file,Modified=Changed' }).Code
    $c = RunChild @('-InputCsv', $f, '-SourceRoot', 'D:\s', '-TargetPrefix', 'x', '-OutDir', "$work\c1")
    Check 'missing column' '3 True' "$($c.Code) $(($c.Text -replace '\s+', ' ') -like '*missing column: Path, Modified*Name of file | Bytes | Changed*')"
    $f = WriteList @('Path,Size,Modified', 'D:\other\b.txt,5,2026-01-01', 'D:\s\a\c.txt,12 KB,2026-01-01')
    $r = Run @{ InputCsv = $f; SourceRoot = 'D:\s' }
    Check 'rows outside the root and bad sizes are not hidden' '2 2' "$($r.Code) $(@($r.Issues | Where-Object Rule -eq 'NOTCHECKED').Count)"
    $tr = 'D:\s\' + [char]0x015F + [char]0x0130 + '\a.txt'
    $f = WriteList @('Path,Size,Modified', "$tr,5,2026-01-01") ([Text.Encoding]::Unicode)
    Check 'UTF-16 list' ($tr.Substring(5, 2)) (Run @{ InputCsv = $f; SourceRoot = 'D:\s' }).Folders[0].Folder
    $rows = @('Path,Size,Modified') + (0..300000 | ForEach-Object { "D:\s\a\$_,1,2026-01-01" })
    $r = Run @{ InputCsv = (WriteList $rows); SourceRoot = 'D:\s' }
    Check 'over 300,000 items' 'ITEMS 300002' "$($r.Issues[0].Rule) $($r.Issues[0].Actual)"

    # --- 5. Safety and exit codes ---------------------------------------------
    $c = RunChild @()
    Check 'no input' 3 $c.Code
    $c = RunChild @('-Path', "$work\not there", '-TargetPrefix', 'x')
    Check 'folder does not exist' 3 $c.Code
    $c = RunChild @('-Path', $src, '-OutDir', "$work\c2")
    Check 'no target' 3 $c.Code
    $c = RunChild @('-Path', $src, '-TargetPrefix', 'x', '-OutDir', "$src\out")
    Check 'refuses to write into the source' '3 False' "$($c.Code) $(Test-Path -LiteralPath "$src\out")"
    $c = RunChild @('-Path', $src, '-TargetPrefix', 'x', '-OutDir', $scan.Out)
    Check 'does not replace earlier results' 3 $c.Code
    $c = RunChild @('-Path', $src, '-TargetPrefix', 'x', '-OutDir', $scan.Out, '-Force')
    Check 'replaces them with -Force' 1 $c.Code
    $rules = @(& $tool -ListRules)
    Check 'every rule has a Microsoft source and a date' 0 @($rules | Where-Object { $_.Source -notmatch '^https://(support|learn)\.microsoft\.com/' -or $_.Checked -notmatch '^\d{4}-\d\d-\d\d$' }).Count

    # --- 6. The page shows what the script really prints ----------------------
    Push-Location -LiteralPath $kit
    try { $text = (& $tool -InputCsv tools\sample-file-list.csv -SourceRoot '\\files.example\Projects' -TargetPrefix 'https://example.sharepoint.com/sites/Projects/Shared Documents' -AsOf 2026-12-01 -OutDir "$work\sample") -join "`n" }
    finally { Pop-Location }
    $page = [IO.File]::ReadAllText("$kit\file-share-check.md").Replace("`r", '')
    $shown = $text.Replace("$work\sample", 'C:\Evidence\Projects')
    Check 'sample exit code' 1 $LASTEXITCODE
    Check 'output on the page is current' $true $page.Contains($shown)
    foreach ($row in $rules) { Check "page names rule $($row.Rule)" $true $page.Contains("``$($row.Rule)``") }
}
finally {
    # \\?\ again: the normal API cannot delete names such as 'CON' or 'Trail '.
    [IO.Directory]::Delete('\\?\' + $work, $true)
}
Write-Output "passed: $($script:pass), failed: $($script:fail)"
if ($script:fail) { exit 1 }
exit 0
