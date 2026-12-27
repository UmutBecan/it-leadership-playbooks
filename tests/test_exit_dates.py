"""exit_dates.py against hand-worked figures, bad input, and the published workbook."""
import contextlib
import csv
import io
import json
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kits" / "it-separation"
sys.path.insert(0, str(KIT / "tools"))
import exit_dates as x

EXAMPLE = KIT / "example-service-register.csv"
WORKBOOK = KIT / "it-separation-workbook.xlsx"
AS_OF = date(2027, 3, 22)
HEADER = ("service,depends_on,ready_date,validation_days,transition_end,notice_days,"
          "monthly_cost,surcharge_pct,min_extension_months\n")
ERROR = re.compile(r"#(REF|N/A|VALUE|NAME|DIV/0|NUM|NULL)")


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = x.main([str(a) for a in argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def run_text(text, *argv, encoding="utf-8"):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "r.csv"
        p.write_bytes(text.encode(encoding))
        return run(p, "--as-of", "2027-03-22", *argv)


def services(text, *argv):
    code, out, err = run_text(HEADER + text, "--json", *argv)
    if err:
        raise AssertionError(err)
    return {s["service"]: s for s in json.loads(out)["services"]}


class WorkedExample(unittest.TestCase):
    def test_plan_leaves_one_day_before_the_end(self):
        by = {r["service"]: r for r in x.calculate(x.read_register(EXAMPLE), AS_OF)}
        self.assertEqual(by["ERP"]["earliest_exit"], date(2027, 6, 29))
        self.assertEqual(by["ERP"]["date_set_by"], "Identity")
        self.assertEqual(by["Invoice scanning"]["date_set_by"], "Identity")  # through ERP
        self.assertFalse(x.summarize(by.values())["late"])

    def test_three_week_slip(self):
        by = {r["service"]: r for r in x.calculate(x.read_register(EXAMPLE), AS_OF, ("identity", 21))}
        for name, cost in (("ERP", 15000), ("File service", 5000), ("Remote access", 2500), ("Identity", 0)):
            r = by[name]
            self.assertEqual((r["earliest_exit"], r["days_late"], r["months_billed"], r["extension_cost"],
                              r["ask_by"]), (date(2027, 7, 20), 20, 1, cost, date(2027, 5, 31)), name)
        self.assertEqual(by["Mail"]["days_late"], 0)
        self.assertEqual(x.summarize(by.values())["extension_cost"], 22500)

    def test_output_and_exit_codes(self):
        self.assertEqual(run(EXAMPLE, "--as-of", "2027-03-22")[0], 0)
        code, out, _ = run(EXAMPLE, "--as-of", "2027-03-22", "--slip", "Identity=21", "--keep-date-cost", "9000")
        self.assertEqual(code, 1)
        self.assertIn("Keeping the date costs less: 9,000 to keep it, 22,500 to extend, difference 13,500", out)

    def test_readme_shows_the_real_output(self):
        readme = (KIT / "README.md").read_text(encoding="utf-8")
        _, out, _ = run(EXAMPLE, "--as-of", "2027-03-22", "--slip", "Identity=21", "--keep-date-cost", "9000")
        self.assertIn(out.strip(), readme)


class Rules(unittest.TestCase):
    def test_months_to_cover(self):
        d = date
        for end, leave, months in (
            (d(2027, 6, 30), d(2027, 6, 30), 0), (d(2027, 6, 30), d(2027, 7, 1), 1),
            (d(2027, 6, 30), d(2027, 7, 31), 1),  # end of month stays end of month
            (d(2027, 6, 30), d(2027, 8, 1), 2), (d(2027, 6, 15), d(2027, 7, 15), 1),
            (d(2027, 6, 15), d(2027, 7, 16), 2), (d(2028, 1, 30), d(2028, 2, 29), 1),
            (d(2028, 1, 30), d(2028, 3, 1), 2), (d(2027, 12, 31), d(2028, 2, 29), 2),
        ):
            self.assertEqual(x.months_to_cover(end, leave), months, (end, leave))

    def test_minimum_extension_and_surcharge(self):
        s = services("A,,2027-07-01,0,2027-06-30,10,100.10,12.5%,3\n")["A"]
        self.assertEqual((s["months_billed"], s["extension_cost"]), (3, 337.84))

    def test_notice(self):
        s = services("Passed,,2027-05-01,0,2027-04-01,30,1,0,\nToday,,2027-05-01,0,2027-04-21,30,1,0,\n"
                     "Unknown,,2027-05-01,0,2027-04-01,,1,0,\n")
        self.assertEqual([s[n]["extension"] for n in ("Passed", "Today", "Unknown")],
                         [x.PASSED, x.ASK, x.NO_NOTICE])

    def test_missing_ready_date_is_never_a_good_answer(self):
        code, out, _ = run_text(HEADER + "A,,,0,2027-06-30,30,1,0,\nB,A,2027-01-01,5,2027-06-30,30,1,0,\n")
        self.assertEqual(code, 2)
        self.assertIn("INCOMPLETE", out)
        self.assertIn("a ready date is missing: A, B", out)

    def test_missing_cost_is_named_and_blocks_the_comparison(self):
        code, out, _ = run_text(HEADER + "A,,2027-06-30,0,2027-06-30,30,,0,\n", "--slip", "A=5", "--keep-date-cost", "1")
        self.assertEqual(code, 1)
        self.assertIn("no monthly cost: A", out)
        self.assertIn("Cannot compare", out)

    def test_slip_smaller_than_the_float_changes_nothing(self):
        text = "A,,2027-05-01,0,,,,,\nB,A,2027-06-01,0,2027-06-30,30,100,0,\n"
        self.assertEqual(services(text, "--slip", "A=31")["B"]["earliest_exit"], "2027-06-01")
        self.assertEqual(services(text, "--slip", "A=32")["B"]["earliest_exit"], "2027-06-02")

    def test_long_chain(self):
        rows = "S0,,2027-06-01,1,,,,,\n" + "".join(f"S{i},S{i-1},2027-01-01,1,,,,,\n" for i in range(1, 2000))
        self.assertEqual(services(rows)["S1999"]["earliest_exit"], "2027-06-02")

    def test_semicolon_file_with_bom_and_other_letters(self):
        text = ("service;depends_on;ready_date;validation_days\nMüşteri;;2027-06-01;0\n"
                'Ödeme;"MÜŞTERI | Müşteri";2027-05-01;2\n').replace("MÜŞTERI", "MÜŞTERi")
        code, out, _ = run_text(text, "--json", encoding="utf-8-sig")
        self.assertEqual(json.loads(out)["services"][1]["earliest_exit"], "2027-06-03")

    def test_markdown(self):
        _, out, _ = run_text(HEADER + "A|B,,2027-06-01,0,,,,,\n", "--markdown")
        self.assertIn("| A\\|B | 2027-06-01 |", out)


class BadInput(unittest.TestCase):
    def test_refused_with_a_reason(self):
        for text, reason in (
            ("A,,30.06.2027,0,,,,,\n", "YYYY-MM-DD"), ("A,,2027-02-30,0,,,,,\n", "YYYY-MM-DD"),
            ("A,,0207-06-01,0,,,,,\n", "year out of range"),
            ("A,,2027-06-01,-1,,,,,\n", "validation_days"), ("A,,2027-06-01,1.5,,,,,\n", "validation_days"),
            ("A,,2027-06-01,0,,,\"12.000,00\",,\n", "monthly_cost"), ("A,,2027-06-01,0,,,-5,,\n", "monthly_cost"),
            ("A,,2027-06-01,0,,,1,x,\n", "surcharge_pct"), ("A,,2027-06-01,0,,,1,0,0\n", "min_extension"),
            ("A,B,2027-06-01,0,,,,,\n", "not in the register"), ("A,A,2027-06-01,0,,,,,\n", "loop"),
            ("A,B,2027-06-01,0,,,,,\nB,A,2027-06-01,0,,,,,\n", "loop"),
            ("A,,2027-06-01,0,,,,,\n a ,,2027-06-01,0,,,,,\n", "same service as line 2"),
            (",,2027-06-01,0,,,,,\n", "name is empty"), ("A,,2027-06-01\n", "number of columns"),
            ("", "no services"),
        ):
            code, out, err = run_text(HEADER + text)
            self.assertEqual((code, out), (3, ""), text)
            self.assertIn(reason, err, text)

    def test_options(self):
        for args in (["--slip", "Nothing=3"], ["--slip", "Identity"], ["--slip", "Identity=-3"],
                     ["--keep-date-cost", "5"], ["--as-of", "tomorrow"], ["--nope"]):
            self.assertEqual(run(EXAMPLE, *args)[0], 3, args)
        self.assertEqual(run_text(HEADER + "A,,,0,,,,,\n", "--slip", "A=3")[0], 3)
        self.assertEqual(run("no-such-file.csv")[0], 3)


NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def read_workbook(path):
    """Stored values by sheet and cell, standard library only."""
    with zipfile.ZipFile(path) as z:
        strings = ["".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t"))
                   for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        out = {}
        for s in ET.fromstring(z.read("xl/workbook.xml")).iterfind("m:sheets/m:sheet", NS):
            values = {}
            for c in ET.fromstring(z.read("xl/" + rels[s.get(REL)])).iter(f"{{{NS['m']}}}c"):
                v = c.find("m:v", NS)
                if v is not None and v.text is not None:
                    kind = c.get("t")
                    values[c.get("r")] = (strings[int(v.text)] if kind == "s" else
                                          v.text if kind in ("str", "e") else float(v.text))
            out[s.get("name")] = values
    return out


def serial(d):
    return (d - date(1899, 12, 30)).days


def independent(rows, slip=None):
    """The same rules written a second way: walk everything reachable, count months one by one."""
    by = {r["service"]: r for r in rows}
    ready = {n: date.fromisoformat(r["ready_date"]) for n, r in by.items()}
    if slip:
        ready[slip[0]] += timedelta(days=slip[1])
    out = {}
    for name, r in by.items():
        todo, seen = [name], set()
        while todo:
            n = todo.pop()
            if n not in seen:
                seen.add(n)
                todo += [d for d in by[n]["depends_on"].split(";") if d]
        leave = max(ready[n] for n in seen) + timedelta(days=int(r["validation_days"]))
        if r["transition_end"] == "none":
            out[name] = (leave, None, None, None, None)
            continue
        end, months = date.fromisoformat(r["transition_end"]), 0
        month_end = (end + timedelta(days=1)).day == 1
        while True:
            y, m = divmod(end.year * 12 + end.month - 1 + months, 12)
            last = (date(y + (m == 11), (m + 1) % 12 + 1, 1) - timedelta(days=1)).day
            if leave <= date(y, m + 1, last if month_end else min(end.day, last)):
                break
            months += 1
        if months:
            months = max(months, int(r["min_extension_months"]))
        cost = months * Decimal(r["monthly_cost"]) * (100 + Decimal(r["surcharge_pct"])) / 100
        out[name] = (leave, max(0, (leave - end).days), months, cost,
                     end - timedelta(days=int(r["notice_days"])))
    return out


class PublishedWorkbook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = read_workbook(WORKBOOK)
        with open(EXAMPLE, newline="", encoding="utf-8") as f:
            cls.rows = list(csv.DictReader(f))

    def compare(self, sheet, first_row, columns, slip):
        cells, services_ = self.book[sheet], x.read_register(EXAMPLE)
        second = independent(self.rows, slip)
        for i, r in enumerate(x.calculate(services_, AS_OF, slip)):
            row = first_row + i
            at = lambda c: cells.get(f"{c}{row}") or (0 if cells.get(f"{c}{row}") == 0 else None)
            name = r["service"]
            self.assertEqual(at("A"), name)
            script = (r["earliest_exit"], r["days_late"], r["months_billed"], r["extension_cost"], r["ask_by"])
            self.assertEqual(script, second[name], name)
            for col, value in zip(columns, script):
                value = serial(value) if isinstance(value, date) else value
                self.assertEqual(at(col), None if value is None else float(value), (sheet, name, col))
            self.assertEqual(at(columns[5]), r["extension"], name)
            self.assertEqual(at(columns[6]), r["date_set_by"] if r["waits"] else "Own date", name)

    def test_plan_equals_script_and_second_calculation(self):
        self.compare("Transition and exit", 11, "GHIJKLM", None)

    def test_slip_equals_script_and_second_calculation(self):
        s = self.book["What-if slip"]
        self.assertEqual((s["C5"], s["C6"], s["C7"]), ("Identity", 21, 9000))
        self.compare("What-if slip", 16, "CFGHIJK", ("Identity", 21))
        self.assertEqual((s["C8"], s["H5"], s["H6"], s["H7"], s["H8"], s["H9"], s["A11"], s["E12"]),
                         (serial(date(2027, 7, 6)), 4, 22500, 22500, serial(date(2027, 5, 31)), 70,
                          "Keeping the date costs less", 13500))

    def test_other_sheets(self):
        day1 = self.book["Day 1 readiness"]
        self.assertEqual((day1["B6"], day1["B7"], day1["I13"], day1["I15"]),
                         ("Not ready", 2, "Not tested by users", "Transition agreement not signed"))
        self.assertEqual([self.book["Access"][f"I{r}"] for r in range(7, 13)],
                         ["Active", "Past end date, remove", "Active", "Not started", "No end date", "Removed"])
        self.assertEqual([self.book["Contracts and licences"][f"J{r}"] for r in range(7, 14)],
                         ["On plan", "Consent outstanding", "On plan", "Done", "Overdue", "On plan", "On plan"])

    def test_every_sheet_is_labelled_and_free_of_errors(self):
        for name, cells in self.book.items():
            self.assertRegex(cells["A3"], "(?i)example", name)
            for ref, v in cells.items():
                if isinstance(v, str):
                    self.assertIsNone(ERROR.match(v), (name, ref, v))

    def test_file_carries_nothing_private_or_special(self):
        with zipfile.ZipFile(WORKBOOK) as z:
            names = z.namelist()
            text = {n: z.read(n).decode("utf-8", "replace") for n in names if n.endswith((".xml", ".rels"))}
        self.assertFalse([n for n in names if re.search(r"comment|vba|externalLink|connection|person", n, re.I)])
        book = text["xl/workbook.xml"]
        self.assertNotRegex(book, r'state="(hidden|veryHidden)"')
        core = text["docProps/core.xml"]
        self.assertEqual(re.findall(r"<dc:creator>(.*?)<|<cp:lastModifiedBy>(.*?)<", core),
                         [("Umut Becan", ""), ("", "Umut Becan")])
        self.assertNotRegex(text["docProps/app.xml"], "<Company>|<Manager>")
        whole = "".join(text.values())
        self.assertNotRegex(whole, r"absPath|[A-Z]:\\|Users[\\/]|TargetMode=\"External\"")
        self.assertNotIn("_xlfn", whole)  # no function newer than Excel 2007


if __name__ == "__main__":
    unittest.main()
