<#
Tests for Compare-FileCopy.ps1. No Pester. Run with Windows PowerShell 5.1, no administrator rights needed:
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\Test-CompareFileCopy.ps1
Everything is created under a new folder in -WorkDir and removed at the end.
#>
[CmdletBinding()]
param([string]$WorkDir = [IO.Path]::GetTempPath())
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

$kit = Split-Path -Parent $PSScriptRoot
$tool = Join-Path $kit 'tools\Compare-FileCopy.ps1'
$demo = Join-Path $kit 'demo\New-DemoTrees.ps1'
$work = Join-Path ([IO.Path]::GetFullPath($WorkDir)) ('copytest-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$old = New-Object DateTime(2026, 1, 12, 9, 30, 0, [DateTimeKind]::Utc)
$late = New-Object DateTime(2026, 3, 14, 9, 0, 0, [DateTimeKind]::Utc)
$copyStarted = '2026-03-13T18:00:00Z'
$script:failures = 0
$script:checks = 0
$script:case = 0

function Check([string]$What, [bool]$Ok, $Seen = '') {
    $script:checks++
    if (-not $Ok) { $script:failures++; Write-Output "FAIL  $What  (seen: $Seen)" }
}

function Get-Ext([string]$Path) { return '\\?\' + $Path }

function Set-File([string]$Path, [string]$Text = 'sample', [DateTime]$Time = $old) {
    $ext = Get-Ext $Path
    [void][IO.Directory]::CreateDirectory($ext.Substring(0, $ext.LastIndexOf('\')))
    [IO.File]::WriteAllText($ext, $Text)
    [IO.File]::SetCreationTimeUtc($ext, $old)
    [IO.File]::SetLastWriteTimeUtc($ext, $Time)
}

function New-Pair([string[]]$Names = @('a.txt', 'sub\b.txt', 'sub\c.txt')) {
    # A fresh pair of identical trees. Returns its folder.
    $script:case++
    $base = Join-Path $work "t$($script:case)"
    foreach ($tree in 'S', 'T') { foreach ($name in $Names) { Set-File "$base\$tree\$name" "sample $name" } }
    return $base
}

function Invoke-Tool([string]$Base, [string[]]$More = @(), [string]$Out = "$Base\R$([Guid]::NewGuid().ToString('N').Substring(0, 6))") {
    # A child process, so that exit codes are the real ones.
    $ErrorActionPreference = 'Continue'
    $text = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $tool -Source "$Base\S" -Target "$Base\T" -OutDir $Out @More 2>&1 | Out-String
    $code = $LASTEXITCODE
    $rows = @(); $perms = @(); $sign = ''
    if (Test-Path -LiteralPath "$Out\differences.csv") { $rows = @(Import-Csv -LiteralPath "$Out\differences.csv" -Encoding UTF8) }
    if (Test-Path -LiteralPath "$Out\permissions.csv") { $perms = @(Import-Csv -LiteralPath "$Out\permissions.csv" -Encoding UTF8) }
    if (Test-Path -LiteralPath "$Out\signoff.md") { $sign = [IO.File]::ReadAllText("$Out\signoff.md") }
    return [pscustomobject]@{ Code = $code; Rows = $rows; Perms = $perms; Sign = $sign; Text = $text; Out = $Out }
}

function Test-One($Run, [int]$Code, [string]$Kind, [string]$Path) {
    # Exactly one difference, of this kind, at this path.
    $seen = ($Run.Rows | ForEach-Object { "$($_.Kind) $($_.RelativePath)" }) -join '; '
    return $Run.Code -eq $Code -and $Run.Rows.Count -eq 1 -and $Run.Rows[0].Kind -ceq $Kind -and $Run.Rows[0].RelativePath -ceq $Path
}

function Get-Snapshot([string]$Folder) {
    $lines = foreach ($item in Get-ChildItem -LiteralPath $Folder -Recurse -Force | Sort-Object FullName) {
        $hash = if ($item.PSIsContainer) { '' } else { (Get-FileHash -LiteralPath $item.FullName).Hash }
        # Ask the item itself: the times in a folder listing can lag behind.
        "$($item.FullName)|$([IO.File]::GetLastWriteTimeUtc($item.FullName).Ticks)|$($item.CreationTimeUtc.Ticks)|$($item.Attributes)|$hash|$((Get-Acl -LiteralPath $item.FullName).Sddl)"
    }
    return $lines -join "`n"
}

function Show-Perms([string]$Base, $Run) {
    # For a failed permission check: the rows and the descriptors behind them.
    $lines = @($Run.Text) + @($Run.Perms | ForEach-Object { $_.PSObject.Properties.Value -join ' | ' })
    foreach ($path in $Base, "$Base\S", "$Base\T", "$Base\S\a.txt", "$Base\T\a.txt") { $lines += "$path $((Get-Acl -LiteralPath $path).Sddl)" }
    return $lines -join "`n"
}

function Edit-Acl([string]$Path, [scriptblock]$Change) {
    $item = if ([IO.Directory]::Exists($Path)) { New-Object IO.DirectoryInfo($Path) } else { New-Object IO.FileInfo($Path) }
    $acl = $item.GetAccessControl('Access')
    & $Change $acl
    $item.SetAccessControl($acl)
}

function New-Rule($Account, [string]$Rights, [string]$Type = 'Allow') {
    return New-Object Security.AccessControl.FileSystemAccessRule($Account, $Rights, 'None', 'None', $Type)
}
$everyone = New-Object Security.Principal.SecurityIdentifier('S-1-1-0')
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User

[void](New-Item -ItemType Directory -Path $work)
# Fixed permissions for the test folder. A CREATOR OWNER entry on the disk would add entries of its own to every new folder.
$workInfo = New-Object IO.DirectoryInfo($work); $workAcl = New-Object Security.AccessControl.DirectorySecurity
$workAcl.SetAccessRuleProtection($true, $false)
foreach ($sid in [Security.Principal.WindowsIdentity]::GetCurrent().User.Value, 'S-1-5-18', 'S-1-5-32-544') {
    $workAcl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule((New-Object Security.Principal.SecurityIdentifier($sid)), 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')))
}
$workInfo.SetAccessControl($workAcl)
try {
    # ----- Identical trees; nothing is changed by the run -----
    $p = New-Pair
    $before = (Get-Snapshot "$p\S") + (Get-Snapshot "$p\T")
    $r = Invoke-Tool $p @('-HashAll', '-Permissions')
    Check 'identical trees: exit 0, no rows' ($r.Code -eq 0 -and $r.Rows.Count -eq 0 -and $r.Perms.Count -eq 0) $r.Text
    Check 'identical trees: three files hashed' ($r.Text -match '3 hashed') $r.Text
    Check 'both trees are unchanged after the run' (((Get-Snapshot "$p\S") + (Get-Snapshot "$p\T")) -ceq $before)

    # ----- Flipped byte, size and time kept -----
    $p = New-Pair; Set-File "$p\T\sub\b.txt" 'sample suB\b.txt'
    $r = Invoke-Tool $p
    Check 'quick mode misses a flipped byte (exit 0)' ($r.Code -eq 0 -and $r.Rows.Count -eq 0) $r.Text
    Check 'quick mode says that content was not checked' ($r.Text -match 'content was NOT checked' -and $r.Sign -match 'content was NOT checked') $r.Text
    $r = Invoke-Tool $p @('-HashAll')
    Check '-HashAll finds the flipped byte' (Test-One $r 1 'ContentDiffers' 'sub\b.txt') $r.Text

    # ----- Missing, extra, size, time -----
    $p = New-Pair; [IO.File]::Delete("$p\T\a.txt")
    $r = Invoke-Tool $p; Check 'missing file' (Test-One $r 1 'Missing' 'a.txt') $r.Text
    $p = New-Pair; Set-File "$p\T\sub\x.txt"
    $r = Invoke-Tool $p; Check 'extra file' (Test-One $r 1 'Extra' 'sub\x.txt') $r.Text
    $p = New-Pair; Set-File "$p\T\a.txt" 'short'
    $r = Invoke-Tool $p @('-HashAll'); Check 'size change' (Test-One $r 1 'SizeDiffers' 'a.txt') $r.Text
    $p = New-Pair; Set-File "$p\T\a.txt" 'sample a.txt' $old.AddHours(1)
    $r = Invoke-Tool $p @('-HashAll')
    Check 'time change, with the one-hour warning' ((Test-One $r 1 'TimeDiffers' 'a.txt') -and $r.Text -match 'one hour apart' -and $r.Rows[0].Detail -match 'content: same') $r.Text
    $p = New-Pair; Set-File "$p\T\a.txt" 'sample a.txt' $old.AddSeconds(2)
    $r = Invoke-Tool $p; Check 'two seconds are tolerated' ($r.Code -eq 0) $r.Text
    $p = New-Pair; Set-File "$p\T\a.txt" 'sample a.txt' $old.AddSeconds(3)
    $r = Invoke-Tool $p; Check 'three seconds are not' (Test-One $r 1 'TimeDiffers' 'a.txt') $r.Text

    # ----- Folders -----
    $p = New-Pair; [IO.Directory]::Delete("$p\T\sub", $true)
    $r = Invoke-Tool $p
    Check 'missing folder: the folder and each file below it are listed' ($r.Code -eq 1 -and (($r.Rows | ForEach-Object RelativePath) -join ',') -ceq 'sub,sub\b.txt,sub\c.txt') $r.Text
    $p = New-Pair; [void][IO.Directory]::CreateDirectory("$p\S\empty")
    $r = Invoke-Tool $p; Check 'missing empty folder' (Test-One $r 1 'Missing' 'empty') $r.Text
    $p = New-Pair; [IO.File]::Delete("$p\T\a.txt"); [void][IO.Directory]::CreateDirectory("$p\T\a.txt")
    $r = Invoke-Tool $p; Check 'file on one side, folder on the other' (Test-One $r 1 'TypeDiffers' 'a.txt') $r.Text

    # ----- Changed since the copy started -----
    $p = New-Pair; Set-File "$p\S\a.txt" 'edited later' $late
    $r = Invoke-Tool $p; Check 'without -CopyStarted a later edit is a time difference' (Test-One $r 1 'TimeDiffers' 'a.txt') $r.Text
    $r = Invoke-Tool $p @('-CopyStarted', $copyStarted); Check 'changed after CopyStarted' (Test-One $r 1 'ChangedSinceCopy' 'a.txt') $r.Text
    $p = New-Pair; Set-File "$p\S\new.txt" 'x' $late
    $r = Invoke-Tool $p @('-CopyStarted', $copyStarted); Check 'created after CopyStarted' (Test-One $r 1 'ChangedSinceCopy' 'new.txt') $r.Text
    $p = New-Pair; Set-File "$p\S\a.txt" 'sample A.txt' $late; Set-File "$p\T\a.txt" 'sample a.txt' $late
    $r = Invoke-Tool $p @('-CopyStarted', $copyStarted, '-HashAll'); Check 'same time but other content stays a bad copy' (Test-One $r 1 'ContentDiffers' 'a.txt') $r.Text

    # ----- Not proven is never fine -----
    $p = New-Pair
    $lock = New-Object IO.FileStream("$p\S\a.txt", [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    try { $r = Invoke-Tool $p @('-HashAll') } finally { $lock.Dispose() }
    Check 'locked file: exit 2 and listed' ((Test-One $r 2 'Unreadable' 'a.txt') -and $r.Sign -match 'INCOMPLETE' -and $r.Sign -match 'a\.txt  \(Unreadable') $r.Text
    $open = New-Object IO.FileStream("$p\S\a.txt", [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::ReadWrite)
    try { $r = Invoke-Tool $p @('-HashAll') } finally { $open.Dispose() }
    Check 'a file that is open but shared can be read' ($r.Code -eq 0) $r.Text

    foreach ($side in 'S', 'T') {
        $p = New-Pair; $deny = New-Rule $me 'ListDirectory' 'Deny'
        Edit-Acl "$p\$side\sub" { param($acl) $acl.AddAccessRule($deny) }
        try { $r = Invoke-Tool $p } finally { Edit-Acl "$p\$side\sub" { param($acl) [void]$acl.RemoveAccessRule($deny) } }
        Check "denied folder on side ${side}: exit 2, not reported as missing" (Test-One $r 2 'Unreadable' 'sub') $r.Text
    }
    $p = New-Pair; $deny = New-Rule $me 'ListDirectory' 'Deny'; [IO.File]::Delete("$p\T\a.txt")
    Edit-Acl "$p\S\sub" { param($acl) $acl.AddAccessRule($deny) }
    try { $r = Invoke-Tool $p } finally { Edit-Acl "$p\S\sub" { param($acl) [void]$acl.RemoveAccessRule($deny) } }
    Check 'differences and an unreadable folder together give exit 2' ($r.Code -eq 2 -and $r.Rows.Count -eq 2 -and $r.Text -match '1 differences found') $r.Text

    $p = New-Pair; [IO.File]::SetAttributes("$p\T\a.txt", 'Offline')
    $r = Invoke-Tool $p @('-HashAll'); Check 'offline file is not read' (Test-One $r 2 'NotHashed' 'a.txt') $r.Text
    $p = Join-Path $work 'empty'; foreach ($tree in 'S', 'T') { [void][IO.Directory]::CreateDirectory("$p\$tree") }
    $r = Invoke-Tool $p; Check 'two empty trees prove nothing' ($r.Code -eq 2 -and $r.Text -match 'nothing was compared') $r.Text

    # ----- Junctions -----
    $p = New-Pair
    [void](New-Item -ItemType Junction -Path "$p\S\link" -Value "$p\S")
    [void][IO.Directory]::CreateDirectory("$p\T\link")
    $r = Invoke-Tool $p @('-Permissions'); Check 'junction is listed, not followed' (Test-One $r 2 'LinkNotFollowed' 'link') $r.Text
    Set-File "$p\ex.txt" "# junctions we know`r`nlink"
    $r = Invoke-Tool $p @('-ExcludeList', "$p\ex.txt"); Check 'excluding the junction gives exit 0 and shows the exclusion' ($r.Code -eq 0 -and $r.Sign -match 'link  \(1 items\)') $r.Sign
    [IO.Directory]::Delete("$p\S\link")

    # ----- What needs more rights than a normal account: runs in CI, skipped elsewhere -----
    $p = New-Pair; $made = $true
    try { [void](New-Item -ItemType SymbolicLink -Path "$p\S\sub\link.txt" -Value "$p\S\a.txt") } catch { $made = $false }
    if ($made) {
        Set-File "$p\T\sub\link.txt"
        $r = Invoke-Tool $p @('-HashAll'); Check 'symbolic link to a file is listed, not followed' (Test-One $r 2 'LinkNotFollowed' 'sub\link.txt') $r.Text
    }
    else { Write-Output 'SKIP  symbolic link to a file (this account may not create one)' }
    $p = New-Pair; $share = '\\localhost\' + $p.Substring(0, 1) + '$' + $p.Substring(2)
    if ([IO.Directory]::Exists("$share\S")) {
        $deepName = ('unc-folder-name-to-pass-the-limit-of-260\' * 7) + 'deep.txt'
        foreach ($tree in 'S', 'T') { Set-File "$p\$tree\$deepName" 'deep file' }
        $r = Invoke-Tool $share @('-HashAll', '-Permissions') "$p\R"
        Check 'network path (administrative share on this computer), with a long path' ($r.Code -eq 0 -and $r.Text -match '4 hashed') $r.Text
    }
    else { Write-Output 'SKIP  network path (no access to the administrative share)' }

    # ----- Names -----
    $dotted = [string][char]0x130; $dotless = [string][char]0x131; $sch = [string][char]0x15F
    $turkish = @("$($dotted)zin\ma${sch}.txt", 'I.txt', "$dotless.txt", "$dotted.txt")
    $p = New-Pair $turkish
    $r = Invoke-Tool $p @('-HashAll', '-Permissions'); Check 'Turkish names: four separate files' ($r.Code -eq 0 -and $r.Text -match '4 in both, 4 hashed') $r.Text
    [IO.File]::Delete("$p\T\$dotless.txt")
    $r = Invoke-Tool $p; Check 'Turkish name is written correctly' (Test-One $r 1 'Missing' "$dotless.txt") $r.Text
    $p = New-Pair; [IO.File]::Move("$p\T\a.txt", "$p\T\A2.TXT"); [IO.File]::Move("$p\T\A2.TXT", "$p\T\A.TXT")
    $r = Invoke-Tool $p; Check 'upper and lower case of a name is not a difference' ($r.Code -eq 0) $r.Text
    $p = New-Pair @('Keys', 'Count', 'Values\Item', '[1].txt', '$x`y.txt', "it's.txt")
    $r = Invoke-Tool $p @('-HashAll', '-Permissions'); Check 'names that PowerShell could trip over' ($r.Code -eq 0 -and $r.Text -match '6 hashed') $r.Text
    $p = New-Pair @('a.txt', 'ends with space ', 'ends with dot.')
    $r = Invoke-Tool $p @('-HashAll', '-Permissions'); Check 'trailing space and dot' ($r.Code -eq 0 -and $r.Text -match '3 hashed') $r.Text
    $p = New-Pair; Set-File "$p\T\=cmd().txt"
    $r = Invoke-Tool $p; Check 'a formula-like name is defused in the CSV' ($r.Rows.Count -eq 1 -and $r.Rows[0].RelativePath -ceq "'=cmd().txt") $r.Text

    # ----- Long path -----
    $p = New-Pair
    $deep = ((1..9 | ForEach-Object { 'long-folder-name-to-pass-the-limit-of-260-' + $_ }) -join '\') + '\deep.txt'
    foreach ($tree in 'S', 'T') { Set-File "$p\$tree\$deep" 'deep file' }
    $length = "$p\T\$deep".Length
    $r = Invoke-Tool $p @('-HashAll', '-Permissions'); Check "path of $length characters: hashed, permissions read" ($length -gt 400 -and $r.Code -eq 0 -and $r.Text -match '4 hashed') $r.Text
    $deepFile = New-Object IO.FileInfo((Get-Ext "$p\T\$deep"))
    $acl = $deepFile.GetAccessControl('Access'); $acl.AddAccessRule((New-Rule $everyone 'Read')); $deepFile.SetAccessControl($acl)
    Set-File "$p\T\$deep" 'deep filE'
    $r = Invoke-Tool $p @('-HashAll', '-Permissions')
    Check 'long path: content and permission difference found' ((Test-One $r 1 'ContentDiffers' $deep) -and $r.Perms.Count -eq 1 -and $r.Perms[0].Kind -ceq 'EntryExtra') $r.Text

    # ----- Permissions -----
    $p = New-Pair; Edit-Acl "$p\T\sub" { param($acl) $acl.SetAccessRuleProtection($true, $true) }
    $r = Invoke-Tool $p; Check 'without -Permissions the sign-off says so' ($r.Code -eq 0 -and $r.Sign -match '\| Permissions \| \*\*NO\*\*') $r.Text
    $r = Invoke-Tool $p @('-Permissions')
    Check 'broken inheritance' ($r.Code -eq 1 -and @($r.Perms | Where-Object { $_.Kind -ceq 'InheritanceDiffers' -and $_.RelativePath -ceq 'sub' }).Count -eq 1) $r.Text
    $p = New-Pair; Edit-Acl "$p\T\a.txt" { param($acl) $acl.AddAccessRule((New-Rule $everyone 'Modify')) }
    $r = Invoke-Tool $p @('-Permissions')
    Check 'extra explicit entry' ($r.Code -eq 1 -and $r.Perms.Count -eq 1 -and $r.Perms[0].Kind -ceq 'EntryExtra' -and $r.Perms[0].TargetValue -match 'Allow Modify') $r.Text
    $p = New-Pair; Edit-Acl "$p\S\a.txt" { param($acl) $acl.AddAccessRule((New-Rule $everyone 'Modify')) }
    $r = Invoke-Tool $p @('-Permissions')
    Check 'missing explicit entry' ($r.Code -eq 1 -and $r.Perms.Count -eq 1 -and $r.Perms[0].Kind -ceq 'EntryMissing') $r.Text
    $p = New-Pair; $gone = New-Object Security.Principal.SecurityIdentifier('S-1-5-21-1111111111-2222222222-3333333333-1005')
    foreach ($tree in 'S', 'T') { Edit-Acl "$p\$tree\a.txt" { param($acl) $acl.AddAccessRule((New-Rule $gone 'Read')) } }
    $r = Invoke-Tool $p @('-Permissions')
    Check 'account that does not resolve' ($r.Code -eq 1 -and $r.Perms.Count -eq 1 -and $r.Perms[0].Kind -ceq 'AccountUnknown' -and $r.Sign -match '3333333333-1005  \(1 places\)') $r.Text
    $inheritable = New-Object Security.AccessControl.FileSystemAccessRule($everyone, 'Read', 'ContainerInherit, ObjectInherit', 'None', 'Allow')
    $p = New-Pair; Edit-Acl "$p\T" { param($acl) $acl.AddAccessRule($inheritable) }
    $r = Invoke-Tool $p @('-Permissions')
    Check 'entry added at the top folder is reported once, not for every file below' ($r.Code -eq 1 -and $r.Perms.Count -eq 1 -and $r.Perms[0].RelativePath -ceq '.' -and $r.Perms[0].Detail -ceq '') $r.Text
    # A folder moved within a volume keeps what it inherited, so this target inherits one entry the source does not have.
    $p = New-Pair; [IO.Directory]::Delete("$p\T", $true); [void][IO.Directory]::CreateDirectory("$p\Q")
    Edit-Acl "$p\Q" { param($acl) $acl.AddAccessRule($inheritable) }
    foreach ($name in 'a.txt', 'sub\b.txt', 'sub\c.txt') { Set-File "$p\Q\T\$name" "sample $name" }
    [IO.Directory]::Move("$p\Q\T", "$p\T")
    $r = Invoke-Tool $p @('-Permissions')
    Check 'different inherited access at the top folder is reported once' ($r.Code -eq 1 -and $r.Perms.Count -eq 1 -and $r.Perms[0].RelativePath -ceq '.' -and $r.Perms[0].Detail -match 'inherited from above') (Show-Perms $p $r)

    # Changing an owner to another account needs a privilege; with an elevated token, Administrators can own files.
    $p = New-Pair; $file = New-Object IO.FileInfo("$p\T\a.txt")
    $acl = $file.GetAccessControl('Owner'); $admins = New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')
    $other = if ($acl.GetOwner([Security.Principal.SecurityIdentifier]) -eq $admins) { $me } else { $admins }
    # icacls changes the owner and nothing else; SetAccessControl may also rewrite the entries.
    $ErrorActionPreference = 'Continue'; & icacls.exe "$p\T\a.txt" /setowner "*$($other.Value)" 2>&1 | Out-Null
    $changed = $LASTEXITCODE -eq 0; $ErrorActionPreference = 'Stop'
    if ($changed) {
        $r = Invoke-Tool $p @('-Permissions')
        Check 'changed owner' ($r.Code -eq 1 -and $r.Perms.Count -eq 1 -and $r.Perms[0].Kind -ceq 'OwnerDiffers') (Show-Perms $p $r)
    }
    else { Write-Output 'SKIP  changed owner (this account may not give files away; runs with an elevated token)' }

    # ----- Sample and seed -----
    $p = New-Pair (1..60 | ForEach-Object { "f$_.txt" }); foreach ($i in 1..60) { Set-File "$p\T\f$i.txt" "sample F$i.txt" }
    $lists = foreach ($seed in '42', '42', '43') { $r = Invoke-Tool $p @('-HashSample', '30', '-Seed', $seed); ($r.Rows | ForEach-Object RelativePath) -join ',' }
    Check 'same seed, same sample' ($lists[0] -and $lists[0] -ceq $lists[1]) $lists[0]
    Check 'other seed, other sample' ($lists[0] -cne $lists[2]) $lists[2]
    Check 'sample size is near 30%' ($lists[0].Split(',').Count -ge 8 -and $lists[0].Split(',').Count -le 30) $lists[0].Split(',').Count
    $r = Invoke-Tool $p @('-HashSample', '0.0001', '-Seed', '1'); Check 'a sample without any file is not proven' ($r.Code -eq 2 -and $r.Text -match 'contained no file') $r.Text
    $r = Invoke-Tool $p @('-HashSample', '100'); Check 'the seed is recorded when it was not given' ($r.Rows.Count -eq 60 -and $r.Sign -match 'seed \d+') $r.Sign

    # ----- Exclusions and delimiter -----
    $p = New-Pair @('a.txt', 'FILE.TMP', 'cache\x.txt'); [IO.Directory]::Delete("$p\T\cache", $true); [IO.File]::Delete("$p\T\FILE.TMP")
    Set-File "$p\ex.txt" "file.tmp`r`ncache"
    $r = Invoke-Tool $p @('-ExcludeList', "$p\ex.txt", '-Delimiter', ';')
    Check 'exclusions apply and are printed' ($r.Code -eq 0 -and $r.Sign -match 'file\.tmp  \(1 items\)' -and $r.Sign -match 'cache  \(1 items\)') $r.Sign
    Check 'semicolon delimiter' ([IO.File]::ReadAllLines("$($r.Out)\differences.csv")[0].StartsWith('"RelativePath";"Kind"'))

    # ----- Input errors give exit 3 -----
    $p = New-Pair
    foreach ($bad in "$p\S\report", "$p\T", "$p\s\REPORT") {
        $r = Invoke-Tool $p @() $bad
        Check "OutDir inside a tree is refused: $bad" ($r.Code -eq 3 -and -not (Test-Path -LiteralPath "$p\S\report")) $r.Text
    }
    $r = Invoke-Tool $p @() "$p\R"; $r = Invoke-Tool $p @() "$p\R"; Check 'an old report is not overwritten' ($r.Code -eq 3) $r.Text
    foreach ($more in @('-HashSample', '5,5'), @('-HashSample', '0'), @('-HashSample', 'abc'), @('-HashSample', '5', '-HashAll'), @('-Seed', '1'),
        @('-CopyStarted', '13.03.2026 18:00'), @('-CopyStarted', '2999-01-01T00:00'), @('-ExcludeList', "$p\none.txt"), @('-Delimiter', '|')) {
        $r = Invoke-Tool $p $more; Check "refused: $more" ($r.Code -eq 3 -and $r.Text -match 'Input error') $r.Text
    }
    $r = Invoke-Tool (Join-Path $work 'nowhere'); Check 'folder that does not exist' ($r.Code -eq 3) $r.Text

    # ----- Culture -----
    $p = New-Pair; Set-File "$p\T\a.txt" 'short'; $expected = $null
    foreach ($culture in 'en-US', 'tr-TR', 'th-TH') {
        $out = "$p\R-$culture"
        $command = "[Threading.Thread]::CurrentThread.CurrentCulture = '$culture'; & '$tool' -Source '$p\S' -Target '$p\T' -OutDir '$out' -HashSample 99.5 -Seed 7; exit `$LASTEXITCODE"
        $text = & powershell.exe -NoProfile -ExecutionPolicy Bypass -Command $command | Out-String
        $code = $LASTEXITCODE
        $csv = [IO.File]::ReadAllText("$out\differences.csv")
        if ($null -eq $expected) { $expected = $csv }
        Check "same report under $culture" ($code -eq 1 -and $csv -ceq $expected -and $csv.Contains('2026-01-12T09:30:00Z') -and [IO.File]::ReadAllText("$out\signoff.md") -match '\| Compared \| 20\d\d-') $text
    }

    # ----- A real robocopy run -----
    $p = New-Pair; [IO.Directory]::Delete("$p\T", $true)
    $full = New-Object Security.AccessControl.FileSystemAccessRule($me, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')
    Edit-Acl "$p\S\sub" { param($acl) $acl.SetAccessRuleProtection($true, $false); $acl.AddAccessRule($full) }
    & robocopy.exe "$p\S" "$p\T" /E /COPY:DATS /R:0 /W:0 | Out-Null
    $r = Invoke-Tool $p @('-HashAll', '-Permissions'); Check 'robocopy with /COPY:DATS matches' ($r.Code -eq 0) $r.Text
    [IO.Directory]::Delete("$p\T", $true)
    & robocopy.exe "$p\S" "$p\T" /E /R:0 /W:0 | Out-Null
    $r = Invoke-Tool $p @('-HashAll', '-Permissions')
    Check 'robocopy with its defaults: files match, permissions do not' ($r.Code -eq 1 -and $r.Rows.Count -eq 0 -and @($r.Perms | Where-Object Kind -ceq 'InheritanceDiffers').Count -eq 1) $r.Text

    # ----- The demo in the README -----
    & $demo -Path "$work\demo" | Out-Null
    [IO.Directory]::Move("$work\demo\Source", "$work\demo\S"); [IO.Directory]::Move("$work\demo\Target", "$work\demo\T")
    $r = Invoke-Tool "$work\demo" @('-HashAll', '-Permissions', '-CopyStarted', '2026-03-13T18:00')
    Check 'demo: one of each planted file fault' ((($r.Rows | ForEach-Object Kind | Sort-Object) -join ',') -ceq 'ChangedSinceCopy,ContentDiffers,Extra,Missing,SizeDiffers') $r.Text
    Check 'demo: permission faults found' ($r.Code -eq 1 -and @($r.Perms | Where-Object Kind -ceq 'AccountUnknown').Count -ge 1 -and @($r.Perms | Where-Object Kind -ceq 'InheritanceDiffers').Count -eq 1) $r.Text
    & $demo -Path "$work\clean" -NoFaults | Out-Null
    [IO.Directory]::Move("$work\clean\Source", "$work\clean\S"); [IO.Directory]::Move("$work\clean\Target", "$work\clean\T")
    $r = Invoke-Tool "$work\clean" @('-HashAll', '-Permissions'); Check 'demo without faults matches' ($r.Code -eq 0) $r.Text
}
finally { [IO.Directory]::Delete((Get-Ext $work), $true) }

"$($script:checks) checks, $($script:failures) failed"
if ($script:failures) { exit 1 }
exit 0
