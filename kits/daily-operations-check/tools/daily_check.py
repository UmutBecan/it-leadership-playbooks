"""Morning check for a team whose systems report by e-mail. Reads an exported mailbox, offline.

  1. What did not arrive?   expected reports compared with the messages received
  2. What is really wrong?  repeated alerts grouped into problems, with recovery if one was mailed
  3. What runs out?         expiry dates and quota steps, only when the text states them clearly

Design rule: what the tool does not recognise, it does not judge. It is listed under READ YOURSELF, and the
result is then never "nothing needs attention". A word missing in rules.csv costs a line to read, not a failure.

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
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from statistics import median

# Msg, header_date, parse_eml and parse_size are not used below: they are here so that one import gives the whole tool.
from read_mail import (MARK, MAX_TEXT, RE_REL, RE_TIME, UTC, InputError, Msg, address, clean, fold, header_date, iso_date,
                       mark_dates, open_csv, parse_eml, parse_size, read_input, zone_of)

DAY = timedelta(days=1)
RECENT = timedelta(days=3)      # a gap or an alert this young needs action; Friday is still seen on Monday
STALE = timedelta(hours=24)     # newest message older than this: the export may be old
ACT_DAYS = 7                    # an expiry this close belongs under "act today"
QUOTA_ACT, QUOTA_SOON = 90, 70
MONTHLY = timedelta(days=70)    # monthly reports are judged over at least this long: it always holds a whole month
SILENCE = timedelta(days=8)     # no mail at all for longer than this: the export may have a hole
SMALL = 0.5                     # smaller than half of the usual size
SMALL_MIN_HISTORY = 4
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# ---------- text ----------

class Pattern:
    """Plain words, not a regular expression, so no pattern can hang the run.

    '|' separates alternatives, '*' stands for any text. Letters and digits at the edge of a
    pattern match whole words only: 'error' does not match 'errors', 'error*' does.
    """

    def __init__(self, text):
        self.text = text.strip()
        self.alts = []
        for alt in self.text.split("|"):
            alt = " ".join(fold(alt).split())
            pieces = [p for p in alt.split("*") if p]
            if pieces:
                self.alts.append((pieces, alt[0] != "*", alt[-1] != "*"))
        if self.text and not self.alts and "*" not in self.text:
            raise InputError(f"pattern has no words: {text!r}")

    @staticmethod
    def _find(s, piece, pos, left, right):
        i = s.find(piece, pos)
        while i >= 0:
            j = i + len(piece)
            cut_left = left and i > 0 and s[i].isalnum() and s[i - 1].isalnum()
            cut_right = right and j < len(s) and s[j - 1].isalnum() and s[j].isalnum()
            if not cut_left and not cut_right:
                return i
            i = s.find(piece, i + 1)
        return -1

    def _spans(self, s, alt, pos=0):
        """Places of the pieces of one alternative, or None. A piece before a '*' reaches to the end of its word."""
        pieces, left, right = alt
        out = []
        for n, p in enumerate(pieces):
            closed = right and n == len(pieces) - 1
            i = self._find(s, p, pos, left and n == 0, closed)
            if i < 0:
                return None
            pos = end = i + len(p)
            while not closed and p[-1].isalnum() and end < len(s) and s[end].isalnum():
                end += 1
            out.append((i, end))
        return out

    def matches(self, folded):      # empty, or only stars: everything fits
        return not self.alts or any(self._spans(folded, a) for a in self.alts)

    def blank(self, folded):
        """Remove the matched phrases. An alternative that matches only in part removes nothing."""
        for alt in self.alts:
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
        p.alts = sorted((a for x in patterns for a in x.alts), key=lambda a: -sum(map(len, a[0])))
        return p


# ---------- expiry dates ----------

# A date is an expiry date only when it stands right next to the expiry wording.
RE_TIED_BEFORE = re.compile(r"(?:\bexpir\w*|\bvalid|\bson kullanma(?: tarihi)?|\b(?:dolmasina|ermesine|bitmesine|bitimine))"
                            rf"(?: (?:date|on|at|by|is|as of|until|to)\b|[ :=(,{MARK}-])*$")
RE_TIED_AFTER = re.compile(r" ?(?:(?:tarihinde|itibariyla|itibariyle|gunu) )?(?:dol(?:uyor|acak|ar|du)|sona er(?:iyor|ecek|er|di)|"
                           r"bit(?:iyor|ecek|er|ti))\b| (?:until|till|before|to) (?:\w+ ){0,4}expir")
RE_NOT_EXPIRING = re.compile(r"(?<![\w.,-])(?:not|no(?![ .:#]*[0-9])|never|none|cannot|\w+n['\u2019]t|0)(?![\w-]|[.,:][0-9])"
                             r"(?! let\b| (?:been |yet |auto[ -]?)*renew)[^.;,:]{0,60}\bexpir")
RE_EXPIRED = re.compile(r"(?:\bexpired(?: (?:on|for) \S+)?|\bdoldu|\bsona erdi)[ .!]*$")
# These reasons do not matter when another sentence of the same mail gives the date.
NEGATED = "negated or zero, so not read as an expiry"
MAIL_DATE = "the date may be the date of the message"
NO_DATE = "no expiry date stated"
FORWARDED = "forwarded or a reply: the days count from an earlier, unknown date"


def stated_expiry(text, sent_local, order, forwarded=False):
    """(date, note, problem) for one piece of folded text. All None: nothing about a date in it."""
    if RE_NOT_EXPIRING.search(text):
        return None, "", NEGATED
    text, found = mark_dates(text, order, sent_local)
    if not found:
        return (sent_local.date(), "reported as expired", None) if RE_EXPIRED.search(text) else (None, "", None)
    problem = next((f[1] for f in found if f[1]), None)
    if problem:
        return None, "", problem
    tied, loose = [], []
    for i, f in enumerate(found):
        at = text.index(chr(0xE000 + i))
        near = RE_TIED_BEFORE.search(text[max(0, at - 80):at]) or RE_TIED_AFTER.match(text, at + 1)
        (tied if near else loose).append(f)
    fixed = {f[0] for f in tied if not f[2]}
    others = {f[0] for f in loose if not f[2]}
    if not tied:
        later = any(d > sent_local.date() for d in others)
        return None, "", "the date is not next to the expiry wording" if later else MAIL_DATE if others else NO_DATE
    days = {f[0] for f in tied}
    if others - fixed or len(fixed) > 1 or (not fixed and len(days) > 1):
        return None, "", "more than one date"
    if max(days) - min(days) > DAY:
        return None, "", "date and number of days do not agree"
    if fixed:
        return min(fixed), "", None
    return (None, "", FORWARDED) if forwarded else (min(days), tied[0][3], None)


def expiries_in(m, sent_local, order, forwarded):
    """Every expiry a message states, in the subject or in any sentence of the body.
    Returns ([(date, note, host names)], [problems]). A clear date never hides a second date or an unclear one."""
    found, problems, weak = {}, [], []
    for sentence in [m.folded] + re.split(r"[.!?] ", fold(m.text or "")):
        d, note, why = stated_expiry(sentence, sent_local, order, forwarded)
        if d:
            same = next((x for x in found if abs(x - d) <= DAY), d)
            old = found.get(same, (note, frozenset()))
            found[same] = (old[0], old[1] | names(m.folded + " " + sentence))
        elif why:
            (weak if why in (NEGATED, MAIL_DATE, NO_DATE, FORWARDED) else problems).append(why)
    if len(m.text or "") >= MAX_TEXT:
        problems.append("the mail is longer than the part that was read")
    if not found and not problems:
        problems = weak[:1] or ["no date in the text"]
    return [(d, *rest) for d, rest in found.items()], problems


# ---------- percentages ----------

RE_PCT = re.compile(r"(?<![0-9.,])(?:%\s?([0-9]{1,3}(?:[.,][0-9]{1,2})?)|"
                    r"([0-9]{1,3}(?:[.,][0-9]{1,2})?)\s?(?:%|percent\b|per cent\b)|yuzde ([0-9]{1,3})\b)(?:['\u2019][a-z]{1,4}\b)?")
RE_FREE_AFTER = re.compile(r" ?(?:free|left|remaining|available|bos|kaldi)\b")
RE_USED_AFTER = re.compile(r" ?(?:used|usage|full|in use|dolu|doldu|kullan\w*)\b")
RE_FREE_BEFORE = re.compile(r"\b(?:free|remaining|available|low|kalan|bos)"
                            r"(?: (?:disk|storage|mailbox|drive|space|depolama|alan\w*))*[ :=(]*$")
RE_USAGE_BEFORE = re.compile(r"\b(?:usage|used|doluluk(?: orani)?)[ :=(]*$")
RE_QUOTA_BEFORE = re.compile(r"\b(?:usage|used|quota|kota\w*|doluluk)(?: (?:is|at|now|has|reached|level|warning|alert|orani))*[ :=(]*$")
RE_AT_BEFORE = re.compile(r"\b(?:is|are|at|now|reached)[ :]*$")
RE_NOTHING_AFTER = re.compile(r"\s*(?:$|[,;.()!-]|(?:on|for|at|in) )")
RE_FULL = re.compile(r"\bquota (?:is )?(?:exceeded|full|reached)\b|\bexceeded (?:\w+ ){0,3}quota\b|\b(?:is|are) full\b|"
                     r"\b(?:disk|mailbox|drive|volume) full(?=$| on |[:!.,])|\bkota\w* (?:asildi|doldu)\b")


def stated_percent(text, subject=""):
    """(percent used, problem). Both None: nothing stated. The words next to the number decide between used and free.
    A low value would hide the notice, so it is believed only when the number itself says 'used' or 'free'."""
    values, unclear = set(), (None, "used or free is not stated clearly")
    for m in RE_PCT.finditer(text):
        v = float((m[1] or m[2] or m[3]).replace(",", "."))
        before = text[max(0, m.start() - 80):m.start()]
        sure = True
        if RE_FREE_AFTER.match(text, m.end()):
            v = 100 - v
        elif not RE_USED_AFTER.match(text, m.end()):
            sure = RE_USAGE_BEFORE.search(before) and RE_NOTHING_AFTER.match(text, m.end())
            if RE_FREE_BEFORE.search(before):
                v = 100 - v
            elif not RE_QUOTA_BEFORE.search(before) and not (
                    RE_AT_BEFORE.search(before) and re.search(r"\b(?:quota|usage|kota\w*)\b", subject + " " + text)):
                return unclear
        if v < 0:
            return None, "percentage out of range"
        if v < QUOTA_SOON and not sure:
            return unclear
        values.add(v)
    if len(values) > 1:
        return None, "more than one percentage"
    if values:
        return values.pop(), None
    return (100.0, None) if RE_FULL.search(text) else (None, None)


def percent_in(m):
    """The usage a message states. The body is read when the subject gives no value, or one that would hide the notice."""
    v, why = stated_percent(m.folded)
    if m.text and not why and (v is None or v < QUOTA_SOON):
        body, why = stated_percent(fold(m.text), m.folded)
        v = None if why else max((x for x in (v, body) if x is not None), default=None)
    return v, why


# ---------- the shape of a subject ----------

RE_PREFIX = re.compile(r"^(?:(?:re|fw|fwd|ynt|ilt) ?: ?){1,5}")
RE_TAGS = r"^(?:\[[^\]]{1,40}\] ?){0,3}"
RE_FORWARD = re.compile(RE_TAGS + r"(?:re|fw|fwd|ynt|ilt|aw|wg) ?:")
RE_NOT_A_REPORT = re.compile(RE_TAGS + r"(?:(?:re|fw|fwd|ynt|ilt|aw|wg|read|okundu|recall|undeliverable|teslim edilemedi) ?:|"
                             r"(?:automatic reply|auto(?:matic)?[- ]?(?:reply|response)|out of office|otomatik (?:yanit|cevap)|ofis disinda)\b)")
RE_RUN = re.compile(r"\b(?:run|build|pipeline|workflow)\b")     # here '#12' is a run number, elsewhere it may be a name
RE_END_ID = re.compile(r"\((?=[a-f]*[0-9])[0-9a-f]{7,40}\)$")
RE_HEX = re.compile(r"\b(?=[a-f]*[0-9])(?=[0-9]*[a-f])[0-9a-f]{7,64}\b")
NUMBER = r"#?[0-9]+(?:[.,][0-9]+)*%?"
RE_ID = re.compile(NUMBER + r"|(?=[a-f]*[0-9])[0-9a-f]{7,64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|.*[0-9]{5}.*")
# A number, a word with its inner '-' and '.', or a symbol that may carry meaning (a cross, a tick, a question mark).
RE_WORDS = re.compile(r"(?<![\w-])" + NUMBER + r"(?![\w-])|[^\W_]+(?:[-.][^\W_]+)*|[^\w\s.,:;!()\[\]{}<>\"'`\u2019/\\|*=~+&@-]")
RE_NAME = re.compile(r"(?<![\w@.-])[^\W\d_][\w-]*(?:[.@][\w-]+)*")


@lru_cache(maxsize=200_000)
def words(folded):
    """The words of a folded subject. Dates, times and an id in brackets at the end become '#'; numbers and names stay."""
    s = mark_dates(RE_END_ID.sub("#", folded), None)[0]
    return tuple(RE_WORDS.findall(RE_TIME.sub(" # ", re.sub(f"[{MARK}]", "#", s))))


def loosen(word):
    """'#' for a number or an id. Names such as srv-01 and IP addresses stay, so two machines are two problems."""
    return "#" if word.count(".") != 3 and RE_ID.fullmatch(word) else word


def subject_key(folded):
    return tuple(map(loosen, words(folded)))


def names(folded):
    """Host names, domains and addresses: words with a digit, an inner dot or an '@'."""
    s = RE_HEX.sub(" ", mark_dates(folded, None)[0])
    return frozenset(w for w in RE_NAME.findall(s) if re.search(r"[0-9.@]", w))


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
    last = arrivals[-1] if arrivals else None
    status = "GAP" if missed else "OK" if judged else "NOT PROVEN"
    if missed and not got[judged[-1]] and not (last and last.when > missed[-1][1]):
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

# Words that change nothing about which item is meant. Any other word that is left makes it another item.
AUXILIARY = frozenset("is are has have been was were the your in on at of until tarihinde".split())
NOTICE = AUXILIARY | frozenset("will be to by full used usage free available warning critical alert notice reminder "
                               "percent reached exceeded uyari kritik hatirlatma kullanildi dolu doldu asildi".split())


class Info:
    """A row for mail that is known to be harmless. The whole subject must fit, word by word: '#' stands for one
    number, date or id, and '*' for any words. So a new word in a known subject is shown again."""

    def __init__(self, sender, text):
        self.sender = Pattern(sender)
        self.alts = [[w for piece in re.split(r"(\*)", fold(alt)) for w in (piece if piece == "*" else words(piece.strip()))]
                     for alt in text.split("|")] if text.strip() else [["*"]]
        self.wide = any("*" in alt for alt in self.alts)

    @staticmethod
    def _fits(alt, subject):
        i = j = back = 0
        star = -1
        while j < len(subject):
            if i < len(alt) and alt[i] == "*":
                star, back, i = i, j, i + 1
            elif i < len(alt) and (alt[i] == subject[j] or alt[i] == loosen(subject[j]) == "#"):
                i, j = i + 1, j + 1
            elif star >= 0:
                back += 1
                i, j = star + 1, back
            else:
                return False
        return all(w == "*" for w in alt[i:])

    def matches(self, sender, subject):
        return self.sender.matches(sender) and any(self._fits(a, words(subject)) for a in self.alts)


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
            groups = fold(row.get("group", "")).split() or ([cls] if cls in ("expiry", "quota") else [])
            key = fold(row.get("key_until", ""))
            wrong = ("unknown class" if cls not in ("ignore", "info", "alert", "recovery", "expiry", "quota")
                     else "pattern is empty" if not text.strip() and not sender.strip()
                     else "ignore rows take phrases without '*'" if cls == "ignore" and ("*" in text or not text.strip())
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
            self.rows.append((cls, tuple(groups), Pattern(sender), pat, key))
            if cls == "recovery":
                self.has_recovery.update(groups)
                phrases[None].append(pat)
            if cls == "alert":      # "[*] run failed:" frames the item, only plain phrases tell the state
                pat = Pattern.union([pat])
                pat.alts = [a for a in pat.alts if len(a[0]) == 1]
                self.problems.append(pat)
            for g in groups if cls != "quota" else ():       # 'disk' and 'mailbox' name the item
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
        alarm = any(r[0] in ("alert", "expiry", "quota") for r in hits)
        if any(row.matches(sender, subject) and not (row.wide and alarm) for row in self.info):
            return "info", (), ""
        return (hits[0][0], hits[0][1], hits[0][4]) if hits else (None, (), "")

    def _item(self, folded, group, notice=False):
        """What the message is about: its words without the phrases that only tell the state.
        Whole phrases go, never single words of them, so the 'not' of 'not successful' stays and the
        text differs from the item it seems to be about. Only a notice may lose its percentages and 'will be'."""
        s = self.phrases.get(group, Pattern("")).blank(RE_PREFIX.sub("", folded))
        left = words(RE_PCT.sub(" ", s) if notice else s)
        run = RE_RUN.search(folded)
        return " ".join(w.lstrip("#") for w in left if w != "#" and not (run and w[0] == "#")
                        and w not in (NOTICE if notice else AUXILIARY))

    def contradicts(self, folded):
        """'Job recovered, failed': a problem word is left, and the good word was not at one end ('Resolved: job failed')."""
        left = self.phrases[None].blank(folded)
        return left not in folded and any(p.alts and p.matches(left) for p in self.problems)

    def good_and_nothing_else(self, folded, known):
        """A good report says nothing beyond its known words and the good phrase: 'completed, 2 skipped' says more."""
        return all(w == "#" or w in known or w in AUXILIARY for w in words(self.phrases[None].blank(folded)))

    def silence(self, form, m):
        """The rules.csv line that makes this group of subjects known, or '' if no exact line is possible."""
        row = {"class": "info", "sender": re.sub(r"[|*]", "*", m.sender), "pattern": " ".join(form)}
        if not (form and m.sender and "sender" in self.head
                and Info(row["sender"], row["pattern"]).matches(fold(m.sender_text), m.folded)):
            return ""
        out = io.StringIO()
        csv.writer(out, delimiter=self.delimiter, lineterminator="").writerow([row.get(h, "") for h in self.head])
        return out.getvalue()


# ---------- analysis ----------

def load(messages, as_of, zone, tz_given, notes):
    """(usable messages sorted by time, {reason: [count, first example]} for the others, number read)"""
    used, skipped, seen, read, naive_n, received_n = [], {}, set(), 0, 0, 0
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
        key = (m.mid or None, m.when, m.sender_text, m.subject, None if m.mid else (m.size, m.text))
        why = why or ("unreadable: no usable date" if m.when is None else "duplicate" if key in seen
                      else "later than the check time" if m.when > as_of else None)
        if why:
            skipped.setdefault(why, [0, m.where])[0] += 1
            continue
        seen.add(key)
        received_n += m.note == "received"
        m.sender, m.folded = address(m.sender_text), fold(m.subject)
        used.append(m)
    if naive_n:
        notes.append(f"Dates without a time zone, read as {zone} as given with --tz: {naive_n}.")
    if received_n:
        notes.append(f"Broken Date headers, where the time of the last mail server was used: {received_n}.")
    if not tz_given:
        notes.append("No --tz given: schedules and times are in UTC.")
    return sorted(used, key=lambda m: m.when), skipped, read


def input_gaps(used, skipped, read, first, as_of, zone):
    """What is wrong with the export itself, so that silence proves nothing."""
    out = []
    bad = sum(n for why, (n, _) in skipped.items() if why.startswith("unreadable"))
    if bad:
        out.append(f"{bad} messages could not be read")
    if not used:
        return out + ["no usable message in the input" if read else "the input holds no messages"]
    if as_of - used[-1].when > STALE:
        hours = (as_of - used[-1].when) / timedelta(hours=1)
        out.append(f"the newest message is {hours:.0f} hours older than the check time; the export may be old")
    marks = [first] + [m.when for m in used if m.when > first]
    hole, a, b = max(((b - a, a, b) for a, b in zip(marks, marks[1:])), default=(DAY, None, None))
    if hole > SILENCE:
        out.append(f"no message at all from {local_time(a, zone)} to {local_time(b, zone)}; the export may not cover it")
    return out


def add_group(groups, key, m, why):
    """Messages with the same sender and subject shape are one line. 'form' keeps the words that never changed."""
    form = words(m.folded)
    g = groups.setdefault(key, {"count": 0, "first": m, "form": form})
    g["form"] = tuple(a if a == b else "#" for a, b in zip(g["form"], form))
    g["count"], g["last"], g["why"] = g["count"] + 1, m, why


def closing(recoveries, item, hosts, after):
    """Time of the first later recovery of the same item, or None. When the notice names a host, in the subject
    or in the body, the recovery must name one of the same hosts."""
    return next((t for t, other in recoveries.get(item, ()) if t > after and (not hosts or hosts & other)), None)


def analyse(messages, expected, rules, as_of, days, soon_days, zone, tz_given, date_order, notes):
    """All results as one dictionary. Pure: no clock, no files."""
    used, skipped, read = load(messages, as_of, zone, tz_given, notes)
    begin = max(as_of - timedelta(days=days), used[0].when) if used else as_of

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
    if replies:
        notes.append(f"Replies, forwards and automatic answers, not counted as arrivals: {replies}.")
    if expected is None:
        unproven.append("no --expected list was given, so missing reports were not checked")
    for r in reports:
        if r["status"] == "NOT PROVEN":
            unproven.append(f"{r['e'].name}: the input period is too short for a {r['e'].schedule} schedule")
        if r["size_unknown"]:
            unproven.append(f"{r['e'].name}: a minimum size is set but the input does not give it")

    # 2. What each message says. Whatever is not understood goes to 'yourself', 'unstated' or 'unclear'.
    alerts, expiries, quotas, recoveries = {}, {}, defaultdict(list), defaultdict(list)
    yourself, unstated, unclear, good, alert_total = {}, {}, {}, [], 0

    def not_understood(n, m, why):
        e = next((e for e in reports_of[n] if e.arrival_is_enough), None)
        if m.when >= begin:
            add_group(unstated if e else yourself, (e.name if e else m.sender, subject_key(m.folded)), m, why)

    for n, m in enumerate(used):
        cls, groups, key_until = rules.classify(fold(m.sender_text), m.folded)
        group, inside = groups[0] if groups else "", m.when >= begin
        hosts, forwarded = names(m.folded + " " + fold(m.text or "")[:400]), bool(RE_FORWARD.match(m.folded))
        if cls is None:
            not_understood(n, m, "no rule knows this subject")
        elif cls == "recovery":
            usable = not forwarded and not rules.contradicts(m.folded)      # forwarded: sent when is not known
            items = [(m.sender, g, item) for g in groups if usable and (item := rules.item(m.folded, g))]
            for i in items:
                recoveries[i].append((m.when, hosts))
            good.append((n, m, items, hosts))
        elif cls == "alert" and inside:
            alert_total += 1
            head = m.subject.rpartition(key_until)[0] if key_until else ""
            a = alerts.setdefault((m.sender, group, head or subject_key(m.folded)),
                                  {"count": 0, "first": m, "items": {}, "cut": bool(head)})
            a["count"], a["last"] = a["count"] + 1, m
            a["items"][rules.item(m.folded, group, True), hosts] = m.when
        elif cls == "expiry":
            local = m.when.astimezone(zone)
            found, problems = expiries_in(m, local, date_order, forwarded)
            item = (m.sender, group, rules.item(RE_REL.sub(" ", mark_dates(m.folded, date_order)[0]), group, True))
            for d, note, who_ in found:
                if inside or d >= as_of.astimezone(zone).date():
                    # Another date is another item or a renewal nobody confirmed: both stay. One day off is rounding.
                    same = ["expired"] if note == "reported as expired" else [d, d - DAY, d + DAY]
                    for x in same:
                        expiries.pop((item, who_, x), None)
                    expiries[item, who_, same[0]] = (m, d, note)
            if not found and problems == ["no date in the text"] and reports_of[n]:     # the report may just carry the word
                not_understood(n, m, "an expiry word without a date")
            elif problems and inside:
                unclear[m.sender, m.folded] = (m, problems[0])
        elif cls == "quota" and inside:
            v, why = percent_in(m)
            if v is not None:
                quotas[(m.sender, group, rules.item(m.folded, group, True)), hosts].append((m.when, v, m))
            elif not why and reports_of[n]:
                not_understood(n, m, "a quota word without a percentage")
            else:
                unclear[m.sender, m.folded] = (m, why or "no percentage in the text")

    # A good word alone proves nothing. It counts when it is about an item seen here, or is all that a listed report says.
    known = defaultdict(list)
    for (sender, group, _), a in alerts.items():
        for item, hosts in a["items"]:
            known[sender, group, item].append(hosts)
    for item, hosts, *_ in [*expiries, *quotas]:
        known[item].append(hosts)
    for n, m, items, hosts in good:
        about_known = any(not h or h & hosts for i in items for h in known[i])
        if not about_known and not any(rules.good_and_nothing_else(m.folded, e.words) for e in reports_of[n]):
            not_understood(n, m, "a good word, but it closes nothing seen here or says more than that")

    # 3. Which alerts are over, and what runs out
    problems = [settle(a, sender, group, recoveries, rules, as_of, zone) for (sender, group, _), a in alerts.items()]
    problems.sort(key=lambda a: (-a["count"], a["last"].subject))
    running = running_out(expiries, quotas, recoveries, as_of, soon_days, zone)

    def newest_first(groups):
        return sorted(groups.values(), key=lambda g: g["last"].when, reverse=True)
    unclear, to_read = list(unclear.values()), sum(g["count"] for g in yourself.values())
    unproven += [f"{what}: {n}" for what, n in (
        ("messages the tool does not understand, listed under READ YOURSELF", to_read),
        ("notices without a clear value or wording", len(unclear)),
        ("alert groups quiet for 3 days, but no recovery message", sum(a["state"] != "closed" and not a["recent"] for a in problems)))
        if n]
    later = sum(x["level"] == "later" for x in running)
    if later:
        notes.append(f"Clear dates and percentages that need nothing yet: {later}. They are in the CSV.")
    action = (any(r["status"] in ("NEVER SEEN", "STOPPED", "MISSED") or r["small"]
                  or any(as_of - deadline <= RECENT for _, deadline in r["missed"]) for r in reports)
              or any(a["state"] != "closed" and a["recent"] for a in problems)
              or any(x["level"] in ("act", "soon") for x in running))
    return {"read": read, "used": len(used), "skipped": skipped, "begin": begin, "as_of": as_of, "zone": zone,
            "newest": used[-1].when if used else None, "reports": reports, "problems": problems, "alert_total": alert_total,
            "running": running, "unclear": unclear, "yourself": newest_first(yourself), "unstated": newest_first(unstated),
            "to_read": to_read, "silence": rules.silence, "unproven": unproven, "notes": notes, "soon_days": soon_days,
            "expected_given": expected is not None, "code": 1 if action else 2 if unproven else 0}


def settle(a, sender, group, recoveries, rules, as_of, zone):
    """Is this alert group over? Every item in it needs its own later recovery; same minute: the order is not known."""
    closed = {(item, hosts): closing(recoveries, (sender, group, item), hosts, last) for (item, hosts), last in a["items"].items()}
    times = [t for t in closed.values() if t]
    state, text = "open", "no recovery message seen"
    if group not in rules.has_recovery:
        state, text = "unknown", "recovery not known (no recovery rule)"
    elif len(times) == len(closed):
        state, text = "closed", f"recovery message {local_time(max(times), zone)}"
    elif times:
        text = f"recovery message for {len(times)} of {len(closed)} items only"
    if state != "closed" and len(closed) > 1 and not a["cut"]:      # one line, several items: name them
        by_item = {k: set(k[0].split()) | k[1] for k in closed}
        left = sorted(set().union(*(w for k, w in by_item.items() if not closed[k])) - set.intersection(*by_item.values()))
        if left:
            text += "; open for: " + ", ".join(left[:4]) + (f" and {len(left) - 4} more" if len(left) > 4 else "")
    return a | {"sender": sender, "state": state, "text": text, "recent": as_of - a["last"].when <= RECENT}


def running_out(expiries, quotas, recoveries, as_of, soon_days, zone):
    """Expiry dates and usage, the most urgent first. 'later' and 'closed' need nothing today."""
    def add(kind, m, first, count, order, done, act, soon, detail, due):
        level = "closed" if done else "act" if act else "soon" if soon else "later"
        out.append({"kind": kind, "m": m, "first": first, "count": count, "order": order, "level": level, "detail": detail, "due": due})
    out, today = [], as_of.astimezone(zone).date()
    many = Counter((item, hosts) for item, hosts, x in expiries if x != "expired")
    for (item, hosts, x), (m, d, note) in expiries.items():
        left = (d - today).days
        # With several open dates for one item text, it is not known which one ended.
        done = closing(recoveries, item, hosts, m.when) if x == "expired" or many[item, hosts] == 1 else None
        detail = (f"renewal message {local_time(done, zone)}" if done
                  else f"reported as expired on {d}, no renewal message seen" if x == "expired"
                  else f"date passed {-left} days ago ({d}), no renewal message seen" if left < 0
                  else f"runs out {d}, {left} days left" + (f" ({note})" if note else ""))
        add("EXPIRY", m, m, 1, left, done, left <= ACT_DAYS, left <= soon_days, detail, str(d))
    for (item, hosts), points in quotas.items():
        when, v, m = points[-1]
        done = closing(recoveries, item, hosts, when)
        detail, due = f"{v:g} percent used", ""
        if done:
            detail += f", recovery message {local_time(done, zone)}"
        elif v < 100:
            full, why = estimate_full(points)
            due = str(full.astimezone(zone).date()) if full else ""
            detail += (f", estimate: 100 percent about {due} (from {why} points)" if full else f", no estimate: {why}")
            detail += ", that date has passed" if full and full < as_of else ""
        add("QUOTA", m, points[0][2], len(points), 100 - v, done, v >= QUOTA_ACT, v >= QUOTA_SOON, detail, due)
    return sorted(out, key=lambda x: (x["order"], x["m"].subject))


def estimate_full(points):
    """(time of 100 percent, number of points) from the current rise, or (None, reason)."""
    run = [points[0]]
    for p in points[1:]:
        run = [p] if p[1] < run[-1][1] else run + [p]       # space was freed: start again
    if len(run) < 2 or run[-1][0] == run[0][0]:
        return None, "only one point"
    rise = run[-1][1] - run[0][1]
    if rise <= 0:
        return None, "not rising"
    seconds = (run[-1][0] - run[0][0]).total_seconds() * (100 - run[-1][1]) / rise
    if seconds > 3650 * 86400:
        return None, "more than ten years at this rate"
    return run[-1][0] + timedelta(seconds=seconds), len(run)


# ---------- output ----------

HEADLINE = {0: "NOTHING NEEDS ATTENTION", 1: "ACTION NEEDED", 2: "NOT PROVEN"}
COLUMNS = ["section", "status", "item", "owner", "sender", "count", "first", "last", "due", "detail", "rule"]
ADVICE = ["The lines are suggestions. Read the mail first. If it is harmless, add its line to rules.csv: the group then stays",
          "quiet while the wording is the same. '#' stands for any number, date or id: do not use it when the number is the news.",
          "A report you wait for belongs in expected.csv instead."]


def local_time(t, zone):
    return t.astimezone(zone).strftime("%Y-%m-%d %H:%M")


def who(sender):
    """Sender without a full address, so a pasted line holds no mailbox."""
    a, _, dom = sender.partition("@")
    return clean(f"{a} ({dom})" if dom else a, 60)


def head_lines(R):
    z = R["zone"]
    skipped = sum(n for n, _ in R["skipped"].values())
    why = " (" + ", ".join(f"{n} {w}" for w, (n, _) in sorted(R["skipped"].items())) + ")" if skipped else ""
    out = [f"Period {local_time(R['begin'], z)} to {local_time(R['as_of'], z)} ({z}), newest message "
           + (local_time(R["newest"], z) if R["newest"] else "none"),
           f"Messages: {R['read']} read, {R['used']} used, {skipped} skipped{why}, {R['to_read']} to read yourself"]
    if R["reports"]:
        due, lost = sum(r["judged"] for r in R["reports"]), sum(len(r["missed"]) for r in R["reports"])
        out.append(f"Expected reports: {due - lost} of {due} arrived, {lost} missed")
    if R["alert_total"]:
        out.append(f"Alerts: {R['alert_total']} messages in {len(R['problems'])} groups")
    return out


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
    """The blocks in reading order: [title, text if empty, rows]. A row is a dictionary with the keys of COLUMNS."""
    z = R["zone"]

    def row(status, item, detail, last=None, first=None, count=1, **more):
        return {"status": status, "item": item, "detail": detail, "count": count, "sender": last.sender if last else "",
                "first": local_time((first or last).when, z) if last else "", "last": local_time(last.when, z) if last else ""} | more

    def group(g, item, detail, **more):
        span = local_time(g["first"].when, z) + (f" to {local_time(g['last'].when, z)}" if g["count"] > 1 else "")
        return row(f"{g['count']}x", item, f"{span}; {detail}", g["last"], g["first"], g["count"], **more)

    def alerts(wanted):
        return [group(a, a["last"].subject, f"{a['text']}; from {who(a['sender'])}") for a in R["problems"] if wanted(a)]

    def running(level):
        return [row(x["kind"], x["m"].subject, x["detail"], x["m"], x["first"], x["count"], due=x["due"])
                for x in R["running"] if x["level"] == level]
    rank = ["NEVER SEEN", "STOPPED", "MISSED", "NOT PROVEN", "GAP", "OK"]
    reports = [row(r["status"], f"{r['e'].name} ({r['e'].schedule})", report_detail(r, z), r["last"], count=r["count"], first=None,
                   owner=r["e"].owner, due=" ".join(str(d) for d, _ in r["missed"]))
               for r in sorted(R["reports"], key=lambda r: rank.index(r["status"]))]
    fine = [r for r in reports if r["status"] == "OK"]
    small = [row("SMALL", r["e"].name, f"arrival {local_time(r['small_at'], z)}: {r['small']}; owner {r['e'].owner}", r["last"],
                 owner=r["e"].owner) for r in R["reports"] if r["small"]]
    soon = running("soon") + [row("UNCLEAR", m.subject, f"{why}; mailed {local_time(m.when, z)}", m) for m, why in R["unclear"]]
    read = [group(g, g["last"].subject, f"{g['why']}; from {who(g['last'].sender)}", rule=R["silence"](g["form"], g["last"]) or
                  "no exact line is possible for this subject") for g in R["yourself"]]
    out = [["MISSING", f"nothing missing, {len(fine)} of {len(reports)} report series complete" if R["expected_given"]
            else "not checked: no --expected list", [r for r in reports if r["status"] != "OK"]],
           ["ACT TODAY", "nothing", running("act") + small + alerts(lambda a: a["state"] != "closed" and a["recent"])],
           ["READ YOURSELF (not understood, so not judged; newest first)", "nothing", read],
           [f"RUNS OUT SOON ({R['soon_days']} days)", "nothing stated in the messages", soon],
           ["STILL OPEN, QUIET (no message for 3 days, no recovery seen)", "nothing",
            alerts(lambda a: a["state"] != "closed" and not a["recent"])],
           ["REPEATED NOISE (recovery mailed)", "nothing", alerts(lambda a: a["state"] == "closed")]]
    if R["unstated"]:
        out.append(["ARRIVED, STATE NOT STATED (accepted in the expected list)", "",
                    [group(g, g["last"].subject, f"from {who(g['last'].sender)}") for g in R["unstated"]]])
    # Only for the CSV: nothing here needs a reader today.
    rest = fine + running("later") + running("closed") + [
        row("skipped", why, f"first: {where}", count=n) for why, (n, where) in sorted(R["skipped"].items())]
    return out, rest


def as_text(R):
    out = ["DAILY CHECK: " + HEADLINE[R["code"]]] + head_lines(R)
    for title, none, rows in sections(R)[0]:
        out += ["", title] + ([] if rows else ["  " + none])
        shown = rows[:len(rows) if title == "MISSING" else 15 if title.startswith("READ") else 6]
        for r in shown:
            item = r["item"] if len(r["item"]) <= 88 else r["item"][:85] + "..."
            out += [f"  {r['status']:<10} {item}", f"  {'':<10} {r['detail']}"]
            if title.startswith("READ"):
                out.append(f"  {'':<10} line: {r['rule']}")
        if len(rows) > len(shown):
            out.append(f"  and {len(rows) - len(shown)} more: use --markdown or --csv for all")
        if rows and title.startswith("READ"):
            out += ["  " + x for x in ADVICE]
    for title, lines in (("NOT PROVEN", R["unproven"]), ("NOTES", R["notes"])):
        if lines:
            out += ["", title] + ["  " + x for x in lines]
    return "\n".join(out)


def md(s):
    return re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", s).replace("@", " at ")


def as_markdown(R):
    out = [f"# Daily check: {HEADLINE[R['code']].lower()}", ""] + [md(x) + "  " for x in head_lines(R)]
    out += ["", "Internal: holds message subjects and sender addresses.", ""]
    for title, none, rows in sections(R)[0]:
        out += [f"## {title.capitalize()}", ""]
        out += ["| Status | Item | Detail |", "|---|---|---|"] if rows else [md(none)]
        out += ["| " + " | ".join(md(r[c]) for c in ("status", "item", "detail")) + " |" for r in rows] + [""]
        if rows and title.startswith("READ"):
            out += [*ADVICE, "", "```text"] + [r["rule"] for r in rows] + ["```", ""]
    for title, lines in (("Not proven", R["unproven"]), ("Notes", R["notes"])):
        if lines:
            out += [f"## {title}", ""] + ["- " + md(x) for x in lines] + [""]
    return "\n".join(out)


def write_csv(R, path):
    def cell(v):        # a spreadsheet runs a cell that starts like a formula: put a quote in front
        s = str(v)
        return "'" + s if s.lstrip()[:1] in tuple("=+-@") and s.strip() else s
    blocks, rest = sections(R)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for title, _, rows in blocks + [["NOTHING TO DO", "", rest]]:
            for r in rows:
                w.writerow([cell({"section": title.partition(" (")[0].lower(), **r}.get(c, "")) for c in COLUMNS])


class Parser(argparse.ArgumentParser):
    def error(self, message):       # argparse uses 2, which here means "not proven"
        self.print_usage(sys.stderr)
        self.exit(3, f"input error: {message}\n")


def build_parser():
    p = Parser(description="Morning check of mailed reports: what did not arrive, what is wrong, what runs out.")
    p.add_argument("input", help="mbox file, folder of .eml files, or CSV")
    p.add_argument("--expected", help="CSV list of reports that must arrive")
    p.add_argument("--rules", help="classification rules (default: rules.csv of the kit)")
    p.add_argument("--as-of", help="check time, for example 2026-03-10T08:00 (default: now)")
    p.add_argument("--days", type=int, default=35, help="days to look back (default 35)")
    p.add_argument("--soon-days", type=int, default=30, help="expiry warning window in days (default 30)")
    p.add_argument("--tz", help="time zone of schedules and of dates without a zone, for example Europe/Istanbul or +03:00")
    p.add_argument("--date-order", choices=["dmy", "mdy"], help="order of dates such as 05/04/2026, when you know it")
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
        if not 1 <= args.days <= 3660 or not 0 <= args.soon_days <= 3660:
            raise InputError("--days must be 1 to 3660 and --soon-days 0 to 3660")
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
        R = analyse(read_input(args, notes), expected, rules, as_of, args.days, args.soon_days, zone, args.tz is not None,
                    args.date_order, notes)
        if args.markdown:
            Path(args.markdown).write_text(as_markdown(R), encoding="utf-8")
        if args.csv:
            write_csv(R, args.csv)
    except (InputError, OSError) as e:
        print(f"input error: {e}", file=sys.stderr)
        return 3
    print(as_text(R))
    return R["code"]


if __name__ == "__main__":
    sys.exit(main())
