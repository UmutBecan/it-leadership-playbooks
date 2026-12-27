"""dr_order.py: the start rule matches the target check, hosts by near name, mixed encodings."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kits" / "disaster-recovery-test"
TOOLS = KIT / "tools"
sys.path.insert(0, str(TOOLS))
import dr_order as d

SAMPLE = TOOLS / "sample-systems.csv"
HEAD = "System,Owner,Depends on,Check,Verifier,Start minutes,RTO\n"
WAVE_RULE = "Start a wave only after every check in the wave before it has passed."
SYSTEM_RULE = ("Start a system when everything it depends on has passed its check. "
               "A wave lists systems that can start together.")


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = d.main([str(a) for a in argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class FileCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def file(self, text, encoding="utf-8", name="systems.csv"):
        path = self.dir / name
        path.write_bytes(text.encode(encoding))
        return path


class StartRuleTests(FileCase):
    SLOW_MAIL = HEAD + ("Net,o,,c,v,20,\nDir,o,Net,c,v,15,\nDB,o,Dir,c,v,40,\n"
                        "Mail,o,Dir,c,v,200,8h\nERP,o,DB,c,v,40,120\n")

    def test_a_slow_neighbour_does_not_hold_up_the_printed_order(self):
        code, out, _ = run(self.file(self.SLOW_MAIL))
        self.assertEqual(code, 0)
        self.assertIn(SYSTEM_RULE, out)
        self.assertNotIn(WAVE_RULE, out)
        self.assertIn("ERP: target 120 min, chain 115 min, 5 min to spare on paper.", out)

    def test_shutdown_rule_follows_dependencies_too(self):
        _, out, _ = run(SAMPLE, "--shutdown")
        self.assertIn("Stop a system when everything that depends on it is down.", out)

    def test_serial_order_is_checked_against_the_target(self):
        code, out, _ = run(SAMPLE, "--max-parallel", "1")
        self.assertEqual(code, 1)
        self.assertIn(WAVE_RULE, out)
        self.assertIn("ERP: the target of 120 min cannot be met in this order, with at most 1 at a time. "
                      "It is usable after 160 min at the earliest.", out)
        self.assertNotIn("ERP: target 120 min", out)
        self.assertIn("Document archive: target 240 min, usable after 120 min in this order, "
                      "120 min to spare on paper.", out)

    def test_limit_with_wave_rule_counts_the_slow_neighbour(self):
        _, out, _ = run(self.file(self.SLOW_MAIL), "--max-parallel", "2")
        self.assertIn("It is usable after 275 min at the earliest.", out)

    def test_limit_that_limits_nothing_changes_nothing(self):
        self.assertEqual(run(SAMPLE, "--max-parallel", "6"), run(SAMPLE))

    def test_unknown_minutes_in_an_earlier_wave(self):
        path = self.file(HEAD + "A,o,,c,v,,\nB,o,,c,v,10,60\n")
        self.assertIn("B: target 60 min, chain 10 min", run(path)[1])
        _, out, _ = run(path, "--max-parallel", "1")
        self.assertIn("B: the target of 60 min cannot be checked. Minutes are missing for: A.", out)
        self.assertNotIn("to spare", out)


class HostTests(FileCase):
    HOSTS = "System,Host,Depends on\nESX01,,\nApp,esx01,\nWeb,ESX-01,\n"

    def test_near_host_names_are_problems(self):
        code, out, _ = run(self.file(self.HOSTS))
        self.assertEqual(code, 2)
        self.assertIn("Line 3: 'App' runs on host 'esx01', which is not in the list. Did you mean 'ESX01'?", out)
        self.assertIn("Line 4: 'Web' runs on host 'ESX-01'", out)

    def test_another_host_can_be_assumed_running(self):
        path = self.file("System,Host\nESX01,\nApp,ESX02\n")
        code, out, _ = run(path)
        self.assertEqual(code, 2)
        self.assertIn("--assume-running", out)
        code, out, _ = run(path, "--assume-running", "ESX02")
        self.assertEqual(code, 1)
        self.assertNotIn("not in the list", out)

    def test_unlisted_host_is_a_gap(self):
        code, out, _ = run(self.file("System,Host\nApp,Rack nine\nWeb,Rack nine\nDB,-\n"))
        self.assertEqual(code, 1)
        self.assertIn("Host 'Rack nine' is not in the list, so it is not part of this order. "
                      "It runs: App, Web.", out)
        self.assertNotIn("'-'", out)

    def test_exact_host_still_comes_first(self):
        systems, _ = d.read_systems(self.file("System,Host\nApp,ESX01\nESX01,\n"))
        self.assertEqual(d.waves(d.graph(systems)), [["ESX01"], ["App"]])


class EncodingTests(FileCase):
    TEXT = "System,Depends on\nDizin \u0130\u015f,\nERP,Dizin \u0130\u015f\n"

    def test_utf8_wins_over_the_named_encoding(self):
        for encoding in ("utf-8", "utf-8-sig", "cp1254", "utf-16"):
            rows, _ = d.read_systems(self.file(self.TEXT, encoding), "cp1254")
            self.assertEqual([r["name"] for r in rows], ["Dizin \u0130\u015f", "ERP"], encoding)

    def test_named_utf16_without_a_mark(self):
        rows, _ = d.read_systems(self.file(self.TEXT, "utf-16-le"), "utf-16-le")
        self.assertEqual(rows[1]["deps"], ["Dizin \u0130\u015f"])


class DocumentTests(unittest.TestCase):
    def test_example_states_the_plan_overruns_correctly(self):
        text = (KIT / "example" / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("the only one that ran over its plan", text)
        self.assertIn("the only step on the ERP path that ran over its plan", text)

    def test_case_study_opening(self):
        text = (ROOT / "case-studies" / "01-disaster-recovery-test.md").read_text(encoding="utf-8")
        self.assertIn("Written from my own experience of full failover and fail-back testing. No organization, "
                      "supplier or system is described; the examples are generic.", text)


if __name__ == "__main__":
    unittest.main()
