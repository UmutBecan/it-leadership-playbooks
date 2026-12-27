"""Both scripts: a column that is missing or has another name never gives a clean result."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "kits" / "disaster-recovery-test" / "tools"
sys.path.insert(0, str(TOOLS))
import dr_order
import dr_report

DAY = "2026-11-14 "
FULL = {"System": "ERP", "RTO": "120", "RPO": "60", "Actual start": DAY + "09:00", "Actual end": DAY + "09:30",
        "Validated": DAY + "09:40", "Last good copy": DAY + "08:50", "Verifier": "Key user", "Result": "OK",
        "Evidence": "EV-01"}
CLEAN = "All targets were met and every system was validated."


class ColumnCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_main(self, main, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def file(self, text, name):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def order(self, text, *extra):
        return self.run_main(dr_order.main, self.file(text, "systems.csv"), *extra)

    def report(self, changes=None, plan=None, extra=(), drop=()):
        """One good row; `changes` sets values, `drop` maps a header to its new name (or removes it)."""
        row = {**FULL, **(changes or {})}
        drop = dict(drop)
        row = {drop.get(k, k): v for k, v in row.items() if drop.get(k, k)}
        log = self.file(",".join(row) + "\n" + ",".join(row.values()) + "\n", "log.csv")
        return self.run_main(dr_report.main, log, "--declared", "2026-11-14T09:00", "--tz=+03:00", *extra,
                             *(["--systems", self.file(plan, "systems.csv")] if plan else []))


class OrderColumnTests(ColumnCase):
    ROWS = "Database,,60,,o,c,v\nERP,Database,60,90,o,c,v\n"

    def head(self, depends="Depends on", rto="RTO"):
        return f"System,{depends},Start minutes,{rto},Owner,Check,Verifier\n"

    def test_known_columns_show_the_missed_target(self):
        code, out, _ = self.order(self.head() + self.ROWS)
        self.assertEqual(code, 1)
        self.assertIn("ERP: the target of 90 min cannot be met", out)
        self.assertNotIn("not used", out)

    def test_misnamed_depends_column(self):
        for name in ("Dependency", "Depends_on", "DependsOn", "Depends", "Depends on (systems)"):
            for extra in ((), ("--markdown",), ("--shutdown",)):
                code, out, _ = self.order(self.head(depends=name) + self.ROWS, *extra)
                self.assertEqual(code, 1, name)
                top = "\n".join(out.splitlines()[:6])
                self.assertIn("No 'Depends on' column was found", top)
                self.assertIn(f"Columns not used: '{name}'.", top)
                self.assertNotIn("VALID", out)
                self.assertNotIn("to spare", out)

    def test_misnamed_target_column(self):
        rows = "Database,,60,,o,c,v\nERP,Database,60,200,o,c,v\n"
        self.assertEqual(self.order(self.head() + rows)[0], 0)
        code, out, _ = self.order(self.head(rto="RTO (min)") + rows)
        self.assertEqual(code, 1)
        top = "\n".join(out.splitlines()[:4])
        self.assertIn("No 'RTO' column was found, so no recovery target was checked.", top)
        self.assertIn("Columns not used: 'RTO (min)'.", top)
        self.assertNotIn("no gaps found", out)

    def test_target_column_without_a_value(self):
        code, out, _ = self.order(self.head() + "Database,,60,,o,c,v\n")
        self.assertEqual(code, 1)
        self.assertIn("No system has a recovery target, so none was checked.", out)

    def test_harmless_extra_column_is_named_and_stays_valid(self):
        code, out, _ = self.order("System,Depends on,Start minutes,RTO,Owner,Check,Verifier,Rack No,\n"
                                  "A,,5,60,o,c,v,7,note\n")
        self.assertEqual(code, 0)
        self.assertIn("Columns not used: 'Rack No', column 9 (no heading).", out)

    def test_also_named_with_the_template_the_problems_and_a_file(self):
        text = self.head(depends="Dependency") + self.ROWS
        code, out, err = self.order(text, "--log-template")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("System,"))
        self.assertIn("No 'Depends on' column", err)
        self.assertIn("Columns not used: 'Dependency'.", err)
        code, out, _ = self.order("System,Depends on,Zone\nA,B,1\n")
        self.assertEqual(code, 2)
        self.assertIn("Columns not used: 'Zone'.", out)
        _, out, _ = self.order(text, "--output", self.dir / "o.txt")
        self.assertIn("No 'Depends on' column", out)

    def test_assumed_name_that_is_a_listed_system(self):
        text = self.head() + self.ROWS.replace("ERP,Database", "ERP,database")
        for name in ("database", "Data base", "DATA-BASE"):
            code, out, _ = self.order(text, "--assume-running", name, "--assume-running", "database")
            self.assertEqual(code, 2, name)
            self.assertIn(f"'{name}' is given to --assume-running but looks like 'Database' in the list.", out)

    def test_host_advice_does_not_lead_to_the_next_error(self):
        _, out, _ = self.order("System,Host\nESX01,\nApp,esx-01\n")
        self.assertIn("Did you mean 'ESX01'?", out)
        self.assertNotIn("--assume-running", out)


class ReportColumnTests(ColumnCase):
    def first(self, out):
        return out.splitlines()[0]

    def test_complete_log_is_clean(self):
        code, out, _ = self.report()
        self.assertEqual(code, 0)
        self.assertEqual(self.first(out), "RESULT: " + CLEAN)
        self.assertNotIn("not used", out)

    def test_every_needed_column_misnamed_or_absent(self):
        for column in ("Result", "Validated", "Verifier", "Actual end", "RTO", "RPO"):
            for new in ("Other name", None):
                code, out, err = self.report(drop={column: new})
                self.assertEqual((code, err), (2, ""), (column, new))
                self.assertIn(f"No '{column}' column was found", self.first(out))
                self.assertNotIn(CLEAN, out)
                self.assertEqual("Columns not used: 'Other name' (log.csv)." in out.splitlines()[1], new is not None)

    def test_failed_in_a_status_column(self):
        code, out, _ = self.report({"Result": "FAILED"}, drop={"Result": "Status"})
        self.assertEqual(code, 2)
        self.assertIn("Columns not used: 'Status' (log.csv).", out)
        self.assertNotIn("Met", out)

    def test_missed_target_still_wins(self):
        code, out, _ = self.report({"RTO": "20"}, drop={"Result": "Status"})
        self.assertEqual(code, 1)
        self.assertIn("ERP missed its 20 min", self.first(out))
        self.assertIn("No 'Result' column was found", self.first(out))

    def test_targets_may_come_from_the_system_list(self):
        plan = "System,Depends on,RTO,RPO\nERP,,120,60\n"
        self.assertEqual(self.report(plan=plan, drop={"RTO": None, "RPO": None})[0], 0)

    def test_misnamed_target_in_the_list_with_a_blank_one_in_the_log(self):
        code, out, _ = self.report({"RTO": ""}, plan="System,Depends on,RTO (min),RPO\nERP,,5,60\n")
        self.assertEqual(code, 2)
        self.assertIn("No 'RTO' column was found in systems.csv", self.first(out))
        self.assertIn("'RTO (min)' (systems.csv)", out)

    def test_target_left_blank_on_purpose_is_said(self):
        code, out, _ = self.report({"RPO": ""})
        self.assertEqual(code, 0)
        self.assertIn("No data loss target (RPO) is set, so none was checked.", self.first(out))

    def test_list_without_dependencies(self):
        plan = "System,Dependency,RTO\nNet,,\nERP,Net,120\n"
        _, out, _ = self.report(plan=plan)
        top = "\n".join(out.splitlines()[:4])
        self.assertIn("No 'Depends on' column was found in systems.csv", top)
        self.assertIn("'Dependency' (systems.csv)", top)
        self.assertIn("not known", out)
        code, _, err = self.report(plan=plan, extra=["--what-if", "ERP=5"])
        self.assertEqual(code, 3)
        self.assertIn("No 'Depends on' column", err)

    def test_written_report_says_it_on_screen_and_in_the_file(self):
        target = self.dir / "r.md"
        _, out, _ = self.report(drop={"Evidence": "Proof"}, extra=["--markdown", "--output", target])
        for text in (out, target.read_text(encoding="utf-8")):
            self.assertIn("Columns not used: 'Proof' (log.csv).", text)


class VerifierTests(ColumnCase):
    def test_validated_without_a_verifier_is_not_proven(self):
        for blank in ("", "-", "None", "n/a"):
            code, out, _ = self.report({"Verifier": blank})
            self.assertEqual(code, 2, blank)
            self.assertIn("Not proven: ERP. Validated, but no verifier named: ERP.", out.splitlines()[0])
            self.assertNotIn("Met", out)
            self.assertIn("ERP: record who verified it", out)


class EarlyStartTests(ColumnCase):
    def test_changing_the_early_system_itself_is_not_certain(self):
        head = "System,RTO,RPO,Actual start,Actual end,Validated,Last good copy,Verifier,Result\n"
        log = self.file(head + f"A,,,{DAY}09:00,{DAY}11:00,{DAY}11:00,,v,OK\n"
                               f"B,60,,{DAY}09:05,{DAY}09:15,{DAY}09:15,,v,OK\n", "log.csv")
        plan = self.file("System,Depends on\nA,\nB,A\n", "systems.csv")
        _, out, _ = self.run_main(dr_report.main, log, "--declared", "2026-11-14T09:00", "--tz=+03:00",
                                  "--systems", plan, "--what-if", "B=1")
        self.assertIn("Not certain, because of an early start", out)
        self.assertNotIn("Would meet the target", out)


if __name__ == "__main__":
    unittest.main()
