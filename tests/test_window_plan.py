import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kits" / "microsoft-365-weekend-migration" / "tools"
sys.path.insert(0, str(KIT))
import window_plan as w

MATRIX = ROOT / "templates" / "business-unit-tolerance-matrix.csv"
SAMPLE = KIT / "sample-mailboxes.csv"
START = datetime(2026, 11, 20, 18, 0)
END = datetime(2026, 11, 23, 6, 0)  # 60 h window


def row(rid, unit, mail=1.0, drive=0.0, items=100):
    return {"id": rid, "unit": unit, "mailbox_gb": mail, "items": items, "drive_gb": drive}


def plan(rows, **kw):
    args = dict(start=START, end=END, mail_rate=10.0, file_rate=10.0, concurrency=1,
                margin_pct=20.0, ttl_min=30.0, validation_min=240.0, rollback_min=60.0)
    args.update(kw)
    return w.build_plan(rows, w.read_tolerance(MATRIX), args["start"], args["end"],
                        args["mail_rate"], args["file_rate"], args["concurrency"],
                        args["margin_pct"], args["ttl_min"], args["validation_min"],
                        args["rollback_min"])


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = w.main(list(argv))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def cli_args(inventory, **over):
    a = {"--tolerance": str(MATRIX), "--window-start": "2026-11-20T18:00",
         "--window-end": "2026-11-23T06:00", "--mail-gb-per-hour": "10",
         "--files-gb-per-hour": "20", "--concurrency": "4", "--dns-ttl-min": "30",
         "--validation-min": "240", "--rollback-min": "60"}
    a.update(over)
    flat = [str(inventory)]
    for k, v in a.items():
        flat += [k, v]
    return flat


class PlanTests(unittest.TestCase):
    def test_matrix_example_prefix_and_columns(self):
        tol = w.read_tolerance(MATRIX)
        self.assertEqual(tol["hr"]["tier"], 2)
        self.assertEqual(tol["hr"]["wave"], 1)
        self.assertEqual(tol["field operations"]["max_outage_h"], 0.0)

    def test_priority_then_size_order(self):
        # HR is wave 1, Finance wave 2 (both T2); biggest item first inside a unit.
        p = plan([row("user-001", "Finance", 5), row("user-002", "HR", 1), row("user-003", "HR", 9)])
        self.assertEqual([b["business_unit"] for b in p["batches"]], ["HR", "Finance"])
        self.assertEqual(p["batches"][0]["end"], "2026-11-20T19:00:00")  # 10 GB at 10 GB/h from 18:00
        self.assertEqual(p["batches"][1]["start"], "2026-11-20T19:00:00")

    def test_strict_late_wave_unit_runs_last(self):
        p = plan([row("user-001", "HR", 1), row("user-002", "Field operations", 1)])
        self.assertEqual([b["business_unit"] for b in p["batches"]],
                         ["HR", "Field operations"])  # wave 1 (T2) before wave 3 (T0)

    def test_deterministic(self):
        rows = [row(f"user-{i:03d}", "HR" if i % 2 else "Finance", i % 5 + 1) for i in range(20)]
        self.assertEqual(plan(rows, concurrency=3), plan(list(reversed(rows)), concurrency=3))

    def test_go_no_go_time(self):
        p = plan([row("user-001", "HR", 10)])
        # window end 06:00 minus rollback 60 min minus TTL 30 min
        self.assertEqual(p["latest_go_no_go"], "2026-11-23T04:30:00")

    def test_fits(self):
        p = plan([row("user-001", "HR", 10)])  # 1 h of transfer
        self.assertEqual(p["verdict"], w.FITS)
        self.assertEqual(p["warnings"], [])

    def test_at_risk_when_slack_below_margin(self):
        # window 60 h, validation 4 h, rollback+TTL 1.5 h -> 54.5 h left; 50 h of transfer leaves 4.5 h < 10 h margin
        p = plan([row("user-001", "HR", 500)])
        self.assertEqual(p["transfer_hours"], 50.0)
        self.assertEqual(p["verdict"], w.AT_RISK)

    def test_does_not_fit_when_data_too_large(self):
        p = plan([row("user-001", "HR", 1000), row("user-002", "HR", 1000)], concurrency=1)
        self.assertEqual(p["verdict"], w.NO_FIT)
        self.assertLess(p["slack_hours"], 0)

    def test_single_mailbox_exceeds_window(self):
        p = plan([row("user-001", "HR", 5), row("user-002", "HR", 2000)], concurrency=4)
        self.assertEqual(p["verdict"], w.NO_FIT)
        self.assertTrue(any("user-002 alone needs" in x for x in p["warnings"]))

    def test_window_shorter_than_validation_and_rollback(self):
        p = plan([row("user-001", "HR", 1)], end=datetime(2026, 11, 20, 21, 0))  # 3 h < 4 + 1 + 0.5
        self.assertEqual(p["verdict"], w.NO_FIT)
        self.assertTrue(any("shorter than validation" in x for x in p["warnings"]))

    def test_unit_missing_from_matrix_is_scheduled_last_and_flagged(self):
        p = plan([row("user-001", "Unlisted Unit", 1), row("user-002", "HR", 1)])
        self.assertEqual(p["batches"][-1]["business_unit"], "Unlisted Unit")
        self.assertFalse(p["batches"][-1]["in_tolerance_matrix"])
        self.assertEqual(p["verdict"], w.AT_RISK)
        self.assertTrue(any("not in the tolerance matrix" in x for x in p["warnings"]))

    def test_rollback_exposure_vs_max_outage(self):
        p = plan([row("user-001", "Finance", 1)], rollback_min=120)  # 2.5 h > Finance 2 h
        self.assertEqual(p["verdict"], w.AT_RISK)
        self.assertTrue(any("Finance" in x and "maximum outage" in x for x in p["warnings"]))

    def test_concurrency_shares_aggregate_rate(self):
        one = plan([row("user-001", "HR", 10), row("user-002", "HR", 10)], concurrency=1)
        two = plan([row("user-001", "HR", 10), row("user-002", "HR", 10)], concurrency=2)
        self.assertEqual(one["transfer_hours"], two["transfer_hours"])  # same aggregate throughput

    def test_zero_and_negative_throughput_rejected(self):
        for bad in (0, -5):
            with self.assertRaises(w.PlanError):
                plan([row("user-001", "HR")], mail_rate=bad)
            with self.assertRaises(w.PlanError):
                plan([row("user-001", "HR")], file_rate=bad)

    def test_empty_rows_rejected(self):
        with self.assertRaises(w.PlanError):
            plan([])

    def test_window_end_before_start_rejected(self):
        with self.assertRaises(w.PlanError):
            plan([row("user-001", "HR")], end=START)


class InputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_header_only_csv_is_rejected(self):
        p = self.write("empty.csv", "id,business_unit,mailbox_gb,items,drive_gb\n")
        with self.assertRaises(w.PlanError):
            w.read_inventory(p)

    def test_missing_column_and_bad_number(self):
        with self.assertRaises(w.PlanError):
            w.read_inventory(self.write("a.csv", "id,business_unit\nuser-001,HR\n"))
        with self.assertRaises(w.PlanError):
            w.read_inventory(self.write("b.csv", "id,business_unit,mailbox_gb,items,drive_gb\nuser-001,HR,-1,1,0\n"))

    def test_duplicate_id_rejected(self):
        text = "id,business_unit,mailbox_gb,items,drive_gb\nuser-001,HR,1,1,0\nuser-001,HR,1,1,0\n"
        with self.assertRaises(w.PlanError):
            w.read_inventory(self.write("d.csv", text))

    def test_comment_lines_skipped(self):
        text = "# note\nid,business_unit,mailbox_gb,items,drive_gb\nuser-001,HR,1,1,0\n"
        self.assertEqual(len(w.read_inventory(self.write("c.csv", text))), 1)


class CliTests(unittest.TestCase):
    def test_exit_codes(self):
        code, out, _ = run_cli(*cli_args(SAMPLE))
        self.assertEqual((code, out.splitlines()[0]), (0, "VERDICT: FITS"))
        code, out, _ = run_cli(*cli_args(SAMPLE, **{"--mail-gb-per-hour": "1", "--files-gb-per-hour": "1"}))
        self.assertEqual((code, out.splitlines()[0]), (2, "VERDICT: DOES NOT FIT"))
        code, out, _ = run_cli(*cli_args(SAMPLE, **{"--mail-gb-per-hour": "8", "--files-gb-per-hour": "16"}))
        self.assertEqual((code, out.splitlines()[0]), (1, "VERDICT: AT RISK"))

    def test_json_and_markdown(self):
        code, out, _ = run_cli(*cli_args(SAMPLE), "--json")
        data = json.loads(out)
        self.assertEqual((code, data["verdict"]), (0, "FITS"))
        self.assertEqual(data["batches"][0]["business_unit"], "HR")
        code, out, _ = run_cli(*cli_args(SAMPLE), "--markdown")
        self.assertIn("| # | Business unit |", out)

    def test_bad_throughput_is_input_error(self):
        code, _, err = run_cli(*cli_args(SAMPLE, **{"--mail-gb-per-hour": "0"}))
        self.assertEqual(code, 3)
        self.assertIn("greater than zero", err)

    def test_missing_required_option_is_input_error(self):
        code, _, _ = run_cli(str(SAMPLE), "--tolerance", str(MATRIX))
        self.assertEqual(code, 3)

    def test_missing_file_is_input_error(self):
        code, _, err = run_cli(*cli_args(SAMPLE.with_name("nope.csv")))
        self.assertEqual(code, 3)


if __name__ == "__main__":
    unittest.main()
