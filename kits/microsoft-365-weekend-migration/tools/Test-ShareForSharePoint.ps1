<#
.SYNOPSIS
Check a file share before moving it to SharePoint, Teams or OneDrive.

.DESCRIPTION
Lists names and paths that Microsoft's published rules refuse or warn about, and
summarises size and age for each top-level folder so its owner can decide what to
keep, archive or delete. Reads only: it does not sign in to anything, and it does
not rename, move or open a file. Suggestions are text in a CSV.

Windows PowerShell 5.1, .NET Framework 4.6.2 or later (Windows Server 2016 and later).

Exit codes: 0 no blocking issue, 1 blocking issues, 2 scan incomplete (this wins
over 1), 3 input error.

.PARAMETER Path
Folder or UNC path to scan. Taken literally: [ ] and * are not wildcards here.

.PARAMETER InputCsv
Use an existing file list instead of -Path. Needs -SourceRoot.

.PARAMETER SourceRoot
With -InputCsv: the folder in the list that will become the library root. It is not
guessed, because a wrong root gives wrong path lengths.

.PARAMETER TargetPrefix
Planned site and library, for example 'sites/Projects/Shared Documents', or the
library address copied from the browser. With a full address the encoded length also
counts the tenant address, as the Migration Manager scan does.

.PARAMETER TargetIsSubfolder
The target is a folder inside the library, not its root (for example a Teams channel
folder). Turns off the rule that applies to the library root only.

.PARAMETER SyncRoot
Local folder of the synced library for the user with the longest profile path. Adds
the two local path checks.

.PARAMETER OutDir
Where issues.csv and folders.csv are written. Must be outside the scanned folder.

.PARAMETER Force
Replace issues.csv and folders.csv from an earlier run. Without it the script stops,
because folders.csv may already hold the owners' decisions.

.PARAMETER Delimiter
Output delimiter, ',' (default) or ';'. Excel opens a CSV in one column when the
delimiter is not the one of the region; Turkey and Germany, for example, use ';'.

.PARAMETER MapColumn
CSV column names the script does not recognise, for example 'Path=MyHeader,Size=Bytes'.

.PARAMETER DateFormat
.NET format of the modified column, for example 'dd.MM.yyyy HH:mm:ss'.

.PARAMETER AsOf
Date used for the age columns. Default: today.

.PARAMETER ListRules
Print the rule table with sources and check date, then stop.

.EXAMPLE
.\Test-ShareForSharePoint.ps1 -Path \\fs01\Projects -TargetPrefix 'sites/Projects/Shared Documents' -OutDir C:\Evidence\Projects

.EXAMPLE
.\Test-ShareForSharePoint.ps1 -InputCsv files.csv -SourceRoot '\\fs01\Projects' -TargetPrefix 'sites/Projects/Shared Documents'
#>
[CmdletBinding()]
param(
    [string]$Path,
    [string]$InputCsv,
    [string]$SourceRoot,
    [string]$TargetPrefix,
    [switch]$TargetIsSubfolder,
    [string]$SyncRoot,
    [string]$OutDir = '.\sharepoint-check',
    [switch]$Force,
    [string]$Delimiter = ',',
    [string[]]$MapColumn,
    [string]$DateFormat,
    [string]$AsOf,
    [switch]$ListRules
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
# Anything unexpected ends with 3, so that 1 always means 'blocking issues found'.
trap [Management.Automation.PipelineStoppedException] { break }
trap { [Console]::Error.WriteLine("Stopped: $($_.Exception.Message) (line $($_.InvocationInfo.ScriptLineNumber))"); exit 3 }

# --- Rules -------------------------------------------------------------------
# One table: rule, severity, limit, source, date the source was read. When Microsoft
# changes a page, change the row here. Sources marked with the same letter are one page.
$Checked = '2026-12-27'
$R = 'https://support.microsoft.com/en-us/office/restrictions-and-limitations-in-onedrive-and-sharepoint-64883a5d-228e-48f5-b3d2-eb39e07630fa'
$L = 'https://support.microsoft.com/en-us/onedrive/what-are-file-path-length-limits'
$S = 'https://learn.microsoft.com/en-us/office365/servicedescriptions/sharepoint-online-service-description/sharepoint-online-limits'
$C = 'https://learn.microsoft.com/en-us/sharepoint/allow-or-prevent-custom-script'
$G = 'https://learn.microsoft.com/en-us/graph/onedrive-addressing-driveitems'
$K = 'https://learn.microsoft.com/en-us/onedrive/developer/rest-api/concepts/case-sensitivity'

$RuleTable = @(
    # Id              Severity      Limit                          Source  What it means
    ,@('CHARACTER',   'Blocking',   '" * : < > ? / \ |',              $R, 'Character not allowed in a file or folder name')
    ,@('SPACE',       'Blocking',   'no leading or trailing space',   $R, 'Name starts or ends with a space')
    ,@('RESERVED',    'Blocking',   '.lock CON PRN AUX NUL COM0-COM9 LPT0-LPT9 _vti_ desktop.ini ~$*', $R, 'Name not allowed')
    ,@('VTI',         'Blocking',   '_vti_ anywhere in the name',     $R, 'Name contains _vti_')
    ,@('FORMS',       'Blocking',   'forms at library root',          $R, 'File or folder called forms at the root of the library')
    ,@('FOLDERSTART', 'Blocking',   'U+309B or U+1027 first',         $R, 'Folder name starts with a character that is not allowed there')
    ,@('PATH',        'Blocking',   '400',                            $S, 'Decoded target path, file name included, is too long')
    ,@('SIZE',        'Blocking',   '250 GB',                         $S, 'File is larger than the upload limit')
    ,@('CASE',        'Blocking',   'names compared without case',    $K, 'Two names in one folder differ only by upper and lower case')
    ,@('SYNCPATH',    'Blocking',   '520',                            $L, 'Local path is too long for the OneDrive sync app (needs -SyncRoot)')
    ,@('PATHENCODED', 'Warning',    '400',                            $L, 'Target path is too long only when encoded (a space counts as %20)')
    ,@('OFFICEPATH',  'Warning',    '256',                            $L, 'Synced copy will not open in Office desktop apps (needs -SyncRoot)')
    ,@('NAME255',     'Warning',    '255',                            $L, 'Name too long to sync to File Explorer or Finder')
    ,@('SCRIPT',      'Warning',    'asmx ascx aspx htc jar master swf xap xsf', $C, 'File type is refused or does not work while custom script is off, the default')
    ,@('HASHPERCENT', 'Warning',    '# %',                            $R, 'Allowed, but some organizations have not turned on support')
    ,@('SEMICOLON',   'Warning',    ';',                              $R, 'Office desktop apps cannot save to a folder with ; in its name')
    ,@('FOLDERDOT',   'Warning',    'no trailing period on a folder', $G, 'Folder name ends with a period')
    ,@('TILDE',       'Warning',    'no leading ~',                   $G, 'Name starts with ~')
    ,@('ONENOTE',     'Warning',    '2 GB per notebook',              $R, 'OneNote notebook: move it with the OneNote app')
    ,@('TMP',         'Warning',    '.tmp',                           $R, 'Temporary files do not sync')
    ,@('LINK',        'Warning',    'not followed',                   $R, 'Junction or symbolic link: its content was not checked')
    ,@('ITEMS',       'Warning',    '300000',                         $R, 'More files and folders than recommended for sync')
    ,@('LEFTBEHIND',  'Skip',       'desktop.ini, ~$ files',          $R, 'System or Office lock file: not allowed in the library, normally not needed there')
    ,@('NOTCHECKED',  'Not checked', '',                              '',  'Folder could not be read, or CSV row could not be used')
)
$Rule = @{}
foreach ($row in $RuleTable) { $Rule[$row[0]] = $row }

if ($ListRules) {
    foreach ($row in $RuleTable) {
        if ($row[0] -eq 'NOTCHECKED') { continue }
        [pscustomobject][ordered]@{ Rule = $row[0]; Severity = $row[1]; Limit = $row[2]; Meaning = $row[4]; Source = $row[3]; Checked = $Checked }
    }
    exit 0
}

$MaxPath = 400; $MaxSync = 520; $MaxOffice = 256; $MaxName = 255; $MaxItems = 300000
$MaxSize = 250GB   # counted as 250 x 2^30 bytes

# Culture-invariant, so that I and i match on a Turkish system too.
$opt = [Text.RegularExpressions.RegexOptions]'IgnoreCase, CultureInvariant, Compiled'
$fwd = [string][char]0x309B + [char]0x1027
$rxSuspect = New-Object regex ('["*:<>?/\\|#%;]|^[ ~.' + $fwd + ']|[ .]\z|_vti_|^(con|prn|aux|nul|com[0-9]|lpt[0-9]|forms|desktop\.ini)\z|\.(asmx|ascx|aspx|htc|jar|master|swf|xap|xsf|onetoc2|tmp)\z'), $opt
$rxChars = New-Object regex '["*:<>?/\\|]', $opt
$rxReserved = New-Object regex '^(\.lock|con|prn|aux|nul|com[0-9]|lpt[0-9]|desktop\.ini)\z', $opt
$rxScript = New-Object regex '\.(asmx|ascx|aspx|htc|jar|master|swf|xap|xsf)\z', $opt
# Characters a URL path carries unencoded (RFC 3986 pchar). Everything else becomes
# %XX for each UTF-8 byte: a space counts 3, most accented letters count 6.
$rxPlain = New-Object regex "[A-Za-z0-9\-._~!$&'()*+,;=:@]+", ([Text.RegularExpressions.RegexOptions]'CultureInvariant, Compiled')
$utf8 = New-Object Text.UTF8Encoding $false
$inv = [Globalization.CultureInfo]::InvariantCulture

# --- Helpers -----------------------------------------------------------------
function Stop-Input([string]$Message) {
    [Console]::Error.WriteLine("Input error: $Message")
    exit 3
}
function Get-EncodedLength([string]$Text) {
    $rest = $rxPlain.Replace($Text, '')
    $Text.Length - $rest.Length + 3 * $utf8.GetByteCount($rest)
}
function Get-FullPath([string]$p) {
    $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($p)
}
function ConvertTo-LongPath([string]$p) {
    if ($p.StartsWith('\\?\')) { return $p }
    if ($p.StartsWith('\\')) { return '\\?\UNC\' + $p.Substring(2) }
    '\\?\' + $p
}
function ConvertTo-Cell($v) {
    # Quoted text. A leading = + - @ would run as a formula in Excel, so it gets a '.
    $t = [string]$v
    if ($t -match '^[=+\-@\t\r]') { $t = "'" + $t }
    '"' + $t.Replace('"', '""') + '"'
}
function ConvertTo-Mb([double]$Bytes) {
    # Whole numbers on purpose: Excel reads 77.752 as 77752 where the point separates thousands.
    [Math]::Round($Bytes / 1MB, [MidpointRounding]::AwayFromZero).ToString('0', $inv)
}
function New-Stat([string]$Name) {
    @{ Name = $Name; Files = 0; Folders = 0; Bytes = [double]0; Y1 = [double]0; Y3 = [double]0; Y5 = [double]0; NoDate = 0
       Longest = 0; LongestEncoded = 0; Blocking = 0; Warning = 0; Skip = 0; NotChecked = 0 }
}
$script:ruleCount = @{}
function Add-Issue([string]$Item, [string]$Id, $Actual, [string]$Suggestion, $Stat) {
    $row = $Rule[$Id]
    $script:ruleCount[$Id] = 1 + [int]$script:ruleCount[$Id]
    switch ($row[1]) {
        'Blocking' { $Stat.Blocking++ }
        'Warning' { $Stat.Warning++ }
        'Skip' { $Stat.Skip++ }
        default { $Stat.NotChecked++ }
    }
    $cells = foreach ($v in $Item, $Id, $row[1], $row[4], $Actual, $row[2], $Suggestion) { ConvertTo-Cell $v }
    $script:issueWriter.WriteLine($cells -join $Delimiter)
}
function Test-ItemName([string]$Name, [bool]$IsDir, [bool]$AtLibraryRoot, [string]$Item, $Stat) {
    $ord = [StringComparison]::OrdinalIgnoreCase
    if (-not $IsDir -and ($Name.Equals('desktop.ini', $ord) -or $Name.StartsWith('~$'))) {
        Add-Issue $Item 'LEFTBEHIND' $Name 'Leave it out of the move' $Stat
        return
    }
    $safe = $rxChars.Replace($Name, '-').Trim(' ')
    if ($safe -eq '') { $safe = 'renamed' }
    $m = $rxChars.Matches($Name)
    if ($m.Count) {
        $found = @($m | ForEach-Object { $_.Value } | Select-Object -Unique) -join ' '
        Add-Issue $Item 'CHARACTER' $found "Rename, for example to: $safe" $Stat
    }
    if ($Name.StartsWith(' ') -or $Name.EndsWith(' ')) { Add-Issue $Item 'SPACE' "[$Name]" "Rename to: $safe" $Stat }
    if ($rxReserved.IsMatch($Name) -or $Name.StartsWith('~$')) {
        Add-Issue $Item 'RESERVED' $Name 'Rename it' $Stat
    }
    elseif ($Name.StartsWith('~')) { Add-Issue $Item 'TILDE' $Name 'Rename without the leading ~' $Stat }
    if ($Name.IndexOf('_vti_', $ord) -ge 0) { Add-Issue $Item 'VTI' $Name 'Rename without _vti_' $Stat }
    if ($AtLibraryRoot -and $Name.Equals('forms', $ord)) { Add-Issue $Item 'FORMS' $Name 'Rename it, or place it one level deeper' $Stat }
    if ($Name.IndexOfAny([char[]]'#%') -ge 0) { Add-Issue $Item 'HASHPERCENT' $Name 'Check that # and % are allowed in your tenant, or rename' $Stat }
    if ($IsDir) {
        if ($fwd.IndexOf($Name[0]) -ge 0) { Add-Issue $Item 'FOLDERSTART' $Name 'Rename the folder' $Stat }
        if ($Name.IndexOf(';') -ge 0) { Add-Issue $Item 'SEMICOLON' $Name 'Rename without ;' $Stat }
        if ($Name.EndsWith('.')) { Add-Issue $Item 'FOLDERDOT' $Name 'Rename without the last period' $Stat }
    }
    else {
        if ($rxScript.IsMatch($Name)) { Add-Issue $Item 'SCRIPT' ([IO.Path]::GetExtension($Name.Trim())) 'Keep it on a file server, or plan a site that allows custom script' $Stat }
        if ($Name.EndsWith('.tmp', $ord)) { Add-Issue $Item 'TMP' $Name 'Leave it out of the move if nobody needs it' $Stat }
        if ($Name.EndsWith('.onetoc2', $ord)) { Add-Issue $Item 'ONENOTE' $Name 'Move this notebook with the OneNote app and leave its folder out of the copy' $Stat }
    }
}

# --- Input checks ------------------------------------------------------------
if (-not $Path -and -not $InputCsv) { Stop-Input 'give -Path (a folder) or -InputCsv (a file list). -ListRules prints the rules.' }
if ($Path -and $InputCsv) { Stop-Input 'give either -Path or -InputCsv, not both.' }
if (-not $TargetPrefix) { Stop-Input "give -TargetPrefix, for example 'sites/Projects/Shared Documents'. Without it the path length cannot be calculated." }
if ($Delimiter -ne ',' -and $Delimiter -ne ';') { Stop-Input "-Delimiter must be ',' or ';'." }
if ($AsOf) {
    $asOfDate = [datetime]::MinValue
    if (-not [datetime]::TryParseExact($AsOf, 'yyyy-MM-dd', $inv, 'None', [ref]$asOfDate)) { Stop-Input '-AsOf must be a date written as yyyy-MM-dd.' }
}
else { $asOfDate = [datetime]::Today }
$cut1 = $asOfDate.AddYears(-1); $cut3 = $asOfDate.AddYears(-3); $cut5 = $asOfDate.AddYears(-5)

# Target: accept a pasted browser address, encoded or not.
$tenant = ''
$target = $TargetPrefix.Trim()
if ($target -match '^(https?://[^/]+)(/.*)?$') {
    $tenant = $Matches[1] + '/'
    $target = if ($Matches.ContainsKey(2)) { $Matches[2] } else { '' }
    $target = $target -replace '[?].*$', ''
}
if ($target -match '%[0-9A-Fa-f]{2}') { $target = [Uri]::UnescapeDataString($target) }
$target = ($target.Replace('\', '/') -replace '(?i)/Forms/[^/]+\.aspx$', '').Trim('/')
if (-not $target) { Stop-Input '-TargetPrefix has no site or library in it.' }
if ($target -match '["*:<>?|]') { Stop-Input "-TargetPrefix contains a character SharePoint does not allow: $target" }
$targetEncoded = $tenant.Length
foreach ($seg in $target.Split('/')) { $targetEncoded += (Get-EncodedLength $seg) + 1 }   # +1 for the / after it
$targetDecoded = $target.Length + 1
$sync = 0
if ($SyncRoot) { $sync = $SyncRoot.TrimEnd('\').Length + 1 }

$sep = '\'
$tree = $null
$csvNotes = New-Object Collections.Generic.List[string]
$badRows = New-Object Collections.Generic.List[object]

if ($Path) {
    try { $root = Get-FullPath $Path } catch { Stop-Input "cannot use -Path: $($_.Exception.Message)" }
    if (-not $root.StartsWith('\\?\')) { $root = $root.Replace('/', '\') }
    $longRoot = ConvertTo-LongPath $root
    if (-not [IO.Directory]::Exists($longRoot)) { Stop-Input "folder not found, or no permission to see it: $root" }
    $longRoot = $longRoot.TrimEnd('\')
    $display = $root.TrimEnd('\')
    if ($longRoot.EndsWith(':')) { $longRoot += '\' }
}
else {
    if (-not $SourceRoot) { Stop-Input 'with -InputCsv also give -SourceRoot, the folder in the list that will become the library root.' }
    $csvPath = Get-FullPath $InputCsv
    if (-not [IO.File]::Exists($csvPath)) { Stop-Input "file not found: $csvPath" }
    if ($SourceRoot.StartsWith('/')) { $sep = '/' }   # list made on Linux or a NAS
    $root = $SourceRoot
    if ($root.Trim($sep) -ne '') { $root = $root.TrimEnd($sep) } else { $root = '' }
    $display = $root

    # UTF-8 (with or without BOM) and UTF-16 with BOM; otherwise the system code page.
    $enc = New-Object Text.UTF8Encoding $false, $true
    $reader = New-Object IO.StreamReader $csvPath, $enc, $true
    try { $buf = New-Object char[] 65536; while ($reader.Read($buf, 0, $buf.Length) -gt 0) { } }
    catch { $enc = [Text.Encoding]::Default; $csvNotes.Add("File list is not UTF-8; read as $($enc.WebName).") }
    finally { $reader.Dispose() }

    Add-Type -AssemblyName Microsoft.VisualBasic
    $reader = New-Object IO.StreamReader $csvPath, $enc, $true
    try {
        $head = $reader.ReadLine()
        if ($head -and $head.StartsWith('#TYPE')) { $head = $reader.ReadLine() }
        if (-not $head) { Stop-Input "the file list is empty: $csvPath" }
        $bare = [regex]::Replace($head, '"[^"]*"', '')
        $delim = ','; $best = 0
        foreach ($d in ',', ';', "`t") { $n = $bare.Split($d[0]).Count; if ($n -gt $best) { $best = $n; $delim = $d } }
        $h = New-Object Microsoft.VisualBasic.FileIO.TextFieldParser (New-Object IO.StringReader $head)
        $h.SetDelimiters($delim)
        $headers = $h.ReadFields()

        $alias = @{
            Path = 'fullname', 'path', 'filepath', 'fullpath', 'sourcepath'
            Size = 'length', 'size', 'sizebytes', 'filesize', 'bytes'
            Modified = 'lastwritetime', 'modified', 'datemodified', 'lastmodified'
            Type = 'type', 'itemtype', 'psiscontainer'
        }
        $col = @{ Path = -1; Size = -1; Modified = -1; Type = -1 }
        $norm = @($headers | ForEach-Object { ($_ -replace '[^\p{L}\p{Nd}]', '').ToLowerInvariant() })
        foreach ($key in $alias.Keys) {
            foreach ($a in $alias[$key]) { if ($col[$key] -lt 0) { $col[$key] = [Array]::IndexOf($norm, $a) } }
        }
        foreach ($pair in (@($MapColumn | Where-Object { $_ }) -join ',').Split([char[]]',', [StringSplitOptions]::RemoveEmptyEntries)) {
            $kv = $pair.Split([char[]]'=', 2)
            $key = $kv[0].Trim()
            if ($kv.Count -ne 2 -or -not $col.ContainsKey($key)) { Stop-Input "-MapColumn must look like 'Path=MyHeader'; names are Path, Size, Modified, Type. Got: $pair" }
            $i = [Array]::IndexOf($headers, $kv[1].Trim())
            if ($i -lt 0) { Stop-Input "-MapColumn: no column called '$($kv[1])'. Headers found: $($headers -join ' | ')" }
            $col[$key] = $i
        }
        $missing = @('Path', 'Size', 'Modified' | Where-Object { $col[$_] -lt 0 })
        if ($missing.Count) { Stop-Input "missing column: $($missing -join ', '). Headers found: $($headers -join ' | '). Use -MapColumn 'Path=MyHeader'." }

        # tree: folder (relative path) -> its items. Folders that appear only as part of
        # a file path are added, so their names are checked too.
        $tree = New-Object 'Collections.Generic.Dictionary[string,object]'
        $tree[''] = New-Object 'Collections.Generic.Dictionary[string,object]'
        $prefix = $root + $sep
        $iso = [string[]]('yyyy-MM-dd', 'yyyy-MM-dd HH:mm', 'yyyy-MM-dd HH:mm:ss', 'yyyy-MM-ddTHH:mm:ss', 'yyyy-MM-ddTHH:mm:ssK', 'o')
        $p = New-Object Microsoft.VisualBasic.FileIO.TextFieldParser $reader
        $p.SetDelimiters($delim); $p.TrimWhiteSpace = $false; $p.HasFieldsEnclosedInQuotes = $true
        $line = 1; $cultureDates = 0
        while (-not $p.EndOfData) {
            $line++
            try { $f = $p.ReadFields() } catch { $badRows.Add(@("list row $line", 'row is not valid CSV')); continue }
            if ($f.Count -le $col.Path) { $badRows.Add(@("list row $line", 'row has too few columns')); continue }
            $full = $f[$col.Path]
            if ($sep -eq '\' -and $full.StartsWith('\\?\') -and -not $root.StartsWith('\\?\')) { $full = $full.Substring(4) -replace '^UNC\\', '\\' }
            if ($full.TrimEnd($sep) -ceq $root) { continue }
            $cmp = if ($sep -eq '/') { [StringComparison]::Ordinal } else { [StringComparison]::OrdinalIgnoreCase }
            if (-not $full.StartsWith($prefix, $cmp)) { $badRows.Add(@($full, 'outside -SourceRoot')); continue }
            $rel = $full.Substring($prefix.Length).TrimEnd($sep)

            $sizeText = if ($f.Count -gt $col.Size) { $f[$col.Size].Trim() } else { '' }
            $type = if ($col.Type -ge 0 -and $f.Count -gt $col.Type) { $f[$col.Type].Trim() } else { $null }
            $isDir = if ($type) { $type -match '^(d|dir|directory|folder|container|true)$' } else { $sizeText -eq '' }
            $size = [long]0
            if (-not $isDir -and -not [long]::TryParse($sizeText, [Globalization.NumberStyles]::None, $inv, [ref]$size)) {
                $badRows.Add(@($full, "size is not a whole number of bytes: '$sizeText'"))
            }
            $when = $null
            $whenText = if ($f.Count -gt $col.Modified) { $f[$col.Modified].Trim() } else { '' }
            if ($whenText) {
                $dt = [datetime]::MinValue
                if ($DateFormat) { if ([datetime]::TryParseExact($whenText, $DateFormat, $inv, 'None', [ref]$dt)) { $when = $dt } }
                elseif ([datetime]::TryParseExact($whenText, $iso, $inv, 'None', [ref]$dt)) { $when = $dt }
                elseif ([datetime]::TryParse($whenText, [Globalization.CultureInfo]::CurrentCulture, 'None', [ref]$dt)) { $when = $dt; $cultureDates++ }
            }
            $parent = ''
            $parts = $rel.Split($sep[0])
            for ($i = 0; $i -lt $parts.Count; $i++) {
                $name = $parts[$i]
                if ($name -eq '') { continue }
                $last = $i -eq $parts.Count - 1
                $here = if ($parent) { $parent + $sep + $name } else { $name }
                $kids = $tree[$parent]
                if (-not $kids.ContainsKey($name)) {
                    $kids[$name] = @{ Name = $name; IsDir = (-not $last) -or $isDir; Length = $size; LastWriteTime = $when }
                }
                elseif (-not $last) { $kids[$name].IsDir = $true }
                if ($kids[$name].IsDir -and -not $tree.ContainsKey($here)) { $tree[$here] = New-Object 'Collections.Generic.Dictionary[string,object]' }
                $parent = $here
            }
        }
        if ($cultureDates) { $csvNotes.Add("$cultureDates dates were read in the format of this computer ($([Globalization.CultureInfo]::CurrentCulture.Name)). Use -DateFormat if the list came from another region.") }
    }
    finally { $reader.Dispose() }
}

# --- Output files ------------------------------------------------------------
$out = Get-FullPath $OutDir
if ($Path -and ($out.TrimEnd('\') + '\').StartsWith($display + '\', [StringComparison]::OrdinalIgnoreCase)) {
    Stop-Input '-OutDir is inside the scanned folder. This script does not write to the source; choose another folder.'
}
$issuesFile = [IO.Path]::Combine($out, 'issues.csv')
$foldersFile = [IO.Path]::Combine($out, 'folders.csv')
if (-not $Force -and ([IO.File]::Exists($issuesFile) -or [IO.File]::Exists($foldersFile))) {
    Stop-Input "results already exist in $out. Use another -OutDir, or -Force to replace them (folders.csv may hold owners' decisions)."
}
$bom = New-Object Text.UTF8Encoding $true   # Excel needs the BOM to read non-English names
try {
    [void][IO.Directory]::CreateDirectory($out)
    $script:issueWriter = New-Object IO.StreamWriter $issuesFile, $false, $bom
}
catch { Stop-Input "cannot write to ${out}: $($_.Exception.Message)" }
$script:issueWriter.WriteLine((@('Path', 'Rule', 'Severity', 'Meaning', 'Actual', 'Limit', 'Suggestion' | ForEach-Object { ConvertTo-Cell $_ }) -join $Delimiter))

# --- One pass over the tree --------------------------------------------------
$rootName = '(files directly in the source folder)'
$stats = New-Object 'Collections.Generic.Dictionary[string,object]'
$stats[$rootName] = New-Stat $rootName
$leftOut = New-Object Collections.Generic.List[string]
$reparse = [IO.FileAttributes]::ReparsePoint
$dirFlag = [IO.FileAttributes]::Directory
$itemCount = 0
$atRootRule = -not $TargetIsSubfolder
$clock = [Diagnostics.Stopwatch]::StartNew()
$showProgress = -not [Console]::IsOutputRedirected

try {
    foreach ($b in $badRows) { Add-Issue $b[0] 'NOTCHECKED' $b[1] 'Correct the list and run again' $stats[$rootName] }

    $stack = New-Object Collections.Stack
    $stack.Push(@('', 0))   # relative path, encoded length of it including a trailing /
    while ($stack.Count) {
        $rel, $encBase = $stack.Pop()
        $isTop = $rel -eq ''
        if ($isTop) { $stat = $stats[$rootName] }
        else {
            $cutAt = $rel.IndexOf($sep)
            $stat = $stats[$(if ($cutAt -lt 0) { $rel } else { $rel.Substring(0, $cutAt) })]
        }
        if ($tree) { $entries = $tree[$rel].Values }
        else {
            $dirPath = if ($isTop) { $longRoot } else { $longRoot.TrimEnd('\') + '\' + $rel }
            try { $entries = (New-Object IO.DirectoryInfo $dirPath).GetFileSystemInfos() }
            catch {
                $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }
                Add-Issue ($display + $sep + $rel) 'NOTCHECKED' $e.GetType().Name 'Run with an account that can read this folder' $stat
                continue
            }
        }
        $seen = New-Object 'Collections.Generic.Dictionary[string,string]' ([StringComparer]::OrdinalIgnoreCase)
        $sub = New-Object Collections.Generic.List[object]
        foreach ($e in $entries) {
            $name = $e.Name
            $isLink = $false
            if ($tree) { $isDir = $e.IsDir }
            else {
                $attr = $e.Attributes
                $isDir = ($attr -band $dirFlag) -ne 0
                # Deduplicated files also carry this flag but keep their real size; a link shows 0.
                if ($attr -band $reparse) { $isLink = $isDir -or $e.Length -eq 0 }
            }
            if ($isTop -and $isDir) {
                if ($name -eq '$RECYCLE.BIN' -or $name -eq 'System Volume Information') { $leftOut.Add($name); continue }
                $stats[$name] = New-Stat $name
                $stat = $stats[$name]
            }
            elseif ($isTop) { $stat = $stats[$rootName] }

            $itemCount++
            if ($showProgress -and $itemCount % 5000 -eq 0) { Write-Progress -Activity 'Checking' -Status "$itemCount items" }
            $itemRel = if ($isTop) { $name } else { $rel + $sep + $name }
            $item = $display + $sep + $itemRel

            $plain = $rxPlain.Match($name)
            $encName = if ($plain.Length -eq $name.Length) { $name.Length } else { Get-EncodedLength $name }
            $decoded = $targetDecoded + $itemRel.Length
            $encoded = $targetEncoded + $encBase + $encName
            if ($decoded -gt $stat.Longest) { $stat.Longest = $decoded }
            if ($encoded -gt $stat.LongestEncoded) { $stat.LongestEncoded = $encoded }
            if ($decoded -gt $MaxPath) { Add-Issue $item 'PATH' $decoded "Shorten names or move it up: $($decoded - $MaxPath) characters too many" $stat }
            elseif ($encoded -gt $MaxPath) { Add-Issue $item 'PATHENCODED' $encoded 'Shorten if you can; fewer spaces and accented letters help most' $stat }
            if ($sync) {
                $local = $sync + $itemRel.Length
                if ($local -gt $MaxSync) { Add-Issue $item 'SYNCPATH' $local 'Shorten names, or sync a subfolder instead of the whole library' $stat }
                elseif ($local -gt $MaxOffice -and -not $isDir) { Add-Issue $item 'OFFICEPATH' $local 'Shorten names, or open the file in the browser' $stat }
            }
            if ($name.Length -gt $MaxName) { Add-Issue $item 'NAME255' $name.Length 'Shorten the name' $stat }
            if ($rxSuspect.IsMatch($name)) { Test-ItemName $name $isDir ($isTop -and $atRootRule) $item $stat }
            if ($seen.ContainsKey($name)) { Add-Issue $item 'CASE' $name "Rename one of the two; the other is: $($seen[$name])" $stat }
            else { $seen[$name] = $name }

            if ($isDir) {
                $stat.Folders++
                if ($isLink) { Add-Issue $item 'LINK' 'folder link' 'Check the real folder separately' $stat }
                else { $sub.Add(@($itemRel, ($encBase + $encName + 1))) }
            }
            else {
                $size = $e.Length
                $stat.Files++
                $stat.Bytes += $size
                if ($isLink) { Add-Issue $item 'LINK' 'file link' 'Check the real file separately' $stat }
                if ($size -gt $MaxSize) { Add-Issue $item 'SIZE' ("{0} GB" -f ($size / 1GB).ToString('0.#', $inv)) 'Split it, or keep it on a file server' $stat }
                $when = $e.LastWriteTime
                if ($null -eq $when) { $stat.NoDate++ }
                elseif ($when -lt $cut1) {
                    $stat.Y1 += $size
                    if ($when -lt $cut3) { $stat.Y3 += $size }
                    if ($when -lt $cut5) { $stat.Y5 += $size }
                }
            }
        }
        for ($i = $sub.Count - 1; $i -ge 0; $i--) { $stack.Push($sub[$i]) }
    }
    if ($itemCount -gt $MaxItems) { Add-Issue $display 'ITEMS' $itemCount 'Split it over several libraries, or do not sync the whole library' $stats[$rootName] }
}
finally { $script:issueWriter.Dispose() }

# --- folders.csv -------------------------------------------------------------
$names = New-Object Collections.Generic.List[string]
foreach ($n in $stats.Keys) { if ($n -ne $rootName) { $names.Add($n) } }
$names.Sort([StringComparer]::OrdinalIgnoreCase)
$rs = $stats[$rootName]
if ($rs.Files -or $rs.Blocking -or $rs.Warning -or $rs.Skip -or $rs.NotChecked) { $names.Add($rootName) }
$cols = 'Folder', 'Files', 'Subfolders', 'MB', 'MB not modified 1 year', 'MB not modified 3 years', 'MB not modified 5 years', 'Files without date',
    'Longest path', 'Longest path encoded', 'Blocking', 'Warnings', 'Skip', 'Not checked', 'Decision (keep / archive / delete)', 'Decided by', 'Date'
$w = New-Object IO.StreamWriter $foldersFile, $false, $bom
try {
    $w.WriteLine((@($cols | ForEach-Object { ConvertTo-Cell $_ }) -join $Delimiter))
    foreach ($n in $names) {
        $st = $stats[$n]
        $sub = if ($n -eq $rootName) { 0 } else { $st.Folders - 1 }
        $w.WriteLine((@((ConvertTo-Cell $n), $st.Files, $sub, (ConvertTo-Mb $st.Bytes), (ConvertTo-Mb $st.Y1), (ConvertTo-Mb $st.Y3), (ConvertTo-Mb $st.Y5), $st.NoDate,
            $st.Longest, $st.LongestEncoded, $st.Blocking, $st.Warning, $st.Skip, $st.NotChecked, '""', '""', '""') -join $Delimiter))
    }
}
finally { $w.Dispose() }

# --- Summary -----------------------------------------------------------------
$sum = @{ Files = 0; Bytes = [double]0; Blocking = 0; Warning = 0; Skip = 0; NotChecked = 0 }
$blockedFolders = 0
foreach ($st in $stats.Values) {
    foreach ($k in @($sum.Keys)) { $sum[$k] += $st[$k] }
    if ($st.Blocking -and $st.Name -ne $rootName) { $blockedFolders++ }
}
$folderCount = $stats.Count - 1
$fmt = { param($n) ([double]$n).ToString('#,0', $inv) }
$gb = { param($n) ([double]$n / 1GB).ToString('#,0.0', $inv) }

if ($sum.NotChecked) { $verdict = 'SCAN INCOMPLETE'; $code = 2 }
elseif ($sum.Blocking) { $verdict = 'BLOCKING ISSUES'; $code = 1 }
else { $verdict = 'NO BLOCKING ISSUE'; $code = 0 }
"VERDICT: $verdict"
"         $blockedFolders of $folderCount top-level folders have blocking issues$(if ($stats[$rootName].Blocking) { '; so does the source folder itself' })"
''
"Source:    $display$(if ($tree) { ' (from file list)' })"
"Target:    $tenant$target"
"Checked:   $(& $fmt $itemCount) items, $(& $gb $sum.Bytes) GB in $folderCount top-level folders"
"Issues:    $(& $fmt $sum.Blocking) blocking, $(& $fmt $sum.Warning) warnings, $(& $fmt $sum.Skip) files to leave behind, $(& $fmt $sum.NotChecked) not checked"
if ($sum.NotChecked) { '           Part of the source was not checked. See NOTCHECKED in issues.csv.' }
if ($leftOut.Count) { "Left out:  $($leftOut -join ', ')" }
foreach ($n in $csvNotes) { "Note:      $n" }
''
if ($script:ruleCount.Count) {
    '{0,-12} {1,-11} {2,7}  {3}' -f 'Rule', 'Severity', 'Count', 'Meaning'
    foreach ($row in $RuleTable) {
        if ($script:ruleCount.ContainsKey($row[0])) { '{0,-12} {1,-11} {2,7}  {3}' -f $row[0], $row[1], (& $fmt $script:ruleCount[$row[0]]), $row[4] }
    }
    ''
}
'{0,-32} {1,8} {2,9} {3,9} {4,8} {5,9} {6,9}' -f 'Top-level folder', 'Files', 'GB', 'GB >3 yr', 'Longest', 'Blocking', 'Warnings'
$show = @($names | Sort-Object @{ Expression = { $stats[$_].Blocking }; Descending = $true }, @{ Expression = { $stats[$_].Bytes }; Descending = $true } | Select-Object -First 20)
foreach ($n in $show) {
    $st = $stats[$n]
    $short = if ($n -eq $rootName) { '(files in the source folder)' } elseif ($n.Length -gt 32) { $n.Substring(0, 29) + '...' } else { $n }
    '{0,-32} {1,8} {2,9} {3,9} {4,8} {5,9} {6,9}' -f $short, (& $fmt $st.Files), (& $gb $st.Bytes), (& $gb $st.Y3), $st.Longest, (& $fmt $st.Blocking), (& $fmt $st.Warning)
}
if ($names.Count -gt $show.Count) { "... and $($names.Count - $show.Count) more in folders.csv" }
''
"Written:   issues.csv, folders.csv in $OutDir"
"Rules:     read from Microsoft's pages on $Checked, not tested against a live tenant. -ListRules shows each source."
exit $code
