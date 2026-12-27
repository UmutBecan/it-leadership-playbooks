"""dr_report.py: targets, evidence, time zones, what-if and bad input."""
import contextlib
import io
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kits" / "disaster-recovery-test"
TOOLS = KIT / "tools"
sys.path.insert(0, str(TOOLS))
import dr_order
import dr_report as r

SAMPLE = [TOOLS / "sample-dr-log.csv", "--declared", "2026-11-14T09:00", "--tz=+03:00"]
PLAN = ["--systems", TOOLS / "sample-systems.csv"]
HEAD = "System,RTO,RPO,Actual start,Actual end,Validated,Last good copy,Verifier,Result,Evidence,Entered at\n"
DAY = "2026-11-14 "


def run(*argv, main=r.main):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(a) for a in argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def cells(out, heading, system):
    """One Markdown table row, by section and system."""
    section = out.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]
    line = next(l for l in section.splitlines() if l.startswith(f"| {system} |"))
    return [c.strip() for c in line.strip("|").split("|")]


class LogCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def file(self, text, name="log.csv"):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def report(self, *lines, extra=(), declared="2026-11-14T09:00", tz="--tz=+03:00"):
        args = [self.file(HEAD + "\n".join(lines) + "\n"), "--declared", declared, "--markdown", *extra]
        return run(*args, *([tz] if tz else []))


class SampleTests(unittest.TestCase):
    def test_hand_calculated_result(self):
        code, out, _ = run(*SAMPLE, *PLAN, "--markdown")
        self.assertEqual(code, 1)
        self.assertIn("ERP missed its 120 min recovery target by 10 min. Not proven: Document archive.", out)
        self.assertEqual(cells(out, "Recovery time against target", "ERP")[1:],
                         ["120", "122", "130", "10 over", "Missed"])
        self.assertEqual(cells(out, "Recovery time against target", "Mail")[-1], "Met")
        self.assertEqual(cells(out, "Recovery time against target", "Document archive")[-1], "Not confirmed")
        self.assertEqual(cells(out, "Data loss against target", "Document archive")[2], "not measured")
        self.assertIn("Network and name service 35 > Directory 15 > Database 40 > ERP 40.", out)
        self.assertEqual(cells(out, "Where the time went", "Document archive")[1], "25")

    def test_what_if(self):
        _, out, _ = run(*SAMPLE, *PLAN, "--markdown", "--what-if", "Network and name service=10")
        self.assertEqual(cells(out, "What if", "ERP")[1:], ["120", "130", "105", "Would meet the target"])
        self.assertEqual(cells(out, "What if", "Document archive")[-1], "Still not confirmed")
        code, out, _ = run(*SAMPLE, *PLAN, "--markdown", "--what-if", "Mail=5")
        self.assertEqual(cells(out, "What if", "ERP")[2:], ["130", "130", "Would still miss the target"])
        self.assertEqual(code, 1)

    def test_what_if_without_change_reproduces_the_measured_times(self):
        _, out, _ = run(*SAMPLE, *PLAN, "--markdown", "--what-if", "Database=40")
        for name in ("Directory", "Database", "Mail", "ERP", "Document archive"):
            row = cells(out, "What if", name)
            self.assertEqual(row[2], row[3])

    def test_what_if_errors(self):
        for item, want in (("Network=10", "must be in the log"), ("ERP", "System name=minutes"),
                           ("ERP=-1", "is not a time"), ("erp=5", "Did you mean 'ERP'?")):
            code, _, err = run(*SAMPLE, *PLAN, "--what-if", item)
            self.assertEqual(code, 3, item)
            self.assertIn(want, err)
        self.assertEqual(run(*SAMPLE, "--what-if", "ERP=5")[0], 3)

    def test_example_file_is_current_output(self):
        want = (KIT / "example" / "report.md").read_text(encoding="utf-8")
        got = run(*SAMPLE, *PLAN, "--what-if", "Network and name service=10", "--markdown",
                  "--title", "Disaster recovery test report (invented example)")[1]
        self.assertEqual(got, want)


class ResultTests(LogCase):
    OK = f"A,60,10,{DAY}09:00,{DAY}09:20,{DAY}09:30,{DAY}08:55,v,OK,e,"

    def test_all_met(self):
        code, out, _ = self.report(self.OK)
        self.assertEqual(code, 0)
        self.assertIn("All targets were met and every system was validated.", out)

    def test_exactly_on_target_is_met(self):
        self.assertEqual(self.report(f"A,30,5,{DAY}09:00,{DAY}09:20,{DAY}09:30,{DAY}08:55,v,OK,e,")[0], 0)

    def test_up_without_validation_is_not_proven(self):
        code, out, _ = self.report(f"A,60,,{DAY}09:00,{DAY}09:20,,,v,OK,e,")
        self.assertEqual(code, 2)
        self.assertIn("nobody validated it", out)

    def test_late_and_not_validated_is_missed_by_at_least(self):
        code, out, _ = self.report(f"A,10,,{DAY}09:00,{DAY}09:20,,,v,OK,e,")
        self.assertEqual(code, 1)
        self.assertIn("by at least 10 min", out)

    def test_failed_and_skipped_stay_in_the_report(self):
        code, out, _ = self.report(self.OK, "B,60,,,,,,v,failed,,")
        self.assertEqual(code, 1)
        self.assertEqual(cells(out, "What was NOT confirmed", "B")[1][:20], "recorded as 'failed'")
        code, out, _ = self.report(self.OK, "B,60,,,,,,v,skipped,,")
        self.assertEqual(code, 2)
        self.assertIn("recorded as 'skipped'", out)

    def test_unclear_result_text_is_not_confirmed(self):
        self.assertEqual(self.report(self.OK.replace(",OK,", ",partly,"))[0], 2)

    def test_missing_copy_time_is_not_measured(self):
        code, out, _ = self.report(f"A,60,10,{DAY}09:00,{DAY}09:20,{DAY}09:30,,v,OK,e,")
        self.assertEqual(code, 2)
        self.assertEqual(cells(out, "Data loss against target", "A")[2:], ["not measured", "Not measured"])

    def test_data_loss_missed(self):
        self.assertEqual(self.report(self.OK.replace("08:55", "08:40"))[0], 1)

    def test_empty_log_and_no_targets_are_never_zero(self):
        self.assertEqual(self.report("")[0], 2)
        self.assertEqual(self.report(f"A,,,{DAY}09:00,{DAY}09:20,{DAY}09:30,,v,OK,e,")[0], 2)

    def test_system_missing_from_the_log(self):
        plan = self.file("System,Depends on,RTO\nA,,60\nB,A,60\n", "systems.csv")
        code, out, _ = self.report(self.OK, extra=["--systems", plan])
        self.assertEqual(code, 2)
        self.assertEqual(cells(out, "What was NOT confirmed", "B")[1], "not in the log")

    def test_target_changed_after_the_plan_is_reported(self):
        plan = self.file("System,RTO\nA,20\n", "systems.csv")
        code, out, _ = self.report(self.OK, extra=["--systems", plan])
        self.assertEqual(code, 1)
        self.assertIn("The system list is used.", out)

    def test_gaps_in_the_log(self):
        code, out, _ = self.report(f"A,60,10,{DAY}09:00,{DAY}09:20,{DAY}09:30,{DAY}08:55,,OK,,{DAY}12:00")
        self.assertEqual(code, 2)  # nobody is named who verified it
        self.assertIn("no verifier and no evidence recorded", out)
        self.assertIn("late entry, written 150 min after the event", out)

    def test_start_before_dependency_is_reported_and_kept_in_the_model(self):
        plan = self.file("System,Depends on\nA,\nB,A\n", "systems.csv")
        rows = (self.OK, f"B,60,,{DAY}09:25,{DAY}09:40,{DAY}09:45,,v,OK,e,")
        _, out, _ = self.report(*rows, extra=["--systems", plan, "--what-if", "A=20"])
        self.assertIn("B: started before A was ready.", out)
        self.assertEqual(cells(out, "What if", "B")[2:4], ["45", "35"])


class TimeTests(LogCase):
    def test_midnight(self):
        code, out, _ = self.report(
            "A,120,,2026-11-14 23:30,2026-11-15 00:20,2026-11-15 00:30,,v,OK,e,", declared="2026-11-14T23:00")
        self.assertEqual(code, 0)
        self.assertEqual(cells(out, "Recovery time against target", "A")[3], "90")

    def test_offsets_are_compared_as_moments(self):
        _, out, _ = self.report(
            "A,120,,2026-11-14 09:00+03:00,2026-11-14 07:00Z,2026-11-14 08:30+01:00,,v,OK,e,",
            declared="2026-11-14T09:00+03:00", tz=None)
        self.assertEqual(cells(out, "Recovery time against target", "A")[3], "90")

    def test_clock_changes(self):
        try:
            r.parse_zone("Europe/Berlin")
        except dr_order.InputError:
            self.skipTest("no time zone database on this machine")
        tz = "--tz=Europe/Berlin"
        for declared, end, want in (("2026-03-29T01:30", "2026-03-29 03:30", "60"),
                                    ("2026-10-25T01:30", "2026-10-25 03:30", "180")):
            _, out, err = self.report(f"A,600,,{declared},{end},{end},,v,OK,e,", declared=declared, tz=tz)
            self.assertEqual(cells(out, "Recovery time against target", "A")[3], want, err)
        for unclear in ("2026-10-25T02:30", "2026-03-29T02:30"):
            code, _, err = self.report("A,,,,,,,,,,", declared=unclear, tz=tz)
            self.assertEqual(code, 3)
            self.assertIn("twice or not at all", err)

    def test_no_time_zone_database(self):
        with mock.patch("zoneinfo.ZoneInfo", side_effect=KeyError("none")):
            code, _, err = self.report("A,,,,,,,,,,", tz="--tz=Europe/Istanbul")
            self.assertEqual(code, 3)
            self.assertIn("--tz=+03:00", err)
            self.assertEqual(r.parse_zone("-05:30").utcoffset(None), -timedelta(hours=5, minutes=30))

    def test_offset_is_required(self):
        code, _, err = self.report("A,,,,,,,,,,", tz=None)
        self.assertEqual(code, 3)
        self.assertIn("no UTC offset", err)

    def test_spreadsheet_dates(self):
        row = "A,60,,14.11.2026 09:00,14.11.2026 09:20,14.11.2026 09:30,,v,OK,e,"
        code, _, err = self.report(row)
        self.assertEqual(code, 3)
        self.assertIn("log.csv line 2, Actual start", err)
        self.assertEqual(self.report(row, extra=["--time-format", "%d.%m.%Y %H:%M"])[0], 0)
        self.assertEqual(self.report(f"A,60,,{DAY}9:00,{DAY}9:20,{DAY}9:30,,v,OK,e,")[0], 0)

    def test_bad_rows_name_the_line(self):
        good = ResultTests.OK
        for row, want in (
                (f"B,,,{DAY}09:10,{DAY}09:30,{DAY}09:20,,,,,", "line 3: Validated is before Actual end"),
                (f"B,,,{DAY}09:10,{DAY}09:05,,,,,,", "line 3: Actual end is before Actual start"),
                (f"B,,,{DAY}08:59,,,,,,,", "line 3: Actual start is before the declaration"),
                (f"B,,,,,,{DAY}09:01,,,,", "line 3: Last good copy is later"),
                ("B,,,14/11/2026,,,,,,,", "line 3, Actual start: cannot read"),
                ("B,,,2026-11-14,,,,,,,", "line 3, Actual start: cannot read"),
                ("B,soon,,,,,,,,,", "line 3, rto"),
                ("a,,,,,,,,,,", "looks like the same system")):
            code, _, err = self.report(good, row)
            self.assertEqual(code, 3, row)
            self.assertIn(want, err)


class TemplateTests(LogCase):
    def test_log_template_is_accepted_unchanged(self):
        log = self.dir / "dr-log.csv"
        self.assertEqual(run(TOOLS / "sample-systems.csv", "--log-template", "--output", log,
                             main=dr_order.main)[0], 1)
        code, out, err = run(log, "--declared", "2026-11-14T09:00Z", *PLAN)
        self.assertEqual((code, err), (2, ""))
        self.assertEqual(out.count("no end time; no validation"), 6)

    def test_sample_log_has_the_template_header(self):
        first = (TOOLS / "sample-dr-log.csv").read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first, ",".join(dr_order.LOG_HEADER))


if __name__ == "__main__":
    unittest.main()
