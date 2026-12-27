"""Change the inputs, let Excel recalculate and compare with week_plan.py.

Starts Excel, so it runs only when asked for, on Windows with Excel and openpyxl:

    set EXCEL_TESTS=1
    python -m unittest tests.test_support_team_week_excel
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "kits" / "support-team-week"
FIELDS = ("contract_hours", "leave_hours", "meeting_pct", "project_hours", "next_leave_hours", "next_project_hours")


@unittest.skipUnless(os.environ.get("EXCEL_TESTS") == "1" and sys.platform == "win32", "set EXCEL_TESTS=1 to start Excel")
class Recalculate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path[:0] = [str(KIT / "build"), str(KIT / "tools")]
        global b, w, load_workbook
        import build_workbook as b
        import week_plan as w
        from openpyxl import load_workbook

    def excel(self, people, demand, tasks, backlog, external):
        wb = load_workbook(b.TARGET)
        for name, area in (("People", "A5:G14"), ("Demand", "A5:D16"), ("Coverage", "A6:L20"), ("Coverage", "C4:L4")):
            for row in wb[name][area]:
                for c in row:
                    c.value = None
        for r, p in enumerate(people, 5):
            for col, v in zip("ABCDEFG", [p["person"]] + [p[f] / 100 if f == "meeting_pct" else p[f] for f in FIELDS]):
                wb["People"][f"{col}{r}"] = v
        for i, p in enumerate(people):
            wb["Coverage"].cell(4, 3 + i, p["person"])  # the marks belong to the name above them
        for r, d in enumerate(demand, 5):
            for col, v in zip("ABCD", (d["work_type"], d["kind"].capitalize(), d["number"], d["minutes"])):
                wb["Demand"][f"{col}{r}"] = v
        for r, t in enumerate(tasks, 6):
            wb["Coverage"][f"A{r}"], wb["Coverage"][f"B{r}"] = t["task"], "Yes" if t["critical"] else "No"
            for i, p in enumerate(people):
                if w.key(p["person"]) in t["can"]:
                    wb["Coverage"].cell(r, 3 + i, "x")
        wb["Demand"]["B23"], wb["Options"]["B4"] = backlog, external
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "changed.xlsx"
            wb.save(path)
            wb.close()
            return b.excel_values(path)  # stops on any formula error

    def compare(self, people, demand, tasks, backlog, external):
        people = [dict(zip(("person",) + FIELDS, p)) for p in people]
        demand = [dict(zip(("work_type", "kind", "number", "minutes"), d)) for d in demand]
        tasks = [{"task": t, "critical": c, "can": {w.key(x) for x in can}} for t, c, can in tasks]
        x = self.excel(people, demand, tasks, backlog, external)
        p = w.build_plan(people, demand, tasks, backlog, external)
        self.assertEqual(x["Result", "A4"], p["verdict"])
        self.assertAlmostEqual(x["Result", "B11"], p["hours"]["support"], 6)
        for ref, weeks in (("B19", p["weeks_to_clear"]), ("B20", p["weeks_to_clear_next"])):
            if not weeks:
                self.assertEqual(x["Result", ref], "Does not shrink" if weeks is None else "None waiting")
            else:
                self.assertAlmostEqual(x["Result", ref], weeks, 6)
        for col, o in zip("BCD", p["options"]):
            for row, k in ((10, "balance"), (11, "waiting"), (15, "next_balance"), (16, "next_waiting"),
                           (17, "scheduled_not_covered")):
                self.assertAlmostEqual(x["Options", f"{col}{row}"], o[k], 6, (col, row))
        for r, s in enumerate(p["sensitivity"], 7):
            self.assertEqual(x["Assumptions", f"A{r}"], s["assumption"])
            self.assertAlmostEqual(x["Assumptions", f"C{r}"], s["effect"], 6)
            self.assertEqual(x["Assumptions", f"G{r}"], "Yes, " + s["changes_answer"] if s["changes_answer"] else "No")
        for r, c in enumerate(p["coverage"], 6):
            self.assertEqual((x["Coverage", f"O{r}"], x["Coverage", f"P{r}"]), (c["status"], c["only_person"]))
        listed = [x["Result", f"D{r}"] for r in range(18, 23) if x["Result", f"E{r}"]]
        self.assertEqual(listed, [c["task"] for c in w.risks(p)][:5])
        return x, p

    def test_tight_week_with_part_leave(self):
        _, p = self.compare(
            [("A", 40, 8, 15, 5, 0, 0), ("B", 32, 6, 5, 0, 32, 0), ("C", 37.5, 0, 12, 3.5, 0, 7)],
            [("Incidents", "queue", 75, 27), ("Requests", "queue", 55, 33), ("Patching", "scheduled", 2, 210)],
            [("T1", True, ["A", "B"]), ("T2", True, ["A"]), ("T3", True, []), ("T4", False, ["C"]), ("T5", True, ["B", "C"])],
            12, 6)
        self.assertEqual(p["verdict"], "TIGHT")
        self.assertEqual([c["status"] for c in p["coverage"]],
                         ["Check days", "One person here", "Nobody trained", "One person here", "Covered"])

    def test_scheduled_work_larger_than_the_team(self):
        _, p = self.compare([("A", 40, 40, 10, 0, 0, 30), ("B", 40, 0, 10, 10, 0, 0)],
                            [("Tickets", "queue", 20, 30), ("Move", "scheduled", 1, 2400)],
                            [(f"T{i}", True, ["A"]) for i in range(7)], 0, 0)
        self.assertGreater(p["options"][0]["scheduled_not_covered"], 0)

    def test_full_sheets(self):
        self.compare([(f"P{i}", 40, i, 10, i, 0, 1) for i in range(10)],
                     [(f"W{i}", "queue" if i % 2 else "scheduled", 10 + i, 20) for i in range(12)],
                     [(f"T{i}", True, [f"P{j}" for j in range(i % 4)]) for i in range(15)], 100, 20)

    def test_cleared_inputs_give_no_errors(self):
        x = self.excel([], [], [], None, None)
        self.assertEqual(x["Result", "A4"], "ENTER YOUR FIGURES")

    def test_input_checks(self):
        row = dict(zip(("person",) + FIELDS, ("A", 40, 41, 10, 0, 0, 0)))
        d = {"work_type": "T", "kind": "queue", "number": 10, "minutes": 30}
        x = self.excel([row], [d], [], 0, 0)
        self.assertEqual(x["People", "L5"], "Leave is more than contract hours")
        self.assertNotEqual(x["Result", "E4"], "Input checks: OK")


if __name__ == "__main__":
    unittest.main()
