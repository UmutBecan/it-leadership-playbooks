"""The first line of the one page must be true for every combination of missing inputs, a
line without a difference needs no variance row, and a date that has gone by is reported
even if other days are blank.

Drives a private, hidden Excel (KIT_EXCEL=1, see test_budget_blank_inputs). The last class
reads the stored file and runs everywhere."""
import itertools
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_budget_blank_inputs import (ACTUAL, ALPHA, B, C, FULL, KIT, LINE, P, RM, SETTINGS, UNKNOWN,  # noqa: E402
                                      V, on, serial, without)
from test_budget_rows_and_errors import HEAD, run  # noqa: E402
from test_budget_workbook import BOOK, val  # noqa: E402

CHECKS = [f"{RM}!D{r}" for r in range(24, 39)]
SEE = " See CHECKS on the Read me sheet."
START = without(SETTINGS, f"{RM}!D15") + on(RM, D15=0)
YES = without(ALPHA, f"{C}!M7") + on(C, M7="yes")


def expected(got):
    """The headline in words, from the checks and the visible cells only."""
    contracts, lines = got[f"{RM}!D29"], sum(got[f"{B}!U{r}"] == UNKNOWN for r in (67, 68))
    text = "Data check: NOT complete."
    if contracts:
        text += f" Input missing or not usable for {contracts:.0f} of {sum(got[f'{C}!Q{r}'] != '' for r in (7, 8))} contracts."
    if lines:
        text += f" No forecast for {lines} of {sum(got[f'{B}!U{r}'] != '' for r in (7, 8))} budget lines."
    if not contracts and not lines:
        bad = sum(got[x] != 0 for x in CHECKS)
        if not bad:
            return "Data check: complete. Every contract and budget line could be calculated."
        text += f" Checks that are not 0: {bad} of 15."
    return text + SEE


READ = [HEAD, *CHECKS, *(f"{C}!{x}{r}" for r in (7, 8) for x in "QR"), f"{C}!AG7", f"{P}!H8", f"{P}!H9",
        *(f"{B}!U{r}" for r in (7, 8, 67, 68)), f"{P}!F9"]


@unittest.skipUnless(os.environ.get("KIT_EXCEL") == "1", "needs Excel; set KIT_EXCEL=1")
class InExcel(unittest.TestCase):
    maxDiff = None

    def test_contract_with_a_blank_that_only_its_cost_needs(self):
        base = SETTINGS + LINE + ACTUAL + on(V, A7="L1", D7=100, E7=1)
        cases = {f"{ref} {plan}": dict(set=without(base + c, f"{C}!{ref}"), get=READ)
                 for plan, c in (("yes", YES), ("no", ALPHA)) for ref in ("E7", "L7", "H7")}
        cases["evet"] = dict(set=base + YES + on(C, H7="evet"), get=READ)
        for n, g in run(cases).items():
            self.assertIn("Input missing or not usable for 1 of 1 contracts.", g[HEAD], n)
            self.assertEqual(g[HEAD], expected(g), n)
            if n[0] in "EL":
                self.assertEqual(g[f"{P}!H9"], UNKNOWN, n)

    def test_every_combination_of_missing_parts(self):
        parts = {
            "value": [[C, "E7", None]], "change": [[C, "L7", None]], "renews": [[C, "H7", None]],
            "days": [[C, "I7", None]], "in plan": [[C, "M7", "yes"]], "invoice": [[B, "L37", None]],
            "type": [[B, "B7", None]],
        }
        cases = {"": dict(set=FULL, get=READ)}
        for k in range(1, len(parts) + 1):
            for names in itertools.combinations(parts, k):
                cases[", ".join(names)] = dict(set=FULL + [x for n in names for x in parts[n]], get=READ)
        self.assertEqual(len(cases), 128)
        for n, g in run(cases).items():
            self.assertEqual(g[HEAD], expected(g), n)
            self.assertNotRegex(g[HEAD], r"\b0 of ", n)
            self.assertEqual(g[HEAD].startswith("Data check: complete"), n in ("", "in plan"), n)
            if UNKNOWN in (g[f"{P}!H8"], g[f"{P}!H9"]):
                self.assertRegex(g[HEAD], "for 1 of 1 contracts", n)
            self.assertEqual("budget lines" in g[HEAD], g[f"{B}!U67"] == UNKNOWN, n)

    def test_settings_and_checks_without_a_contract_or_line_of_their_own(self):
        two = on(B, A8="L2", B8="CAPEX", C8="North", E8=50, F8=2, G8=1, H8=12)
        beta = on(C, A8="Beta", C8="L1", E8=5, F8=serial(2027, 12, 31), G8=1, H8="yes", I8=1, J8=1, K8=1, L8=1, M8="no")
        got = run({
            "both": dict(set=without(FULL + two, f"{C}!E7"), get=READ),
            "one of two": dict(set=without(FULL, f"{C}!E7") + beta, get=READ),
            "as of": dict(set=without(FULL, f"{RM}!D13"), get=READ),
            "closed": dict(set=without(FULL, f"{RM}!D15"), get=READ),
            "currency": dict(set=without(FULL, f"{RM}!D16"), get=READ),
            "threshold": dict(set=without(FULL, f"{RM}!D19"), get=READ),
            "two checks": dict(set=without(FULL, f"{RM}!D16", f"{B}!B7"), get=READ),
            "only a contract": dict(set=SETTINGS + ALPHA, get=READ),
            "only a line": dict(set=SETTINGS + LINE, get=READ),
            "only actuals": dict(set=SETTINGS + ACTUAL, get=READ),
        })
        for n, g in got.items():
            self.assertEqual(g[HEAD], expected(g), n)
            self.assertIn("NOT complete", g[HEAD], n)
            self.assertNotRegex(g[HEAD], r"\b0 of ", n)
        self.assertEqual(got["currency"][HEAD], "Data check: NOT complete. Checks that are not 0: 1 of 15." + SEE)
        self.assertIn("not 0: 2 of 15.", got["two checks"][HEAD])
        self.assertIn("for 1 of 2 contracts", got["one of two"][HEAD])

    def test_variance_row_is_needed_only_for_a_difference(self):
        base = SETTINGS + ALPHA + LINE + ACTUAL
        two = on(B, A8="L2", B8="CAPEX", C8="North", E8=50, F8=2, G8=1, H8=12, A38="L2", I38=100, J38=100, K38=100, L38=100)
        read = READ + [f"{B}!V67", f"{V}!H32", f"{V}!I32", f"{V}!J32", f"{V}!K32", f"{V}!R32"]
        got = run({
            "same": dict(set=base, get=read),
            "start": dict(set=START + ALPHA + LINE, get=read),
            "one row of two": dict(set=FULL + two, get=read),
            "differs": dict(set=base + on(B, L37=150), get=read),
            "one of two differs": dict(set=base + two + on(B, L37=150), get=read),
        })
        for n in ("same", "start", "one row of two"):
            self.assertIn("complete.", got[n][HEAD], n)
            self.assertNotIn("NOT", got[n][HEAD], n)
            self.assertEqual(got[n][f"{RM}!D32"], 0, n)
            # A complete page has no unknown total on the Variance sheet either.
            self.assertNotIn(UNKNOWN, [got[n][x] for x in read[-5:]], n)
        self.assertEqual((got["one row of two"][f"{V}!H32"], got["one row of two"][f"{V}!I32"]), (800, 800))
        for n in ("differs", "one of two differs"):
            self.assertEqual((got[n][f"{RM}!D32"], got[n][f"{B}!V67"], got[n][f"{V}!J32"]), (1, "No variance row", UNKNOWN), n)
            self.assertIn("No forecast for 1 of ", got[n][HEAD], n)

    def test_a_date_that_has_gone_by_does_not_wait_for_the_other_days(self):
        late = without(FULL, f"{C}!F7", *[f"{C}!{x}7" for x in "IJK"])
        gone = late + on(C, F7=serial(2027, 5, 20))   # notice was due on 2027-04-20
        read = [HEAD, f"{C}!N7", f"{C}!O7", f"{C}!Q7", f"{P}!A22", f"{P}!B22", f"{P}!C22", f"{P}!A28"]
        beta = on(C, A8="Beta", C8="L1", E8=5, F8=serial(2027, 6, 30), G8=30, H8="yes", I8=10, J8=10, K8=10, L8=1, M8="no")
        got = run({
            "notice": dict(set=gone, get=read),
            "ended": dict(set=late + on(C, F7=serial(2027, 5, 9)), get=read),
            "ended, no notice days": dict(set=without(late, f"{C}!G7") + on(C, F7=serial(2027, 5, 9)), get=read),
            "no notice days": dict(set=without(gone, f"{C}!G7"), get=read),
            "last day": dict(set=late + on(C, F7=serial(2027, 6, 9)), get=read),
            "no as-of": dict(set=without(gone, f"{RM}!D13"), get=read),
            "text as-of": dict(set=gone + on(RM, D13="tenth of May"), get=read),
            "text end": dict(set=late + on(C, F7="May"), get=read),
            "listed first": dict(set=gone + beta, get=read),
        })
        self.assertEqual(got["notice"][f"{C}!N7"], serial(2027, 4, 20))
        self.assertEqual({n: g[f"{C}!Q7"] for n, g in got.items()}, {
            "notice": "Notice passed", "ended": "End date passed", "ended, no notice days": "End date passed",
            "no notice days": "Data missing", "last day": "Data missing", "no as-of": "Data missing",
            "text as-of": "Data missing", "text end": "Data missing", "listed first": "Notice passed"})
        for n, g in got.items():
            self.assertRegex(g[HEAD], "Input missing or not usable for 1 of [12] contracts", n)
        g = got["listed first"]
        self.assertEqual((g[f"{P}!A22"], g[f"{P}!B22"], g[f"{P}!C22"]), ("Alpha", "Notice passed", "Missing"))


class InTheStoredFile(unittest.TestCase):
    def test_no_count_is_printed_without_a_test_for_zero(self):
        for name in ("One page", "My one page"):
            formula = BOOK[name]["A4"][1]
            self.assertNotIn("cannot be calculated", formula)
            for text in ("Input missing or not usable for ", "No forecast for "):
                self.assertRegex(formula, r'=0,"","\s?' + re.escape(text), name)

    def test_readme_quotes_the_headline_the_sheet_writes(self):
        quoted = re.findall(r"^Data check: .*$", (KIT / "README.md").read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(quoted), 3)
        self.assertEqual(quoted[0], val("One page", "A4"))
        formula = BOOK["One page"]["A4"][1]
        for line in quoted:
            for part in re.split(r"\d+", line):
                for sentence in re.split(r"(?<=\.) ", part):
                    self.assertIn(sentence.strip(), formula)


if __name__ == "__main__":
    unittest.main()
