<#
More tests for Compare-FileCopy.ps1: one folder reached by two paths, exclusions, and a report that cannot be finished.
No Pester. Run with Windows PowerShell 5.1, no administrator rights needed:
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\Test-FolderIdentity.ps1
Everything is created under a new folder in -WorkDir and removed at the end. One free drive letter is used for a moment (subst).
#>
[CmdletBinding()]
param([string]$WorkDir = [IO.Path]::GetTempPath())
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

$tool = Join-Path (Split-Path -Parent $PSScriptRoot) 'tools\Compare-FileCopy.ps1'
$work = Join-Path ([IO.Path]::GetFullPath($WorkDir)) ('identitytest-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$old = New-Object DateTime(2026, 1, 12, 9, 30, 0, [DateTimeKind]::Utc)
$script:failures = 0
$script:checks = 0
$script:case = 0
$links = New-Object 'Collections.Generic.List[string]'

function Check([string]$What, [bool]$Ok, $Seen = '') {
    $script:checks++
    if (-not $Ok) { $script:failures++; Write-Output "FAIL  $What  (seen: $Seen)" }
}

function Set-File([string]$Path, [string]$Text) {
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Path))
    [IO.File]::WriteAllText($Path, $Text)
    [IO.File]::SetLastWriteTimeUtc($Path, $old)
}

function New-Pair([string[]]$Names = @('a.txt', 'sub\b.txt')) {
    $script:case++
    $base = Join-Path $work "t$($script:case)"
    foreach ($tree in 'S', 'T') { foreach ($name in $Names) { Set-File "$base\$tree\$name" "sample $name" } }
    return $base
}

function New-Link([string]$Path, [string]$To) {
    [void](New-Item -ItemType Junction -Path $Path -Value $To)
    $links.Add($Path)
}

function Invoke-Tool([string]$From, [string]$To, [string]$Out, [string[]]$More = @(), [string]$Script = $tool) {
    # A child process, so that exit codes are the real ones.
    $ErrorActionPreference = 'Continue'
    $text = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $Script -Source $From -Target $To -OutDir $Out @More 2>&1 | Out-String -Width 500
    $code = $LASTEXITCODE
    $rows = @(); $sign = ''
    if (Test-Path -LiteralPath "$Out\differences.csv") { $rows = @(Import-Csv -LiteralPath "$Out\differences.csv" -Encoding UTF8) }
    if (Test-Path -LiteralPath "$Out\signoff.md") { $sign = [IO.File]::ReadAllText("$Out\signoff.md") }
    return [pscustomobject]@{ Code = $code; Rows = $rows; Sign = $sign; Text = $text }
}

function New-PatchedTool([string]$Find, [string]$Replace) {
    # A copy of the tool with one planted fault, for situations that a test computer cannot produce.
    $text = [IO.File]::ReadAllText($tool)
    if (-not $text.Contains($Find)) { Check "the tool still contains: $Find" $false | Out-Host; return $tool }
    $script:case++
    $copy = Join-Path $work "patched$($script:case).ps1"
    [IO.File]::WriteAllText($copy, $text.Replace($Find, $Replace))
    return $copy
}

function Get-Names([string]$Folder) { return (Get-ChildItem -LiteralPath $Folder -Recurse -Force | ForEach-Object FullName | Sort-Object) -join "`n" }

[void](New-Item -ItemType Directory -Path $work)
# Fixed permissions for the test folder. A CREATOR OWNER entry on the disk would add entries of its own to every new folder.
$workInfo = New-Object IO.DirectoryInfo($work); $workAcl = New-Object Security.AccessControl.DirectorySecurity
$workAcl.SetAccessRuleProtection($true, $false)
foreach ($sid in [Security.Principal.WindowsIdentity]::GetCurrent().User.Value, 'S-1-5-18', 'S-1-5-32-544') {
    $workAcl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule((New-Object Security.Principal.SecurityIdentifier($sid)), 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')))
}
$workInfo.SetAccessControl($workAcl)
$letter = ''
try {
    # ----- Source and Target are one folder, reached by two paths -----
    $p = New-Pair; $all = @('-HashAll', '-Permissions')
    New-Link "$p\Alias" "$p\S"
    $r = Invoke-Tool "$p\S" "$p\Alias" "$p\R1" $all
    Check 'Target is a junction to Source: exit 3' ($r.Code -eq 3 -and $r.Text -match 'same folder' -and -not (Test-Path -LiteralPath "$p\R1")) "$($r.Code) $($r.Text)"
    $r = Invoke-Tool "$p\Alias" "$p\S" "$p\R2" $all
    Check 'Source is a junction to Target: exit 3' ($r.Code -eq 3) "$($r.Code) $($r.Text)"
    New-Link "$p\AliasSub" "$p\S\sub"
    $r = Invoke-Tool "$p\S" "$p\AliasSub" "$p\R3" $all
    Check 'Target is a junction to a folder inside Source: exit 3' ($r.Code -eq 3 -and $r.Text -match 'inside the other') "$($r.Code) $($r.Text)"
    $r = Invoke-Tool "$p\AliasSub" "$p\S" "$p\R4" $all
    Check 'Source is a junction to a folder inside Target: exit 3' ($r.Code -eq 3) "$($r.Code) $($r.Text)"
    New-Link "$p\AliasT" "$p\T"
    $r = Invoke-Tool "$p\S" "$p\AliasT" "$p\R5" $all
    Check 'a junction to a real copy still matches' ($r.Code -eq 0) "$($r.Code) $($r.Text)"

    $letter = [string](@('Q', 'P', 'O', 'N', 'M', 'L', 'K', 'J') | Where-Object { -not [IO.Directory]::Exists("${_}:\") -and -not (Get-PSDrive -Name $_ -ErrorAction SilentlyContinue) } | Select-Object -First 1)
    if ($letter) {
        & subst.exe "${letter}:" "$p\S"
        $r = Invoke-Tool "$p\S" "${letter}:\" "$p\R6" $all
        Check 'Target is a subst drive of Source: exit 3' ($r.Code -eq 3) "$($r.Code) $($r.Text)"
        $r = Invoke-Tool "$p\S" "$p\T" "${letter}:\rep"
        Check 'OutDir on a subst drive of Source: exit 3, nothing written' ($r.Code -eq 3 -and -not (Test-Path -LiteralPath "$p\S\rep")) "$($r.Code) $($r.Text)"
        & subst.exe "${letter}:" /D; $letter = ''
    }
    else { Write-Output 'SKIP  subst drive (no free letter)' }

    $share = '\\localhost\' + $p.Substring(0, 1) + '$' + $p.Substring(2)
    if ([IO.Directory]::Exists("$share\S")) {
        $r = Invoke-Tool "$p\S" "$share\S" "$p\R7" $all
        Check 'Target is the network path of Source: exit 3' ($r.Code -eq 3) "$($r.Code) $($r.Text)"
        $r = Invoke-Tool "$p\S" "$share\S\sub" "$p\R8" $all
        Check 'Target is the network path of a folder inside Source: exit 3' ($r.Code -eq 3) "$($r.Code) $($r.Text)"
        $r = Invoke-Tool "$p\S" "$p\T" "$share\S\rep"
        Check 'OutDir is a network path into Source: exit 3, nothing written' ($r.Code -eq 3 -and -not (Test-Path -LiteralPath "$p\S\rep")) "$($r.Code) $($r.Text)"
        $r = Invoke-Tool "$p\S" "$p\T" "$share\R9" $all
        Check 'OutDir is a network path outside both trees: allowed' ($r.Code -eq 0 -and (Test-Path -LiteralPath "$p\R9\signoff.md")) "$($r.Code) $($r.Text)"
    }
    else { Write-Output 'SKIP  network paths (no access to the administrative share)' }

    # ----- OutDir reaches a tree through a junction -----
    $before = (Get-Names "$p\S") + (Get-Names "$p\T")
    foreach ($out in "$p\Alias\rep", "$p\Alias\new\deeper\rep", "$p\Alias", "$p\AliasSub\rep", "$p\AliasT\rep") {
        $r = Invoke-Tool "$p\S" "$p\T" $out @('-HashAll')
        Check "OutDir through a junction into a tree: exit 3: $($out.Substring($p.Length))" ($r.Code -eq 3 -and $r.Text -match 'OutDir') "$($r.Code) $($r.Text)"
    }
    Check 'nothing was created in either tree' (((Get-Names "$p\S") + (Get-Names "$p\T")) -ceq $before) (Get-Names "$p\S")
    [void][IO.Directory]::CreateDirectory("$p\Elsewhere"); New-Link "$p\AliasElse" "$p\Elsewhere"
    $r = Invoke-Tool "$p\S" "$p\T" "$p\AliasElse\rep" @('-HashAll')
    Check 'OutDir through a junction to another place is allowed' ($r.Code -eq 0 -and (Test-Path -LiteralPath "$p\Elsewhere\rep\signoff.md")) "$($r.Code) $($r.Text)"
    [void][IO.Directory]::CreateDirectory("$p\Elsewhere2"); New-Link "$p\Dangling" "$p\Elsewhere2"; [IO.Directory]::Delete("$p\Elsewhere2")
    $r = Invoke-Tool "$p\S" "$p\T" "$p\Dangling\rep"
    Check 'OutDir through a junction that leads nowhere: exit 3' ($r.Code -eq 3) "$($r.Code) $($r.Text)"

    # ----- The server does not give usable folder numbers -----
    $p = New-Pair
    $blind = New-PatchedTool 'if (-not [FileCopyCheck.Native]::Identify($Path, [ref]$data)) { return $null }' 'if ($Path -like ''*\T\*'') { return $null }; [void][FileCopyCheck.Native]::Identify($Path, [ref]$data)'
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R" $all $blind
    Check 'identity unknown: exit 2, not a match' ($r.Code -eq 2 -and $r.Rows.Count -eq 1 -and $r.Rows[0].Kind -ceq 'IdentityUnknown' -and $r.Sign -match 'INCOMPLETE') "$($r.Code) $($r.Text)"
    $blindOut = New-PatchedTool 'if (-not [FileCopyCheck.Native]::Identify($Path, [ref]$data)) { return $null }' 'if ($Path -notmatch ''\\[ST]\\'') { return $null }; [void][FileCopyCheck.Native]::Identify($Path, [ref]$data)'
    $r = Invoke-Tool "$p\S" "$p\T" "$p\Rx" $all $blindOut
    Check 'place of OutDir unknown: exit 3, nothing written' ($r.Code -eq 3 -and -not (Test-Path -LiteralPath "$p\Rx")) "$($r.Code) $($r.Text)"

    # ----- One folder on both sides below the top, for example a DFS link that does not look like a link -----
    $p = New-Pair; [IO.Directory]::Delete("$p\T\sub", $true); New-Link "$p\T\sub" "$p\S\sub"
    $noLinks = New-PatchedTool 'return (data.ReparseTag & 0x20000000) != 0;' 'return false;'
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R" $all $noLinks
    Check 'same folder below the top: exit 2, not a match' ($r.Code -eq 2 -and $r.Rows.Count -eq 1 -and $r.Rows[0].Kind -ceq 'SameFolder' -and $r.Rows[0].RelativePath -ceq 'sub') "$($r.Code) $($r.Text)"

    # ----- The decision itself, with invented numbers -----
    $tokens = $null; $errors = $null
    $ast = [Management.Automation.Language.Parser]::ParseFile($tool, [ref]$tokens, [ref]$errors)
    $wanted = 'Compare-Identity', 'Test-OutsideTree'
    $found = @($ast.FindAll({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $wanted -ccontains $node.Name }, $true))
    Check 'decision functions found in the tool' ($found.Count -eq 2)
    if ($found.Count -eq 2) {
        foreach ($function in $found) { . ([scriptblock]::Create($function.Extent.Text)) }
        function New-Id([uint32]$Serial, [uint64]$Index, [long]$Created = 7) { return [pscustomobject]@{ Serial = $Serial; Index = $Index; Created = $Created; Final = '' } }
        foreach ($t in @(
                @('same numbers', (New-Id 1 5), (New-Id 1 5 8), 'same'),
                @('other folder on the volume', (New-Id 1 5), (New-Id 1 6), 'different'),
                @('other volume', (New-Id 1 5), (New-Id 2 6), 'different'),
                @('two volume roots: same folder number, other age', (New-Id 1 5 7), (New-Id 2 5 8), 'different'),
                @('same folder number and creation time under two volume numbers', (New-Id 1 5), (New-Id 2 5), 'unknown'),
                @('no folder number', (New-Id 1 0), (New-Id 1 0), 'unknown'),
                @('folder number not representable', (New-Id 1 ([uint64]::MaxValue)), (New-Id 1 ([uint64]::MaxValue)), 'unknown'),
                @('one side unknown', (New-Id 1 5), $null, 'unknown'))) {
            $seen = Compare-Identity $t[1] $t[2]
            Check "decision: $($t[0]) = $($t[3])" ($seen -ceq $t[3]) $seen
        }
        $seen = Compare-Identity (New-Id 1 5) (New-Id 2 5) $true
        Check 'decision: the same on two local disks = different' ($seen -ceq 'different') $seen
        $tree = [pscustomobject]@{ Ids = @((New-Id 1 20), (New-Id 1 10)); ToVolumeRoot = $false }
        $inside = [pscustomobject]@{ Ids = @((New-Id 1 30), (New-Id 1 20)); ToVolumeRoot = $false }
        $beside = [pscustomobject]@{ Ids = @((New-Id 1 31), (New-Id 1 10)); ToVolumeRoot = $false }
        $otherShare = [pscustomobject]@{ Ids = @((New-Id 1 40), (New-Id 1 41)); ToVolumeRoot = $false }
        $local = [pscustomobject]@{ Ids = @((New-Id 1 40), (New-Id 1 5)); ToVolumeRoot = $true }
        $otherDisk = [pscustomobject]@{ Ids = @(, (New-Id 2 40)); ToVolumeRoot = $false }
        Check 'report inside the tree' (-not (Test-OutsideTree $inside $tree))
        Check 'report beside the tree under one share' (Test-OutsideTree $beside $tree)
        Check 'report on another share of the same volume is not proven to be outside' (-not (Test-OutsideTree $otherShare $tree))
        Check 'report on the same volume, path known up to the volume root' (Test-OutsideTree $local $tree)
        Check 'report on another volume' (Test-OutsideTree $otherDisk $tree)
    }

    # ----- Exclusions: [ ] and ` are ordinary characters -----
    $p = New-Pair @('keep.txt', 'report[1].txt', 'report1.txt', 'x`y.txt', 'xy.txt'); Set-File "$p\T\report1.txt" 'changed'
    [IO.File]::WriteAllText("$p\ex.txt", 'report[1].txt')
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R1" @('-HashAll', '-ExcludeList', "$p\ex.txt")
    Check 'report[1].txt does not exclude report1.txt' ($r.Code -eq 1 -and $r.Rows.Count -eq 1 -and $r.Rows[0].RelativePath -ceq 'report1.txt' -and $r.Sign -match '\(1 items\)') "$($r.Code) $($r.Text)"
    [IO.File]::WriteAllText("$p\ex.txt", "a[`r`nx``y.txt`r`nreport?.TXT")
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R2" @('-HashAll', '-ExcludeList', "$p\ex.txt")
    Check 'a single [ is no error; * and ? stay wildcards' ($r.Code -eq 0 -and $r.Text -match '3 in both') "$($r.Code) $($r.Text)"
    Check 'the result line counts the exclusions' ($r.Text -match 'RESULT: MATCH.*\(2 items excluded\)' -and $r.Sign -match 'Result: MATCH.*\(2 items excluded\)') $r.Text
    Check 'the sign-off names what was excluded' ($r.Sign -match '(?m)^\s+report1\.txt\r?$' -and $r.Sign -match '(?m)^\s+x`y\.txt\r?$') $r.Sign
    $p = New-Pair (@('a.txt') + (1..25 | ForEach-Object { "f$_.tmp" })); [IO.File]::WriteAllText("$p\ex.txt", '*.tmp')
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R" @('-HashAll', '-ExcludeList', "$p\ex.txt")
    Check 'a long list of exclusions is cut at 20' ($r.Code -eq 0 -and [regex]::Matches($r.Sign, '(?m)^\s+f\d+\.tmp\r?$').Count -eq 20 -and $r.Sign -match '\.\.\. and 5 more') $r.Sign
    $p = New-Pair
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R" @('-HashAll')
    Check 'no exclusions, no remark' ($r.Code -eq 0 -and $r.Text -notmatch 'excluded') $r.Text
    Check 'the sign-off says that letter case was not checked' ($r.Sign -match '(?i)upper and lower case of names') $r.Sign

    # ----- A report that cannot be finished has no sign-off -----
    $p = New-Pair
    $broken = New-PatchedTool '    $ended = [DateTimeOffset]::Now' '    $ended = [DateTimeOffset]::Now; $differencesFile.BaseStream.Dispose()'
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R" @() $broken
    Check 'CSV that cannot be written out: exit 2, no signoff.md' ($r.Code -eq 2 -and $r.Text -match 'no sign-off written' -and -not (Test-Path -LiteralPath "$p\R\signoff.md")) "$($r.Code) $($r.Text)"

    # ----- cmd.exe: a backslash before the closing quote swallows the next arguments -----
    [IO.File]::WriteAllText("$p\run.cmd", "@powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$tool`" -Source `"$p\S\`" -Target `"$p\T`" -OutDir `"$p\R2`"`r`n@exit /b %ERRORLEVEL%`r`n")
    $ErrorActionPreference = 'Continue'; $text = & cmd.exe /d /c "$p\run.cmd" 2>&1 | Out-String -Width 500; $code = $LASTEXITCODE; $ErrorActionPreference = 'Stop'
    Check 'trailing backslash from cmd.exe: exit 3 with a useful message' ($code -eq 3 -and $text -match 'backslash') "$code $text"
}
finally {
    if ($letter) { & subst.exe "${letter}:" /D }
    foreach ($link in $links) { try { [IO.Directory]::Delete($link) } catch { Write-Output "Could not remove $link" } }
    [IO.Directory]::Delete($work, $true)
}

"$($script:checks) checks, $($script:failures) failed"
if ($script:failures) { exit 1 }
exit 0
