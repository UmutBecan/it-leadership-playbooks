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
        self.assertIn("Notice AA", d.as_markdown(r))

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

    def test_a_star_never_hides_an_alarm(self):
        wide = ["info,,news@example.net,,,", "info,,,weekly note *,,"]
        self.assertEqual(self.day(("news@example.net", "Anything"), ("a@example.com", "Weekly note from Ann"), rules_extra=wide)[0], 0)
        for s in ("Backup failed", "Weekly note expires on 2026-03-12", "Disk full on srv-01"):
            self.assertNotEqual(self.day(("news@example.net", s), rules_extra=wide)[0], 0, s)

    def test_no_line_is_offered_that_would_be_too_wide(self):
        for sender, s in (("news@example.net", ""), ("news@example.net", "..."), ("", "Hello")):
            code, out, _ = self.day((sender, s))
            self.assertEqual((code, self.lines(out)), (2, ["no exact line is possible for this subject"]))

    def test_files_hold_every_group(self):
        rows = [("a@example.com", f"Memo {chr(65 + i // 5)}{chr(97 + i % 5)}x") for i in range(12)]
        rows += [(f"{c}@example.com", "Other") for c in "bc"]
        _, out, _ = self.day(*rows, out=("--csv", self.dir / "o.csv", "--markdown", self.dir / "o.md"))
        with open(self.dir / "o.csv", encoding="utf-8-sig", newline="") as f:
            got = [r for r in csv.DictReader(f) if r["section"] == "read yourself"]
        self.assertEqual(len(got), 14)
        self.assertTrue(all(r["rule"].startswith("info,,") and r["sender"] for r in got))
        self.assertIn(got[0]["rule"], (self.dir / "o.md").read_text(encoding="utf-8"))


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
        self.assertEqual((r["code"], r["yourself"], len(r["unstated"])), (0, [], 1))
        self.assertIn("ARRIVED, STATE NOT STATED", d.as_text(r))
        self.assertEqual(self.report("Nightly copy report: failed", arrival_is_enough="yes")["code"], 1)    # a known state still counts
        with self.assertRaises(d.InputError):
            exp(arrival_is_enough="maybe")


class Dates(unittest.TestCase):
    A, B = "a.example.com expires on 2026-09-12", "b.example.com expires on 2026-03-12"

    def test_every_date_in_the_body_is_seen(self):
        for text in (f"{self.A}. {self.B}.", f"{self.B}. {self.A}."):
            r, out = check(body("Certificate expiry report", text))
            self.assertEqual((r["code"], [x["due"] for x in r["running"]]), (1, ["2026-03-12", "2026-09-12"]))
        r, _ = check(body("Certificate a.example.com expires on 2026-09-12", self.B))       # the subject does not hide the body
        self.assertEqual(r["code"], 1)
        for text in (f"{self.A}, {self.B}.", f"{self.A}. b.example.com: 2026-03-12.", f"{self.A}. Second one expires 05/04/2026."):
            r, _ = check(body("Certificate expiry report", text))
            self.assertEqual((r["code"], len(r["unclear"])), (2, 1), text)

    def test_long_body_is_not_cut_silently(self):
        r, _ = check(body("Certificate expiry report", (self.A + ". " + "x " * 10_000)[:d.MAX_TEXT]))
        self.assertEqual((r["code"], len(r["unclear"])), (2, 1))

    def test_turkish_and_let(self):
        for s, due in (("SSL sertifikanızın süresinin dolmasına 3 gün kaldı", "2026-03-12"), ("Lisans süresinin sona ermesine 2 gün kaldı", "2026-03-11"),
                       ("Do not let your domain expire on 2026-03-12", "2026-03-12"), ("3 days left until your certificate expires", "2026-03-12")):
            r, _ = check(s)
            self.assertEqual((r["code"], [x["due"] for x in r["running"]]), (1, [due]), s)
        r, _ = check("Sertifikanın süresi dolmak üzere")
        self.assertEqual((r["code"], r["unclear"][0][1]), (2, "no date in the text"))

    def test_a_date_away_from_the_expiry_wording_is_unclear(self):
        for s in ("Certificate expiry policy change on 2026-03-20", "Maintenance 2026-03-20: token expiry settings",
                  "Expired certificates scan scheduled for 2026-03-20", "Certificate issued 2026-03-20 expires soon"):
            r, _ = check(s)
            self.assertEqual((r["code"], r["running"], len(r["unclear"])), (2, [], 1), s)

    def test_renewal_of_another_host_in_the_body(self):
        notice = body("Certificate expiry notice", "a.example.com expires on 2026-03-12")
        r, _ = check(notice, body("Certificate expiry notice: renewed", "b.example.com renewed", 12))
        self.assertEqual((r["code"], len(r["yourself"])), (1, 1))
        alert = body("Backup failed", "server srv-01")
        self.assertEqual(check(alert, body("Backup succeeded", "server srv-02", 12))[0]["code"], 1)
        self.assertEqual(check(alert, body("Backup succeeded", "server srv-01", 12))[0]["code"], 0)


class Usage(unittest.TestCase):
    def test_no_untrue_percentage(self):
        for s in ("Storage quota exceeded by 5% on srv-01", "Storage 5% over quota: user ali", "Quota migration 90% done",
                  "Disk usage reduced by 20%", "10% of quota remaining", "Kota %5 aşıldı"):
            r, _ = check(s)
            self.assertEqual((r["code"], r["running"], len(r["unclear"])), (2, [], 1), s)
        for s in ("Backup to disk 100% complete", "Mailbox 100% migrated", "Storage vMotion 90% done"):
            r, _ = check(s)
            self.assertEqual((r["code"], r["running"], subjects(r)), (2, [], [s]), s)
        self.assertEqual(check("SQL log file 99% used on db-01")[0]["code"], 1)

    def test_a_low_subject_does_not_hide_the_body(self):
        r, _ = check(body("Disk usage 40%", "D: 97% used"))
        self.assertEqual(r["code"], 1)
        r, out = check("Disk usage 40%")
        self.assertEqual(r["code"], 0)
        self.assertIn("need nothing yet: 1", out)


if __name__ == "__main__":
    unittest.main()
