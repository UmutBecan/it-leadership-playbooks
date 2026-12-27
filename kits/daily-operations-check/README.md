# Daily operations check

A morning check for a small IT team whose systems report by e-mail. It reads an exported mailbox and answers three questions:

1. **What did not arrive?** A backup report that is missing looks the same as a quiet day.
2. **What is wrong?** Forty "run failed" messages may be two problems.
3. **What must a person read?** Expiry and quota notices, word for word, and everything the tool does not know.

> **The design rule: no free text is interpreted.** The tool compares words. It does not read a date, a percentage or a "not" out of a mail, and it gives no "days left". What it cannot prove is shown, and the exit code is then not 0.

**Point it at the mailbox or folder that receives system reports, not at a personal inbox.** In a personal inbox most mail lands in READ YOURSELF.

## Run it

```bash
git clone https://github.com/UmutBecan/it-leadership-playbooks
cd it-leadership-playbooks/kits/daily-operations-check
python tools/daily_check.py sample/messages.csv --expected sample/expected.csv --as-of 2026-03-10T08:00 --tz Europe/Istanbul
```

On Windows, run `python -m pip install tzdata` once, or use a fixed offset such as `--tz +03:00`.

Python 3.10 or later, standard library only. It works offline on a file you give it: no password, no connection to a mail server, nothing sent. Companion page: the [daily, weekly and monthly checklist](checklist.md). Tests, from the repository root: `python -m unittest discover -s tests`. Output (the sample is invented; look at SMALL first: the backup arrived on time, without an error word, at a ninth of its usual size):

```
DAILY CHECK: ACTION NEEDED
Period 2026-02-03 08:00 to 2026-03-10 08:00 (Europe/Istanbul), newest message 2026-03-10 06:51
Messages: 115 read, 115 used, 0 skipped, 4 to read yourself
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
  SMALL      Nightly database backup
             arrival 2026-03-10 05:26: 11 KB, usual is 99 KB; owner Infrastructure lead
  28x        [build] Run failed: nightly-tests - main (9c1caaf)
             2026-03-03 02:10 to 2026-03-09 22:05; no recovery message seen; from ci (example.com)
  1x         3 messages in quarantine for finance
             2026-03-09 16:45; recovery not known (no recovery rule); from filter (example.com)

RUNS OUT OR FILLS UP (read the text; notices of the last 14 days, newest first)
  1x         portal.example.com sertifikasının süresi 2026-04-02 tarihinde dolacak
             2026-03-08 09:00; from certificate service
             line: info,,certificate service,portal.example.com sertifikasinin suresi 2026-04-02 tarihinde dolacak,,
  1x         Drawing software subscription is about to expire
             2026-03-06 09:00; from licence team
             text: Your subscription ends on 05/04/2026.
             line: info,,licence team,drawing software subscription is about to expire,,
  1x         Backup volume: storage 90% used
             2026-03-06 07:00; from storage array
             line: info,,storage array,backup volume storage 90% used,,
  Not interpreted: open the mail and decide. The line silences this subject from this sender. A subject without
  a number then stays silent whatever its text says.

READ YOURSELF (not understood, so not judged; newest first)
  4x         What is new in February
             2026-02-06 10:00 to 2026-02-27 10:00; no rule knows this subject; from vendor newsletter
             line: info,,vendor newsletter,what is new in february,,
  The lines are suggestions. Read the mail first. If it is harmless, add its line to rules.csv: the group then stays
  quiet while the wording is the same. '#' stands for any number, date or id: do not use it when the number is the news.
  A report you wait for belongs in expected.csv instead.

REPEATED NOISE (recovery mailed)
  12x        [build] Run failed: sync-inventory #4111
             2026-03-05 09:00 to 2026-03-05 14:30; recovery message 2026-03-05 15:00; from ci (example.com)
  1x         DOWN: vpn-gw-01
             2026-03-08 01:12; recovery message 2026-03-08 01:31; from monitor (example.com)

NOT PROVEN
  messages the tool does not understand, listed under READ YOURSELF: 4

NOTES
  Accepted on arrival alone, the subject states no result: Firewall configuration backup (2), Licence usage report (1).
```

## The first days

- **READ YOURSELF holds a report you wait for:** add it to `expected.csv`. **A failure:** add its wording to an `alert` row in `rules.csv`. **Harmless:** read the mail, then copy the printed `line:` into `rules.csv`.
- The line is an `info` row. It fits the whole subject, word by word, from that sender. `#` stands for one number, date or id that does not start with a letter, so never for a name such as SRV10001. The tool prints it only where the value already changed; "differs in: 1001, 1002" names the values. No pattern means the whole sender; such a row never hides an alert or a notice.
- **An expiry or quota notice keeps the exit code at 1** until you add its line. After `--notice-days` it moves to the short block OLDER NOTICES, and the exit code is at least 2 until it is older than `--days`. A renewal mail does not end it. A line for a subject without a number also hides the next notice with other text in the body.

## Your own mailbox

INPUT is the exported system report mailbox: an mbox file (Thunderbird, Google Takeout), a folder of `.eml` files, or a CSV with date, from and subject; size and snippet (the body) are optional. Common English and Turkish column names are recognised, others with `--map date="My column"`. Outlook `.msg` files are counted as unreadable. An mbox line that starts with `From ` and may or may not begin a new message makes the file NOT PROVEN; the line number is printed, so open the file there. Then write `expected.csv`, the reports somebody would miss:

| Column | Meaning |
|---|---|
| `name`, `owner` | What it is, and who acts when it is missing |
| `sender_pattern`, `subject_pattern` | At least one. Without a sender, any sender with that subject counts |
| `schedule`, `day`, `time` | `daily`, `weekdays`, `weekly` (`mon` to `sun`) or `monthly` (`1` to `31`, `last`). `time` is local time in `--tz`. Without day and time, one report per day, week or month is enough |
| `grace_hours`, `min_size_kb`, `min_attachment_kb` | How late is still fine; optional smallest sizes |
| `arrival_is_enough` | `yes`: the subject never states a result, and you accept that. Only a subject made of the words of `subject_pattern`, dates and times is accepted; any other word, and the signs `!`, `?` and `=`, send it to READ YOURSELF. Punctuation such as `. , : ; - / ( )` is ignored |

Replies, forwards and automatic answers are not arrivals, unless the subject pattern starts with `FW:`. If the pattern also matches failed runs, a failed run counts as arrived and shows as an alert.

## Rules

[`rules.csv`](rules.csv) sorts subjects, with English and Turkish words; the first matching row wins. `|` separates alternatives, `*` stands for any text, capitals and accents do not matter. `error` is the whole word; `error*` also matches `errors`.

Classes: `info` is known and harmless. `ignore` blanks a phrase such as "0 failed" before the other rows are tested. `alert` is a problem; with `key_until`, only the text before the last such separator identifies it. `notice` is something that runs out or fills up, shown word for word. `recovery` ends a problem of the groups it names.

**A recovery closes only an identical item:** later, same sender, same group, and the same words in the subject and in the body, once state words, dates and times are taken out. This also holds when the subject names a machine: "M365 backup succeeded" for one tenant does not close "M365 backup failed" for another. A recovery dated later than the check time closes nothing. The price: after a true recovery with another body ("took 5 min", "took 6 min") the alert stays on the screen until a person looks. A good word alone is listed too, unless it closes an alert or an expected report says nothing else: "Backup completed, vault sealed" is half understood.

## Reading the result

STOPPED means the last two or more did not arrive, MISSED the last one; GAP means it arrives again. SMALL is below your minimum or below half of the usual (median) size. "Open for: 2, 3" names what differs inside one line. "Quiet" and "recovery not known" do not mean solved.

| Exit code | Meaning |
|---|---|
| 0 | Every subject in the `--days` period was recognised and none asks for anything. The headline says so when an older gap is still listed |
| 1 | Action needed: a missing or small report, an alert of the last 3 days, or an expiry or quota notice of the last `--notice-days` |
| 2 | Not proven: mail to read yourself, an older notice or alert that is still open, no expected list, mail dated later than `--as-of`, or an export that is too short, too old, has a hole of more than 8 days or holds unreadable mail |
| 3 | Input error |

Without `--as-of` the check time is now, and mail with a later date (a fast clock, a wrong `--tz`) is judged like any other. With `--as-of` later mail is not judged: it is listed under NOT PROVEN.

Options: `--days` (default 35), `--notice-days` (default 14), `--as-of`, `--tz`, `--date-order` (CSV date column), `--map`, `--encoding`, `--rules`, `--markdown FILE`, `--csv FILE`. The two files hold everything the screen shortens.

## Limits

- **It cannot see a wrong statement.** A job that mails "success" and copied nothing is a success here, unless the size gives it away. Test the restore: [test plan](../../templates/disaster-recovery-test-plan.md), [how to run it](../../case-studies/01-disaster-recovery-test.md).
- **Only the subject is judged.** Failure words, dates or percentages in the body of a mail with a good, known subject are not seen. A notice shows its body line only when its subject has no number. Open the mail before you decide.
- Items that neither subject nor text tells apart are one item. Your own `info` rows are trusted. The sender address is not verified. It knows only what is in the export and in the `--days` period: an expiry notice mailed before that is not shown. There is no "seen" mark: an open item is listed every day.
- The output holds subjects, lines of mail text and sender addresses. Keep it internal and out of any repository. Ask who may read the mailbox before you export it.

## Use another tool when you can

If you control the job, let it ping a dead man's switch such as [Healthchecks](https://github.com/healthchecks/healthchecks), which alerts you by itself. For the backups of many customers, use a service that reads vendor reports, for example [Backup Radar](https://help.backupradar.com/hc/en-us/articles/16883899520027-How-to-Troubleshoot-New-Email-Based-Backups). To know within minutes, use monitoring. This check fits systems you cannot change that already mail to one mailbox.
