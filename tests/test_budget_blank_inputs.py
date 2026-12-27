"""A blank or unmatched input must show as unknown: in its row, in the totals and in the
headline. It is never zero, never 'On track' and never the lowest option.

The first class types cases into the empty 'My' sheets in a private, hidden Excel. It
runs only where Excel is installed and KIT_EXCEL=1 is set:

    KIT_EXCEL=1 python -m unittest tests.test_budget_blank_inputs

The second class reads the stored file and runs everywhere."""
import json
import os
import re
import subprocess
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_budget_workbook import BOOK, KIT, XLSX, val  # noqa: E402

SOURCE = Path(os.environ.get("KIT_XLSX", XLSX))
RM, C, B, V, O, R, P = ("Read me", "My contracts", "My budget", "My variance",
                        "My renewal options", "My revisions", "My one page")
UNKNOWN = "Unknown"
EX = {C: "Contracts", B: "Budget", V: "Variance", O: "Renewal options", R: "Revisions", P: "One page"}


def serial(y, m, d):
    return (date(y, m, d) - date(1899, 12, 30)).days


def on(sheet, **cells):
    return [[sheet, ref, value] for ref, value in cells.items()]


def run(cases):
    """cases: {name: (inputs, cells to read)} -> {name: {cell: value}}"""
    with tempfile.TemporaryDirectory() as tmp:
        given, result = Path(tmp) / "cases.json", Path(tmp) / "result.json"
        given.write_text(json.dumps([{"name": n, "set": c[0], "get": c[1], "unlock": len(c) > 2, "keep": n == "all"}
                                     for n, c in cases.items()]), encoding="utf-8")
        p = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(KIT / "build" / "excel_cases.ps1"), "-Source", str(SOURCE),
                            "-Cases", str(given), "-Target", str(result)], capture_output=True, text=True)
        if not result.exists():
            raise AssertionError(p.stdout + p.stderr)
        got = json.loads(result.read_text(encoding="utf-8"))
    return {n: {f"{s}!{r}": v for (s, r), v in zip(cases[n][1], got[n])} for n in cases}


SETTINGS = on(RM, D13=serial(2027, 5, 10), D14=serial(2027, 1, 1), D15=4, D16="EUR", D19=500, D20="North")
ALPHA = on(C, A7="Alpha", C7="L1", E7=1200, F7=serial(2027, 12, 31), G7=30, H7="yes", I7=10, J7=10, K7=10, L7=8, M7="no")
LINE = on(B, A7="L1", B7="OPEX", C7="North", E7=100, F7=1, G7=1, H7=12)
ACTUAL = on(B, A37="L1", I37=100, J37=100, K37=100, L37=100)
NOTE = on(V, A7="L1", D7=100, E7=1)
FULL = SETTINGS + ALPHA + LINE + ACTUAL + NOTE


def without(cells, *drop):
    return [c for c in cells if f"{c[0]}!{c[1]}" not in drop]


@unittest.skipUnless(os.environ.get("KIT_EXCEL") == "1", "needs Excel; set KIT_EXCEL=1")
class InExcel(unittest.TestCase):
    maxDiff = None

    def one(self, inputs, *read, unlock=False):
        cells = [r.split("!") for r in read]
        return run({"x": (inputs, cells, True) if unlock else (inputs, cells)})["x"]

    def test_complete_input_gives_plain_figures(self):
        g = self.one(FULL, f"{P}!A4", f"{P}!F7", f"{P}!F8", f"{P}!F9", f"{P}!F10", f"{P}!A28", f"{C}!Q7", f"{B}!V67")
        self.assertIn("complete.", g[f"{P}!A4"])
        self.assertEqual([g[f"{P}!F{r}"] for r in (7, 8, 9, 10)], [1200, 400, 1200, 0])
        self.assertTrue(g[f"{P}!A28"].startswith("No other contract"))
        self.assertEqual((g[f"{C}!Q7"], g[f"{B}!V67"]), ("On track", "OK"))

    def test_blank_notice_and_lead_days_are_not_on_track(self):
        gone = [f"{C}!{x}7" for x in "GIJK"]
        g = self.one(without(FULL, *gone), f"{C}!N7", f"{C}!O7", f"{C}!Q7", f"{P}!A28", f"{P}!B22", f"{P}!A4")
        self.assertEqual((g[f"{C}!N7"], g[f"{C}!O7"], g[f"{C}!Q7"]), ("", "", "Data missing"))
        self.assertIn("1 of 1 contracts cannot be assessed", g[f"{P}!A28"])
        self.assertEqual(g[f"{P}!B22"], "Data missing")
        self.assertIn("NOT complete", g[f"{P}!A4"])

    def test_a_typed_zero_is_valid(self):
        zero = without(FULL, *[f"{C}!{x}7" for x in "GIJK"]) + on(C, G7=0, I7=0, J7=0, K7=0)
        g = self.one(zero, f"{C}!O7", f"{C}!Q7")
        self.assertEqual((g[f"{C}!O7"], g[f"{C}!Q7"]), (serial(2027, 12, 31), "On track"))

    def test_contract_without_end_date_stays_visible(self):
        beta = on(C, A8="Beta", C8="L1", E8=5000, G8=30, H8="yes", I8=1, J8=1, K8=1, L8=10, M8="no")
        g = self.one(FULL + beta, f"{C}!Q8", f"{C}!AG8", f"{P}!H8", f"{P}!H9", f"{P}!A28", f"{P}!A22", f"{P}!E22",
                     f"{B}!U67", f"{B}!V67", f"{P}!F9", f"{P}!F10")
        self.assertEqual((g[f"{C}!Q8"], g[f"{C}!AG8"]), ("End date missing", UNKNOWN))
        self.assertEqual((g[f"{P}!H8"], g[f"{P}!H9"]), (6200, UNKNOWN))
        self.assertIn("1 of 2 contracts cannot be assessed", g[f"{P}!A28"])
        self.assertEqual((g[f"{P}!A22"], g[f"{P}!E22"]), ("Beta", "Missing"))
        # Its price change must not count from January, and the forecast is not known.
        self.assertEqual((g[f"{B}!U67"], g[f"{B}!V67"]), (UNKNOWN, "Contract data missing"))
        self.assertEqual((g[f"{P}!F9"], g[f"{P}!F10"]), (UNKNOWN, UNKNOWN))

    def test_no_as_of_date_and_no_contracts(self):
        g = self.one(without(FULL, f"{RM}!D13"), f"{C}!Q7", f"{P}!A28", f"{P}!A4")
        self.assertEqual(g[f"{C}!Q7"], "Set as-of date")
        self.assertTrue(g[f"{P}!A28"].startswith("As-of date missing"))
        self.assertIn("NOT complete", g[f"{P}!A4"])
        g = self.one(SETTINGS, f"{P}!A28", f"{P}!A4", f"{P}!F7", f"{P}!F9", f"{P}!H8")
        self.assertTrue(g[f"{P}!A28"].startswith("No contracts entered"))
        self.assertTrue(g[f"{P}!A4"].startswith("Nothing entered yet"))
        self.assertEqual((g[f"{P}!F7"], g[f"{P}!F9"], g[f"{P}!H8"]), ("", "", ""))

    def test_half_filled_options_are_not_ranked(self):
        half = FULL + on(O, B6="Alpha", B7=3, D11=900)
        full = half + on(O, C12=10, C13=5, C15=0, D13=5, D15=0, D16=0)
        read = [f"{O}!{x}27" for x in "BCDE"] + [f"{P}!E32", f"{O}!C40"]
        g = self.one(half, *read)
        self.assertEqual([g[f"{O}!C27"], g[f"{O}!D27"], g[f"{O}!C40"]], ["Incomplete", "Incomplete", ""])
        self.assertTrue(g[f"{O}!E27"].startswith("Not ranked"))
        self.assertTrue(g[f"{P}!E32"].startswith("Not ranked"))
        g = self.one(half + on(O, D11=1050), f"{O}!E27")
        self.assertTrue(g[f"{O}!E27"].startswith("Not ranked"))
        g = self.one(full, *read)
        self.assertEqual(g[f"{O}!E27"], "Lowest: Change provider")
        for ref in ("C12", "C13", "C14", "C15", "D11", "D13", "D14", "D15", "D16", "B12", "B14", "B15", "B7"):
            g = self.one([*full, [O, ref, None]], f"{O}!E27", f"{O}!{ref[0]}27")
            self.assertTrue(g[f"{O}!E27"].startswith("Not ranked"), ref)
            self.assertEqual(g[f"{O}!{ref[0]}27"], "Incomplete", ref)

    def test_option_without_contract_value_or_price_change(self):
        opt = on(O, B6="Alpha", B7=3, C12=10, C13=5, C15=0, D11=900, D13=5, D15=0, D16=1)
        for ref in ("E7", "L7"):
            g = self.one(without(FULL, f"{C}!{ref}") + opt, f"{O}!B27", f"{O}!E27")
            self.assertEqual(g[f"{O}!B27"], "Incomplete", ref)
            self.assertTrue(g[f"{O}!E27"].startswith("Not ranked"), ref)

    def test_blank_actual_price_and_quantity(self):
        low = without(FULL, f"{V}!D7", f"{V}!E7") + on(B, I37=80, J37=80, K37=80, L37=80)
        read = [f"{V}!{x}7" for x in "JKLMNRSTU"] + [f"{V}!K32", f"{B}!U67", f"{P}!B14", f"{P}!C14", f"{P}!F9"]
        for lasts in (None, "yes"):
            g = self.one(low + on(V, O7=lasts), *read)
            self.assertEqual(g[f"{V}!J7"], -80)
            self.assertEqual({g[f"{V}!{x}7"] for x in "KLMNRST"} | {g[f"{V}!K32"]}, {UNKNOWN})
            self.assertEqual(g[f"{V}!U7"], "Price or quantity missing")
            self.assertEqual((g[f"{B}!U67"], g[f"{P}!F9"]), (UNKNOWN, UNKNOWN))
            self.assertEqual((g[f"{P}!B14"], g[f"{P}!C14"]), (-80, UNKNOWN))

    def test_an_unanswered_question_is_not_a_no(self):
        dear = FULL + on(B, I37=120, J37=120, K37=120, L37=120) + on(V, D7=120)
        g = self.one(dear, f"{V}!U7", f"{V}!T7", f"{B}!U67")
        self.assertEqual((g[f"{V}!U7"], g[f"{V}!T7"], g[f"{B}!U67"]), ("Answer: does it last?", "Price", UNKNOWN))
        self.assertEqual(self.one(dear + on(V, O7="yes"), f"{B}!U67")[f"{B}!U67"], 1440)
        self.assertEqual(self.one(dear + on(V, O7="no"), f"{B}!U67")[f"{B}!U67"], 1280)
        late = FULL + on(B, L37=0)
        self.assertEqual(self.one(late, f"{V}!U7")[f"{V}!U7"], "Answer: still to pay?")
        self.assertEqual(self.one(late + on(V, P7="yes"), f"{B}!U67")[f"{B}!U67"], 1200)
        self.assertEqual(self.one(late + on(V, P7="no"), f"{B}!U67")[f"{B}!U67"], 1100)

    def test_missing_budget_year_or_months_closed(self):
        read = [f"{P}!F{r}" for r in (7, 8, 9, 10)] + [f"{P}!A4", f"{V}!J7"]
        g = self.one(without(FULL, f"{RM}!D14"), *read)
        self.assertEqual([g[f"{P}!F{r}"] for r in (7, 8, 9, 10)], [1200, 400, "Set budget year", "Set budget year"])
        self.assertIn("NOT complete", g[f"{P}!A4"])
        g = self.one(without(FULL, f"{RM}!D15"), *read)
        self.assertEqual([g[f"{P}!F{r}"] for r in (7, 8, 9, 10)], [1200] + ["Set months closed"] * 3)
        self.assertEqual(g[f"{V}!J7"], UNKNOWN)
        # A typed 0 is valid: nothing is closed yet, so no actuals are needed.
        g = self.one(without(SETTINGS, f"{RM}!D15") + on(RM, D15=0) + ALPHA + LINE, *read)
        self.assertEqual([g[f"{P}!F{r}"] for r in (7, 8, 9, 10)], [1200, 0, 1200, 0])

    def test_missing_invoice_is_not_timing(self):
        may = FULL + on(RM, D15=5)
        read = [f"{B}!V37", f"{B}!F37", f"{B}!U67", f"{V}!T7", f"{P}!F8", f"{P}!F9", f"{P}!A19", f"{RM}!D31"]
        g = self.one(may, *read)
        self.assertEqual(g[f"{B}!V37"], "1 month(s) missing")
        self.assertEqual({g[x] for x in (f"{B}!F37", f"{B}!U67", f"{V}!T7", f"{P}!F8", f"{P}!F9")}, {UNKNOWN})
        self.assertIn("1 of 1 budget lines", g[f"{P}!A19"])
        self.assertEqual(g[f"{RM}!D31"], 1)
        self.assertEqual(self.one(may + on(B, M37=0) + on(V, P7="no"), f"{B}!U67")[f"{B}!U67"], 1100)

    def test_rows_are_tied_by_name_not_by_position(self):
        """The same lines in a different order on each block give the same result."""
        two = on(B, A8="L2", B8="CAPEX", C8="North", E8=50, F8=2, G8=1, H8=12)
        extra = [two, on(B, A38="L2", I38=150, J38=150, K38=150, L38=150),
                 on(V, A8="L2", D8=75, E8=2, O8="yes", Q8="Dearer")]
        normal = FULL + [c for block in extra for c in block]

        def swap(cells, sheet, a, b):
            def move(c):
                m = re.fullmatch(r"([A-Z]+)(\d+)", c[1])
                row = {a: b, b: a}.get(int(m.group(2)))
                return [c[0], f"{m.group(1)}{row}", c[2]] if c[0] == sheet and row else c
            return [move(c) for c in cells]
        read = [f"{P}!{x}{r}" for r in (7, 8, 9, 10) for x in "BCDF"] + [f"{P}!{x}14" for x in "ABCD"] + [f"{P}!A4"]
        want = self.one(normal, *read)
        self.assertEqual((want[f"{P}!A14"], want[f"{P}!B14"], want[f"{P}!D14"]), ("L2", 200, "Dearer"))
        self.assertEqual(want[f"{P}!F9"], 1200 + 1800)
        for sheet, a, b in ((B, 7, 8), (B, 37, 38), (V, 7, 8)):
            self.assertEqual(self.one(swap(normal, sheet, a, b), *read), want, (sheet, a))

    def test_unmatched_and_repeated_names(self):
        cases = {
            "actuals": (FULL + on(B, A37="L1x"), f"{B}!V37", "Not in plan"),
            "variance": (FULL + on(V, A7="L1x"), f"{V}!U7", "Not in plan"),
            "contract": (FULL + on(C, C7="L1x"), f"{C}!AJ7", "Line not on Budget"),
            "plan twice": (FULL + on(B, A8="L1", B8="OPEX", C8="North", E8=1, F8=1, G8=1, H8=1), f"{B}!V8", "Name twice"),
            "actuals twice": (FULL + on(B, A38="L1", I38=1, J38=1, K38=1, L38=1), f"{B}!V38", "Name twice"),
            "service twice": (FULL + on(C, A8="Alpha", E8=5) + on(O, B6="Alpha"), f"{O}!B8", "Name used twice"),
        }
        got = run({n: (c[0], [r.split("!") for r in (c[1], f"{P}!A4", f"{P}!F9")]) for n, c in cases.items()})
        for n, (_, ref, text) in cases.items():
            self.assertEqual(got[n][ref], text, n)
            self.assertIn("NOT complete", got[n][f"{P}!A4"], n)
            if n not in ("variance",):  # no difference to explain, so the forecast does not need the row
                self.assertEqual(got[n][f"{P}!F9"], UNKNOWN, n)

    def test_split_by_type_and_entity_never_drops_a_line(self):
        g = self.one(without(FULL, f"{B}!B7") + on(B, C7="Nort"), *[f"{P}!{x}7" for x in "BCDF"])
        self.assertEqual([g[f"{P}!{x}7"] for x in "BCDF"], [UNKNOWN, UNKNOWN, UNKNOWN, 1200])

    def test_entries_below_the_total_row_are_counted(self):
        for sheet, ref in ((C, "E38"), (B, "A33"), (B, "I63"), (V, "D33"), (R, "B38")):
            g = self.one(FULL + [[sheet, ref, 5]], f"{RM}!D34", f"{P}!A4", unlock=True)
            self.assertGreater(g[f"{RM}!D34"], 0, (sheet, ref))
            self.assertIn("NOT complete", g[f"{P}!A4"])

    def test_revision_with_a_blank_value(self):
        rev = on(R, A7=serial(2027, 2, 1), B7="L1", C7=1000, D7=1200, E7="x", F7="y")
        g = self.one(FULL + rev, f"{P}!H6", f"{R}!H7")
        self.assertEqual((g[f"{P}!H6"], g[f"{R}!H7"]), (1000, "Yes"))
        g = self.one(FULL + without(rev, f"{R}!C7"), f"{P}!H6", f"{P}!H7", f"{R}!G7", f"{R}!H7")
        self.assertEqual(list(g.values()), [UNKNOWN, UNKNOWN, UNKNOWN, "Data missing"])

    def example_inputs(self):
        """Every input of the filled example, moved to the empty copies."""
        cells = [[RM, "D" + r[1:], v] for r, (v, f) in BOOK["Read me"].items()
                 if re.fullmatch(r"C(1[3-9]|2[01])", r) and f is None]
        n = {"Contracts": 9, "Budget": 13, "Variance": 13, "Revisions": 3}
        for mine, name in EX.items():
            for ref, (v, f) in BOOK[name].items():
                col, row = re.fullmatch(r"([A-Z]+)(\d+)", ref).groups()
                row = int(row)
                if f is not None or v == "":
                    continue
                if name == "Budget" and 25 <= row < 38 and (col == "A" or "I" <= col <= "T"):
                    cells.append([mine, f"{col}{row + 12}", v])
                elif name in n and 7 <= row < 7 + n[name] and len(col) == 1:
                    cells.append([mine, ref, v])
                elif name == "Renewal options" and (6 <= row <= 7 and col == "B" or 11 <= row <= 16 and col in "BCD"):
                    cells.append([mine, ref, v])
        return cells

    def test_example_typed_into_the_empty_sheets_and_every_input_blanked_once(self):
        cells = self.example_inputs()
        page = [(P, r) for r in BOOK["One page"] if 3 <= int(re.sub(r"\D", "", r)) <= 32]
        optional = {(C, "B"), (C, "D"), (B, "D")}
        cases = {"all": (cells, page)}
        for sheet, ref, _ in cells:
            col = re.sub(r"\d", "", ref)
            if sheet in (O, RM) or (sheet, col) in optional:
                continue
            if sheet == V and not any(c[0] == V and c[1] != ref and c[1][1:] == ref[1:] for c in cells):
                continue  # only a name: a line without a difference needs no variance row
            cases[f"{sheet}!{ref}"] = ([[sheet, ref, None]], [(P, "A4"), (RM, "D24")])
        for r in range(13, 21):  # row 21, the second entity, may be empty
            cases[f"{RM}!D{r}"] = ([[RM, f"D{r}", None]], [(P, "A4"), (RM, "D24")])
        got = run(cases)
        for (_, ref) in page:
            want, have = val("One page", ref), got["all"][f"{P}!{ref}"]
            if isinstance(want, float):
                self.assertAlmostEqual(want, have, places=6, msg=ref)
            else:
                self.assertEqual(want, have, ref)
        self.assertGreater(len(cases), 200)
        silent = [n for n, g in got.items() if n != "all" and "NOT complete" not in str(g[f"{P}!A4"])]
        self.assertEqual(silent, [])


class InTheStoredFile(unittest.TestCase):
    def xml(self):
        with zipfile.ZipFile(XLSX) as z:
            names = re.findall(r'<sheet [^>]*?name="([^"]+)"', z.read("xl/workbook.xml").decode())
            return {n: z.read(f"xl/worksheets/sheet{i}.xml").decode() for i, n in enumerate(names, 1)}

    def test_empty_copies_reassure_nobody(self):
        self.assertTrue(val(P, "A4").startswith("Nothing entered yet"))
        self.assertTrue(val(P, "A28").startswith("No contracts entered"))
        self.assertEqual([val(P, f"F{r}") for r in (7, 8, 9, 10)],
                         ["", "Set months closed", "Set budget year", "Set budget year"])

    def test_example_is_complete(self):
        self.assertIn("complete.", val("One page", "A4"))
        for r in range(24, 36):
            self.assertEqual((val("Read me", f"C{r}"), val("Read me", f"D{r}")), (0, 0), r)

    def test_line_names_are_typed_on_every_block(self):
        """No calculated copy of a name next to typed figures: the name moves with its row."""
        for sheet, rows in (("Budget", range(25, 38)), ("Variance", range(7, 20))):
            for r in rows:
                self.assertIsNone(BOOK[sheet][f"A{r}"][1], f"{sheet}!A{r}")

    def test_formulas_are_protected_without_a_password(self):
        for name, xml in self.xml().items():
            tag = re.search(r"<sheetProtection[^>]*>", xml)
            self.assertTrue(tag, name)
            self.assertIn('sheet="1"', tag.group())
            self.assertNotRegex(tag.group(), r"password|hashValue")

    def test_every_data_sheet_warns_about_rows(self):
        for name in ("Contracts", "Budget", "Variance", "Revisions"):
            for sheet in (name, "My " + name.lower()):
                text = " ".join(str(v) for v, f in BOOK[sheet].values() if f is None)
                self.assertIn("Do not insert or delete rows", text, sheet)


if __name__ == "__main__":
    unittest.main()
