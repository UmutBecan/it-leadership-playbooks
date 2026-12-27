<#
.SYNOPSIS
Compares a copied folder tree with its source and writes a sign-off that also says what was not checked.

.DESCRIPTION
For use after robocopy (or any other copy tool) on a Windows file server migration.
Reads both trees and never changes them. Writes three files to OutDir:
differences.csv, permissions.csv (with -Permissions) and signoff.md.

Exit codes: 0 match for the checks requested, 1 differences, 2 incomplete (not proven), 3 input error.
When there are differences and unreadable items, the exit code is 2, because the list may not be complete.

.PARAMETER HashSample
Percentage of files whose content is compared with SHA-256, for example 5.

.PARAMETER Seed
Whole number that selects the sample. The same seed selects the same files. Random when omitted; always recorded.

.PARAMETER CopyStarted
Local time the copy started, as yyyy-MM-ddTHH:mm. Separates files changed on the source since then from bad copies.

.PARAMETER ExcludeList
Text file (UTF-8), one wildcard pattern per line, matched against the name and against the relative path.

.EXAMPLE
.\Compare-FileCopy.ps1 -Source D:\Shares\Finance -Target \\newfs\Finance -OutDir C:\Evidence\Finance -HashSample 5 -Permissions
#>
[CmdletBinding()]
param(
    [string]$Source,
    [string]$Target,
    [string]$OutDir,
    [string]$HashSample,
    [switch]$HashAll,
    [string]$Seed,
    [switch]$Permissions,
    [string]$CopyStarted,
    [string]$ExcludeList,
    [string]$Delimiter = ','
)

# Keep this file ASCII only: Windows PowerShell 5.1 misreads UTF-8 source without a byte order mark.
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

$Invariant = [Globalization.CultureInfo]::InvariantCulture
$SidType = [Security.Principal.SecurityIdentifier]
$ToleranceSeconds = 2       # FAT and some NAS targets store times in 2-second steps
$NotLocal = 0x1000 -bor 0x40000 -bor 0x400000   # Offline, RecallOnOpen, RecallOnDataAccess
$ListLimit = 20             # longest list printed in signoff.md

function Stop-Input([string]$Message) {
    [Console]::Error.WriteLine("Input error: $Message")
    exit 3
}

# ---------- Paths ----------

function Get-PlainPath([string]$Path, [string]$Name) {
    if (-not $Path) { Stop-Input "-$Name is required." }
    if ($Path.Contains('"')) { Stop-Input "-$Name contains a quotation mark. From cmd.exe or a scheduled task, do not end a quoted path with a backslash." }
    if ($Path.StartsWith('\\?\UNC\', 'OrdinalIgnoreCase')) { $Path = '\\' + $Path.Substring(8) }
    elseif ($Path.StartsWith('\\?\')) { $Path = $Path.Substring(4) }
    $provider = $null; $drive = $null
    try { $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path, [ref]$provider, [ref]$drive) }
    catch { Stop-Input "-$Name '$Path': $($_.Exception.Message)" }
    if ($provider.Name -ne 'FileSystem') { Stop-Input "-$Name '$Path' is not a folder path." }
    return $full.TrimEnd('\')
}

function Get-LongPath([string]$Plain) {
    # The \\?\ prefix lifts the 260-character limit and keeps names that end in a space or a dot.
    if ($Plain.StartsWith('\\')) { return '\\?\UNC\' + $Plain.Substring(2) }
    return '\\?\' + $Plain
}

function Join-Tree([string]$Root, [string]$Relative) { return $Root + '\' + $Relative }

function Test-Inside([string]$Path, [string]$Folder) {
    return ($Path + '\').StartsWith($Folder + '\', 'OrdinalIgnoreCase')
}

# ---------- Is it the same folder? ----------

# One folder can have many paths: a junction, a subst drive, a short name, a network path, a DFS namespace.
# Text cannot show that. The volume serial number and the file number on that volume can.
if (-not ('FileCopyCheck.Native' -as [type])) {
    Add-Type -Namespace FileCopyCheck -Name Native -MemberDefinition @'
[StructLayout(LayoutKind.Sequential, Pack = 4, CharSet = CharSet.Unicode)]
public struct FindData {
    public uint Attributes; public long Created; public long Accessed; public long Written;
    public uint SizeHigh; public uint SizeLow; public uint ReparseTag; public uint Reserved;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string Name;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 14)] public string ShortName;
}
[StructLayout(LayoutKind.Sequential, Pack = 4)]
struct HandleData {
    public uint Attributes; public long Created; public long Accessed; public long Written;
    public uint Serial; public uint SizeHigh; public uint SizeLow; public uint Links; public uint IndexHigh; public uint IndexLow;
}
public struct Identity { public uint Serial; public ulong Index; public long Created; public uint Attributes; public string Final; }
[DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
static extern IntPtr FindFirstFileW(string path, out FindData data);
[DllImport("kernel32.dll")]
static extern bool FindClose(IntPtr handle);
[DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
static extern IntPtr CreateFileW(string path, uint access, uint share, IntPtr security, uint mode, uint flags, IntPtr template);
[DllImport("kernel32.dll")]
static extern bool GetFileInformationByHandle(IntPtr handle, out HandleData data);
[DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
static extern uint GetFinalPathNameByHandleW(IntPtr handle, System.Text.StringBuilder path, uint size, uint flags);
[DllImport("kernel32.dll")]
static extern bool CloseHandle(IntPtr handle);
public static bool IsLink(string path) {
    FindData data;
    IntPtr handle = FindFirstFileW(path, out data);
    if (handle == new IntPtr(-1)) throw new System.ComponentModel.Win32Exception();
    FindClose(handle);
    return (data.ReparseTag & 0x20000000) != 0;   // "name surrogate" bit: the item stands for another path
}
public static bool Identify(string path, out Identity id) { return Open(path, 0x02000000, out id); }         // links are followed
public static bool IdentifyItself(string path, out Identity id) { return Open(path, 0x02200000, out id); }   // links are not followed
static bool Open(string path, uint flags, out Identity id) {
    id = new Identity();
    // No access right is requested, and others may do anything meanwhile.
    IntPtr handle = CreateFileW(path, 0, 7, IntPtr.Zero, 3, flags, IntPtr.Zero);
    if (handle == new IntPtr(-1)) return false;
    try {
        HandleData data;
        if (!GetFileInformationByHandle(handle, out data) || data.Serial == 0) return false;
        id.Serial = data.Serial; id.Index = ((ulong)data.IndexHigh << 32) | data.IndexLow; id.Created = data.Created; id.Attributes = data.Attributes;
        System.Text.StringBuilder text = new System.Text.StringBuilder(32768);
        uint length = GetFinalPathNameByHandleW(handle, text, 32768, 0);
        id.Final = length > 0 && length < 32768 ? text.ToString() : "";
        return true;
    }
    finally { CloseHandle(handle); }
}
'@
}

function Get-FolderIdentity([string]$Path) {
    # Returns $null when the folder cannot be opened or its server gives no volume number.
    $data = New-Object FileCopyCheck.Native+Identity
    if (-not [FileCopyCheck.Native]::Identify($Path, [ref]$data)) { return $null }
    return $data
}

function Compare-Identity($First, $Second, [bool]$BothLocal = $false) {
    # Returns 'same', 'different' or 'unknown'.
    if ($null -eq $First -or $null -eq $Second) { return 'unknown' }
    $noIndex = $First.Index -eq 0 -or $First.Index -eq [uint64]::MaxValue
    $sameIndex = $First.Index -eq $Second.Index
    if ($First.Serial -eq $Second.Serial) {
        if ($noIndex -or $Second.Index -eq 0 -or $Second.Index -eq [uint64]::MaxValue) { return 'unknown' }
        if ($sameIndex) { return 'same' }
        return 'different'
    }
    # Some servers invent a volume number for each share, so one folder can show two of them. Local disks do not.
    if (-not $BothLocal -and $sameIndex -and -not $noIndex -and $First.Created -eq $Second.Created) { return 'unknown' }
    return 'different'
}

function Get-FolderChain([string]$Path) {
    # The folder and every folder above it, with all links resolved. $null stands for one that cannot be identified.
    $ids = New-Object 'Collections.Generic.List[object]'
    $first = Get-FolderIdentity $Path
    $ids.Add($first)
    $toVolumeRoot = $false
    if ($null -ne $first -and $first.Final -match '^\\\\\?\\(UNC\\[^\\]+\\[^\\]+|[A-Za-z]:)') {
        $top = $Matches[0]
        $toVolumeRoot = $top.EndsWith(':')
        $current = $first.Final.TrimEnd('\')
        while ($current.Length -gt $top.Length) {
            $current = $current.Substring(0, $current.LastIndexOf('\'))
            $ids.Add((Get-FolderIdentity ($current + '\')))
        }
    }
    return [pscustomobject]@{ Ids = $ids.ToArray(); ToVolumeRoot = $toVolumeRoot }
}

function Test-InChain($Chain, $Folder) {
    foreach ($id in $Chain.Ids) { if ((Compare-Identity $id $Folder) -ceq 'same') { return $true } }
    return $false
}

function Test-OutsideTree($Chain, $Tree) {
    # True only when it is proven that the folder with this chain is outside the tree.
    $root = $Tree.Ids[0]
    $local = $Chain.ToVolumeRoot -and $Tree.ToVolumeRoot
    foreach ($id in $Chain.Ids) { if ((Compare-Identity $id $root $local) -cne 'different') { return $false } }
    if ($Chain.ToVolumeRoot -or $Chain.Ids[0].Serial -ne $root.Serial) { return $true }
    # Same volume, but the chain ends at a network share. The share itself may lie inside the tree,
    # unless the tree is known to lie below the same place.
    $top = $Chain.Ids[$Chain.Ids.Count - 1]
    foreach ($id in $Tree.Ids) { if ((Compare-Identity $id $top) -ceq 'same') { return $true } }
    return $false
}

function Get-ExistingFolder([string]$Path) {
    # The deepest part of the path that exists. A link that leads nowhere counts as existing.
    while ($true) {
        try { [void][IO.File]::GetAttributes($Path); return $Path + '\' }
        catch {
            $reason = $_.Exception.GetBaseException()
            if ($reason -isnot [IO.FileNotFoundException] -and $reason -isnot [IO.DirectoryNotFoundException]) { return $Path + '\' }
        }
        $cut = $Path.LastIndexOf('\')
        if ($cut -lt 4) { return $Path + '\' }
        $Path = $Path.Substring(0, $cut)
    }
}

function Assert-OutDirOutside {
    $chain = Get-FolderChain (Get-ExistingFolder $outRoot)
    foreach ($tree in @(@('Source', $sourceChain), @('Target', $targetChain))) {
        # A tree that has no identity makes the whole run "not proven" further down.
        if ($null -ne $tree[1].Ids[0] -and -not (Test-OutsideTree $chain $tree[1])) {
            Stop-Input "-OutDir '$outPlain' leads into -$($tree[0]), or it cannot be shown that it does not. Use a folder on a local disk of this computer, outside both trees."
        }
    }
}

# ---------- Input checks ----------

if ($PSVersionTable.PSVersion.Major -ne 5) { Stop-Input 'run this with Windows PowerShell 5.1 (powershell.exe), not pwsh.' }

$sourcePlain = Get-PlainPath $Source 'Source'
$targetPlain = Get-PlainPath $Target 'Target'
$outPlain = Get-PlainPath $OutDir 'OutDir'
$sourceRoot = Get-LongPath $sourcePlain
$targetRoot = Get-LongPath $targetPlain
$outRoot = Get-LongPath $outPlain

foreach ($pair in @(@('Source', $sourcePlain, $sourceRoot), @('Target', $targetPlain, $targetRoot))) {
    try { $found = [IO.Directory]::Exists($pair[2] + '\') }
    catch { Stop-Input "long paths need .NET Framework 4.6.2 or later on this computer ($($_.Exception.Message))" }
    if (-not $found) { Stop-Input "-$($pair[0]) '$($pair[1])' is not a folder this account can open." }
}
if ((Test-Inside $sourcePlain $targetPlain) -or (Test-Inside $targetPlain $sourcePlain)) {
    Stop-Input 'Source and Target are the same folder, or one is inside the other.'
}
if ((Test-Inside $outPlain $sourcePlain) -or (Test-Inside $outPlain $targetPlain)) {
    Stop-Input '-OutDir is inside one of the two trees. The report must not change what it describes.'
}
$sourceChain = Get-FolderChain ($sourceRoot + '\')
$targetChain = Get-FolderChain ($targetRoot + '\')
$bothLocal = $sourceChain.ToVolumeRoot -and $targetChain.ToVolumeRoot
# A drive letter can stand for a share too, so look at the resolved paths as well.
$onShare = $sourcePlain.StartsWith('\\') -or $targetPlain.StartsWith('\\') -or
    @($sourceChain.Ids[0], $targetChain.Ids[0] | Where-Object { $_ -and $_.Final -like '\\[?]\UNC\*' }).Count -gt 0
$rootsAre = Compare-Identity $sourceChain.Ids[0] $targetChain.Ids[0] $bothLocal
if ($rootsAre -ceq 'same') {
    Stop-Input 'Source and Target are the same folder, reached by two paths (same volume serial number and folder number). A disk clone with the same serial number also looks like this.'
}
if ($rootsAre -ceq 'different' -and ((Test-InChain $sourceChain $targetChain.Ids[0]) -or (Test-InChain $targetChain $sourceChain.Ids[0]))) {
    Stop-Input 'Source and Target are the same folder, or one is inside the other, reached by another path.'
}
Assert-OutDirOutside
if ($Delimiter -ne ',' -and $Delimiter -ne ';') { Stop-Input "-Delimiter must be ',' or ';'." }

$samplePercent = 0.0
if ($HashSample) {
    if ($HashAll) { Stop-Input 'use -HashSample or -HashAll, not both.' }
    if (-not [double]::TryParse($HashSample, 'AllowDecimalPoint', $Invariant, [ref]$samplePercent) -or
        $samplePercent -le 0 -or $samplePercent -gt 100) {
        Stop-Input "-HashSample '$HashSample' must be a percentage above 0 and up to 100, with a point as decimal mark."
    }
}
$seedNumber = 0
if ($Seed) {
    if (-not $HashSample) { Stop-Input '-Seed only has a meaning with -HashSample.' }
    if (-not [int]::TryParse($Seed, 'None', $Invariant, [ref]$seedNumber)) { Stop-Input "-Seed '$Seed' must be a whole number." }
}
elseif ($HashSample) { $seedNumber = Get-Random -Maximum 1000000 }

$copyStartedUtc = $null
if ($CopyStarted) {
    $parsed = [DateTime]::MinValue
    $formats = [string[]]@('yyyy-MM-ddTHH:mm', 'yyyy-MM-ddTHH:mm:ss', 'yyyy-MM-ddTHH:mmK', 'yyyy-MM-ddTHH:mm:ssK')
    if (-not [DateTime]::TryParseExact($CopyStarted, $formats, $Invariant, 'AssumeLocal, AdjustToUniversal', [ref]$parsed)) {
        Stop-Input "-CopyStarted '$CopyStarted' must look like 2026-03-13T18:00."
    }
    if ($parsed -gt [DateTime]::UtcNow) { Stop-Input "-CopyStarted '$CopyStarted' is in the future." }
    $copyStartedUtc = $parsed
}

$exclusions = New-Object 'Collections.Generic.List[object]'
if ($ExcludeList) {
    $excludePlain = Get-PlainPath $ExcludeList 'ExcludeList'
    try { $lines = [IO.File]::ReadAllLines((Get-LongPath $excludePlain)) }
    catch { Stop-Input "-ExcludeList '$excludePlain' cannot be read: $($_.Exception.Message)" }
    foreach ($line in $lines) {
        $text = $line.Trim()
        if (-not $text -or $text.StartsWith('#')) { continue }
        if ($text.IndexOf([char]0xFFFD) -ge 0) { Stop-Input '-ExcludeList must be saved as UTF-8.' }
        # Only * and ? are wildcards: [ ] and ` are common in file names.
        $escaped = $text.Replace('`', '``').Replace('[', '`[').Replace(']', '`]')
        # CultureInvariant: under a Turkish locale the default would not match FILE with file.
        $pattern = New-Object Management.Automation.WildcardPattern($escaped, 'IgnoreCase, CultureInvariant')
        $exclusions.Add([pscustomobject]@{ Text = $text; Pattern = $pattern; Hits = 0 })
    }
}

# ---------- Report files ----------

$counts = New-Object 'Collections.Generic.Dictionary[string,int]'
$unchecked = New-Object 'Collections.Generic.List[string]'     # first few items that could not be checked
$uncheckedCount = 0
$excluded = New-Object 'Collections.Generic.List[string]'      # first few items excluded on purpose
$excludedCount = 0
$excludedFolders = $false
$differenceCount = 0
$permissionCount = 0

function ConvertTo-Csv([object[]]$Values) {
    $cells = foreach ($value in $Values) {
        $text = [string]$value
        # A spreadsheet runs a cell that starts with one of these as a formula.
        if ($text -match '^[=+\-@\t\r]') { $text = "'" + $text }
        '"' + $text.Replace('"', '""') + '"'
    }
    return $cells -join $Delimiter
}

function New-Report([string]$Name, [string[]]$Header) {
    $stream = New-Object IO.FileStream((Join-Tree $outRoot $Name), [IO.FileMode]::CreateNew)
    $writer = New-Object IO.StreamWriter($stream, (New-Object Text.UTF8Encoding($true)))
    $writer.WriteLine((ConvertTo-Csv $Header))
    return $writer
}

function Add-Count([string]$Kind) {
    if ($counts.ContainsKey($Kind)) { $counts[$Kind] = $counts[$Kind] + 1 } else { $counts[$Kind] = 1 }
}

function Add-Unchecked([string]$Relative, [string]$Kind, [string]$Detail) {
    $script:uncheckedCount++
    if ($unchecked.Count -lt $ListLimit) { $unchecked.Add("$Relative  ($Kind - $Detail)") }
}

function Format-Utc([DateTime]$Time) { return $Time.ToString('yyyy-MM-ddTHH:mm:ssZ', $Invariant) }

# Kinds that mean "not proven" instead of "different".
$incompleteKinds = @('Unreadable', 'LinkNotFollowed', 'NotHashed', 'NameClash', 'SameFolder', 'IdentityUnknown')

function Add-Difference([string]$Relative, [string]$Kind, $SourceItem, $TargetItem, [string]$Detail) {
    $cells = @($Relative, $Kind, '', '', '', '', $Detail)
    if ($SourceItem) {
        if ($SourceItem -is [IO.FileInfo]) { $cells[2] = $SourceItem.Length }
        $cells[4] = Format-Utc $SourceItem.LastWriteTimeUtc
    }
    if ($TargetItem) {
        if ($TargetItem -is [IO.FileInfo]) { $cells[3] = $TargetItem.Length }
        $cells[5] = Format-Utc $TargetItem.LastWriteTimeUtc
    }
    $differencesFile.WriteLine((ConvertTo-Csv $cells))
    Add-Count $Kind
    if ($incompleteKinds -ccontains $Kind) { Add-Unchecked $Relative $Kind $Detail }
    else { $script:differenceCount++ }
}

function Get-Reason($ErrorRecord) { return $ErrorRecord.Exception.GetBaseException().Message.Replace("`r", ' ').Replace("`n", ' ') }

# ---------- Reading the trees ----------

function Test-Link($Item) {
    # Junctions and symbolic links are reparse points, but so are deduplicated and cloud files.
    # Only the reparse tag tells them apart, and .NET Framework does not show it.
    return [FileCopyCheck.Native]::IsLink($Item.FullName)
}

function Read-Folder([string]$Root, [string]$Relative, [string]$Side) {
    # Returns name -> item, or $null after recording why the folder could not be read.
    # Do not use $items.Keys or $items.Count on the result: a file named "Keys" or "Count" would answer instead.
    $items = New-Object 'Collections.Generic.Dictionary[string,object]' ([StringComparer]::OrdinalIgnoreCase)
    $shown = if ($Relative) { $Relative } else { '.' }
    try {
        foreach ($item in (New-Object IO.DirectoryInfo((Join-Tree $Root $Relative))).EnumerateFileSystemInfos()) {
            if ($items.ContainsKey($item.Name)) {
                Add-Difference (Join-Name $Relative $item.Name) 'NameClash' $null $null "two names on the $Side differ only in upper and lower case; one of them was not compared"
                continue
            }
            $items.Add($item.Name, $item)
        }
    }
    catch {
        Add-Difference $shown 'Unreadable' $null $null "$Side folder, nothing below it was compared: $(Get-Reason $_)"
        return $null
    }
    return , $items
}

function Join-Name([string]$Folder, [string]$Name) {
    if ($Folder) { return $Folder + '\' + $Name }
    return $Name
}

function Test-Excluded([string]$Relative, [string]$Name) {
    foreach ($rule in $exclusions) {
        if ($rule.Pattern.IsMatch($Name) -or $rule.Pattern.IsMatch($Relative)) {
            $rule.Hits++
            $script:excludedCount++
            if ($excluded.Count -lt $ListLimit) { $excluded.Add($Relative) }
            return $true
        }
    }
    return $false
}

# ---------- Content ----------

$sha = New-Object Security.Cryptography.SHA256CryptoServiceProvider
$sampleLimit = $samplePercent / 100 * 4294967296

function Test-Selected([string]$Relative) {
    # Selection depends only on the seed and the path, so a second run checks the same files again.
    if ($HashAll) { return $true }
    if (-not $HashSample) { return $false }
    $hash = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes("$seedNumber|" + $Relative.ToUpperInvariant()))
    return [BitConverter]::ToUInt32($hash, 0) -lt $sampleLimit
}

function Get-ContentHash($File) {
    $buffer = [int][Math]::Min(1MB, [Math]::Max(4096, $File.Length))
    $share = [IO.FileShare]'ReadWrite, Delete'    # never block a user who has the file open
    $stream = [IO.FileStream]::new($File.FullName, [IO.FileMode]::Open, [IO.FileAccess]::Read, $share, $buffer, [IO.FileOptions]::SequentialScan)
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)) } finally { $stream.Dispose() }
}

function Compare-Content([string]$Relative, $SourceFile, $TargetFile) {
    # Returns 'same', 'different' or 'unknown'.
    $hashes = @('', '')
    $side = 'source'
    try {
        foreach ($i in 0, 1) {
            $file = @($SourceFile, $TargetFile)[$i]
            $side = @('source', 'target')[$i]
            if ([int]$file.Attributes -band $NotLocal) {
                Add-Difference $Relative 'NotHashed' $SourceFile $TargetFile "$side file is offline or cloud-only; reading it would recall it"
                return 'unknown'
            }
            $hashes[$i] = Get-ContentHash $file
        }
    }
    catch {
        Add-Difference $Relative 'Unreadable' $SourceFile $TargetFile "$side content: $(Get-Reason $_)"
        return 'unknown'
    }
    $script:hashedFiles++
    $script:hashedBytes += $SourceFile.Length
    if ($hashes[0] -ceq $hashes[1]) { return 'same' }
    return 'different'
}

# ---------- Permissions ----------

$accountNames = New-Object 'Collections.Generic.Dictionary[string,string]'
$unresolved = New-Object 'Collections.Generic.Dictionary[string,int]'

function Get-AccountName($Sid) {
    # Returns '' when this computer does not know the account.
    $key = $Sid.Value
    if (-not $accountNames.ContainsKey($key)) {
        try { $accountNames[$key] = $Sid.Translate([Security.Principal.NTAccount]).Value }
        catch {
            if ($_.Exception.GetBaseException() -isnot [Security.Principal.IdentityNotMappedException]) { throw }
            $accountNames[$key] = ''
        }
    }
    return $accountNames[$key]
}

function Add-PermissionRow([string]$Relative, [string]$Kind, $Sid, [string]$SourceValue, [string]$TargetValue, [string]$Detail) {
    $account = ''
    if ($Sid) { $account = Get-AccountName $Sid; if (-not $account) { $account = $Sid.Value } }
    $permissionsFile.WriteLine((ConvertTo-Csv @($Relative, $Kind, $account, $SourceValue, $TargetValue, $Detail)))
    Add-Count $Kind
    if ($Kind -ceq 'PermissionsUnreadable') { Add-Unchecked $Relative $Kind $Detail } else { $script:permissionCount++ }
}

function Get-Entries($Security, [bool]$Inherited) {
    # Explicit or inherited access entries, keyed by everything that gives them meaning.
    $entries = New-Object 'Collections.Generic.Dictionary[string,object]'
    foreach ($rule in $Security.GetAccessRules(-not $Inherited, $Inherited, $SidType)) {
        $text = "$($rule.AccessControlType) $($rule.FileSystemRights) (inherit: $($rule.InheritanceFlags); propagate: $($rule.PropagationFlags))"
        $entries["$($rule.IdentityReference.Value) $text"] = [pscustomobject]@{ Sid = $rule.IdentityReference; Text = $text }
    }
    return , $entries
}

function Compare-Entries([string]$Relative, $SourceSecurity, $TargetSecurity, [bool]$Inherited, [string]$Detail) {
    $old = Get-Entries $SourceSecurity $Inherited
    $new = Get-Entries $TargetSecurity $Inherited
    foreach ($key in $old.get_Keys()) {
        if (-not $new.ContainsKey($key)) { Add-PermissionRow $Relative 'EntryMissing' $old[$key].Sid $old[$key].Text '' $Detail }
    }
    foreach ($key in $new.get_Keys()) {
        if (-not $old.ContainsKey($key)) { Add-PermissionRow $Relative 'EntryExtra' $new[$key].Sid '' $new[$key].Text $Detail }
        if (-not $Inherited -and -not (Get-AccountName $new[$key].Sid)) { Add-Unresolved $Relative $new[$key].Sid 'access entry' }
    }
}

function Add-Unresolved([string]$Relative, $Sid, [string]$Where) {
    if ($unresolved.ContainsKey($Sid.Value)) { $unresolved[$Sid.Value] = $unresolved[$Sid.Value] + 1 } else { $unresolved[$Sid.Value] = 1 }
    Add-PermissionRow $Relative 'AccountUnknown' $Sid '' $Where "this account does not resolve on $env:COMPUTERNAME"
}

function Compare-Permissions([string]$Relative, $SourceItem, $TargetItem) {
    $side = 'source'
    try {
        $sections = [Security.AccessControl.AccessControlSections]'Owner, Access'
        $old = $SourceItem.GetAccessControl($sections)
        $side = 'target'
        $new = $TargetItem.GetAccessControl($sections)
        $script:permissionPairs++

        $oldOwner = $old.GetOwner($SidType)
        $newOwner = $new.GetOwner($SidType)
        if ("$oldOwner" -cne "$newOwner") {
            $names = foreach ($sid in $oldOwner, $newOwner) { if ($sid) { $name = Get-AccountName $sid; if ($name) { $name } else { $sid.Value } } else { '(none)' } }
            Add-PermissionRow $Relative 'OwnerDiffers' $null $names[0] $names[1] ''
        }
        if ($newOwner -and -not (Get-AccountName $newOwner)) { Add-Unresolved $Relative $newOwner 'owner' }

        if ($old.AreAccessRulesProtected -ne $new.AreAccessRulesProtected) {
            $words = foreach ($security in $old, $new) { if ($security.AreAccessRulesProtected) { 'inheritance off' } else { 'inheritance on' } }
            Add-PermissionRow $Relative 'InheritanceDiffers' $null $words[0] $words[1] ''
        }
        Compare-Entries $Relative $old $new $false ''
        # Below the top folder, inherited entries follow from what is compared here. At the top they come from outside.
        if ($Relative -ceq '.') { Compare-Entries $Relative $old $new $true 'inherited from above the top folder' }
    }
    catch { Add-PermissionRow $Relative 'PermissionsUnreadable' $null '' '' "${side}: $(Get-Reason $_)" }
}

function Get-RealRoot($Chain) {
    # Windows reads the permissions of a junction from the junction itself, not from the folder it leads to.
    # Returns the resolved folder, or throws when it is not proven to be the one whose files are compared.
    $followed = $Chain.Ids[0]
    if ($null -eq $followed -or -not $followed.Final) { throw 'the path of the top folder could not be resolved, so its permissions were not compared' }
    $path = $followed.Final.TrimEnd('\') + '\'
    $itself = New-Object FileCopyCheck.Native+Identity
    if (-not [FileCopyCheck.Native]::IdentifyItself($path, [ref]$itself)) { throw 'the top folder could not be opened to read its permissions' }
    $same = Compare-Identity $itself $followed
    # Without folder numbers, a folder that is no reparse point is still certain to be no link.
    if ($same -ceq 'same' -or ($same -ceq 'unknown' -and -not ($itself.Attributes -band 0x400))) {
        return New-Object IO.DirectoryInfo($path)
    }
    throw 'the resolved path of the top folder is still a link, so its permissions were not compared'
}

function Compare-RootPermissions {
    $side = 'source'
    try {
        $sourceItem = Get-RealRoot $sourceChain
        $side = 'target'
        $targetItem = Get-RealRoot $targetChain
    }
    catch { Add-PermissionRow '.' 'PermissionsUnreadable' $null '' '' "${side}: $(Get-Reason $_)"; return }
    Compare-Permissions '.' $sourceItem $targetItem
}

# ---------- Comparison ----------

$totals = @{ SourceFiles = 0; SourceBytes = [long]0; SourceFolders = 0; TargetFiles = 0; TargetBytes = [long]0; TargetFolders = 0 }
$pairedFiles = 0; $equalSizePairs = 0; $hashedFiles = 0; $hashedBytes = [long]0
$hourOffsets = 0; $permissionPairs = 0

function Test-NewSinceCopy($Item) {
    # A file moved into the tree keeps an old write time but gets a new creation time, so look at both.
    return $copyStartedUtc -and ($Item.LastWriteTimeUtc -ge $copyStartedUtc -or $Item.CreationTimeUtc -ge $copyStartedUtc)
}

function Add-Total($Item, [string]$Side) {
    if ($Item -is [IO.FileInfo]) { $totals["${Side}Files"]++; $totals["${Side}Bytes"] += $Item.Length }
    else { $totals["${Side}Folders"]++ }
}

function Compare-File([string]$Relative, $SourceFile, $TargetFile) {
    $script:pairedFiles++
    $seconds = ($TargetFile.LastWriteTimeUtc - $SourceFile.LastWriteTimeUtc).TotalSeconds
    $timeDiffers = [Math]::Abs($seconds) -gt $ToleranceSeconds
    $changedLater = $copyStartedUtc -and $SourceFile.LastWriteTimeUtc -ge $copyStartedUtc

    if ($SourceFile.Length -ne $TargetFile.Length) {
        if ($changedLater -and $timeDiffers) { Add-Difference $Relative 'ChangedSinceCopy' $SourceFile $TargetFile 'size differs; source was written after CopyStarted' }
        else { Add-Difference $Relative 'SizeDiffers' $SourceFile $TargetFile '' }
        return
    }
    $script:equalSizePairs++
    $content = 'not checked'
    if (Test-Selected $Relative) { $content = Compare-Content $Relative $SourceFile $TargetFile }

    if ($timeDiffers) {
        if ([Math]::Abs([Math]::Abs($seconds) - 3600) -le $ToleranceSeconds) { $script:hourOffsets++ }
        $detail = "target time minus source time: $([Math]::Round($seconds)) s; content: $content"
        if ($changedLater) { Add-Difference $Relative 'ChangedSinceCopy' $SourceFile $TargetFile $detail }
        elseif ($content -ceq 'different') { Add-Difference $Relative 'ContentDiffers' $SourceFile $TargetFile $detail }
        else { Add-Difference $Relative 'TimeDiffers' $SourceFile $TargetFile $detail }
    }
    elseif ($content -ceq 'different') {
        Add-Difference $Relative 'ContentDiffers' $SourceFile $TargetFile 'same size and time, different SHA-256'
    }
}

function Compare-Trees {
    # An explicit stack instead of recursion, so that depth is not limited by PowerShell.
    $folders = New-Object 'Collections.Generic.Stack[object]'
    $folders.Push(@('', $true, $true))
    if ($rootsAre -ceq 'unknown') {
        Add-Difference '.' 'IdentityUnknown' $null $null 'could not find out whether Source and Target are two different folders or one folder reached by two paths'
    }
    if ($Permissions) { Compare-RootPermissions }

    while ($folders.Count -gt 0) {
        $folder, $inSource, $inTarget = $folders.Pop()
        $old = $null; $new = $null
        if ($inSource) { $old = Read-Folder $sourceRoot $folder 'source' }
        if ($inTarget) { $new = Read-Folder $targetRoot $folder 'target' }
        if (($inSource -and $null -eq $old) -or ($inTarget -and $null -eq $new)) { continue }

        $names = New-Object 'Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
        if ($inSource) { $names.UnionWith($old.get_Keys()) }
        if ($inTarget) { $names.UnionWith($new.get_Keys()) }
        $sorted = New-Object string[] $names.Count
        $names.CopyTo($sorted)
        [Array]::Sort($sorted, [StringComparer]::Ordinal)
        Write-Progress -Activity 'Comparing' -Status "$pairedFiles file pairs, $differenceCount differences" -CurrentOperation $folder

        $below = New-Object 'Collections.Generic.List[object]'
        foreach ($name in $sorted) {
            $relative = Join-Name $folder $name
            $a = $null; $b = $null
            if ($inSource -and $old.ContainsKey($name)) { $a = $old[$name] }
            if ($inTarget -and $new.ContainsKey($name)) { $b = $new[$name] }
            if ($exclusions.Count -and (Test-Excluded $relative $name)) {
                if ($a -is [IO.DirectoryInfo] -or $b -is [IO.DirectoryInfo]) { $script:excludedFolders = $true }
                continue
            }

            $isLink = $false
            try {
                foreach ($item in $a, $b) {
                    if ($item -and ([int]$item.Attributes -band 0x400) -and (Test-Link $item)) { $isLink = $true }
                }
            }
            catch { Add-Difference $relative 'Unreadable' $a $b "cannot tell whether this is a link: $(Get-Reason $_)"; continue }

            if ($a) { Add-Total $a 'Source' }
            if ($b) { Add-Total $b 'Target' }

            if (-not $b) {
                if (Test-NewSinceCopy $a) { Add-Difference $relative 'ChangedSinceCopy' $a $null 'not on the target; created or written after CopyStarted' }
                else { Add-Difference $relative 'Missing' $a $null $(if ($isLink) { 'link' } else { '' }) }
                if ($a -is [IO.DirectoryInfo] -and -not $isLink) { $below.Add(@($relative, $true, $false)) }
            }
            elseif (-not $a) {
                Add-Difference $relative 'Extra' $null $b $(if ($isLink) { 'link' } else { '' })
                if ($b -is [IO.DirectoryInfo] -and -not $isLink) { $below.Add(@($relative, $false, $true)) }
            }
            elseif ($isLink) { Add-Difference $relative 'LinkNotFollowed' $a $b 'junction or symbolic link on at least one side; what it points to was not compared' }
            elseif ($a.GetType() -ne $b.GetType()) { Add-Difference $relative 'TypeDiffers' $a $b 'a file on one side, a folder on the other' }
            else {
                if ($a -is [IO.DirectoryInfo] -and $rootsAre -ceq 'different') {
                    # For example a DFS link, which does not look like a link.
                    $foldersAre = Compare-Identity (Get-FolderIdentity ($a.FullName + '\')) (Get-FolderIdentity ($b.FullName + '\')) $bothLocal
                    if ($foldersAre -ceq 'same') { Add-Difference $relative 'SameFolder' $a $b 'both paths lead to one folder; nothing below it was compared'; continue }
                    if ($foldersAre -ceq 'unknown') { Add-Difference $relative 'IdentityUnknown' $a $b 'could not find out whether these are two different folders' }
                }
                if ($Permissions) { Compare-Permissions $relative $a $b }
                if ($a -is [IO.FileInfo]) { Compare-File $relative $a $b }
                else { $below.Add(@($relative, $true, $true)) }
            }
        }
        for ($i = $below.Count - 1; $i -ge 0; $i--) { $folders.Push($below[$i]) }    # so that A comes off before B
    }
    Write-Progress -Activity 'Comparing' -Completed
}

# ---------- Sign-off ----------

function Format-Local([DateTimeOffset]$Time) { return $Time.ToString('yyyy-MM-dd HH:mm:ss zzz', $Invariant) }

function Get-SignOff {
    $contentLine =
        if ($HashAll) { "yes, SHA-256 of $hashedFiles of $equalSizePairs file pairs with equal size ($hashedBytes bytes)" }
        elseif ($HashSample) {
            $share = if ($equalSizePairs) { [Math]::Round(100 * $hashedFiles / $equalSizePairs, 2) } else { 0 }
            "sample only, SHA-256 of $hashedFiles of $equalSizePairs file pairs with equal size ($share%, $hashedBytes bytes), requested $HashSample%, seed $seedNumber"
        }
        else { '**NO**' }
    $permissionLine = if ($Permissions) { "yes, owner, inheritance setting and explicit entries of $permissionPairs pairs" } else { '**NO**' }

    '# File copy sign-off'
    ''
    "**Result: $verdict**"
    ''
    '| | |'
    '|---|---|'
    "| Source | $sourcePlain |"
    "| Target | $targetPlain |"
    "| Compared | $(Format-Local $started) to $(Format-Local $ended) |"
    "| Run on / by | $env:COMPUTERNAME / $env:USERDOMAIN\$env:USERNAME |"
    if ($CopyStarted) { "| Copy started | $(Format-Local ([DateTimeOffset]$copyStartedUtc).ToLocalTime()) |" }
    "| Source tree | $($totals.SourceFiles) files, $($totals.SourceFolders) folders, $($totals.SourceBytes) bytes |"
    "| Target tree | $($totals.TargetFiles) files, $($totals.TargetFolders) folders, $($totals.TargetBytes) bytes |"
    "| Names, sizes, write times | yes, $pairedFiles file pairs |"
    "| Content | $contentLine |"
    "| Permissions | $permissionLine |"
    ''
    '## Findings'
    ''
    if ($counts.Count -eq 0) { 'None.' }
    else {
        '| Kind | Items |'
        '|---|---|'
        foreach ($kind in ($counts.get_Keys() | Sort-Object)) { "| $kind | $($counts[$kind]) |" }
        ''
        'Every item is listed in differences.csv' + $(if ($Permissions) { ' and permissions.csv.' } else { '.' })
    }
    if ($warnings.Count) { ''; foreach ($warning in $warnings) { "- Warning: $warning" } }
    if ($uncheckedCount) {
        ''
        "## Could not be checked ($uncheckedCount)"
        ''
        foreach ($line in $unchecked) { "    $line" }
        if ($uncheckedCount -gt $unchecked.Count) { "    ... and $($uncheckedCount - $unchecked.Count) more in the CSV files" }
    }
    if ($unresolved.Count) {
        ''
        "## Accounts on the target that do not resolve on $env:COMPUTERNAME ($($unresolved.Count))"
        ''
        foreach ($sid in ($unresolved.get_Keys() | Sort-Object | Select-Object -First $ListLimit)) { "    $sid  ($($unresolved[$sid]) places)" }
        if ($unresolved.Count -gt $ListLimit) { "    ... and $($unresolved.Count - $ListLimit) more in permissions.csv" }
    }
    ''
    '## Not checked'
    ''
    if (-not $HashAll) { $(if ($HashSample) { '- Content of the files outside the sample.' } else { '- Content of any file. Equal size and time do not prove equal content.' }) }
    if ($Permissions) { '- Whether inherited entries were applied to every item below the top folder; audit entries; share permissions; effective access of a user.' }
    else { '- Permissions and owners.' }
    '- Alternate data streams, file attributes, folder times, creation times, short names, hard links, quotas.'
    '- Upper and lower case of names. "Plan.txt" and "PLAN.TXT" count as the same name.'
    if ($onShare) { '- Items that a network share hides from this account (access-based enumeration).' }
    if (-not $CopyStarted) { '- Whether a difference is a change made on the source after the copy (no -CopyStarted given).' }
    if ($exclusions.Count) {
        '- Items excluded on purpose, with everything below them:'
        ''
        foreach ($rule in $exclusions) { "      $($rule.Text)  ($($rule.Hits) items)" }
        if ($excludedCount) {
            ''
            "  Excluded items ($excludedCount):"
            ''
            foreach ($line in $excluded) { "      $line" }
            if ($excludedCount -gt $excluded.Count) { "      ... and $($excludedCount - $excluded.Count) more" }
        }
    }
    ''
    '## Decision'
    ''
    'Accepted differences and why: ______'
    ''
    'Name: ______  Date: ______  Signature: ______'
}

# ---------- Run ----------

$reportNames = 'differences.csv', 'permissions.csv', 'signoff.md'
foreach ($name in $reportNames) {
    if ([IO.File]::Exists((Join-Tree $outRoot $name))) { Stop-Input "-OutDir '$outPlain' already holds $name. Use a new folder for each run." }
}
$differencesFile = $null; $permissionsFile = $null
try {
    [void][IO.Directory]::CreateDirectory($outRoot)
    Assert-OutDirOutside    # again, now that the whole path exists
    $differencesFile = New-Report 'differences.csv' @('RelativePath', 'Kind', 'SourceSize', 'TargetSize', 'SourceTimeUtc', 'TargetTimeUtc', 'Detail')
    if ($Permissions) { $permissionsFile = New-Report 'permissions.csv' @('RelativePath', 'Kind', 'Account', 'SourceValue', 'TargetValue', 'Detail') }
}
catch { Stop-Input "cannot write to -OutDir '$outPlain': $(Get-Reason $_)" }

$started = [DateTimeOffset]::Now
try {
    Compare-Trees
    $ended = [DateTimeOffset]::Now

    $warnings = New-Object 'Collections.Generic.List[string]'
    if ($hourOffsets) { $warnings.Add("$hourOffsets files are exactly one hour apart. Check time zone and daylight saving handling before you copy again.") }
    if ($unresolved.Count -and $targetPlain.StartsWith('\\')) { $warnings.Add('Accounts were looked up on this computer, not on the target server. Run it on the target server before you act on unknown accounts.') }
    $incomplete = $uncheckedCount -gt 0
    if ($pairedFiles -eq 0) { $incomplete = $true; $warnings.Add('No file exists in both trees, so nothing was compared. Check the two paths.') }
    elseif ($HashSample -and $equalSizePairs -and $hashedFiles -eq 0) { $incomplete = $true; $warnings.Add('The sample contained no file that could be hashed. Use a higher -HashSample or -HashAll.') }

    $found = $differenceCount + $permissionCount
    if ($incomplete) { $exitCode = 2; $verdict = "INCOMPLETE - not proven. $uncheckedCount items could not be checked, $found differences found" }
    elseif ($found) { $exitCode = 1; $verdict = "DIFFERENCES - $found found" }
    else { $exitCode = 0; $verdict = 'MATCH for the checks requested' }
    if (-not $HashAll) { $verdict += $(if ($HashSample) { ' (content: sample only)' } else { ' (content was NOT checked)' }) }

    # A folder counts once, whatever it holds, so the number alone would say too little.
    if ($excludedFolders) { $verdict += " ($excludedCount names excluded; excluded folders with everything below them)" }
    elseif ($excludedCount) { $verdict += " ($excludedCount items excluded)" }

    # First finish the CSV files: a sign-off must not stand beside a list that was cut off, for example by a full disk.
    foreach ($file in $differencesFile, $permissionsFile) { if ($file) { $file.Dispose() } }
    $lines = [string[]]@(Get-SignOff)
    [IO.File]::WriteAllLines((Join-Tree $outRoot 'signoff.md'), $lines, (New-Object Text.UTF8Encoding($true)))
}
catch {
    [Console]::Error.WriteLine("Stopped before the end, no sign-off written: $(Get-Reason $_) ($($_.InvocationInfo.ScriptLineNumber))")
    exit 2
}
finally {
    foreach ($file in $differencesFile, $permissionsFile) { if ($file) { try { $file.Dispose() } catch { Write-Verbose "$_" } } }
    $sha.Dispose()
}

"RESULT: $verdict"
"Files:  $($totals.SourceFiles) source, $($totals.TargetFiles) target, $pairedFiles in both, $hashedFiles hashed"
foreach ($kind in ($counts.get_Keys() | Sort-Object)) { "        $($kind.PadRight(22)) $($counts[$kind])" }
foreach ($warning in $warnings) { "Warning: $warning" }
"Report: $outPlain\signoff.md"
exit $exitCode
