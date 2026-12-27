"""The plan in the example decision paper must leave time before the notice date, and the
figures must say what is a quote and what is an assumption."""
import re
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_budget_workbook import docx_text  # noqa: E402

DAY = r"\d{4}-\d\d-\d\d"


class Plan(unittest.TestCase):
    def step(self, name):
        found = re.search(re.escape(name) + rf"\s+({DAY})\s+({DAY})", docx_text())
        self.assertTrue(found, name)
        return [date.fromisoformat(x) for x in found.groups()]

    def test_signature_ends_two_weeks_before_the_notice_date(self):
        start, end = self.step("Signature, or decision to give notice")
        self.assertGreaterEqual((date(2027, 10, 2) - end).days, 14)
        self.assertGreaterEqual((end - start).days, 14)
        for before in ("Clean-up and data export test", "Legal, finance and purchasing"):
            self.assertLessEqual(self.step(before)[1], start, before)

    def test_one_off_is_budgeted_in_the_year_of_the_clean_up(self):
        year = self.step("Clean-up and data export test")[1].year
        self.assertIn(f"{year}: 10,000 one-off", docx_text())
        self.assertIn(f"{year + 1}: 214,200 running cost", docx_text())

    def test_basis_and_comparison_with_today(self):
        text = docx_text()
        for part in ("indicative and not binding", "Assumptions until a written offer", "25,800 below the 240,000 paid now"):
            self.assertIn(part, text)
        self.assertNotIn("on the table", text)


if __name__ == "__main__":
    unittest.main()
