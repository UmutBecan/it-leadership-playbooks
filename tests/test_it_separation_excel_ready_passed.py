"""A ready date in the past with open exit criteria, calculated by Excel in the published workbook.

Needs Windows with Excel, so it runs only on request:  set IT_SEPARATION_EXCEL=1
"""
import os
import random
import unittest
from datetime import date

import test_it_separation_excel_unknowns as base
from test_it_separation_excel import EXIT, WHATIF, random_register

COUNTS = [{"sheet": EXIT, "range": "N6:N9"}, {"sheet": WHATIF, "range": "H10:K10"}, {"sheet": EXIT, "range": "A11:O40"}]


@unittest.skipUnless(os.environ.get("IT_SEPARATION_EXCEL") == "1", "needs Excel; set IT_SEPARATION_EXCEL=1")
class ReadyPassedInExcel(unittest.TestCase):
    excel, agree = base.UnknownsInExcel.excel, base.UnknownsInExcel.agree

    def check(self, cases):
        """The workbook and the script give the same verdicts, counts and rows, criteria included."""
        sent = []
        for c in cases:
            sent.append({**base.case(**c), "get": base.GET + COUNTS})
        out = self.excel(sent)
        for n, (c, got) in enumerate(zip(cases, out)):
            with self.subTest(n):
                self.agree(got, **c)
                plan = base.x.calculate(c["services"], c["as_of"])
                ended, ready = (sum(r[k] for r in plan) for k in ("end_passed", "ready_passed"))
                plan_counts, slip_counts, rows = got[-3:]
                self.assertEqual([r[0] for r in plan_counts[2:]], [ended, ready])
                self.assertEqual([slip_counts[0][3], slip_counts[0][0]], [ended, ready])
                for r, cells in zip(plan, rows):
                    self.assertEqual(cells[14] == "Ready passed, confirm date", r["ready_passed"] and not r["end_passed"])
        return out

    def test_example_after_its_ready_dates(self):
        out = self.check([dict(services=base.example(), slip=("Identity", 0), as_of=d)
                          for d in (date(2027, 6, 30), date(2027, 3, 27), date(2027, 3, 26))])
        self.assertEqual([[got[2][0][0], got[3][0][0]] for got in out],
                         [["INCOMPLETE, 10 WITH UNKNOWNS"] * 2, ["INCOMPLETE, 1 WITH UNKNOWNS"] * 2, ["ALL IN TIME"] * 2])

    def test_random_criteria(self):
        rng, cases = random.Random(19), []
        while len(cases) < 15:
            services = random_register(rng)
            for s in services:
                s.update(criteria=rng.choice([None, 0, 3]), criteria_met=rng.choice([None, 0, 2, 3]),
                         copy_removed=rng.random() < .5)
            dated = [s["name"] for s in services if s["ready"]]
            if dated:
                for s in services:
                    s["decision"] = ""
                cases.append(dict(services=services, slip=(rng.choice(dated), rng.randint(0, 90)),
                                  keep=5000, as_of=date(2027, rng.randint(1, 12), 15)))
        self.check(cases)


if __name__ == "__main__":
    unittest.main()
