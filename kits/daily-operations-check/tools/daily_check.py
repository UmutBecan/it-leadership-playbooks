"""Morning check for a team whose systems report by e-mail. Reads an exported mailbox, offline.

  1. What did not arrive?   expected reports compared with the messages received
  2. What is really wrong?  repeated alerts grouped into problems, with recovery if one was mailed
  3. What runs out?         expiry dates and quota steps, only when the text states them clearly

Usage: python tools/daily_check.py INPUT --expected expected.csv --tz Europe/Istanbul
INPUT is an mbox file, a folder of .eml files (or one .eml), or a CSV. Nothing is sent or changed.
Exit codes: 0 nothing needs attention, 1 action needed, 2 not proven, 3 input error.
Python 3.10+, standard library only.
"""
import argparse
import csv
import html
import io
import re
import sys
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from email import message_from_bytes
from email.header import decode_header
from email.utils import getaddresses, parsedate_tz
from functools import lru_cache
from pathlib import Path
from statistics import median

UTC = timezone.utc
DAY = timedelta(days=1)
RECENT = timedelta(days=3)      # a gap or an alert this young needs action; Friday is still seen on Monday
STALE = timedelta(hours=24)     # newest message older than this: the export may be old
ACT_DAYS = 7                    # an expiry this close belongs under "act today"
QUOTA_ACT, QUOTA_SOON = 90, 70
MONTHLY = timedelta(days=70)    # monthly reports are judged over at least this long: it always holds a whole month
SILENCE = timedelta(days=8)      # no mail at all for longer than this: the export may have a hole
SMALL = 0.5                     # smaller than half of the usual size
SMALL_MIN_HISTORY = 4
MAX_HEADER, MAX_SUBJECT, MAX_TEXT = 4000, 500, 4000
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class InputError(Exception):
    pass


# ---------- text ----------

@lru_cache(maxsize=200_000)
def fold(s):
    """Case and accent insensitive form. Dotted and dotless i become i, so BAŞARISIZ = basarisiz."""
    s = s.replace("\u0131", "i").replace("\u0130", "i")
    s = unicodedata.normalize("NFKD", s).casefold()
    return "".join(c for c in s if not unicodedata.combining(c))


def clean(s, limit=MAX_SUBJECT):
    """One line, no control or direction characters: mail subjects are untrusted text."""
    s = "".join(" " if c in "\r\n\t" else c for c in s[:limit * 4]
                if c in "\r\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
    return " ".join(s.split())[:limit]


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
        self.any = bool(self.text) and not self.alts   # only stars
        if self.text and not self.alts and "*" not in self.text:
            raise InputError(f"pattern has no words: {text!r}")

    @staticmethod
    def _edge_ok(s, i, j, left, right):
        if left and i > 0 and s[i].isalnum() and s[i - 1].isalnum():
            return False
        return not (right and j < len(s) and s[j - 1].isalnum() and s[j].isalnum())

    def _find(self, s, piece, pos, left, right):
        i = s.find(piece, pos)
        while i >= 0:
            if self._edge_ok(s, i, i + len(piece), left, right):
                return i
            i = s.find(piece, i + 1)
        return -1

    def _spans(self, s, alt, pos=0):
        """Places of the pieces of one alternative, or None. A piece before a '*' reaches to the end of its word."""
        pieces, left, right = alt
        out = []
        for n, p in enumerate(pieces):
            last = n == len(pieces) - 1
            i = self._find(s, p, pos, left and n == 0, right and last)
            if i < 0:
                return None
            pos = i + len(p)
            while not (right and last) and p[-1].isalnum() and pos < len(s) and s[pos].isalnum():
                pos += 1
            out.append((i, pos))
            pos = i + len(p)
        return out

    def matches(self, folded):
        return self.any or not self.text or any(self._spans(folded, a) for a in self.alts)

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


# ---------- dates ----------

MONTHS = {}
for _n, _names in enumerate(["january jan ocak", "february feb subat", "march mar mart", "april apr nisan",
                             "may mayis", "june jun haziran", "july jul temmuz", "august aug agustos",
                             "september sep sept eylul", "october oct ekim", "november nov kasim",
                             "december dec aralik"], 1):
    for _m in _names.split():
        MONTHS[_m] = _n
_MON = "(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + ")"
RE_YMD = re.compile(r"(?<![0-9])(20[0-9]{2})([-/.])([0-9]{1,2})\2([0-9]{1,2})(?![0-9])")
RE_NUM = re.compile(r"(?<![0-9])(?<![0-9]\.)([0-9]{1,2})([-/.])([0-9]{1,2})\2(20[0-9]{2}|[0-9]{2})(?!\.?[0-9])")
RE_DMON = re.compile(r"(?<![0-9])([0-9]{1,2})(?:st|nd|rd|th)?[ .-]{1,3}" + _MON + r"\b(?:[ ,.-]{1,3}(20[0-9]{2})(?![0-9]))?")
RE_MOND = re.compile(r"\b" + _MON + r"[ .]{1,3}([0-9]{1,2})(?:st|nd|rd|th)?(?![0-9])(?:[ ,]{1,3}(20[0-9]{2})(?![0-9]))?")
RE_REL = re.compile(r"\b(?:(in|within)(?: the next)? ([0-9]{1,4}) (day|hour)s?\b"
                    r"|([0-9]{1,4}) (day|hour)s? (?:left|remaining)\b"
                    r"|([0-9]{1,4}) (gun|saat) (icinde|sonra|kaldi)\b)")
# "Today" counts only next to the expiry verb: "licence expiring: renew today" states no date.
RE_NEAR = re.compile(r"\bexpir\w*:? (?:on |by )?(today|tomorrow)\b|\b(bugun|yarin) (?:dol|sona er|bit)\w*")
# Wording that denies the expiry: a negation or zero before the verb in the same clause, or a zero after a colon.
RE_NOT_EXPIRING = re.compile(
    r"(?<![\w.,-])(?:not|no(?![ .:#]*[0-9])|never|none|cannot|\w+n['\u2019]t|0)(?![\w-]|[.,:][0-9])(?! (?:been |yet )*renewed)[^.;,:]{0,60}\bexpir"
    r"|\bexpir[^.;,:]{0,40}(?:[:=] ?(?:0|none|no|yok)\b|\?)|\b(?:dol|er|bit)m[ae]\w+|\b(?:degil|yok)\b")
RE_EXPIRY_DATE = re.compile(r"\bexpir\w*(?: date| on| at| by| is| as of|[ :=])* #|# (?:tarihinde|itibar)")
RE_TIME = re.compile(r"(?<![0-9])[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?:\.[0-9]+)?(?![0-9])")


def _safe_date(y, m, d):
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def numeric_date(a, b, y, order):
    """(date, problem). Day/month order is used only when it is proven or was given."""
    if len(y) == 2:
        return None, "two-digit year"
    a, b = int(a), int(b)
    if order == "dmy" or (order is None and a > 12):
        got = _safe_date(y, b, a)
    elif order == "mdy" or (order is None and b > 12) or a == b:
        got = _safe_date(y, a, b)
    else:
        return None, "day/month order is ambiguous"
    return got, None if got else "not a valid date"


def find_dates(text, order):
    """Dates written in folded text. Returns (set of dates, list of problems, text without them)."""
    found, problems = set(), []

    def ymd(m):
        d = _safe_date(m[1], m[3], m[4])
        found.add(d) if d else problems.append("not a valid date")
        return " # "

    def num(m):
        d, why = numeric_date(m[1], m[3], m[4], order)
        found.add(d) if d else problems.append(why)
        return " # "

    def named(day, mon, year):
        if not year:
            problems.append("date without a year")
            return
        d = _safe_date(year, MONTHS[mon], day)
        found.add(d) if d else problems.append("not a valid date")

    text = RE_YMD.sub(ymd, text)
    text = RE_NUM.sub(num, text)
    text = RE_DMON.sub(lambda m: named(m[1], m[2], m[3]) or " # ", text)
    text = RE_MOND.sub(lambda m: named(m[2], m[1], m[3]) or " # ", text)
    return found, problems, text


def stated_expiry(text, sent_local, order, forwarded=False):
    """(date, note, problem) for one piece of folded text. All None: no date in it."""
    if RE_NOT_EXPIRING.search(text):
        return None, "", "negated or zero, so not read as an expiry"
    dates, problems, rest = find_dates(text, order)
    rel = set()
    note = ""
    for m in RE_REL.finditer(rest):
        n = int(m[2] or m[4] or m[6])
        hours = (m[3] or m[5] or m[7]) in ("hour", "saat")
        rel.add((sent_local + timedelta(**{"hours" if hours else "days": n})).date())
        if m[1] == "within" or m[8] == "icinde":
            note = "at the latest"
    if not dates and not problems:
        for m in RE_NEAR.finditer(rest):
            rel.add(sent_local.date() + (DAY if (m[1] or m[2]) in ("tomorrow", "yarin") else timedelta(0)))
    if forwarded and rel:
        if not dates and not problems:
            return None, "", "forwarded or a reply: the days count from an earlier, unknown date"
        rel.clear()
    if problems:
        return None, "", problems[0]
    if len(dates) == 1:
        d = next(iter(dates))
        if d <= sent_local.date() and not RE_EXPIRY_DATE.search(rest):
            return None, "", "the date may be the date of the message"
        if all(abs(r - d) <= DAY for r in rel):
            return d, "", None
        return None, "", "date and number of days do not agree"
    if len(dates) > 1 or len(rel) > 1:
        return None, "", "more than one date"
    if rel:
        return next(iter(rel)), note, None
    return None, "", None


RE_PCT = re.compile(r"(?<![0-9.,])(?:%\s?([0-9]{1,3}(?:[.,][0-9]{1,2})?)|"
                    r"([0-9]{1,3}(?:[.,][0-9]{1,2})?)\s?(?:%|percent\b|per cent\b)|yuzde ([0-9]{1,3})\b)(?:['\u2019][a-z]{1,4}\b)?")
RE_FREE = re.compile(r"(?<![\w-])(?:free|left|remaining|available|low|bos|kalan|kaldi|dusuk)(?![\w-])")
RE_USED = re.compile(r"(?<![\w-])(?:used|usage|full|quota|dolu|doldu|doluluk|kullan\w*|kota\w*)(?![\w-])")
RE_FULL = re.compile(r"\b(?:quota exceeded|exceeded (?:the |your |its )?(?:storage )?quota|over quota|quota (?:is )?(?:full|reached)|"
                     r"(?:is|are) full|kota(?:si|niz)? (?:asildi|doldu))\b")


def stated_percent(text):
    """(percent used, problem). Both None: nothing stated.

    The word right after the number decides between used and free, then the only such word in the text.
    A low value without any such word is refused: "disk space 5%" is more likely free than used.
    """
    seen, open_values = set(), set()
    free, used = RE_FREE.search(text), RE_USED.search(text)
    for m in RE_PCT.finditer(text):
        v = float((m[1] or m[2] or m[3]).replace(",", "."))
        after = m.end() + (text[m.end():m.end() + 1] == " ")
        if RE_FREE.match(text, after):
            seen.add(100 - v)
        elif RE_USED.match(text, after):
            seen.add(v)
        else:
            open_values.add(v)
    if not seen and len(open_values) == 1:
        v = open_values.pop()
        v = 100 - v if free and not used else v
        if (free and used) or (not used and v < QUOTA_SOON):
            return None, "used or free is not stated clearly"
        seen.add(v)
    seen |= open_values
    if len(seen) == 1:
        v = seen.pop()
        return (v, None) if v >= 0 else (None, "percentage out of range")
    if len(seen) > 1:
        return None, "more than one percentage"
    if not RE_FULL.search(text):
        return None, None
    return (None, "negated wording") if RE_DOUBT.search(text) else (100.0, None)


# Words that take a good message back: negation, condition, future, part. Not a complete list, and it need not be:
# a recovery closes an item only when nothing but the item is left of it (Rules.item). This list only decides
# whether a doubtful message is shown as a problem of its own.
RE_DOUBT = re.compile(
    r"(?<![\w-])(?:not|no(?![ .:#]*[0-9])|never|none|cannot|\w+n['\u2019]t|unable|unless|if|but|except|only|partial(?:ly)?|pending|false|will|"
    r"must|should|needs?|please|to be|([0-9]+) (?:out )?of (?!\1(?![0-9]))[0-9]+|0 (?:\w+ )?(?=succe|passed|complet|fixed|basari)|"
    r"degil|yok|kismen|ancak|\w+m[ae](?:di|mis|z|yecek|yacak)\w*)(?![\w-])|\?")


# ---------- subject keys ----------

RE_PREFIX = re.compile(r"^(?:(?:re|fw|fwd|ynt|ilt) ?: ?){1,5}")
RE_TAGS = r"^(?:\[[^\]]{1,40}\] ?){0,3}"
RE_FORWARD = re.compile(RE_TAGS + r"(?:re|fw|fwd|ynt|ilt|aw|wg) ?:")
RE_NOT_A_REPORT = re.compile(RE_TAGS + r"(?:(?:re|fw|fwd|ynt|ilt|aw|wg|read|okundu|recall|undeliverable|teslim edilemedi) ?:|"
                             r"(?:automatic reply|auto(?:matic)?[- ]?(?:reply|response)|out of office|otomatik (?:yanit|cevap)|ofis disinda)\b)")
RE_RUN = re.compile(r"\b(?:run|build|pipeline|workflow)\b")     # here '#12' is a run number, elsewhere it may be a name
RE_END_ID = re.compile(r"\((?=[a-f]*[0-9])[0-9a-f]{7,40}\)$")
RE_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
RE_HEX = re.compile(r"\b(?=[a-f]*[0-9])(?=[0-9]*[a-f])[0-9a-f]{7,64}\b")
RE_LONGNUM = re.compile(r"[0-9]{5,}")
RE_NUMBER = re.compile(r"(?<![\w-])(?:#\s?)?[0-9]+(?:[.,][0-9]+)*%?(?![\w-])")
RE_WORDS = re.compile(r"[^\W_]+(?:[-.][^\W_]+)*|#")


@lru_cache(maxsize=200_000)
def subject_key(folded, strict=False):
    """Folded subject without ids, dates and numbers.

    Names such as srv-01 and IP addresses stay, so two machines are two problems. The strict form decides
    whether a recovery is about the same item: it keeps every number that may be a name ('VM 1001'), and drops
    only dates, times, percentages, run numbers and an id in brackets at the end.
    """
    s = RE_PREFIX.sub("", folded)
    run = RE_RUN.search(s)
    if strict:
        s = RE_END_ID.sub("#", s)
    s = find_dates(s, None)[2]
    s = RE_TIME.sub(" # ", s)
    if not strict:
        s = RE_HEX.sub("#", RE_UUID.sub("#", s))

    def number(m):
        t = m[0]
        if t.count(".") == 3 and "," not in t:
            return t
        if strict and t[-1] != "%" and (t[0] != "#" or not run):
            return t.strip("# ")
        return "#"

    s = RE_NUMBER.sub(number, s)
    return " ".join(RE_WORDS.findall(s if strict else RE_LONGNUM.sub("#", s)))


RE_NAME = re.compile(r"(?<![\w@.-])[^\W\d_][\w-]*(?:[.@][\w-]+)*")


def names(folded):
    """Host names, domains and addresses in a mail body: words with a digit, an inner dot or an '@'."""
    s = RE_HEX.sub(" ", RE_UUID.sub(" ", find_dates(folded, None)[2]))
    return frozenset(w for w in RE_NAME.findall(s) if re.search(r"[0-9.@]", w))


# ---------- messages ----------

class Msg:
    __slots__ = ("when", "naive", "sender", "sender_text", "subject", "size", "att", "text", "mid", "problem", "note",
                 "folded", "where")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


def header_text(raw):
    raw = re.sub(r"\r?\n[ \t]?", " ", raw[:MAX_HEADER])
    if any("\udc80" <= c <= "\udcff" for c in raw):         # raw 8-bit header
        raw = raw.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    if "=?" not in raw:
        return raw
    try:
        parts = decode_header(raw)
    except Exception:       # damaged base64 in an encoded word: keep the raw text, do not lose the message
        return raw
    out = []
    for data, charset in parts:
        if isinstance(data, str):
            out.append(data)
            continue
        try:
            out.append(data.decode(charset or "ascii", "replace"))
        except LookupError:
            out.append(data.decode("utf-8", "replace"))
    return "".join(out)


KNOWN_ZONE = re.compile(r"(?:[+-][0-9]{4}(?:\s*\([^()]{0,60}\))?|\b(?:gmt|utc?|z|est|edt|cst|cdt|mst|mdt|pst|pdt))\s*$", re.I)


def header_date(raw):
    """(aware datetime or None, naive datetime or None) from an RFC 5322 date."""
    raw = " ".join((raw or "")[:200].split())
    try:
        p = parsedate_tz(raw)
        if not p:
            return None, None
        naive = datetime(*p[:6])
        if KNOWN_ZONE.search(raw):
            return naive.replace(tzinfo=timezone(timedelta(seconds=p[9] or 0))).astimezone(UTC), None
    except (ValueError, OverflowError, TypeError, IndexError):
        return None, None
    # A zone name that is not standard (for example CEST) is not guessed.
    return (None, None) if re.search(r"[a-z]{3,}\)?$", raw, re.I) else (None, naive)


def strip_html(s):
    out, skip = [], False
    for n, part in enumerate(s.split("<")):
        tag, sep, rest = part.partition(">")
        if n == 0 and not s.startswith("<"):
            out.append(part)
            continue
        name = tag[:8].lower()
        if name.startswith(("style", "script")):
            skip = True
        elif name.startswith(("/style", "/script")):
            skip = False
        if sep and not skip:
            out.append(rest)
    return html.unescape(" ".join(out))


def parse_eml(data, where):
    if not data.strip():
        return Msg(problem="empty file", where=where)
    try:
        m = message_from_bytes(data)
        head = {}
        received = None
        for k, v in m.raw_items():
            k = k.lower()
            if k == "received" and received is None:
                received = v
            head.setdefault(k, v)
        if not ({"from", "subject", "date"} & set(head)):
            return Msg(problem="no mail headers", where=where)
        text, att, hyper = "", 0, ""
        for part in m.walk():
            if part.is_multipart():
                continue
            ctype = part.get_content_type()
            is_att = part.get_content_disposition() == "attachment" or bool(part.get_filename())
            if not is_att and (ctype not in ("text/plain", "text/html") or text):
                continue
            body = part.get_payload(decode=True) or b""
            if is_att:
                att += len(body)
                continue
            cs = part.get_content_charset() or "utf-8"
            try:
                body = body[:MAX_TEXT * 8].decode(cs, "replace")
            except LookupError:
                body = body[:MAX_TEXT * 8].decode("utf-8", "replace")
            if ctype == "text/plain":
                text = body
            elif not hyper:
                hyper = strip_html(body)
    except Exception as e:      # one damaged message must not stop the morning check; it is counted
        return Msg(problem=f"cannot be parsed ({type(e).__name__})", where=where)
    when, naive = header_date(head.get("date"))
    note = None
    if when is None and naive is None and received:
        when, naive = header_date(received.rpartition(";")[2])
        note = "received"
    sender = header_text(head.get("from", ""))
    return Msg(when=when, naive=naive, sender_text=clean(sender), subject=clean(header_text(head.get("subject", ""))),
               size=len(data), att=att, text=clean(text or hyper, MAX_TEXT), mid=(head.get("message-id") or "").strip()[:300],
               note=note, where=where)


RE_FROM_LINE = re.compile(rb"^From \S{1,300} .{0,60}[0-9]{1,2}:[0-9]{2}.{0,30}[0-9]{4}")


def read_mbox(path):
    with open(path, "rb") as f:
        buf, n, blank = None, 0, True
        for line in f:
            if blank and line.startswith(b"From ") and RE_FROM_LINE.match(line):
                if buf is not None:
                    yield parse_eml(b"".join(buf), f"message {n}")
                buf, n = [], n + 1
            elif buf is not None:
                buf.append(line)
            elif line.strip():
                raise InputError(f"{path}: not an mbox file (no 'From ' line at the start)")
            blank = not line.strip()
        if buf is not None:
            yield parse_eml(b"".join(buf), f"message {n}")


def read_folder(path, notes):
    other = 0
    for p in sorted(path.rglob("*")):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext == ".eml":
            try:
                yield parse_eml(p.read_bytes(), p.name)
            except OSError as e:
                yield Msg(problem=f"cannot be opened ({type(e).__name__})", where=p.name)
        elif ext == ".msg":
            yield Msg(problem="Outlook .msg is not supported, save as .eml", where=p.name)
        else:
            other += 1
    if other:
        notes.append(f"Files in the folder that are not mail, ignored: {other}.")


ALIASES = {
    "date": "date|received|date received|received date|received time|receivedtime|receiveddatetime|date/time|datetime|sent|"
            "sent on|date sent|timestamp|origin_timestamp_utc|tarih|alındı|alınma|alınma tarihi|alınma zamanı|gönderildi|gönderilme tarihi",
    "from": "from|sender|from: (address)|from address|sender address|senderaddress|sender_address|from: (name)|from email|"
            "kimden|gönderen|kimden: (adres)|kimden: (ad)|gönderen adresi",
    "subject": "subject|message subject|message_subject|title|konu",
    "size": "size|message size|message_size|size (bytes)|total_bytes|boyut|ileti boyutu",
    "attachment_size": "attachment_size|attachment size|attachments size|ek boyutu",
    "snippet": "snippet|preview|body|body preview|bodypreview|text|gövde|içerik|önizleme",
    "id": "message-id|message id|messageid|message_id|internetmessageid",
}
ALIASES = {k: [fold(x) for x in v.split("|")] for k, v in ALIASES.items()}
RE_SIZE = re.compile(r"\s*([0-9]+)(?:([.,])([0-9]+))?\s*(b|bytes?|bayt|kb|kib|mb|mib|gb|gib)?\s*$", re.I)


def parse_size(s):
    m = RE_SIZE.match(s or "")
    if not m or (m[2] and len(m[3]) == 3):      # 1,234: decimals or thousands? not guessed
        return None
    v = float(m[1] + "." + (m[3] or "0"))
    return int(v * {"k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}.get((m[4] or "b")[0].lower(), 1))


def open_csv(path, encoding=None):
    data = Path(path).read_bytes()
    if encoding is None:
        encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        text = data.decode(encoding)
    except LookupError:
        raise InputError(f"unknown encoding: {encoding}")
    except UnicodeError:
        raise InputError(f"{path}: not readable as {encoding}. Save as CSV UTF-8 or pass --encoding (cp1254 for Turkish Windows).")
    text = text.replace("\x00", "")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    if not first:
        raise InputError(f"{path}: empty file, no header row")
    delim = max(",;\t", key=first.count)
    csv.field_size_limit(50_000_000)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delim))
    except csv.Error as e:
        raise InputError(f"{path}: {e}")
    rows = [r for r in rows if any(c.strip() for c in r)]
    return [c.strip() for c in rows[0]], rows[1:]


RE_CSVDATE = re.compile(r"\s*([0-9]{1,2})([./-])([0-9]{1,2})\2([0-9]{4}|[0-9]{2})[ ,T]*"
                        r"(?:([0-9]{1,2})[:.]([0-9]{2})(?:[:.]([0-9]{2}))?)?\s*(am|pm|oo|os)?\s*$")


def iso_date(s):
    s = s.strip()
    if s[-1:] in "zZ":
        s = s[:-1] + "+00:00"
    s = re.sub(r"(\.[0-9]{6})[0-9]+", r"\1", s)
    s = re.sub(r"\s+([+-][0-9]{2}:?[0-9]{2})$", r"\1", s)
    s = re.sub(r"([+-][0-9]{2})([0-9]{2})$", r"\1:\2", s) if ":" in s else s
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def csv_order(values, order, notes):
    """Day/month order of the date column: given, or proven by a value above 12, or refused."""
    if order:
        return order
    first = second = unclear = False
    for v in values:
        m = RE_CSVDATE.match(fold(v))
        if m:
            a, b = int(m[1]), int(m[3])
            first, second = first or a > 12, second or b > 12
            unclear = unclear or a != b
    if first and second:
        raise InputError("the date column mixes day/month and month/day. Export ISO dates (2026-03-09 06:12).")
    if first or second:
        got = "dmy" if first else "mdy"
        notes.append(f"Dates in the CSV read as {'day/month' if first else 'month/day'}: a value above 12 proves it.")
        return got
    if unclear:
        raise InputError("day/month order in the date column cannot be proven. Pass --date-order dmy or mdy.")
    return "dmy"


def read_csv_messages(path, args, notes):
    head, rows = open_csv(path, args.encoding)
    folded = [" ".join(fold(h).split()) for h in head]
    cols = {}
    for key, names in ALIASES.items():
        hits = [folded.index(n) for n in names if n in folded]
        if hits:
            cols[key] = hits if key == "from" else hits[:1]
    for item in args.map:
        key, sep, name = item.partition("=")
        key = key.strip().lower()
        if not sep or key not in ALIASES:
            raise InputError(f"--map {item}: use one of {', '.join(ALIASES)} = column name")
        if fold(name).strip() not in folded:
            raise InputError(f"--map {item}: no such column. Columns: {', '.join(head)}")
        cols[key] = [folded.index(fold(name).strip())]
    lost = [k for k in ("date", "from", "subject") if k not in cols]
    if lost:
        raise InputError(f"{path}: no column found for {', '.join(lost)}. Columns: {', '.join(head)}. Use --map date=NAME.")
    if "size" not in cols:
        notes.append("The CSV has no size column: sizes were not checked.")

    def cell(r, key):
        return " ".join(r[i] for i in cols.get(key, []) if i < len(r)).strip()

    order = None
    if any(RE_CSVDATE.match(fold(cell(r, "date"))) for r in rows):
        order = csv_order([cell(r, "date") for r in rows], args.date_order, notes)
    for n, r in enumerate(rows, 2):
        raw = cell(r, "date")
        when = naive = None
        got = iso_date(raw) if raw else None
        m = None if got else RE_CSVDATE.match(fold(raw))
        try:
            if got:
                when, naive = (got.astimezone(UTC), None) if got.tzinfo else (None, got)
            elif m:
                d, _ = numeric_date(m[1], m[3], m[4], order)
                h = int(m[5] or 0)
                if m[8]:
                    h = h % 12 + (12 if m[8] in ("pm", "os") else 0)
                naive = datetime.combine(d, time(h, int(m[6] or 0), int(m[7] or 0))) if d else None
            elif raw:
                when, naive = header_date(raw)
        except (ValueError, OverflowError):
            when = naive = None
        yield Msg(when=when, naive=naive, sender_text=clean(cell(r, "from")), subject=clean(cell(r, "subject")),
                  size=parse_size(cell(r, "size")), att=parse_size(cell(r, "attachment_size")),
                  text=clean(cell(r, "snippet"), MAX_TEXT), mid=cell(r, "id"), where=f"row {n}")


def read_input(args, notes):
    path = Path(args.input)
    if not path.exists():
        raise InputError(f"{path}: not found")
    if path.is_dir():
        return read_folder(path, notes)
    if path.suffix.lower() in (".csv", ".tsv"):
        return read_csv_messages(path, args, notes)
    if path.suffix.lower() == ".eml":
        return iter([parse_eml(path.read_bytes(), path.name)])
    return read_mbox(path)


@lru_cache(maxsize=50_000)
def address(text):
    """Address if there is one, else the folded text."""
    got = getaddresses([text[:500]])
    for _, a in got:
        if "@" in a:
            return a.strip().lower()
    m = re.search(r"[^\s<>\"',;]{1,64}@[^\s<>\"',;]{1,255}", text)
    return m[0].lower() if m else fold(text)


# ---------- expected reports ----------

class Expected:
    def __init__(self, row, line):
        def bad(why):
            raise InputError(f"expected list, row {line} ({row.get('name') or 'no name'}): {why}")
        self.name = clean(row.get("name", ""), 80)
        if not self.name:
            bad("name is empty")
        self.owner = clean(row.get("owner", ""), 60)
        s, t = row.get("sender_pattern", "").strip(), row.get("subject_pattern", "").strip()
        if not s and not t:
            bad("give a sender or a subject pattern, otherwise every message matches")
        self.sender, self.subject = Pattern(s), Pattern(t)
        self.schedule = fold(row.get("schedule", "")).strip()
        if self.schedule not in ("daily", "weekdays", "weekly", "monthly"):
            bad("schedule must be daily, weekdays, weekly or monthly")

        def number(key, default):
            v = row.get(key, "").strip().replace(",", ".")
            try:
                n = float(v) if v else default
            except ValueError:
                n = -1.0
            if n is not None and not 0 <= n < 1e9:
                bad(f"{key} must be a number, zero or more")
            return n
        g = number("grace_hours", 0.0)
        if g > 24 * 60:
            bad("grace_hours is more than 60 days")
        self.grace = timedelta(hours=g)
        self.min_kb, self.min_att_kb = number("min_size_kb", None), number("min_attachment_kb", None)
        day, at = fold(row.get("day", "")).strip(), row.get("time", "").strip()
        self.day, self.at = None, None
        if at:
            m = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})", at)
            if not m or int(m[1]) > 23 or int(m[2]) > 59:
                bad("time must be HH:MM")
            self.at = time(int(m[1]), int(m[2]))
        if self.schedule == "weekly" and day:
            if day[:3] not in WEEKDAYS:
                bad("day of a weekly report must be mon, tue, wed, thu, fri, sat or sun")
            self.day = WEEKDAYS.index(day[:3])
        elif self.schedule == "monthly" and day:
            if day != "last" and not (day.isdigit() and 1 <= int(day) <= 31):
                bad("day of a monthly report must be 1 to 31 or last")
            self.day = 31 if day == "last" else int(day)
        elif day:
            bad("day is only for weekly and monthly")
        if self.at and self.schedule in ("weekly", "monthly") and self.day is None:
            bad("time needs a day for weekly and monthly")
        self.fixed = self.at is not None or self.day is not None

    def slots(self, begin, end, zone):
        """Slots (label date, window start, due, deadline), all in UTC. Wall-clock times follow the zone,
        so a 06:00 report stays a 06:00 report across a clock change."""
        def utc(d, t=time(0)):
            return datetime.combine(d, t, zone).astimezone(UTC)
        first, last = begin.astimezone(zone).date(), end.astimezone(zone).date()
        out = []
        if self.schedule == "monthly":
            y, m = first.year, first.month
            while date(y, m, 1) <= last:
                ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
                month_end = date(ny, nm, 1) - DAY
                if self.fixed:
                    d = date(y, m, min(self.day, month_end.day))
                    out.append((d, None, utc(d, self.at) if self.at else utc(d + DAY)))
                else:
                    out.append((date(y, m, 1), utc(date(y, m, 1)), utc(month_end + DAY)))
                y, m = ny, nm
        elif self.schedule == "weekly" and not self.fixed:
            d = first - timedelta(days=first.weekday())
            while d <= last:
                out.append((d, utc(d), utc(d + 7 * DAY)))
                d += 7 * DAY
        else:
            d = first
            while d <= last:
                wd = d.weekday()
                if (self.schedule == "daily" or (self.schedule == "weekdays" and wd < 5)
                        or (self.schedule == "weekly" and wd == self.day)):
                    out.append((d, None if self.fixed else utc(d), utc(d, self.at) if self.at else utc(d + DAY)))
                d += DAY
        res, prev = [], None
        for d, start, due in out:
            deadline = due + self.grace
            if start is None:
                start = prev
            prev = deadline
            if start is not None:
                res.append((d, start, due, deadline))
        return res


def read_expected(path, encoding):
    head, rows = open_csv(path, encoding)
    names = [fold(h).strip().replace(" ", "_") for h in head]
    lost = [c for c in ("name", "sender_pattern", "subject_pattern", "schedule") if c not in names]
    if lost:
        raise InputError(f"{path}: missing column {', '.join(lost)}")
    out = [Expected(dict(zip(names, r)), n) for n, r in enumerate(rows, 2)]
    dup = [n for n, c in Counter(fold(e.name) for e in out).items() if c > 1]
    if dup:
        raise InputError(f"{path}: name used twice: {dup[0]}")
    if not out:
        raise InputError(f"{path}: no expected report in the list")
    return out


def judge(e, arrivals, begin, as_of, zone):
    """Compare one expected report with its arrivals (messages sorted by time)."""
    times = [m.when for m in arrivals]
    slots = e.slots(begin - MONTHLY, as_of + timedelta(days=35), zone)
    got = [[] for _ in slots]
    spare = []
    starts = [s[1] for s in slots]
    for m in arrivals:
        for i in range(bisect_right(starts, m.when) - 1, -1, -1):
            # Fixed windows are (start, deadline]; calendar windows are [start, end).
            if e.fixed and m.when <= slots[i][1]:
                continue
            if m.when <= slots[i][3] if e.fixed else m.when < slots[i][2]:
                got[i].append(m)
            else:
                spare.append(m)
            break
    late = set()
    for i, (_, _, due, deadline) in enumerate(slots):
        if got[i]:
            continue
        if e.fixed:
            if i + 1 < len(slots) and got[i + 1]:
                a = got[i + 1][0]
                if a.when - due < slots[i + 1][2] - a.when:     # nearer to the slot that was missed
                    got[i].append(got[i + 1].pop(0))
                    late.add(i)
        else:
            pick = next((m for m in spare if due <= m.when <= deadline), None)
            if pick:
                spare.remove(pick)
            elif i + 1 < len(slots) and len(got[i + 1]) > 1 and got[i + 1][0].when <= deadline:
                pick = got[i + 1].pop(0)
            if pick:
                got[i].append(pick)
    judged, missed, late_n = 0, [], 0
    last_judged_missed = False
    for i, (d, start, due, deadline) in enumerate(slots):
        if deadline > as_of or due <= begin:
            continue
        covered = begin <= (max(start, due - DAY) if e.fixed else start)
        if not got[i] and not covered:
            continue
        judged += 1
        last_judged_missed = not got[i]
        if not got[i]:
            missed.append((d, deadline))
        elif i in late:
            late_n += 1
    last = arrivals[-1] if arrivals else None
    r = {"e": e, "last": last, "judged": judged, "missed": missed, "late": late_n, "count": len(times),
         "small": None, "small_at": None, "small_count": 0, "size_unknown": False}
    if last_judged_missed and not (last and last.when > missed[-1][1]):
        if not last:
            r["status"] = "NEVER SEEN"
        else:
            run = sum(1 for _, dl in missed if dl > last.when)
            r["status"] = "STOPPED" if run >= 2 else "MISSED"
    elif not judged:
        r["status"] = "NOT PROVEN"
    else:
        r["status"] = "GAP" if missed else "OK"
    # Size: below the stated minimum, or below half of the median of the earlier arrivals.
    sizes = []
    for m in arrivals:
        why = None
        if e.min_kb is not None and m.size is not None and m.size < e.min_kb * 1024:
            why = f"{kb(m.size)}, minimum is {e.min_kb:g} KB"
        elif e.min_att_kb is not None and m.att is not None and m.att < e.min_att_kb * 1024:
            why = f"attachment {kb(m.att)}, minimum is {e.min_att_kb:g} KB"
        elif m.size is not None and len(sizes) >= SMALL_MIN_HISTORY and m.size < SMALL * median(sizes[-30:]):
            why = f"{kb(m.size)}, usual is {kb(median(sizes[-30:]))}"
        if m.size is not None and not why:
            sizes.append(m.size)
        if why and m.when >= begin:
            r["small_count"] += 1
        if why and (m is last or as_of - m.when <= RECENT):
            r["small"], r["small_at"] = why, m.when
    if last and ((e.min_kb is not None and last.size is None) or (e.min_att_kb is not None and last.att is None)):
        r["size_unknown"] = True
    return r


def kb(n):
    return f"{n / 1024:.0f} KB" if n >= 10240 else f"{n / 1024:.1f} KB"


# ---------- rules ----------

class Rules:
    def __init__(self, path, encoding=None):
        head, rows = open_csv(path, encoding)
        names = [fold(h).strip() for h in head]
        if "class" not in names or "pattern" not in names:
            raise InputError(f"{path}: columns class and pattern are needed")
        self.rows, self.ignore = [], []
        self.has_recovery = set()
        phrases = defaultdict(list)
        for n, r in enumerate(rows, 2):
            row = dict(zip(names, r))
            cls = fold(row.get("class", "")).strip()
            if cls not in ("ignore", "info", "alert", "recovery", "expiry", "quota"):
                raise InputError(f"{path}, row {n}: unknown class {cls!r}")
            text, sender = row.get("pattern", ""), row.get("sender", "")
            if not text.strip() and not sender.strip():
                raise InputError(f"{path}, row {n}: pattern is empty")
            pat, snd = Pattern(text), Pattern(sender)
            groups = fold(row.get("group", "")).split() or ([cls] if cls in ("expiry", "quota") else [])
            if cls == "ignore":
                if "*" in text or not text.strip():
                    raise InputError(f"{path}, row {n}: ignore rows take phrases without '*'")
                self.ignore.append((snd, pat))
                continue
            if cls == "recovery":
                if not groups:
                    raise InputError(f"{path}, row {n}: a recovery row needs the group it closes")
                self.has_recovery.update(groups)
            if cls == "alert" and len(groups) > 1:
                raise InputError(f"{path}, row {n}: an alert row takes one group")
            key = fold(row.get("key_until", ""))
            if key and cls != "alert":
                raise InputError(f"{path}, row {n}: key_until is only for alert rows")
            self.rows.append((cls, tuple(groups), snd, pat, key))
            for g in groups:
                if cls == "alert":      # "[*] run failed:" frames the item, only plain phrases tell the state
                    pat = Pattern.union([pat])
                    pat.alts = [a for a in pat.alts if len(a[0]) == 1]
                if cls != "quota":      # 'disk' and 'mailbox' name the item
                    phrases[g].append(pat)
        zero = [p for snd, p in self.ignore if not snd.text]
        self.phrases = {g: Pattern.union(p + zero) for g, p in phrases.items()}
        self.problems = Pattern.union(p for cls, _, _, p, _ in self.rows if cls == "alert")
        self.item = lru_cache(maxsize=200_000)(self._item)
        self.classify = lru_cache(maxsize=200_000)(self._classify)

    def _classify(self, sender_folded, subject_folded):
        """(class, groups, key_until, unsure). A recovery with a doubtful word is a problem, not a recovery;
        a recovery that also names a problem ('Resolved: disk full') is unsure until it closes something."""
        s = subject_folded
        for snd, pat in self.ignore:
            if snd.matches(sender_folded):
                s = pat.blank(s)
        hits = [r for r in self.rows if r[2].matches(sender_folded) and r[3].matches(s)]
        if not hits:
            return None, (), "", False
        doubt = hits[0][0] == "recovery" and RE_DOUBT.search(self.problems.blank(s))
        for cls, groups, _, _, key in hits:
            if not (doubt and cls == "recovery"):
                return cls, groups, key, cls == "recovery" and any(h[0] in ("alert", "expiry", "quota") for h in hits)
        group = hits[0][1][0]
        return "expiry" if group == "expiry" else "alert", (group,), "", True

    def _item(self, subject_folded, group, drop=frozenset()):
        """What the message is about: the strict key without the phrases that only tell the state.

        Whole phrases go, never single words of them, so the 'not' of 'not successful' stays and the
        text differs from the item it seems to be about.
        """
        s = RE_PREFIX.sub("", subject_folded)
        if group in self.phrases:
            s = self.phrases[group].blank(s)
        return " ".join(w for w in subject_key(s, True).split() if w != "#" and w not in AUXILIARY and w not in drop)


AUXILIARY = frozenset("is are has have been was were".split())
STATE = frozenset("in on at of the your full warning critical alert notice reminder used usage free available percent reached exceeded over "
                  "tarihinde uyari kritik hatirlatma yuzde kullanildi dolu asildi doldu".split())
# Only a notice may lose these: "renewed in 5 days" is a plan, not a renewal.
FILLER = STATE | frozenset("will be to within next day days hour hours left remaining today tomorrow by "
                           "gun saat icinde sonra kaldi bugun yarin".split())


# ---------- analysis ----------

def zone_of(name):
    if name is None or name.upper() in ("UTC", "Z"):
        return UTC
    m = re.fullmatch(r"([+-])([0-9]{2}):?([0-9]{2})", name)
    if m and int(m[2]) < 24 and int(m[3]) < 60:
        off = timedelta(hours=int(m[2]), minutes=int(m[3]))
        return timezone(off if m[1] == "+" else -off)
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        raise InputError(f"unknown time zone {name!r}. Use a name such as Europe/Istanbul. Python on Windows may need "
                         "'pip install tzdata' for names; a fixed offset such as +03:00 always works.")


def analyse(messages, expected, rules, as_of, days, soon_days, zone, tz_given, date_order, notes):
    """All results as one dictionary. Pure: no clock, no files."""
    skipped, examples = Counter(), {}
    used, seen, read = [], set(), 0
    naive_n = received_n = 0

    def skip(why, m):
        skipped[why] += 1
        examples.setdefault(why, m.where)
    for m in messages:
        read += 1
        if m.problem:
            skip("unreadable: " + m.problem, m)
            continue
        if m.when is None and m.naive is not None:
            if not tz_given:
                raise InputError(f"{m.where}: the date has no time zone. Pass --tz with the zone these times are written in.")
            naive_n += 1
            try:
                m.when = m.naive.replace(tzinfo=zone).astimezone(UTC)
            except OverflowError:
                m.when = None
        if m.when is None:
            skip("unreadable: no usable date", m)
            continue
        key = (m.mid or None, m.when, m.sender_text, m.subject, None if m.mid else (m.size, m.text))
        if key in seen:
            skip("duplicate", m)
            continue
        seen.add(key)
        if m.when > as_of:
            skip("later than the check time", m)
            continue
        received_n += m.note == "received"
        m.sender, m.folded = address(m.sender_text), fold(m.subject)
        used.append(m)
    used.sort(key=lambda m: m.when)
    if naive_n:
        notes.append(f"Dates without a time zone, read as {zone} as given with --tz: {naive_n}.")
    if received_n:
        notes.append(f"Broken Date headers, where the time of the last mail server was used: {received_n}.")
    if not tz_given:
        notes.append("No --tz given: schedules and times are in UTC.")

    begin = max(as_of - timedelta(days=days), used[0].when) if used else as_of
    unproven = []
    if not read:
        unproven.append("the input holds no messages")
    bad = sum(n for why, n in skipped.items() if why.startswith("unreadable"))
    if bad:
        unproven.append(f"{bad} messages could not be read")
    if used and as_of - used[-1].when > STALE:
        unproven.append(f"the newest message is {(as_of - used[-1].when).total_seconds() / 3600:.0f} hours older than the check time; the export may be old")
    def start(e):
        return max(min(begin, as_of - MONTHLY - e.grace), used[0].when) if used and e.schedule == "monthly" else begin
    first = min([begin] + [start(e) for e in expected or []])
    marks = [first] + [m.when for m in used if m.when > first]
    hole = max(((b - a, a, b) for a, b in zip(marks, marks[1:])), default=None)
    if hole and hole[0] > SILENCE:
        unproven.append(f"no message at all from {local_time(hole[1], zone)} to {local_time(hole[2], zone)}; the export may not cover it")
    if read and not used:
        unproven.append("no usable message in the input")

    # 1. Expected reports
    arrivals = defaultdict(list)
    matched = set()
    replies = 0
    for n, m in enumerate(used):
        sf = fold(m.sender_text)
        reply = RE_NOT_A_REPORT.match(m.folded)
        for i, e in enumerate(expected or []):
            if e.sender.matches(sf) and e.subject.matches(m.folded):
                if reply and not RE_NOT_A_REPORT.match(fold(e.subject.text)):
                    replies += m.when >= begin
                    continue
                arrivals[i].append(m)
                matched.add(n)
    reports = [judge(e, arrivals[i], start(e), as_of, zone) for i, e in enumerate(expected or [])]
    if replies:
        notes.append(f"Replies, forwards and automatic answers, not counted as arrivals: {replies}.")
    if expected is None:
        unproven.append("no --expected list was given, so missing reports were not checked")
    for r in reports:
        if r["status"] == "NOT PROVEN":
            unproven.append(f"{r['e'].name}: the input period is too short for a {r['e'].schedule} schedule")
        if r["size_unknown"]:
            unproven.append(f"{r['e'].name}: a minimum size is set but the input does not give it")

    # 2 and 3. Classification
    alerts, recov = {}, defaultdict(list)
    expiries, quotas = {}, defaultdict(list)
    loose, classes, unclear, unsure = {}, Counter(), {}, []
    alert_total = 0
    for n, m in enumerate(used):
        cls, groups, key_until, doubt = rules.classify(fold(m.sender_text), m.folded)
        inside = m.when >= begin
        forwarded = bool(RE_FORWARD.match(m.folded))
        if cls is None:
            if n in matched and inside and RE_DOUBT.search(m.folded):
                unclear[(m.sender, m.folded)] = (m, "an expected report with negated wording")
            if n not in matched and inside:
                classes["unclassified"] += 1
                g = loose.setdefault((m.sender, subject_key(m.folded)), {"count": 0, "first": m, "last": m})
                g["count"], g["last"] = g["count"] + 1, m
            continue
        if inside:
            classes[cls] += 1
        if cls == "recovery":
            ids = []
            for g in groups if not forwarded else ():       # when the original was sent is not known
                item = rules.item(m.folded, g, STATE if g in ("expiry", "quota") else frozenset())
                if item:
                    ids.append((m.sender, g, item))
                    recov[ids[-1]].append(m.when)
            if doubt and inside:
                unsure.append((m, ids))
        elif cls == "alert" and inside:
            alert_total += 1
            g = groups[0] if groups else ""
            head = m.subject.rpartition(key_until)[0] if key_until else ""
            a = alerts.setdefault((m.sender, g, bool(head), head or subject_key(m.folded)),
                                  {"count": 0, "first": m, "items": {}, "group": g, "cut": bool(head)})
            a["count"], a["last"] = a["count"] + 1, m
            a["items"][rules.item(RE_DOUBT.sub(" ", rules.problems.blank(m.folded)) if doubt else m.folded, g)] = m.when
        elif cls == "expiry":
            local = m.when.astimezone(zone)
            d, note, why = stated_expiry(m.folded, local, date_order, forwarded)
            if d is None and why is None and m.text:
                for sentence in re.split(r"[.!?] |\s{2,}", fold(m.text)):
                    if rules.classify(fold(m.sender_text), sentence)[0] == "expiry":
                        d, note, why = stated_expiry(sentence, local, date_order, forwarded)
                        if d or why:
                            break
            if d is None and why is None and re.search(r"\bexpired\b|\bdoldu\b|\bsona erdi\b", m.folded):
                d, note = local.date(), "reported as expired"
            stripped = RE_REL.sub(" ", find_dates(m.folded, date_order)[2])
            item = (m.sender, groups[0], rules.item(stripped, groups[0], FILLER))
            if d is None:
                why = why or ("negated wording" if doubt else None)
                if inside and (why or n not in matched):    # an expected report may just carry the word
                    unclear[(m.sender, m.folded)] = (m, why or "no date in the text")
            elif inside or d >= as_of.astimezone(zone).date():
                # Another date is another item or a renewal nobody confirmed: both stay. One day off is rounding.
                same = ["expired"] if note == "reported as expired" else [d, d - DAY, d + DAY]
                for x in same:
                    expiries.pop((item, x), None)
                expiries[(item, same[0])] = {"m": m, "date": d, "note": note}
        elif cls == "quota" and inside:
            v, why = stated_percent(m.folded)
            if v is None and why is None and m.text:
                v, why = stated_percent(fold(m.text)[:400])
            key = ((m.sender, groups[0], rules.item(RE_PCT.sub(" ", m.folded), groups[0], FILLER)), names(fold(m.text or "")[:400]))
            if v is None:
                if why or n not in matched:
                    unclear[(m.sender, m.folded)] = (m, why or "no percentage in the text")
            else:
                quotas[key].append((m.when, v, m))

    problems = []
    for (sender, g, *_), a in alerts.items():
        closed = {}
        for item, last in a["items"].items():
            times = recov.get((sender, g, item), []) if item else []
            k = bisect_right(times, last)       # same minute: the order is not known, so not closed
            if k < len(times):
                closed[item] = times[k]
        if g not in rules.has_recovery:
            state, text = "unknown", "recovery not known (no recovery rule)"
        elif len(closed) == len(a["items"]):
            state, text = "closed", f"recovery message {local_time(max(closed.values()), zone)}"
        elif closed:
            state, text = "open", f"recovery message for {len(closed)} of {len(a['items'])} items only"
        else:
            state, text = "open", "no recovery message seen"
        if state != "closed" and len(a["items"]) > 1 and not a["cut"]:      # one line, several items: name them
            words = [set(i.split()) for i in a["items"]]
            left = sorted(set().union(*(i.split() for i in a["items"] if i not in closed)) - set.intersection(*words))
            if left:
                text += "; open for: " + ", ".join(left[:4]) + (f" and {len(left) - 4} more" if len(left) > 4 else "")
        a.update(sender=sender, state=state, text=text, recent=as_of - a["last"].when <= RECENT)
        problems.append(a)
    problems.sort(key=lambda a: (-a["count"], a["last"].subject))

    def renewed(item, when, many):
        """Recovery times after 'when'. With several open entries for one item text, it is not known which one ended."""
        return [] if many[item] > 1 else [t for t in recov.get(item, []) if t > when]
    today = as_of.astimezone(zone).date()
    running = []
    many = Counter(item for item, k in expiries if k != "expired")
    for (item, _), x in expiries.items():
        sender = item[0]
        done = renewed(item, x["m"].when, many)
        left = (x["date"] - today).days
        level = "closed" if done else "act" if left <= ACT_DAYS else "soon" if left <= soon_days else "later"
        if level == "closed":
            detail = f"renewal message {local_time(done[0], zone)}"
        elif x["note"] == "reported as expired":
            detail = f"reported as expired on {x['date']}, no renewal message seen"
        elif left < 0:
            detail = f"date passed {-left} days ago ({x['date']}), no renewal message seen"
        else:
            detail = f"runs out {x['date']}, {left} days left" + (f" ({x['note']})" if x["note"] else "")
        running.append({"kind": "expiry", "sender": sender, "m": x["m"], "first": x["m"], "level": level, "order": left,
                        "detail": detail, "due": str(x["date"]), "count": 1})
    many = Counter(item for item, _ in quotas)
    for (item, _), pts in quotas.items():
        sender = item[0]
        when, v, m = pts[-1]
        done = renewed(item, when, many)
        level = "closed" if done else "act" if v >= QUOTA_ACT else "soon" if v >= QUOTA_SOON else "later"
        detail, due = f"{v:g} percent used", ""
        if done:
            detail += f", recovery message {local_time(done[0], zone)}"
        elif v < 100:
            est, why = estimate_full(pts)
            if est:
                due = str(est.astimezone(zone).date())
                n = why
                detail += f", estimate: 100 percent about {due} (from {n} points)" + (
                    ", that date has passed" if est < as_of else "")
            else:
                detail += f", no estimate: {why}"
        running.append({"kind": "quota", "sender": sender, "m": m, "first": pts[0][2], "level": level, "order": 100 - v,
                        "detail": detail, "due": due, "count": len(pts)})
    running.sort(key=lambda x: (x["order"], x["m"].subject))
    # A recovery that also names a problem and closed nothing may be bad news.
    ended = {(sender, g, i) for (sender, g, *_), a in alerts.items() for i in a["items"]} | {i for i, _ in [*expiries, *quotas]}
    for m, ids in unsure:
        if not ended & set(ids):
            unclear[(m.sender, m.folded)] = (m, "names a problem and a recovery, and closes nothing seen here")
    unclear = list(unclear.values())
    if unclear:
        unproven.append(f"notices without a clear value or wording: {len(unclear)}")
    quiet = [a for a in problems if a["state"] != "closed" and not a["recent"]]
    if quiet:
        unproven.append(f"alert groups quiet for 3 days, but no recovery message: {len(quiet)}")

    def gap_recent(r):
        return any(as_of - dl <= RECENT for _, dl in r["missed"])
    action = (any(r["status"] in ("NEVER SEEN", "STOPPED", "MISSED") or r["small"] or (r["status"] == "GAP" and gap_recent(r))
                  for r in reports)
              or any(a["state"] != "closed" and a["recent"] for a in problems)
              or any(x["level"] in ("act", "soon") for x in running))
    return {"read": read, "used": len(used), "skipped": skipped, "examples": examples, "classes": classes, "begin": begin,
            "as_of": as_of, "zone": zone, "newest": used[-1].when if used else None, "reports": reports,
            "problems": problems, "alert_total": alert_total, "running": running, "unclear": unclear, "loose": loose,
            "unproven": unproven, "notes": notes, "expected_given": expected is not None, "soon_days": soon_days,
            "code": 1 if action else 2 if unproven else 0}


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

def local_time(t, zone):
    return t.astimezone(zone).strftime("%Y-%m-%d %H:%M")


def who(sender):
    """Sender without a full address, so pasted output holds no mailbox."""
    a, _, dom = sender.partition("@")
    return clean(f"{a} ({dom})" if dom else a, 60)


def report_lines(r, zone):
    e = r["e"]
    parts = [f"last arrival {local_time(r['last'].when, zone) if r['last'] else 'none'}"]
    if r["judged"]:
        parts.append(f"arrived {r['judged'] - len(r['missed'])} of {r['judged']}")
    if r["missed"]:
        days = [str(d) for d, _ in r["missed"]]
        parts.append(f"missed {len(days)}: " + (", ".join(days) if len(days) <= 4
                     else ", ".join(days[:2]) + " ... " + days[-1]))
    elif r["status"] == "NOT PROVEN":
        parts.append(f"input period too short for a {e.schedule} schedule")
    if r["late"]:
        parts.append(f"late {r['late']}")
    parts.append("owner " + (e.owner or "NOT SET"))
    return f"{e.name} ({e.schedule})", "; ".join(parts)


def sections(R):
    """The blocks in reading order: title, [(status, item, detail)], note if empty."""
    z = R["zone"]
    missing = []
    rank = {"NEVER SEEN": 0, "STOPPED": 1, "MISSED": 2, "NOT PROVEN": 3, "GAP": 4}
    for r in sorted((r for r in R["reports"] if r["status"] in rank), key=lambda r: rank[r["status"]]):
        missing.append((r["status"],) + report_lines(r, z))
    ok = [r for r in R["reports"] if r["status"] == "OK"]
    if not R["expected_given"]:
        none = "not checked: no --expected list"
    else:
        none = f"nothing missing, {len(ok)} of {len(R['reports'])} report series complete"
    act = []
    for x in R["running"]:
        if x["level"] == "act":
            act.append(("EXPIRY" if x["kind"] == "expiry" else "QUOTA", x["m"].subject, x["detail"]))
    for r in R["reports"]:
        if r["small"]:
            act.append(("SMALL", r["e"].name, f"arrival {local_time(r['small_at'], z)}: {r['small']}; owner {r['e'].owner or 'NOT SET'}"))

    def alert(a):
        first, last = local_time(a["first"].when, z), local_time(a["last"].when, z)
        span = first if a["count"] == 1 else f"{first} to {last}"
        return (f"{a['count']}x", a["last"].subject, f"{span}; {a['text']}; from {who(a['sender'])}")
    act += [alert(a) for a in R["problems"] if a["state"] != "closed" and a["recent"]]
    soon = [("EXPIRY" if x["kind"] == "expiry" else "QUOTA", x["m"].subject, x["detail"])
            for x in R["running"] if x["level"] == "soon"]
    soon += [("UNCLEAR", m.subject, f"{why}; mailed {local_time(m.when, z)}") for m, why in R["unclear"]]
    quiet = [alert(a) for a in R["problems"] if a["state"] != "closed" and not a["recent"]]
    noise = [alert(a) for a in R["problems"] if a["state"] == "closed"]
    return [("MISSING", missing, none), ("ACT TODAY", act, "nothing"),
            (f"RUNS OUT SOON ({R['soon_days']} days)", soon, "nothing stated in the messages"),
            ("STILL OPEN, QUIET (no message for 3 days, no recovery seen)", quiet, "nothing"),
            ("REPEATED NOISE (recovery mailed)", noise, "nothing")]


CODES = {0: "NOTHING NEEDS ATTENTION", 1: "ACTION NEEDED", 2: "NOT PROVEN"}


def counts_line(R):
    sk = sum(R["skipped"].values())
    why = "" if not sk else " (" + ", ".join(f"{n} {w}" for w, n in sorted(R["skipped"].items())) + ")"
    return f"Messages: {R['read']} read, {R['used']} used, {sk} skipped{why}, {R['classes']['unclassified']} unclassified (not judged)"


def arrived_line(R):
    due, lost = sum(r["judged"] for r in R["reports"]), sum(len(r["missed"]) for r in R["reports"])
    return f"Expected reports: {due - lost} of {due} arrived, {lost} missed"


def period_line(R):
    z = R["zone"]
    return (f"Period {local_time(R['begin'], z)} to {local_time(R['as_of'], z)} ({z}), newest message "
            + (local_time(R["newest"], z) if R["newest"] else "none"))


def shorten(s, n):
    return s if len(s) <= n else s[:n - 3] + "..."


def as_text(R, limit=6):
    out = [f"DAILY CHECK: {CODES[R['code']]}", period_line(R), counts_line(R)]
    if R["reports"]:
        out.append(arrived_line(R))
    if R["alert_total"]:
        out.append(f"Alerts: {R['alert_total']} messages in {len(R['problems'])} groups")
    for title, rows, none in sections(R):
        out += ["", title]
        if not rows:
            out.append("  " + none)
        shown = rows if title == "MISSING" else rows[:limit]
        for status, item, detail in shown:
            out += [f"  {status:<10} {shorten(item, 88)}", f"  {'':<10} {detail}"]
        if len(rows) > len(shown):
            out.append(f"  and {len(rows) - len(shown)} more: use --markdown or --csv for all")
    if R["unproven"]:
        out += ["", "NOT PROVEN"] + ["  " + u for u in R["unproven"]]
    if R["notes"]:
        out += ["", "NOTES"] + ["  " + n for n in R["notes"]]
    return "\n".join(out)


def md(s):
    return re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", s).replace("@", " at ")


def as_markdown(R):
    out = [f"# Daily check: {CODES[R['code']].lower()}", "", md(period_line(R)) + "  ", md(counts_line(R)) + "  ",
           md(arrived_line(R)) if R["reports"] else "", "",
           "Internal: holds message subjects.", ""]
    for title, rows, none in sections(R):
        out += [f"## {title.capitalize()}", ""]
        if rows:
            out += ["| Status | Item | Detail |", "|---|---|---|"] + ["| " + " | ".join(md(c) for c in r) + " |" for r in rows]
        else:
            out.append(md(none))
        out.append("")
    if R["loose"]:
        top = sorted(R["loose"].items(), key=lambda kv: -kv[1]["count"])
        out += ["## Unclassified", "", "| Count | From | Latest subject |", "|---|---|---|"]
        out += [f"| {g['count']} | {md(who(k[0]))} | {md(g['last'].subject)} |" for k, g in top[:50]]
        if len(top) > 50:
            out.append(f"\n{len(top) - 50} more groups are in the CSV.")
        out.append("")
    for title, rows in (("Not proven", R["unproven"]), ("Notes", R["notes"])):
        if rows:
            out += [f"## {title}", ""] + ["- " + md(r) for r in rows] + [""]
    return "\n".join(out)


def cell(v):
    """Excel and others run a cell that starts like a formula: put a quote in front."""
    s = str(v)
    return "'" + s if s.lstrip()[:1] in tuple("=+-@") and s.strip() else s


def write_csv(R, path):
    z = R["zone"]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["section", "status", "item", "owner", "sender", "count", "first", "last", "due", "detail"])

        def put(*r):
            w.writerow([cell(c) for c in r])
        for r in R["reports"]:
            last = local_time(r["last"].when, z) if r["last"] else ""
            detail = report_lines(r, z)[1] + (f"; too small in the period: {r['small_count']}" if r["small_count"] else "")
            put("expected", r["status"], r["e"].name, r["e"].owner, r["last"].sender if r["last"] else "", r["count"], "", last,
                " ".join(str(d) for d, _ in r["missed"]), detail)
            if r["small"]:
                put("expected", "SMALL", r["e"].name, r["e"].owner, r["last"].sender, 1, "", local_time(r["small_at"], z), "", r["small"])
        for a in R["problems"]:
            put("alert", a["state"], a["last"].subject, "", a["sender"], a["count"], local_time(a["first"].when, z),
                local_time(a["last"].when, z), "", a["text"])
        for x in R["running"]:
            put(x["kind"], x["level"], x["m"].subject, "", x["sender"], x["count"], local_time(x["first"].when, z),
                local_time(x["m"].when, z), x["due"], x["detail"])
        for m, why in R["unclear"]:
            put("unclear", "unclear", m.subject, "", m.sender, 1, local_time(m.when, z), local_time(m.when, z), "", why)
        for (sender, _), g in sorted(R["loose"].items(), key=lambda kv: -kv[1]["count"]):
            put("unclassified", "", g["last"].subject, "", sender, g["count"], local_time(g["first"].when, z),
                local_time(g["last"].when, z), "", "")
        for why, n in sorted(R["skipped"].items()):
            put("skipped", "", why, "", "", n, "", "", "", "first: " + str(R["examples"][why]))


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
        zone = zone_of(args.tz)
        notes = []
        if args.as_of:
            as_of = iso_date(args.as_of)
            if as_of is None or len(args.as_of.strip()) < 13:
                raise InputError("--as-of needs a date and a time, for example 2026-03-10T08:00")
            as_of = (as_of if as_of.tzinfo else as_of.replace(tzinfo=zone)).astimezone(UTC)
        else:
            as_of = datetime.now(UTC)
        rules_path = Path(args.rules) if args.rules else Path(__file__).resolve().parent.parent / "rules.csv"
        inputs = [Path(x).resolve() for x in (args.input, args.expected, rules_path) if x]
        outputs = [Path(x).resolve() for x in (args.markdown, args.csv) if x]
        if set(inputs) & set(outputs) or len(set(outputs)) != len(outputs):
            raise InputError("an output file has the same path as an input or the other output")
        rules = Rules(rules_path)
        expected = read_expected(args.expected, None) if args.expected else None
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
