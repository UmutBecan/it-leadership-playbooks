"""Checks the published Office files without any Office library.

The workbook stores the results Excel calculated. These tests read the input cells,
calculate everything again in Python, and compare."""
import csv
import re
import sys
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kits" / "budget-and-contracts"
sys.path.insert(0, str(KIT / "tools"))
sys.path.insert(0, str(ROOT / "scripts"))
import check_redaction
import contract_decision as cd

XLSX = KIT / "budget-and-contracts.xlsx"
DOCX = KIT / "renewal-decision-paper-example.docx"
M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
EXAMPLE = ["Contracts", "Budget", "Variance", "Renewal options", "Revisions", "One page"]
MONTHS = "IJKLMNOPQRST"


def load():
    """{sheet: {cell: (value, formula or None)}}"""
    with zipfile.ZipFile(XLSX) as z:
        shared = [] if "xl/sharedStrings.xml" not in z.namelist() else [
            "".join(t.text or "" for t in si.iter(M + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
        names = [s.get("name") for s in ET.fromstring(z.read("xl/workbook.xml")).iter(M + "sheet")]
        book = {}
        for i, name in enumerate(names, 1):
            cells = book[name] = {}
            for c in ET.fromstring(z.read(f"xl/worksheets/sheet{i}.xml")).iter(M + "c"):
                v, f = c.find(M + "v"), c.find(M + "f")
                if c.get("t") == "inlineStr":
                    cells[c.get("r")] = ("".join(t.text or "" for t in c.iter(M + "t")), None)
                    continue
                if v is None and f is None:
                    continue
                value = "" if v is None or v.text is None else v.text
                if c.get("t") == "s":
                    value = shared[int(value)]
                elif c.get("t", "n") == "n" and value != "":
                    value = float(value)
                cells[c.get("r")] = (value, None if f is None else f.text)
        return book


BOOK = load()


def val(sheet, ref, default=""):
    return BOOK[sheet].get(ref, (default, None))[0]


def num(sheet, ref):
    return val(sheet, ref) or 0


def day(serial):
    return date(1899, 12, 30) + timedelta(days=int(serial))


def table(sheet, first):
    """Row numbers from first up to the Total row."""
    r = first
    while val(sheet, f"A{r}") not in ("Total", ""):
        yield r
        r += 1


AS_OF, YEAR, CLOSED = day(val("Read me", "C13")), day(val("Read me", "C14")), int(val("Read me", "C15"))
PLAN = list(table("Budget", 7))
ACTUAL = [r + len(PLAN) + 5 for r in PLAN]
FORECAST = [r + 2 * (len(PLAN) + 5) for r in PLAN]


class Results(unittest.TestCase):
    def near(self, a, b, msg=None):
        self.assertAlmostEqual(float(a), float(b), places=2, msg=msg)

    def test_every_formula_has_a_stored_result_and_no_error(self):
        formulas = 0
        for sheet, cells in BOOK.items():
            for ref, (value, formula) in cells.items():
                if formula is not None:
                    formulas += 1
                    self.assertFalse(str(value).startswith("#"), f"{sheet}!{ref} {value}")
        self.assertGreater(formulas, 3000)
        self.assertTrue(num("Budget", f"U{PLAN[0]}"))

    def test_contracts_agree_with_the_script(self):
        contracts = {c["service"]: c for c in cd.read_contracts(KIT / "example-contracts.csv")}
        rows = list(table("Contracts", 7))
        self.assertEqual(len(rows), len(contracts))
        for r in rows:
            c = contracts[val("Contracts", f"A{r}")]
            notice, start, status = cd.dates(c, AS_OF)
            self.assertEqual((day(val("Contracts", f"N{r}")), day(val("Contracts", f"O{r}")), val("Contracts", f"Q{r}")),
                             (notice, start, status), c["service"])
            self.near(num("Contracts", f"E{r}"), c["annual"])
            old, new = float(c["annual"]) / 12, float(c["annual"]) / 12 * (1 + float(c["change_pct"]) / 100)
            next_year = [new if date(YEAR.year + 1, m, 1) > c["end"] else old for m in range(1, 13)]
            self.near(num("Contracts", f"AG{r}"), sum(next_year), c["service"])

    def test_options_agree_with_the_script(self):
        c = next(x for x in cd.read_contracts(KIT / "example-contracts.csv") if x["service"] == val("Renewal options", "B6"))
        r = cd.compare(c)
        for col, name in zip("BCD", (cd.STAY, cd.SMALL, cd.MOVE)):
            self.near(num("Renewal options", f"{col}27"), r["options"][name]["total"], name)
            for n in range(c["years"]):
                self.near(num("Renewal options", f"{col}{20 + n}"), r["options"][name]["years"][n])
                self.near(num("Renewal options", f"{col}{32 + n}"), r["options"][name]["running"][n])
        self.near(num("Renewal options", "B40"), r["break_even"][cd.STAY])
        self.near(num("Renewal options", "C40"), r["break_even"][cd.SMALL])
        self.assertEqual(num("Renewal options", "B42"), r["cheaper_from"][cd.STAY])
        self.assertEqual(val("Renewal options", "C42"), "Not in term")
        self.assertEqual([round(num("Renewal options", f"{c}27") + 1e-6) for c in "BCD"], [841467, 685266, 733775])

    def test_licence_line(self):
        r = next(r for r in table("Variance", 7) if val("Variance", f"A{r}") == "Office licences A")
        self.near(num("Variance", f"R{r}"), 1699.20)
        self.near(num("Variance", f"S{r}"), 1152.00)
        self.near(num("Budget", f"F{FORECAST[r - 7]}"), 2851.20)

    def test_budget_variance_and_forecast(self):
        contracts = [r for r in table("Contracts", 7) if val("Contracts", f"M{r}") != "yes"]
        totals = [0.0, 0.0, 0.0]
        for i, (p, a, f) in enumerate(zip(PLAN, ACTUAL, FORECAST)):
            line, v = val("Budget", f"A{p}"), 7 + i
            self.assertEqual(val("Variance", f"A{v}"), line)
            price, qty, first, months = (num("Budget", f"{c}{p}") for c in "EFGH")
            plan = [price * qty if first <= m < first + months else 0 for m in range(1, 13)]
            actual = [num("Budget", f"{c}{a}") for c in MONTHS]
            ap, aq = num("Variance", f"D{v}"), num("Variance", f"E{v}")
            mp, ma = sum(x != 0 for x in plan[:CLOSED]), sum(x != 0 for x in actual[:CLOSED])
            price_effect, volume = (ap - price) * aq * ma, (aq - qty) * price * ma
            timing = (ma - mp) * price * qty
            variance = sum(actual[:CLOSED]) - sum(plan[:CLOSED])
            for col, x in zip("JKLM", (variance, price_effect, volume, timing)):
                self.near(num("Variance", f"{col}{v}"), x, f"{line} {col}")
            self.near(variance, price_effect + volume + timing, line)
            lasting = ap * aq - price * qty if val("Variance", f"O{v}") == "yes" else 0
            year = sum(actual[:CLOSED]) - (timing if val("Variance", f"P{v}") == "yes" else 0)
            for m in range(CLOSED, 12):
                if plan[m]:
                    rise = sum(num("Contracts", f"E{r}") / 12 * num("Contracts", f"L{r}") / 100 for r in contracts
                               if val("Contracts", f"C{r}") == line and date(YEAR.year, m + 1, 1) > day(val("Contracts", f"F{r}")))
                    year += plan[m] + rise + lasting
            self.near(num("Budget", f"U{f}"), year, f"forecast {line}")
            for k, x in enumerate((sum(plan), sum(actual[:CLOSED]), year)):
                totals[k] += x
        for ref, x in zip(("F7", "F8", "F9"), totals):
            self.near(num("One page", ref), x, ref)
        for r in (7, 8, 9):
            self.near(num("One page", f"B{r}") + num("One page", f"C{r}"), num("One page", f"F{r}"))
            self.near(num("One page", f"D{r}") + num("One page", f"E{r}"), num("One page", f"F{r}"))

    def test_one_page_lists(self):
        lines = {val("Variance", f"A{r}"): num("Variance", f"J{r}") for r in table("Variance", 7)}
        top = sorted(lines, key=lambda n: -abs(lines[n]))[:5]
        self.assertEqual([val("One page", f"A{r}") for r in range(14, 19)], top)
        due = sorted((day(val("Contracts", f"O{r}")), val("Contracts", f"A{r}")) for r in table("Contracts", 7)
                     if num("Contracts", f"P{r}") <= num("Read me", "C18"))
        self.assertEqual([val("One page", f"A{r}") for r in range(22, 22 + len(due))], [n for _, n in due])

    def test_checks_and_revisions(self):
        for r in range(24, 29):
            self.assertEqual((val("Read me", f"C{r}"), val("Read me", f"D{r}")), (0, 0), r)
        self.assertEqual({val("Revisions", f"H{r}") for r in range(7, 10)}, {"Yes"})
        self.near(num("One page", "H6") + num("Revisions", "G10"), num("One page", "F7"))


class Files(unittest.TestCase):
    def test_blank_copies_are_blank_and_keep_the_formulas(self):
        for name in EXAMPLE:
            mine = "My " + name[0].lower() + name[1:]
            self.assertIn(mine, BOOK)
            self.assertTrue(any(f for _, f in BOOK[mine].values()))
            self.assertNotIn("Hosting", [v for v, _ in BOOK[mine].values()])

    def test_example_label_on_every_example_sheet(self):
        for name in ["Read me"] + EXAMPLE:
            self.assertTrue(val(name, "A2").startswith("Example data, invented"), name)

    def test_plain_formulas_only(self):
        used = {fn for cells in BOOK.values() for _, f in cells.values() if f for fn in re.findall(r"([A-Z.]+)\(", f)}
        self.assertLessEqual(used, {"IF", "OR", "AND", "SUM", "SUMIF", "SUMPRODUCT", "COUNT", "COUNTIF", "INDEX", "MATCH",
                                    "LARGE", "SMALL", "ABS", "MAX", "MIN", "ROUND", "ROW", "COLUMN", "EDATE", "ISNUMBER",
                                    "IFERROR", "N"})
        for cells in BOOK.values():
            for _, f in cells.values():
                self.assertNotIn("[", f or "")

    def test_nothing_hidden_and_no_foreign_metadata(self):
        for path in (XLSX, DOCX):
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                core, app = z.read("docProps/core.xml").decode(), z.read("docProps/app.xml").decode()
                parts = "".join(z.read(n).decode("utf-8", "replace") for n in names if n.endswith((".xml", ".rels")))
            self.assertFalse([n for n in names if re.search(r"vba|comment|externalLink|printerSettings|customXml/item\d+\.bin|people", n)])
            self.assertRegex(core, r"<dc:creator[^>]*>Umut Becan</dc:creator>")
            self.assertRegex(core, r"<cp:lastModifiedBy[^>]*>Umut Becan</cp:lastModifiedBy>")
            self.assertFalse(re.search(r"<(Company|Manager)>[^<]+<", app))
            self.assertNotRegex(parts, r"(?i)[a-z]:\\\\?users|state=\"(veryH|h)idden\"|absPath")
        with zipfile.ZipFile(XLSX) as z:
            for n in z.namelist():
                if n.startswith("xl/worksheets/sheet"):
                    self.assertNotIn(' hidden="1"', z.read(n).decode())

    def test_redaction_rules_hold_for_office_and_csv_text(self):
        text = "\n".join(str(v) for cells in BOOK.values() for v, _ in cells.values())
        for t in (text, docx_text(), (KIT / "example-contracts.csv").read_text(encoding="utf-8"),
                  (ROOT / "templates" / "it-budget-template.csv").read_text(encoding="utf-8")):
            self.assertEqual(check_redaction.scan(t), [])

    def test_budget_template_is_the_same_example(self):
        with open(ROOT / "templates" / "it-budget-template.csv", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual([r["Line item"] for r in rows], [val("Budget", f"A{r}") for r in PLAN])
        for row, r in zip(rows, PLAN):
            self.assertAlmostEqual(float(row["Annual cost"]), num("Budget", f"U{r}"), places=2)
            self.assertTrue(row["Notes"].startswith("Example, invented"))

    def test_decision_paper_uses_the_same_figures(self):
        text = docx_text()
        for figure in ("841,467", "685,266", "733,775", "2027-10-02", "2027-05-05", "0.75 months", "Example, invented"):
            self.assertIn(figure, text)
        # Break-even on removed units: at that share, both options must cost the same.
        c = next(x for x in cd.read_contracts(KIT / "example-contracts.csv") if x["service"] == "Hosting")
        units = re.search(r"fewer than ([\d.]+)% of the units", text).group(1)
        c["smaller"]["units"] = cd.Decimal(units)
        o = cd.compare(c)["options"]
        self.assertLess(abs(o[cd.SMALL]["total"] - o[cd.MOVE]["total"]), 500)


def docx_text():
    with zipfile.ZipFile(DOCX) as z:
        parts = [n for n in z.namelist() if re.match(r"word/(document|footer\d*)\.xml", n)]
        return "\n".join("".join(t.text or "" for t in p.iter(W + "t"))
                         for n in parts for p in ET.fromstring(z.read(n)).iter(W + "p"))


if __name__ == "__main__":
    unittest.main()
