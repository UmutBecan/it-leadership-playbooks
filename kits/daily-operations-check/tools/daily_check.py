"""Morning check for a team whose systems report by e-mail. Reads an exported mailbox, offline.

  1. What did not arrive?       expected reports compared with the messages received
  2. What is really wrong?      repeated alerts grouped into problems, with recovery if one was mailed
  3. What must a person read?   expiry and quota notices, word for word, and everything no rule knows

Design rule: the tool never interprets free text. It reads no date, percentage or 'not' out of a mail. What it cannot
prove from words that are the same is shown, and the result is then never "nothing needs attention".

Usage: python tools/daily_check.py INPUT --expected expected.csv --tz Europe/Istanbul
INPUT is an mbox file, a folder of .eml files (or one .eml), or a CSV. Nothing is sent or changed.
Exit codes: 0 nothing needs attention, 1 action needed, 2 not proven or something to read, 3 input error.
Python 3.10+, standard library only. The reading of files is in read_mail.py.
"""
import argparse
import csv
import io
import re
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from statistics import median

from read_mail import MAX_SUBJECT, MAX_TEXT, UTC, InputError, address, clean, fold, iso_date, open_csv, read_input, zone_of

DAY = timedelta(days=1)
RECENT = timedelta(days=3)      # a gap or an alert this young needs action; Friday is still seen on Monday
STALE = timedelta(hours=24)     # newest message older than this: the export may be old
MONTHLY = timedelta(days=70)    # monthly reports are judged over at least this long: it always holds a whole month
SILENCE = timedelta(days=8)     # no mail at all for longer than this: the export may have a hole
SMALL, SMALL_MIN_HISTORY = 0.5, 4       # smaller than half of the usual size, once 4 arrivals are known
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# ---------- text ----------

class Pattern:
    """Plain words, not a regular expression, so no pattern can hang the run. '|' separates alternatives, '*' stands for
    any text. Letters and digits at an edge match whole words only: 'error' does not match 'errors', 'error*' does."""

    def __init__(self, text):
        self.text, self.alts = text.strip(), []
        for alt in self.text.split("|"):
            alt = " ".join(fold(alt).split())
            pieces = [p for p in alt.split("*") if p]
            out = []
            for n, p in enumerate(pieces):      # a piece before a '*' reaches to the end of its word
                left = r"(?<![^\W_])" if n == 0 and alt[0] != "*" and p[0].isalnum() else ""
                right = "" if not p[-1].isalnum() else r"(?![^\W_])" if n == len(pieces) - 1 and alt[-1] != "*" else r"[^\W_]*"
                out.append(re.compile(f"{left}({re.escape(p)}){right}"))
            if out:
                self.alts.append((sum(map(len, pieces)), out))
        if self.text and not self.alts and "*" not in self.text:
            raise InputError(f"pattern has no words: {text!r}")

    @staticmethod
    def _spans(s, pieces, pos=0):
        """Places of the pieces of one alternative, or None."""
        out = []
        for p in pieces:
            m = p.search(s, pos)
            if not m:
                return None
            pos = m.end(1)
            out.append(m.span())
        return out

    def matches(self, folded):      # empty, or only stars: everything fits
        return not self.alts or any(self._spans(folded, a) for _, a in self.alts)

    def blank(self, folded):
        """Remove the matched phrases. An alternative that matches only in part removes nothing."""
        for _, alt in self.alts:
            spans = self._spans(folded, alt)
            while spans:
                end = len(folded)
                for i, j in reversed(spans):
                    folded, end = folded[:i] + " " + folded[min(j, end):], i
                spans = self._spans(folded, alt, spans[0][0])
        return " ".join(folded.split())

    @classmethod
    def union(cls, patterns):
        """All alternatives in one, longest first, so 'not completed' goes before 'completed'."""
        p = cls("")
        p.alts = sorted((a for x in patterns for a in x.alts), key=lambda a: -a[0])
        return p


# Dates and times are found only to be set aside, so that a daily report is one subject. Their value is never used.
_DAY, _SEP = "(?:0?[1-9]|[12][0-9]|3[01])", "([-/.])"
_NAME = ("(?:january|jan|ocak|february|feb|subat|march|mar|mart|april|apr|nisan|may|mayis|june|jun|haziran|july|jul|temmuz|"
         "august|aug|agustos|september|sept?|eylul|october|oct|ekim|november|nov|kasim|december|dec|aralik)")
STAMP = (rf"(?<![0-9])(?<![0-9]\.)(?:20[0-9]{{2}}{_SEP}{_DAY}\1{_DAY}(?:t[0-9]{{2}}:[0-9]{{2}}(?::[0-9]{{2}})?)?|"
         rf"{_DAY}{_SEP}{_DAY}\2(?:20[0-9]{{2}})|"
         rf"(?:0[1-9]|[12][0-9]|3[01]){_SEP}(?:0[1-9]|1[0-2])\3[0-9]{{2}}|"
         rf"{_DAY}(?:st|nd|rd|th)?[ .-]{{1,3}}{_NAME}\b(?:[ ,.-]{{1,3}}20[0-9]{{2}})?|"
         r"[0-9]{1,2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?)(?!\.?[0-9])"
         rf"|\b{_NAME}[ .]{{1,3}}{_DAY}(?:st|nd|rd|th)?(?![0-9])(?:[ ,]{{1,3}}20[0-9]{{2}}(?![0-9]))?")
NUMBER = r"#?[0-9]+(?:[.,][0-9]+)*%?"
RE_STAMP = re.compile(STAMP)
# A date, a number, a word with its inner '-' and '.', or a symbol that may carry meaning (a cross, a tick, ? ! =).
RE_WORDS = re.compile(STAMP + r"|(?<![\w-])" + NUMBER + r"(?![\w-])|[^\W_]+(?:[-.][^\W_]+)*|"
                      r"[^\w\s.,:;()\[\]{}\"'`\u2019/\\|*~+&@-]")
RE_ID = re.compile(NUMBER + r"|(?=[a-f]*[0-9])[0-9a-f]{7,64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|.*[0-9]{5}.*")
# '#12' is a run number only right after 'run' or 'build', or after 'Run failed:'. Elsewhere it may be a name.
RE_RUN = re.compile(r"\b(run|build|pipeline|workflow)( | (?:fail|succe|pass|fix|complet|cancel|recover)[a-z]*:[^#\n]{1,200})"
                    r"#[0-9]+\b", re.I)
RE_COMMIT = re.compile(r"\b(run|build|pipeline|workflow)\b(.*)\((?=[a-f]*[0-9])[0-9a-f]{7,40}\)$", re.I)
RE_PREFIX = re.compile(r"^(?:(?:re|fw|fwd|ynt|ilt) ?: ?){1,5}")
RE_NOT_A_REPORT = re.compile(r"^(?:\[[^\]]{1,40}\] ?){0,3}(?:(?:re|fw|fwd|ynt|ilt|aw|wg|read|okundu|recall|undeliverable|"
                             r"teslim edilemedi) ?:|(?:automatic reply|auto(?:matic)?[- ]?(?:reply|response)|out of office|"
                             r"otomatik (?:yanit|cevap)|ofis disinda)\b)")
# Words that change nothing about which item is meant. Any other word that is left makes it another item.
AUXILIARY = frozenset("is are has have been was were the your in on at of until tarihinde".split())


def no_run_id(text):
    return RE_COMMIT.sub(r"\1\2", RE_RUN.sub(r"\1\2", text))


@lru_cache(maxsize=200_000)
def words(folded):
    return tuple(m[0] for m in RE_WORDS.finditer(folded))


def loosen(word):
    """'#' for a date, a number or an id. Names such as srv-01 and IP addresses stay, so two machines are two problems."""
    return "#" if RE_STAMP.fullmatch(word) or word.count(".") != 3 and RE_ID.fullmatch(word) else word


def loosen_number(word):
    """The same, but a word that starts with a letter stays: SRV10001 is a name."""
    return word if word[0].isalpha() and not RE_STAMP.fullmatch(word) else loosen(word)


def bare(folded):
    """The words without dates, times and auxiliary words. Every other number and word stays."""
    return [w for w in words(folded) if w != "#" and w not in AUXILIARY and not RE_STAMP.fullmatch(w)]


def subject_key(folded):
    return tuple(map(loosen, words(folded)))


def quote(m):
    """The first line of the body with a number, when the subject has none: verbatim, cut to the part around the number."""
    alone = r"(?<![^\W_])(?<![^\W_][-.])[0-9]"      # the 01 of srv-01 is a name
    if re.search(alone, m.subject):
        return ""
    lines = (m.text or "").split("\n")
    at = next(((ln, x.start()) for rx in (alone, "[0-9]") for ln in lines if (x := re.search(rx, ln))), None)
    if not at:
        return "no number in the subject or the body: open the mail"
    line, i = at[0], max(0, at[1] - 80)
    return ("..." if i else "") + line[i:i + 160] + ("..." if len(line) > i + 160 else "")


# ---------- expected reports ----------

class Expected:
    def __init__(self, row, line):
        def bad(why):
            raise InputError(f"expected list, row {line} ({row.get('name') or 'no name'}): {why}")

        def number(key, top=1e9):
            v = row.get(key, "").strip().replace(",", ".")
            try:
                n = float(v) if v else None
            except ValueError:
                n = -1.0
            if n is not None and not 0 <= n < top:
                bad(f"{key} must be a number from 0 to {top:g}")
            return n
        self.name, self.owner = clean(row.get("name", ""), 80), clean(row.get("owner", ""), 60) or "NOT SET"
        if not self.name:
            bad("name is empty")
        s, t = row.get("sender_pattern", "").strip(), row.get("subject_pattern", "").strip()
        if not s and not t:
            bad("give a sender or a subject pattern, otherwise every message matches")
        self.sender, self.subject = Pattern(s), Pattern(t)
        self.words = set(words(fold(re.sub(r"[|*]", " ", t))))
        enough = fold(row.get("arrival_is_enough", "")).strip()
        if enough not in ("", "yes", "no"):
            bad("arrival_is_enough must be yes, no or empty")
        self.arrival_is_enough = enough == "yes"
        self.schedule = fold(row.get("schedule", "")).strip()
        if self.schedule not in ("daily", "weekdays", "weekly", "monthly"):
            bad("schedule must be daily, weekdays, weekly or monthly")
        self.grace = timedelta(hours=number("grace_hours", 24 * 60) or 0)
        self.min_kb, self.min_att_kb = number("min_size_kb"), number("min_attachment_kb")
        day, at = fold(row.get("day", "")).strip(), row.get("time", "").strip()
        self.day, self.at = None, None
        if at:
            if not re.fullmatch(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]", at):
                bad("time must be HH:MM")
            self.at = time(*map(int, at.split(":")))
        if day and self.schedule == "weekly" and day[:3] in WEEKDAYS:
            self.day = WEEKDAYS.index(day[:3])
        elif day and self.schedule == "monthly" and (day == "last" or day.isdecimal() and 1 <= int(day) <= 31):
            self.day = 31 if day == "last" else int(day)
        elif day:
            bad("day is mon to sun for weekly, 1 to 31 or last for monthly, and empty for the others")
        if self.at and self.schedule in ("weekly", "monthly") and self.day is None:
            bad("time needs a day for weekly and monthly")
        self.fixed = self.at is not None or self.day is not None

    def slots(self, begin, end, zone):
        """Slots (label date, window start, due, deadline), all in UTC. Wall-clock times follow the zone,
        so a 06:00 report stays a 06:00 report across a clock change."""
        def utc(d, t=time(0)):
            return datetime.combine(d, t, zone).astimezone(UTC)
        d, last = begin.astimezone(zone).date(), end.astimezone(zone).date()
        d = d.replace(day=1) if self.schedule == "monthly" else d - d.weekday() * DAY if self.schedule == "weekly" else d
        out, prev = [], None
        while d <= last:
            label, following = d, d + DAY
            if self.schedule == "monthly":
                following = (d + 32 * DAY).replace(day=1)
                label = d.replace(day=min(self.day or 1, (following - DAY).day))
            elif self.schedule == "weekly":
                following, label = d + 7 * DAY, d + (self.day or 0) * DAY
            if self.schedule != "weekdays" or d.weekday() < 5:
                due = utc(label, self.at) if self.at else utc(label + DAY if self.fixed else following)
                start = prev if self.fixed else utc(d)
                prev = due + self.grace
                if start is not None:
                    out.append((label, start, due, prev))
            d = following
        return out


def read_expected(path):
    head, rows, _ = open_csv(path)
    head = [fold(h).strip().replace(" ", "_") for h in head]
    lost = [c for c in ("name", "sender_pattern", "subject_pattern", "schedule") if c not in head]
    if lost:
        raise InputError(f"{path}: missing column {', '.join(lost)}")
    out = [Expected(dict(zip(head, r)), n) for n, r in enumerate(rows, 2)]
    dup = [n for n, c in Counter(fold(e.name) for e in out).items() if c > 1]
    if dup or not out:
        raise InputError(f"{path}: name used twice: {dup[0]}" if dup else f"{path}: no expected report in the list")
    return out


def fill_slots(e, slots, arrivals):
    """Give every arrival to one slot. Returns (arrivals per slot, slots that were filled late)."""
    got, spare, late = [[] for _ in slots], [], set()
    starts = [s[1] for s in slots]
    for m in arrivals:
        # Fixed windows are (start, deadline]; calendar windows are [start, end).
        i = (bisect_left if e.fixed else bisect_right)(starts, m.when) - 1
        if i >= 0:
            inside = m.when <= slots[i][3] if e.fixed else m.when < slots[i][2]
            (got[i] if inside else spare).append(m)
    for i, (_, _, due, deadline) in enumerate(slots):
        if got[i]:
            continue
        after = got[i + 1] if i + 1 < len(slots) else []
        if e.fixed:
            if after and after[0].when - due < slots[i + 1][2] - after[0].when:     # nearer to the slot that was missed
                got[i].append(after.pop(0))
                late.add(i)
        else:
            pick = next((m for m in spare if due <= m.when <= deadline), None)
            if pick:
                spare.remove(pick)
                got[i].append(pick)
            elif len(after) > 1 and after[0].when <= deadline:
                got[i].append(after.pop(0))
    return got, late


def judge(e, arrivals, begin, as_of, zone):
    """Compare one expected report with its arrivals (messages sorted by time)."""
    slots = e.slots(begin - MONTHLY, as_of + timedelta(days=35), zone)
    got, late = fill_slots(e, slots, arrivals)
    judged, missed = [], []
    for i, (label, start, due, deadline) in enumerate(slots):
        covered = begin <= (max(start, due - DAY) if e.fixed else start)
        if begin < due and deadline <= as_of and (got[i] or covered):
            judged.append(i)
            if not got[i]:
                missed.append((label, deadline))
    # A report with a date in the future is an arrival, but it does not prove that the reports came back.
    last = next((m for m in reversed(arrivals) if m.when <= as_of), arrivals[-1] if arrivals else None)
    status = "GAP" if missed else "OK" if judged else "NOT PROVEN"
    if missed and not got[judged[-1]] and not (last and missed[-1][1] < last.when <= as_of):
        run = sum(1 for _, deadline in missed if last and deadline > last.when)
        status = "NEVER SEEN" if not last else "STOPPED" if run >= 2 else "MISSED"
    r = {"e": e, "last": last, "judged": len(judged), "missed": missed, "late": len(late & set(judged)), "status": status,
         "count": len(arrivals), "small": None, "small_at": None, "size_unknown": bool(last) and (
             e.min_kb is not None and last.size is None or e.min_att_kb is not None and last.att is None)}
    sizes = []      # below the stated minimum, or below half of the median of the earlier arrivals
    for m in arrivals:
        why, usual = None, median(sizes[-30:]) if len(sizes) >= SMALL_MIN_HISTORY else 0
        if e.min_kb is not None and m.size is not None and m.size < e.min_kb * 1024:
            why = f"{kb(m.size)}, minimum is {e.min_kb:g} KB"
        elif e.min_att_kb is not None and m.att is not None and m.att < e.min_att_kb * 1024:
            why = f"attachment {kb(m.att)}, minimum is {e.min_att_kb:g} KB"
        elif m.size is not None and m.size < SMALL * usual:
            why = f"{kb(m.size)}, usual is {kb(usual)}"
        elif m.size is not None:
            sizes.append(m.size)
        if why and (m is last or as_of - m.when <= RECENT):
            r["small"], r["small_at"] = why, m.when
    return r


def kb(n):
    return f"{n / 1024:.0f} KB" if n >= 10240 else f"{n / 1024:.1f} KB"


# ---------- rules ----------

class Info:
    """A row for mail that is known to be harmless. The whole subject must fit, word by word, and '#' stands for one
    number, date or id that does not start with a letter. So a new word in a known subject is shown again. No pattern: the whole sender."""

    def __init__(self, sender, text):
        self.sender, self.alts = Pattern(sender), [words(fold(alt).strip()) for alt in text.split("|")] if text.strip() else []

    def matches(self, sender, subject):
        w = words(subject)
        return self.sender.matches(sender) and (not self.alts or any(
            len(a) == len(w) and all(x == y or x == loosen_number(y) == "#" for x, y in zip(a, w)) for a in self.alts))


class Rules:
    def __init__(self, path):
        head, rows, self.delimiter = open_csv(path)
        self.head = [fold(h).strip() for h in head]
        if "class" not in self.head or "pattern" not in self.head:
            raise InputError(f"{path}: columns class and pattern are needed")
        self.rows, self.ignore, self.info, self.problems, self.has_recovery = [], [], [], [], set()
        phrases = defaultdict(list)
        for n, r in enumerate(rows, 2):
            row = dict(zip(self.head, r))
            cls, text, sender = fold(row.get("class", "")).strip(), row.get("pattern", ""), row.get("sender", "")
            groups, key = fold(row.get("group", "")).split(), fold(row.get("key_until", ""))
            star = "*" in text
            wrong = ("unknown class" if cls not in ("ignore", "info", "alert", "recovery", "notice")
                     else "pattern is empty" if not text.strip() and not sender.strip()
                     else "ignore rows take phrases without '*'" if cls == "ignore" and (star or not text.strip())
                     else "an info row takes a whole subject without '*', or none for the whole sender" if cls == "info" and star
                     else "a recovery row needs the group it closes" if cls == "recovery" and not groups
                     else "an alert row takes one group" if cls == "alert" and len(groups) > 1
                     else "key_until is only for alert rows" if key and cls != "alert" else "")
            if wrong:
                raise InputError(f"{path}, row {n}: {wrong}")
            if cls == "info":
                self.info.append(Info(sender, text))
                continue
            pat = Pattern(text)
            if cls == "ignore":
                self.ignore.append((Pattern(sender), pat))
                continue
            self.rows.append((cls, groups, Pattern(sender), pat, key))
            if cls == "recovery":
                self.has_recovery.update(groups)
                phrases[None].append(pat)
            if cls == "alert":      # "[*] run failed:" frames the item, only plain phrases tell the state
                pat = Pattern.union([pat])
                pat.alts = [a for a in pat.alts if len(a[1]) == 1]
                self.problems.append(pat)
            for g in groups:
                phrases[g].append(pat)
        self.phrases = {g: Pattern.union(ps + [p for snd, p in self.ignore if not snd.alts]) for g, ps in phrases.items()}
        self.item = lru_cache(maxsize=200_000)(self._item)
        self.classify = lru_cache(maxsize=200_000)(self._classify)

    def _classify(self, sender, subject):
        """(class, groups, key_until) of the first row that fits; class None: no rule knows this subject."""
        s = subject
        for snd, pat in self.ignore:
            if snd.matches(sender):
                s = pat.blank(s)
        hits = [r for r in self.rows if r[2].matches(sender) and r[3].matches(s)]
        alarm = any(r[0] in ("alert", "notice") for r in hits)
        if any(row.matches(sender, subject) and (row.alts or not alarm) for row in self.info):
            return "info", [], ""
        return (hits[0][0], hits[0][1], hits[0][4]) if hits else (None, [], "")

    def _item(self, folded, group):
        """What the text is about: its words without the phrases that only tell the state. Whole phrases go, never single
        words of them, so the 'not' of 'not successful' stays and the text differs from the item it seems to be about."""
        return " ".join(bare(self.phrases.get(group, Pattern("")).blank(no_run_id(RE_PREFIX.sub("", folded)))))

    def about(self, m, group):
        """(item, text) of an alert and of its recovery: subject and body without state words, dates and times. Both must
        be the same, also when the subject names a machine: one machine may hold many tenants or buckets."""
        text = m.text or ""
        return self.item(m.folded, group), self.item(fold(text), group) if len(text) < MAX_TEXT else f"cut {id(m)}"

    def contradicts(self, folded):
        """'Job recovered, failed': a problem word is left, and the good word was not at one end ('Resolved: job failed')."""
        left = self.phrases[None].blank(folded)
        return left not in folded and any(p.alts and p.matches(left) for p in self.problems)

    def says_nothing_else(self, folded, known):
        """A report says nothing beyond its known words and a good phrase: 'completed, 2 skipped' says more."""
        return all(w in known for w in bare(self.phrases[None].blank(no_run_id(folded))))

    def silence(self, form, m):
        """The rules.csv line that makes this group of subjects known, if an exact line is possible."""
        row = {"class": "info", "sender": re.sub(r"[|*]", "*", m.sender), "pattern": " ".join(form)}
        if not (form and "*" not in row["pattern"] and m.sender and "sender" in self.head
                and Info(row["sender"], row["pattern"]).matches(fold(m.sender_text), m.folded)):
            return "no exact line is possible for this subject"
        out = io.StringIO()
        csv.writer(out, delimiter=self.delimiter, lineterminator="").writerow([row.get(h, "") for h in self.head])
        return out.getvalue()


# ---------- analysis ----------

LATER = "later than the check time"


def load(messages, as_of, zone, tz_given, notes, as_of_given):
    """(usable messages sorted by time, {reason: [places]} for the others, number read)"""
    used, skipped, seen, read, naive_n, received_n = [], defaultdict(list), set(), 0, 0, 0
    for m in messages:
        read += 1
        why = m.problem and "unreadable: " + m.problem
        if not why and m.when is None and m.naive:
            if not tz_given:
                raise InputError(f"{m.where}: the date has no time zone. Pass --tz with the zone these times are written in.")
            naive_n += 1
            try:
                m.when = m.naive.replace(tzinfo=zone).astimezone(UTC)
            except OverflowError:
                pass
        # Two copies of one mail may differ in their server lines, so in size. Text and attachments must be the same.
        size = m.att if m.mid and m.att is not None and len(m.text or "") < MAX_TEXT else m.size
        key = (m.mid or None, m.when, m.sender_text, m.subject, size, m.text)
        why = why or ("unreadable: no usable date" if m.when is None else "duplicate" if key in seen
                      else LATER if m.when > as_of and as_of_given else None)
        if why:
            skipped[why].append(f"{clean(m.where, 100)}: {m.subject}" if why == LATER else clean(m.where, 100))
            continue
        seen.add(key)
        received_n += m.note == "received"
        m.sender, m.folded = address(m.sender_text), fold(m.subject)
        used.append(m)
    future = sum(m.when > as_of for m in used)
    notes += [text for n, text in (
        (naive_n, f"Dates without a time zone, read as {zone} as given with --tz: {naive_n}."),
        (received_n, f"Broken Date headers, where the time of the last mail server was used: {received_n}."),
        (future, f"Messages dated later than the check time, judged as they are; check "
         f"the clock of the sender and --tz: {future}."),
        (not tz_given, "No --tz given: schedules and times are in UTC.")) if n]
    return sorted(used, key=lambda m: m.when), skipped, read


def some(items, limit=5):
    return ", ".join(items[:limit]) + (f" and {len(items) - limit} more" if len(items) > limit else "")


def input_gaps(used, skipped, read, first, as_of, zone):
    """What is wrong with the export itself, so that silence proves nothing."""
    out = [f"{why}: {len(places)} ({some(places)})" for why, places in sorted(skipped.items()) if why != "duplicate"]
    past = [m.when for m in used if m.when <= as_of]        # a date in the future does not make the export fresh
    if not past:
        return out + ["no usable message in the input up to the check time" if read else "the input holds no messages"]
    if as_of - past[-1] > STALE:
        hours = (as_of - past[-1]) / timedelta(hours=1)
        out.append(f"the newest message is {hours:.0f} hours older than the check time; the export may be old")
    marks = [first] + [t for t in past if t > first]
    hole, a, b = max(((b - a, a, b) for a, b in zip(marks, marks[1:])), default=(DAY, None, None))
    if hole > SILENCE:
        out.append(f"no message at all from {local_time(a, zone)} to {local_time(b, zone)}; the export may not cover it")
    return out


def add_group(groups, key, m, why):
    """Messages with the same key are one line. 'form' keeps the words that never changed, '#' stands for changed numbers
    and '*' for other changes, for which no line can be offered. 'values' are the changed numbers, dates left out."""
    form = words(m.folded)
    g = groups.setdefault(key, {"count": 0, "first": m, "form": form, "values": {}})
    for a, b in zip(words(g["last"].folded) if g["count"] else (), form):
        if a != b:
            g["values"].update((w, 1) for w in (a, b) if not RE_STAMP.fullmatch(w))
    g["form"] = tuple(a if a == b else "#" if loosen_number(a) == loosen_number(b) == "#" else "*" for a, b in zip(g["form"], form))
    g["count"], g["last"], g["why"] = g["count"] + 1, m, why


def analyse(messages, expected, rules, as_of, days, notice_days, zone, tz_given, notes, as_of_given=True):
    """All results as one dictionary. Pure: no clock, no files."""
    used, skipped, read = load(messages, as_of, zone, tz_given, notes, as_of_given)
    begin = min(as_of, max(as_of - timedelta(days=days), used[0].when)) if used else as_of

    def start(e):
        return max(min(begin, as_of - MONTHLY - e.grace), used[0].when) if used and e.schedule == "monthly" else begin
    unproven = input_gaps(used, skipped, read, min([begin] + [start(e) for e in expected or []]), as_of, zone)

    # 1. Expected reports
    arrivals, reports_of, replies = defaultdict(list), defaultdict(list), 0
    for n, m in enumerate(used):
        sender, reply = fold(m.sender_text), RE_NOT_A_REPORT.match(m.folded)
        for e in expected or []:
            if e.sender.matches(sender) and e.subject.matches(m.folded):
                if reply and not RE_NOT_A_REPORT.match(fold(e.subject.text)):
                    replies += m.when >= begin
                else:
                    arrivals[e].append(m)
                    reports_of[n].append(e)
    reports = [judge(e, arrivals[e], start(e), as_of, zone) for e in expected or []]
    if expected is None:
        unproven.append("no --expected list was given, so missing reports were not checked")
    for r in reports:
        if r["status"] == "NOT PROVEN":
            unproven.append(f"{r['e'].name}: the input period is too short for a {r['e'].schedule} schedule")
        if r["size_unknown"]:
            unproven.append(f"{r['e'].name}: a minimum size is set but the input does not give it")

    # 2. What each message says. Whatever is not understood goes to 'yourself'.
    alerts, recoveries, notices, yourself, good, known, accepted = {}, defaultdict(list), {}, {}, [], set(), Counter()
    fresh = as_of - timedelta(days=notice_days)
    for n, m in enumerate(used):
        cls, groups, key_until = rules.classify(fold(m.sender_text), m.folded)
        if cls == "notice":     # never interpreted: the same text is one line, any other text is another line
            if m.when >= min(begin, fresh):
                cut = n if len(m.text or "") >= MAX_TEXT or len(m.subject) >= MAX_SUBJECT else None
                add_group(notices, (m.sender, no_run_id(m.subject), no_run_id(m.text or ""), cut), m, quote(m))
        elif cls == "recovery":     # a forward, a reply or a date in the future: the time after the event is not known
            usable = m.when <= as_of and not RE_NOT_A_REPORT.match(m.folded) and not rules.contradicts(m.folded)
            good.append((n, m, [(m.sender, g, *rules.about(m, g)) for g in groups if usable]))
        elif cls == "alert" and m.when >= begin:
            group = groups[0] if groups else ""
            head = m.subject.rpartition(key_until)[0] if key_until else ""
            a = alerts.setdefault((m.sender, group, head or subject_key(m.folded)),
                                  {"count": 0, "first": m, "items": {}, "cut": head})
            about = (m.sender, group, *rules.about(m, group))
            a["count"], a["last"], a["items"][about] = a["count"] + 1, m, m.when
            known.add(about)
        elif cls is None:
            good.append((n, m, None))
    for n, m, items in good:
        for i in items or ():
            recoveries[i].append(m.when)
        # A good word alone proves nothing. It counts for an item seen here, or when a listed report says nothing else.
        plain = [e for e in reports_of[n] if rules.says_nothing_else(m.folded, e.words)]
        if m.when < begin or known.intersection(items or ()) or items is not None and plain:
            continue
        enough = next((e.name for e in plain if e.arrival_is_enough), None)
        if enough:
            accepted[enough] += 1
        else:
            add_group(yourself, (m.sender, tuple(map(loosen_number, words(m.folded)))), m, "no rule knows this subject" if items is None
                      else "a good word, but its date is later than the check time" if m.when > as_of
                      else "a good word, but it closes nothing seen here or says more than that")

    # 3. Which alerts are over
    problems = [settle(a, sender, group, recoveries, rules, as_of, zone) for (sender, group, _), a in alerts.items()]
    problems.sort(key=lambda a: (-a["count"], a["last"].subject))
    yourself, notices = (sorted(g.values(), key=lambda g: g["last"].when, reverse=True) for g in (yourself, notices))
    old = [g for g in notices if g["last"].when < fresh]
    notices = [g for g in notices if g["last"].when >= fresh]
    to_read, quiet = sum(g["count"] for g in yourself), sum(a["state"] != "closed" and not a["recent"] for a in problems)
    unproven += [f"{what}: {n}" for what, n in (
        ("messages the tool does not understand, listed under READ YOURSELF", to_read),
        (f"expiry or quota notices older than {notice_days} days that no rule silences", len(old)),
        ("alert groups quiet for 3 days, but no recovery message", quiet)) if n]
    notes += [f"{what}: {n}." for what, n in (
        ("Replies, forwards and automatic answers, not counted as arrivals", replies),
        ("Accepted on arrival alone, the subject states no result", ", ".join(f"{k} ({v})" for k, v in accepted.items()))) if n]
    action = (notices or any(r["status"] in ("NEVER SEEN", "STOPPED", "MISSED") or r["small"]
                             or any(as_of - deadline <= RECENT for _, deadline in r["missed"]) for r in reports)
              or any(a["state"] != "closed" and a["recent"] for a in problems))
    code = 1 if action else 2 if unproven else 0
    headline = "NOTHING NEW, EARLIER GAPS LISTED" if not code and any(r["missed"] for r in reports) else HEADLINE[code]
    return {"read": read, "used": len(used), "skipped": skipped, "begin": begin, "as_of": as_of, "zone": zone, "code": code,
            "newest": max((m.when for m in used if m.when <= as_of), default=None), "reports": reports, "problems": problems, "notices": notices, "old": old,
            "yourself": yourself, "to_read": to_read, "silence": rules.silence, "unproven": unproven, "notes": notes,
            "notice_days": notice_days, "expected_given": expected is not None, "headline": headline}


def settle(a, sender, group, recoveries, rules, as_of, zone):
    """Is this alert group over? Every item in it needs its own later recovery; same minute: the order is not known."""
    closed = {i: next((t for t in recoveries.get(i, ()) if t > last), None) for i, last in a["items"].items()}
    times = [t for t in closed.values() if t]
    state, text = "open", "no recovery message seen"
    if group not in rules.has_recovery:
        state, text = "unknown", "recovery not known (no recovery rule)"
    elif len(times) == len(closed):
        state, text = "closed", f"recovery message {local_time(max(times), zone)}"
    elif times:
        text = f"recovery message for {len(times)} of {len(closed)} items only"
    if state != "closed" and len(closed) > 1 and not a["cut"]:      # one line, several items: name them
        by_item = {i: set(i[2].split()) | {w for w in i[3].split() if re.search("[0-9]", w)} for i in closed}
        left = sorted(set().union(*(w for i, w in by_item.items() if not closed[i])) - set.intersection(*by_item.values()))
        text += ("; open for: " + ", ".join(left[:4]) + (f" and {len(left) - 4} more" if len(left) > 4 else "") if left
                 else f"; the mail texts differ: {len(closed)} versions")
    return a | {"sender": sender, "state": state, "text": text, "recent": as_of - a["last"].when <= RECENT}


# ---------- output ----------

HEADLINE = {0: "NOTHING NEEDS ATTENTION", 1: "ACTION NEEDED", 2: "NOT PROVEN"}
COLUMNS = ["section", "status", "item", "owner", "sender", "count", "first", "last", "detail", "text", "line"]
NOTICE_ADVICE = ["Not interpreted: open the mail and decide. The line silences this subject from this sender. A subject without",
                 "a number then stays silent whatever its text says."]
OLD_ADVICE = ["The lines for rules.csv are in the files of --markdown and --csv."]
READ_ADVICE = ["The lines are suggestions. Read the mail first. If it is harmless, add its line to rules.csv: the group then stays",
               "quiet while the wording is the same. '#' stands for any number, date or id: do not use it when the number is the news.",
               "A report you wait for belongs in expected.csv instead."]


def local_time(t, zone):
    return t.astimezone(zone).strftime("%Y-%m-%d %H:%M")


def who(sender):
    """Sender without a full address, so a pasted line holds no mailbox."""
    a, _, dom = sender.partition("@")
    return clean(f"{a} ({dom})" if dom else a, 60)


def report_detail(r, zone):
    parts = [f"last arrival {local_time(r['last'].when, zone) if r['last'] else 'none'}"]
    if r["judged"]:
        parts.append(f"arrived {r['judged'] - len(r['missed'])} of {r['judged']}")
    if r["missed"]:
        days = [str(d) for d, _ in r["missed"]]
        parts.append(f"missed {len(days)}: " + ", ".join(days if len(days) <= 4 else [days[0], days[1] + " ... " + days[-1]]))
    if r["late"]:
        parts.append(f"late {r['late']}")
    return "; ".join(parts + ["owner " + r["e"].owner])


def sections(R):
    """The blocks in reading order: (title, text if empty, rows, rows on the screen, advice), and the rows only for the CSV."""
    z = R["zone"]

    def row(status, item, detail, last=None, first=None, count=1, **more):
        return {"status": status, "item": item, "detail": detail, "count": count, "sender": last.sender if last else "",
                "last": local_time(last.when, z) if last else "", "first": local_time((first or last).when, z) if last else ""} | more

    def group(g, detail, **more):
        span = local_time(g["first"].when, z) + (f" to {local_time(g['last'].when, z)}" if g["count"] > 1 else "")
        return row(f"{g['count']}x", g["last"].subject, "; ".join(x for x in (span, detail, f"from {who(g['last'].sender)}") if x),
                   g["last"], g["first"], g["count"], **more)

    def alerts(wanted):
        return [group(a, a["text"]) for a in R["problems"] if wanted(a)]
    rank = ["NEVER SEEN", "STOPPED", "MISSED", "NOT PROVEN", "GAP", "OK"]
    reports = [row(r["status"], f"{r['e'].name} ({r['e'].schedule})", report_detail(r, z), r["last"], count=r["count"],
                   owner=r["e"].owner) for r in sorted(R["reports"], key=lambda r: rank.index(r["status"]))]
    fine = [r for r in reports if r["status"] == "OK"]
    small = [row("SMALL", r["e"].name, f"arrival {local_time(r['small_at'], z)}: {r['small']}; owner {r['e'].owner}", r["last"],
                 owner=r["e"].owner) for r in R["reports"] if r["small"]]
    notices, old = ([group(g, "", text=g["why"], line=R["silence"](g["form"], g["last"])) for g in gs]
                    for gs in (R["notices"], R["old"]))
    old = [r | {"brief": True} for r in old]
    read = [group(g, "; ".join([g["why"]] + ["differs in: " + some(list(g["values"]), 4)] * bool(g["values"])), line=R["silence"](g["form"], g["last"])) for g in R["yourself"]]
    every = 10 ** 9
    return [("MISSING", f"nothing missing, {len(fine)} of {len(reports)} report series complete" if R["expected_given"]
             else "not checked: no --expected list", [r for r in reports if r["status"] != "OK"], every, []),
            ("ACT TODAY", "nothing", small + alerts(lambda a: a["state"] != "closed" and a["recent"]), 6, []),
            (f"RUNS OUT OR FILLS UP (read the text; notices of the last {R['notice_days']} days, newest first)",
             "no such notice", notices, every, NOTICE_ADVICE),
            ("OLDER NOTICES (not silenced, may still be true)", "", old, every, OLD_ADVICE),
            ("READ YOURSELF (not understood, so not judged; newest first)", "nothing", read, 15, READ_ADVICE),
            ("STILL OPEN, QUIET (no message for 3 days, no recovery seen)", "",
             alerts(lambda a: a["state"] != "closed" and not a["recent"]), 6, []),
            ("REPEATED NOISE (recovery mailed)", "", alerts(lambda a: a["state"] == "closed"), 6, [])
            ], fine + [row("skipped", why, f"first: {at[0]}", count=len(at)) for why, at in sorted(R["skipped"].items())]


def as_text(R, full=False):
    z, skipped = R["zone"], sum(map(len, R["skipped"].values()))
    why = " (" + ", ".join(f"{len(at)} {w}" for w, at in sorted(R["skipped"].items())) + ")" if skipped else ""
    out = ["DAILY CHECK: " + R["headline"],
           f"Period {local_time(R['begin'], z)} to {local_time(R['as_of'], z)} ({z}), newest message "
           + (local_time(R["newest"], z) if R["newest"] else "none"),
           f"Messages: {R['read']} read, {R['used']} used, {skipped} skipped{why}, {R['to_read']} to read yourself"]
    if R["reports"]:
        due, lost = sum(r["judged"] for r in R["reports"]), sum(len(r["missed"]) for r in R["reports"])
        out.append(f"Expected reports: {due - lost} of {due} arrived, {lost} missed")
    if R["problems"]:
        out.append(f"Alerts: {sum(a['count'] for a in R['problems'])} messages in {len(R['problems'])} groups")
    for title, none, rows, limit, advice in sections(R)[0]:
        if not rows and not none:
            continue
        out += ["", title] + ([] if rows else ["  " + none])
        limit = len(rows) if full else limit
        for r in rows[:limit]:
            if r.get("brief") and not full:     # one line each: nothing is left out, only the detail is shorter
                out.append(f"  {r['status']:<10} {r['last'][:10]}  {r['item']}" + (f" | text: {r['text']}" if r["text"] else ""))
                continue
            short = len(r["item"]) > 88 and not full and "text" not in r        # a notice is never cut: the end may be the news
            out += [f"  {r['status']:<10} {r['item'][:85] + '...' if short else r['item']}", f"  {'':<10} {r['detail']}"]
            out += [f"  {'':<10} {k}: {r[k]}" for k in ("text", "line") if r.get(k)]
        if len(rows) > limit:
            out.append(f"  and {len(rows) - limit} more: use --markdown or --csv for all")
        out += ["  " + x for x in advice if rows]
    for title, lines in (("NOT PROVEN", R["unproven"]), ("NOTES", R["notes"])):
        out += ["", title] + ["  " + x for x in lines] if lines else []
    return "\n".join(out)


def write_csv(R, path):
    def cell(v):        # a spreadsheet runs a cell that starts like a formula: put a quote in front
        s = str(v)
        return "'" + s if s.lstrip()[:1] in tuple("=+-@") and s.strip() else s
    blocks, rest = sections(R)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for title, _, rows, *_ in blocks + [("NOTHING TO DO", "", rest)]:
            w.writerows([cell({"section": title.partition(" (")[0].lower(), **r}.get(c, "")) for c in COLUMNS] for r in rows)


class Parser(argparse.ArgumentParser):
    def error(self, message):       # argparse uses 2, which here means "not proven"
        self.print_usage(sys.stderr)
        self.exit(3, f"input error: {message}\n")


def build_parser():
    p = Parser(description="Morning check of mailed reports: what did not arrive, what is wrong, what a person must read.")
    p.add_argument("input", help="mbox file, folder of .eml files, or CSV")
    p.add_argument("--expected", help="CSV list of reports that must arrive")
    p.add_argument("--rules", help="classification rules (default: rules.csv of the kit)")
    p.add_argument("--as-of", help="check time, for example 2026-03-10T08:00 (default: now)")
    p.add_argument("--days", type=int, default=35, help="days to look back (default 35)")
    p.add_argument("--notice-days", type=int, default=14, help="days an expiry or quota notice asks for action; an older one stays in a short list (default 14)")
    p.add_argument("--tz", help="time zone of schedules and of dates without a zone, for example Europe/Istanbul or +03:00")
    p.add_argument("--date-order", choices=["dmy", "mdy"], help="order of dates such as 05/04/2026 in the date column of a CSV")
    p.add_argument("--map", action="append", default=[], metavar="FIELD=COLUMN", help="CSV column for date, from, subject, size, "
                   "attachment_size, snippet or id")
    p.add_argument("--encoding", help="encoding of the message CSV, for example cp1254 (default UTF-8 or UTF-16)")
    p.add_argument("--markdown", metavar="FILE", help="also write the full report as Markdown")
    p.add_argument("--csv", metavar="FILE", help="also write every group as CSV")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        if not 1 <= args.days <= 3660 or not 1 <= args.notice_days <= 3660:
            raise InputError("--days and --notice-days must be 1 to 3660")
        zone, notes, as_of = zone_of(args.tz), [], datetime.now(UTC)
        if args.as_of:
            as_of = iso_date(args.as_of)
            if as_of is None or len(args.as_of.strip()) < 13:
                raise InputError("--as-of needs a date and a time, for example 2026-03-10T08:00")
            as_of = (as_of if as_of.tzinfo else as_of.replace(tzinfo=zone)).astimezone(UTC)
        rules_path = Path(args.rules) if args.rules else Path(__file__).resolve().parent.parent / "rules.csv"
        inputs = {Path(x).resolve() for x in (args.input, args.expected, rules_path) if x}
        outputs = [Path(x).resolve() for x in (args.markdown, args.csv) if x]
        if inputs & set(outputs) or len(set(outputs)) != len(outputs):
            raise InputError("an output file has the same path as an input or the other output")
        rules, expected = Rules(rules_path), read_expected(args.expected) if args.expected else None
        R = analyse(read_input(args, notes), expected, rules, as_of, args.days, args.notice_days, zone, args.tz is not None, notes,
                    bool(args.as_of))
        if args.markdown:       # one block of plain text, so nothing in a subject is read as Markdown
            text = f"Internal: holds mail subjects and sender addresses.\n\n```text\n{as_text(R, True)}\n```\n"
            Path(args.markdown).write_text(text, encoding="utf-8")
        if args.csv:
            write_csv(R, args.csv)
    except (InputError, OSError) as e:
        print(f"input error: {e}", file=sys.stderr)
        return 3
    print(as_text(R))
    return R["code"]


if __name__ == "__main__":
    sys.exit(main())
