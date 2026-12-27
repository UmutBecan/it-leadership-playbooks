"""Unreliable wording: a negated, mixed or unclear subject stays visible and never gives exit 0."""
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_daily_check import TZ, TempCase, at, d, exp, msg, run

ALIVE = msg("2026-03-10T07:30", "heartbeat")      # keeps the export fresh, so exit 2 is not caused by its age
WATCH = [exp("monthly", name="beat", subject="heartbeat")]


def check(*subjects, day="2026-03-09", **kw):
    """Messages one hour apart from one sender; returns (result, screen)."""
    m = [msg(at(f"{day}T10:00") + timedelta(hours=i), s) if isinstance(s, str) else s for i, s in enumerate(subjects)]
    beats = [msg(datetime(2026, 1, 1, 7, tzinfo=TZ) + timedelta(days=i), "heartbeat") for i in range(69)]
    r = run(beats + m + [ALIVE], WATCH, **kw)
    return r, d.as_text(r)


class Recovery(unittest.TestCase):
    def test_baseline_is_quiet(self):
        self.assertEqual(check()[0]["code"], 0)

    def test_doubtful_recovery_closes_nothing(self):
        for bad, later in (
                ("Backup job failed", "Backup job not successful"), ("Backup job failed", "Backup job not passed"),
                ("Backup job failed", "Backup job never completed successfully"), ("Backup job failed", "Backup job success: false"),
                ("Backup job failed", "Backup job succeeded?"), ("Backup job failed", "Backup job completed with warnings"),
                ("Backup job failed", "Backup job partially successful"), ("Backup job failed", "Backup job will be fixed"),
                ("Backup job failed", "Backup job recovery failed"), ("Backup job failed", "FW: Backup job succeeded"),
                ("Backup job failed", "0 of 5 Backup job succeeded"),
                ("Backup job failed", "Backup job completed: 3 of 5"),
                ("Nightly sync failed", "Nightly sync not fixed"), ("Host web-01 unreachable", "Host web-01 not reachable"),
                ("DOWN: web-01", "web-01 is not online"), ("DOWN: web-01", "web-01 is no longer reachable"),
                ("DOWN: web-01", "web-01 isn't online"), ("DOWN: web-01", "web-01 could not be recovered"),
                ("DOWN: web-01", "web-01 recovered but down again"),
                ("Yedekleme başarısız", "Yedekleme başarılı değil"), ("Yedekleme başarısız", "Yedekleme başarılı olmadı"),
                ("Certificate srv-01 expires in 3 days", "Certificate srv-01 will be renewed"),
                ("Certificate srv-01 expires in 3 days", "Certificate srv-01 renewed in 5 days")):
            r, out = check(bad, later)
            self.assertEqual(r["code"], 1, later)
            self.assertFalse([p for p in r["problems"] if p["state"] == "closed"], later)

    def test_doubtful_recovery_alone_is_visible(self):
        for s in ("Backup job not successful", "Incident 12 not resolved", "web-01 is not online", "Yedekleme başarılı değil",
                  "Certificate srv-01 has not been renewed", "Certificate srv-01 must be renewed", "Database recovery failed", "Sertifika srv-01 yenilenmedi",
                  "Sorun çözülmedi",
                  "Backup finished: 3 of 5 jobs", "Disk full on srv-01", "Drive C: 97% full", "Only 3% free on srv-01",
                  "web-01 recovered, database down"):
            r, out = check(s)
            self.assertNotEqual(r["code"], 0, s)
            self.assertIn(s, out)

    def test_clean_recovery_still_closes(self):
        for bad, later in (("Backup job failed", "Backup job succeeded"), ("Backup job not successful", "Backup job successful"),
                           ("Backup job failed", "Backup job completed, no errors"), ("web-01 not responding", "Resolved: web-01 not responding"),
                           ("PROBLEM Service Alert: web-01/HTTP is CRITICAL", "RECOVERY Service Alert: web-01/HTTP is OK"),
                           ("Backup job failed", "Backup job completed, failed: 0"), ("web-01 is down", "web-01 is up"), ("[build] Run failed: sync #41", "[build] Run succeeded: sync #42")):
            r, out = check(bad, later)
            self.assertEqual((r["code"], r["problems"][0]["state"]), (0, "closed"), later)

    def test_other_machine_closes_nothing(self):
        for bad, later in (("Backup of VM 1001 failed", "Backup of VM 1002 succeeded"),
                           ("Backup of vm-100123 failed", "Backup of vm-100124 succeeded"),
                           ("DOWN: server #2", "UP: server #3"), ("DOWN: node a1b2c3d", "UP: node a1b2c3e")):
            r, _ = check(bad, later)
            self.assertEqual((r["code"], r["problems"][0]["state"]), (1, "open"), later)

    def test_merged_machines_are_named_on_screen(self):
        r, out = check("Backup failed on server 2", "Backup failed on server 3", "Backup failed on server 3")
        self.assertIn("open for: 2, 3", out)
        _, out = check("Backup failed on server 2", "Backup failed on server 3", "Backup succeeded on server 3")
        self.assertIn("1 of 2 items only; open for: 2", out)
        self.assertIn("open for: vm-100123, vm-100124", check("Copy vm-100123 failed", "Copy vm-100124 failed")[1])

    def test_negated_report_that_arrives(self):
        beats = [msg(datetime(2026, 1, 1, 7, tzinfo=TZ) + timedelta(days=i), "nightly report: completed") for i in range(69)]
        e = [exp(subject="nightly report*", arrival_is_enough="")]
        self.assertEqual(run(beats, e)["code"], 0)
        r = run(beats[:-1] + [msg("2026-03-10T07:00", "nightly report could not be created")], e)
        self.assertEqual((r["code"], [g["last"].subject for g in r["yourself"]]), (2, ["nightly report could not be created"]))

    def test_blank_keeps_the_next_word(self):
        self.assertEqual(d.Pattern("hata*lar*").blank("hatalar srv-01 x"), "srv-01 x")
        self.assertEqual(d.Pattern("a*b*").blank("a only"), "a only")


class Reports(unittest.TestCase):
    def test_monthly_without_a_day_is_judged(self):
        m = [msg(datetime(2025, 12, 1, 7, tzinfo=TZ) + timedelta(days=i), "x") for i in range(100)]
        m += [msg("2025-12-05T09:00", "report"), msg("2026-01-05T09:00", "report")]
        r = run(m, [exp("monthly")])["reports"][0]
        self.assertEqual((r["status"], [x[0] for x in r["missed"]]), ("MISSED", [date(2026, 2, 1)]))

    def test_old_failure_is_not_noise(self):
        r, out = check("Monthly payroll export failed", day="2026-03-05")
        self.assertEqual(r["code"], 2)
        self.assertLess(out.index("STILL OPEN"), out.index("Monthly payroll"))
        self.assertNotIn("REPEATED NOISE", out)

    def test_small_report_stays_for_three_days(self):
        days = [datetime(2026, 3, 1, 6, tzinfo=TZ) + timedelta(days=i) for i in range(10)]
        for small, code in ((8, 1), (3, 0)):
            r = run([msg(t, "report", size=5_000 if i == small else 100_000) for i, t in enumerate(days)], [exp(time="07:00")], days=9)
            self.assertEqual(r["code"], code)
        self.assertIn("2026-03-09 06:00", d.as_text(run([msg(t, "report", size=5_000 if i == 8 else 100_000)
                                                          for i, t in enumerate(days)], [exp(time="07:00")], days=9)))

    def test_replies_are_not_arrivals(self):
        days = [datetime(2026, 2, 3, 6, tzinfo=TZ) + timedelta(days=i) for i in range(33)]
        e = exp(subject="*nightly backup report*", time="07:00")
        for prefix in ("RE: ", "FW: ", "YNT: ", "İLT: ", "Automatic reply: ", "Otomatik yanıt: ", "Read: ", "[EXTERNAL] RE: "):
            m = [msg(t, "Nightly backup report") for t in days]
            m += [msg(f"2026-03-{i:02}T06:00", prefix + "Nightly backup report", sender="ann@example.com") for i in (8, 9, 10)]
            r = run(m, [e])
            self.assertEqual((r["reports"][0]["status"], r["code"]), ("STOPPED", 1), prefix)
            self.assertIn("not counted as arrivals: 3", d.as_text(r))
        m = [msg(at("2026-02-03T06:00") + timedelta(days=i), "FW: Nightly backup report") for i in range(36)]
        self.assertEqual(run(m, [exp(subject="fw: nightly*", time="07:00")])["reports"][0]["status"], "OK")

    def test_arrived_of_expected(self):
        days = [datetime(2026, 2, 3, 6, tzinfo=TZ) + timedelta(days=i) for i in range(36)]
        r = run([msg(t, "report") for t in days[:20] + days[21:]], [exp(time="07:00")])
        n = r["reports"][0]["judged"]
        self.assertIn(f"Expected reports: {n - 1} of {n} arrived, 1 missed", d.as_text(r))
        self.assertIn(f"arrived {n - 1} of {n}", d.as_text(r))
        self.assertIn(f"{n} of {n} arrived, 0 missed", d.as_text(run([msg(t, "report") for t in days], [exp(time="07:00")])))


class PipelineMail(TempCase):
    def test_one_pipeline_is_one_problem(self):
        r, out = check(*[f"[acme/shop] PR run failed: tests - {t} ({0xabc1234 + i:07x})" for i, t in enumerate(
            ("Fix login", "Add 3 pages", "Issue resolved", "Renewed look", "Quota 90%"))])
        self.assertEqual([p["count"] for p in r["problems"]], [5])

    def test_repositories_and_workflows_never_merge(self):
        heads = ("[acme/shop] PR run failed: tests", "[acme/shop.2] PR run failed: tests", "[acme/shop.3] PR run failed: tests",
                 "[other/shop] PR run failed: tests", "[acme/shop] PR run failed: tests 3.11", "[acme/shop] PR run failed: tests 3.12",
                 "[acme/shop] PR run failed: build - linux", "[acme/shop] PR run failed: build - windows",
                 "[acme/shop] PR run failed: job 100001", "[acme/shop] PR run failed: job 100002")
        r, _ = check(*[h + " - Fix (abc1234)" for h in heads])
        self.assertEqual(len(r["problems"]), len(heads))

    def test_other_change_does_not_close_it(self):
        r, _ = check("[acme/shop] PR run failed: tests - Fix login (abc1234)", "[acme/shop] PR run passed: tests - Add page (abc1235)")
        self.assertEqual(r["code"], 1)
        r, _ = check("[acme/shop] PR run failed: tests - Fix login (abc1234)", "[acme/shop] PR run passed: tests - Fix login (abc1235)")
        self.assertEqual(r["code"], 0)

    def test_key_only_on_alert_rows(self):
        with self.assertRaises(d.InputError):
            d.Rules(self.write("r.csv", 'class,group,pattern,key_until\nnotice,,x," - "\n'))
        rules = d.Rules(self.write("s.csv", 'class,group,pattern,key_until\nalert,job,broken*," | "\n'))
        r = run([msg("2026-03-09T10:00", "broken pump | a"), msg("2026-03-09T11:00", "broken pump | b")], rules=rules)
        self.assertEqual(len(r["problems"]), 1)


if __name__ == "__main__":
    unittest.main()
