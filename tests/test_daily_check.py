import contextlib
import csv
import io
import sys
import tempfile
import time as clock
import unittest
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kits" / "daily-operations-check"
sys.path.insert(0, str(KIT / "tools"))
import daily_check as d

RULES = d.Rules(KIT / "rules.csv")
TZ = timezone(timedelta(hours=3))
EXP_HEAD = "name,sender_pattern,subject_pattern,schedule,day,time,grace_hours,owner,min_size_kb,min_attachment_kb\n"


def at(text, zone=TZ):
    return datetime.fromisoformat(text).replace(tzinfo=zone)


def msg(when, subject, sender="Monitor <monitor@example.com>", size=5000, **kw):
    when = at(when) if isinstance(when, str) else when
    return d.Msg(when=when.astimezone(timezone.utc), sender_text=sender, subject=subject, size=size,
                 text=kw.pop("text", ""), mid=kw.pop("mid", ""), where="test", **kw)


def exp(schedule="daily", day="", time="", grace="0", name="Report", subject="report*", **kw):
    # Bare subjects such as "report" state nothing about the result; these tests are about arrival only.
    row = dict(name=name, sender_pattern="", subject_pattern=subject, schedule=schedule, day=day, time=time,
               grace_hours=grace, owner="Lead", arrival_is_enough=kw.pop("arrival_is_enough", "yes"), **kw)
    return d.Expected(row, 2)


def run(messages, expected=(), as_of="2026-03-10T08:00", days=35, zone=TZ, order=None, rules=RULES):
    now = at(as_of, zone) if isinstance(as_of, str) else as_of
    return d.analyse(iter(messages), list(expected) or None, rules, now.astimezone(timezone.utc), days, 30, zone, True, order, [])


def has_zones():
    try:
        return bool(ZoneInfo("Europe/Berlin")) and bool(ZoneInfo("Europe/Istanbul"))
    except ZoneInfoNotFoundError:
        return False


# Python on Windows has no time zone names without the tzdata package; Linux (CI) has them.
needs_zones = unittest.skipUnless(has_zones(), "no time zone data on this machine")


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = d.main([str(a) for a in argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class TempCase(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def write(self, name, data):
        p = self.dir / name
        p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return p


class Missing(unittest.TestCase):
    def test_statuses(self):
        days = [datetime(2026, 2, 3, 6, 0, tzinfo=TZ) + timedelta(days=i) for i in range(36)]
        e = exp(time="07:00", grace="1")
        full = [msg(t, "report") for t in days]
        self.assertEqual(run(full, [e])["reports"][0]["status"], "OK")
        self.assertEqual(run(full, [e])["code"], 0)
        r = run(full[:10] + full[11:], [e])
        self.assertEqual(r["reports"][0]["status"], "GAP")
        self.assertEqual([x[0] for x in r["reports"][0]["missed"]], [date(2026, 2, 13)])
        self.assertEqual(r["code"], 0)      # an old, single gap is listed but asks for nothing today
        self.assertIn("2026-02-13", d.as_text(r))
        self.assertEqual(run(full[:-2] + full[-1:], [e])["code"], 1)
        r = run(full[:-1] + [msg("2026-03-10T07:50", "other")], [e])
        self.assertEqual((r["reports"][0]["status"], r["code"]), ("MISSED", 1))
        r = run(full[:-5] + [msg("2026-03-10T07:50", "other")], [e])
        self.assertEqual((r["reports"][0]["status"], len(r["reports"][0]["missed"])), ("STOPPED", 5))
        r = run([msg(t, "other") for t in days], [e])
        self.assertEqual((r["reports"][0]["status"], r["code"]), ("NEVER SEEN", 1))
        self.assertIn("NEVER SEEN", d.as_text(r))

    def test_inside_grace_is_not_missing(self):
        days = [datetime(2026, 2, 3, 6, 0, tzinfo=TZ) + timedelta(days=i) for i in range(35)]
        r = run([msg(t, "report") for t in days], [exp(time="07:00", grace="2")])
        self.assertEqual(r["reports"][0]["status"], "OK")

    def test_late_report_fills_its_own_slot_only(self):
        days = [datetime(2026, 2, 3, 6, 0, tzinfo=TZ) + timedelta(days=i) for i in range(36)]
        times = days[:20] + [days[20] + timedelta(hours=8)] + days[22:]     # day 20 late, day 21 lost
        r = run([msg(t, "report") for t in times], [exp(time="07:00", grace="1")])["reports"][0]
        self.assertEqual(r["late"], 1)
        self.assertEqual([x[0] for x in r["missed"]], [days[21].date()])

    def test_two_arrivals_do_not_cover_two_days(self):
        m = [msg("2026-03-0%dT06:00" % i, "report") for i in (1, 2, 3, 4, 6, 7, 8, 9)] + [msg("2026-03-06T09:00", "report")]
        r = run(m, [exp()], days=9)["reports"][0]
        self.assertEqual([x[0] for x in r["missed"]], [date(2026, 3, 5)])

    def test_weekdays_skip_the_weekend(self):
        days = [datetime(2026, 2, 3, 6, 0, tzinfo=TZ) + timedelta(days=i) for i in range(36)]
        r = run([msg(t, "report") for t in days if t.weekday() < 5], [exp("weekdays", time="07:00", grace="1")])
        self.assertEqual((r["reports"][0]["status"], r["reports"][0]["judged"]), ("OK", 25))

    def test_weekly_calendar_week_without_a_day(self):
        m = [msg("2026-02-0%dT01:00" % i, "x") for i in (1,)] + [msg(t, "report") for t in
             ("2026-02-03T10:00", "2026-02-13T10:00", "2026-02-16T10:00", "2026-03-06T10:00")] + [msg("2026-03-10T07:00", "x")]
        r = run(m, [exp("weekly")], days=40)["reports"][0]
        self.assertEqual([x[0] for x in r["missed"]], [date(2026, 2, 23)])

    def test_month_end(self):
        e = exp("monthly", day="31", time="18:00", grace="6")
        labels = [s[0] for s in e.slots(at("2025-12-15T00:00"), at("2026-05-15T00:00"), TZ)]
        self.assertEqual(labels, [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30), date(2026, 5, 31)])
        leap = exp("monthly", day="last").slots(at("2028-01-15T00:00"), at("2028-03-15T00:00"), TZ)
        self.assertIn(date(2028, 2, 29), [s[0] for s in leap])
        m = [msg("2026-01-01T00:00", "x"), msg("2026-01-31T17:00", "report"), msg("2026-02-28T17:00", "report"),
             msg("2026-03-31T17:00", "report"), msg("2026-05-01T07:00", "x")]
        r = run(m, [e], as_of="2026-05-01T08:00", days=130)["reports"][0]
        self.assertEqual((r["status"], r["judged"], [x[0] for x in r["missed"]]), ("MISSED", 4, [date(2026, 4, 30)]))

    @needs_zones
    def test_daylight_saving(self):
        z = ZoneInfo("Europe/Berlin")       # clocks go forward on 2026-03-29 and back on 2026-10-25
        e = exp(time="06:00", grace="1")
        due = {s[0]: s[2] for s in e.slots(at("2026-03-20T00:00"), at("2026-04-05T00:00"), z)}
        self.assertEqual(due[date(2026, 3, 28)].hour, 5)
        self.assertEqual(due[date(2026, 3, 29)].hour, 4)
        for start, as_of in ((datetime(2026, 3, 15, 5, 50, tzinfo=z), "2026-04-05T08:00"),
                             (datetime(2026, 10, 15, 5, 50, tzinfo=z), "2026-11-05T08:00")):
            m = [msg(datetime.combine(start.date() + timedelta(days=i), start.time(), z), "report") for i in range(22)]
            r = run(m, [e], as_of=as_of, zone=z, days=21)["reports"][0]
            self.assertEqual((r["status"], r["late"]), ("OK", 0))
        for t in ("02:30",):        # does not exist on 29 March, exists twice on 25 October
            x = exp(time=t)
            self.assertEqual(len(x.slots(at("2026-03-27T00:00"), at("2026-03-31T00:00"), z)),
                             len(x.slots(at("2026-04-27T00:00"), at("2026-05-01T00:00"), z)))
        days = [s[2] - s[1] for s in exp().slots(at("2026-03-27T12:00"), at("2026-03-31T12:00"), z)]
        self.assertIn(timedelta(hours=23), days)

    def test_short_period_is_not_proven(self):
        m = [msg("2026-03-09T06:00", "report"), msg("2026-03-10T06:00", "other")]
        r = run(m, [exp("monthly", day="1", subject="audit report")])
        self.assertEqual((r["reports"][0]["status"], r["code"]), ("NOT PROVEN", 2))
        self.assertIn("NOT PROVEN", d.as_text(r))

    def test_small_arrival(self):
        days = [datetime(2026, 3, 1, 6, 0, tzinfo=TZ) + timedelta(days=i) for i in range(10)]
        m = [msg(t, "report", size=100_000) for t in days]
        m[-1].size = 9_000
        r = run(m, [exp(time="07:00")], days=9)
        self.assertIn("usual is 98 KB", r["reports"][0]["small"])
        self.assertEqual(r["code"], 1)
        m[-1].size = 60_000
        self.assertIsNone(run(m, [exp(time="07:00")], days=9)["reports"][0]["small"])
        self.assertIn("minimum", run(m, [exp(time="07:00", min_size_kb="80")], days=9)["reports"][0]["small"])
        for x in m:
            x.size = None
        self.assertEqual(run(m, [exp(time="07:00", min_size_kb="80")], days=9)["code"], 2)

    def test_stale_export_is_not_proven(self):
        r = run([msg("2026-03-0%dT06:00" % i, "report ok") for i in range(1, 9)], [exp("weekly")], days=9)
        self.assertTrue(any("export may be old" in u for u in r["unproven"]))
        self.assertNotEqual(r["code"], 0)

    def test_hole_in_the_export_is_not_proven(self):
        # one message with a 1970 date must not make a short export look like a full one
        m = [msg("1970-01-02T00:00", "x")] + [msg("2026-03-%02dT07:30" % i, "report ok") for i in range(1, 11)]
        r = run(m, [exp()], days=35)
        self.assertTrue(any("no message at all from 2026-02-03" in u for u in r["unproven"]))

    def test_bad_expected_rows(self):
        for kw in (dict(schedule="hourly"), dict(schedule="weekly", day="xyz"), dict(schedule="monthly", day="32"),
                   dict(day="mon"), dict(time="25:00"), dict(grace="-1"), dict(grace="abc"), dict(schedule="weekly", time="06:00"),
                   dict(subject=""), dict(name=""), dict(grace="nan")):
            with self.assertRaises(d.InputError, msg=kw):
                exp(**kw)


class Alerts(unittest.TestCase):
    def test_forty_messages_two_problems(self):
        m = [msg(at("2026-03-09T00:00") + timedelta(minutes=9 * i), f"Run failed: nightly - main ({0xa1b2c3d + i:07x})") for i in range(28)]
        m += [msg(at("2026-03-09T06:00") + timedelta(minutes=i), f"Run failed: sync #{i + 100} at 0{i % 9}:15") for i in range(12)]
        r = run(m)
        self.assertEqual(sorted(p["count"] for p in r["problems"]), [12, 28])
        self.assertEqual({p["state"] for p in r["problems"]}, {"open"})

    def test_recovery_must_follow_and_be_about_the_same_item(self):
        down = msg("2026-03-09T10:00", "DOWN: srv-01")
        for later, state in ((msg("2026-03-09T11:00", "UP: srv-01"), "closed"), (msg("2026-03-09T11:00", "UP: srv-02"), "open"),
                             (msg("2026-03-09T09:00", "UP: srv-01"), "open"),
                             (msg("2026-03-09T10:00", "UP: srv-01"), "open"),
                             (msg("2026-03-09T11:00", "UP: srv-01", sender="x@example.org"), "open")):
            self.assertEqual(run([down, later])["problems"][0]["state"], state)
        r = run([msg("2026-03-09T10:00", "Backup failed on server 1"), msg("2026-03-09T10:01", "Backup failed on server 2"),
                 msg("2026-03-09T11:00", "Backup succeeded on server 2")])
        self.assertEqual((len(r["problems"]), r["problems"][0]["state"]), (1, "open"))
        self.assertIn("1 of 2 items", r["problems"][0]["text"])
        r = run([msg("2026-03-09T10:00", "Ping failed: 192.0.2.10"), msg("2026-03-09T10:01", "Ping failed: 192.0.2.11")])
        self.assertEqual(len(r["problems"]), 2)

    def test_no_rule_is_never_solved(self):
        r = run([msg("2026-03-09T10:00", "Suspicious login for user"), msg("2026-03-09T12:00", "Resolved: login for user")])
        self.assertEqual(r["problems"][0]["text"], "recovery not known (no recovery rule)")
        self.assertNotIn("solved", d.as_text(r).lower().replace("resolved", ""))
        self.assertEqual([g["count"] for g in r["yourself"]], [1])      # "Resolved" about nothing that was a problem here
        self.assertEqual(r["code"], 1)
        r = run([msg("2026-03-01T10:00", "Suspicious login"), msg("2026-03-10T07:00", "x")], [exp(subject="x", schedule="monthly")])
        self.assertEqual(r["code"], 2)      # quiet is not the same as recovered

    def test_success_with_failures_is_an_alert(self):
        c = lambda s: RULES.classify("a", d.fold(s))[0]
        self.assertEqual(c("Backup completed: 5 successful, 2 failed"), "alert")
        self.assertEqual(c("Backup completed: 5 successful, 0 failed"), "recovery")
        self.assertEqual(c("Copy completed, 10 errors"), "alert")
        self.assertEqual(c("Certificate renewal failed"), "alert")
        self.assertEqual(c("Unresolved ticket"), None)
        self.assertEqual(c("Yedekleme BAŞARISIZ oldu"), "alert")
        self.assertEqual(c("Yedekleme başarılı"), "recovery")
        self.assertEqual(c("Yedekleme tamamlandı, 0 hata"), "recovery")

    def test_unclassified_is_counted(self):
        r = run([msg("2026-03-09T10:00", "Lunch menu"), msg("2026-03-09T11:00", "Lunch menu 2")])
        self.assertEqual((r["to_read"], r["code"]), (2, 2))
        self.assertIn("2 to read yourself", d.as_text(r))
        self.assertIn("READ YOURSELF", d.as_text(r))
        self.assertIn("Lunch menu", d.as_markdown(r))


class RunsOut(unittest.TestCase):
    SENT = at("2026-03-01T09:00")

    def expiry(self, text, order=None):
        return d.stated_expiry(d.fold(text), self.SENT, order)

    def test_clear_dates(self):
        for text in ("expires on 2026-04-05", "expires 5 April 2026", "expires April 5, 2026", "expires Apr 5th 2026",
                     "süresi 5 Nisan 2026 tarihinde doluyor", "expires 2026/04/05", "expires in 35 days",
                     "süresi 35 gün sonra dolacak", "expires in 35 days (2026-04-05)"):
            self.assertEqual(self.expiry(text)[0], date(2026, 4, 5), text)
        self.assertEqual(self.expiry("expires 25.04.2026")[0], date(2026, 4, 25))
        self.assertEqual(self.expiry("expires 04/25/2026")[0], date(2026, 4, 25))
        self.assertEqual(self.expiry("expires 05/04/2026", "dmy")[0], date(2026, 4, 5))
        self.assertEqual(self.expiry("expires tomorrow")[0], date(2026, 3, 2))
        self.assertEqual(self.expiry("expires within 7 days")[1], "at the latest")

    def test_unclear_dates_are_refused(self):
        for text in ("expires 05/04/2026", "expires 05.04.2026", "expires 25.04.26", "expires 5 April", "expires 2026-02-30",
                     "notice 2026-03-01: expires 2026-04-05", "expires in 5 days (2026-04-05)", "expires 31.02.2026"):
            got = self.expiry(text)
            self.assertIsNone(got[0], text)
            self.assertTrue(got[2], text)
        r = run([msg("2026-03-09T10:00", "Licence expires 05/04/2026"), msg("2026-03-10T07:00", "x")])
        self.assertEqual((len(r["unclear"]), r["code"]), (1, 2))
        self.assertIn("ambiguous", d.as_text(r))

    def test_latest_notice_and_renewal(self):
        a = msg("2026-02-10T09:00", "Certificate for www.example.com expires in 30 days")
        b = msg("2026-03-05T09:00", "Certificate for www.example.com expires in 7 days")
        r = run([a, b])
        self.assertEqual([(x["due"], x["level"]) for x in r["running"]], [("2026-03-12", "act")])
        r = run([a, b, msg("2026-03-06T09:00", "Renewed: certificate for www.example.com")])
        self.assertEqual(r["running"][0]["level"], "closed")
        r = run([a, b, msg("2026-03-06T09:00", "Renewed: certificate for mail.example.com")])
        self.assertEqual(r["running"][0]["level"], "act")

    def test_date_from_the_body(self):
        r = run([msg("2026-03-09T10:00", "Your licence is about to expire", text="Hello. Your licence expires on 2026-04-01. Sent 2026-03-09.")])
        self.assertEqual(r["running"][0]["due"], "2026-04-01")

    def test_expired(self):
        r = run([msg("2026-03-09T10:00", "SSL certificate expired")])
        self.assertEqual((r["running"][0]["level"], r["code"]), ("act", 1))

    def test_quota_estimate(self):
        steps = [("2026-02-10T07:00", 70), ("2026-02-20T07:00", 80), ("2026-03-02T07:00", 90)]
        r = run([msg(t, f"Warning: mailbox quota at {p}%") for t, p in steps])
        x = r["running"][0]
        self.assertEqual((x["due"], x["count"], x["level"]), ("2026-03-12", 3, "act"))
        self.assertIn("estimate", x["detail"])
        one = run([msg("2026-03-09T07:00", "Mailbox quota at 80%")])["running"][0]
        self.assertEqual((one["due"], one["level"]), ("", "soon"))
        self.assertIn("only one point", one["detail"])
        flat = run([msg("2026-03-01T07:00", "Mailbox quota at 80%"), msg("2026-03-09T07:00", "Mailbox quota at 80%")])
        self.assertIn("not rising", flat["running"][0]["detail"])
        freed = [(at("2026-03-01T00:00"), 90.0, None), (at("2026-03-05T00:00"), 70.0, None)]
        self.assertEqual(d.estimate_full(freed), (None, "only one point"))

    def test_percentages(self):
        p = lambda s: d.stated_percent(d.fold(s))
        self.assertEqual(p("quota 91,5 % used")[0], 91.5)
        self.assertEqual(p("disk space 10% free")[0], 90)
        self.assertEqual(p("kota yüzde 90 doldu")[0], 90)
        self.assertEqual(p("Quota exceeded")[0], 100)
        self.assertEqual(p("Kota aşıldı")[0], 100)
        self.assertIsNone(p("quota passed 80%, now 90%")[0])
        self.assertEqual(p("quota report"), (None, None))


class Reading(TempCase):
    def eml(self, *headers, body="text"):
        return ("\r\n".join(headers) + "\r\n\r\n" + body).encode("utf-8")

    def test_encoded_turkish_subject_folded_and_split(self):
        raw = "Yedekleme başarısız: şube sunucusu İzmir ğüö"
        m = EmailMessage()
        m["From"], m["Date"], m["Subject"] = "a@example.com", "Mon, 09 Mar 2026 06:00:00 +0300", raw + " " + "ş" * 60
        got = d.parse_eml(m.as_bytes(), "x")
        self.assertEqual(got.subject, raw + " " + "ş" * 60)
        # one letter cut in half between two encoded words, and folded over two lines
        got = d.parse_eml(self.eml("From: a@example.com", "Date: Mon, 09 Mar 2026 06:00:00 +0300",
                                   "Subject: =?utf-8?B?YmHF?=\r\n =?utf-8?B?n2FyxLFz?=", ""), "x")
        self.assertEqual(got.subject, "başarıs")
        got = d.parse_eml(self.eml("From: a@example.com", "Subject: =?iso-8859-9?Q?Kota_a=FE=FDld=FD?="), "x")
        self.assertEqual(got.subject, "Kota aşıldı")
        got = d.parse_eml(self.eml("From: a@example.com", "Subject: Backup of\r\n server\r\n\tfailed"), "x")
        self.assertEqual(got.subject, "Backup of server failed")
        got = d.parse_eml(self.eml("From: a@example.com", "Subject: ham başlık"), "x")
        self.assertEqual(got.subject, "ham başlık")
        for bad in ("=?utf-8?B?abc?=", "=?nosuch?Q?abc?=", "=?utf-8?B?****?="):
            self.assertIsNone(d.parse_eml(self.eml("From: a@example.com", "Subject: " + bad), "x").problem)

    def test_header_dates(self):
        for raw in ("Mon, 09 Mar 2026 06:00:00 +0300", "Mon, 09 Mar 2026 03:00:00 GMT", "9 Mar 2026 03:00:00 -0000",
                    "Mon, 09 Mar 2026 06:00:00 +0300 (TRT)"):
            self.assertEqual(d.header_date(raw)[0], at("2026-03-09T06:00"), raw)
        self.assertEqual(d.header_date("Mon, 09 Mar 2026 06:00:00"), (None, datetime(2026, 3, 9, 6)))
        for raw in ("Mon, 09 Mar 2026 06:00:00 CEST", "yesterday", "", None, "Mon, 99 Foo 2026 99:99:99 +0300",
                    "Mon, 09 Mar 2026 06:00:00 +9999", "9" * 5000):
            self.assertEqual(d.header_date(raw), (None, None), raw)

    def test_broken_date_uses_last_server_or_is_counted(self):
        self.write("a.eml", self.eml("Received: from x by y; Mon, 09 Mar 2026 06:00:00 +0300", "From: a@example.com", "Date: soon", "Subject: s"))
        self.write("b.eml", self.eml("From: a@example.com", "Date: soon", "Subject: s2"))
        self.write("c.eml", b"")
        self.write("d.eml", b"\x00\xff\xfe garbage")
        self.write("e.msg", b"x")
        self.write("readme.txt", b"x")
        code, out, _ = cli(self.dir, "--as-of", "2026-03-10T08:00", "--tz", "+03:00")
        self.assertEqual(code, 2)
        self.assertIn("5 read, 1 used, 4 skipped", out)
        self.assertIn("time of the last mail server", out)
        self.assertIn("not mail, ignored: 1", out)

    @needs_zones
    def test_missing_zone_is_not_guessed(self):
        p = self.write("m.csv", "date,from,subject,size\n2026-03-09 06:00,a@example.com,x,10\n")
        code, _, err = cli(p, "--as-of", "2026-03-10T08:00")
        self.assertEqual(code, 3)
        self.assertIn("--tz", err)
        code, out, _ = cli(p, "--as-of", "2026-03-10T08:00", "--tz", "Europe/Istanbul")
        self.assertIn("without a time zone, read as Europe/Istanbul", out)
        p = self.write("z.csv", "date,from,subject,size\n2026-03-09T06:00Z,a@example.com,x,10\n")
        self.assertIn("schedules and times are in UTC", cli(p, "--as-of", "2026-03-10T05:00")[1])

    def test_mbox_with_from_line_in_the_body(self):
        one = "From a@example.com Mon Mar 09 06:00:00 2026\nFrom: a@example.com\nDate: Mon, 09 Mar 2026 06:00:00 +0300\nSubject: %s\nMessage-ID: <%s@example.com>\n\nhello\n\nFrom the backup team: all good\n\n"
        p = self.write("box", one % ("one failed", 1) + one % ("one failed", 1) + one % ("two failed", 2))
        code, out, _ = cli(p, "--as-of", "2026-03-10T05:00", "--tz", "+03:00")
        self.assertIn("3 read, 2 used, 1 skipped (1 duplicate)", out)
        self.assertEqual(code, 1)
        self.assertEqual(cli(self.write("bad.mbox", "hello\n"))[0], 3)

    def test_attachment_size(self):
        m = EmailMessage()
        m["From"], m["Date"], m["Subject"] = "a@example.com", "Mon, 09 Mar 2026 06:00:00 +0300", "report"
        m.set_content("see file")
        m.add_attachment(b"x" * 5000, maintype="application", subtype="zip", filename="r.zip")
        self.assertEqual(d.parse_eml(m.as_bytes(), "x").att, 5000)

    def test_duplicates_in_csv(self):
        row = "2026-03-09T06:00+03:00,a@example.com,x failed,10\n"
        _, out, _ = cli(self.write("m.csv", "date,from,subject,size\n" + row * 3 + row.replace("06:00+", "06:01+")), "--as-of", "2026-03-10T05:00")
        self.assertIn("4 read, 2 used, 2 skipped (2 duplicate)", out)

    def test_empty_input(self):
        ex = self.write("e.csv", EXP_HEAD + "Nightly,a@example.com,,daily,,,0,Lead,,\n")
        (self.dir / "empty").mkdir()
        for p in (self.write("box", b""), self.write("h.csv", "date,from,subject\n"), self.dir / "empty"):
            code, out, _ = cli(p, "--expected", ex, "--as-of", "2026-03-10T08:00", "--tz", "UTC")
            self.assertEqual(code, 2, out)
            self.assertIn("Nightly", out)
            self.assertIn("the input holds no messages", out)
        self.assertEqual(cli(self.write("n.csv", b""))[0], 3)

    def test_header_aliases_map_and_delimiter(self):
        p = self.write("tr.csv", "\ufeffKonu;Kimden;Alınma Tarihi;Boyut\nYedekleme başarısız;Yedek <a@example.com>;09.03.2026 06:00;12 KB\nx;b@example.com;25.02.2026 06:00;1 KB\n")
        code, out, _ = cli(p, "--as-of", "2026-03-10T05:00", "--tz", "+03:00")
        self.assertEqual(code, 1)
        self.assertIn("day/month: a value above 12 proves it", out)
        self.assertIn("2026-03-09 06:00", out)
        p = self.write("o.csv", "When,Who,What\n2026-03-09T06:00Z,a@example.com,x failed\n")
        self.assertEqual(cli(p, "--as-of", "2026-03-10T05:00")[0], 3)
        self.assertEqual(cli(p, "--as-of", "2026-03-10T05:00", "--map", "date=When", "--map", "from=Who", "--map", "subject=what")[0], 1)
        self.assertEqual(cli(p, "--map", "date=Nope")[0], 3)

    def test_date_order_of_the_csv(self):
        h = "date,from,subject\n"
        p = self.write("a.csv", h + "03/04/2026 06:00,a@example.com,x\n")
        code, _, err = cli(p, "--tz", "UTC", "--as-of", "2026-04-04T00:00")
        self.assertEqual(code, 3)
        self.assertIn("--date-order", err)
        _, out, _ = cli(p, "--tz", "UTC", "--as-of", "2026-04-04T00:00", "--date-order", "dmy")
        self.assertIn("newest message 2026-04-03 06:00", out)
        _, out, _ = cli(self.write("p.csv", h + "3/14/2026 6:05:00 PM,a@example.com,x\n"), "--tz", "UTC", "--as-of", "2026-03-15T00:00")
        self.assertIn("newest message 2026-03-14 18:05", out)
        p = self.write("b.csv", h + "13/04/2026 06:00,a@example.com,x\n04/13/2026 06:00,a@example.com,x\n")
        self.assertEqual(cli(p, "--tz", "UTC")[0], 3)

    def test_other_encodings(self):
        text = "date,from,subject\n2026-03-09T06:00Z,a@example.com,işlem başarısız\n"
        p = self.write("t.csv", text.encode("cp1254"))
        code, _, err = cli(p)
        self.assertEqual(code, 3)
        self.assertIn("--encoding", err)
        self.assertIn("başarısız", cli(p, "--encoding", "cp1254", "--as-of", "2026-03-10T05:00")[1])
        self.assertIn("başarısız", cli(self.write("u.csv", text.encode("utf-16")), "--as-of", "2026-03-10T05:00")[1])

    def test_sizes(self):
        self.assertEqual([d.parse_size(x) for x in ("10", "2 KB", "1,5 MB", "1,234", "", "big")], [10, 2048, 1572864, None, None, None])


class Output(TempCase):
    def test_formula_and_control_characters(self):
        p = self.write("m.csv", 'date,from,subject\n2026-03-09T06:00Z,"=cmd@example.com","=HYPERLINK(""x"") failed"\n'
                                '2026-03-09T07:00Z,a@example.com,"  @SUM(1) failed"\n2026-03-09T08:00Z,a@example.com,"\x1b[31m-1+1 | a@b.example failed\u202e"\n')
        csv_out, md_out = self.dir / "o.csv", self.dir / "o.md"
        code, out, _ = cli(p, "--as-of", "2026-03-10T05:00", "--csv", csv_out, "--markdown", md_out)
        self.assertEqual(code, 1)
        with open(csv_out, encoding="utf-8-sig", newline="") as f:
            cells = [c for r in csv.reader(f) for c in r]
        self.assertFalse([c for c in cells if c.lstrip()[:1] in tuple("=+-@") and c.strip()])
        self.assertTrue(any(c.startswith("'=HYPERLINK") for c in cells))
        for text in (out, md_out.read_text(encoding="utf-8")):
            self.assertNotIn("\x1b", text)
            self.assertNotIn("\u202e", text)
        self.assertIn(r"\|", md_out.read_text(encoding="utf-8"))

    def test_output_never_overwrites_an_input(self):
        p = self.write("m.csv", "date,from,subject\n2026-03-09T06:00Z,a@example.com,x\n")
        before = p.read_bytes()
        self.assertEqual(cli(p, "--csv", p)[0], 3)
        self.assertEqual(cli(p, "--csv", self.dir / "o", "--markdown", self.dir / "o")[0], 3)
        self.assertEqual(p.read_bytes(), before)

    def test_usage_errors_exit_3(self):
        p = self.write("m.csv", "date,from,subject\n2026-03-09T06:00Z,a@example.com,x\n")
        for a in ((), ("nofile",), (p, "--days", "x"), (p, "--days", "0"), (p, "--as-of", "2026-03-10"), (p, "--tz", "Mars/Base"),
                  (p, "--rules", "none.csv"), (p, "--expected", p)):
            self.assertEqual(cli(*a)[0], 3, a)

    def test_no_expected_list_is_not_ok(self):
        p = self.write("m.csv", "date,from,subject\n2026-03-10T04:00Z,a@example.com,x\n")
        code, out, _ = cli(p, "--as-of", "2026-03-10T05:00")
        self.assertEqual(code, 2)
        self.assertIn("not checked", out)

    @needs_zones
    def test_sample_matches_readme(self):
        code, out, _ = cli(KIT / "sample" / "messages.csv", "--expected", KIT / "sample" / "expected.csv",
                           "--as-of", "2026-03-10T08:00", "--tz", "Europe/Istanbul")
        self.assertEqual(code, 1)
        self.assertIn(out.strip(), (KIT / "README.md").read_text(encoding="utf-8"))
        order = [out.index(t) for t in ("\nMISSING", "\nACT TODAY", "\nRUNS OUT SOON", "\nREPEATED NOISE")]
        self.assertEqual(order, sorted(order))


class Load(unittest.TestCase):
    def test_50000_messages(self):
        start = at("2026-02-03T00:00")
        kinds = ["Run failed: job-%d (%07x)", "Nightly report %d-%d", "Quota at 80%% for box%d #%d", "News %d %d",
                 "Token t%d expires in %d days"]
        m = (msg(start + timedelta(minutes=i), kinds[i % 5] % (i % 50, i), mid=str(i)) for i in range(50_000))
        t = clock.perf_counter()
        r = run(m, [exp(subject="nightly report*"), exp("weekly", name="b", subject="news*")], days=36)
        self.assertLess(clock.perf_counter() - t, 60)
        self.assertEqual(r["read"], 50_000)
        self.assertEqual(sum(p["count"] for p in r["problems"]), 10_000)

    def test_hostile_text_and_patterns(self):
        t = clock.perf_counter()
        long = ["=?" * 50_000, "=?a?q?" * 20_000, "a" * 100_000, "1." * 50_000, "5 " * 50_000, "0:0" * 40_000, "<" * 100_000,
                "in 5 " * 20_000, "#" * 100_000, "a-" * 50_000, "%5 " * 40_000, "((((" * 30_000, "1-1-" * 30_000, "ab1" * 30_000]
        for s in long:
            m = d.parse_eml(("From: a@example.com\nDate: " + s + "\nSubject: " + s + "\nContent-Type: text/html\n\n" + s).encode(), "x")
            for text in (m.subject, m.text):
                f = d.fold(text)
                RULES.classify("a", f)
                d.subject_key(f)
                d.stated_expiry(f, at("2026-03-01T00:00"), None)
                d.stated_percent(f)
            d.address(d.clean(s))
            d.parse_size(s[:200_000])
            d.iso_date(s)
        for p in ("(a+)+$", "a*" * 200 + "b", "[", "*" * 1000, "(a|a)*b"):      # text, never a regular expression
            d.Pattern(p).matches("a" * 500)
        self.assertTrue(d.Pattern("[build]*(x)").matches("[build] run (x)"))
        self.assertTrue(d.Pattern("*").matches("anything"))
        self.assertFalse(d.Pattern("error").matches("errors"))
        self.assertFalse(d.Pattern("fail").matches("failover"))
        self.assertLess(clock.perf_counter() - t, 30)


if __name__ == "__main__":
    unittest.main()
