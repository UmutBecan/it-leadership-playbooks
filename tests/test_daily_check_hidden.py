"""Cases in which a real problem was once hidden behind exit 0. Each must stay on the screen."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_daily_check import EXP_HEAD, TZ, TempCase, cli, d, exp, msg, read_mail, run
from test_daily_check_wording import check

NOW = datetime.now(timezone.utc).replace(microsecond=0)


def mail(day, subject, n=0, body="text", hour=6):
    return (f"From: Monitor <m@example.com>\nDate: {day:02} Mar 2026 {hour:02}:00:00 +0300\nSubject: {subject}\n"
            f"Message-ID: <{day}-{hour}-{n}@example.com>\n\n{body}\n")


class Mbox(TempCase):
    SEP = "From m@example.com Mon Mar 09 06:00:00 2026\n"

    def box(self, *parts):
        ex = self.write("e.csv", EXP_HEAD + "Beat,,heartbeat: ok,daily,,,0,Lead,,\n")
        beats = "".join(self.SEP + mail(i, "heartbeat: ok") + "\n" for i in range(1, 11))
        return cli(self.write("box", beats + "".join(parts)), "--expected", ex, "--as-of", "2026-03-10T08:00", "--tz", "+03:00")

    def test_clean_box_is_quiet(self):
        self.assertEqual(self.box()[0], 0)
        # ordinary text that starts with the word From is not a separator
        for text in ("From the backup team: all good", "From Monday on\nhttps://example.com/x", "From here\n10:30 lunch", ">From x\nTo: y"):
            code, out, _ = self.box(self.SEP + mail(10, "heartbeat: ok", 1, "Hello\n\n" + text, 7))
            self.assertEqual(code, 0, (text, out))

    def test_a_separator_that_is_not_proven_is_reported_with_its_line(self):
        failed = mail(10, "Backup of db-01 failed", 2)
        for sep in (self.SEP, "From \n", "\nFrom \n", "\nFrom m@example.com\n", "\nFrom m@example.com\r\n"):
            head = self.SEP + mail(10, "heartbeat: ok", 1, "Hello", 7)
            code, out, _ = self.box(head, sep, failed)
            self.assertEqual(code, 2, (sep, out))
            line = 10 * 8 + (head + sep).count("\n")
            self.assertIn(f"line {line}", out[out.index("\nNOT PROVEN"):], sep)

    def test_a_dated_line_without_headers_after_it_is_not_proven(self):
        code, out, _ = self.box(self.SEP + mail(10, "heartbeat: ok", 1, "Hello\n\n" + self.SEP + "\nmore", 7))
        self.assertEqual(code, 2)
        self.assertIn("line 89", out)

    def test_many_doubtful_lines(self):
        code, out, _ = self.box(*["From \n" + mail(10, "x failed", i) for i in range(9)])
        self.assertEqual(code, 2)
        self.assertIn("and 4 more", out)


class Future(TempCase):
    def now(self, *rows, args=(), listed="Beat,,heartbeat: ok,daily,,,0,Lead,,\n"):
        rows = [(NOW - timedelta(days=i, hours=1), "heartbeat: ok") for i in range(20)] + list(rows)
        text = "date,from,subject\n" + "".join(f"{t.isoformat()},m@example.com,{s}\n" for t, s in rows)
        return cli(self.write("m.csv", text), "--expected", self.write("e.csv", EXP_HEAD + listed), "--tz", "UTC", *args)

    def test_judged_when_no_check_time_is_given(self):
        self.assertEqual(self.now()[0], 0)
        for ahead in (timedelta(minutes=10), timedelta(hours=3), timedelta(days=400)):
            for subject, code in (("Backup of db-01 failed", 1), ("Licence expires soon", 1), ("Vault sealed", 2)):
                got, out, _ = self.now((NOW + ahead, subject))
                self.assertEqual(got, code, (ahead, subject, out))
                self.assertIn(subject, out)
                self.assertIn("dated later than the check time", out)

    def test_not_proven_when_a_check_time_is_given(self):
        at = ("--as-of", NOW.isoformat())
        self.assertEqual(self.now(args=at)[0], 0)
        code, out, _ = self.now((NOW + timedelta(minutes=10), "Backup of db-01 failed"), args=at)
        self.assertEqual(code, 2)
        self.assertIn("Backup of db-01 failed", out[out.index("\nNOT PROVEN"):])

    def test_a_future_recovery_closes_nothing(self):
        code, out, _ = self.now((NOW - timedelta(hours=1), "Backup of db-01 failed"), (NOW + timedelta(days=400), "Backup of db-01 succeeded"))
        self.assertEqual(code, 1)
        self.assertIn("no recovery message seen", out)
        self.assertIn("Backup of db-01 succeeded", out)

    def test_a_future_report_does_not_make_a_stopped_one_a_gap(self):
        beats = [msg(datetime(2026, 2, 3, 6, tzinfo=TZ) + timedelta(days=i), "report") for i in range(30)]
        fresh = [msg("2026-03-10T07:00", "other")]
        r = d.analyse(iter(beats + fresh + [msg("2027-03-10T06:00", "report")]), [exp(time="07:00")], d.Rules(
            Path(d.__file__).parent.parent / "rules.csv"), datetime(2026, 3, 10, 5, tzinfo=timezone.utc), 35, 14, TZ, True, [], False)
        self.assertNotIn(r["reports"][0]["status"], ("GAP", "OK"))
        self.assertEqual(r["code"], 1)

    def test_a_future_mail_does_not_hide_an_old_export(self):
        text = "date,from,subject\n" + "".join(f"{t.isoformat()},m@example.com,heartbeat: ok\n" for t in
                                               [NOW - timedelta(days=i) for i in range(4, 20)] + [NOW + timedelta(days=400)])
        code, out, _ = cli(self.write("m.csv", text), "--tz", "UTC")
        self.assertIn("the export may be old", out)
        code, out, _ = cli(self.write("n.csv", f"date,from,subject\n{(NOW + timedelta(days=1)).isoformat()},m@example.com,x\n"), "--tz", "UTC")
        self.assertEqual(code, 2, out)


class OldNotice(unittest.TestCase):
    def test_it_stays_visible(self):
        s = "Certificate for www.example.com expires 2026-03-11"
        r, out = check(s, day="2026-02-23")
        self.assertEqual(r["code"], 2)
        self.assertTrue(out.startswith("DAILY CHECK: NOT PROVEN"))
        block = out[out.index("\nOLDER NOTICES"):]
        self.assertIn(s, block)
        self.assertIn("line: info,,", d.as_text(r, full=True))
        r, out = check(msg("2026-02-20T10:00", "Licence expires soon", text="It ends on 2026-03-11."))
        self.assertIn("It ends on 2026-03-11.", out)
        self.assertNotIn("OLDER NOTICES", check()[1])
        self.assertEqual(check(s, day="2026-01-20")[0]["code"], 0)      # before the --days period

    def test_all_of_them(self):
        out = check(*[f"Quota of box {i} is full: {i}%" for i in range(30)], day="2026-02-20")[1]
        for i in range(30):
            self.assertIn(f"box {i} is full: {i}%\n", out)

    def test_repeated_notice_is_in_one_block_only(self):
        m = [msg(f"2026-02-{i}T10:00", "Token expires 2026-04-01") for i in (20, 28)]
        r, out = check(*m)
        self.assertEqual((r["code"], out.count("Token expires")), (1, 1))


class Bodies(unittest.TestCase):
    def test_a_name_in_the_subject_does_not_replace_the_body(self):
        for bad, a, good, b in (("M365 backup failed", "Tenant: Contoso", "M365 backup succeeded", "Tenant: Fabrikam"),
                                ("S3 sync failed", "Bucket: payroll", "S3 sync succeeded", "Bucket: testdata"),
                                ("api.v2 is down", "Region: west", "api.v2 is up", "Region: north"),
                                ("M365 backup failed", "Tenant: Contoso", "M365 backup succeeded", "")):
            for text, state in ((b, "open"), (a, "closed")):
                r, _ = check(msg("2026-03-09T10:00", bad, text=a), msg("2026-03-09T12:00", good, text=text))
                self.assertEqual((r["problems"][0]["state"], r["code"]), (state, int(state == "open")), (bad, text))


class UnknownGroups(unittest.TestCase):
    def test_names_are_not_blanked(self):
        r, out = check("SRV10001 replica broken", "SRV10002 replica broken", "node a1b2c3d odd", "node a1b2c3e odd")
        self.assertEqual(len(r["yourself"]), 4)
        for name in ("SRV10001", "SRV10002", "a1b2c3d", "a1b2c3e"):
            self.assertIn(f"{name} ", out)
        self.assertNotIn("info,,m@example.com,#", out)

    def test_values_that_differ_are_named(self):
        r, out = check("VM 1001 replica broken", "VM 1002 replica broken")
        self.assertEqual(len(r["yourself"]), 1)
        self.assertIn("differs in: 1001, 1002", out)
        self.assertIn("and 5 more", check(*[f"VM {1001 + i} replica broken" for i in range(9)])[1])

    def test_hash_in_a_line_is_not_a_name(self):
        row = d.Info("", "ticket # closed")
        self.assertTrue(row.matches("a", "ticket 4812 closed"))
        self.assertTrue(row.matches("a", "ticket 9 march 2026 closed"))
        for s in ("ticket srv10001 closed", "ticket a1b2c3d closed"):
            self.assertFalse(row.matches("a", s), s)

    def test_a_line_is_offered_only_if_it_fits_all(self):
        _, out = check("Run #12: token expires soon (a1b2c3d)", "Run #13: token expires soon (0316909)")
        self.assertIn("no exact line is possible", out)


class Duplicates(TempCase):
    def eml(self, name, body, extra=""):
        self.write(name, extra + mail(9, "Storage report", 1, body))

    def test_another_body_is_another_message(self):
        self.eml("a.eml", "Server A: 40% used")
        self.eml("b.eml", "Server B: 99% used")
        self.eml("c.eml", "Server B: 99% used", "Received: from x by y; Mon, 09 Mar 2026 06:00:00 +0300\n")   # a second copy
        out = cli(self.dir, "--as-of", "2026-03-10T05:00", "--tz", "+03:00")[1]
        self.assertIn("3 read, 2 used, 1 skipped (1 duplicate)", out)

    def test_another_size_in_a_csv(self):
        text = "date,from,subject,size,message-id\n" + "".join(f"2026-03-09T06:00Z,a@example.com,x failed,{n},<1@x>\n" for n in (10, 99, 99))
        self.assertIn("3 read, 2 used, 1 skipped", cli(self.write("m.csv", text), "--as-of", "2026-03-10T05:00")[1])


class Symbols(unittest.TestCase):
    def test_arrival_is_enough_sees_them(self):
        days = [datetime(2026, 2, 3, 6, tzinfo=TZ) + timedelta(days=i) for i in range(35)]
        for end, code in (("", 0), (" 2026-03-10", 0), (" [!]", 2), (" != success", 2), (" = 0", 2)):
            r = run([msg(t, "Daily ping") for t in days] + [msg("2026-03-10T06:00", "Daily ping" + end)], [exp(subject="daily ping*")])
            self.assertEqual(r["code"], code, end)


if __name__ == "__main__":
    unittest.main()
