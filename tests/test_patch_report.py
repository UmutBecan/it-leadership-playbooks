"""Merge, judgement and output of kits/patch-evidence/tools/patch_report.py."""
import contextlib
import csv
import io
import re
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "kits" / "patch-evidence"
sys.path.insert(0, str(KIT / "tools"))
import patch_report as p

NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
TODAY = NOW.date()
FRESH = "2026-12-26T05:00:00Z"
NA = ("not applicable", "", "")
LIMITS = {"max_package_list_age_days": 7, "max_days_pending_security": 14, "max_days_pending_restart": 7,
          "max_report_age_days": 7, "days_to_send_report": 5}


def policy(**over):
    d = dict(numbers=dict(LIMITS), minimum={"windows 20348": (5000, date(2026, 12, 8))},
             support_ends={"debian 12": date(2028, 6, 30), "debian 9": date(2022, 6, 30)}, old_libraries=True)
    return p.Policy(**{**d, **over})


def report(checks, host="srv1", at=FRESH):
    return p.Evidence(host, p.parse_utc(at), checks, f"{host}.csv")


def windows(host="srv1", at=FRESH, **over):
    c = {"os_family": ("read", "windows", ""), "os_name": ("read", "Windows Server", ""),
         "os_release": ("read", "windows 20348", ""), "os_revision": ("read", "5000", ""),
         "last_start": ("read", FRESH, ""), "last_update": ("read", FRESH, ""), "restart_file_rename": ("no", "", "")}
    c.update({k: ("no", "", "") for k in p.RESTART_SIGNALS["windows"]})
    return report({**c, **over}, host, at)


def linux(host="srv1", at=FRESH, **over):
    c = {"os_family": ("read", "linux", ""), "os_name": ("read", "Debian", ""), "os_release": ("read", "debian 12", ""),
         "container": ("no", "", ""), "last_start": ("read", FRESH, ""), "last_update": ("read", FRESH, ""),
         "package_lists_updated": ("read", FRESH, ""), "security_list_date": ("read", FRESH, ""),
         "pending_updates": ("read", "0", ""), "pending_security_updates": ("read", "0", ""),
         "restart_since": NA}
    c.update({k: ("no", "", "") for k in p.RESTART_SIGNALS["linux"]})
    return report({**c, **over}, host, at)


def row(e, server=None, before=None, pol=None):
    return p.build_row(server or p.Server("srv1", "Team"), e, pol or policy(), NOW, before)


class Judge(unittest.TestCase):
    def test_current_hosts_are_compliant(self):
        self.assertEqual(row(windows()).status, p.OK)
        self.assertEqual(row(linux()).status, p.OK)

    def test_windows_revision_below_equal_above(self):
        for revision, want in (("4999", p.BEHIND), ("5000", p.OK), ("5001", p.OK)):
            self.assertEqual(row(windows(os_revision=("read", revision, ""))).status, want)

    def test_due_date_counts_from_the_minimum_revision_date(self):
        r = row(windows(os_revision=("read", "1", "")))
        self.assertEqual(r.due, date(2026, 12, 22))
        self.assertTrue(p.overdue(r, TODAY))

    def test_release_missing_from_policy_is_not_compliant(self):
        self.assertEqual(row(windows(os_release=("read", "windows 99999", ""))).status, p.UNKNOWN)
        self.assertEqual(row(linux(os_release=("read", "debian 99", ""))).status, p.UNKNOWN)

    def test_ended_support_is_behind_even_without_updates(self):
        self.assertEqual(row(linux(os_release=("read", "debian 9", ""))).status, p.BEHIND)

    def test_every_needed_check_unknown_missing_or_odd_is_never_compliant(self):
        for make in (windows, linux):
            good = make().checks
            for check in good:
                if check in ("os_name", "last_start", "last_update", "restart_file_rename", "restart_since", "container"):
                    continue
                for bad in ((p.UNKNOWN, "", "denied"), None, ("maybe", "", ""), NA):
                    c = dict(good)
                    if bad:
                        c[check] = bad
                    else:
                        del c[check]
                    with self.subTest(system=make.__name__, check=check, bad=bad):
                        self.assertEqual(row(report(c)).status, p.UNKNOWN)

    def test_restart_signals(self):
        for make in (windows, linux):
            for check in p.RESTART_SIGNALS[make.__name__]:
                self.assertEqual(row(make(**{check: ("yes", "", "x")})).status, p.RESTART, check)

    def test_file_renames_are_shown_but_not_judged(self):
        r = row(windows(restart_file_rename=("yes", "", "")))
        self.assertEqual(r.status, p.OK)
        self.assertIn("file renames", r.notes[0])

    def test_security_updates_are_behind_other_updates_are_a_note(self):
        self.assertEqual(row(linux(pending_updates=("read", "3", ""))).status, p.OK)
        r = row(linux(pending_updates=("read", "3", ""), pending_security_updates=("read", "1", "openssl")))
        self.assertEqual((r.status, r.reasons), (p.BEHIND, ["1 security update pending (openssl)"]))
        self.assertEqual(r.notes, ["2 other updates pending"])

    def test_stale_lists_do_not_prove_no_updates(self):
        old = ("read", "2026-11-01T00:00:00Z", "")
        self.assertEqual(row(linux(package_lists_updated=old)).status, p.UNKNOWN)
        self.assertEqual(row(linux(security_list_date=old)).status, p.UNKNOWN)
        r = row(linux(package_lists_updated=old, pending_security_updates=("read", "2", "")))
        self.assertEqual(r.status, p.BEHIND)
        self.assertTrue(r.unknown)

    def test_kernel_not_applicable_only_in_a_container(self):
        self.assertEqual(row(linux(restart_kernel=NA)).status, p.UNKNOWN)
        self.assertEqual(row(linux(restart_kernel=NA, container=("yes", "lxc", ""))).status, p.OK)

    def test_old_libraries_can_be_left_out_by_policy_and_that_is_disclosed(self):
        e = linux(restart_old_libraries=(p.UNKNOWN, "", "run as root"))
        pol = policy(old_libraries=False)
        r = row(e, pol=pol)
        self.assertEqual(r.status, p.OK)
        self.assertIn("not judged", r.notes[0])
        rep = p.build_report([p.Server("srv1")], pol, [e], [], NOW)
        self.assertTrue(any("does not judge services" in x for x in p.unproven(rep)))

    def test_old_and_future_reports(self):
        self.assertEqual(row(windows(at="2026-12-19T00:00:00Z")).status, p.OLD)
        self.assertEqual(row(windows(at="2027-01-30T00:00:00Z")).status, p.UNKNOWN)

    def test_restart_wait_counts_from_the_signal(self):
        r = row(linux(restart_kernel=("yes", "", ""), restart_since=("read", "2026-12-10T00:00:00Z", "")))
        self.assertEqual(r.due, date(2026, 12, 17))


class Exceptions(unittest.TestCase):
    weak = {"os_revision": ("read", "1", "")}

    def server(self, until):
        return p.Server("srv1", "Team", "high", "Vendor", until)

    def test_valid_until_and_including_the_last_day(self):
        self.assertEqual(row(windows(**self.weak), self.server(TODAY)).status, p.EXCEPTION)

    def test_expired_counts_as_behind(self):
        r = row(windows(**self.weak), self.server(TODAY - timedelta(days=1)))
        self.assertEqual((r.status, r.expired), (p.BEHIND, True))
        r = row(windows(restart_windows_update=("yes", "", "")), self.server(TODAY - timedelta(days=1)))
        self.assertEqual(r.status, p.BEHIND)

    def test_exception_does_not_hide_silence_or_unknown(self):
        s = self.server(TODAY + timedelta(days=9))
        self.assertEqual(row(None, s).status, p.MISSING)
        self.assertEqual(row(windows(os_revision=(p.UNKNOWN, "", "")), s).status, p.UNKNOWN)
        self.assertEqual(row(windows(), s).status, p.OK)


class Merge(unittest.TestCase):
    def build(self, names, evidence, bad=(), previous=None):
        return p.build_report([p.Server(n, "Team") for n in names], policy(), evidence, list(bad), NOW, previous)

    def test_missing_host_is_shown_and_lowers_the_percentage(self):
        rep = self.build(["srv1", "srv2"], [windows()])
        self.assertEqual([r.status for r in rep.rows], [p.MISSING, p.OK])
        self.assertIn("1 of 2 expected servers is proven compliant (50%)", p.lead(rep))

    def test_unexpected_host_is_listed_but_not_counted(self):
        rep = self.build(["srv1"], [windows(), windows("ghost", os_revision=("read", "1", ""))])
        self.assertEqual((len(rep.rows), rep.extra[0].server.name, rep.exit_code), (1, "ghost", 1))
        self.assertIn("NOT ON THE SERVER LIST", p.render_markdown(rep))

    def test_short_and_full_names_match_case_does_not_matter(self):
        self.assertEqual(self.build(["SRV1.example.org"], [windows()]).rows[0].status, p.OK)
        self.assertEqual(self.build(["srv1"], [windows("Srv1.example.org")]).rows[0].status, p.OK)
        rep = self.build(["srv1.a.example"], [windows("srv1.b.example")])
        self.assertEqual((rep.rows[0].status, len(rep.extra)), (p.MISSING, 1))

    def test_newest_duplicate_wins_and_is_disclosed(self):
        rep = self.build(["srv1"], [windows(os_revision=("read", "1", ""), at="2026-12-25T00:00:00Z"), windows()])
        self.assertEqual(rep.rows[0].status, p.OK)
        self.assertTrue(any("2 reports found" in x for x in p.unproven(rep)))

    def test_same_time_different_content_is_unknown(self):
        rep = self.build(["srv1"], [windows(os_revision=("read", "1", "")), windows()])
        self.assertEqual(rep.rows[0].status, p.UNKNOWN)

    def test_exit_codes(self):
        weak = windows("srv2", os_revision=("read", "1", ""))
        self.assertEqual(self.build(["srv1"], [windows()]).exit_code, 0)
        self.assertEqual(self.build(["srv1", "srv2"], [windows()]).exit_code, 2)
        self.assertEqual(self.build(["srv1", "srv2", "srv3"], [windows(), weak]).exit_code, 1)
        self.assertEqual(self.build(["srv1"], [windows()], bad=["x.csv: empty"]).exit_code, 2)

    def test_percentage_is_rounded_down_for_compliant(self):
        self.assertEqual(p.percent(9999, 10000, True), "99.9%")
        self.assertEqual(p.percent(2, 3, True), "66.6%")
        self.assertEqual(p.percent(3, 3, True), "100%")


class Files(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def file(self, name, text, encoding="utf-8"):
        f = self.dir / name
        f.parent.mkdir(exist_ok=True)
        f.write_text(text, encoding=encoding)
        return f

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = p.main([str(a) for a in args])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_server_list_accepts_other_name_columns_and_semicolons(self):
        self.assertEqual(p.read_servers(self.file("a.csv", "ComputerName;Owner\nsrv1;Team\n", "utf-8-sig"))[0],
                         p.Server("srv1", "Team"))

    def test_bad_server_lists(self):
        for text in ("name\n", "x,y\n1,2\n", "name\nsrv1\nSRV1\n", "name,exception_reason\nsrv1,why\n",
                     "name,exception_reason,exception_expires\nsrv1,why,31.12.2026\n", "name,exception_expires\nsrv1,2027-01-01\n"):
            with self.subTest(text), self.assertRaises(p.ReportError):
                p.read_servers(self.file("s.csv", text))

    def test_bad_policies(self):
        base = "setting,applies_to,value\n" + "".join(f"{k},,{v}\n" for k, v in LIMITS.items())
        self.assertEqual(p.read_policy(self.file("p.csv", base)).numbers, LIMITS)
        for more in ("max_days_pending_restart,,9\n", "typo,,1\n", "minimum_revision,20348,5\n",
                     "support_ends,debian 12,soon\n", "check_old_libraries,,maybe\n"):
            with self.subTest(more), self.assertRaises(p.ReportError):
                p.read_policy(self.file("p.csv", base + more))
        with self.assertRaises(p.ReportError):
            p.read_policy(self.file("p.csv", "setting,applies_to,value\nmax_report_age_days,,7\n"))

    def test_empty_broken_and_utf16_evidence(self):
        head = "host,collected_utc,collector,check,result,value,detail\n"
        self.file("ev/empty.csv", "")
        self.file("ev/noise.csv", "ssh: connection refused\n")
        self.file("ev/ok.csv", head + f"srv1,{FRESH},x,os_family,read,linux,\n", "utf-16")
        found, bad = p.read_evidence_dir(self.dir / "ev")
        self.assertEqual(([e.host for e in found], len(bad)), (["srv1"], 2))

    def test_two_answers_for_one_check_become_unknown(self):
        head = "host,collected_utc,collector,check,result,value,detail\n"
        line = f"srv1,{FRESH},x,restart_flag,"
        e = p.read_evidence(self.file("e.csv", head + line + "yes,,\n" + line + "no,,\n"))[0]
        self.assertEqual(e.checks["restart_flag"][0], p.UNKNOWN)

    def test_input_errors_return_3(self):
        ex = KIT / "example"
        self.assertEqual(self.run_tool(ex / "evidence")[0], 3)
        code, _, err = self.run_tool(self.dir / "none", "--servers", ex / "servers.csv", "--policy", ex / "policy.csv")
        self.assertEqual((code, "folder not found" in err), (3, True))
        code, _, err = self.run_tool(ex / "evidence", "--servers", ex / "servers.csv", "--policy", ex / "policy.csv",
                                     "--previous", ex / "previous-result.csv", "--date", "2026-11-27", "--out-dir", self.dir)
        self.assertEqual((code, "is not before" in err), (3, True))

    def test_committed_example_is_what_the_tool_writes(self):
        ex = KIT / "example"
        code, _, _ = self.run_tool(ex / "evidence", "--servers", ex / "servers.csv", "--policy", ex / "policy.csv",
                                   "--previous", ex / "previous-result.csv", "--date", "2026-12-27", "--out-dir", self.dir)
        self.assertEqual(code, 1)
        for f in sorted((ex / "report").iterdir()):
            self.assertEqual((self.dir / f.name).read_text(encoding="utf-8"), f.read_text(encoding="utf-8"), f.name)
        with open(self.dir / "patch-report-2026-12-27.csv", encoding="utf-8", newline="") as fh:
            self.assertEqual({r["status"] for r in csv.DictReader(fh)}, set(p.STATUSES))


class Previous(unittest.TestCase):
    def before(self, **status):
        day = date(2026, 11, 27)
        return {k: {"host": k, "status": s, "report_date": day, "status_since": None if s == p.OK else day,
                    "open_since": None if s == p.OK else date(2026, 10, 27)} for k, s in status.items()}

    def test_changes(self):
        prev = self.before(a=p.BEHIND, b=p.OK, c=p.MISSING, d=p.EXCEPTION, gone=p.BEHIND)
        weak = {"os_revision": ("read", "1", "")}
        rep = p.build_report([p.Server(x) for x in "abcde"], policy(),
                             [windows("a"), windows("b", **weak), windows("d", **weak), windows("e")], [], NOW, prev)
        got = {c[1]: (c[0], c[4]) for c in p.changes(rep)}
        self.assertEqual(got, {"a": ("fixed", ""), "b": ("new", "since this report"), "c": ("still open", "61 days"),
                               "d": ("exception ended", "61 days"), "e": ("added", ""), "gone": ("removed from list", "")})

    def test_restart_in_between_starts_a_new_wait(self):
        sig = {"restart_windows_update": ("yes", "", "")}
        prev = self.before(srv1=p.RESTART)["srv1"]
        self.assertEqual(row(windows(last_start=("read", "2026-12-20T00:00:00Z", ""), **sig), before=prev).since, TODAY)
        self.assertEqual(row(windows(last_start=("read", "2026-11-01T00:00:00Z", ""), **sig), before=prev).since,
                         date(2026, 11, 27))


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.seen = []

    def handle_starttag(self, tag, attrs):
        self.seen.append((tag, dict(attrs)))


class Output(unittest.TestCase):
    def setUp(self):
        self.evil = '<script>alert(1)</script>|=1+1 [x](y)'
        servers = [p.Server("=cmd()", self.evil, "high"), p.Server("srv1", "+Team", "", self.evil, date(2027, 1, 1))]
        e = windows(os_revision=("read", "1", ""), os_name=("read", self.evil, ""))
        self.rep = p.build_report(servers, policy(), [e], [self.evil], NOW)

    def test_html_escapes_and_loads_nothing(self):
        text = p.render_html(self.rep)
        t = Tags()
        t.feed(text)
        names = {tag for tag, _ in t.seen}
        self.assertFalse(names & {"script", "link", "img", "iframe", "a"})
        for _, attrs in t.seen:
            self.assertFalse({"src", "href", "onload", "onclick"} & set(attrs))
        self.assertNotRegex(text, r"url\(|@import|gradient|https?://")
        self.assertIn("&lt;script&gt;", text)

    def test_markdown_escapes(self):
        text = p.render_markdown(self.rep)
        self.assertNotIn("<script", text)
        self.assertIn(r"\|=1+1 \[x\](y)", text)
        self.assertEqual(p.md("a@b"), "a&#64;b")

    def test_csv_has_no_formula_cells(self):
        for r in csv.reader(io.StringIO(p.render_csv(self.rep))):
            for c in r:
                self.assertNotIn(c[:1] or "x", "=+-@")

    def test_status_is_text_plus_a_different_shape(self):
        self.assertEqual(len(set(p.SHAPE.values())), len(p.STATUSES))
        self.assertEqual(len(set(p.ICON.values())), len(p.STATUSES))
        for s in p.STATUSES:
            self.assertRegex(p.html_status(s), re.escape(s) + "</span>")

    def test_text_contrast_is_at_least_7(self):
        def light(c):
            v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
            return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
        for name, c in p.PALETTE.items():
            for key in c.keys() - {"bg"}:
                a, b = sorted((light(c["bg"]), light(c[key])))
                self.assertGreaterEqual((b + 0.05) / (a + 0.05), 3 if key == "line" else 7, (name, key))


if __name__ == "__main__":
    unittest.main()
