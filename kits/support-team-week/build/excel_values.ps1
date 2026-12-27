# Opens one workbook read-only in a hidden Excel of its own, recalculates it and writes every
# formula result to a JSON file. With -Pdf it also exports the sheets. The workbook is not changed.
param(
    [Parameter(Mandatory)][string]$Path,
    [Parameter(Mandatory)][string]$Json,
    [string]$Pdf
)
$ErrorActionPreference = 'Stop'
$excel = New-Object -ComObject Excel.Application
try {
    $excel.Visible = $false
    $excel.DisplayAlerts = $false
    $excel.AutomationSecurity = 3          # no macros
    $book = $excel.Workbooks.Open($Path, 0, $true)
    $excel.CalculateFullRebuild()
    $out = foreach ($sheet in $book.Worksheets) {
        $used = $sheet.UsedRange
        $formulas = $used.Formula
        $values = $used.Value2
        for ($r = 1; $r -le $used.Rows.Count; $r++) {
            for ($c = 1; $c -le $used.Columns.Count; $c++) {
                if (([string]$formulas[$r, $c]).StartsWith('=')) {
                    $v = $values[$r, $c]
                    [pscustomobject]@{
                        sheet = $sheet.Name
                        row   = $used.Row + $r - 1
                        col   = $used.Column + $c - 1
                        value = $v
                        error = ($v -is [int])   # Excel returns error values as integers, numbers as doubles
                    }
                }
            }
        }
    }
    $text = ConvertTo-Json -InputObject @($out) -Compress
    [IO.File]::WriteAllText($Json, $text, (New-Object Text.UTF8Encoding($false)))
    if ($Pdf) { $book.ExportAsFixedFormat(0, $Pdf) }
    $book.Close($false)
}
finally {
    $excel.Quit()
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($excel)
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
