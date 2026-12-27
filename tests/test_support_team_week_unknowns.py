"""An empty or unmatched input is unknown: never zero, and never a week that fits.

Standard library only. The Excel side is in test_support_team_week_unknowns_excel.py.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_support_team_week as base
from test_support_team_week import DEMAND, KIT, PEOPLE, SKILLS, run, run_text


class ClearingTheQueue(unittest.TestCase):
    """The queue next week starts with is the one left after this week, as in the options table."""

    def test_next_week_starts_from_the_end_of_this_week(self):
        p = json.loads(run(KIT / "sample", "--backlog", "45", "--json")[1])
        self.assertAlmostEqual(p["weeks_to_clear_next"], 75 / (20.5 * 60 / 31))
        # One week at that speed must give the figure in the options table.
        one_week = p["backlog_end"] / p["weeks_to_clear_next"]
        self.assertAlmostEqual(p["backlog_end"] - one_week, p["options"][0]["next_waiting"])

    def test_everybody_away(self):
        away = PEOPLE.replace("A,40,0", "A,40,40").replace("B,40,0", "B,40,40").replace("10,4,0,4", "10,0,0,4")
        p = json.loads(run_text("--backlog", "10", "--json", people=away)[1])
        self.assertAlmostEqual(p["backlog_end"], 70)
        self.assertAlmostEqual(p["weeks_to_clear_next"], 70 / (33 * 2))

    def test_line_is_printed_when_the_queue_starts_empty_and_grows(self):
        out = run_text("--backlog", "0", demand=DEMAND.replace("60,30", "140,30"))[1]
        self.assertIn("the 14 left, next week's hours", out)

    def test_nothing_waiting(self):
        out = run_text("--backlog", "3")[1]
        self.assertIn("next week's hours: none waiting", out)


class EmptyIsUnknown(unittest.TestCase):
    def refused(self, needle, **files):
        code, out, err = run_text("--backlog", "0", **files)
        self.assertEqual((code, out), (3, ""), err)
        self.assertIn(needle, err)

    def test_every_people_figure(self):
        head, a, b = PEOPLE.splitlines()
        for i, name in enumerate(head.split(",")[1:], 1):
            cells = a.split(",")
            cells[i] = ""
            with self.subTest(name):
                self.refused(f"{name} is empty", people="\n".join([head, ",".join(cells), b]))

    def test_demand(self):
        self.refused("number_per_week is empty", demand=DEMAND.replace("60,30", ",30"))
        self.refused("minutes_each is empty", demand=DEMAND.replace("60,30", "60,"))
        self.refused("minutes_each is empty", demand=DEMAND.replace("5,60", "5,"))
        self.refused("minutes_each must be more than 0", demand=DEMAND.replace("5,60", "5,0"))

    def test_critical_is_not_guessed(self):
        self.refused("critical is empty", skills="task,critical,A,B\nRestore,,,\n")

    def test_person_without_a_skills_column(self):
        self.refused("no column for: B", skills="task,critical,A\nRestore,yes,x\n")

    def test_backlog_not_given(self):
        code, out, _ = run_text()
        self.assertEqual(code, 0)
        self.assertIn("RESULT: FITS, 33.0 h spare; tickets waiting now: not given", out)
        self.assertIn("not given, at least 0 at the end of the week", out)
        self.assertNotIn("Clearing them", out)
        out = run_text(demand=DEMAND.replace("60,30", "140,30"))[1]
        self.assertRegex(out, r"Accept the backlog and tell users +-7\.0 +>=14 ")
        p = json.loads(run_text("--json")[1])
        self.assertIsNone(p["backlog"])
        self.assertTrue(p["waiting_is_a_minimum"])
        self.assertIsNone(p["weeks_to_clear_next"])
        self.assertIn(">=0", run_text("--markdown")[1])

    def test_no_queue_row_is_said_clearly(self):
        self.refused("at least one queue row", demand="work_type,kind,number_per_week,minutes_each\nChecks,scheduled,5,60\n")

    def test_no_critical_task(self):
        out = run_text(skills=SKILLS.replace("yes", "no"))[1]
        self.assertIn("No critical task entered", out)
        self.assertNotIn("two or more people here", out)


class SavedWorkbook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.Workbook.setUpClass.__func__(cls)

    def test_clearing_agrees_with_the_options_table(self):
        left, weeks = self.cells["Options", "B11"], self.cells["Result", "B20"]
        self.assertAlmostEqual(left - left / weeks, self.cells["Options", "B16"], 6)

    def test_coverage_names_are_typed_not_taken_by_position(self):
        self.assertEqual(self.cells["Coverage", "C4"], "Technician A")
        self.assertFalse([k for k in self.formulas if k[0] == "Coverage" and k[1][1:] == "4"])

    def test_labels_stay_true_after_the_figures_are_replaced(self):
        for i in range(1, len(self.sheets) + 1):
            xml = self.zip.read(f"xl/worksheets/sheet{i}.xml").decode()
            self.assertIn("Delivered with invented example figures", xml)


if __name__ == "__main__":
    unittest.main()
