# Types test inputs into a copy of the workbook in a private, hidden Excel, reads cells
# back after each case and restores the inputs. Saves nothing. Used by the tests.
#   Cases  : JSON list of {name, unlock, keep, set: [[sheet, cell, value or null]], get: [[sheet, cell]]}
#            keep = leave these inputs in place for the cases that follow
#            act  = [[action, sheet, range, key]] after 'set': insert, delete (rows), sort (by the
#                   key column), clear. With '!' in front, Excel must refuse the action.
#            then = more [[sheet, cell, value]] after 'act'. The file is opened again after 'act'.
#   Target : JSON object {name: [values]}; a formula error is returned as "#ERROR"
param([Parameter(Mandatory)][string]$Source, [Parameter(Mandatory)][string]$Cases,
      [Parameter(Mandatory)][string]$Target)
$ErrorActionPreference = 'Stop'
$list = [IO.File]::ReadAllText($Cases, [Text.Encoding]::UTF8) | ConvertFrom-Json
$out = [ordered]@{}
$m = [Type]::Missing
$excel = New-Object -ComObject Excel.Application
try {
    $excel.Visible = $false; $excel.DisplayAlerts = $false; $excel.AutomationSecurity = 3
    $book = $excel.Workbooks.Open($Source, 0, $true)
    $excel.Calculation = -4135  # manual: one calculation per case
    foreach ($case in $list) {
        if ($null -eq $book) {
            $book = $excel.Workbooks.Open($Source, 0, $true)
            $excel.Calculation = -4135
        }
        $old = New-Object Collections.Generic.List[object]
        $locked = New-Object Collections.Generic.List[object]
        try {
            if ($case.unlock) {
                foreach ($s in $book.Worksheets) { if ($s.ProtectContents) { $s.Unprotect(); $locked.Add($s) } }
            }
            foreach ($x in $case.set) {
                $cell = $book.Worksheets.Item($x[0]).Range($x[1])
                $old.Add(@($cell, $cell.Formula))
                if ($null -eq $x[2]) { $cell.Formula = '' }
                elseif ($x[2] -is [string]) { $cell.Value2 = [string]$x[2] }
                else { $cell.Value2 = [double]$x[2] }
            }
            foreach ($x in $case.act) {
                $area = $book.Worksheets.Item($x[1]).Range($x[2])
                $excel.Calculate()
                $refused = $false
                try {
                    switch ($x[0].TrimStart('!')) {
                        'insert' { [void]$area.EntireRow.Insert() }
                        'delete' { [void]$area.EntireRow.Delete() }
                        'clear' { [void]$area.ClearContents() }
                        'sort' { [void]$area.Sort($area.Worksheet.Range($x[3]), 2, $m, $m, 1, $m, 1, 2) }
                        default { throw "unknown action" }
                    }
                } catch { $refused = $true; $why = $_ }
                if ($refused -ne $x[0].StartsWith('!')) { throw "$($x -join ' '): refused = $refused. $why" }
            }
            foreach ($x in $case.then) {
                $cell = $book.Worksheets.Item($x[0]).Range($x[1])
                if ($x[2] -is [string]) { $cell.Value2 = [string]$x[2] } else { $cell.Value2 = [double]$x[2] }
            }
            $excel.Calculate()
            $got = foreach ($x in $case.get) {
                $v = $book.Worksheets.Item($x[0]).Range($x[1]).Value2
                if ($v -is [int]) { '#ERROR' } elseif ($null -eq $v) { '' } else { $v }
            }
            $out[$case.name] = @($got)
        } catch { throw "case '$($case.name)': $_" }
        if ($case.act) { $cell = $null; $area = $null; $old = $null; $book.Close($false); $book = $null; continue }
        if (-not $case.keep) { for ($i = $old.Count - 1; $i -ge 0; $i--) { $old[$i][0].Formula = $old[$i][1] } }
        foreach ($s in $locked) { $s.Protect() }
    }
    if ($null -ne $book) { $book.Close($false) }
    [IO.File]::WriteAllText($Target, (ConvertTo-Json $out -Depth 5), (New-Object Text.UTF8Encoding $false))
} finally {
    $excel.Quit(); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($excel)
    $cell = $null; $area = $null; $old = $null; $locked = $null; $s = $null; $book = $null; $excel = $null
    [GC]::Collect(); [GC]::WaitForPendingFinalizers()
}
