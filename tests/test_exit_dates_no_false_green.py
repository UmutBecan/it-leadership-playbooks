"""A plan is never ALL IN TIME because something was left out. One test per finding of the second review."""
import json
import re
import unittest
import zipfile

from test_exit_dates import HEADER, WORKBOOK, read_workbook, run_text, x
from test_exit_dates_unknowns import example, row

NAMES = ("Identity", "Office network", "Mail", "ERP", "Invoice scanning", "File service", "Remote access",
         "Payroll", "Phones", "Reporting archive")
TERMS = ("transition_end", "notice_days", "monthly_cost", "surcharge_pct", "min_extension_months")
HEAD = HEADER.strip() + ",decision\n"


class EndDateMarker(unittest.TestCase):
    def test_no_terms_at_all_is_incomplete(self):
        blank = [(n, t, "") for n in NAMES for t in TERMS] + [("Payroll", "decision", "Rebuild")]
        code, out, _ = example(*blank, args=["--slip", "Identity=400"])
        self.assertEqual(code, 2)
        self.assertIn("INCOMPLETE, 10 WITH UNKNOWNS", out)

    def test_one_service_without_terms_is_incomplete(self):
        code, out, _ = example(*[("ERP", t, "") for t in TERMS])
        self.assertEqual(code, 2)
        self.assertIn("No end date", row(out, "ERP"))

    def test_none_is_the_only_way_to_say_no_transition_service(self):
        for end, tail, status in (("", ",,,,Rebuild", x.NO_END), ("none", ",,,,Rebuild", x.NO_SERVICE),
                                  ("None", ",,,,", x.NO_SERVICE), ("none", ",,,,Keep in transition", x.NO_END),
                                  ("none", ",500,,,Copy", x.NO_END), ("none", "30,,,,Copy", x.NO_END)):
            text = f"{HEAD}A,,2027-06-01,0,{end},{tail}\nB,,2027-06-01,0,2027-12-31,30,1,0,1,Copy\n"
            code, out, _ = run_text(text)
            self.assertIn(status, row(out, "A"), text)
            self.assertEqual(code, 0 if status == x.NO_SERVICE else 2, text)
            self.assertEqual("'none' contradicts" in out, bool(end) and status == x.NO_END, text)

    def test_only_none_compares_nothing(self):
        code, out, _ = run_text(HEAD + "A,,2027-06-01,0,none,,,,,Copy\n")
        self.assertEqual(code, 2)
        self.assertIn("INCOMPLETE, NO END DATE TO COMPARE", out)

    def test_any_other_word_is_refused(self):
        code, _, err = run_text(HEAD + "A,,2027-06-01,0,n/a,,,,,Copy\n")
        self.assertEqual(code, 3)
        self.assertIn("or none", err)


class SmallMarginNotice(unittest.TestCase):
    def test_open_and_passed_dates_are_named(self):
        _, out, _ = example()
        self.assertIn("Last day to ask for small-margin services: Identity 2027-05-31, ERP 2027-05-31, "
                      "File service 2027-05-31, Remote access 2027-05-31, Payroll 2027-05-01", out)
        _, out, _ = example(("Payroll", "notice_days", ""), as_of="2027-06-15")
        self.assertIn("ERP 2027-05-31 (passed)", out)
        self.assertIn("Payroll unknown", out)


class StalePlan(unittest.TestCase):
    def test_end_dates_in_the_past_are_not_in_time(self):
        code, out, _ = example(as_of="2027-09-01")
        self.assertEqual(code, 2)
        self.assertIn("INCOMPLETE, 10 WITH UNKNOWNS", out)
        self.assertRegex(out, r"End date passed, confirm that the exit happened: Identity \(2027-06-30\), Mail")
        self.assertIn("Ready date passed with exit criteria still open, confirm the date: Identity, Office network", out)

    def test_a_signed_off_exit_is_closed(self):
        done = [(n, c, v) for n in NAMES for c, v in
                (("criteria_met", "9"), ("seller_copy_removed", "Yes"))]
        code, out, _ = example(*done, as_of="2027-09-01")
        self.assertEqual(code, 0)
        self.assertNotIn("passed, confirm", out)

    def test_last_day_itself_has_not_passed(self):
        self.assertNotIn("End date passed", example(as_of="2027-06-30")[1])

    def test_json_carries_the_flags(self):
        out = json.loads(example(as_of="2027-07-15", args=["--json"])[1])
        self.assertEqual({s["service"] for s in out["services"] if not s["end_passed"]},
                         {"Office network", "Mail", "Invoice scanning"})


class PublishedFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with zipfile.ZipFile(WORKBOOK) as z:
            cls.sheets = [z.read(f"xl/worksheets/sheet{n}.xml").decode() for n in range(1, 9)]
            styles = z.read("xl/styles.xml").decode()
        xfs = re.search(r"<cellXfs.*?</cellXfs>", styles, re.S)[0]
        cls.unlocked = {str(i) for i, xf in enumerate(re.findall(r"<xf .*?(?:/>|</xf>)", re.sub(
            r"<(alignment)[^>]*/>", "", xfs), re.S)) if 'locked="0"' in xf}

    def test_every_sheet_is_protected_without_a_password(self):
        for n, xml in enumerate(self.sheets, 1):
            tag = re.search(r"<sheetProtection[^>]*>", xml)
            self.assertTrue(tag, n)
            self.assertIn('sheet="1"', tag[0])
            self.assertNotRegex(tag[0], "password|hashValue|insertRows|deleteRows")
            self.assertIn('sort="0"', tag[0])

    def test_no_formula_is_unlocked_and_the_inputs_are(self):
        for n, xml in enumerate(self.sheets, 1):
            open_cells = set()
            for ref, style, rest in re.findall(r'<c r="([A-Z]+\d+)"(?: s="(\d+)")?[^>]*?(/>|>.*?</c>)', xml, re.S):
                if style in self.unlocked:
                    self.assertNotIn("<f", rest, (n, ref))
                    open_cells.add(ref)
            want = {1: 2, 2: 30 * 19, 3: 0, 4: 3, 5: 12 * 5, 6: 20 * 9, 7: 20 * 8, 8: 20 * 7}[n]
            self.assertEqual(len(open_cells), want, n)

    def test_example_shows_none_and_counts_it_beside_the_verdict(self):
        book = read_workbook(WORKBOOK)
        self.assertEqual(book["Service register"]["O7"], "none")
        self.assertEqual((book["Transition and exit"]["N4"], book["What-if slip"]["K4"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
