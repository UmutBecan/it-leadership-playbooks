"""An unclosed quote in a CSV must stop the run, not swallow the rows after it."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_daily_check import TempCase, cli


class OpenQuote(TempCase):
    def test_unclosed_quote_is_an_input_error(self):
        good = "date,from,subject,size,snippet\n2026-03-09T06:00:00Z,m@example.com,heartbeat: ok,900,fine\n"
        bad = good + '2026-03-09T07:00:00Z,m@example.com,note,900,"open\n2026-03-09T08:00:00Z,m@example.com,Backup of db-01 failed,900,x\n'
        code, out, err = cli(self.write("m.csv", bad), "--as-of", "2026-03-10T08:00", "--tz", "+03:00")
        self.assertEqual(code, 3, out)
        self.assertIn("m.csv", err)


if __name__ == "__main__":
    unittest.main()
