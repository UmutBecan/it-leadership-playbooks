# Tests for kits/microsoft-365-weekend-migration/tools/Test-ShareForSharePoint.ps1:
# file lists with unusable rows, names that Windows does not allow, and a Turkish computer.
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests\test_share_for_sharepoint_lists.ps1
# Builds its own files in a new folder under -WorkDir, removes only that folder. Exit 0 all passed,
# 1 otherwise. ASCII only, as in the first file.
param([string]$WorkDir = [IO.Path]::GetTempPath())
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath("$PSScriptRoot\..")
$tool = "$repo\kits\microsoft-365-weekend-migration\tools\Test-ShareForSharePoint.ps1"
$work = [IO.Path]::Combine([IO.Path]::GetFullPath($WorkDir), 'sp-lists-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($work)
$script:pass = 0; $script:fail = 0; $script:n = 0

function Check([string]$What, $Expected, $Actual) {
    if ("$Expected" -ceq "$Actual") { $script:pass++ }
    else { $script:fail++; Write-Output "FAIL: $What`n  expected: $Expected`n  actual:   $Actual" }
}
function RunList([string[]]$Lines, [string]$Root = 'D:\s', [string]$Target = 'sites/P/Docs', [string]$Culture = 'en-US') {
    # A new process each time: Windows PowerShell keeps a compiled pattern with its first culture.
    $script:n++
    $list = "$work\list$($script:n).csv"; $out = "$work\out$($script:n)"
    [IO.File]::WriteAllText($list, ($Lines -join "`r`n") + "`r`n", (New-Object Text.UTF8Encoding $false))
    $command = "[Threading.Thread]::CurrentThread.CurrentCulture = '$Culture'; " +
        "& '$($tool.Replace("'", "''"))' -InputCsv '$($list.Replace("'", "''"))' -SourceRoot '$Root' -TargetPrefix '$Target' -OutDir '$($out.Replace("'", "''"))'; exit `$LASTEXITCODE"
    $start = "$work\start$($script:n).ps1"
    [IO.File]::WriteAllText($start, $command, (New-Object Text.UTF8Encoding $true))
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $text = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $start 2>&1 | ForEach-Object { "$_" }) -join "`n"
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    $issues = @(); $folders = @{}
    if (Test-Path -LiteralPath "$out\folders.csv") {
        $issues = @(Import-Csv -LiteralPath "$out\issues.csv")
        foreach ($f in @(Import-Csv -LiteralPath "$out\folders.csv")) { $folders[$f.Folder] = $f }
    }
    [pscustomobject]@{ Code = $code; Text = $text; Issues = $issues; Folders = $folders }
}
function Row($f) { "$($f.Files) / $($f.MB) / $($f.Blocking) / $($f.'Fully checked')" }
function Rules($r) { (@($r.Issues | ForEach-Object { $_.Rule }) | Sort-Object) -join ' ' }

try {
    $h = 'Path,Size,Modified,Type'
    $a = 'D:\s\A\ok.txt,2097152,2026-01-01,file'
    $b = 'D:\s\B\ok.txt,1,2026-01-01,file'

    # --- 1. A row that cannot be used may belong to any folder, so no folder is fully checked -
    $unusable = [ordered]@{
        'not valid CSV'   = @($h, $a, '"D:\s\A\sub"x\CON",5000000000,2026-01-01,file', $b)
        'blank path'      = @($h, $a, ',5000000000,2026-01-01,file', $b)
        'too few columns' = @('Size,Modified,Type,Path', '2097152,2026-01-01,file,D:\s\A\ok.txt', '5000000000,2026-01-01', '1,2026-01-01,file,D:\s\B\ok.txt')
    }
    foreach ($k in $unusable.Keys) {
        $r = RunList $unusable[$k]
        Check "${k}: incomplete" '2 NOTCHECKED' "$($r.Code) $(Rules $r)"
        Check "${k}: row A" 'unknown (at least 1) / unknown (at least 2) / unknown / no' (Row $r.Folders['A'])
        Check "${k}: row B" 'unknown (at least 1) / unknown (at least 0) / unknown / no' (Row $r.Folders['B'])
        Check "${k}: headline" $true ($r.Text -like '*0 of 2 top-level folders have blocking issues, 2 not fully checked*')
        Check "${k}: screen" $true ($r.Text -match '(?m)^A +>=1 +>=0\.0 ')
    }
    $r = RunList @($h, $a, 'E:\other\x.txt,1,2026-01-01,file', $b)
    Check 'a row outside the source belongs to no folder: the others stay exact' '2 | 1 / 2 / 0 / yes | 1 / 0 / 0 / yes' "$($r.Code) | $(Row $r.Folders['A']) | $(Row $r.Folders['B'])"
    $r = RunList @($h, $a, $b)
    Check 'a list without unusable rows stays exact' '0 | 1 / 2 / 0 / yes | 1 / 0 / 0 / yes' "$($r.Code) | $(Row $r.Folders['A']) | $(Row $r.Folders['B'])"

    # --- 2. Names from Linux or a NAS that Windows does not allow ------------------------------
    $q = [string][char]34
    foreach ($c in '|', '<', '>', '*', '?', ':', '\') {
        $r = RunList @($h, "/srv/x/A/a${c}b.aspx,1,2026-01-01,file") '/srv/x'
        Check "script file with $c in its name" "1 CHARACTER SCRIPT .aspx yes" "$($r.Code) $(Rules $r) $(@($r.Issues | Where-Object Rule -eq 'SCRIPT')[0].Actual) $($r.Folders['A'].'Fully checked')"
    }
    $r = RunList @($h, "$q/srv/x/A/a$q${q}b.aspx$q,1,2026-01-01,file") '/srv/x'
    Check 'script file with a quote in its name' '1 CHARACTER SCRIPT' "$($r.Code) $(Rules $r)"
    $noType = 'Path,Size,Modified'
    $r = RunList @($noType, '/srv/x/A/a<b,,', '/srv/x/A/c.txt,1,2026-01-01') '/srv/x'
    Check 'blank row without an extension is still an empty folder' '1 CHARACTER 1 1' "$($r.Code) $(Rules $r) $($r.Folders['A'].Files) $($r.Folders['A'].Subfolders)"
    $r = RunList @($noType, '/srv/x/A/a<b.txt,,', '/srv/x/A/c.txt,1,2026-01-01') '/srv/x'
    Check 'blank row with an extension is still a file without a size' '2 CHARACTER NOTCHECKED 1' "$($r.Code) $(Rules $r) $($r.Folders['A'].'Files without size')"
    $r = RunList @($noType, '/srv/x/A/a.,,', '/srv/x/A/c.txt,1,2026-01-01') '/srv/x'
    Check 'a last period is not an extension' '0 FOLDERDOT 1' "$($r.Code) $(Rules $r) $($r.Folders['A'].Subfolders)"

    # --- 3. Same result on a Turkish computer, where I and i are different letters -------------
    $lib = 'https://c.sharepoint.com/sites/P/Shared%20Documents'
    $one = @($h, 'D:\s\Forms\a.txt,1,2026-01-01,file')
    foreach ($culture in 'en-US', 'tr-TR') {
        foreach ($key in 'id', 'ID', 'Id', 'ROOTFOLDER') {
            $r = RunList $one 'D:\s' "$lib/Forms/AllItems.aspx?viewid=1&$key=%2Fsites%2FP%2FShared%20Documents%2FA%26B" $culture
            Check "$culture, ${key}= keeps the folder" '0 True' "$($r.Code) $($r.Text -like '*Target:    https://c.sharepoint.com/sites/P/Shared Documents/A&B*')"
        }
        $r = RunList $one 'D:\s' "$lib/Forms/AllItems.aspx#INPLVIEWHASH1=x" $culture
        Check "$culture, hidden folder in the address stops the script" '3 True' "$($r.Code) $(($r.Text -replace '\s+', '') -like '*thisviewhidesthefolder*')"
        $r = RunList $one 'D:\s' 'https://c-my.sharepoint.com/PERSONAL/U_I/_layouts/15/onedrive.aspx?id=%2Fpersonal%2Fu_i%2FDocuments' $culture
        Check "$culture, OneDrive library: root rule stays on" '1 FORMS' "$($r.Code) $(Rules $r)"
        $r = RunList @($h, 'D:\s\A,,2026-01-01,DIR', 'D:\s\A\b.txt,1,2026-01-01,FILE', 'D:\s\A\c.txt,,2026-01-01,FILE', 'D:\s\B,,2026-01-01,DIRECTORY') 'D:\s' 'sites/P/Docs' $culture
        Check "$culture, types in capitals" '2 NOTCHECKED size is blank yes' "$($r.Code) $(Rules $r) $(@($r.Issues)[0].Actual) $($r.Folders['B'].'Fully checked')"
    }
}
finally { [IO.Directory]::Delete('\\?\' + $work, $true) }
Write-Output "passed: $($script:pass), failed: $($script:fail)"
if ($script:fail) { exit 1 }
exit 0
