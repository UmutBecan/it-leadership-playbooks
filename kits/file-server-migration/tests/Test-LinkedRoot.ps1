<#
More tests for Compare-FileCopy.ps1: permissions of a top folder that is a link, items a share can hide, excluded folders.
No Pester. Run with Windows PowerShell 5.1, no administrator rights needed:
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\Test-LinkedRoot.ps1
Everything is created under a new folder in -WorkDir and removed at the end. One free drive letter is used for a moment (subst).
#>
[CmdletBinding()]
param([string]$WorkDir = [IO.Path]::GetTempPath())
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

$tool = Join-Path (Split-Path -Parent $PSScriptRoot) 'tools\Compare-FileCopy.ps1'
$work = Join-Path ([IO.Path]::GetFullPath($WorkDir)) ('linkedroottest-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$old = New-Object DateTime(2026, 1, 12, 9, 30, 0, [DateTimeKind]::Utc)
$script:failures = 0
$script:checks = 0
$script:case = 0
$links = New-Object 'Collections.Generic.List[string]'

function Check([string]$What, [bool]$Ok, $Seen = '') {
    $script:checks++
    if (-not $Ok) { $script:failures++; Write-Output "FAIL  $What  (seen: $Seen)" }
}

function New-Pair([string[]]$Names = @('a.txt', 'sub\b.txt')) {
    $script:case++
    $base = Join-Path $work "t$($script:case)"
    foreach ($tree in 'S', 'T') {
        foreach ($name in $Names) {
            $path = "$base\$tree\$name"
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
            [IO.File]::WriteAllText($path, "sample $name")
            [IO.File]::SetLastWriteTimeUtc($path, $old)
        }
    }
    return $base
}

function New-Link([string]$Path, [string]$To) {
    [void](New-Item -ItemType Junction -Path $Path -Value $To)
    $links.Add($Path)
}

function Add-UsersRead([string]$Path) {
    # One explicit entry more, on this folder only: S-1-5-32-545 is the built-in Users group.
    & icacls.exe $Path /grant '*S-1-5-32-545:R' /Q | Out-Null
    if ($LASTEXITCODE) { throw "icacls failed on $Path" }
}

function Invoke-Tool([string]$From, [string]$To, [string]$Out, [string[]]$More = @(), [string]$Script = $tool) {
    # A child process, so that exit codes are the real ones.
    $ErrorActionPreference = 'Continue'
    $text = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $Script -Source $From -Target $To -OutDir $Out @More 2>&1 | Out-String -Width 500
    $code = $LASTEXITCODE
    $rows = @(); $sign = ''
    if (Test-Path -LiteralPath "$Out\permissions.csv") { $rows = @(Import-Csv -LiteralPath "$Out\permissions.csv" -Encoding UTF8) }
    if (Test-Path -LiteralPath "$Out\signoff.md") { $sign = [IO.File]::ReadAllText("$Out\signoff.md") }
    return [pscustomobject]@{ Code = $code; Rows = $rows; Sign = $sign; Text = $text; Kinds = (@($rows | ForEach-Object { "$($_.RelativePath) $($_.Kind)" }) -join ',') }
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

function Get-NetworkPath([string]$Path) { return '\\localhost\' + $Path.Substring(0, 1) + '$' + $Path.Substring(2) }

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
    $shareHides = 'hides from this account'

    # ----- The top folder is a junction: its own permissions say nothing about the folder it leads to -----
    $p = New-Pair; New-Link "$p\TJ" "$p\T"; New-Link "$p\SJ" "$p\S"; New-Link "$p\TJJ" "$p\TJ"
    $r = Invoke-Tool "$p\S" "$p\TJ" "$p\R1" @('-HashAll', '-Permissions')
    Check 'junction to a copy with equal permissions: exit 0' ($r.Code -eq 0) "$($r.Code) $($r.Text)"
    Add-UsersRead "$p\T"
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R2" @('-Permissions')
    Check 'control, no junction: one extra entry' ($r.Code -eq 1 -and $r.Kinds -ceq '. EntryExtra') "$($r.Code) $($r.Kinds)"
    $r = Invoke-Tool "$p\S" "$p\TJ" "$p\R3" @('-Permissions')
    Check 'Target is a junction: the extra entry behind it is found' ($r.Code -eq 1 -and $r.Kinds -ceq '. EntryExtra') "$($r.Code) $($r.Kinds) $($r.Text)"
    $r = Invoke-Tool "$p\S" "$p\TJJ" "$p\R4" @('-Permissions')
    Check 'Target is a junction to a junction: found' ($r.Code -eq 1 -and $r.Kinds -ceq '. EntryExtra') "$($r.Code) $($r.Kinds) $($r.Text)"
    $r = Invoke-Tool "$p\TJ" "$p\S" "$p\R5" @('-Permissions')
    Check 'Source is a junction: the missing entry is found' ($r.Code -eq 1 -and $r.Kinds -ceq '. EntryMissing') "$($r.Code) $($r.Kinds) $($r.Text)"
    $r = Invoke-Tool "$p\SJ" "$p\TJ" "$p\R6" @('-Permissions')
    Check 'both are junctions: found' ($r.Code -eq 1 -and $r.Kinds -ceq '. EntryExtra') "$($r.Code) $($r.Kinds) $($r.Text)"

    # An entry on the junction itself is not a permission of the tree.
    $p = New-Pair; New-Link "$p\TJ" "$p\T"
    & icacls.exe "$p\TJ" /grant '*S-1-5-32-545:R' /L /Q | Out-Null
    $r = Invoke-Tool "$p\S" "$p\TJ" "$p\R1" @('-Permissions')
    Check 'an entry on the junction itself is no difference' ($r.Code -eq 0) "$($r.Code) $($r.Kinds)"

    # ----- The folder behind the path cannot be found out: not proven, never a match -----
    $p = New-Pair
    $noFinal = New-PatchedTool '$targetChain = Get-FolderChain ($targetRoot + ''\'')' '$targetChain = Get-FolderChain ($targetRoot + ''\''); $unresolvedRoot = $targetChain.Ids[0]; $unresolvedRoot.Final = ''''; $targetChain.Ids[0] = $unresolvedRoot'
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R1" @('-HashAll', '-Permissions') $noFinal
    Check 'no resolved path: exit 2, PermissionsUnreadable' ($r.Code -eq 2 -and $r.Kinds -ceq '. PermissionsUnreadable') "$($r.Code) $($r.Kinds) $($r.Text)"
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R2" @('-HashAll') $noFinal
    Check 'no resolved path, permissions not requested: exit 0' ($r.Code -eq 0) "$($r.Code) $($r.Text)"
    New-Link "$p\TJ" "$p\T"
    # The path stays the junction, as a server may report it.
    $stillLink = New-PatchedTool '$targetChain = Get-FolderChain ($targetRoot + ''\'')' '$targetChain = Get-FolderChain ($targetRoot + ''\''); $linkRoot = $targetChain.Ids[0]; $linkRoot.Final = $targetRoot; $targetChain.Ids[0] = $linkRoot'
    $r = Invoke-Tool "$p\S" "$p\TJ" "$p\R3" @('-HashAll', '-Permissions') $stillLink
    Check 'resolved path is still a link: exit 2, PermissionsUnreadable' ($r.Code -eq 2 -and $r.Kinds -ceq '. PermissionsUnreadable') "$($r.Code) $($r.Kinds) $($r.Text)"

    # ----- Network paths -----
    $p = New-Pair
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R1" @('-HashAll')
    Check 'local paths: no remark about hidden items' ($r.Code -eq 0 -and $r.Sign -notmatch $shareHides) $r.Sign
    if ([IO.Directory]::Exists((Get-NetworkPath $p))) {
        $r = Invoke-Tool "$p\S" (Get-NetworkPath "$p\T") "$p\R2" @('-HashAll', '-Permissions')
        Check 'Target on a share: the sign-off names hidden items as not checked' ($r.Code -eq 0 -and $r.Sign -match "(?s)## Not checked.*$shareHides.*## Decision") "$($r.Code) $($r.Text) $($r.Sign)"
        $r = Invoke-Tool (Get-NetworkPath "$p\S") "$p\T" "$p\R3" @('-HashAll')
        Check 'Source on a share: the same remark' ($r.Code -eq 0 -and $r.Sign -match $shareHides) "$($r.Code) $($r.Text)"
        $letter = [string](@('Q', 'P', 'O', 'N', 'M', 'L', 'K', 'J') | Where-Object { -not [IO.Directory]::Exists("${_}:\") -and -not (Get-PSDrive -Name $_ -ErrorAction SilentlyContinue) } | Select-Object -First 1)
        if ($letter) {
            & subst.exe "${letter}:" (Get-NetworkPath "$p\T")
            $r = Invoke-Tool "$p\S" "${letter}:\" "$p\R5" @('-HashAll', '-Permissions')
            Check 'Target is a drive letter for a share: the same remark' ($r.Code -eq 0 -and $r.Sign -match $shareHides) "$($r.Code) $($r.Text)"
            & subst.exe "${letter}:" /D; $letter = ''
        }
        else { Write-Output 'SKIP  drive letter for a share: no free letter' }
        New-Link "$p\TJ" "$p\T"; Add-UsersRead "$p\T"
        $r = Invoke-Tool "$p\S" (Get-NetworkPath "$p\TJ") "$p\R4" @('-HashAll', '-Permissions')
        Check 'junction reached over the network: the extra entry is found, or not proven' (($r.Code -eq 1 -and $r.Kinds -ceq '. EntryExtra') -or ($r.Code -eq 2 -and $r.Kinds -ceq '. PermissionsUnreadable')) "$($r.Code) $($r.Kinds) $($r.Text)"
    }
    else { Write-Output 'SKIP  network paths: this account cannot open the administrative share of this computer' }

    # ----- An excluded folder is one name, but not one item -----
    $p = New-Pair @('keep.txt', 'big\1.txt', 'big\2.txt', 'big\deep\3.txt', 'x.tmp')
    [IO.File]::WriteAllText("$p\ex.txt", 'big')
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R1" @('-HashAll', '-ExcludeList', "$p\ex.txt")
    $said = [regex]::Escape('(1 names excluded; excluded folders with everything below them)')
    Check 'excluded folder: the result line and the sign-off say what that covers' ($r.Code -eq 0 -and $r.Text -match "RESULT: MATCH.*$said" -and $r.Sign -match "Result: MATCH.*$said") $r.Text
    [IO.Directory]::Delete("$p\S\big", $true)
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R2" @('-HashAll', '-ExcludeList', "$p\ex.txt")
    Check 'excluded folder that is only on the target: the same' ($r.Code -eq 0 -and $r.Text -match $said) $r.Text
    [IO.File]::WriteAllText("$p\ex.txt", "big`r`n*.tmp")
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R3" @('-HashAll', '-ExcludeList', "$p\ex.txt")
    Check 'a folder and a file: two names' ($r.Code -eq 0 -and $r.Text -match '\(2 names excluded; excluded folders') $r.Text
    [IO.File]::WriteAllText("$p\ex.txt", '*.tmp')
    [IO.Directory]::Delete("$p\T\big", $true)
    $r = Invoke-Tool "$p\S" "$p\T" "$p\R4" @('-HashAll', '-ExcludeList', "$p\ex.txt")
    Check 'files only: the plain count is exact' ($r.Code -eq 0 -and $r.Text -match '\(1 items excluded\)') $r.Text
}
finally {
    if ($letter) { & subst.exe "${letter}:" /D }
    foreach ($link in $links) { try { [IO.Directory]::Delete($link) } catch { Write-Output "Could not remove $link" } }
    [IO.Directory]::Delete($work, $true)
}

"$($script:checks) checks, $($script:failures) failed"
if ($script:failures) { exit 1 }
exit 0
