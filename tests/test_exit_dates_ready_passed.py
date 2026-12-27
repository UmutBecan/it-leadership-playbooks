"""A ready date in the past needs its exit criteria, and a dot that may separate thousands is not guessed."""
import json
import unittest

from test_exit_dates import EXAMPLE, HEADER, run, run_text
from test_exit_dates_unknowns import example

ALL = ("Identity", "Office network", "Mail", "ERP", "Invoice scanning", "File service", "Remote access",
       "Payroll", "Phones", "Reporting archive")
LATE = "A,,2027-08-01,0,2027-06-30,30,{},{},1\n"


class ReadyDatePassed(unittest.TestCase):
    def test_the_reviewed_case_is_incomplete(self):
        code, out, _ = example(as_of="2027-06-30")
        self.assertEqual(code, 2)
        self.assertIn("VERDICT: INCOMPLETE, 10 WITH UNKNOWNS", out)
        self.assertIn("Ready date passed with exit criteria still open, confirm the date: Identity, Office network", out)

    def test_only_the_service_with_open_criteria_counts(self):
        code, out, _ = example(as_of="2027-03-27")
        self.assertEqual(code, 2)
        self.assertIn("INCOMPLETE, 1 WITH UNKNOWNS", out)
        self.assertIn("confirm the date: Office network\n", out)

    def test_the_ready_date_itself_has_not_passed(self):
        self.assertEqual(example(as_of="2027-03-26")[0], 0)

    def test_met_criteria_confirm_the_date(self):
        met = [(n, "criteria_met", "9") for n in ALL]
        code, out, _ = example(*met, as_of="2027-06-30")
        self.assertEqual(code, 0)
        self.assertNotIn("confirm the date", out)

    def test_blank_criteria_met_is_open(self):
        self.assertEqual(example(("Office network", "criteria_met", ""), as_of="2027-03-27")[0], 2)

    def test_a_late_plan_names_the_unknowns_too(self):
        code, out, _ = example(as_of="2027-03-27", args=["--slip", "Identity=21"])
        self.assertEqual(code, 1)
        self.assertIn("4 SERVICES LATE, 1 WITH UNKNOWNS", out)

    def test_json_counts_it_as_unknown(self):
        out = json.loads(example(as_of="2027-03-27", args=["--json"])[1])
        self.assertEqual(out["summary"]["unknown"], ["Office network"])


class ThousandsSeparator(unittest.TestCase):
    def refused(self, result, label):
        code, out, err = result
        self.assertEqual((code, out), (3, ""))
        self.assertIn(label, err)
        return err

    def test_the_reviewed_semicolon_file(self):
        text = (HEADER + LATE).replace(",", ";")
        err = self.refused(run_text(text.format("12.000", "25")), "monthly_cost")
        self.assertIn("12000 or 12000.00", err)
        _, out, _ = run_text(text.format("12000", "25"))
        self.assertIn("Extension cost: 30,000", out)

    def test_every_amount(self):
        for value in ("1.000", "12.000", "999.999"):
            self.refused(run_text(HEADER + LATE.format(value, "25")), "monthly_cost")
            self.refused(run_text(HEADER + LATE.format("12000", value)), "surcharge_pct")
            self.refused(run_text(HEADER + LATE.format("12000", value + "%")), "surcharge_pct")
            self.refused(run(EXAMPLE, "--slip", "Identity=21", "--keep-date-cost", value), "--keep-date-cost")

    def test_every_whole_number(self):
        good = {"validation_days": "0", "notice_days": "30", "min_extension_months": "1",
                "exit_criteria": "1", "criteria_met": "1"}
        for column in good:
            for value in ("1.000", "1,000"):
                cells = {**good, column: value}
                text = ("service;ready_date;" + ";".join(cells) + "\nA;2027-06-01;" + ";".join(cells.values()) + "\n")
                self.refused(run_text(text), column)
        self.refused(run(EXAMPLE, "--slip", "Identity=1.000"), "--slip")

    def test_clear_decimals_are_still_read(self):
        for value in ("12000", "12000.5", "12000.50", "12.5", "12.00", "1234.567", "12.0000"):
            code, _, err = run_text(HEADER + LATE.format(value, "12.5"))
            self.assertEqual((code, err), (1, ""), value)


if __name__ == "__main__":
    unittest.main()
