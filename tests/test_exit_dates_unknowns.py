"""A blank or unmatched input is unknown: never zero, never "in time". One test per review finding."""
import csv
import re
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

from test_exit_dates import AS_OF, EXAMPLE, HEADER, WORKBOOK, read_workbook, run, run_text, services, x

CLEAN = "A,,2027-06-01,0,2027-06-30,30,100,0,1\n"


def example(*changes, rename=None, drop=None, as_of="2027-03-22", args=()):
    """The example register with cells changed: (service, column, value)."""
    with open(EXAMPLE, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for name, column, value in changes:
        next(r for r in rows if r["service"] == name)[column] = value
    names = [c for c in rows[0] if c != drop]
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "r.csv"
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([(rename or {}).get(n, n) for n in names])
            w.writerows([r[n] for n in names] for r in rows)
        return run(p, "--as-of", as_of, *args)


def row(out, name):
    return next(line for line in out.splitlines() if line.startswith(name + "  "))


class MissingEndDate(unittest.TestCase):
    def test_header_that_looks_like_a_known_one_is_refused(self):
        for typed in ("transition end", "Transition-End", "transiton_end"):
            code, out, err = example(rename={"transition_end": typed}, args=["--slip", "Identity=60"])
            self.assertEqual((code, out), (3, ""), typed)
            self.assertIn("transition_end", err)

    def test_same_column_twice_is_refused(self):
        code, _, err = run_text("service,ready_date,validation_days,ready_date\nA,2027-06-01,1,2027-07-01\n")
        self.assertEqual(code, 3)
        self.assertIn("ready_date", err)

    def test_absent_columns_make_the_result_incomplete(self):
        for column in ("transition_end", "depends_on"):
            code, out, _ = example(drop=column)
            self.assertEqual(code, 2, column)
            self.assertIn("INCOMPLETE", out)
            self.assertIn(f"no {column} column", out)

    def test_kept_in_transition_without_an_end_date(self):
        code, out, _ = example(("Payroll", "transition_end", ""), args=["--slip", "Payroll=90"])
        self.assertEqual(code, 2)
        self.assertIn("INCOMPLETE", out)
        self.assertIn("No end date", row(out, "Payroll"))
        self.assertIn("transition end is missing: Payroll", out)
        self.assertIn("known part only", out)

    def test_each_sign_of_a_transition_service_needs_an_end_date(self):
        head = HEADER.strip() + ",decision\n"
        for text, status in (("A,,2027-06-01,0,,30,,,,Copy", x.NO_END), ("A,,2027-06-01,0,,,5,,,Copy", x.NO_END),
                             ("A,,2027-06-01,0,,,,25,,Copy", x.NO_END), ("A,,2027-06-01,0,,,,,2,Copy", x.NO_END),
                             ("A,,2027-06-01,0,,,,,,Keep in transition", x.NO_END),
                             ("A,,2027-06-01,0,,,,,,", x.NO_END),
                             ("A,,2027-06-01,0,,,,,,rebuild", x.NO_SERVICE)):
            code, out, _ = run_text(head + text + "\n")
            self.assertIn(status, out, text)
            self.assertEqual(code, 0 if status == x.NO_SERVICE else 2, text)

    def test_unknown_end_blocks_the_comparison(self):
        _, out, _ = example(("Payroll", "transition_end", ""),
                            args=["--slip", "Identity=21", "--keep-date-cost", "9000"])
        self.assertIn("Cannot compare", out)
        self.assertIn("4 SERVICES LATE, 1 WITH UNKNOWNS", out)


class MissingValidationDays(unittest.TestCase):
    def test_blank_is_not_zero(self):
        code, out, _ = example(("ERP", "ready_date", "2027-06-20"), ("ERP", "validation_days", ""))
        self.assertEqual(code, 2)
        self.assertIn("INCOMPLETE, 1 WITH UNKNOWNS", out)
        self.assertIn("no date", row(out, "ERP"))
        self.assertIn("validation days are missing: ERP", out)

    def test_typed_zero_is_zero(self):
        self.assertEqual(run_text(HEADER + CLEAN)[0], 0)


class Notice(unittest.TestCase):
    def test_choice_mentions_a_passed_notice_date(self):
        _, out, _ = example(as_of="2027-06-15", args=["--slip", "Identity=21", "--keep-date-cost", "100000"])
        line = next(l for l in out.splitlines() if l.startswith("Extending costs less"))
        self.assertIn("a notice date has passed, so confirm the seller will still extend", line)

    def test_choice_mentions_an_unknown_notice_date(self):
        _, out, _ = example(("ERP", "notice_days", ""), args=["--slip", "Identity=21", "--keep-date-cost", "100000"])
        self.assertIn("a notice date is unknown, so confirm the seller will still extend", out)
        self.assertIn("Notice days missing, so the last day to ask is unknown: ERP", out)
        self.assertIn("Notice days missing", row(out, "ERP"))
        self.assertIn("4 SERVICES LATE, 1 WITH UNKNOWNS", out)

    def test_passed_and_next_open_dates_are_shown_apart(self):
        _, out, _ = example(("ERP", "notice_days", "60"), as_of="2027-05-10", args=["--slip", "Identity=21"])
        self.assertIn("Notice date passed: ERP (2027-05-01, 9 days ago)", out)
        self.assertIn("Next notice date: 2027-05-31 (21 days left)", out)


class Cost(unittest.TestCase):
    def test_blank_surcharge_or_minimum_is_unknown_when_late(self):
        for text, reason in (("A,,2027-07-05,0,2027-06-30,30,100,,1\n", "no surcharge: A"),
                             ("A,,2027-07-05,0,2027-06-30,30,100,0,\n", "no minimum extension: A")):
            code, out, _ = run_text(HEADER + text, "--slip", "A=1", "--keep-date-cost", "5")
            self.assertEqual(code, 1)
            for part in (reason, "known part only", "1 SERVICE LATE, 1 WITH UNKNOWNS", "Cannot compare"):
                self.assertIn(part, out)
            self.assertIn("unknown", row(out, "A"))


class RetiredDependency(unittest.TestCase):
    def test_flagged_by_name(self):
        code, out, _ = example(("ERP", "depends_on", "Identity;Reporting archive"),
                               ("Reporting archive", "ready_date", "2027-12-31"),
                               ("Reporting archive", "transition_end", "2027-12-31"))
        self.assertEqual(code, 1)
        self.assertIn("Depends on a retired service: ERP (Reporting archive)", out)
        self.assertIn("WITH UNKNOWNS", out)

    def test_never_all_in_time(self):
        code, out, _ = example(("ERP", "depends_on", "Identity;Reporting archive"))
        self.assertEqual(code, 2)
        self.assertNotIn("ALL IN TIME", out)

    def test_decision_that_is_not_in_the_list(self):
        code, out, _ = example(("Office network", "decision", "Kep in transition"))
        self.assertEqual(code, 2)
        self.assertIn("Decision not recognised: Office network", out)


class Margin(unittest.TestCase):
    def test_days_and_label(self):
        by = services("Late,,2027-07-02,0,2027-06-30,30,1,0,1\nEdge,,2027-06-16,0,2027-06-30,30,1,0,1\n"
                      "Free,,2027-06-15,0,2027-06-30,30,1,0,1\nOpen,,,0,2027-06-30,30,1,0,1\n")
        self.assertEqual([by[n]["margin_days"] for n in ("Late", "Edge", "Free", "Open")], [-2, 14, 15, None])
        self.assertEqual([by[n]["extension"] for n in ("Late", "Edge", "Free", "Open")],
                         [x.ASK, x.SMALL, x.NOT_NEEDED, x.NO_READY])

    def test_example_names_the_tight_services(self):
        code, out, _ = example()
        self.assertEqual(code, 0)
        self.assertIn("Small margin, 14 days or less: Identity 1, ERP 1, File service 1, Remote access 1, Payroll 3", out)


class PublishedWorkbook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = read_workbook(WORKBOOK)

    def test_verdict_margin_and_notice_equal_the_script(self):
        register = x.read_register(EXAMPLE)
        for sheet, first, col, slip in (("Transition and exit", 11, "N", None),
                                        ("What-if slip", 16, "D", ("Identity", 21))):
            results = x.calculate(register, AS_OF, slip)
            cells = self.book[sheet]
            self.assertEqual(cells["A4"], x.verdict(x.summarize(results)))
            for i, r in enumerate(results):
                want = "" if r["margin_days"] is None else r["margin_days"]
                self.assertEqual(cells.get(f"{col}{first + i}") or "", want or "", r["service"])
        self.assertEqual(self.book["What-if slip"]["K5"], (date(2027, 5, 31) - date(1899, 12, 30)).days)

    def test_terms_are_typed_on_the_register_row_only(self):
        with zipfile.ZipFile(WORKBOOK) as z:
            register, transition = (z.read(f"xl/worksheets/sheet{n}.xml").decode() for n in (2, 3))
        self.assertEqual(self.book["Service register"]["P5"], "Transition end")
        for r in (11, 20, 40):
            for c in "BCDEF":
                self.assertRegex(transition, f'<c r="{c}{r}"[^>]*><f')
        self.assertIn('<autoFilter ref="A5:T35"', register)

    def test_no_sheet_labels_in_the_language_of_the_build_pc(self):
        with zipfile.ZipFile(WORKBOOK) as z:
            app = z.read("docProps/app.xml").decode("utf-8")
        self.assertNotRegex(app, "HeadingPairs|TitlesOfParts")
        self.assertTrue(re.fullmatch(r"[\x00-\x7f]*", app))


if __name__ == "__main__":
    unittest.main()
