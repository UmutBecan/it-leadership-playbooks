# Runs Excel or Word hidden on files made by build_kit.py. Opens a private instance,
# read-only, and closes only that instance.
#   values : recalculates a workbook and writes every used cell to a TSV file
#   pdf    : prints a workbook or document to PDF
param([Parameter(Mandatory)][ValidateSet('values', 'pdf')][string]$Job,
      [Parameter(Mandatory)][string]$Source, [Parameter(Mandatory)][string]$Target)
$ErrorActionPreference = 'Stop'
$inv = [Globalization.CultureInfo]::InvariantCulture
if ($Source -like '*.docx') {
    $no = 0  # wdDoNotSaveChanges
    $word = New-Object -ComObject Word.Application
    try {
        $word.Visible = $false; $word.DisplayAlerts = 0
        $doc = $word.Documents.Open($Source, $false, $true, $false)
        $doc.ExportAsFixedFormat($Target, 17)
        "pages: " + $doc.ComputeStatistics(2)
        $doc.Close([ref]$no)
    } finally { $word.Quit([ref]$no); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word) }
    return
}
$excel = New-Object -ComObject Excel.Application
$system = $excel.UseSystemSeparators; $dec = $excel.DecimalSeparator; $tho = $excel.ThousandsSeparator
try {
    $excel.Visible = $false; $excel.DisplayAlerts = $false; $excel.AutomationSecurity = 3
    $excel.DecimalSeparator = '.'; $excel.ThousandsSeparator = ','; $excel.UseSystemSeparators = $false
    $book = $excel.Workbooks.Open($Source, 0, $true)
    $excel.CalculateFullRebuild()
    if ($Job -eq 'pdf') { $book.ExportAsFixedFormat(0, $Target) }
    else {
        $lines = New-Object Collections.Generic.List[string]
        foreach ($sheet in $book.Worksheets) {
            $used = $sheet.UsedRange; $v = $used.Value2
            for ($r = 1; $r -le $used.Rows.Count; $r++) {
                for ($c = 1; $c -le $used.Columns.Count; $c++) {
                    $x = $v[$r, $c]
                    if ($null -eq $x) { continue }
                    if ($x -is [string]) { $t = 's'; $s = $x -replace "[\t\r\n]", ' ' }
                    elseif ($x -is [bool]) { $t = 'b'; $s = [string][int]$x }
                    elseif ($x -is [int]) { $t = 'e'; $s = [string]$x }
                    else { $t = 'n'; $s = $x.ToString('R', $inv) }
                    $lines.Add(($sheet.Name, ($used.Row + $r - 1), ($used.Column + $c - 1), $t, $s) -join "`t")
                }
            }
        }
        [IO.File]::WriteAllLines($Target, $lines, (New-Object Text.UTF8Encoding $false))
    }
    $book.Close($false)
} finally {
    $excel.DecimalSeparator = $dec; $excel.ThousandsSeparator = $tho; $excel.UseSystemSeparators = $system
    $excel.Quit(); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($excel)
    [GC]::Collect(); [GC]::WaitForPendingFinalizers()
}
