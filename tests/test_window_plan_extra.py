"""Order, T0 and duplicate-row cases for window_plan.py (companion to test_window_plan.py)."""
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kits" / "microsoft-365-weekend-migration" / "tools"))
import window_plan as w

HEADER = "Business unit,Max outage (hours),Tier (T0-T3),Wave\n"
T0_TEXT = "tier T0 needs a parallel run, not a cutover window."


class MatrixCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "matrix.csv"

    def tolerance(self, *lines):
        self.path.write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")
        return w.read_tolerance(self.path)

    def plan(self, tol, *units):
        rows = [{"id": f"user-{n:03d}", "unit": u, "mailbox_gb": 1.0, "items": 1, "drive_gb": 0.0}
                for n, u in enumerate(units, 1)]
        return w.build_plan(rows, tol, datetime(2026, 11, 20, 18), datetime(2026, 11, 23, 6),
                            10.0, 10.0, 1, 20.0, 30.0, 240.0, 60.0)  # rollback exposure 1.5 h

    def order(self, p):
        return [b["business_unit"] for b in p["batches"]]


class OrderTests(MatrixCase):
    def test_wave_first_then_tolerant_tier_first(self):
        tol = self.tolerance("Late,48,T3,2", "Strict,4,T1,1", "Middle,8,T2,1", "Easy,48,T3,1")
        p = self.plan(tol, "Late", "Strict", "Middle", "Easy")
        self.assertEqual(self.order(p), ["Easy", "Middle", "Strict", "Late"])
        self.assertEqual(p["batches"][0]["start"], "2026-11-20T18:00:00")
        self.assertEqual(p["batches"][-1]["end"], "2026-11-20T18:24:00")  # really scheduled last

    def test_incomplete_and_missing_units_stay_last(self):
        tol = self.tolerance("No tier,8,,1", "No wave,8,T3,", "Known,8,T1,9")
        p = self.plan(tol, "Absent", "No wave", "No tier", "Known")
        self.assertEqual(self.order(p), ["Known", "No tier", "No wave", "Absent"])


class ParallelRunTests(MatrixCase):
    def test_t0_with_blank_outage_is_at_risk(self):
        p = self.plan(self.tolerance("Control room,,T0,3"), "Control room")
        self.assertEqual(p["warnings"], ["Control room: " + T0_TEXT])
        self.assertEqual(p["verdict"], w.AT_RISK)

    def test_t0_unit_without_items_gives_no_warning(self):
        p = self.plan(self.tolerance("Control room,,T0,3", "HR,8,T2,1"), "HR")
        self.assertEqual((p["verdict"], p["warnings"]), (w.FITS, []))


class UnclearCellTests(MatrixCase):
    def test_blank_or_unreadable_tier_or_wave_is_at_risk(self):
        for cells in ("8,Tier 0,1", "8,T4,1", "8,,1", "8,T2,wave 1", "8,T2,1.0", "8,T2,²", "8,T2,"):
            with self.subTest(cells=cells):
                p = self.plan(self.tolerance("HR," + cells), "HR")
                self.assertEqual(p["verdict"], w.AT_RISK)
                self.assertIn("HR: a tier or wave in the matrix is blank or cannot be read", p["warnings"][0])

    def test_unreadable_tier_in_one_of_two_rows_still_warns(self):
        for lines in (("HR,8,Tier 0,1", "HR,8,T2,1"), ("HR,8,T2,1", "HR,8,Tier 0,1")):
            with self.subTest(lines=lines):
                self.assertEqual(self.plan(self.tolerance(*lines), "HR")["verdict"], w.AT_RISK)


class DuplicateRowTests(MatrixCase):
    STRICT, LOOSE = "Finance,1,T1,1", "Finance,48,T3,2"

    def test_strictest_values_win_in_both_row_orders(self):
        for lines in ((self.STRICT, self.LOOSE), (self.LOOSE, self.STRICT)):
            with self.subTest(lines=lines):
                tol = self.tolerance(*lines)
                self.assertEqual(tol["finance"],
                                 {"name": "Finance", "tier": 1, "wave": 2, "max_outage_h": 1.0})
                p = self.plan(tol, "Finance")
                self.assertEqual(p["verdict"], w.AT_RISK)
                self.assertTrue(any("maximum outage of 1 h" in x for x in p["warnings"]))

    def test_blank_values_do_not_replace_given_ones(self):
        for lines in (("Finance,,,", "Finance,0,T2,1"), ("Finance,0,T2,1", "Finance,,,")):
            with self.subTest(lines=lines):
                self.assertEqual(self.tolerance(*lines)["finance"],
                                 {"name": "Finance", "tier": 2, "wave": 1, "max_outage_h": 0.0})


if __name__ == "__main__":
    unittest.main()
