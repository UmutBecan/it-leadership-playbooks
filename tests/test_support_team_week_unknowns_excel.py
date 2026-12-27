"""Break one input of the shipped workbook at a time and read what Excel then shows.

    set EXCEL_TESTS=1
    python -m unittest tests.test_support_team_week_unknowns_excel
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "kits" / "support-team-week"


@unittest.skipUnless(os.environ.get("EXCEL_TESTS") == "1" and sys.platform == "win32", "set EXCEL_TESTS=1 to start Excel")
class OneBrokenInput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path[:0] = [str(KIT / "build")]
        global b, load_workbook
        import build_workbook as b
        from openpyxl import load_workbook

    def show(self, change):
        wb = load_workbook(b.TARGET)
        change(wb)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "changed.xlsx"
            wb.save(path)
            wb.close()
            return b.excel_values(path)  # stops on any formula error

    def put(self, sheet, **cells):
        def change(wb):
            for ref, v in cells.items():
                wb[sheet][ref] = v
        return self.show(change)

    def unknown(self, x, *refs, note=None):
        """No verdict, a warning beside it, and "Unknown" in each of the cells."""
        self.assertEqual(x["Result", "A4"], "CHECK INPUT")
        self.assertNotEqual(x["Result", "E4"], "Input checks: OK")
        if note:
            self.assertIn(note, x["Result", "E4"])
        for ref in refs:
            self.assertEqual(x[ref], "Unknown", ref)

    HOURS = (("People", "B15"), ("People", "I15"), ("Result", "D4"), ("Result", "B7"), ("Result", "B8"),
             ("Result", "B9"), ("Result", "B10"), ("Result", "B11"), ("Result", "B13"), ("Result", "B17"),
             ("Result", "B18"), ("Result", "B19"), ("Result", "B20"), ("Result", "E10"),
             *(("Options", c + r) for c in "BCD" for r in ("8", "10", "11", "13", "15", "16", "17")),
             *(("Result", c + r) for c in "EFGH" for r in "789"))

    def test_empty_people_figures(self):
        for col in "BCDEFG":
            with self.subTest(col):
                x = self.put("People", **{col + "5": None})
                self.unknown(x, ("People", "I5"), *self.HOURS, note="People")
                self.assertTrue(x["People", "L5"].startswith("Empty: "), x["People", "L5"])

    def test_text_in_a_figure(self):
        x = self.put("People", B5="40h")
        self.unknown(x, ("People", "I5"), *self.HOURS)
        self.assertEqual(x["People", "L5"], "Not a number: Contract hours")
        x = self.put("Demand", D5="25 min")
        self.unknown(x, ("Demand", "E5"), ("Demand", "B18"), ("Demand", "B22"), ("Result", "B12"), ("Result", "D4"))
        self.assertEqual(x["Demand", "F5"], "Not a number: Minutes each")

    def test_figures_out_of_range(self):
        self.unknown(self.put("People", C5=-8), *self.HOURS)
        self.unknown(self.put("People", D5=10), *self.HOURS)
        self.unknown(self.put("Demand", C5=-1), ("Result", "D4"))
        self.unknown(self.put("Demand", D7=0), ("Result", "D4"))

    def test_row_without_a_name(self):
        x = self.put("People", B9=40)
        self.unknown(x, ("People", "H9"), *self.HOURS)
        self.assertEqual(x["People", "L9"], "Name is missing")
        self.unknown(self.put("Demand", C9=5), ("Demand", "E9"), ("Result", "B12"), ("Result", "D4"))

    def test_name_written_twice(self):
        x = self.put("People", A9="technician a ", B9=40, C9=0, D9=0.1, E9=0, F9=0, G9=0)
        self.unknown(x, *self.HOURS)
        self.assertEqual((x["People", "L5"], x["People", "L9"]), ("Name is written twice",) * 2)
        x = self.put("Demand", A9="Incidents", B9="Queue", C9=1, D9=1)
        self.unknown(x, ("Result", "D4"))

    def test_empty_demand_figures(self):
        for ref in ("C5", "D5", "C7", "D7"):
            with self.subTest(ref):
                self.unknown(self.put("Demand", **{ref: None}), ("Demand", "E" + ref[1]), ("Demand", "B18"),
                             ("Result", "B12"), ("Result", "D4"), ("Result", "B17"), note="Demand")

    def test_empty_queue_count_keeps_the_known_hours(self):
        x = self.put("Demand", B23=None)
        self.unknown(x, ("Result", "B16"), ("Result", "B17"), ("Result", "B18"), ("Result", "B19"), ("Result", "B20"),
                     ("Result", "F7"), ("Result", "H9"), note="ickets waiting now")
        self.assertAlmostEqual(x["Result", "D4"], -15.5)

    def test_empty_external_hours_and_swing(self):
        x = self.put("Options", B4=None)
        self.unknown(x, ("Options", "D10"), ("Options", "D11"), ("Options", "D16"), note="xternal hours")
        self.assertAlmostEqual(x["Options", "B10"], -15.5)
        self.unknown(self.put("Assumptions", B4=None), ("Assumptions", "C7"), ("Assumptions", "G7"), ("Result", "E13"))

    def test_no_queue_row(self):
        x = self.put("Demand", B5="Scheduled", B6="Scheduled")
        self.unknown(x, ("Result", "D4"), note="Enter at least one queue row")

    def test_people_in_another_order_keep_their_marks(self):
        def swap(wb):
            ws = wb["People"]
            for c in "ABCDEFG":
                ws[c + "5"].value, ws[c + "8"].value = ws[c + "8"].value, ws[c + "5"].value
        x, old = self.show(swap), self.show(lambda wb: None)
        self.assertEqual(x["Result", "A4"], "DOES NOT FIT")
        for r in range(6, 12):
            for c in "MNOP":
                self.assertEqual(x["Coverage", f"{c}{r}"], old["Coverage", f"{c}{r}"])

    def test_renamed_person(self):
        x = self.put("People", A8="Technician X")
        self.unknown(x, note="Names do not match")
        self.assertEqual((x["Coverage", "F5"], x["People", "M8"]), ("No match", "No column"))
        self.assertIn("Names do not match", x["Coverage", "A3"])
        self.assertEqual(x["Coverage", "O6"], "Not known")      # only the renamed person has the mark
        self.assertEqual(x["Coverage", "O8"], "Covered")        # three others are known
        self.assertEqual(x["Coverage", "P7"], "")               # the only person is not claimed

    def test_new_person_and_marks_without_a_name(self):
        x = self.put("People", A9="Technician E", B9=40, C9=0, D9=0.1, E9=0, F9=0, G9=0)
        self.unknown(x, note="Names do not match")
        self.assertEqual(x["People", "M9"], "No column")
        x = self.put("Coverage", G6="x")
        self.unknown(x, note="Names do not match")
        self.assertEqual(x["Coverage", "G5"], "No name")
        x = self.put("Coverage", D4="Technician A")
        self.unknown(x, note="Names do not match")

    def test_coverage_rows(self):
        for cells, status in (({"B6": None}, "Choose Yes or No"), ({"C6": "yes"}, "Check marks"),
                              ({"A6": None}, "Task is missing"), ({"A7": "Restore files from backup"}, "Written twice")):
            with self.subTest(status):
                x = self.put("Coverage", **cells)
                self.unknown(x, note="Coverage")
                self.assertEqual(x["Coverage", "O6"], status)
        self.assertEqual(self.put("Coverage", B6=None)["Result", "D18"], "Restore files from backup")

    def test_unknown_leave_makes_coverage_unknown(self):
        x = self.put("People", C6=None)
        self.assertEqual((x["Coverage", "D5"], x["Coverage", "O7"]), ("Unknown", "Not known"))

    def test_no_critical_task(self):
        x = self.put("Coverage", **{f"B{r}": "No" for r in range(6, 12)})
        self.assertEqual((x["Result", "A4"], x["Result", "D18"]), ("DOES NOT FIT", "No critical task entered"))

    def test_too_many_project_hours_is_a_warning_with_a_result(self):
        x = self.put("People", E5=37)
        self.assertEqual(x["Result", "A4"], "DOES NOT FIT")
        self.assertIn("Project hours are more", x["Result", "E4"])


if __name__ == "__main__":
    unittest.main()
