"""patch_report.py must not call a host compliant on mixed, broken or ageing evidence."""
import contextlib
import io
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from test_patch_report import KIT, LIMITS, NOW, TODAY, linux, p, policy, row, windows

HEAD = "host,collected_utc,collector,check,result,value,detail\n"
OPEN = {"pending_updates": ("read", "5", "openssl"), "pending_security_updates": ("read", "5", "openssl")}


def read(value, detail=""):
    return ("read", value, detail)


def build(names, evidence, bad=(), previous=None, pol=None):
    return p.build_report([p.Server(n, "Team") for n in names], pol or policy(), evidence, list(bad), NOW, previous)


def previous(status=p.BEHIND, day=date(2026, 11, 27), opened=date(2026, 9, 28), **more):
    return {"host": "srv1", "status": status, "report_date": day, "status_since": day, "open_since": opened, **more}


class OneNameTwoMachines(unittest.TestCase):
    def test_two_full_names_for_one_short_name(self):
        e = [linux("web-01.dmz.example", at="2026-12-25T00:00:00Z", **OPEN), linux("web-01.lab.example")]
        rep = build(["web-01"], e)
        r = rep.rows[0]
        self.assertEqual((r.status, rep.exit_code), (p.UNKNOWN, 2))
        for text in ("web-01.dmz.example", "web-01.lab.example", p.BEHIND):
            self.assertIn(text, r.reason)
        self.assertIn("full name", r.step)

    def test_short_name_and_one_full_name_are_still_one_host(self):
        rep = build(["web-01"], [linux("web-01", at="2026-12-25T00:00:00Z"), linux("web-01.lab.example")])
        self.assertEqual(rep.rows[0].status, p.OK)

    def test_clean_clone_does_not_hide_the_original(self):
        quiet = {"last_update": read("2026-12-01T00:00:00Z"), "last_start": read("2026-12-01T00:00:00Z")}
        early = "2026-12-26T04:00:00Z"
        for name, a, b in (
                ("pending fell without an installation", {**quiet, **OPEN}, quiet),
                ("kernel changed without a restart", {**quiet, "kernel_running": read("6.1.0-9-amd64")},
                 {**quiet, "kernel_running": read("6.1.0-41-amd64")}),
                ("release changed without an installation", {**quiet, "os_release": read("debian 9")}, quiet),
                ("last start went back", {**quiet, "last_start": read("2026-12-20T00:00:00Z")}, quiet),
                ("last update went back", {**quiet, "last_update": read("2026-12-20T00:00:00Z")}, quiet)):
            with self.subTest(name):
                r = build(["srv1"], [linux(at=early, **a), linux(**b)]).rows[0]
                self.assertEqual(r.status, p.UNKNOWN)
                self.assertIn("one machine", r.reason)

    def test_the_same_server_after_patching_is_compliant(self):
        old = {"last_update": read("2026-12-01T00:00:00Z"), "last_start": read("2026-12-01T00:00:00Z")}
        new = {"last_update": read("2026-12-26T04:30:00Z"), "last_start": read("2026-12-26T04:40:00Z")}
        a = linux(at="2026-12-26T04:00:00Z", kernel_running=read("6.1.0-9-amd64"), **old, **OPEN)
        self.assertEqual(build(["srv1"], [a, linux(kernel_running=read("6.1.0-41-amd64"), **new)]).rows[0].status, p.OK)
        a = windows(at="2026-12-26T04:00:00Z", os_revision=read("1"), **old)
        self.assertEqual(build(["srv1"], [a, windows(**new)]).rows[0].status, p.OK)

    def test_a_known_problem_stays_visible(self):
        quiet = {"last_update": read("2026-12-01T00:00:00Z"), "kernel_running": read("a")}
        r = build(["srv1"], [linux(at="2026-12-26T04:00:00Z", **quiet),
                             linux(**{**quiet, "kernel_running": read("b"), "last_start": read("2026-12-01T00:00:00Z")}, **OPEN)]).rows[0]
        self.assertEqual(r.status, p.BEHIND)
        self.assertTrue(any("one machine" in x for x in r.unknown))


class BrokenFiles(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def rows(self, text, name="srv1-new.csv", evidence=None, servers=("srv1",)):
        (self.dir / name).write_bytes(text if isinstance(text, bytes) else text.encode())
        bad = p.read_evidence_dir(self.dir)[1]
        self.assertEqual(len(bad), 1)
        self.rep = build(servers, [linux()] if evidence is None else evidence, bad)
        return self.rep.rows[0]

    def test_newest_file_broken_older_file_good(self):
        r = self.rows(HEAD + 'srv1,2026-12-26T06:00:00Z,x,os_family,read,linux,\nsrv1,2026-12-26T06:00:00Z,x,os_name,read,"Deb')
        self.assertEqual(r.status, p.UNKNOWN)
        self.assertIn("srv1-new.csv", r.reason)
        self.assertIn("1 evidence file could not be used", p.lead(self.rep))

    def test_broken_file_that_is_older_than_the_good_one(self):
        r = self.rows(HEAD + 'srv1,2026-12-20T06:00:00Z,x,os_family,read,"lin')
        self.assertEqual((r.status, self.rep.exit_code), (p.OK, 2))
        self.assertIn("could not be used", p.lead(self.rep))

    def test_name_from_the_file_name_when_the_file_is_empty(self):
        self.assertEqual(self.rows("", "srv1.csv").status, p.UNKNOWN)
        self.assertEqual(self.rows("", "srv1.csv", evidence=[]).status, p.MISSING)
        self.assertIn("srv1.csv", self.rep.rows[0].reason)

    def test_date_in_the_file_name_counts(self):
        self.assertEqual(self.rows("", "srv1-2026-11-01.csv").status, p.OK)
        (self.dir / "srv1-2026-11-01.csv").unlink()
        self.assertEqual(self.rows("", "srv1-2026-12-27.csv").status, p.UNKNOWN)

    def test_cut_off_name_is_not_taken_for_another_server(self):
        r = self.rows(HEAD + "srv1", "x.csv")
        self.assertEqual(r.status, p.OK)

    def test_only_a_broken_file(self):
        r = self.rows(HEAD + 'srv1,2026-12-26T06:00:00Z,x,os_family,read,"lin', evidence=[])
        self.assertEqual(r.status, p.UNKNOWN)
        self.assertIn("srv1-new.csv", r.reason)

    def test_text_that_is_not_utf8_stops_with_a_hint(self):
        f = self.dir / "s.csv"
        for data in ("name,owner\nsrv1,Şule Işık\n".encode("cp1254"), "name\nsrv1\n".encode("utf-16")[:-1]):
            f.write_bytes(data)
            with self.assertRaisesRegex(p.ReportError, "CSV UTF-8"):
                p.read_servers(f)
        f.unlink()
        r = self.rows((HEAD + "srv1,2026-12-26T06:00:00Z,x,os_name,read,Işık,\n").encode("cp1254"))
        self.assertEqual(r.status, p.UNKNOWN)

    def test_result_csv_opens_in_excel_with_accents(self):
        ex = KIT / "example"
        (self.dir / "s.csv").write_text("name,owner\nweb-01,Şule Işık\n", encoding="utf-8")
        args = [str(ex / "evidence"), "--servers", str(self.dir / "s.csv"), "--policy", str(ex / "policy.csv"),
                "--out-dir", str(self.dir)]
        with contextlib.redirect_stdout(io.StringIO()):
            p.main(args + ["--date", "2026-12-27"])
            result = self.dir / "patch-report-2026-12-27.csv"
            self.assertTrue(result.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertEqual(p.main(args + ["--date", "2026-12-28", "--previous", str(result)]), 1)   # hosts outside the list need work


class Clock(unittest.TestCase):
    def test_a_gap_does_not_reset_the_due_date(self):
        for gap in p.UNPROVEN:
            r = row(linux(**OPEN), before=previous(gap))
            self.assertEqual((r.open_since, r.due), (date(2026, 9, 28), date(2026, 10, 12)), gap)
            self.assertTrue(p.overdue(r, TODAY))

    def test_restart_after_a_gap(self):
        wait = {"restart_kernel": ("yes", "", "x")}
        r = row(linux(last_start=read("2026-08-01T00:00:00Z"), **wait), before=previous(p.MISSING))
        self.assertEqual(r.due, date(2026, 10, 5))
        r = row(linux(last_start=read("2026-12-20T00:00:00Z"), **wait), before=previous(p.MISSING))
        self.assertEqual(r.due, TODAY + timedelta(days=7))    # it did restart; a new wait


class UnlabelledUpdates(unittest.TestCase):
    old = read("2026-09-01T00:00:00Z")

    def test_old_image_with_other_updates_is_behind(self):
        r = row(linux(last_update=self.old, pending_updates=read("40", "curl, vim and 38 more")))
        self.assertEqual(r.status, p.BEHIND)
        self.assertIn("40 other updates pending and no package change for 117 days, limit 60", r.reason)
        self.assertEqual(r.due, date(2026, 11, 14))

    def test_old_image_without_pending_updates_is_not_proven(self):
        r = row(linux(last_update=self.old))
        self.assertEqual(r.status, p.UNKNOWN)
        self.assertIn("no package change for 117 days", r.reason)
        self.assertIn("package sources", r.step)

    def test_unreadable_last_change_is_not_proven(self):
        r = row(linux(last_update=(p.UNKNOWN, "", "no logs")))
        self.assertEqual((r.status, r.notes), (p.UNKNOWN, []))
        self.assertEqual(row(windows(last_update=(p.UNKNOWN, "", "no logs"))).status, p.OK)

    def test_limit_boundary(self):
        for days, want in ((60, p.OK), (61, p.UNKNOWN)):
            at = (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
            self.assertEqual(row(linux(last_update=read(at))).status, want, days)

    def test_other_updates_age_across_reports(self):
        e = linux(pending_updates=read("2", "curl, vim"))
        first = row(e)
        self.assertEqual((first.status, first.others), (p.OK, {"curl": date(2026, 12, 26), "vim": date(2026, 12, 26)}))
        r = row(e, before=previous(p.OK, other_updates={"curl": date(2026, 11, 1), "gone": date(2026, 1, 1)}))
        self.assertEqual((r.status, r.others), (p.BEHIND, {"curl": date(2026, 11, 1), "vim": date(2026, 12, 26)}))
        self.assertIn("curl", r.reason)
        r = row(e, before=previous(p.OK, other_updates={"curl": date(2026, 12, 1)}))
        self.assertEqual(r.status, p.OK)

    def test_security_updates_are_not_counted_twice(self):
        r = row(linux(pending_updates=read("2", "curl, openssl; kept back: curl"), pending_security_updates=read("1", "openssl")))
        self.assertEqual(list(r.others), ["curl"])

    def test_age_survives_a_missing_report_and_the_csv(self):
        seen = {"curl": date(2026, 11, 1)}
        self.assertEqual(row(None, before=previous(p.MISSING, other_updates=seen)).others, seen)
        rep = build(["srv1"], [linux(pending_updates=read("1", "curl"))])
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "r.csv"
            f.write_text(p.render_csv(rep), encoding="utf-8")
            got = p.read_previous(f, TODAY + timedelta(days=30))["srv1"]
            self.assertEqual(got["other_updates"], {"curl": date(2026, 12, 26)})
            f.write_text(p.render_csv(rep).replace("curl 2026", "curl soon"), encoding="utf-8")
            with self.assertRaises(p.ReportError):
                p.read_previous(f, TODAY + timedelta(days=30))

    def test_previous_result_without_the_column_still_works(self):
        got = p.read_previous(KIT / "example" / "previous-result.csv", TODAY)
        self.assertEqual(got["web-01"]["other_updates"], {})

    def test_limits_are_on_by_default_and_switching_off_is_disclosed(self):
        base = "setting,applies_to,value\n" + "".join(f"{k},,{v}\n" for k, v in LIMITS.items())
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.csv"
            f.write_text(base, encoding="utf-8")
            pol = p.read_policy(f)
            self.assertEqual((pol.max_change, pol.max_other), (60, 45))
            f.write_text(base + "max_days_since_last_change,,off\nmax_days_pending_other,,30\n", encoding="utf-8")
            pol = p.read_policy(f)
            self.assertEqual((pol.max_change, pol.max_other), (None, 30))
            f.write_text(base + "max_days_pending_other,,never\n", encoding="utf-8")
            with self.assertRaises(p.ReportError):
                p.read_policy(f)
        rep = build(["srv1"], [linux(last_update=self.old)], pol=policy(max_change=None))
        self.assertEqual(rep.rows[0].status, p.OK)
        self.assertTrue(any("max_days_since_last_change" in x for x in p.unproven(rep)))

    def test_missing_label_is_disclosed(self):
        text = " ".join(p.unproven(build(["srv1"], [linux()])))
        self.assertIn("later regular update", text)
        self.assertNotIn("later regular update", " ".join(p.unproven(build(["srv1"], [windows()]))))


class RestartStep(unittest.TestCase):
    def test_services_are_named(self):
        r = row(linux(restart_old_libraries=("yes", "", "cron.service nginx.service")))
        self.assertEqual(r.reason, "restart services: cron.service, nginx.service (they still run replaced files)")
        self.assertEqual(r.step, "Restart these services: cron.service, nginx.service. The machine can stay up. Then send a new report")

    def test_kernel_needs_the_machine(self):
        r = row(linux(restart_kernel=("yes", "", "running 1, installed 2"), restart_old_libraries=("yes", "", "cron.service")))
        self.assertIn("restart the machine: kernel (running 1, installed 2)", r.reason)
        self.assertIn("restart services: cron.service", r.reason)
        self.assertEqual(r.step, "Restart the machine in an agreed window (this also restarts the services), then send a new report")

    def test_what_cannot_be_restarted_alone_needs_the_machine(self):
        for name in ("systemd", "dbus.service", "user@1000.service"):
            r = row(linux(restart_old_libraries=("yes", "", f"cron.service {name}")))
            self.assertTrue(r.step.startswith("Restart the machine"), r.step)
            self.assertIn(name, r.step)

    def test_programs_without_a_service(self):
        r = row(linux(restart_old_libraries=("yes", "", "cron.service python3 and 4 more")))
        self.assertIn("Restart these services: cron.service", r.step)
        self.assertIn("programs that belong to no service: python3", r.step)
        self.assertIn("4 more", r.step)

    def test_container_is_called_a_container(self):
        r = row(linux(container=("yes", "lxc", ""), restart_kernel=("not applicable", "", ""), restart_flag=("yes", "", "libc6")))
        self.assertIn("restart the container: restart-required flag (libc6)", r.reason)
        self.assertTrue(r.step.startswith("Restart the container"))

    def test_behind_and_restart(self):
        r = row(linux(restart_old_libraries=("yes", "", "cron.service"), **OPEN))
        self.assertEqual(r.step, "Install the missing updates, restart these services: cron.service, then send a new report")
        r = row(linux(restart_kernel=("yes", "", "x"), **OPEN))
        self.assertEqual(r.step, "Install the missing updates, restart the machine, then send a new report")


class Small(unittest.TestCase):
    def test_percent_edges(self):
        self.assertEqual(p.percent(1, 3000), "<0.1%")
        self.assertEqual(p.percent(2999, 3000), ">99.9%")
        self.assertEqual(p.percent(1, 3000, True), "<0.1%")
        self.assertEqual((p.percent(0, 3000), p.percent(3000, 3000)), ("0%", "100%"))

    def test_unknown_icon_has_no_question_mark(self):
        self.assertNotIn("a2 2 0 1 1", p.ICON[p.UNKNOWN])


if __name__ == "__main__":
    unittest.main()
