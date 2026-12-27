"""A row that is typed but not calculated, a text where a number belongs, a formula error or
a contract written twice must never leave the one page saying 'complete'.

The first class drives a private, hidden Excel (KIT_EXCEL=1, see test_budget_blank_inputs).
It also changes the structure of the sheets, as a user may after unprotecting them.
The second class reads the stored file and runs everywhere."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_budget_blank_inputs import (ACTUAL, ALPHA, B, C, FULL, KIT, LINE, NOTE, O, P, R, RM, SETTINGS, SOURCE, UNKNOWN,  # noqa: E402
                                      V, on, serial, without)
from test_budget_workbook import BOOK, XLSX, val  # noqa: E402

ROWS, ERRORS, TWICE = f"{RM}!D37", f"{RM}!D38", f"{RM}!D36"
HEAD = f"{P}!A4"


def run(cases):
    """cases: {name: dict(set, act, then, get, unlock)} -> {name: {cell: value}}"""
    with tempfile.TemporaryDirectory() as tmp:
        given, result = Path(tmp) / "cases.json", Path(tmp) / "result.json"
        given.write_text(json.dumps([{"name": n, "set": c["set"], "act": c.get("act", []), "then": c.get("then", []),
                                      "unlock": c.get("unlock", False), "get": [g.split("!") for g in c["get"]]}
                                     for n, c in cases.items()]), encoding="utf-8")
        p = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(KIT / "build" / "excel_cases.ps1"), "-Source", str(SOURCE),
                            "-Cases", str(given), "-Target", str(result)], capture_output=True, text=True)
        if not result.exists():
            raise AssertionError(p.stdout + p.stderr)
        got = json.loads(result.read_text(encoding="utf-8"))
    return {n: dict(zip(c["get"], got[n])) for n, c in cases.items()}


L2 = on(B, A8="L2", B8="CAPEX", C8="North", E8=50, F8=2, G8=1, H8=12, A38="L2", I38=100, J38=100, K38=100, L38=100)
L2_NOTE = on(V, A8="L2", D8=50, E8=2)
BETA = on(C, A8="Beta", C8="L2", E8=2400, F8=serial(2027, 6, 30), G8=30, H8="no", I8=5, J8=5, K8=5, L8=5, M8="yes")
REVISIONS = on(R, A7=serial(2027, 2, 1), B7="L1", C7=1000, D7=1200, E7="x", F7="y",
               A8=serial(2027, 3, 1), B8="L2", C8=1100, D8=1200, E8="x", F8="y")
TWO = FULL + L2 + L2_NOTE + BETA + REVISIONS


@unittest.skipUnless(os.environ.get("KIT_EXCEL") == "1", "needs Excel; set KIT_EXCEL=1")
class InExcel(unittest.TestCase):
    maxDiff = None

    def not_complete(self, cases):
        got = run(cases)
        silent = {n: g for n, g in got.items() if "NOT complete" not in str(g[HEAD])}
        self.assertEqual(silent, {})
        return got

    def test_settings_typed_as_text(self):
        """A threshold typed as '500 EUR' must not switch the reason check off."""
        dear = without(FULL, f"{RM}!D19") + on(B, I37=900, J37=900, K37=900, L37=900) + on(V, D7=900, O7="yes")
        got = self.not_complete({
            "number": dict(set=dear + on(RM, D19=500), get=[HEAD, f"{V}!U7"]),
            "threshold": dict(set=dear + on(RM, D19="500 EUR"), get=[HEAD, f"{V}!U7", f"{RM}!D26"]),
            "window": dict(set=FULL + on(RM, D17="60 days"), get=[HEAD, f"{C}!Q7"]),
            "ahead": dict(set=FULL + on(RM, D18="90 days"), get=[HEAD, f"{P}!A28"]),
            "as of": dict(set=FULL + on(RM, D13="tenth of May"), get=[HEAD, f"{C}!Q7", f"{P}!A28"]),
            "year": dict(set=FULL + on(RM, D14="2027 FY"), get=[HEAD, f"{P}!F9"]),
            "closed": dict(set=FULL + on(RM, D15="four"), get=[HEAD, f"{P}!F9"]),
            "negative": dict(set=FULL + on(RM, D17=-5), get=[HEAD]),
        })
        self.assertEqual(got["number"][f"{V}!U7"], "Reason missing")
        self.assertEqual((got["threshold"][f"{V}!U7"], got["threshold"][f"{RM}!D26"]), ("Set threshold", "Set threshold"))
        self.assertEqual(got["window"][f"{C}!Q7"], "Set Prepare days")
        self.assertTrue(got["ahead"][f"{P}!A28"].startswith("Look-ahead days missing"))
        self.assertEqual(got["as of"][f"{C}!Q7"], "Set as-of date")
        self.assertTrue(got["as of"][f"{P}!A28"].startswith("As-of date missing"))
        self.assertEqual((got["year"][f"{P}!F9"], got["closed"][f"{P}!F9"]), ("Set budget year", "Set months closed"))

    def test_text_in_every_number_and_date_cell(self):
        cells = ([(C, f"{x}7") for x in "EFGIJKL"] + [(B, f"{x}7") for x in "EFGH"] + [(B, f"{x}37") for x in "IJKLM"]
                 + [(V, "D7"), (V, "E7")] + [(R, f"{x}7") for x in "ACD"])
        cases = {f"{s}!{r}": dict(set=TWO + [[s, r, "12 pcs"]], get=[HEAD, ERRORS]) for s, r in cells}
        cases["yes or no"] = dict(set=TWO + on(C, H7="perhaps"), get=[HEAD])
        got = self.not_complete(cases)
        # The row says what is wrong; no error spreads over the other lines.
        self.assertEqual({n: g[ERRORS] for n, g in got.items() if ERRORS in g and g[ERRORS] != 0}, {})

    def test_text_in_an_option_is_not_ranked(self):
        full = FULL + on(O, B6="Alpha", B7=3, C12=10, C13=5, C15=0, D11=900, D13=5, D15=0, D16=1)
        got = run({r: dict(set=full + [[O, r, "two"]], get=[f"{P}!E32"])
                   for r in ("B7", "C12", "C13", "C15", "D11", "D13", "D15", "D16", "D17")})
        for r, g in got.items():
            self.assertTrue(str(g[f"{P}!E32"]).startswith("Not ranked"), (r, g))

    def test_contract_written_twice(self):
        again = [[C, r[0] + "8", v] for _, r, v in ALPHA]
        got = self.not_complete({"x": dict(set=FULL + again, get=[HEAD, TWICE, f"{C}!AJ7", f"{C}!AJ8", f"{P}!F9"])})["x"]
        self.assertEqual((got[TWICE], got[f"{C}!AJ7"], got[f"{C}!AJ8"], got[f"{P}!F9"]),
                         (2, "Service name twice", "Service name twice", UNKNOWN))

    def test_line_that_runs_past_the_budget_year(self):
        start = without(SETTINGS, f"{RM}!D15") + on(RM, D15=0) + on(V, A7="L1")
        got = run({
            "past": dict(set=start + LINE + on(B, G7=10), get=[HEAD, f"{B}!V7", f"{B}!U7"]),
            "fits": dict(set=start + LINE + on(B, G7=10, H7=3), get=[HEAD, f"{B}!V7", f"{B}!U7"]),
            "month 0": dict(set=start + LINE + on(B, G7=0), get=[HEAD, f"{B}!V7"]),
        })
        self.assertEqual(got["past"][f"{B}!V7"], "Runs past the year")
        self.assertIn("NOT complete", got["past"][HEAD])
        self.assertEqual((got["fits"][f"{B}!V7"], got["fits"][f"{B}!U7"]), ("OK", 300))
        self.assertIn("complete.", got["fits"][HEAD])
        self.assertNotIn("NOT", got["fits"][HEAD])
        self.assertEqual(got["month 0"][f"{B}!V7"], "Month not 1 to 12")
        self.assertIn("NOT complete", got["month 0"][HEAD])

    def test_protected_sheets_refuse_inserted_and_deleted_rows(self):
        acts = [[f"!{a}", s, r, None] for a in ("insert", "delete") for s, r in
                ((RM, "A20"), (C, "A9"), (B, "A9"), (B, "A40"), (V, "A9"), (O, "A12"), (R, "A9"), (P, "A15"))]
        got = run({"x": dict(set=FULL, act=acts, get=[HEAD])})
        self.assertNotIn("NOT", got["x"][HEAD])

    def test_whole_blocks_that_the_notes_allow_can_be_sorted(self):
        """Contracts, plan and revisions on the protected sheet; actuals and variance after unprotecting."""
        read = [HEAD, ROWS] + [f"{P}!{x}{r}" for r in (7, 8, 9, 10) for x in "BCDF"] + [f"{P}!H{r}" for r in (6, 7, 8, 9)]
        got = run({
            "before": dict(set=TWO, get=read),
            "protected": dict(set=TWO, get=read + [f"{C}!A7", f"{B}!A7", f"{R}!B7"],
                              act=[["sort", C, "A7:M36", "A7"], ["sort", B, "A7:H31", "A7"], ["sort", R, "A7:F36", "A7"]]),
            "refused": dict(set=TWO, get=read, act=[["!sort", B, "A37:T61", "A37"], ["!sort", V, "A7:Q31", "A7"],
                                                     ["!sort", V, "A7:A31", "A7"]]),
            "unprotected": dict(set=TWO, unlock=True, get=read + [f"{B}!A37", f"{V}!A7"],
                                act=[["sort", B, "A37:T61", "A37"], ["sort", V, "A7:Q31", "A7"]]),
        })
        self.assertNotIn("NOT", got["before"][HEAD])
        for n in ("protected", "refused", "unprotected"):
            self.assertEqual({r: got[n][r] for r in read}, got["before"], n)
        self.assertEqual([got["protected"][r] for r in (f"{C}!A7", f"{B}!A7", f"{R}!B7")], ["Beta", "L2", "L2"])
        self.assertEqual([got["unprotected"][r] for r in (f"{B}!A37", f"{V}!A7")], ["L2", "L2"])

    def test_inserted_rows_are_not_lost_in_silence(self):
        """A row inserted at the top, inside or above the Total row has no formulas."""
        def typed(sheet, r):
            return {C: on(C, **{f"A{r}": "Gamma", f"C{r}": "L1", f"E{r}": 9000}),
                    V: on(V, **{f"A{r}": "L9", f"D{r}": 3}),
                    R: on(R, **{f"B{r}": "L1", f"C{r}": 1, f"D{r}": 2})}.get(sheet) or \
                (on(B, **{f"A{r}": "L9", f"E{r}": 700}) if r < 34 else on(B, **{f"A{r}": "L9", f"I{r}": 700}))
        cases = {}
        for sheet, rows in ((C, (7, 8, 20, 37)), (B, (7, 8, 32, 37, 38, 62)), (V, (7, 8, 32)), (R, (7, 8, 37))):
            for r in rows:
                cases[f"{sheet} {r}"] = dict(set=TWO, unlock=True, act=[["insert", sheet, f"A{r}", None]],
                                             then=typed(sheet, r), get=[HEAD, ROWS, ERRORS])
        got = self.not_complete(cases)
        for n, g in got.items():
            self.assertEqual((g[ROWS], g[ERRORS]), (1, 0), n)
            self.assertIn("CHECK INPUT", g[HEAD], n)

    def test_empty_inserted_rows_raise_no_alarm(self):
        got = run({f"{s} {r}": dict(set=TWO, unlock=True, act=[["insert", s, f"A{r}", None]], get=[HEAD, ROWS, f"{P}!F9"])
                   for s, r in ((C, 4), (C, 9), (B, 33), (V, 9), (R, 9))})
        for n, g in got.items():
            self.assertEqual((g[ROWS], g[f"{P}!F9"]), (0, 2400), n)
            self.assertNotIn("NOT", g[HEAD], n)

    def test_deleted_rows(self):
        cases = {f"{s} {r}": dict(set=TWO, unlock=True, act=[["delete", s, f"A{r}", None]], get=[HEAD, ERRORS])
                 for s, r in ((B, 7), (B, 8), (B, 20), (B, 37), (B, 38), (B, 67), (B, 68))}
        got = self.not_complete(cases)
        self.assertGreater(got[f"{B} 8"][ERRORS], 0)
        self.assertIn("CHECK INPUT", got[f"{B} 8"][HEAD])
        # A contract row holds its own formulas, so it goes as a whole and nothing is left over.
        got = run({"x": dict(set=TWO, unlock=True, act=[["delete", C, "A8", None]], get=[HEAD, f"{P}!H8"])})["x"]
        self.assertEqual(got[f"{P}!H8"], 1200)
        self.assertNotIn("NOT", got[HEAD])

    def test_rows_typed_outside_the_tables(self):
        got = self.not_complete({f"{s}!{r}": dict(set=FULL + [[s, r, 5]], unlock=True, get=[HEAD, ROWS])
                                 for s, r in ((C, "E44"), (C, "A500"), (C, "E1500"), (B, "A100"), (B, "E1500"), (B, "A64"),
                                              (V, "A300"), (V, "D1500"), (R, "A42"), (R, "C1500"))})
        for n, g in got.items():
            self.assertEqual(g[ROWS], 1, n)

    def test_removed_formula_and_formula_error(self):
        got = self.not_complete({
            "status": dict(set=TWO + on(C, Q8=None), unlock=True, get=[HEAD]),
            "plan": dict(set=TWO + on(B, U8=None), unlock=True, get=[HEAD]),
            "forecast": dict(set=TWO + on(B, V68=None), unlock=True, get=[HEAD]),
            "variance": dict(set=TWO + on(V, U8=None), unlock=True, get=[HEAD]),
            "revision": dict(set=TWO + on(R, G8=None), unlock=True, get=[HEAD]),
            **{f"{s}!{r}": dict(set=TWO + [[s, r, "=1/0"]], get=[HEAD, ERRORS, f"{P}!A28"])
               for s, r in ((C, "A8"), (C, "E8"), (C, "F8"), (B, "A8"), (B, "E8"), (B, "I38"), (V, "D8"), (R, "C8"), (O, "D17"),
                            (RM, "D13"), (RM, "D15"), (RM, "D19"))},
        })
        for n, g in got.items():
            if ERRORS in g and not n.startswith(RM):  # an unusable setting is reported as not set
                self.assertIn("CHECK INPUT", g[HEAD], n)
                self.assertFalse(str(g[f"{P}!A28"]).startswith("No other contract") and n.startswith(C), n)

    def test_nothing_entered_only_when_nothing_is_entered(self):
        got = run({"none": dict(set=SETTINGS, get=[HEAD]), "actuals": dict(set=SETTINGS + ACTUAL, get=[HEAD]),
                   "variance": dict(set=SETTINGS + NOTE, get=[HEAD]), "revision": dict(set=SETTINGS + REVISIONS, get=[HEAD])})
        self.assertTrue(got.pop("none")[HEAD].startswith("Nothing entered yet"))
        for n, g in got.items():
            self.assertIn("NOT complete", g[HEAD], n)


def column_number(letters):
    n = 0
    for x in letters:
        n = n * 26 + ord(x) - 64
    return n


class InTheStoredFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with zipfile.ZipFile(XLSX) as z:
            names = re.findall(r'<sheet [^>]*?name="([^"]+)"', z.read("xl/workbook.xml").decode())
            cls.xml = {n: z.read(f"xl/worksheets/sheet{i}.xml").decode() for i, n in enumerate(names, 1)}
            styles = z.read("xl/styles.xml").decode()
        xfs = re.search(r"<cellXfs.*?</cellXfs>", styles, re.S).group()
        cls.unlocked = {i for i, x in enumerate(re.findall(r"<xf .*?(?=<xf |</cellXfs>)", xfs, re.S))
                        if 'locked="0"' in x}

    def test_only_input_cells_are_unlocked(self):
        for name, xml in self.xml.items():
            free = {m[0] for m in re.findall(r'<c r="([A-Z]+\d+)" s="(\d+)"', xml) if int(m[1]) in self.unlocked}
            self.assertTrue(free, name)
            formulas = {r for r in free if BOOK[name].get(r, ("", None))[1]}
            self.assertEqual(formulas, {"D17"} if name.lower().endswith("renewal options") else set(), name)

    def test_rows_and_columns_cannot_be_inserted_or_deleted(self):
        for name, xml in self.xml.items():
            tag = re.search(r"<sheetProtection[^>]*>", xml).group()
            for right in ("insertRows", "deleteRows", "insertColumns", "deleteColumns"):
                self.assertNotIn(f'{right}="0"', tag, name)
            self.assertEqual('sort="0"' in tag, not name.lower().endswith("variance"), name)

    def test_checks_read_whole_columns(self):
        """Fixed ranges: an inserted row must not move them."""
        for col in "CD":
            self.assertIn("$A:$A,1):INDEX(", BOOK["Read me"][f"{col}37"][1])
            self.assertIn("$A:$A,1):INDEX(", BOOK["Read me"][f"{col}38"][1])
            for r in range(24, 39):
                self.assertEqual(val("Read me", f"{col}{r}"), 0, r)

    def test_settings_are_validated(self):
        refs = " ".join(re.findall(r'<dataValidation [^>]*sqref="([^"]+)"', self.xml["Read me"]))
        for cell in ("C17:D18", "C19:D19"):
            self.assertIn(cell, refs)

    def test_notes_say_how_to_sort(self):
        readme = (KIT / "README.md").read_text(encoding="utf-8")
        for name in ("Budget", "My budget", "Variance", "My variance"):
            text = " ".join(str(v) for v, f in BOOK[name].values() if f is None)
            self.assertIn("Unprotect Sheet", text, name)
        self.assertIn("Unprotect Sheet", readme)
        self.assertIn("every contract is continued", readme)
        for name in ("Contracts", "My contracts"):
            self.assertIn("every contract is continued", " ".join(str(v) for v, f in BOOK[name].values() if f is None))


if __name__ == "__main__":
    unittest.main()
