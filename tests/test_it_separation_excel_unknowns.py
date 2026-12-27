"""Blank, unmatched and re-sorted input in the published workbook, calculated by Excel.

Needs Windows with Excel, so it runs only on request:  set IT_SEPARATION_EXCEL=1
"""
import csv
import json
import os
import random
import subprocess
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from test_it_separation_excel import EXIT, KIT, REG, ROWS, WHATIF, pad, random_register, serial, x

README = "Read me"
EXAMPLE = KIT / "example-service-register.csv"
GET = [{"sheet": EXIT, "range": "A11:N40"}, {"sheet": WHATIF, "range": "A16:L45"}, {"sheet": EXIT, "range": "A4:N7"},
       {"sheet": WHATIF, "range": "A4:K11"}, {"sheet": REG, "range": "A6:T35"},
       {"sheet": "Day 1 readiness", "range": "A5:I22"}, {"sheet": "Contracts and licences", "range": "A7:J13"},
       {"sheet": "Access", "range": "A7:I12"}]


def example(*changes):
    with open(EXAMPLE, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for name, column, value in changes:
        next(r for r in rows if r["service"] == name)[column] = value
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "r.csv"
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, rows[0])
            w.writeheader()
            w.writerows(rows)
        return x.read_register(p)


def case(services, slip=("Identity", 21), keep=9000, as_of=date(2027, 3, 22), sort=(), extra=()):
    """Every typed cell of the register, terms on the same row as the name."""
    label = {s["key"]: s["name"] for s in services}
    num = lambda v: None if v is None else float(v)
    deps = lambda s: ([label[d] for d in s["deps"]] + [None] * 3)[:3]
    return {"set": [
        {"sheet": README, "range": "B6:B7", "rows": [[serial(as_of)], [serial(date(2027, 4, 1))]]},
        {"sheet": REG, "range": "A6:B35", "rows": pad([[s["name"], s["decision"].capitalize() or None] for s in services], 2)},
        {"sheet": REG, "range": "C6:E35", "rows": pad([], 3)},  # texts of the example, or a row without a name
        {"sheet": REG, "range": "K6:N35", "rows": pad(             # would rightly be reported as such
            [[s.get("criteria"), s.get("criteria_met"), None, "Yes" if s.get("copy_removed") else None] for s in services], 4)},
        {"sheet": REG, "range": "F6:J35", "rows": pad([[*deps(s), serial(s["ready"]), s["validation"]] for s in services], 5)},
        {"sheet": REG, "range": "O6:S35", "rows": pad(
            [["none" if s.get("no_service") else serial(s["end"]), s["notice"], num(s["monthly"]), num(s["surcharge"] / 100) if s["surcharge"] is not None else None,
              s["min_months"]] for s in services], 5)},
        {"sheet": WHATIF, "range": "C5:C7", "rows": [[slip[0]], [slip[1]], [keep]]}, *extra],
        "sort": [{"sheet": REG, "key": k} for k in sort], "get": GET}


def same(cell, value):
    value = serial(value) if isinstance(value, date) else value
    if value is None:
        return cell in ("", None)
    return cell == value if isinstance(value, str) else not isinstance(cell, str) and abs((cell or 0) - float(value)) < .006


@unittest.skipUnless(os.environ.get("IT_SEPARATION_EXCEL") == "1", "needs Excel; set IT_SEPARATION_EXCEL=1")
class UnknownsInExcel(unittest.TestCase):
    def excel(self, cases):
        with tempfile.TemporaryDirectory() as tmp:
            source, answer = Path(tmp) / "cases.json", Path(tmp) / "out.json"
            source.write_text(json.dumps(cases), encoding="utf-8")
            subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(KIT / "build" / "recalculate.ps1"), "-InputFile",
                            str(KIT / "it-separation-workbook.xlsx"), "-CasesFile", str(source),
                            "-ResultFile", str(answer)], check=True, timeout=600)
            return json.loads(answer.read_text(encoding="utf-8"))

    def agree(self, got, services, slip=("Identity", 21), keep=9000, as_of=date(2027, 3, 22)):
        """Rows are found by service name, so the order in the workbook does not matter."""
        plan, after = x.calculate(services, as_of), x.calculate(services, as_of, slip)
        a, b = x.summarize(plan), x.summarize(after)
        for rows, results, columns in ((got[0], plan, (6, 13, 7, 8, 9, 10, 11, 12)),
                                       (got[1], after, (2, 3, 5, 6, 7, 8, 9, 10))):
            by = {r[0]: r for r in rows if r[0]}
            self.assertEqual(set(by), {r["service"] for r in results})
            for r in results:
                missing = {"monthly cost": "Cost unknown", "surcharge": "Surcharge missing",
                           "minimum extension": "Minimum missing"}.get(r["cost_missing"])
                months = "Minimum missing" if r["days_late"] and r["months_billed"] is None else r["months_billed"]
                want = [r["earliest_exit"] or "No date", r["margin_days"], r["days_late"], months,
                        missing or r["extension_cost"], r["ask_by"], r["extension"],
                        r["date_set_by"] if r["waits"] else "Own date"]
                cells = [by[r["service"]][c] for c in columns]
                self.assertTrue(all(map(same, cells, want)), (r["service"], cells, want))
        self.assertEqual((got[2][0][0], got[3][0][0]), (x.verdict(a), x.verdict(b)),
                         (b["unknown"], [(r[0], r[19]) for r in got[4] if r[19] not in ("", None, "OK")]))
        top, nothing = got[3], "None" if not b["late"] else "Unknown"
        self.assertTrue(same(top[2][7], b["extension_cost"]))
        self.assertEqual("known part" in top[2][4], x.cost_is_partial(b))
        next_open = serial(b["next_ask_by"]) or ("All passed" if b["notice_passed"] else nothing)
        self.assertEqual([top[i][10] for i in range(1, 6)],
                         [next_open, len(b["notice_passed"]), len(b["notice_missing"]),
                          len(b["small_margin"]), len(b["unknown"])])
        choice = x.compare(a, b, Decimal(keep))["choice"]
        self.assertTrue(top[7][0].startswith("Cannot compare") if choice.startswith("Cannot") else top[7][0] == choice,
                        (top[7][0], choice))

    def test_review_findings(self):
        slip = ("Identity", 21)
        cases = [
            dict(services=example(), sort=["A6:A35"]),                                  # sorted by name
            dict(services=example(), sort=["O6:O35"]),                                  # sorted by end date
            dict(services=example(("Payroll", "transition_end", "")), slip=("Payroll", 90), sort=["A6:A35"]),
            dict(services=example(("ERP", "ready_date", "2027-06-20"), ("ERP", "validation_days", "")), slip=("Phones", 1)),
            dict(services=example(), keep=100000, as_of=date(2027, 6, 15)),
            dict(services=example(("ERP", "notice_days", "")), keep=100000),
            dict(services=example(("ERP", "depends_on", "Identity;Reporting archive"),
                                  ("Reporting archive", "ready_date", "2027-12-31"))),
            dict(services=example(("ERP", "surcharge_pct", ""), ("File service", "min_extension_months", ""))),
            dict(services=example(("ERP", "notice_days", "60")), as_of=date(2027, 5, 10)),
        ]
        out = self.excel([case(**c) for c in cases])
        for n, (c, got) in enumerate(zip(cases, out)):
            c.pop("sort", None)
            with self.subTest(n):
                self.agree(got, **c)
        checks = lambda n: {r[0]: r[19] for r in out[n][4] if r[0]}
        self.assertEqual([r[0] for r in out[0][4][:3]], ["ERP", "File service", "Identity"])  # it was sorted
        self.assertEqual(set(checks(0).values()) | set(checks(1).values()), {"OK"})
        self.assertEqual((out[0][3][1][7], out[0][3][2][7]), (4, 22500))
        self.assertEqual(checks(2)["Payroll"], "No end date")
        self.assertEqual(checks(3)["ERP"], "Validation days missing")
        self.assertEqual(checks(6)["ERP"], "Depends on a retired service")
        self.assertIn("a notice date has passed", out[4][3][7][0])

    def test_blank_dates_and_typing_errors(self):
        blank = lambda sheet, cell, value=None: {"sheet": sheet, "range": cell, "rows": [[value]]}
        s = example()
        out = self.excel([
            case(s, extra=[blank(README, "B6:B6")]), case(s, extra=[blank(README, "B7:B7")]),
            case(s, slip=("Identity", None)), case(s, slip=("Typo", 5)),
            case(s, extra=[blank(REG, "B7:B7", "Keep")]), case(s, extra=[blank(REG, "Q9:Q9", "12k")]),
            case(s, extra=[blank("Contracts and licences", "B7:B7", "Typo"), blank("Contracts and licences", "D8:D8"),
                           blank("Access", "A7:A7")]),
        ])
        no_as_of, no_day1, no_days, no_service, decision, term, lists = out
        self.assertEqual(no_as_of[2][3][5], "Missing")
        self.assertIn("4 WITH UNKNOWNS", no_as_of[3][0][0])
        self.assertEqual(no_as_of[1][0][9], "As-of date missing")
        self.assertIn("a notice date is unknown", no_as_of[3][7][0])
        self.assertEqual([r[9] for r in no_as_of[6]].count("As-of date missing"), 6)
        self.assertEqual(no_as_of[7][0][8], "As-of date missing")
        self.assertEqual({r[7] for r in no_day1[5][6:12]}, {"Not ready"})
        self.assertEqual(no_day1[5][6][8], "Day 1 date missing")
        self.assertEqual((no_days[3][0][0], no_days[3][7][0]),
                         ("SLIP NOT APPLIED: Days missing", "Enter the days the service slips"))
        self.assertEqual(no_service[3][0][0], "SLIP NOT APPLIED: Not in register")
        self.assertEqual((decision[4][1][19], decision[2][0][0]), ("Decision not recognised", "INCOMPLETE, 1 WITH UNKNOWNS"))
        self.assertEqual(term[4][3][19], "Term is not a number or date")
        self.assertEqual(term[1][3][7], "Cost unknown")
        self.assertEqual((lists[6][0][9], lists[6][1][9], lists[7][0][8]),
                         ("Service not in register", "Consent not checked", "Name missing"))

    def test_random_registers_with_holes(self):
        rng, cases = random.Random(41), []
        while len(cases) < 15:
            services = random_register(rng)
            for s in services:
                s["decision"] = rng.choice(["copy", "rebuild", "keep in transition", "retire", ""])
                for column in ("validation", "end", "notice", "monthly", "surcharge", "min_months"):
                    if rng.random() < rng.choice([0, .06]):
                        s[column] = None
                if rng.random() < .1:
                    s.update(end=None, notice=None, monthly=None, surcharge=None, min_months=None)
            dated = [s["name"] for s in services if s["ready"]]
            if dated:
                cases.append(dict(services=services, slip=(rng.choice(dated), rng.randint(0, 90)),
                                  keep=5000, as_of=date(2027, rng.randint(1, 12), 15)))
        out = self.excel([case(**c, sort=rng.choice([(), ["A6:A35"], ["I6:I35"]])) for c in cases])
        for n, (c, got) in enumerate(zip(cases, out)):
            with self.subTest(n):
                self.agree(got, **c)


if __name__ == "__main__":
    unittest.main()
