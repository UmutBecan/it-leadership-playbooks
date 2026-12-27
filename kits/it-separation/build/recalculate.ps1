# Opens one workbook in a hidden Excel, calculates it, and optionally saves a copy,
# exports sheets to PDF, or returns values for a list of test cases. ASCII only (PowerShell 5.1).
param(
    [Parameter(Mandatory)][string]$InputFile,
    [string]$SaveAs,
    [string]$PdfFolder,
    [string]$CasesFile,
    [string]$ResultFile
)
$ErrorActionPreference = 'Stop'
$excel = New-Object -ComObject Excel.Application   # always a new instance; only this one is closed
$book = $null
try {
    $excel.Visible = $false
    $excel.DisplayAlerts = $false
    $excel.AutomationSecurity = 3                  # never run macros
    $book = $excel.Workbooks.Open($InputFile, 0, $false)
    $excel.CalculateFullRebuild()

    if ($SaveAs) { $book.SaveAs($SaveAs, 51) }

    if ($PdfFolder) {
        $i = 0
        foreach ($sheet in $book.Worksheets) {
            $i++
            $sheet.ExportAsFixedFormat(0, (Join-Path $PdfFolder ('{0:d2}.pdf' -f $i)))
        }
    }

    if ($CasesFile) {
        # Each case: do = [{action, sheet, range}], set = [{sheet, range, rows}], sort = [{sheet, key, area}],
        # get = [{sheet, range}]. sort uses the filter arrows, or sorts `area` if given. fresh = open the file again first.
        # After `do`, the last result of the case says for each action whether Excel allowed it.
        $cases = Get-Content -Raw -Encoding UTF8 $CasesFile | ConvertFrom-Json
        $results = New-Object System.Collections.ArrayList
        foreach ($case in $cases) {
            if ($case.fresh) {
                $book.Close($false)
                $book = $excel.Workbooks.Open($InputFile, 0, $false)
            }
            $allowed = New-Object System.Collections.ArrayList
            foreach ($d in $case.do) {
                $sheet = $book.Worksheets.Item($d.sheet)
                try {
                    if ($d.action -eq 'unprotect') { $sheet.Unprotect() }
                    elseif ($d.action -eq 'insert') { [void]$sheet.Range($d.range).EntireRow.Insert() }
                    elseif ($d.action -eq 'delete') { [void]$sheet.Range($d.range).EntireRow.Delete() }
                    elseif ($d.action -eq 'type') { $sheet.Range($d.range).Value2 = 'typed' }
                    elseif ($d.action -eq 'cut') {
                        $from, $to = $d.range -split '>'
                        [void]$sheet.Range($from).Cut($sheet.Range($to))
                    }
                    else { throw "unknown action" }
                    [void]$allowed.Add($true)
                }
                catch { [void]$allowed.Add($false) }
            }
            foreach ($s in $case.set) {
                $range = $book.Worksheets.Item($s.sheet).Range($s.range)
                $data = New-Object 'object[,]' $range.Rows.Count, $range.Columns.Count
                for ($r = 0; $r -lt $range.Rows.Count; $r++) {
                    for ($c = 0; $c -lt $range.Columns.Count; $c++) {
                        $v = $s.rows[$r][$c]
                        if ($null -eq $v -or $v -is [string]) { $data[$r, $c] = $v }
                        else { $data[$r, $c] = [double]$v }
                    }
                }
                $range.Value2 = $data
            }
            foreach ($o in $case.sort) {
                $sheet = $book.Worksheets.Item($o.sheet)
                $sort = if ($o.area) { $sheet.Sort } else { $sheet.AutoFilter.Sort }
                $sort.SortFields.Clear()
                [void]$sort.SortFields.Add($sheet.Range($o.key), 0, 1)
                if ($o.area) { $sort.SetRange($sheet.Range($o.area)); $sort.Header = 2 } else { $sort.Header = 1 }
                $sort.Apply()
            }
            $excel.Calculate()
            $out = New-Object System.Collections.ArrayList
            foreach ($g in $case.get) {
                $range = $book.Worksheets.Item($g.sheet).Range($g.range)
                $values = $range.Value2                  # one call for the whole block; a single cell is no array
                $rows = New-Object System.Collections.ArrayList
                $height, $width = $range.Rows.Count, $range.Columns.Count
                for ($r = 1; $r -le $height; $r++) {
                    $line = New-Object System.Collections.ArrayList
                    for ($c = 1; $c -le $width; $c++) {
                        if ($values -is [array]) { [void]$line.Add($values.GetValue($r, $c)) } else { [void]$line.Add($values) }
                    }
                    [void]$rows.Add($line)
                }
                [void]$out.Add($rows)
            }
            if ($case.do) { [void]$out.Add($allowed) }
            [void]$results.Add($out)
        }
        $json = ConvertTo-Json -InputObject $results -Depth 8 -Compress
        [IO.File]::WriteAllText($ResultFile, $json, (New-Object Text.UTF8Encoding $false))
    }
}
finally {
    if ($book) { $book.Close($false) }
    $excel.Quit()
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($excel)
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
