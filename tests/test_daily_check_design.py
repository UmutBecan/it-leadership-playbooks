"""The design rule: what the tool does not recognise is listed under READ YOURSELF, and is never exit 0."""
import csv
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_daily_check import EXP_HEAD, KIT, TZ, TempCase, cli, d, exp, msg, run
from test_daily_check_wording import check


def body(subject, text, hour=10, sender="Monitor <monitor@example.com>"):
    return msg(f"2026-03-09T{hour:02}:00", subject, text=text, sender=sender)


def subjects(r):
    return [g["last"].subject for g in r["yourself"]]


class Unknown(unittest.TestCase):
    def test_no_word_list_is_needed(self):
        for s in ("Backup did not run on srv-01", "Backup task Daily on NAS01 was cancelled", "Backup skipped on srv-01",
                  "Backup job stopped on srv-01", "Yedekleme alınamadı", "Yedekleme iptal edildi",
                  "SQL01 yedeklemesi gerçekleştirilemedi", "Sunucuya erişim sağlanamıyor", "Disk dolmak üzere",
                  "You are out of storage", "Volume 1 on NAS01 is running out of space", "RAID degraded on NAS01", "UPS on battery",
                  "Your subscription has been suspended", "Licence key is no longer valid", "Licence ends on 2026-03-12",
                  "Action required: renew your certificate before 2026-03-12", "Upgrade to 2.0 failed", "\u274c Backup", "..."):
            r, out = check(s)
            self.assertEqual((r["code"], subjects(r)), (2, [s]), s)
            self.assertTrue(out.startswith("DAILY CHECK: NOT PROVEN"), s)
            self.assertLess(out.index("READ YOURSELF"), out.index(s))

    def test_a_good_word_alone_is_not_trusted(self):
        for s in ("Backup completed, vault sealed", "Backup completed with exceptions", "Backup finished: 3 of 5 jobs",
                  "Backup to disk completed: 100%", "Resolved: disk full", "Backup job succeeded"):
            r, _ = check(s)
            self.assertEqual((r["code"], subjects(r)), (2, [s]), s)

    def test_good_and_bad_word_in_one_recovery(self):
        r, _ = check("Backup job failed", "Backup job recovered, failed")
        self.assertEqual((r["code"], r["problems"][0]["state"]), (1, "open"))
        self.assertEqual(check("Backup job failed", "Backup job failed: resolved")[0]["code"], 0)
        self.assertEqual(check("Backup job failed", "Backup job 40% completed")[0]["code"], 1)

    def test_groups_newest_first_and_fifteen_on_screen(self):
        r, out = check(*[f"Notice {chr(65 + i)}{chr(65 + i)} ticket {n}" for n in (100, 200) for i in range(9)],
                       *[f"Memo {chr(65 + i)}{chr(65 + i)}" for i in range(9)], day="2026-03-08")
        self.assertEqual([g["count"] for g in r["yourself"]], [1] * 9 + [2] * 9)
        self.assertEqual(subjects(r)[:2], ["Memo II", "Memo HH"])
        self.assertEqual(out.count(" line: "), 15)
        self.assertIn("and 3 more", out)
        self.assertIn("Notice AA", d.as_text(r, full=True))

    def test_senders_are_never_merged(self):
        r, _ = check(body("Monthly note", ""), body("Monthly note", "", sender="b@example.com"))
        self.assertEqual(len(r["yourself"]), 2)


class Silence(TempCase):
    def day(self, *rows, rules_extra=(), out=()):
        ex = self.write("e.csv", EXP_HEAD + "Beat,,heartbeat: ok,daily,,,0,Lead,,\n")
        text = "date,from,subject\n" + "".join(f"2026-03-{i:02}T04:00Z,m@example.com,heartbeat: ok\n" for i in range(1, 11))
        with open(self.dir / "m.csv", "w", encoding="utf-8", newline="") as f:
            f.write(text)
            csv.writer(f).writerows([(f"2026-03-09T{10 + i}:00Z", s, t) for i, (s, t) in enumerate(rows)])
        rules = self.write("r.csv", (KIT / "rules.csv").read_text(encoding="utf-8") + "".join(x + "\n" for x in rules_extra))
        return cli(self.dir / "m.csv", "--expected", ex, "--rules", rules, "--as-of", "2026-03-10T05:00", "--tz", "UTC", *out)

    def lines(self, out):
        return [x.split(" line: ")[1] for x in out.splitlines() if x.lstrip().startswith("line: ")]

    def test_the_printed_line_silences_the_group_and_nothing_else(self):
        self.assertEqual(self.day()[0], 0)
        for s in ("What is new in March", "Ticket #4812 opened, priority 2", 'He said "go", twice', "a|b * c", "50% off! 2026-03-01",
                  "=SUM(1) report", "\u2705 Copy", "Backup job completed", "Report 12:30 (9c1caaf)", "İşlem özeti: şube"):
            code, out, _ = self.day(("News <news@example.net>", s))
            self.assertEqual((code, len(self.lines(out))), (2, 1), s)
            line = self.lines(out)
            code, out, _ = self.day(("News <news@example.net>", s), rules_extra=line)
            self.assertEqual(code, 0, (s, line, out))
            for other in (s + " vault sealed", "Not " + s):
                self.assertNotEqual(self.day(("News <news@example.net>", other), rules_extra=line)[0], 0, other)
            self.assertEqual(self.day(("Other <x@example.org>", s), rules_extra=line)[0], 2, s)

    def test_a_number_is_kept_until_it_changes(self):
        one = self.lines(self.day(("a@example.com", "5 of 5 disks fine"))[1])
        self.assertIn("5 of 5 disks fine", one[0])
        self.assertEqual(self.day(("a@example.com", "0 of 5 disks fine"), rules_extra=one)[0], 2)
        two = self.lines(self.day(("a@example.com", "Ticket 41 of 90 closed"), ("a@example.com", "Ticket 42 of 90 closed"))[1])
        self.assertIn("ticket # of 90 closed", two[0])
        self.assertEqual(self.day(("a@example.com", "Ticket 43 of 90 closed"), rules_extra=two)[0], 0)

    def test_a_whole_sender_never_hides_an_alarm(self):
        wide = ["info,,news@example.net,,,"]
        self.assertEqual(self.day(("news@example.net", "Anything"), rules_extra=wide)[0], 0)
        for s in ("Backup failed", "Weekly note expires on 2026-03-12", "Disk full on srv-01"):
            self.assertNotEqual(self.day(("news@example.net", s), rules_extra=wide)[0], 0, s)
        self.assertEqual(self.day(rules_extra=["info,,,weekly note *,,"])[0], 3)      # no pattern that is wider than it looks

    def test_no_line_is_offered_that_would_be_too_wide(self):
        for sender, s in (("news@example.net", ""), ("news@example.net", "..."), ("", "Hello")):
            code, out, _ = self.day((sender, s))
            self.assertEqual((code, self.lines(out)), (2, ["no exact line is possible for this subject"]))

    def test_only_the_same_subject_stays_quiet(self):
        for s, others in (("Licence expires 2026-12-12", ("Licence expires 2026-03-12", "Licence expires 2026-12-12, revoked")),
                          ("Quota <90% used", ("Quota >90% used", "Quota <91% used")), ("Token expires at 10:00", ("Token expires at 11:00",))):
            code, out, _ = self.day(("a@example.com", s), ("a@example.com", s))
            self.assertEqual((code, len(self.lines(out))), (1, 1), s)
            line = self.lines(out)
            self.assertEqual(self.day(("a@example.com", s), rules_extra=line)[0], 0, s)
            for other in others:
                self.assertEqual(self.day(("a@example.com", other), rules_extra=line)[0], 1, other)

    def test_files_hold_every_group(self):
        rows = [("a@example.com", f"Memo {chr(65 + i // 5)}{chr(97 + i % 5)}x") for i in range(12)]
        rows += [(f"{c}@example.com", "Other") for c in "bc"]
        _, out, _ = self.day(*rows, out=("--csv", self.dir / "o.csv", "--markdown", self.dir / "o.md"))
        with open(self.dir / "o.csv", encoding="utf-8-sig", newline="") as f:
            got = [r for r in csv.DictReader(f) if r["section"] == "read yourself"]
        self.assertEqual(len(got), 14)
        self.assertTrue(all(r["line"].startswith("info,,") and r["sender"] for r in got))
        self.assertIn(got[0]["line"], (self.dir / "o.md").read_text(encoding="utf-8"))


class ListedReport(unittest.TestCase):
    def report(self, last, **kw):
        m = [msg(datetime(2026, 2, 1, 6, tzinfo=TZ) + timedelta(days=i), "Nightly copy report: completed, 0 failed") for i in range(37)]
        return run(m + [msg("2026-03-10T06:00", last)], [exp(subject="nightly copy report*", time="07:00", **kw)])

    def test_state_must_be_stated(self):
        self.assertEqual(self.report("Nightly copy report 2026-03-10: completed", arrival_is_enough="")["code"], 0)
        for end in ("", " - cancelled", " - skipped", " - job was stopped", " - 0 files copied", " completed, 2 VMs skipped",
                    ": not completed yet", " could not be created", ": partially completed"):
            r = self.report("Nightly copy report" + end, arrival_is_enough="")
            self.assertEqual(r["reports"][0]["status"], "OK")
            self.assertNotEqual(r["code"], 0, end)

    def test_arrival_is_enough(self):
        r = self.report("Nightly copy report", arrival_is_enough="yes")
        self.assertEqual((r["code"], r["yourself"]), (0, []))
        self.assertIn("Accepted on arrival alone, the subject states no result: Report (1).", d.as_text(r))
        self.assertEqual(self.report("Nightly copy report 2026-03-10 06:00", arrival_is_enough="yes")["code"], 0)
        self.assertEqual(self.report("Nightly copy report: failed", arrival_is_enough="yes")["code"], 1)    # a known state still counts
        for end in (" - cancelled", " - skipped", " - job was stopped", " - 0 files copied", ": completed, disk dead", ": not run"):
            r = self.report("Nightly copy report" + end, arrival_is_enough="yes")
            self.assertEqual((r["code"], subjects(r)), (2, ["Nightly copy report" + end]))
        with self.assertRaises(d.InputError):
            exp(arrival_is_enough="maybe")


class SameItem(unittest.TestCase):
    def pair(self, bad, bad_text, good, good_text):
        r, _ = check(body(bad, bad_text), body(good, good_text, 12))
        return r["problems"][0]["state"], len(r["yourself"])

    def test_the_bodies_must_agree_when_the_subject_names_no_machine(self):
        for a, b in (("Host: DBPROD", "Host: WEBPROD"), ("server srv-01", "server srv-02"), ("VM 1001", "VM 1002"), ("Host: DBPROD", "")):
            self.assertEqual(self.pair("Host is down", a, "Host is up", b), ("open", 1), (a, b))
        for a, b in (("Host: DBPROD", "Host: DBPROD"), ("DBPROD is down since 2026-03-09 10:00", "DBPROD is up since 2026-03-09 12:00")):
            self.assertEqual(self.pair("Host is down", a, "Host is up", b), ("closed", 0), (a, b))
        self.assertEqual(self.pair("DOWN: srv-01", "no answer to ping", "UP: srv-01", "answers again"), ("closed", 0))

    def test_a_cut_body_proves_nothing(self):
        long = "x " * d.MAX_TEXT
        self.assertEqual(self.pair("Host is down", long, "Host is up", long), ("open", 1))

    def test_machines_that_only_the_body_names(self):
        r, out = check(body("Backup failed", "server srv-01"), body("Backup failed", "server srv-02", 11))
        self.assertIn("open for: srv-01, srv-02", out)
        r, out = check(body("Backup failed", "server ALPHA"), body("Backup failed", "server BETA", 11))
        self.assertIn("the mail texts differ: 2 versions", out)

    def test_dates_are_set_aside_and_versions_are_not(self):
        for s in ("report 3/14/2026", "report 2026-03-09T06:00", "report 5 April 2026", "report April 5th, 2026", "report 25.04.26",
                  "report 5 Nisan", "report 09.03.2026 06:12:33"):
            self.assertEqual(d.bare(d.fold(s)), ["report"], s)
        for s in ("agent 1.2.10", "ping 192.0.2.10", "serial 10-20-30", "build-2026-03-09.zip", "vm 1001"):
            self.assertEqual(" ".join(d.bare(s)), s)
        self.assertEqual(self.pair("Agent 1.2.10 failed", "", "Agent 1.2.11 succeeded", ""), ("open", 1))

    def test_run_numbers_and_names(self):
        self.assertEqual(self.pair("Run failed: sync #41 (0316909)", "", "Run succeeded: sync #42 (9c1caaf)", ""), ("closed", 0))
        self.assertEqual(self.pair("Build server disk #2 failed", "", "Build server disk #3 passed", ""), ("open", 1))


class Notices(unittest.TestCase):
    def shown(self, *mails, **kw):
        r, out = check(*mails, **kw)
        block = out[out.index("RUNS OUT OR FILLS UP"):out.index("READ YOURSELF (")]
        return r["code"], [(g["count"], g["last"].subject, g["why"]) for g in r["notices"]], block

    def test_shown_word_for_word_and_never_judged(self):
        for s in ("Certificate for a.example.com expires 2026-12-12, revoked today", "Licence expires 2026-12-12, licence suspended",
                  "Storage 20% used, 3 disks missing", "Storage 20% used - array degraded", "Quota 10% used, sync stopped",
                  "Your licence has not expired, 3 left", "Licence expires 05/04/2026", "Disk usage 40%", "Kota %5 aşıldı",
                  "portal sertifikasının süresi 2026-04-02 tarihinde dolacak", "Depolama alanınızın %95'i dolu"):
            code, rows, block = self.shown(s)
            self.assertEqual((code, rows), (1, [(1, s, "")]), s)
            self.assertIn(s, block)
            self.assertNotIn("text:", block)

    def test_no_word_of_judgement(self):
        out = self.shown("Certificate expires in 3 days", "Storage 97% used", "Token expired")[2].lower()
        for word in ("left", "estimate", "percent", "runs out 20", "unclear", "act"):
            self.assertNotIn(word, out)

    def test_other_text_is_another_line(self):
        for a, b in (("Server FILESRV: 97% used", "Server WEBSRV: 40% used"), ("User Ayse is at 99% used", "User Mehmet is at 75% used"),
                     ("Report 1\nAyse", "Report 1\nMehmet"), ("a is full", "A is full")):
            code, rows, _ = self.shown(body("Storage quota report", a), body("Storage quota report", b, 11))
            self.assertEqual((code, len(rows)), (1, 2), (a, b))
        self.assertEqual(len(self.shown("Quota 90% used", "Quota 91% used", "quota 90% used", "Quota 90% used!")[1]), 4)
        long = "x " * d.MAX_TEXT        # the part that was not read may differ
        self.assertEqual(len(self.shown(body("Quota", long), body("Quota", long, 11))[1]), 2)

    def test_same_text_is_one_line(self):
        self.assertEqual(self.shown("Quota 90% used", "Quota 90% used")[1], [(2, "Quota 90% used", "")])
        self.assertEqual(len(self.shown("Run #12: token expires soon (a1b2c3d)", "Run #13: token expires soon (0316909)")[1]), 1)
        self.assertEqual(len(self.shown("Disk #1 is full: 100%", "Disk #2 is full: 100%")[1]), 2)
        self.assertEqual(len(self.shown("Quota exceeded (9500000)", "Quota exceeded (1200000)")[1]), 2)

    def test_the_line_with_the_number_is_quoted(self):
        for text, quote in (("Hello ADMIN01,\nyour licence ends on 2026-04-01.\nCall 555", "your licence ends on 2026-04-01."),
                            ("Hello,\nserver srv-01 is concerned", "server srv-01 is concerned"),
                            ("Ends in two days", "no number in the subject or the body: open the mail"),
                            ("", "no number in the subject or the body: open the mail")):
            self.assertEqual(self.shown(body("Licence for srv-07 expires soon", text))[1][0][2], quote)
        _, rows, block = self.shown(body("Quota warning", "a" * 300 + " 97% used " + "b" * 300))
        self.assertIn(" 97% used ", rows[0][2])
        self.assertLess(len(rows[0][2]), 170)
        self.assertIn("text: ..." + "a" * 10, block)

    def test_a_renewal_does_not_close_it(self):
        for later in ("Licence renewed", "Resolved: licence expires on 2026-03-12"):
            r, _ = check("Licence expires on 2026-03-12", later)
            self.assertEqual((r["code"], len(r["notices"]), subjects(r)), (1, 1, [later]))

    def test_window(self):
        s = "Licence expires on 2026-04-12"
        self.assertEqual(self.shown(s, day="2026-02-25")[0], 1)
        code, rows, block = self.shown(s, day="2026-02-20")
        self.assertEqual((code, rows), (0, []))
        self.assertIn("notices of the last 14 days", block)
        self.assertIn("Expiry and quota notices older than 14 days, no longer shown: 1.", check(s, day="2026-02-20")[1])
        code, _, block = self.shown(s, day="2026-02-20", notice_days=30)
        self.assertEqual(code, 1)
        self.assertIn("notices of the last 30 days", block)

    def test_every_notice_is_on_the_screen_uncut(self):
        out = self.shown(*[f"Quota of box {i} is {'very ' * 20}full: {i}" for i in range(12)])[2]
        for i in range(12):
            self.assertIn(f"very full: {i}\n", out)


if __name__ == "__main__":
    unittest.main()
