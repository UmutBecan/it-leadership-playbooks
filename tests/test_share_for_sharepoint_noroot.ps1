# Tests for kits/microsoft-365-weekend-migration/tools/Test-ShareForSharePoint.ps1:
# a file list in which no row can be used, for example because -SourceRoot does not match it.
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests\test_share_for_sharepoint_noroot.ps1
# Builds its own files in a new folder under -WorkDir, removes only that folder. Exit 0 all passed,
# 1 otherwise. ASCII only, as in the first file.
param([string]$WorkDir = [IO.Path]::GetTempPath())
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath("$PSScriptRoot\..")
$tool = "$repo\kits\microsoft-365-weekend-migration\tools\Test-ShareForSharePoint.ps1"
$work = [IO.Path]::Combine([IO.Path]::GetFullPath($WorkDir), 'sp-noroot-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($work)
$script:pass = 0; $script:fail = 0; $script:n = 0

function Check([string]$What, $Expected, $Actual) {
    if ("$Expected" -ceq "$Actual") { $script:pass++ }
    else { $script:fail++; Write-Output "FAIL: $What`n  expected: $Expected`n  actual:   $Actual" }
}
function RunList([string[]]$Lines) {
    $script:n++
    $list = "$work\list$($script:n).csv"; $out = "$work\out$($script:n)"
    [IO.File]::WriteAllText($list, ($Lines -join "`r`n") + "`r`n", (New-Object Text.UTF8Encoding $false))
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $text = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $tool -InputCsv $list -SourceRoot '\\fs01\Projects' -TargetPrefix 'sites/P/Docs' -OutDir $out 2>&1 | ForEach-Object { "$_" }) -join "`n"
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    [pscustomobject]@{ Code = $code; Text = $text }
}
$empty = '*it is empty, or this account cannot see its content*'

try {
    $h = 'Path,Size,Modified,Type'
    $z = 'Z:\Projects\A\ok.txt,1,2026-01-01,file'
    $blank = ',1,2026-01-01,file'

    $r = RunList @($h, $z, 'Z:\Projects\B\ok.txt,1,2026-01-01,file')
    Check 'all rows outside: incomplete' 2 $r.Code
    Check 'all rows outside: not called empty' $false ($r.Text -like $empty)
    Check 'all rows outside: says why' $true ($r.Text -like '*nothing in the list could be checked: 2 rows could not be used, 2 of them outside -SourceRoot*')
    Check 'all rows outside: what to do' $true ($r.Text -like '*Check -SourceRoot against the paths in the list*')
    Check 'all rows outside: size is unknown, not zero' $true ($r.Text -like '*Checked:   0 items, size unknown, at least 0.0 GB, in 0 top-level folders*')

    $r = RunList @($h, $z, $blank)
    Check 'mixed: counts' $true ($r.Text -like '*2 rows could not be used, 1 of them outside -SourceRoot*')
    Check 'mixed: not called empty' $false ($r.Text -like $empty)

    $r = RunList @($h, $blank)
    Check 'one unusable row, none outside' $true ($r.Text -like '*nothing in the list could be checked: 1 row could not be used. See issues.csv*')
    Check 'none outside: -SourceRoot not blamed' $false ($r.Text -like '*Check -SourceRoot*')
    Check 'none outside: not called empty' $false ($r.Text -like $empty)

    $r = RunList @($h, '\\fs01\Projects\A\ok.txt,1,2026-01-01,file', $z)
    Check 'some rows used: no such line' '2 False' "$($r.Code) $($r.Text -like '*nothing in the list could be checked*')"
}
finally { [IO.Directory]::Delete('\\?\' + $work, $true) }
Write-Output "passed: $($script:pass), failed: $($script:fail)"
if ($script:fail) { exit 1 }
exit 0
