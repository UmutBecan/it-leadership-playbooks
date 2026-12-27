"""dr_report.py: early starts in the what-if, broken targets, missing verifiers, mixed files."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "kits" / "disaster-recovery-test" / "tools"
sys.path.insert(0, str(TOOLS))
import dr_report as r

SAMPLE = [TOOLS / "sample-dr-log.csv", "--declared", "2026-11-14T09:00", "--tz=+03:00",
          "--systems", TOOLS / "sample-systems.csv", "--markdown"]
HEAD = "System,RTO,RPO,Actual start,Actual end,Validated,Last good copy,Verifier,Result,Evidence,Entered at\n"
DAY = "2026-11-14 "


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = r.main([str(a) for a in argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def cells(out, heading, system):
    section = out.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]
    line = next(l for l in section.splitlines() if l.startswith(f"| {system} |"))
    return [c.strip() for c in line.strip("|").split("|")]


class LogCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def file(self, text, name="log.csv", encoding="utf-8"):
        path = self.dir / name
        path.write_bytes(text.encode(encoding))
        return path

    def report(self, *lines, plan=None, extra=()):
        args = [self.file(HEAD + "\n".join(lines) + "\n"), "--declared", "2026-11-14T09:00", "--tz=+03:00",
                "--markdown", *extra]
        return run(*args, *(["--systems", self.file(plan, "systems.csv")] if plan else []))


class EarlyStartTests(LogCase):
    PLAN = "System,Depends on\nA,\nB,A\nC,B\nD,\n"
    A = f"A,,,{DAY}09:00,{DAY}11:00,{DAY}11:00,,v,OK,e,"
    B = f"B,200,,{DAY}09:05,{DAY}09:15,{DAY}09:15,,v,OK,e,"
    C = f"C,200,,{DAY}09:15,{DAY}09:25,{DAY}09:25,,v,OK,e,"
    D = f"D,200,,{DAY}09:00,{DAY}09:10,{DAY}09:10,,v,OK,e,"

    def test_no_negative_time_and_no_promise(self):
        _, out, _ = self.report(self.A, self.B, self.C, self.D, plan=self.PLAN, extra=["--what-if", "A=10"])
        for name in "BC":
            row = cells(out, "What if", name)
            self.assertGreaterEqual(float(row[3]), 0)
            self.assertEqual(row[4], "Not certain, because of an early start")
        self.assertIn("B started before A was ready", out)
        self.assertEqual(cells(out, "What if", "D")[4], "Would meet the target")

    def test_a_change_elsewhere_keeps_the_measured_time(self):
        _, out, _ = self.report(self.A, self.B, self.C, self.D, plan=self.PLAN, extra=["--what-if", "D=20"])
        self.assertEqual(cells(out, "What if", "B")[2:], ["15", "15", "Would meet the target"])
        self.assertNotIn("Not certain", out)

    def test_missed_target_is_not_called_fixed(self):
        late = f"B,100,,{DAY}10:50,{DAY}11:10,{DAY}11:10,,v,OK,e,"
        _, out, _ = self.report(self.A, late, plan="System,Depends on\nA,\nB,A\n", extra=["--what-if", "A=10"])
        self.assertNotIn("Decide whether to make this change", out)
        self.assertIn("B: shorten its path", out)


class BrokenTargetTests(unittest.TestCase):
    def test_met_target_that_the_change_breaks(self):
        _, out, _ = run(*SAMPLE, "--what-if", "Mail=500")
        self.assertEqual(cells(out, "What if", "Mail")[1:], ["240", "75", "550", "Would miss the target"])
        self.assertEqual(cells(out, "What if", "ERP")[-1], "Would still miss the target")
        self.assertIn("This change would break a target that was met: Mail, 550 min against 240.", out)

    def test_decision_names_the_broken_target(self):
        _, out, _ = run(*SAMPLE, "--what-if", "Network and name service=10", "--what-if", "Mail=500")
        action = next(l for l in out.splitlines() if l.startswith("| Decide whether"))
        self.assertIn("Mail would then miss its target.", action)


class VerifierTests(LogCase):
    ROW = f"A,60,10,{DAY}09:00,{DAY}09:20,{DAY}09:30,{DAY}08:55,,OK,,"

    def test_first_line_names_systems_without_a_verifier(self):
        _, out, _ = self.report(self.ROW)
        first = next(l for l in out.splitlines() if l.startswith("**Result"))
        self.assertIn("Validated, but no verifier named: A.", first)
        self.assertNotIn("every system was validated", first)
        self.assertIn("A: record who verified it", out)

    def test_also_next_to_a_missed_target(self):
        code, out, _ = self.report(self.ROW.replace("A,60", "A,20"))
        self.assertEqual(code, 1)
        first = next(l for l in out.splitlines() if l.startswith("**Result"))
        self.assertIn("missed its 20 min", first)
        self.assertIn("Validated, but no verifier named: A.", first)


class FileTests(LogCase):
    LOG = HEAD + f"\u0130\u015f,60,,{DAY}09:00,{DAY}09:20,{DAY}09:30,,v,OK,e,\n"

    def test_cp1254_log_with_utf8_system_list(self):
        for encoding in ("utf-8", "utf-8-sig"):
            code, _, err = run(self.file(self.LOG, encoding="cp1254"), "--declared", "2026-11-14T09:00",
                               "--tz=+03:00", "--encoding", "cp1254", "--systems",
                               self.file("System,RTO\n\u0130\u015f,60\n", "systems.csv", encoding))
            self.assertEqual((code, err), (0, ""), encoding)

    def test_unlisted_host_is_noted(self):
        row = VerifierTests.ROW.replace(",,OK,,", ",v,OK,e,")
        _, out, _ = self.report(row, plan="System,Host\nESX01,\nA,esx01\n")
        self.assertIn("A runs on host esx01, which is not in the system list; waiting times do not include it. "
                      "Did you mean 'ESX01'?", out)


if __name__ == "__main__":
    unittest.main()
