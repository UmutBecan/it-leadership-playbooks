# Tests for Get-PatchEvidence.ps1 with replaced readers. Started by test_patch_evidence_ps.py.
. "$PSScriptRoot\..\kits\patch-evidence\tools\Get-PatchEvidence.ps1"

$script:Failed = 0
function Assert-Equal($Name, $Want, $Got) {
    if ("$Want" -ne "$Got") { $script:Failed++; "FAIL $Name : want '$Want', got '$Got'" } else { "ok   $Name" }
}
$denied = { throw (New-Object System.Security.SecurityException 'Requested registry access is not allowed.') }

# --- Key signals: yes, no, could not check ---
function Read-KeyExists([string]$Path) { $true }
Assert-Equal 'key present' 'yes' (Get-KeySignal 'x' 'p').result
function Read-KeyExists([string]$Path) { $false }
Assert-Equal 'key missing' 'no' (Get-KeySignal 'x' 'p').result
function Read-KeyExists([string]$Path) { & $denied }
Assert-Equal 'key denied' 'could not check' (Get-KeySignal 'x' 'p').result
Assert-Equal 'key denied has a reason' $true ((Get-KeySignal 'x' 'p').detail -match 'not allowed')

# --- Value signals ---
$script:Values = @{}
function Read-RegistryValue([string]$Path, [string]$Name) { return $script:Values["$(Split-Path $Path -Leaf)\$Name"] }
$script:Values = @{ 'ActiveComputerName\ComputerName' = 'A'; 'ComputerName\ComputerName' = 'A' }
Assert-Equal 'same name' 'no' (Get-RenameSignal).result
$script:Values['ComputerName\ComputerName'] = 'B'
Assert-Equal 'new name' 'yes' (Get-RenameSignal).result
$script:Values.Remove('ComputerName\ComputerName')
Assert-Equal 'name missing' 'could not check' (Get-RenameSignal).result

Assert-Equal 'no domain join' 'no' (Get-DomainJoinSignal).result
$script:Values['Netlogon\JoinDomain'] = 'x'
Assert-Equal 'domain join' 'yes' (Get-DomainJoinSignal).result

Assert-Equal 'no file renames' 'no' (Get-FileRenameSignal).result
$script:Values['Session Manager\PendingFileRenameOperations'] = [string[]]('\??\C:\a', '', '\??\C:\b', '')
Assert-Equal 'file renames' 'yes' (Get-FileRenameSignal).result
Assert-Equal 'file renames are counted' $true ((Get-FileRenameSignal).detail -match '^2 file names')
Assert-Equal 'file paths stay private' $false ((Get-FileRenameSignal).detail -match 'C:')

# --- Update history ---
function New-Entry($Day, $Title, $Over = @{}) {
    $e = @{ Date = [DateTime]"2026-12-$Day"; Operation = 1; ResultCode = 2; Title = $Title; ServiceId = ''; Client = 'x'; Categories = @() }
    foreach ($k in $Over.Keys) { $e[$k] = $Over[$k] }
    [pscustomobject]$e
}
$script:History = @(
    New-Entry '10' 'Cumulative update KB1111111'
    New-Entry '05' 'Older update KB1000000'
    New-Entry '20' 'Definition update, translated title - KB2267602 (Version 1)'
    New-Entry '21' 'x' @{ Client = 'Windows Defender' }
    New-Entry '22' 'x' @{ Categories = @('Microsoft Defender Antivirus') }
    New-Entry '23' 'Store app' @{ ServiceId = '855e8a7c-ecb4-4ca3-b045-1dfa50104289' }
    New-Entry '24' 'Failed update' @{ ResultCode = 4 }
    New-Entry '25' 'Removed update' @{ Operation = 2 }
    New-Entry '26' 'Driver' @{ Client = 'Device Driver Retrieval Client' }
)
function Read-UpdateHistory { $script:History }
Assert-Equal 'last real update' '2026-12-10T00:00:00Z' (Get-LastUpdateCheck).value
$script:History = @($script:History | Select-Object -Skip 2)
Assert-Equal 'only definitions' 'could not check' (Get-LastUpdateCheck).result
$script:History = @()
Assert-Equal 'empty history' 'could not check' (Get-LastUpdateCheck).result
function Read-UpdateHistory { throw 'service disabled' }
Assert-Equal 'history not readable' 'could not check' (Get-LastUpdateCheck).result

# --- Whole report ---
function Read-HostName { '=host' }
function Read-UtcNow { [DateTime]'2026-12-27T09:00:00' }
function Read-KeyExists([string]$Path) { $false }
function Read-OperatingSystem { [pscustomobject]@{ Caption = 'Windows "Test"'; LastBootUpTime = [DateTime]::SpecifyKind([DateTime]'2026-12-01', 'Utc') } }
$script:Values = @{ 'CurrentVersion\CurrentBuildNumber' = '20348'; 'CurrentVersion\UBR' = 5000
    'ActiveComputerName\ComputerName' = 'A'; 'ComputerName\ComputerName' = 'A' }
$rows = @(Get-PatchEvidence)
$by = @{}; foreach ($r in $rows) { $by[$r.check] = $r }
Assert-Equal 'one row per check' $rows.Count $by.Count
Assert-Equal 'release' 'windows 20348' $by['os_release'].value
Assert-Equal 'revision' '5000' $by['os_revision'].value
Assert-Equal 'last start' '2026-12-01T00:00:00Z' $by['last_start'].value
Assert-Equal 'formula in host name' "'=host" $rows[0].host
Assert-Equal 'columns' 'host,collected_utc,collector,check,result,value,detail' (($rows[0].PSObject.Properties.Name) -join ',')
$null = Invoke-Main ''
Assert-Equal 'exit 2 when something is unknown' 2 $script:ExitCode
function Read-UpdateHistory { New-Entry '10' 'Update' }
$null = Invoke-Main ''
Assert-Equal 'exit 0 when all is read' 0 $script:ExitCode
function Read-OperatingSystem { throw 'CIM is not available' }
Assert-Equal 'start time unknown' 'could not check' ((Get-OsChecks | Where-Object check -eq 'last_start').result)

"checks: $((@($rows).check | Sort-Object) -join ' ')"
exit $script:Failed
