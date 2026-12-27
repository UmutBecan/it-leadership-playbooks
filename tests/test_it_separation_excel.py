"""Random registers, calculated by Excel in the published workbook and by exit_dates.py.

Needs Windows with Excel, so it runs only on request:  set IT_SEPARATION_EXCEL=1
"""
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "kits" / "it-separation"
sys.path.insert(0, str(KIT / "tools"))
import exit_dates as x

ROWS, AS_OF = 30, date(2027, 3, 22)
REG, EXIT, WHATIF = "Service register", "Transition and exit", "What-if slip"


def serial(d):
    return (d - date(1899, 12, 30)).days if d else None


def random_register(rng):
    """No loops: a service depends only on ones earlier in a hidden order, then rows are shuffled."""
    n = rng.randint(1, ROWS)
    depth, out = [], []
    for i in range(n):
        early = [j for j in range(i) if depth[j] < 9]
        deps = rng.sample(early, min(len(early), rng.randint(0, 3)))
        depth.append(max((depth[j] + 1 for j in deps), default=0))
        end = date(2027, 1, 1) + timedelta(days=rng.randint(0, 500))
        if rng.random() < .3:
            end = end.replace(day=1) - timedelta(days=1)
        out.append({
            "name": f"Service {i}", "key": f"service {i}", "line": 0, "deps": [f"service {j}" for j in deps],
            "ready": None if rng.random() < .03 else date(2027, 1, 1) + timedelta(days=rng.randint(0, 500)),
            "validation": rng.randint(0, 40), "end": None if rng.random() < .15 else end,
            "notice": None if rng.random() < .1 else rng.randint(0, 90),
            "monthly": None if rng.random() < .1 else Decimal(rng.randint(0, 2000000)) / 100,
            "surcharge": Decimal(rng.choice([0, 10, 25, 50])), "min_months": rng.choice([1, 1, 2, 3])})
    rng.shuffle(out)
    return out


def pad(rows, width):
    return rows + [[None] * width] * (ROWS - len(rows))


def sets(services, slip):
    label = {s["key"]: s["name"] for s in services}
    deps = [([label[d] for d in s["deps"]] + [None] * 3)[:3] for s in services]
    num = lambda v: None if v is None else float(v)
    return [
        {"sheet": REG, "range": "A6:A35", "rows": pad([[s["name"]] for s in services], 1)},
        {"sheet": REG, "range": "F6:J35", "rows": pad(
            [[*d, serial(s["ready"]), s["validation"]] for s, d in zip(services, deps)], 5)},
        {"sheet": REG, "range": "O6:S35", "rows": pad(
            [[serial(s["end"]), s["notice"], num(s["monthly"]), num(s["surcharge"] / 100), s["min_months"]]
             for s in services], 5)},
        {"sheet": WHATIF, "range": "C5:C7", "rows": [[slip[0]], [slip[1]], [5000]]},
    ]


GET = [{"sheet": EXIT, "range": "G11:M40"}, {"sheet": WHATIF, "range": "C16:K45"},
       {"sheet": WHATIF, "range": "H5:H9"}, {"sheet": WHATIF, "range": "A11:A11"},
       {"sheet": REG, "range": "T6:T35"}]


@unittest.skipUnless(os.environ.get("IT_SEPARATION_EXCEL") == "1", "needs Excel; set IT_SEPARATION_EXCEL=1")
class ExcelAgrees(unittest.TestCase):
    def excel(self, cases):
        with tempfile.TemporaryDirectory() as tmp:
            source, answer = Path(tmp) / "cases.json", Path(tmp) / "out.json"
            source.write_text(json.dumps(cases), encoding="utf-8")
            subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(KIT / "build" / "recalculate.ps1"), "-InputFile",
                            str(KIT / "it-separation-workbook.xlsx"), "-CasesFile", str(source),
                            "-ResultFile", str(answer)], check=True, timeout=600)
            return json.loads(answer.read_text(encoding="utf-8"))

    def check(self, got, r, columns, where):
        """columns: exit, late, months, cost, ask, status, set by"""
        want = [serial(r["earliest_exit"]) or "No date", r["days_late"], r["months_billed"],
                "Cost unknown" if r["days_late"] and r["extension_cost"] is None else r["extension_cost"],
                serial(r["ask_by"]), r["extension"], r["date_set_by"] if r["waits"] else "Own date"]
        for c, w in zip(columns, want):
            g = got[c]
            if w is None:
                self.assertIn(g, ("", None), where)
            elif isinstance(w, str):
                self.assertEqual(g, w, where)
            else:
                self.assertAlmostEqual(g, float(w), places=2, msg=str(where))

    def test_random_registers(self):
        rng = random.Random(20270322)
        work = []
        while len(work) < 40:
            services = random_register(rng)
            dated = [s["name"] for s in services if s["ready"]]
            if dated:
                work.append((services, (rng.choice(dated), rng.randint(0, 120))))
        answers = self.excel([{"set": sets(s, slip), "get": GET} for s, slip in work])
        self.assertEqual(len(answers), len(work))
        for n, ((services, slip), (plan, case, top, choice, _)) in enumerate(zip(work, answers)):
            a, b = x.calculate(services, AS_OF), x.calculate(services, AS_OF, slip)
            for i in range(len(services)):
                self.check(plan[i], a[i], (0, 1, 2, 3, 4, 5, 6), (n, "plan", services[i]))
                self.check(case[i], b[i], (0, 3, 4, 5, 6, 7, 8), (n, "slip", slip, services[i]))
            for i in range(len(services), ROWS):
                self.assertEqual(set(plan[i]) | set(case[i]), {""})
            sa, sb = x.summarize(a), x.summarize(b)
            self.assertEqual(top[0][0], len(sb["late"]))
            self.assertAlmostEqual(top[1][0], float(sb["extension_cost"]), places=2)
            self.assertEqual(top[3][0], serial(sb["first_ask_by"]) or ("Unknown" if sb["late"] else "None"))
            c = x.compare(sa, sb, Decimal(5000))["choice"]
            self.assertTrue(choice[0][0].startswith("Cannot compare") if c.startswith("Cannot")
                            else choice[0][0] == c, (n, c, choice))

    def test_loops_unknown_names_long_chains_and_an_empty_register(self):
        def s(name, *deps):
            return {"name": name, "key": name, "deps": list(deps), "ready": date(2027, 6, 1), "validation": 1,
                    "end": date(2027, 6, 30), "notice": 30, "monthly": Decimal(1), "surcharge": Decimal(0),
                    "min_months": 1}
        chain = lambda n: [s("s0")] + [s(f"s{i}", f"s{i - 1}") for i in range(1, n + 1)]
        loop = sets([s("a", "b"), s("b", "a"), s("c")], ("c", 1))
        unknown = sets([s("a"), s("b", "a")], ("a", 1))
        unknown[1]["rows"][1][0] = "typo"
        twice = sets([s("a"), s("b")], ("a", 1))
        twice[0]["rows"][1][0] = "a"
        empty = sets([], (None, None))
        cases = [loop, unknown, twice, sets(chain(9), ("s0", 1)), sets(chain(10), ("s0", 1)), empty]
        out = self.excel([{"set": c, "get": GET} for c in cases])
        col = lambda case, block, c, n: [r[c] for r in out[case][block][:n]]
        self.assertEqual(col(0, 4, 0, 3), ["Loop or long chain"] * 2 + ["OK"])
        self.assertEqual(col(0, 0, 0, 2), ["Check"] * 2)
        self.assertEqual(col(1, 4, 0, 2), ["OK", "Unknown dependency"])
        self.assertEqual(col(1, 0, 0, 2)[1], "No date")
        self.assertEqual(col(2, 4, 0, 2), ["Duplicate name"] * 2)
        self.assertEqual(col(3, 4, 0, 10), ["OK"] * 10)
        self.assertEqual(col(4, 4, 0, 11)[-1], "Loop or long chain")
        self.assertTrue(all(v in ("", None) for r in out[5][0] for v in r))


if __name__ == "__main__":
    unittest.main()
