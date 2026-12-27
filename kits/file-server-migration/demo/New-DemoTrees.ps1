<#
.SYNOPSIS
Creates two small folder trees with invented files, as if one had been copied to the other, with planted faults.
.EXAMPLE
.\demo\New-DemoTrees.ps1 -Path C:\Temp\copydemo
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Path,
    [switch]$NoFaults
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

$root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
if (Test-Path -LiteralPath $root) { throw "'$root' already exists. Choose a new folder." }

$written = New-Object DateTime(2026, 1, 12, 9, 30, 0, [DateTimeKind]::Local)
$changed = New-Object DateTime(2026, 3, 13, 21, 5, 0, [DateTimeKind]::Local)

function Set-DemoFile([string]$Tree, [string]$Name, [string]$Text, [DateTime]$Time) {
    $file = "$root\$Tree\$Name"
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($file))
    [IO.File]::WriteAllText($file, $Text)
    [IO.File]::SetCreationTime($file, $written)
    [IO.File]::SetLastWriteTime($file, $Time)
}

$files = @(
    'Budget\plan-2026.txt', 'Budget\actuals-01.txt', 'Budget\actuals-02.txt', 'Budget\actuals-03.txt',
    'Contracts\draft-a.txt', 'Contracts\draft-b.txt', 'Contracts\signed-c.txt',
    'Payroll\run-01.txt', 'Payroll\run-02.txt', 'readme.txt'
)
foreach ($tree in 'Source', 'Target') {
    foreach ($name in $files) { Set-DemoFile $tree $name ("Invented sample file $name. " * 20) $written }
}

if (-not $NoFaults) {
    # One flipped letter; size and time stay the same, so only a content check can see it.
    $text = [IO.File]::ReadAllText("$root\Source\Budget\actuals-02.txt")
    Set-DemoFile 'Target' 'Budget\actuals-02.txt' ('J' + $text.Substring(1)) $written
    # Copied only in part.
    Set-DemoFile 'Target' 'Contracts\signed-c.txt' $text.Substring(0, 100) $written
    # Never arrived.
    [IO.File]::Delete("$root\Target\Payroll\run-02.txt")
    # Left over on the target.
    Set-DemoFile 'Target' 'Contracts\old-copy.txt' 'Invented sample file.' $written
    # Edited by a user after the copy started.
    Set-DemoFile 'Source' 'Budget\plan-2026.txt' 'Invented sample file, new version.' $changed

    # The source folder is closed to others; the target folder still inherits, and names an account nobody knows.
    $closed = New-Object IO.DirectoryInfo("$root\Source\Payroll")
    $acl = $closed.GetAccessControl('Access')
    $acl.SetAccessRuleProtection($true, $false)
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().User
    foreach ($sid in 'S-1-5-18', 'S-1-5-32-544', $me.Value) {    # SYSTEM, Administrators, the person who runs this
        $account = New-Object Security.Principal.SecurityIdentifier($sid)
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($account, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')))
    }
    $closed.SetAccessControl($acl)

    $open = New-Object IO.DirectoryInfo("$root\Target\Payroll")
    $acl = $open.GetAccessControl('Access')
    $oldServerGroup = New-Object Security.Principal.SecurityIdentifier('S-1-5-21-1111111111-2222222222-3333333333-1005')
    $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($oldServerGroup, 'Modify', 'ContainerInherit, ObjectInherit', 'None', 'Allow')))
    $open.SetAccessControl($acl)
}

"Created $root\Source and $root\Target (invented data)."
"Next:   .\tools\Compare-FileCopy.ps1 -Source $root\Source -Target $root\Target -OutDir $root\Report -HashAll -Permissions -CopyStarted 2026-03-13T18:00"
