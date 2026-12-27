"""Reads mail for daily_check.py: an mbox file, a folder of .eml files, or a CSV export. Offline, read only.

Mail is untrusted input: a damaged message is counted, never guessed, and never stops the run.
"""
import csv
import html
import io
import re
import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from email import message_from_bytes
from email.header import decode_header, make_header
from email.utils import getaddresses, parsedate_tz
from functools import lru_cache
from pathlib import Path

UTC = timezone.utc
MAX_HEADER, MAX_SUBJECT, MAX_TEXT = 4000, 500, 20_000


class InputError(Exception):
    pass


@lru_cache(maxsize=200_000)
def fold(s):
    """Case and accent insensitive form. Dotted and dotless i become i, so BAŞARISIZ = basarisiz."""
    s = s.replace("\u0131", "i").replace("\u0130", "i")
    s = unicodedata.normalize("NFKD", s).casefold()
    return "".join(c for c in s if not unicodedata.combining(c))


def clean(s, limit=MAX_SUBJECT):
    """One line, no control, direction or private-use characters: mail subjects are untrusted text."""
    s = "".join(" " if c in "\r\n\t" else c for c in s[:limit * 4]
                if c in "\r\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co"))
    return " ".join(s.split())[:limit]


# ---------- dates in text ----------

MONTHS = {name: n for n, group in enumerate([
    "january jan ocak", "february feb subat", "march mar mart", "april apr nisan", "may mayis", "june jun haziran",
    "july jul temmuz", "august aug agustos", "september sep sept eylul", "october oct ekim", "november nov kasim",
    "december dec aralik"], 1) for name in group.split()}
_MON = "(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + ")"
RE_YMD = re.compile(r"(?<![0-9])(20[0-9]{2})([-/.])([0-9]{1,2})\2([0-9]{1,2})(?![0-9])")
RE_NUM = re.compile(r"(?<![0-9])(?<![0-9]\.)([0-9]{1,2})([-/.])([0-9]{1,2})\2(20[0-9]{2}|[0-9]{2})(?!\.?[0-9])")
RE_DMON = re.compile(r"(?<![0-9])([0-9]{1,2})(?:st|nd|rd|th)?[ .-]{1,3}" + _MON + r"\b(?:[ ,.-]{1,3}(20[0-9]{2})(?![0-9]))?")
RE_MOND = re.compile(r"\b" + _MON + r"[ .]{1,3}([0-9]{1,2})(?:st|nd|rd|th)?(?![0-9])(?:[ ,]{1,3}(20[0-9]{2})(?![0-9]))?")
RE_REL = re.compile(r"\b(?:(?:in|(within))(?: the next)? ([0-9]{1,4}) (day|hour)s?\b|([0-9]{1,4}) (day|hour)s? (?:left|remaining)\b"
                    r"|([0-9]{1,4}) (gun|saat) (?:(icinde)|sonra|kaldi)\b|(today|bugun)\b|(tomorrow|yarin)\b)")
RE_TIME = re.compile(r"(?<![0-9])[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?:\.[0-9]+)?(?![0-9])")
MARK = "\ue000-\uf8ff"          # private-use characters: one stands for each date found, its number is the index


def safe_date(y, m, d):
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
        got = safe_date(y, b, a)
    elif order == "mdy" or (order is None and b > 12) or a == b:
        got = safe_date(y, a, b)
    else:
        return None, "day/month order is ambiguous"
    return got, None if got else "not a valid date"


def mark_dates(text, order, sent=None):
    """Put a mark in place of every date in folded text. Returns (text, [(date, problem, relative, note)]).
    With 'sent' (local time), 'in 5 days' and 'tomorrow' are dates too."""
    found = []

    def put(d, problem=None, relative=False, note=""):
        found.append((d, None if d else problem or "not a valid date", relative, note))
        return f" {chr(0xE000 + len(found) - 1)} "

    def named(day, mon, year):
        return put(safe_date(year, MONTHS[mon], day)) if year else put(None, "date without a year")

    def relative(m):
        n = int(m[2] or m[4] or m[6] or (1 if m[10] else 0))
        unit = "hours" if (m[3] or m[5] or m[7]) in ("hour", "saat") else "days"
        return put((sent + timedelta(**{unit: n})).date(), None, True, "at the latest" if m[1] or m[8] else "")

    text = RE_YMD.sub(lambda m: put(safe_date(m[1], m[3], m[4])), text)
    text = RE_NUM.sub(lambda m: put(*numeric_date(m[1], m[3], m[4], order)), text)
    text = RE_DMON.sub(lambda m: named(m[1], m[2], m[3]), text)
    text = RE_MOND.sub(lambda m: named(m[2], m[1], m[3]), text)
    return " ".join((RE_REL.sub(relative, text) if sent else text).split()), found


def zone_of(name):
    if name is None or name.upper() in ("UTC", "Z"):
        return UTC
    m = re.fullmatch(r"([+-])([01][0-9]|2[0-3]):?([0-5][0-9])", name)
    if m:
        return timezone(timedelta(hours=int(m[1] + m[2]), minutes=int(m[1] + m[3])))
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        raise InputError(f"unknown time zone {name!r}. Use a name such as Europe/Istanbul. Python on Windows may need "
                         "'pip install tzdata' for names; a fixed offset such as +03:00 always works.")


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
    try:
        return str(make_header(decode_header(raw))) if "=?" in raw else raw
    except Exception:       # damaged or unknown encoding: keep the raw text, do not lose the message
        return raw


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
    for part in (">" + s).split("<"):
        tag, sep, rest = part.partition(">")
        name = tag[:8].lower()
        if name.startswith(("style", "script", "/style", "/script")):
            skip = name[0] != "/"
        if sep and not skip:
            out.append(rest)
    return html.unescape(" ".join(out))


def parse_eml(data, where):
    if not data.strip():
        return Msg(problem="empty file", where=where)
    try:
        m = message_from_bytes(data)
        head = {}
        for k, v in m.raw_items():
            head.setdefault(k.lower(), v)       # the first Received line is the last server
        if not ({"from", "subject", "date"} & set(head)):
            return Msg(problem="no mail headers", where=where)
        att, texts = 0, {}
        for part in m.walk():
            if part.is_multipart():
                continue
            body, kind = part.get_payload(decode=True) or b"", part.get_content_type()
            if part.get_content_disposition() == "attachment" or part.get_filename():
                att += len(body)
            elif kind in ("text/plain", "text/html") and kind not in texts:
                try:
                    texts[kind] = body[:MAX_TEXT * 8].decode(part.get_content_charset() or "utf-8", "replace")
                except LookupError:
                    texts[kind] = body[:MAX_TEXT * 8].decode("utf-8", "replace")
    except Exception as e:      # one damaged message must not stop the morning check; it is counted
        return Msg(problem=f"cannot be parsed ({type(e).__name__})", where=where)
    when, naive = header_date(head.get("date"))
    note = None
    if when is None and naive is None and "received" in head:
        when, naive = header_date(head["received"].rpartition(";")[2])
        note = "received"
    return Msg(when=when, naive=naive, sender_text=clean(header_text(head.get("from", ""))), size=len(data), att=att,
               subject=clean(header_text(head.get("subject", ""))), mid=(head.get("message-id") or "").strip()[:300],
               text=clean(texts.get("text/plain") or strip_html(texts.get("text/html", "")), MAX_TEXT), note=note, where=where)


RE_FROM_LINE = re.compile(rb"^From \S{1,300} .{0,60}[0-9]{1,2}:[0-9]{2}.{0,30}[0-9]{4}")


def read_mbox(path):
    with open(path, "rb") as f:
        buf, n, blank = None, 0, True
        for line in f:
            if blank and RE_FROM_LINE.match(line):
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
    for p in sorted(x for x in path.rglob("*") if x.is_file()):
        if p.suffix.lower() == ".eml":
            try:
                yield parse_eml(p.read_bytes(), p.name)
            except OSError as e:
                yield Msg(problem=f"cannot be opened ({type(e).__name__})", where=p.name)
        elif p.suffix.lower() == ".msg":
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
    """(header cells, rows, delimiter)"""
    data = Path(path).read_bytes()
    if encoding is None:
        encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        text = data.decode(encoding).replace("\x00", "")
    except LookupError:
        raise InputError(f"unknown encoding: {encoding}")
    except UnicodeError:
        raise InputError(f"{path}: not readable as {encoding}. Save as CSV UTF-8 or pass --encoding (cp1254 for Turkish Windows).")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    if not first:
        raise InputError(f"{path}: empty file, no header row")
    delim = max(",;\t", key=first.count)
    csv.field_size_limit(50_000_000)
    try:
        rows = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delim) if any(c.strip() for c in r)]
    except csv.Error as e:
        raise InputError(f"{path}: {e}")
    return [c.strip() for c in rows[0]], rows[1:], delim


RE_CSVDATE = re.compile(r"\s*([0-9]{1,2})([./-])([0-9]{1,2})\2([0-9]{4}|[0-9]{2})[ ,T]*"
                        r"(?:([0-9]{1,2})[:.]([0-9]{2})(?:[:.]([0-9]{2}))?)?\s*(am|pm|oo|os)?\s*$")


def iso_date(s):
    s = re.sub(r"[zZ]$", "+00:00", s.strip())
    s = re.sub(r"(\.[0-9]{6})[0-9]+", r"\1", s)
    if ":" in s:
        s = re.sub(r"\s*([+-][0-9]{2}):?([0-9]{2})$", r"\1:\2", s)
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def csv_order(values, order, notes):
    """Day/month order of the date column: given, or proven by a value above 12, or refused."""
    pairs = [(int(m[1]), int(m[3])) for m in (RE_CSVDATE.match(fold(v)) for v in values) if m]
    first, second = any(a > 12 for a, _ in pairs), any(b > 12 for _, b in pairs)
    if order or not pairs:
        return order
    if first and second:
        raise InputError("the date column mixes day/month and month/day. Export ISO dates (2026-03-09 06:12).")
    if first or second:
        notes.append(f"Dates in the CSV read as {'day/month' if first else 'month/day'}: a value above 12 proves it.")
        return "dmy" if first else "mdy"
    if any(a != b for a, b in pairs):
        raise InputError("day/month order in the date column cannot be proven. Pass --date-order dmy or mdy.")
    return "dmy"


def csv_date(raw, order):
    """(aware datetime or None, naive datetime or None) from a cell."""
    got, m = iso_date(raw), RE_CSVDATE.match(fold(raw))
    try:
        if got:
            return (got.astimezone(UTC), None) if got.tzinfo else (None, got)
        if not m:
            return header_date(raw)
        day, hour = numeric_date(m[1], m[3], m[4], order)[0], int(m[5] or 0)
        if m[8]:
            hour = hour % 12 + (12 if m[8] in ("pm", "os") else 0)
        return None, datetime.combine(day, time(hour, int(m[6] or 0), int(m[7] or 0))) if day else None
    except (ValueError, OverflowError):
        return None, None


def read_csv_messages(path, args, notes):
    head, rows, _ = open_csv(path, args.encoding)
    folded = [" ".join(fold(h).split()) for h in head]
    cols = {}
    for key, aliases in ALIASES.items():
        hits = [folded.index(n) for n in aliases if n in folded]
        cols[key] = hits if key == "from" else hits[:1]
    for item in args.map:
        key, sep, name = item.partition("=")
        key, name = key.strip().lower(), fold(name).strip()
        if not sep or key not in ALIASES:
            raise InputError(f"--map {item}: use one of {', '.join(ALIASES)} = column name")
        if name not in folded:
            raise InputError(f"--map {item}: no such column. Columns: {', '.join(head)}")
        cols[key] = [folded.index(name)]
    lost = [k for k in ("date", "from", "subject") if not cols[k]]
    if lost:
        raise InputError(f"{path}: no column found for {', '.join(lost)}. Columns: {', '.join(head)}. Use --map date=NAME.")
    if not cols["size"]:
        notes.append("The CSV has no size column: sizes were not checked.")

    def cell(r, key):
        return " ".join(r[i] for i in cols[key] if i < len(r)).strip()
    order = csv_order([cell(r, "date") for r in rows], args.date_order, notes)
    for n, r in enumerate(rows, 2):
        when, naive = csv_date(cell(r, "date"), order)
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
    for _, a in getaddresses([text[:500]]):
        if "@" in a:
            return a.strip().lower()
    m = re.search(r"[^\s<>\"',;]{1,64}@[^\s<>\"',;]{1,255}", text)
    return m[0].lower() if m else fold(text)
