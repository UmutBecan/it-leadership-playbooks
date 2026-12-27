"""The thousands rule of the CSV files also holds for the figures typed on the command line.

Standard library only.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_support_team_week import run_text


class CommandLineFigures(unittest.TestCase):
    def test_a_thousands_separator_is_refused(self):
        for option in ("--backlog", "--external-hours"):
            for value in ("1.200", "1,200", " 1.200", "12.345.678"):
                with self.subTest(option=option, value=value):
                    code, out, err = run_text(option, value)
                    self.assertEqual((code, out), (3, ""))
                    self.assertIn(option, err)
                    self.assertIn("can be read in two ways", err)
                    self.assertIn("without a thousands separator", err)

    def test_other_figures_still_work(self):
        for value, want in (("1200", 1200), ("1.2", 1.2), ("37.25", 37.25), ("0.125", 0.125), ("0", 0)):
            with self.subTest(value):
                plan = json.loads(run_text("--backlog", value, "--external-hours", value, "--json")[1])
                self.assertAlmostEqual(plan["backlog"], want)
                self.assertAlmostEqual(plan["options"][2]["balance"] - plan["options"][0]["balance"], want)

    def test_text_is_still_an_input_error(self):
        self.assertEqual(run_text("--backlog", "many")[0], 3)


if __name__ == "__main__":
    unittest.main()
