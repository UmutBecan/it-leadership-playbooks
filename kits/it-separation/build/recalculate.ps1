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
        # Each case: set = [{sheet, range, rows}], get = [{sheet, range}]
        $cases = Get-Content -Raw -Encoding UTF8 $CasesFile | ConvertFrom-Json
        $results = New-Object System.Collections.ArrayList
        foreach ($case in $cases) {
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
            $excel.Calculate()
            $out = New-Object System.Collections.ArrayList
            foreach ($g in $case.get) {
                $range = $book.Worksheets.Item($g.sheet).Range($g.range)
                $rows = New-Object System.Collections.ArrayList
                for ($r = 1; $r -le $range.Rows.Count; $r++) {
                    $line = New-Object System.Collections.ArrayList
                    for ($c = 1; $c -le $range.Columns.Count; $c++) {
                        [void]$line.Add($range.Cells.Item($r, $c).Value2)
                    }
                    [void]$rows.Add($line)
                }
                [void]$out.Add($rows)
            }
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
