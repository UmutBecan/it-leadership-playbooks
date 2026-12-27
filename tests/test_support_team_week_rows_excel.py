"""Insert, delete, move and sort rows in the shipped workbook, as a user does, and read the headline.

openpyxl does not shift references, so a hidden Excel of its own does the editing. It opens a
temporary copy for each case and saves nothing.

    set EXCEL_TESTS=1
    python -m unittest tests.test_support_team_week_rows_excel
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BOOK = Path(__file__).resolve().parent.parent / "kits" / "support-team-week" / "support-team-week.xlsx"

RUNNER = r"""
param([string]$Book, [string]$Cases, [string]$Out)
$ErrorActionPreference = 'Stop'
$list = [IO.File]::ReadAllText($Cases) | ConvertFrom-Json
$excel = New-Object -ComObject Excel.Application
$result = @{}
try {
    $excel.Visible = $false
    $excel.DisplayAlerts = $false
    $excel.AutomationSecurity = 3
    foreach ($case in $list) {
        $b = $excel.Workbooks.Open($Book, 0, $true)
        $people = $b.Worksheets.Item('People'); $demand = $b.Worksheets.Item('Demand')
        $assume = $b.Worksheets.Item('Assumptions'); $options = $b.Worksheets.Item('Options')
        $coverage = $b.Worksheets.Item('Coverage'); $page = $b.Worksheets.Item('Result')
        $refused = ''
        if ($case.free) { foreach ($s in $b.Worksheets) { $s.Unprotect() } }
        try { & ([scriptblock]::Create($case.do)) | Out-Null } catch { $refused = $_.Exception.Message }
        $excel.CalculateFull()
        $cells = @{}
        foreach ($ref in $case.read) {
            $sheet, $address = $ref.Split('!')
            $cells[$ref] = $b.Worksheets.Item($sheet).Range($address).Value2
        }
        $errors = 0
        foreach ($v in $page.Range('A1:H29').Value2) { if ($v -is [int]) { $errors++ } }
        $result[$case.name] = @{ refused = $refused; cells = $cells; errors = $errors }
        $b.Close($false)
    }
    [IO.File]::WriteAllText($Out, (ConvertTo-Json $result -Depth 5), (New-Object Text.UTF8Encoding($false)))
}
finally {
    $excel.Quit()
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($excel)
    [GC]::Collect(); [GC]::WaitForPendingFinalizers()
}
"""
TIGHT = "$demand.Range('C6').Value2 = 35; "      # 1.2 hours spare
FITS = "$demand.Range('C6').Value2 = 10; "
ROW = "$demand.Range('A{0}').Value2 = 'Printer faults'; $demand.Range('B{0}').Value2 = 'Queue'; " \
      "$demand.Range('C{0}').Value2 = 100; $demand.Range('D{0}').Value2 = 60; "
PERSON = "$people.Range('A{0}').Value2 = 'Technician E'; $people.Range('B{0}').Value2 = 40; "
TASK = "$coverage.Range('A{0}').Value2 = 'Renew certificates'; $coverage.Range('B{0}').Value2 = 'Yes'; "


def insert(sheet, row):
    return f"${sheet}.Rows.Item({row}).Insert(); "


def delete(sheet, row):
    return f"${sheet}.Rows.Item({row}).Delete(); "


# After "Unprotect Sheet": each of these must take the verdict away.
BROKEN = {
    "delete an empty demand row at the end": TIGHT + delete("demand", 16),
    "delete an empty demand row": TIGHT + delete("demand", 10),
    "delete the first demand row": TIGHT + delete("demand", 5),
    "delete a used demand row": FITS + delete("demand", 7),
    "insert a demand row and fill it": FITS + insert("demand", 9) + ROW.format(9),
    "insert a demand row above the first": FITS + insert("demand", 5) + ROW.format(5),
    "insert an empty demand row": FITS + insert("demand", 7),
    "delete one demand row and insert another": FITS + delete("demand", 12) + insert("demand", 9) + ROW.format(9),
    "demand below the list": FITS + ROW.format(17),
    "demand below the totals": FITS + ROW.format(24),
    "demand far below": FITS + ROW.format(300),
    "only a name below the demand list": FITS + "$demand.Range('A17').Value2 = 'Printer faults'",
    "delete the demand check": FITS + delete("demand", 18),
    "clear an hours formula": FITS + "$demand.Range('E6').ClearContents()",
    "delete an empty people row": FITS + delete("people", 12),
    "insert a people row and fill it": FITS + insert("people", 7) + PERSON.format(7),
    "a person below the team line": FITS + PERSON.format(16),
    "a person far below": FITS + PERSON.format(40),
    "insert a task and fill it": FITS + insert("coverage", 8) + TASK.format(8),
    "a task below the list": FITS + TASK.format(21),
    "a task far below": FITS + TASK.format(60),
    "delete an empty task row": FITS + delete("coverage", 18),
    "insert a column of marks": FITS + "$coverage.Columns.Item(5).Insert(); $coverage.Range('E7').Value2 = 'x'",
    "delete a row of the assumption list": TIGHT + delete("assume", 7),
    "delete a row of the working table": TIGHT + delete("assume", 26),
    "clear the assumption answers": TIGHT + "$assume.Range('G7:G20').ClearContents()",
    "delete a result of the options": FITS + delete("options", 16),
    "delete the balance row of the options": FITS + delete("options", 10),
    "delete a line on the result page": FITS + delete("page", 10),
}
# These need no unprotecting: the cells are open for input.
OPEN = {
    "move a demand row by cut and paste": FITS + "$demand.Range('A6:D6').Cut($demand.Range('A9'))",
    "move the first demand row": FITS + "$demand.Range('A5:D5').Cut($demand.Range('A9'))",
    "move one figure": FITS + "$people.Range('B5').Cut($people.Range('B9'))",
    "move the queue count into the list": FITS + "$demand.Range('B23').Cut($demand.Range('C9'))",
    "an error value in a figure": FITS + "$demand.Range('C5').Formula = '=NA()'",
    "an error value in a name": FITS + "$people.Range('A6').Formula = '=NA()'",
    "an error value in a mark": FITS + "$coverage.Range('C6').Formula = '=NA()'",
    "an error value in the queue": FITS + "$demand.Range('B23').Formula = '=NA()'",
    "text in contract hours": FITS + "$people.Range('B5').Value2 = '40h'",
    "text in minutes": FITS + "$demand.Range('D5').Value2 = '25 min'",
    "text in the queue": FITS + "$demand.Range('B23').Value2 = 'many'",
    "text in external hours": FITS + "$options.Range('B4').Value2 = 'two days'",
    "text in the percentage": FITS + "$assume.Range('B4').Value2 = 'some'",
}
SORTS = {
    "sort people": FITS + "$people.Range('A5:G14').Sort($people.Range('A5'), 2, [Type]::Missing, [Type]::Missing, 1, [Type]::Missing, 1, 2)",
    "sort demand": FITS + "$demand.Range('A5:D16').Sort($demand.Range('C5'), 1, [Type]::Missing, [Type]::Missing, 1, [Type]::Missing, 1, 2)",
    "sort tasks": FITS + "$coverage.Range('A6:L20').Sort($coverage.Range('A6'), 2, [Type]::Missing, [Type]::Missing, 1, [Type]::Missing, 1, 2)",
}
REFUSED = {
    "insert": insert("demand", 9), "delete": delete("demand", 10), "insert person": insert("people", 7),
    "delete task": delete("coverage", 10), "column": "$coverage.Columns.Item(5).Insert()",
    "below the demand list": ROW.format(17), "below the people list": PERSON.format(16),
    "below the task list": TASK.format(21), "headline": "$page.Range('A4').Value2 = 'FITS'",
    "working table": "$assume.Range('B26').Value2 = 1", "formula": "$demand.Range('E5').Value2 = 1",
}
READ = ["Result!A4", "Result!D4", "Result!E4", "Result!B17", "People!A5", "Demand!A5", "Coverage!A6", "Result!D18", "Result!E18"]


@unittest.skipUnless(os.environ.get("EXCEL_TESTS") == "1" and sys.platform == "win32", "set EXCEL_TESTS=1 to start Excel")
class RowsInExcel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cases = [{"name": "as shipped", "do": "", "free": False}, {"name": "tight", "do": TIGHT, "free": False},
                 {"name": "fits", "do": FITS, "free": False}, {"name": "only unprotected", "do": FITS, "free": True}]
        cases += [{"name": n, "do": d, "free": True} for n, d in BROKEN.items()]
        cases += [{"name": n, "do": d, "free": False} for n, d in {**OPEN, **SORTS}.items()]
        cases += [{"name": "refused: " + n, "do": d, "free": False} for n, d in REFUSED.items()]
        for c in cases:
            c["read"] = READ
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            shutil.copy(BOOK, d / "book.xlsx")
            (d / "run.ps1").write_text(RUNNER, encoding="utf-8-sig")
            (d / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(d / "run.ps1"),
                            "-Book", str(d / "book.xlsx"), "-Cases", str(d / "cases.json"), "-Out", str(d / "out.json")], check=True)
            cls.out = json.loads((d / "out.json").read_text(encoding="utf-8"))

    def no_verdict(self, cases):
        for name in cases:
            with self.subTest(name):
                r = self.out[name]
                self.assertEqual(r["refused"], "")
                self.assertEqual(r["cells"]["Result!A4"], "CHECK INPUT", r["cells"])
                self.assertNotEqual(r["cells"]["Result!E4"], "Input checks: OK")
                self.assertIsInstance(r["cells"]["Result!E4"], str)
                self.assertEqual(r["errors"], 0, "error values on the Result page")

    def test_the_starting_points(self):
        for name, verdict in (("as shipped", "DOES NOT FIT"), ("tight", "TIGHT"), ("fits", "FITS"), ("only unprotected", "FITS")):
            c = self.out[name]["cells"]
            self.assertEqual((c["Result!A4"], c["Result!E4"]), (verdict, "Input checks: OK"), name)

    def test_changed_rows_take_the_verdict_away(self):
        self.no_verdict(BROKEN)

    def test_moved_cells_errors_and_text(self):
        self.no_verdict(OPEN)

    def test_sorting_whole_lists_keeps_the_answer(self):
        want = self.out["fits"]["cells"]
        for name, first in (("sort people", "People!A5"), ("sort demand", "Demand!A5"), ("sort tasks", "Coverage!A6")):
            with self.subTest(name):
                r = self.out[name]
                self.assertEqual(r["refused"], "")
                self.assertNotEqual(r["cells"][first], want[first], "nothing was sorted")
                for ref in ("Result!A4", "Result!E4"):
                    self.assertEqual(r["cells"][ref], want[ref])
                for ref in ("Result!D4", "Result!B17"):
                    self.assertAlmostEqual(r["cells"][ref], want[ref], 6)

    def test_protection_refuses_rows_and_formula_cells(self):
        for name in REFUSED:
            with self.subTest(name):
                self.assertNotEqual(self.out["refused: " + name]["refused"], "")
                self.assertEqual(self.out["refused: " + name]["cells"]["Result!A4"], "DOES NOT FIT")

    def test_the_message_names_the_place(self):
        for name, words in (("insert a demand row and fill it", "Demand"), ("a person below the team line", "People"),
                            ("a task below the list", "Coverage"), ("delete an empty demand row", "Demand"),
                            ("demand below the list", "rows filled"), ("delete a row of the working table", "Assumptions")):
            self.assertIn(words, self.out[name]["cells"]["Result!E4"], name)


if __name__ == "__main__":
    unittest.main()
