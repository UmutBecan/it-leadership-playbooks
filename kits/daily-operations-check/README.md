# Daily operations check

A morning check for a small IT team whose systems report by e-mail. It reads an exported mailbox and answers three questions that a full inbox hides:

1. **What did not arrive?** A backup report email that is missing looks the same as a quiet day. That is how a silent backup failure lasts for weeks.
2. **What is really wrong?** Forty "run failed" messages may be two problems. Reading all forty is alert fatigue.
3. **What runs out?** Certificates, tokens, licences, domains, and storage at 70, 80, 90 percent.

One Python script, standard library only (3.10 or later). It works offline on a file you give it: no password, no connection to a mail server, nothing sent.

Companion page: the [daily, weekly and monthly checklist](checklist.md).

## Run it

```bash
git clone https://github.com/UmutBecan/it-leadership-playbooks
cd it-leadership-playbooks/kits/daily-operations-check
python tools/daily_check.py sample/messages.csv --expected sample/expected.csv --as-of 2026-03-10T08:00 --tz Europe/Istanbul
```

On Windows, Python has no time zone names of its own. If the tool says the zone is unknown, run `python -m pip install tzdata` once, or give a fixed offset such as `--tz +03:00` (a fixed offset does not follow clock changes).

Output of that command. The sample is invented: names, systems and dates are made up.

```
DAILY CHECK: ACTION NEEDED
Period 2026-02-03 08:00 to 2026-03-10 08:00 (Europe/Istanbul), newest message 2026-03-10 06:51
Messages: 119 read, 119 used, 0 skipped, 5 unclassified (not judged)
Expected reports: 62 of 67 arrived, 5 missed
Alerts: 42 messages in 4 groups

MISSING
  NEVER SEEN UPS self-test (monthly)
             last arrival none; arrived 0 of 1; missed 1: 2026-03-01; owner Facilities contact
  STOPPED    Firewall configuration backup (weekly)
             last arrival 2026-02-16 03:04; arrived 2 of 5; missed 3: 2026-02-23, 2026-03-02, 2026-03-09; owner Network engineer
  GAP        Offsite copy (weekdays)
             last arrival 2026-03-10 06:51; arrived 24 of 25; missed 1: 2026-02-26; owner Infrastructure lead

ACT TODAY
  EXPIRY     API token deploy-bot expires in 7 days
             runs out 2026-03-14, 4 days left
  QUOTA      Backup volume: storage 90% used
             90 percent used, estimate: 100 percent about 2026-03-18 (from 3 points)
  SMALL      Nightly database backup
             arrival 2026-03-10 05:26: 11 KB, usual is 99 KB; owner Infrastructure lead
  28x        [build] Run failed: nightly-tests - main (9c1caaf)
             2026-03-03 02:10 to 2026-03-09 22:05; no recovery message seen; from ci (example.com)
  1x         3 messages in quarantine for finance
             2026-03-09 16:45; recovery not known (no recovery rule); from filter (example.com)

RUNS OUT SOON (30 days)
  EXPIRY     portal.example.com sertifikasının süresi 2026-04-02 tarihinde dolacak
             runs out 2026-04-02, 23 days left
  UNCLEAR    Drawing software subscription expires on 05/04/2026
             day/month order is ambiguous; mailed 2026-03-06 09:00

STILL OPEN, QUIET (no message for 3 days, no recovery seen)
  nothing

REPEATED NOISE (recovery mailed)
  12x        [build] Run failed: sync-inventory #4111
             2026-03-05 09:00 to 2026-03-05 14:30; recovery message 2026-03-05 15:00; from ci (example.com)
  1x         DOWN: vpn-gw-01
             2026-03-08 01:12; recovery message 2026-03-08 01:31; from monitor (example.com)

NOT PROVEN
  notices without a clear value or wording: 1
```

The nightly backup report arrived that morning, on time and without an error word. It was a ninth of its usual size. That is worth a look before anything else.

## Use another tool when you can

This check runs when somebody runs it, and it only knows what was mailed.

- **You control the job.** Let the job ping a dead man's switch such as [Healthchecks](https://github.com/healthchecks/healthchecks) (open source, self-hosted or hosted). It alerts you by itself when the ping is late. It can also take [an e-mail as the ping](https://healthchecks.io/docs/email/), so for a handful of important reports this is the better choice.
- **You look after backups of many customers or many products.** Use a service that reads each vendor's backup reports, for example [Backup Radar](https://help.backupradar.com/hc/en-us/articles/16883899520027-How-to-Troubleshoot-New-Email-Based-Backups).
- **You need to know within minutes.** Use a monitoring product. A daily check is too slow for a service that is down.

It fits when reports come from appliances and vendors you cannot change, when they already land in one mailbox, or as a second look at whether the monitoring itself went quiet. A short search in December 2026 found many ping-based tools, and no small offline tool that compares an exported mailbox with a list of expected reports.

## Your own mailbox

Export the folder where the reports arrive. INPUT can be:

| Input | Notes |
|---|---|
| mbox file | Thunderbird folder file, Google Takeout, and others |
| Folder of `.eml` files | Subfolders included. Outlook `.msg` files are counted as unreadable; save as `.eml` |
| CSV | Needs date, from and subject. Size and snippet are optional. Common English and Turkish column names are recognised; others with `--map date="My column"` |

Then write your own `expected.csv`. This file is the useful part: it is the list of reports somebody would miss.

| Column | Meaning |
|---|---|
| `name`, `owner` | What it is, and who acts when it is missing |
| `sender_pattern`, `subject_pattern` | At least one. Always set `sender_pattern` when you can: without it, any sender who uses the same subject counts as the report. See patterns below |
| `schedule` | `daily`, `weekdays`, `weekly`, `monthly` |
| `day`, `time` | Optional. Weekly: `mon` to `sun`. Monthly: `1` to `31` or `last`; in a short month 31 means the last day. Without them, one report per calendar day, week or month is enough |
| `grace_hours` | How late is still fine |
| `min_size_kb`, `min_attachment_kb` | Optional smallest size of the message or of its attachments |

`time` is local time in `--tz`, so a 06:00 report stays a 06:00 report when the clocks change.

Replies, forwards, read receipts and automatic answers (`RE:`, `FW:`, `YNT:`, `İLT:`, "Automatic reply") do not count as arrivals; a note says how many there were. If your report really arrives as a forward, start the subject pattern with that prefix.

If the subject pattern matches only successful reports, a failed run shows as missing. If it matches both, a failed run counts as arrived and shows as an alert. Both work; choose one on purpose.

**Patterns** are plain words, not regular expressions. `|` separates alternatives, `*` stands for any text. Capital letters and accents do not matter. `error` matches the whole word; `error*` also matches `errors`.

**Rules.** [`rules.csv`](rules.csv) sorts subjects into alert, recovery, expiry and quota, with English and Turkish words. The first matching row wins. `ignore` rows come first: they blank phrases such as "0 failed". Add rows for your own systems, or pass another file with `--rules`.

One rule protects you from bad wording: **a recovery closes an alert only when nothing but the same item is left** after the known state words are taken out. It must also come later, from the same sender and in the same group. "Backup of VM 1002 succeeded" does not close "Backup of VM 1001 failed", and "Backup job not successful" closes nothing. The price is that some real recoveries do not close their alert, for example "Backup job succeeded in 5 min". The item then stays open until a person looks.

`key_until` is for alert rows. It names a separator, and only the text before the last such separator identifies the problem. The default file has one: `[org/repo] PR run failed: tests - Fix login (abc1234)` is grouped as `[org/repo] PR run failed: tests`, so ten commits on one broken workflow are one line. Two repositories or two workflows never share a line. A title that holds ` - ` itself gives an extra line, not a merged one.

## Reading the result

| Word | Meaning |
|---|---|
| NEVER SEEN | Expected, and not once in the input |
| STOPPED / MISSED | The last two or more, or the last one, did not arrive |
| GAP | One or more were missed, and it arrives again |
| arrived 24 of 25 | Reports that arrived, of those that were due in the period. The line at the top adds up all rows |
| SMALL | The latest arrival, or one of the last 3 days, is below your minimum, or below half of the median of the last 30 |
| UNCLEAR | A notice whose date, percentage or wording is not clear: 05/04/2026 (pass `--date-order dmy` if you know the order), "has not expired", "disk space 5%" (used or free?), a forwarded "expires in 30 days" |
| open for: 2, 3 | One line holds several items that differ only in these words |
| still open, quiet | No message for 3 days and no recovery seen. Quiet is not solved |
| recovery not known | No recovery rule exists for this kind of alert. It does not mean solved |
| estimate | A straight line through at least two quota messages. It ignores weekends, clean-ups and growth jumps |

"Act today" holds alerts from the last 3 days without a recovery message, expiry within 7 days, and usage of 90 percent or more. A gap older than 3 days stays in the list but no longer sets the exit code.

| Exit code | Meaning |
|---|---|
| 0 | Nothing needs attention |
| 1 | Action needed. "Not proven" lines may be printed as well |
| 2 | Not proven: the input is shorter than a schedule, the newest message is over 24 hours old, no mail at all for more than 8 days, messages could not be read, a notice is unclear, or an older alert has no recovery message |
| 3 | Input error |

Options: `--days` (look back, default 35; monthly reports are always judged over at least 70 days, if the input goes back that far), `--soon-days` (default 30), `--as-of`, `--tz`, `--date-order`, `--map`, `--encoding`, `--markdown FILE`, `--csv FILE`. The two files hold everything the screen shortens, including unclassified messages.

## Limits

**What reading subject lines cannot do.** The text of a mail is written for people, and this tool does not understand it. It compares words.

- It cannot know what a sentence means. A negated, conditional or partial message is kept open or marked UNCLEAR when the tool recognises the wording. The list of such words is short, English and Turkish, and not complete.
- A subject that matches no row is only counted as "unclassified (not judged)". It is not checked, and it does not change the exit code. Exit code 0 means that nothing the rules recognise needs attention. It is not proof that all is well.
- It cannot tell two items apart when the subject does not name them. "Backup failed" and "Backup succeeded" from one sender look like the same job, even if the bodies name two servers. Put the machine name in the subject.
- It cannot see a wrong statement. A job that mails "success" and copied nothing is a success here, unless the size gives it away.

Use the result to decide what to open first, not as the record that a job worked.

Other limits:

- It knows only what was mailed, and only what is in the export. A filter that moves reports to another folder looks like a stopped report.
- **An arriving report is not proof that a backup can be restored.** Test that separately: [disaster recovery test plan](../../templates/disaster-recovery-test-plan.md), [test report](../../templates/disaster-recovery-test-report.md), and [how to run the test](../../case-studies/01-disaster-recovery-test.md).
- Alerts and recoveries are read from the subject only. A report named "Backup report" with a failure inside the body is not seen as a failure. The body is used only for expiry dates and percentages that the subject leaves out.
- The sender address is not verified. Anyone can write one.
- Sizes are message sizes from the export. A report can have the usual size and still be wrong.
- A message without a time zone needs `--tz`; without it the tool stops. Times in `--tz` that do not exist or occur twice on a clock-change night are resolved the way Python does, to within an hour.
- Read the number of unclassified messages: a jump means the rules need a new row.
- There is no "seen" mark. An open item is listed again every day until a recovery arrives or it leaves the period.

## Privacy

The output holds message subjects, and the CSV also holds sender addresses. Keep both internal, and keep exports out of any repository. Ask who may read the mailbox before you export it; use a shared mailbox for system reports, not a person's own.

## Tests

From the repository root: `python -m unittest discover -s tests`. They cover negated and mixed wording in both languages, clock changes, month ends, encoded and folded subjects, broken dates, duplicates, empty input, 50,000 messages and hostile text.
