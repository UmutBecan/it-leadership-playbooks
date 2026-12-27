"""dr_report.py --systems: a dependency that looks mistyped stops the run instead of being dropped."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "kits" / "disaster-recovery-test" / "tools"
HEAD = "System,Actual start,Actual end,Validated,Verifier,Result,Evidence\n"
LOG = HEAD + "".join(f"{n},2026-01-01 {a},2026-01-01 {b},2026-01-01 {b},V,passed,e\n" for n, a, b in (
    ("Network", "09:00", "09:30"), ("Storage", "09:00", "10:30"), ("ERP", "10:30", "11:10")))


class PlanNames(unittest.TestCase):
    def run_tool(self, tool, systems, *extra, log=LOG):
        with tempfile.TemporaryDirectory() as folder:
            plan, record = Path(folder, "systems.csv"), Path(folder, "log.csv")
            plan.write_text(systems, encoding="utf-8")
            record.write_text(log, encoding="utf-8")
            args = [str(plan)] if tool == "dr_order.py" else [
                str(record), "--systems", str(plan), "--declared", "2026-01-01T09:00", "--tz=+03:00"]
            return subprocess.run([sys.executable, str(TOOLS / tool), *args, *extra],
                                  capture_output=True, text=True, encoding="utf-8")

    def test_mistyped_dependency_stops_the_what_if(self):
        for name in ("storage", "Storge", "Sto rage"):
            done = self.run_tool("dr_report.py", f"System,Depends on,RTO\nNetwork,,\nStorage,,\nERP,Network; {name},120\n",
                                 "--what-if", "Network=5")
            self.assertEqual(done.returncode, 3, done.stdout)
            self.assertIn("Did you mean 'Storage'?", done.stderr)
            self.assertNotIn("Would meet", done.stdout)

    def test_comma_between_dependencies_stops_the_run(self):
        done = self.run_tool("dr_report.py", 'System,Depends on,RTO\nNetwork,,\nStorage,,\nERP,"Network, Storage",120\n')
        self.assertEqual(done.returncode, 3, done.stdout)
        self.assertIn("ERP", done.stderr)

    def test_other_unlisted_dependency_stays_a_note(self):
        done = self.run_tool("dr_report.py", "System,Depends on,RTO\nNetwork,,\nStorage,,\nERP,Network; Cloud identity,130\n")
        self.assertNotEqual(done.returncode, 3, done.stderr)
        self.assertIn("Cloud identity, which is not in the system list", done.stdout)

    def test_dash_in_a_time_column_is_unknown(self):
        for blank in ("-", "n/a", "None"):
            done = self.run_tool("dr_order.py", f"System,Depends on,RTO,Start minutes\nNetwork,,{blank},{blank}\n")
            self.assertEqual(done.returncode, 1, done.stderr)


if __name__ == "__main__":
    unittest.main()
