<#
.SYNOPSIS
Collects patch evidence from this Windows host as CSV.

.DESCRIPTION
Reads the OS build and revision, the last successful update installation
(without Defender definitions, Store apps and driver downloads), the last start
and each pending-restart signal. A signal that cannot be read is reported as
"could not check", never as "no".

Reads only: installs nothing, starts no update scan, restarts nothing and
contacts no other host. The update history comes from the local database.

Without -OutDir the CSV goes to the pipeline.
Exit codes: 0 everything read, 2 at least one check could not be read, 3 the file could not be written.

.EXAMPLE
.\Get-PatchEvidence.ps1 -OutDir C:\Evidence\patch

.EXAMPLE
Invoke-Command -ComputerName server1 -FilePath .\Get-PatchEvidence.ps1 | Set-Content evidence\server1.csv -Encoding UTF8
#>
[CmdletBinding()]
param([string]$OutDir)

$script:Collector = 'Get-PatchEvidence.ps1 1'
$script:NotLinux = 'Linux check'

# --- Readers. Tests replace these functions; each returns data or throws. ---

# The 64-bit view on purpose: a 32-bit PowerShell would otherwise read other keys.
function Open-MachineKey([string]$Path) {
    $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
    try { $base.OpenSubKey($Path) } finally { $base.Dispose() }
}

function Read-KeyExists([string]$Path) {
    $key = Open-MachineKey $Path
    if ($null -eq $key) { return $false }
    $key.Dispose()
    return $true
}

# Returns $null when the key or the value does not exist.
function Read-RegistryValue([string]$Path, [string]$Name) {
    $key = Open-MachineKey $Path
    if ($null -eq $key) { return $null }
    try { return $key.GetValue($Name, $null) } finally { $key.Dispose() }
}

function Read-OperatingSystem { Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop }

# QueryHistory reads the local database. It does not search for updates.
function Read-UpdateHistory {
    $searcher = (New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher()
    $count = $searcher.GetTotalHistoryCount()
    if ($count -eq 0) { return }
    foreach ($e in $searcher.QueryHistory(0, $count)) {
        [pscustomobject]@{
            Date       = $e.Date
            Operation  = [int]$e.Operation
            ResultCode = [int]$e.ResultCode
            Title      = [string]$e.Title
            ServiceId  = [string]$e.ServiceID
            Client     = [string]$e.ClientApplicationID
            Categories = @($e.Categories | ForEach-Object { [string]$_.Name })
        }
    }
}

function Read-HostName { [System.Net.Dns]::GetHostName() }
function Read-UtcNow { [DateTime]::UtcNow }

# --- Checks ---

function ConvertTo-UtcText([DateTime]$Date) {
    $Date.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", [Globalization.CultureInfo]::InvariantCulture)
}

# Spreadsheets run cells that start with these characters as formulas.
function ConvertTo-SafeCell([string]$Text) {
    $t = ($Text -replace '[\x00-\x1f]+', ' ').Trim()
    if ($t.Length -gt 600) { $t = $t.Substring(0, 600) }
    if ($t -match '^[=+@-]') { $t = "'" + $t }
    return $t
}

function New-Check([string]$Check, [string]$Result, [string]$Value, [string]$Detail) {
    [pscustomobject]@{ check = $Check; result = $Result; value = $Value; detail = $Detail }
}

function New-Unknown([string]$Check, $ErrorRecord) {
    New-Check $Check 'could not check' '' $ErrorRecord.Exception.Message
}

# Titles are translated, KB numbers and service ids are not.
# 2267602, 915597, 2461484: Defender and Endpoint Protection definitions. 4052623: Defender platform.
function Test-CountsAsPatch($Entry) {
    if ($Entry.Operation -ne 1 -or $Entry.ResultCode -ne 2) { return $false }
    if ($Entry.Client -eq 'Windows Defender') { return $false }
    if ($Entry.Client -eq 'Device Driver Retrieval Client') { return $false }
    if ($Entry.Title -match 'KB(2267602|915597|2461484|4052623)\b') { return $false }
    if (@($Entry.Categories) -match 'Defender') { return $false }
    if ($Entry.ServiceId -eq '855e8a7c-ecb4-4ca3-b045-1dfa50104289') { return $false }  # Microsoft Store
    return $true
}

function Get-LastUpdateCheck {
    try {
        $all = @(Read-UpdateHistory)
        if ($all.Count -eq 0) {
            return New-Check 'last_update' 'could not check' '' 'the update history of this host is empty'
        }
        $last = $all | Where-Object { Test-CountsAsPatch $_ } | Sort-Object Date -Descending | Select-Object -First 1
        if (-not $last) {
            return New-Check 'last_update' 'could not check' '' "no matching installation among $($all.Count) history entries"
        }
        New-Check 'last_update' 'read' (ConvertTo-UtcText $last.Date) $last.Title  # history dates are UTC
    } catch { New-Unknown 'last_update' $_ }
}

function Get-KeySignal([string]$Check, [string]$Path) {
    try {
        if (Read-KeyExists $Path) { New-Check $Check 'yes' '' 'registry key is present' }
        else { New-Check $Check 'no' '' '' }
    } catch { New-Unknown $Check $_ }
}

function Get-RenameSignal {
    $root = 'SYSTEM\CurrentControlSet\Control\ComputerName'
    try {
        $active = Read-RegistryValue "$root\ActiveComputerName" 'ComputerName'
        $next = Read-RegistryValue "$root\ComputerName" 'ComputerName'
        if (-not $active -or -not $next) { throw 'the computer name is missing from the registry' }
        if ($active -ne $next) { New-Check 'restart_computer_rename' 'yes' '' "name changes from $active to $next" }
        else { New-Check 'restart_computer_rename' 'no' '' '' }
    } catch { New-Unknown 'restart_computer_rename' $_ }
}

function Get-DomainJoinSignal {
    $path = 'SYSTEM\CurrentControlSet\Services\Netlogon'
    try {
        $found = @('JoinDomain', 'AvoidSpnSet' | Where-Object { $null -ne (Read-RegistryValue $path $_) })
        if ($found) { New-Check 'restart_domain_join' 'yes' '' "Netlogon value: $($found -join ', ')" }
        else { New-Check 'restart_domain_join' 'no' '' '' }
    } catch { New-Unknown 'restart_domain_join' $_ }
}

# Shown without a verdict: ordinary programs leave entries here all the time.
function Get-FileRenameSignal {
    try {
        $names = @(Read-RegistryValue 'SYSTEM\CurrentControlSet\Control\Session Manager' 'PendingFileRenameOperations' |
                Where-Object { $_ })
        if ($names.Count) {
            New-Check 'restart_file_rename' 'yes' '' "$($names.Count) file names waiting; for information, often harmless"
        } else { New-Check 'restart_file_rename' 'no' '' '' }
    } catch { New-Unknown 'restart_file_rename' $_ }
}

function Get-OsChecks {
    New-Check 'os_family' 'read' 'windows' ''
    $os = $null
    try {
        $os = Read-OperatingSystem
        New-Check 'os_name' 'read' $os.Caption ''   # registry ProductName says "Windows 10" on Windows 11
    } catch { New-Unknown 'os_name' $_ }
    $path = 'SOFTWARE\Microsoft\Windows NT\CurrentVersion'
    foreach ($item in @('os_release', 'CurrentBuildNumber', 'windows '), @('os_revision', 'UBR', '')) {
        try {
            $value = Read-RegistryValue $path $item[1]
            if ($null -eq $value) { throw "registry value $($item[1]) is missing" }
            New-Check $item[0] 'read' "$($item[2])$value" ''
        } catch { New-Unknown $item[0] $_ }
    }
    New-Check 'container' 'not applicable' '' $script:NotLinux
    if ($os -and $os.LastBootUpTime) {
        New-Check 'last_start' 'read' (ConvertTo-UtcText $os.LastBootUpTime.ToUniversalTime()) ''
    } else { New-Check 'last_start' 'could not check' '' 'the start time was not returned' }
}

function Get-PatchEvidence {
    $versions = 'SOFTWARE\Microsoft\Windows\CurrentVersion'
    $checks = @(
        Get-OsChecks
        Get-LastUpdateCheck
        foreach ($c in 'package_lists_updated', 'security_list_date', 'pending_updates',
            'pending_security_updates', 'kernel_running', 'kernel_newest', 'restart_kernel') {
            New-Check $c 'not applicable' '' $script:NotLinux
        }
        Get-KeySignal 'restart_component_servicing' "$versions\Component Based Servicing\RebootPending"
        Get-KeySignal 'restart_windows_update' "$versions\WindowsUpdate\Auto Update\RebootRequired"
        Get-RenameSignal
        Get-DomainJoinSignal
        Get-FileRenameSignal
        foreach ($c in 'restart_flag', 'restart_old_libraries', 'restart_since') {
            New-Check $c 'not applicable' '' $script:NotLinux
        }
    )
    $name = Read-HostName
    $now = ConvertTo-UtcText (Read-UtcNow)
    foreach ($c in $checks) {
        [pscustomobject][ordered]@{
            host = ConvertTo-SafeCell $name; collected_utc = $now; collector = $script:Collector
            check = $c.check; result = $c.result
            value = ConvertTo-SafeCell $c.value; detail = ConvertTo-SafeCell $c.detail
        }
    }
}

function Invoke-Main([string]$OutDir) {
    $rows = @(Get-PatchEvidence)
    $csv = $rows | ConvertTo-Csv -NoTypeInformation
    $script:ExitCode = 0
    if (@($rows | Where-Object { $_.result -eq 'could not check' }).Count) { $script:ExitCode = 2 }
    if (-not $OutDir) { return $csv }
    try {
        if (-not (Test-Path -LiteralPath $OutDir -PathType Container)) { throw "folder not found: $OutDir" }
        $file = Join-Path (Convert-Path -LiteralPath $OutDir) "$($rows[0].host).csv"
        [IO.File]::WriteAllLines($file, [string[]]$csv, (New-Object Text.UTF8Encoding $true))
        Write-Output "written: $file"
    } catch {
        [Console]::Error.WriteLine("error: $($_.Exception.Message)")
        $script:ExitCode = 3
    }
}

# Dot-sourcing loads the functions only, for the tests.
if ($MyInvocation.InvocationName -ne '.') {
    Invoke-Main $OutDir
    exit $script:ExitCode
}
