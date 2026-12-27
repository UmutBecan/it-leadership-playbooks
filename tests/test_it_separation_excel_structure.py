"""Protection, inserted and deleted rows, rows outside the table, errors and text in number cells, in Excel.

Needs Windows with Excel, so it runs only on request:  set IT_SEPARATION_EXCEL=1
"""
import os
import random
import unittest
from datetime import date

import test_it_separation_excel_unknowns as base
from test_it_separation_excel import EXIT, REG, WHATIF, random_register, serial

README, CON, ACC, DAY1, CALC = "Read me", "Contracts and licences", "Access", "Day 1 readiness", "Calculation"
GET = [{"sheet": s, "range": r} for s, r in (
    (EXIT, "A4:A4"), (WHATIF, "A4:A4"), (EXIT, "A8:N9"), (REG, "A5:T40"), (EXIT, "A11:O40"), (WHATIF, "A10:K14"),
    (DAY1, "A5:I24"), (CON, "A4:J30"), (ACC, "A4:I30"), (WHATIF, "A16:L45"))]
PLAN, SLIP, NOTES, REGISTER, ROWS_, CHOICE, FIRST, CONTRACTS, ACCESS, AFTER = range(10)
D = lambda *a: serial(date(*a))
ON_TIME = {"sheet": WHATIF, "range": "C6:C6", "rows": [[0]]}


def cell(sheet, ref, value=None):
    return {"sheet": sheet, "range": f"{ref}:{ref}", "rows": [[value]]}


def printing(row):
    """The late service of the review, typed on a given row of the register."""
    return [ON_TIME, {"sheet": REG, "range": f"A{row}:B{row}", "rows": [["Printing", "Copy"]]},
            {"sheet": REG, "range": f"I{row}:J{row}", "rows": [[D(2028, 2, 17), 5]]},
            {"sheet": REG, "range": f"O{row}:S{row}", "rows": [[D(2027, 6, 30), 30, 9000, .25, 1]]}]


def do(action, sheet, area=""):
    return {"action": action, "sheet": sheet, "range": area}


def case(*sets, actions=(), sort=()):
    return {"fresh": True, "do": list(actions), "set": list(sets), "sort": list(sort), "get": GET}


@unittest.skipUnless(os.environ.get("IT_SEPARATION_EXCEL") == "1", "needs Excel; set IT_SEPARATION_EXCEL=1")
class Structure(unittest.TestCase):
    excel, agree = base.UnknownsInExcel.excel, base.UnknownsInExcel.agree

    def test_protection_refuses_rows_and_formulas(self):
        sheets = (README, REG, EXIT, WHATIF, DAY1, CON, ACC, "Decision log", CALC)
        actions = [do(a, s, "12:12") for s in sheets for a in ("insert", "delete")]
        actions += [do("type", s, r) for s, r in ((REG, "T6"), (EXIT, "G11"), (WHATIF, "C8"), (DAY1, "B6"),
                                                  (CON, "J7"), (ACC, "I7"), (CALC, "C7"), (REG, "A36"))]
        out = self.excel([case(ON_TIME, actions=actions)])[0]
        self.assertEqual(out[-1], [False] * len(actions))
        self.assertEqual((out[PLAN][0][0], out[SLIP][0][0]), ("ALL IN TIME", "ALL IN TIME"))

    def test_sorting_works_while_protected(self):
        out = self.excel([case(sort=[{"sheet": REG, "key": "A6:A35"},
                                     {"sheet": CON, "key": "F7:F26", "area": "A7:I26"},
                                     {"sheet": ACC, "key": "A7:A26", "area": "A7:H26"}])])[0]
        rows = [r for r in out[REGISTER][1:] if r[0]]
        self.assertEqual([r[0] for r in rows[:3]], ["ERP", "File service", "Identity"])
        self.assertEqual({r[19] for r in rows}, {"OK"})
        self.assertEqual(next(r for r in rows if r[0] == "ERP")[16], 12000)
        self.assertEqual(out[SLIP][0][0], "4 SERVICES LATE")
        self.assertEqual((out[CONTRACTS][3][0], out[CONTRACTS][3][9]), ("Office internet line", "Done"))
        self.assertEqual(out[ACCESS][3][0], "Migration engineer 1")
        self.assertEqual(out[ACCESS][3][8], "Past end date, remove")

    def test_inserted_and_outside_rows_never_disappear(self):
        for n, out in enumerate(self.excel([
            case(*printing(r), actions=[do("unprotect", REG), do("insert", REG, f"{r}:{r}")]) for r in (16, 25, 9, 6)])):
            with self.subTest(n):
                self.assertEqual(out[-1], [True, True])
                self.assertEqual([r[7] for r in out[ROWS_] if r[0] == "Printing"], [D(2028, 2, 22) - D(2027, 6, 30)])
                for block in (PLAN, SLIP):
                    self.assertEqual(out[block][0][0], "1 SERVICE LATE, 1 WITH UNKNOWNS")
                self.assertIn("1 row(s) need attention", out[NOTES][0][0])

    def test_rows_outside_the_table(self):
        full = {"sheet": REG, "range": "A16:A35", "rows": [[f"Extra {i}"] for i in range(20)]}
        stray = cell(REG, "R900", 5)
        out = self.excel([
            case(*printing(36), actions=[do("unprotect", REG)]), case(*printing(3000), actions=[do("unprotect", REG)]),
            case(ON_TIME, stray, actions=[do("unprotect", REG)]),
            case(ON_TIME, full, cell(REG, "A16", "Extra"), actions=[do("unprotect", REG), do("insert", REG, "16:16")]),
        ])
        for n, (got, words) in enumerate(zip(out, ("INCOMPLETE: 1 SERVICE NOT CALCULATED",) * 2 +
                                             ("INCOMPLETE: ENTRIES OUTSIDE THE TABLE",))):
            with self.subTest(n):
                self.assertEqual((got[PLAN][0][0], got[SLIP][0][0]), (words, words))
                self.assertIn("rows 6 to 35", got[NOTES][0][0])
                self.assertIn("Cannot compare", got[CHOICE][1][0])
        self.assertTrue(out[3][PLAN][0][0].startswith(("INCOMPLETE", "CHECK INPUT")))

    def test_deleted_rows(self):
        out = self.excel([
            case(ON_TIME, actions=[do("unprotect", REG), do("delete", REG, "35:35")]),   # an empty row
            case(ON_TIME, actions=[do("unprotect", REG), do("delete", REG, "4:4")]),     # above the heading
            case(ON_TIME, actions=[do("unprotect", EXIT), do("delete", EXIT, "14:14")]),
            case(ON_TIME, actions=[do("unprotect", CALC), do("delete", CALC, "10:10")]),
            case(ON_TIME, actions=[do("unprotect", REG), do("delete", REG, "9:9")]),     # ERP, others depend on it
            case(ON_TIME, actions=[do("unprotect", WHATIF), do("delete", WHATIF, "19:19")]),
            case(ON_TIME, actions=[do("unprotect", REG), do("insert", REG, "3:3")]),
        ])
        self.assertEqual((out[0][PLAN][0][0], out[0][SLIP][0][0]), ("ALL IN TIME", "ALL IN TIME"))
        for n in (1, 2, 3, 6):
            for block in (PLAN, SLIP):
                self.assertRegex(str(out[n][block][0][0]), "^CHECK INPUT", (n, block))
        self.assertRegex(out[5][SLIP][0][0], "^(CHECK INPUT|INCOMPLETE)")
        self.assertRegex(out[4][PLAN][0][0], "^INCOMPLETE")       # Invoice scanning waits for a name that is gone

    def test_moved_cells_and_error_values(self):
        out = self.excel([
            case(ON_TIME, actions=[do("cut", REG, "A9>A20")]),    # possible on a protected sheet
            case(ON_TIME, cell(REG, "I9", "=NA()")), case(ON_TIME, cell(REG, "A9", "=NA()")),
            case(ON_TIME, cell(REG, "Q9", "=1/0")), case(cell(WHATIF, "C6", "=NA()")),
            case(ON_TIME, cell(README, "B6", "=NA()")),
        ])
        for n, got in enumerate(out):
            with self.subTest(n):
                self.assertRegex(str(got[SLIP][0][0]), "^(CHECK INPUT|INCOMPLETE|SLIP NOT APPLIED)")
                if n != 4:
                    self.assertRegex(str(got[PLAN][0][0]), "^(CHECK INPUT|INCOMPLETE)")

    def test_text_and_impossible_values_in_number_cells(self):
        tries = [("I9", "June", "Ready date missing"), ("J9", "two weeks", "Validation days missing"),
                 ("J9", -30, "Value not allowed"), ("O9", "end of June", "Term is not a number or date"),
                 ("P9", "30 days", "Term is not a number or date"), ("Q9", "12k", "Term is not a number or date"),
                 ("Q9", -1, "Value not allowed"), ("R9", "25 pct", "Term is not a number or date"),
                 ("R9", 25, "Value not allowed"), ("S9", 0, "Value not allowed"), ("K9", "eight", "Criteria not a number"),
                 ("O9", 12, "Value not allowed"), ("P9", 1.5, "Value not allowed")]
        for (ref, value, check), got in zip(tries, self.excel([case(ON_TIME, cell(REG, ref, value)) for ref, value, _ in tries])):
            with self.subTest((ref, value)):
                self.assertEqual(got[REGISTER][4][19], check)
                self.assertRegex(got[PLAN][0][0], "UNKNOWNS$")
                self.assertRegex(got[SLIP][0][0], "UNKNOWNS$")

    def test_terms_left_out(self):
        slip = cell(WHATIF, "C6", 400)
        clear = lambda area, rows: {"sheet": REG, "range": area, "rows": [[None] * 5] * rows}
        none, erp, marked, contra, cost = self.excel([
            case(clear("O6:S35", 30), cell(REG, "B13", "Rebuild"), slip), case(clear("O9:S9", 1), ON_TIME),
            case(clear("O6:S35", 30), {"sheet": REG, "range": "O6:O15", "rows": [["none"]] * 10},
                 cell(REG, "B13", "Rebuild"), slip),
            case(cell(REG, "O9", "none"), ON_TIME), case(cell(REG, "Q9"))])
        for block in (PLAN, SLIP):
            self.assertEqual(none[block][0][0], "INCOMPLETE, 10 WITH UNKNOWNS")
            self.assertEqual(erp[block][0][0], "INCOMPLETE, 1 WITH UNKNOWNS")
            self.assertEqual(marked[block][0][0], "INCOMPLETE, NO END DATE TO COMPARE")
            self.assertEqual(contra[block][0][0], "INCOMPLETE, 1 WITH UNKNOWNS")
        self.assertEqual(erp[ROWS_][3][11], "No end date")
        self.assertEqual(contra[REGISTER][4][19], "'none' contradicts the row")
        self.assertEqual((cost[AFTER][3][0], cost[AFTER][3][7]), ("ERP", "Cost unknown"))

    def test_small_margin_notices_and_a_stale_plan(self):
        start, passed, stale, closed = self.excel([
            case(ON_TIME), case(cell(README, "B6", D(2027, 6, 15)), ON_TIME), case(cell(README, "B6", D(2027, 9, 1)), ON_TIME),
            case(cell(README, "B6", D(2027, 9, 1)), ON_TIME, {"sheet": REG, "range": "K6:N15", "rows": [[1, 1, None, "Yes"]] * 10})])
        self.assertEqual(start[NOTES][1][0], "Small-margin services: next notice date 2027-05-01, passed 0, unknown 0")
        self.assertEqual(start[CHOICE][4][0], start[NOTES][1][0])
        self.assertEqual(passed[NOTES][1][0], "Small-margin services: next notice date none open, passed 5, unknown 0")
        for block in (PLAN, SLIP):
            self.assertEqual(stale[block][0][0], "INCOMPLETE, 10 WITH UNKNOWNS")
            self.assertEqual(closed[block][0][0], "ALL IN TIME")
        self.assertEqual((stale[NOTES][0][13], stale[NOTES][1][13], stale[CHOICE][0][10]), (9, 10, 9))
        self.assertEqual(stale[ROWS_][0][14], "End passed, confirm exit")

    def test_day_one_and_the_lists(self):
        opened = lambda s, *more: [do("unprotect", s), *more]
        out = self.excel([
            case(cell(DAY1, "A12", "Printing"), actions=opened(DAY1, do("insert", DAY1, "12:12"))),
            case(cell(DAY1, "A23", "Printing"), actions=opened(DAY1)), case(cell(DAY1, "G11", "=NA()")),
            case(cell(CON, "A9", "New"), actions=opened(CON, do("insert", CON, "9:9"))),
            case(cell(CON, "B40", "New"), actions=opened(CON)), case(cell(CON, "F9", "=NA()")),
            case(cell(ACC, "A27", "Somebody"), actions=opened(ACC)), case(actions=[do("cut", ACC, "A8>A20")]),
        ])
        self.assertEqual([out[n][FIRST][1][1] for n in range(3)],
                         ["INCOMPLETE: 1 row(s) not calculated"] * 2 + ["CHECK INPUT: error value in the table"])
        self.assertEqual([out[n][CONTRACTS][0][0] for n in (3, 4, 5)],
                         ["INCOMPLETE: 1 row(s) not calculated"] * 2 + ["CHECK INPUT: error value in the table"])
        self.assertEqual(out[6][ACCESS][0][0], "INCOMPLETE: 1 row(s) not calculated")
        # A name dragged from row 8 to row 20: both rows say what is missing, neither breaks.
        self.assertEqual((out[7][ACCESS][4][8], out[7][ACCESS][16][8]), ("Name missing", "No end date"))

    def test_random_registers_with_none_as_end_date(self):
        rng, cases = random.Random(7), []
        while len(cases) < 15:
            services = random_register(rng)
            for s in services:
                s["decision"] = rng.choice(["copy", "rebuild", "keep in transition", "retire", ""])
                if rng.random() < .3:
                    s.update(end=None, no_service=True)
                    if rng.random() < .8:
                        s.update(notice=None, monthly=None, surcharge=None, min_months=None)
            dated = [s["name"] for s in services if s["ready"]]
            if dated:
                cases.append(dict(services=services, slip=(rng.choice(dated), rng.randint(0, 90)),
                                  keep=5000, as_of=date(2027, rng.randint(1, 12), 15)))
        for n, (c, got) in enumerate(zip(cases, self.excel([base.case(**c) for c in cases]))):
            with self.subTest(n):
                self.agree(got, **c)


if __name__ == "__main__":
    unittest.main()
