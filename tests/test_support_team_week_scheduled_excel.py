"""Scheduled work that is left undone must be visible on the Result page, not only on Options.

    set EXCEL_TESTS=1
    python -m unittest tests.test_support_team_week_scheduled_excel
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_support_team_week_excel as base

LINE = ("Result", "D11")
START = "Scheduled work not covered in the two weeks: "
# Support hours: 80 - 8 - 20 = 52 this week, 120 - 12 - 24 = 84 next week. Scheduled work: 100 in each week.
PEOPLE = [("A", 40, 40, 10, 0, 0, 0), ("B", 40, 0, 10, 20, 0, 12), ("C", 40, 0, 10, 0, 0, 12)]
TICKETS, PATCHING = ("Tickets", "queue", 80, 20), ("Patching", "scheduled", 100, 60)
TASKS = [("Restore", True, ["B", "C"])]


class ScheduledWorkOnTheResultPage(base.Recalculate):
    def test_line_with_the_three_figures(self):
        x, p = self.compare(PEOPLE, [TICKETS, PATCHING], TASKS, 30, 16)
        self.assertEqual([round(o["scheduled_not_covered"], 6) for o in p["options"]], [48 + 16, 28 + 36, 32 + 16])
        self.assertEqual((x["Result", "A4"], x["Result", "F7"]), ("DOES NOT FIT", 110))
        self.assertEqual(x[LINE], START + "accept backlog 64.0 h, move project work 64.0 h, external hours 48.0 h")

    def test_only_next_week_is_short(self):
        people = [("A", 40, 0, 0, 0, 40, 0), ("B", 40, 0, 0, 0, 0, 0)]
        x, _ = self.compare(people, [("Tickets", "queue", 2, 30), ("Patching", "scheduled", 50, 60)], [("T", True, ["A", "B"])], 0, 0)
        self.assertNotEqual(x["Result", "A4"], "DOES NOT FIT")
        self.assertEqual(x[LINE], START + "accept backlog 10.0 h, move project work 10.0 h, external hours 10.0 h")

    def test_no_line_when_scheduled_work_fits(self):
        x, _ = self.compare(PEOPLE, [TICKETS, ("Patching", "scheduled", 52, 60)], TASKS, 30, 16)
        self.assertEqual(x[LINE], "")

    def test_unknown_figures_are_not_shown_as_none(self):
        self.assertEqual(self.excel([], [], [], None, None)[LINE], START + "Unknown")
        people = [dict(zip(("person",) + base.FIELDS, p)) for p in PEOPLE]
        demand = [dict(zip(("work_type", "kind", "number", "minutes"), d)) for d in (TICKETS, PATCHING)]
        x = self.excel(people, demand, [], 30, None)
        self.assertEqual(x[LINE], START + "accept backlog 64.0 h, move project work 64.0 h, external hours Unknown")


# Use the helpers of the base class, but run its tests only in their own file.
for name in dir(base.Recalculate):
    if name.startswith("test_"):
        setattr(ScheduledWorkOnTheResultPage, name, None)


if __name__ == "__main__":
    unittest.main()
