import contextlib
import io
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kits" / "budget-and-contracts"
sys.path.insert(0, str(KIT / "tools"))
import contract_decision as cd

EXAMPLE = KIT / "example-contracts.csv"
AS_OF = date(2027, 5, 10)
HEAD = ("service,annual_value,end_date,notice_days,auto_renews,offers_days,approvals_days,preparation_days,"
        "price_change_pct,term_years,smaller_units_pct,smaller_increase_pct,smaller_one_off,"
        "change_annual,change_increase_pct,change_one_off,change_parallel_months")


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cd.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def run_text(text, *argv, encoding="utf-8"):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "c.csv"
        p.write_bytes(text.encode(encoding))
        return run(str(p), "--as-of", "2027-05-10", *argv)


def hosting():
    return next(c for c in cd.read_contracts(EXAMPLE) if c["service"] == "Hosting")


class Example(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(cd.dates(hosting(), AS_OF), (date(2027, 10, 2), date(2027, 5, 5), "Act now"))

    def test_whole_term_cost(self):
        o = cd.compare(hosting())["options"]
        self.assertEqual([cd.money(o[n]["total"]) for n in (cd.STAY, cd.SMALL, cd.MOVE)],
                         ["841,467", "685,266", "733,775"])
        self.assertEqual(o[cd.STAY]["total"], Decimal("841466.88"))

    def test_break_even_is_where_the_totals_meet(self):
        c = hosting()
        even = cd.compare(c)["break_even"]
        self.assertEqual(f"{even[cd.SMALL]:.2f}", "0.75")
        for other in (cd.STAY, cd.SMALL):
            c["move"]["months"] = even[other]
            o = cd.compare(c)["options"]
            self.assertAlmostEqual(o[cd.MOVE]["total"], o[other]["total"], places=6)

    def test_status_boundaries(self):
        c = hosting()
        for day, status in ((date(2027, 3, 5), "On track"), (date(2027, 3, 6), "Prepare"),
                            (date(2027, 5, 4), "Prepare"), (date(2027, 5, 5), "Act now"),
                            (date(2027, 10, 2), "Act now"), (date(2027, 10, 3), "Notice passed"),
                            (date(2027, 12, 31), "Notice passed"), (date(2028, 1, 1), "End date passed")):
            self.assertEqual(cd.dates(c, day)[2], status, day)

    def test_readme_shows_the_real_output(self):
        code, out, _ = run(str(EXAMPLE), "--as-of", "2027-05-10")
        self.assertEqual(code, 1)
        self.assertIn(out.strip(), (KIT / "README.md").read_text(encoding="utf-8"))


class OwnData(unittest.TestCase):
    def test_nothing_to_do_is_zero(self):
        code, out, _ = run_text(HEAD + "\nMail,1200,2029-12-31,30,yes,10,10,10,0,,,,,,,,\n")
        self.assertEqual(code, 0)
        self.assertNotIn("WHAT TO DO", out)

    def test_semicolon_file_with_decimal_comma_bom_and_local_dates(self):
        text = "\ufeff" + HEAD.replace(",", ";") + "\nYaz\u0131c\u0131;1200,50;31.12.2027;30;Yes;10;10;10;2,5;;;;;;;;\n"
        code, out, err = run_text(text)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("2027-12-31", out)
        self.assertIn("1,201", out)

    def test_headers_with_spaces_and_other_order(self):
        code, _, err = run_text("End date,Service,Annual value,Notice days,Auto renews,Offers days,Approvals days,"
                                "Preparation days,Price change pct\n2027-12-31,Mail,100,30,no,1,1,1,0\n")
        self.assertEqual((code, err), (0, ""))

    def test_no_auto_renewal_says_the_service_ends(self):
        _, out, _ = run_text(HEAD + "\nBackup,1200,2027-08-01,30,no,30,30,30,0,,,,,,,,\n")
        self.assertIn("the service ends on 2027-08-01", out)

    def test_change_that_never_pays(self):
        _, out, _ = run_text(HEAD + "\nX,1000,2027-12-31,30,yes,1,1,1,0,2,,,,1200,0,0,1\n")
        self.assertIn("Changing never beats staying", out)
        self.assertIn("Lowest over the term: Stay as is", out)
        self.assertNotIn("Renew smaller", out)


class BadInput(unittest.TestCase):
    def refused(self, text, *words, **kw):
        code, out, err = run_text(text, **kw)
        self.assertEqual((code, out), (3, ""))
        for w in words:
            self.assertIn(w, err)

    def test_ambiguous_thousands(self):
        self.refused(HEAD + "\nX,240.000,2027-12-31,30,yes,1,1,1,0,,,,,,,,\n", "line 2", "ambiguous")

    def test_half_filled_option_is_refused(self):
        self.refused(HEAD + "\nX,1000,2027-12-31,30,yes,1,1,1,0,3,,,,900,,,\n",
                     "change provider", "change_increase_pct, change_one_off, change_parallel_months")

    def test_option_without_term(self):
        self.refused(HEAD + "\nX,1000,2027-12-31,30,yes,1,1,1,0,,10,0,0,,,,\n", "term_years")

    def test_every_bad_row_is_listed(self):
        self.refused(HEAD + "\nX,1000,12/31/2027,30,yes,1,1,1,0\nY,1000,2027-12-31,-5,yes,1,1,1,0\n"
                     "Z,1000,2027-12-31,30,maybe,1,1,1,0\n,1000,2027-12-31,30,no,1,1,1,0\n",
                     "line 2", "line 3", "line 4", "line 5: missing service")

    def test_unquoted_thousands_shift_the_columns(self):
        self.refused("service,annual_value,end_date,notice_days,auto_renews,offers_days,approvals_days,preparation_days,"
                     "price_change_pct\nX,240,000,2027-12-31,30,yes,1,1,1,0\n", "more cells than headers")

    def test_missing_column_empty_file_and_encoding(self):
        self.refused("service,annual_value\nX,1\n", "missing columns", "end_date")
        self.refused("", "missing columns")
        self.refused(HEAD + "\n", "no contracts")
        self.refused(HEAD + "\nYaz\u0131c\u0131,1\n", "UTF-8", encoding="cp1254")

    def test_missing_file_and_bad_date_option(self):
        self.assertEqual(run("no-such-file.csv")[0], 3)
        self.assertEqual(run(str(EXAMPLE), "--as-of", "May")[0], 3)


if __name__ == "__main__":
    unittest.main()
