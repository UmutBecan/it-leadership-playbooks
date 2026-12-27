# Daily operations check

A morning check for a small IT team whose systems report by e-mail. It reads an exported mailbox and answers four questions:

1. **What did not arrive?** A backup report that is missing looks the same as a quiet day.
2. **What is wrong?** Forty "run failed" messages may be two problems.
3. **What runs out?** Certificates, tokens, licences, domains, storage.
4. **What must a person read?** Everything the tool does not understand.

> **The design rule: what the tool does not recognise is shown, never passed over.** It compares words and does not understand text, so no word list is complete. A message that no rule recognises is listed under READ YOURSELF. While that list is not empty, the headline is not "nothing needs attention" and the exit code is at least 2. You make the list shorter by naming the mail you know to be harmless, one line at a time.

Python 3.10 or later, standard library only. It works offline on a file you give it: no password, no connection to a mail server, nothing sent. Companion page: the [daily, weekly and monthly checklist](checklist.md).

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
Messages: 119 read, 119 used, 0 skipped, 5 to read yourself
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

READ YOURSELF (not understood, so not judged; newest first)
  1x         What is new in March
             2026-03-06 10:00; no rule knows this subject; from vendor newsletter
             line: info,,vendor newsletter,what is new in march,,
  4x         What is new in February
             2026-02-06 10:00 to 2026-02-27 10:00; no rule knows this subject; from vendor newsletter
             line: info,,vendor newsletter,what is new in february,,
  The lines are suggestions. Read the mail first. If it is harmless, add its line to rules.csv: the group then stays
  quiet while the wording is the same. '#' stands for any number, date or id: do not use it when the number is the news.
  A report you wait for belongs in expected.csv instead.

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

ARRIVED, STATE NOT STATED (accepted in the expected list)
  1x         Monthly licence usage report
             2026-02-28 18:10; from licences (example.com)
  2x         Weekly configuration backup of fw-01
             2026-02-09 03:04 to 2026-02-16 03:04; from fw-01 (example.com)

NOT PROVEN
  messages the tool does not understand, listed under READ YOURSELF: 5
  notices without a clear value or wording: 1
```

The nightly backup report arrived that morning, on time and without an error word. It was a ninth of its usual size. That is worth a look before anything else.

## The first days: make READ YOURSELF short

On the first day the list is long. Go through it once:

- **It is a report you wait for:** add it to `expected.csv`.
- **It is a failure:** add its wording to an `alert` row in `rules.csv`, so that it is counted and grouped.
- **It is harmless:** copy the printed `line:` into `rules.csv`. It is a suggestion. Read the mail before you use it.

The printed line is an `info` row. It fits the whole subject, word by word, from that sender only. If a word is added or changed, the message is listed again. `#` stands for one number, date or id, and the tool prints it only where the value already changed between messages. Do not use `#` when the number is the news ("0 of 5 disks fine"). You may write `*` for any words, or leave the pattern empty for a whole sender; such a wide row never hides an alert, an expiry notice or a quota notice.

A good word is not enough. "Backup completed, vault sealed" is listed, because the tool knows only half of it. Good news counts in two cases: it is about an item that was seen as a problem, or it is an expected report that says nothing else.

## Your own mailbox

Export the folder where the reports arrive. INPUT can be:

| Input | Notes |
|---|---|
| mbox file | Thunderbird folder file, Google Takeout, and others |
| Folder of `.eml` files | Subfolders included. Outlook `.msg` files are counted as unreadable; save as `.eml` |
| CSV | Needs date, from and subject. Size and snippet are optional. Common English and Turkish column names are recognised; others with `--map date="My column"` |

Then write your own `expected.csv`: the list of reports somebody would miss.

| Column | Meaning |
|---|---|
| `name`, `owner` | What it is, and who acts when it is missing |
| `sender_pattern`, `subject_pattern` | At least one. Set `sender_pattern` when you can: without it, any sender with the same subject counts as the report |
| `schedule` | `daily`, `weekdays`, `weekly`, `monthly` |
| `day`, `time` | Optional. Weekly: `mon` to `sun`. Monthly: `1` to `31` or `last`; in a short month 31 means the last day. `time` is local time in `--tz`. Without them, one report per calendar day, week or month is enough |
| `grace_hours` | How late is still fine |
| `min_size_kb`, `min_attachment_kb` | Optional smallest size of the message or of its attachments |
| `arrival_is_enough` | `yes`: the subject never says how it went, and you accept that. The report is listed under "Arrived, state not stated" and does not change the exit code. Empty or `no`: a subject without a known state goes to READ YOURSELF |

Replies, forwards, read receipts and automatic answers do not count as arrivals; a note says how many there were. If your report really arrives as a forward, start the subject pattern with that prefix (`FW:`).

If the subject pattern matches only successful reports, a failed run shows as missing. If it matches both, a failed run counts as arrived and shows as an alert. Choose one on purpose.

## Rules

[`rules.csv`](rules.csv) sorts subjects, with English and Turkish words. Patterns are plain words, not regular expressions. `|` separates alternatives, `*` stands for any text, capital letters and accents do not matter. `error` matches the whole word; `error*` also matches `errors`. Pass another file with `--rules`.

| Class | What it does |
|---|---|
| `info` | Known and harmless: the whole subject must fit |
| `ignore` | Blanks a phrase such as "0 failed" before the other rows are tested. The rest of the subject is still read |
| `alert`, `expiry`, `quota` | A problem, a date, a percentage. The first matching row wins |
| `recovery` | Ends a problem of the groups it names |

**A recovery closes an alert only when the same item is left** after the state words are taken out, and when it comes later, from the same sender, in the same group. If the notice names a host in its text, the recovery must name it too. So "Backup of VM 1002 succeeded" does not close "Backup of VM 1001 failed". The price: "Backup job succeeded in 5 min" does not close "Backup job failed". Both stay on the screen until a person looks.

`key_until` is for alert rows. Only the text before the last such separator identifies the problem, so ten commits on one broken workflow are one line.

## Reading the result

| Word | Meaning |
|---|---|
| NEVER SEEN | Expected, and not once in the input |
| STOPPED / MISSED | The last two or more, or the last one, did not arrive |
| GAP | One or more were missed, and it arrives again |
| SMALL | An arrival of the last 3 days, or the latest, is below your minimum, or below half of the median of the last 30 |
| UNCLEAR | An expiry or quota notice without one clear value: 05/04/2026 (pass `--date-order dmy` if you know the order), a date that does not stand next to the expiry wording, "disk space 5%" (used or free?) |
| open for: 2, 3 | One line holds several items that differ only in these words |
| still open, quiet | No message for 3 days and no recovery seen. Quiet is not solved |
| recovery not known | No recovery rule exists for this kind of alert. It does not mean solved |
| estimate | A straight line through at least two quota messages. It ignores weekends, clean-ups and growth jumps |

"Act today" holds alerts from the last 3 days without a recovery message, expiry within 7 days, and usage of 90 percent or more. When a mail states several expiry dates, each is listed or the mail is UNCLEAR. A gap older than 3 days stays in the list but no longer sets the exit code.

| Exit code | Meaning |
|---|---|
| 0 | Nothing needs attention: every message was recognised, and none is a problem |
| 1 | Action needed. "Not proven" lines may be printed as well |
| 2 | Not proven: there are messages to read yourself, a notice is unclear, an older alert has no recovery message, no expected list was given, or the export is too short, too old, has a hole of more than 8 days, or holds unreadable messages |
| 3 | Input error |

Options: `--days` (look back, default 35; monthly reports are judged over at least 70 days, if the input goes back that far), `--soon-days` (default 30), `--as-of`, `--tz`, `--date-order`, `--map`, `--encoding`, `--markdown FILE`, `--csv FILE`. The two files hold everything the screen shortens.

## Limits

- **It cannot see a wrong statement.** A job that mails "success" and copied nothing is a success here, unless the size gives it away. An arriving report is not proof that a backup can be restored. Test that separately: [disaster recovery test plan](../../templates/disaster-recovery-test-plan.md), [test report](../../templates/disaster-recovery-test-report.md), and [how to run the test](../../case-studies/01-disaster-recovery-test.md).
- **It reads the subject for alerts and recoveries.** A failure that stands only in the body is not seen when the subject is recognised as good. The body is used for expiry dates, percentages and host names.
- **A clear value hides what stands beside it.** "Certificate expires 2026-12-12, revoked today" is read as a date that is far away. A note says how many such notices there were; the CSV lists them.
- **It cannot tell two items apart when neither subject nor text names them.** Alerts that differ only in a number ("server 2", "server 3") share one line, which shows the latest subject and names the others (`open for: 2, 3`).
- It knows only what was mailed, and only what is in the export. A filter that moves reports to another folder looks like a stopped report.
- Your own `info` rows are trusted. Look through them once a year.
- The sender address is not verified. Anyone can write one.
- A message without a time zone needs `--tz`; without it the tool stops.
- There is no "seen" mark. An open item is listed every day until a recovery arrives or it leaves the period.

## Use another tool when you can

This check runs when somebody runs it, and it only knows what was mailed.

- **You control the job.** Let the job ping a dead man's switch such as [Healthchecks](https://github.com/healthchecks/healthchecks) (open source, self-hosted or hosted). It alerts you by itself when the ping is late. It can also take [an e-mail as the ping](https://healthchecks.io/docs/email/).
- **You look after backups of many customers or many products.** Use a service that reads each vendor's backup reports, for example [Backup Radar](https://help.backupradar.com/hc/en-us/articles/16883899520027-How-to-Troubleshoot-New-Email-Based-Backups).
- **You need to know within minutes.** Use a monitoring product.

It fits when reports come from appliances and vendors you cannot change, when they already land in one mailbox, or as a second look at whether the monitoring itself went quiet.

## Privacy

The output holds message subjects. The suggested lines, the Markdown file and the CSV also hold sender addresses. Keep them internal, and keep exports out of any repository. Ask who may read the mailbox before you export it; use a shared mailbox for system reports, not a person's own.

## Tests

From the repository root: `python -m unittest discover -s tests`. They cover the design rule, mixed and negated wording in both languages, several dates in one mail, clock changes, month ends, encoded subjects, broken dates, duplicates, empty input, 50,000 messages and hostile text.
