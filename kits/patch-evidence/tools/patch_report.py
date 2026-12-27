#!/usr/bin/env python3
"""Merge patch evidence from many hosts into one report.

Answers: which servers are behind, which wait for a restart, and which sent no
report at all? Standard library only (Python 3.10+).

    python patch_report.py evidence/ --servers servers.csv --policy policy.csv \\
        --previous patch-report-2026-11-27.csv --out-dir reports

Writes patch-report-DATE.md, .html and .csv. The compliance percentage is
"proven compliant" divided by "expected": a host that is missing, old or not
readable never raises it.

Exit codes: 0 compliant, 1 not compliant (also a host that is not on the list),
2 could not check or missing reports, 3 input or usage error. If both 1 and 2
apply, the code is 1.
"""
import argparse
import csv
import html
import io
import re
import sys
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

OK, BEHIND, RESTART, UNKNOWN = "compliant", "behind", "restart needed", "could not check"
MISSING, OLD, EXCEPTION = "NO REPORT RECEIVED", "old report", "exception"
STATUSES = (BEHIND, RESTART, UNKNOWN, MISSING, OLD, EXCEPTION, OK)
FAILED = (BEHIND, RESTART)
UNPROVEN = (UNKNOWN, MISSING, OLD)
MEANING = {
    BEHIND: "An update is missing, support has ended, or an exception has expired",
    RESTART: "Updates are installed but not active until the named services or the machine restart",
    UNKNOWN: "A report arrived, but a needed value could not be read",
    MISSING: "Expected, but nothing arrived",
    OLD: "The last report is too old to count",
    EXCEPTION: "Not compliant, accepted until a date",
    OK: "Proven by a current report",
}
SHAPE = {BEHIND: "\u25b2", RESTART: "\u25a0", UNKNOWN: "\u25c6", MISSING: "\u25cb",
         OLD: "\u25d4", EXCEPTION: "\u25a1", OK: "\u25cf"}
INPUT_ERROR = 3
EVIDENCE_COLUMNS = ("host", "collected_utc", "check", "result", "value", "detail")
NAME_COLUMNS = ("name", "computername", "hostname", "dnshostname", "vm", "server", "host")
NUMBER_SETTINGS = ("max_package_list_age_days", "max_days_pending_security",
                   "max_days_pending_restart", "max_report_age_days", "days_to_send_report")
RESULT_COLUMNS = ("report_date", "host", "expected", "status", "reason", "owner", "criticality", "system",
                  "collected_utc", "last_start", "last_update", "status_since", "open_since", "due",
                  "next_step", "exception_reason", "exception_expires")
OTHERS_COLUMN = "other_updates"     # "curl 2026-11-27, vim 2026-12-27": pending since; optional when read
# Limits that are on without a line in the policy; "off" switches them off.
DEFAULT_ON = {"max_days_since_last_change": "max_change", "max_days_pending_other": "max_other"}
# Programs that go down with the machine or a login session; restarting them alone is not safe.
NOT_ALONE = re.compile(r"systemd|init|process-1|dbus(-broker)?\.service|user@[0-9]+\.service")
RESTART_SIGNALS = {
    "windows": {"restart_component_servicing": "component servicing", "restart_windows_update": "Windows Update",
                "restart_computer_rename": "computer name change", "restart_domain_join": "domain join"},
    "linux": {"restart_kernel": "kernel", "restart_flag": "restart-required flag",
              "restart_old_libraries": "services on replaced files"},
}
LABEL = {"os_release": "OS release", "os_revision": "OS revision", "package_lists_updated": "age of the package lists",
         "security_list_date": "security package list", "pending_updates": "pending updates",
         "pending_security_updates": "pending security updates", "last_update": "last update",
         "last_start": "last start", "restart_file_rename": "pending file renames"}
for _signals in RESTART_SIGNALS.values():
    LABEL.update({k: f"restart signal: {v}" for k, v in _signals.items()})


class ReportError(Exception):
    """Bad input (shown to the user, not a crash)."""


@dataclass
class Server:
    name: str
    owner: str = ""
    criticality: str = ""
    exception_reason: str = ""
    exception_expires: date | None = None


@dataclass
class Policy:
    numbers: dict
    minimum: dict           # "windows 20348" -> (revision, effective date or None)
    support_ends: dict      # "debian 12" -> date
    old_libraries: bool = True
    max_change: int | None = 60     # Linux: days since the last package change
    max_other: int | None = 45      # Linux: days an update without a security label may stay pending


@dataclass
class Evidence:
    host: str
    collected: datetime
    checks: dict            # check -> (result, value, detail)
    source: str
    doubt: str = ""         # why this report may not speak for the host
    doubt_step: str = ""
    mixed: bool = False     # the reports belong to more than one machine
    rivals: list = field(default_factory=list)      # the reports that were not used


class BadFile(str):
    """Why a file cannot be used, with the hosts it seems to be about: [(name, time or None, read inside)]."""
    hosts = ()


@dataclass
class Row:
    server: Server
    status: str
    reasons: list
    unknown: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    evidence: Evidence | None = None
    since: date | None = None        # in this status since
    open_since: date | None = None   # not compliant since
    due: date | None = None
    due_from: date | None = None
    step: str = ""
    expired: bool = False
    expected: bool = True
    others: dict = field(default_factory=dict)      # update without a security label -> first seen
    ageless: int = 0        # compliant, but this many other updates are pending since an unknown day

    @property
    def reason(self):
        if self.ageless:
            return f"{others_pending(self.ageless)}, age unknown"
        # An exception accepts a known problem, not a check that was never read.
        return "; ".join(self.reasons + [f"also unknown: {x}" for x in self.unknown if self.status == EXCEPTION])

    @property
    def status_text(self):
        return f"{self.status}, {self.reason}" if self.ageless else self.status

    def value(self, check):
        result, value, _ = (self.evidence.checks if self.evidence else {}).get(check, ("", "", ""))
        return value if result == "read" else ""

    @property
    def system(self):
        name, rev = self.value("os_name") or self.value("os_release"), self.value("os_revision")
        return f"{name}, revision {rev}" if name and rev else name


# --- Reading the input ---

def decode(data, errors="strict"):
    """PowerShell 5.1 redirection writes UTF-16; everything else must be UTF-8."""
    return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors=errors)


def read_table(path, needed, what):
    try:
        text = decode(Path(path).read_bytes())
    except OSError as e:
        raise ReportError(f"{what}: {e.strerror}: {path}")
    except UnicodeDecodeError:
        raise ReportError(f"{what}: not UTF-8 text; in Excel, save it as 'CSV UTF-8': {path}")
    first = next((x for x in text.splitlines() if x.strip() and not x.startswith("#")), "")
    # Excel writes semicolons in many European language settings.
    delimiter = ";" if first.count(";") > first.count(",") else ","
    try:
        table = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delimiter, strict=True)]
    except csv.Error as e:
        raise ReportError(f"{what}: not a valid CSV file: {e}")
    table = [r for r in table if any(r) and not r[0].startswith("#")]
    head = [n.lower() for n in table[0]] if table else []
    missing = [c for c in needed if c not in head]
    if missing:
        raise ReportError(f"{what}: missing column: {', '.join(missing)}")
    rows = []
    for n, r in enumerate(table[1:], 1):
        if any(r[len(head):]):
            raise ReportError(f"{what}: row {n} has more cells than the header")
        rows.append(dict(zip(head, r + [""] * (len(head) - len(r)))))
    return rows


def parse_date(text, what):
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ReportError(f"{what}: write dates as YYYY-MM-DD, got {text!r}")


def parse_utc(text):
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def key(name):
    return name.strip().rstrip(".").casefold()


def read_servers(path):
    rows = read_table(path, (), "servers")
    if not rows:
        raise ReportError("servers: the list is empty, so there is nothing to report on")
    col = next((c for c in NAME_COLUMNS if c in rows[0]), None)
    if not col:
        raise ReportError("servers: no name column; use one of: " + ", ".join(NAME_COLUMNS))
    out, seen = [], set()
    for n, r in enumerate(rows, 1):
        where, name = f"servers: row {n}", r[col]
        if not name:
            raise ReportError(f"{where}: the name is empty")
        if key(name) in seen:
            raise ReportError(f"{where}: {name} is listed twice")
        seen.add(key(name))
        why, until = r.get("exception_reason", ""), r.get("exception_expires", "")
        if bool(why) != bool(until):
            raise ReportError(f"{where}: an exception needs both a reason and an expiry date ({name})")
        out.append(Server(name, r.get("owner", ""), r.get("criticality", ""), why,
                          parse_date(until, where) if until else None))
    return out


def read_policy(path):
    numbers, minimum, ends, old, more = {}, {}, {}, True, {}
    seen = set()
    for n, r in enumerate(read_table(path, ("setting", "applies_to", "value"), "policy"), 1):
        where, setting, value = f"policy: row {n}", r["setting"].lower(), r["value"]
        release = " ".join(r["applies_to"].lower().split())
        if (setting, release) in seen:
            raise ReportError(f"{where}: {setting} {release} is set twice")
        seen.add((setting, release))
        if setting in NUMBER_SETTINGS:
            if not re.fullmatch(r"[0-9]{1,4}", value):
                raise ReportError(f"{where}: {setting} must be a whole number of days, got {value!r}")
            numbers[setting] = int(value)
        elif setting in DEFAULT_ON:
            if not re.fullmatch(r"[0-9]{1,4}|off", value.lower()):
                raise ReportError(f"{where}: {setting} must be a whole number of days or off, got {value!r}")
            more[DEFAULT_ON[setting]] = None if value.lower() == "off" else int(value)
        elif setting == "minimum_revision":
            if not re.fullmatch(r"windows [0-9]+", release) or not re.fullmatch(r"[0-9]{1,9}", value):
                raise ReportError(f"{where}: minimum_revision needs applies_to like 'windows 20348' and a whole number")
            eff = r.get("effective_date", "")
            minimum[release] = (int(value), parse_date(eff, where) if eff else None)
        elif setting == "support_ends":
            if not release:
                raise ReportError(f"{where}: support_ends needs applies_to, for example 'debian 12'")
            ends[release] = parse_date(value, where)
        elif setting == "check_old_libraries":
            if value.lower() not in ("yes", "no"):
                raise ReportError(f"{where}: check_old_libraries must be yes or no")
            old = value.lower() == "yes"
        else:
            raise ReportError(f"{where}: unknown setting {setting!r}")
    missing = [s for s in NUMBER_SETTINGS if s not in numbers]
    if missing:
        raise ReportError("policy: missing setting: " + ", ".join(missing))
    return Policy(numbers, minimum, ends, old, **more)


def read_evidence(path):
    """One file can hold several hosts. Raises ReportError for a file that cannot be used."""
    rows = read_table(path, EVIDENCE_COLUMNS, Path(path).name)
    if not rows:
        raise ReportError(f"{Path(path).name}: the file is empty")
    found = {}
    for n, r in enumerate(rows, 1):
        at = parse_utc(r["collected_utc"])
        if not r["host"] or not at:
            raise ReportError(f"{Path(path).name}: row {n}: host or collection time is missing")
        e = found.setdefault((key(r["host"]), at), Evidence(r["host"], at, {}, Path(path).name))
        got = (r["result"].lower(), r["value"], r["detail"])
        if e.checks.setdefault(r["check"], got) != got:
            e.checks[r["check"]] = (UNKNOWN, "", "the report has two different answers")
    return list(found.values())


def hosts_in_bad_file(path):
    """Which hosts is an unusable file about? From its rows, else from its name (srv1.csv, srv1-2026-12-27.csv)."""
    try:
        rows = list(csv.reader(io.StringIO(decode(Path(path).read_bytes(), "replace"))))
        head = [c.strip().lower() for c in rows[0]]
        name, at = head.index("host"), head.index("collected_utc")
        found = {}
        for r in rows[1:]:
            if len(r) > max(name, at) and r[name].strip():      # a cut-off name could be another server
                when, old = parse_utc(r[at].strip()), found.get(r[name].strip())
                found[r[name].strip()] = max(when, old) if when and old else when or old
        if found:
            return [(n, t, True) for n, t in found.items()]
    except (OSError, csv.Error, IndexError, ValueError):
        pass
    m = re.fullmatch(r"(.+?)(?:[-_.]([0-9]{4}-[0-9]{2}-[0-9]{2}).*)?", Path(path).stem)
    day = parse_utc(m[2] + "T23:59:59Z") if m and m[2] else None
    return [(m[1], day, False)] if m else []


def read_evidence_dir(path):
    folder = Path(path)
    if not folder.is_dir():
        raise ReportError(f"evidence: folder not found: {path}")
    found, bad = [], []
    for f in sorted(folder.glob("*.csv")):
        try:
            found += read_evidence(f)
        except ReportError as e:
            bad.append(BadFile(e))
            bad[-1].hosts = hosts_in_bad_file(f)
    return found, bad


def read_previous(path, today):
    out = {}
    for n, r in enumerate(read_table(path, RESULT_COLUMNS, "previous result"), 1):
        where = f"previous result: row {n}"
        if r["status"] not in STATUSES:
            raise ReportError(f"{where}: unknown status {r['status']!r}")
        r["report_date"] = parse_date(r["report_date"], where)
        if r["report_date"] >= today:
            raise ReportError(f"previous result: its date {r['report_date']} is not before the report date {today}")
        for c in ("status_since", "open_since"):
            r[c] = parse_date(r[c], where) if r[c] else None
        pairs = [x.split(" ") for x in r.get(OTHERS_COLUMN, "").split(", ") if x]
        if any(len(x) != 2 for x in pairs):
            raise ReportError(f"{where}: {OTHERS_COLUMN} is not a list of names and dates")
        r[OTHERS_COLUMN] = {name: parse_date(day, where) for name, day in pairs}
        if r["expected"] != "no":
            out[key(r["host"])] = r
    if not out:
        raise ReportError("previous result: no hosts in the file")
    return out


# --- Matching and judging ---

def finder(servers):
    """A function that finds the listed server for a host name, or None."""
    by_name = {key(s.name): s for s in servers}
    short = {}
    for s in servers:
        short.setdefault(key(s.name).split(".")[0], []).append(s)

    def find(host):
        # server1 and server1.example.org are the same host, two full names are not.
        near = [x for x in short.get(key(host).split(".")[0], []) if "." not in key(host) or "." not in key(x.name)]
        return by_name.get(key(host)) or (near[0] if len(near) == 1 else None)
    return find


def read_value(e, check):
    result, value, _ = e.checks.get(check, ("", "", ""))
    return value if result == "read" else ""


def not_one_machine(a, b):
    """Why the later report b cannot come from the machine that sent a, or ''. A patched server
    has a package change or a start after the first report; a clone does not."""
    slack = timedelta(hours=1)
    start_a, start_b, change_a, change_b = (
        parse_utc(read_value(e, c)) for c in ("last_start", "last_update") for e in (a, b))
    if start_a and start_b and start_b < start_a - slack:
        return "the last start went back"
    if change_a and change_b and change_b < change_a - slack:
        return "the last package change went back"

    def differs(check):
        return read_value(a, check) and read_value(b, check) and read_value(a, check) != read_value(b, check)
    started, changed = (bool(x and x >= a.collected - slack) for x in (start_b, change_b))
    if differs("kernel_running") and not started:
        return "the running kernel changed without a restart"
    if (differs("os_release") or differs("os_revision")) and not (changed or started):
        return "the release changed without an installation"
    for check in ("pending_updates", "pending_security_updates"):
        x, y = read_value(a, check), read_value(b, check)
        if x.isdecimal() and y.isdecimal() and int(y) < int(x) and not changed:
            return "pending updates disappeared without an installation"
    return ""


def match(servers, evidence):
    """The evidence to use per server, evidence for hosts nobody expects, and warnings."""
    find, groups, extra, warnings = finder(servers), {}, {}, []
    for e in evidence:
        s = find(e.host)
        (groups if s else extra).setdefault(key(s.name if s else e.host), []).append(e)

    def newest(found):
        found.sort(key=lambda e: (e.collected, e.source))
        last = found[-1]
        if len(found) == 1:
            return last
        full = sorted({key(e.host) for e in found if "." in key(e.host)})
        tied = [e for e in found if e.collected == last.collected and e.checks != last.checks]
        odd = next(((a, b, why) for a, b in zip(found, found[1:]) if (why := not_one_machine(a, b))), None)
        if len(full) > 1:
            return replace(last, mixed=True, rivals=found[:-1],
                           doubt=f"reports from {len(full)} different full names match this server: {', '.join(full)}",
                           doubt_step="Put each full name on the server list, or remove the report that does not belong here")
        if tied:
            return replace(last, mixed=True, rivals=tied, doubt="two reports with the same time and different content",
                           doubt_step="Remove the wrong file, or give each machine its own name")
        if odd:
            a, b, why = odd
            return replace(last, rivals=[e for e in found[:-1] if e is a or e is b],
                           doubt=f"the reports {a.source} and {b.source} do not fit one machine: {why}",
                           doubt_step="Find out whether two machines (for example a restored copy) use this name; "
                                      "if not, remove the older file")
        warnings.append(f"{last.host}: {len(found)} reports found; the newest one is used ({last.source}). "
                        "Two machines with the same name would look like this too.")
        return last
    return {k: newest(v) for k, v in groups.items()}, [newest(v) for v in extra.values()], warnings


def match_bad_files(servers, best, bad_files):
    """Server -> the unusable file that is newer than its good evidence (or its only file)."""
    find, out = finder(servers), {}
    for b in bad_files:
        for host, at, inside in getattr(b, "hosts", ()):
            s = find(host)
            e = best.get(key(s.name)) if s else None
            if s and not (e and at and at < e.collected):
                out[key(s.name)] = (str(b), inside)
    return out


def listed(detail):
    """Package names from 'curl, vim and 3 more; kept back: curl'."""
    return [x for x in re.sub(r" and [0-9]+ more$", "", detail.split(";")[0]).split(", ") if x]


def others_pending(n):
    return f"{n} other update{'s' * (n != 1)} pending"


def other_count(e):
    """How many pending updates carry no security label; None if that was not read."""
    counts = [read_value(e, c) if e else "" for c in ("pending_updates", "pending_security_updates")]
    return max(0, int(counts[0]) - int(counts[1])) if all(x.isdecimal() for x in counts) else None


def not_named(e):
    """How many pending updates the report counts but does not name (the collector names 15)."""
    return max(0, int(read_value(e, "pending_updates")) - len(listed(e.checks["pending_updates"][2])))


def other_updates(e, before):
    """Pending updates without a security label, each with the day it was first reported."""
    known, count = (before or {}).get(OTHERS_COLUMN) or {}, other_count(e)
    if count is None:
        return known        # a gap in the reports does not make an update younger
    if not count:
        return {}
    secure = listed(e.checks["pending_security_updates"][2])
    found = [x for x in listed(e.checks["pending_updates"][2]) if x not in secure and " " not in x] or ["(unnamed)"]
    # An earlier name can be behind "and 25 more": keep the oldest, as many as there is room for.
    hidden = sorted((x for x in known if x not in found and x not in secure), key=known.get)[:min(count, not_named(e))]
    return {x: known.get(x, e.collected.date()) for x in found + hidden}


def followed(e, others):
    """The other updates that this report names and an earlier one named too: only their age is certain."""
    shown = listed(e.checks["pending_updates"][2])
    return {x: day for x, day in others.items() if x in shown and day < e.collected.date()}


def restart_words(machine, services, box, sure):
    """(reasons, step on its own, step after an installation) for the restart signals that say yes."""
    reasons, whole = [], f"restart the {box}"
    if machine:
        reasons.append(f"{whole}: {', '.join(machine)}")
    if services is None:
        return (reasons, f"{whole.capitalize()} in an agreed window, then send a new report", whole)
    more = re.search(r"(?:^| )and ([0-9]+) more$", services)
    items = (services[:more.start()] if more else services).split()
    rest = f" and {more[1]} more" if more else ""
    reasons.append("restart services: " + (", ".join(items) + rest if items else "not named in the report")
                   + " (they still run replaced files)")
    fixed = [x for x in items if NOT_ALONE.fullmatch(x)]
    units = [x for x in items if x.endswith(".service") and x not in fixed]
    loose = [x for x in items if x not in units and x not in fixed]
    if machine:
        return reasons, f"{whole.capitalize()} in an agreed window (this also restarts the services), then send a new report", whole
    if fixed:
        return (reasons, f"{whole.capitalize()} in an agreed window, because {', '.join(fixed)} cannot safely be "
                         "restarted alone. Then send a new report", whole)
    parts = []
    if units:
        parts.append(f"restart these services: {', '.join(units)}")
    if loose:
        parts.append(f"restart these programs that belong to no service: {', '.join(loose)}")
    if not items:
        parts.append("find and restart the services that still run replaced files; the report does not name them")
    if more:
        parts.append(f"{more[1]} more are not named here; the next report shows them")
    step = ". ".join(x[0].upper() + x[1:] for x in parts) + ". "
    return reasons, step + (f"The {box} can stay up. " if sure and items and not more else "") + "Then send a new report", ", ".join(parts)


def judge(e, policy, now, others=None):
    """Return (status, reasons, unknown, notes, due_from, step) from one report, without exceptions."""
    today, limits = now.date(), policy.numbers
    behind, machine, services, unknown, notes = [], [], None, [], []
    behind_from, restart_from, step = None, None, "Install the missing updates, then send a new report"

    def get(check, *accepted):
        """The value (or the yes/no result); None and an entry in 'unknown' if it is not usable."""
        result, value, detail = e.checks.get(check, (UNKNOWN, "", "not in the report"))
        if result in accepted:
            return value if result == "read" else result
        why = detail or value or f"unexpected result {result!r}"
        unknown.append(f"{LABEL.get(check, check)}: {why}")
        return None

    def when(check):
        text = get(check, "read")
        at = parse_utc(text) if text is not None else None
        if text is not None and (at is None or at > now + timedelta(days=1)):
            unknown.append(f"{LABEL.get(check, check)}: not a usable date: {text!r}")
            return None
        return at

    def count(check):
        text = get(check, "read")
        if text is not None and not re.fullmatch(r"[0-9]{1,9}", text):
            unknown.append(f"{LABEL.get(check, check)}: not a number: {text!r}")
            return None
        return None if text is None else int(text)

    family = e.checks.get("os_family", ("", "", ""))[1].lower()
    if family not in RESTART_SIGNALS:
        return UNKNOWN, ["the report does not name a known system type"], [], notes, None, ""
    release = get("os_release", "read")
    release = release.lower() if release else None
    ended = policy.support_ends.get(release)
    if ended and ended < today:
        behind.append(f"support for {release} ended on {ended}")
        behind_from, step = ended, "Move to a supported release, or record an exception"

    if family == "windows":
        revision = count("os_revision")
        if release and revision is not None:
            if release not in policy.minimum:
                unknown.append(f"no minimum revision for '{release}' in the policy")
            elif revision < policy.minimum[release][0]:
                need, effective = policy.minimum[release]
                behind.append(f"revision {revision}, minimum is {need}")
                behind_from = behind_from or effective
    else:
        if release and release not in policy.support_ends:
            unknown.append(f"no support end date for '{release}' in the policy")
        lists, security = when("package_lists_updated"), when("security_list_date")
        limit = limits["max_package_list_age_days"]
        if lists and (now - lists).days > limit:
            unknown.append(f"package lists are {(now - lists).days} days old, limit {limit}: "
                           "'no updates' is not proven")
        # Publishers renew the security list at least weekly, so allow a week on top.
        elif security and (now - security).days > limit + 7:
            unknown.append(f"the security package list is from {security.date()}, although other lists are newer")
        secure, pending = count("pending_security_updates"), count("pending_updates")
        if secure:
            names = e.checks["pending_security_updates"][2]
            behind.append(f"{secure} security update{'s' * (secure > 1)} pending" + (f" ({names})" if names else ""))
        rest = max(0, (pending or 0) - (secure or 0))
        what = others_pending(rest)
        sure = followed(e, others) if rest and others else {}
        # apt cannot tell whether an update without a security label contains an older security fix,
        # so age decides: an old image must not pass because nothing is labelled.
        late, limit = [], policy.max_change
        changed = when("last_update") if limit is not None else None
        if changed and (now - changed).days > limit:
            quiet = f"no package change for {(now - changed).days} days, limit {limit}"
            if rest:
                late.append((changed.date() + timedelta(days=limit), f"{what} and {quiet}"))
            else:
                unknown.append(f"{quiet}: this can be an old image, or package sources are missing")
        for aged in (sure, others) if rest and policy.max_other is not None else ():
            first = min((aged or {}).values(), default=today)
            days, limit = (today - first).days, policy.max_other
            if days > limit:
                oldest = ", ".join(x for x in aged if aged[x] == first)
                late.append((first + timedelta(days=limit), f"{what}, " + (
                    f"the oldest for at least {days} days, limit {limit} ({oldest})" if aged is sure else
                    f"and one may be pending for {days} days, limit {limit} ({oldest}: named in an earlier report; "
                    "this report does not name every update)")))
                break
        if late:
            behind += [text for _, text in late]
            behind_from = min(d for d in (behind_from, *(d for d, _ in late)) if d)
        elif rest:
            first = min(sure.values()) if sure else None
            notes.append(what + (f", the oldest known one since {first} ({', '.join(x for x in sure if sure[x] == first)})"
                                 if sure else ""))

    in_container = e.checks.get("container", ("", "", ""))[0] == "yes"
    for check, name in RESTART_SIGNALS[family].items():
        optional = check == "restart_old_libraries" and not policy.old_libraries
        before = len(unknown)
        accepted = ("yes", "no", "not applicable") if check == "restart_kernel" and in_container else ("yes", "no")
        got = get(check, *accepted)
        if optional:
            if got != "no":
                notes.append(f"{name}: " + ("yes, " + e.checks[check][2] if got else UNKNOWN) + " (not judged by the policy)")
            del unknown[before:]
        elif got == "yes":
            detail = e.checks[check][2]
            if check == "restart_old_libraries":
                services = detail
            else:
                machine.append(name + (f" ({detail})" if detail and family == "linux" else ""))
    since = parse_utc(e.checks.get("restart_since", ("", "", ""))[1])
    if since and since <= now:
        restart_from = since.date()

    # Shown, never decisive.
    for check in ("last_update", "last_start"):
        result, _, detail = e.checks.get(check, (UNKNOWN, "", "not in the report"))
        if result != "read" and not any(x.startswith(LABEL[check]) for x in unknown):
            notes.append(f"{LABEL[check]}: {UNKNOWN}" + (f" ({detail})" if detail else ""))
    if e.checks.get("restart_file_rename", ("", "", ""))[0] == "yes":
        notes.append("pending file renames (often harmless, not judged)")

    if machine or services is not None:
        sure = not any(x.startswith("restart signal") for x in unknown)
        restart, restart_step, then = restart_words(machine, services, "container" if in_container else "machine", sure)
    else:
        restart = []
    if behind:
        if restart and family == "windows":
            step = "Restart first, then send a new report: installed updates may only be waiting"
        elif restart and step.startswith("Install"):
            step = f"Install the missing updates, {then}, then send a new report"
        return BEHIND, behind + restart, unknown, notes, behind_from, step
    if restart:
        return RESTART, restart, unknown, notes, restart_from, restart_step
    if unknown:
        step = "Solve the reading problem, then send a new report"
        if any("package list" in x for x in unknown):
            step = "Refresh the package lists (apt-get update), then send a new report"
        elif any("in the policy" in x for x in unknown):
            step = "Add this release to policy.csv"
        elif any("run as root" in x for x in unknown):
            step = "Run the collector as root"
        elif any("no package change" in x for x in unknown):
            step = ("Check the package sources and the age of the image; raise max_days_since_last_change "
                    "only if the host is really current")
        return UNKNOWN, list(unknown), [], notes, None, step
    return OK, [], [], notes, None, ""


def build_row(server, e, policy, now, before=None, broken=None):
    """broken: (message, host name read inside the file) of an unusable file newer than e."""
    today, limits = now.date(), policy.numbers
    row = Row(server, MISSING, ["no evidence file for this host"], evidence=e,
              step="Run the collector on this host, or remove the host from the list if it is retired",
              others=other_updates(e, before))
    if broken and not e:
        row.reasons = [f"the only evidence file cannot be used: {broken[0]}"]
        row.step = "Run the collector again"
        if broken[1]:
            row.status = UNKNOWN
    if e:
        age = (now - e.collected).days
        status, row.reasons, row.unknown, row.notes, row.due_from, row.step = judge(e, policy, now, row.others)
        if e.collected > now + timedelta(days=1):
            status, row.unknown, row.due_from = UNKNOWN, [], None
            row.reasons = [f"collected in the future ({e.collected.date()})"]
            row.step = "Check the clock of the host, then send a new report"
        elif age > limits["max_report_age_days"]:
            seen, status, row.unknown, row.due_from = status, OLD, [], None
            row.reasons = [f"report is {age} days old, limit {limits['max_report_age_days']}; it said: {seen}"]
            row.step = "Run the collector again"
        else:
            doubts = []
            if e.doubt:
                said = "; ".join(f"{x.source} ({x.host}) says {judge(x, policy, now)[0]}" for x in (*e.rivals, e))
                doubts.append((f"{e.doubt}. {said}", e.doubt_step))
            if broken:
                doubts.append((f"the newest evidence file cannot be used: {broken[0]}", "Run the collector again"))
            texts = [x for x, _ in doubts]
            if doubts and (e.mixed or status not in FAILED):
                row.reasons = texts + (row.reasons if status == UNKNOWN and not e.mixed else [])
                status, row.unknown, row.due_from, row.step = UNKNOWN, [], None, doubts[0][1]
            else:
                row.unknown = row.unknown + texts
        row.status = status
        if status == OK and other_count(e) and not followed(e, row.others):
            row.ageless = other_count(e)
    until = server.exception_expires
    if until and row.status in FAILED:
        if until >= today:
            row.status, row.due, row.step = EXCEPTION, until, "Finish the fix before the exception ends"
        else:
            row.reasons.insert(0, f"exception expired on {until}")
            row.status, row.due_from, row.due = BEHIND, None, until
            row.step = "Fix it now, or approve a new exception with a new end date"
    row.expired = bool(until and until < today)

    clock = None
    row.since = row.open_since = None if row.status == OK else today
    if before and row.status != OK:
        if before["status"] == row.status:
            row.since = before["status_since"] or before["report_date"]
            started = parse_utc(row.value("last_start"))
            if row.status == RESTART and started and started.date() > before["report_date"]:
                row.since = today   # it did restart; this is a new wait
        if before["status"] != OK:
            row.open_since = before["open_since"] or before["report_date"]
            # A month without a usable report does not stop the clock, unless the host restarted meanwhile.
            started = parse_utc(row.value("last_start"))
            waited = row.status == BEHIND or not (started and started.date() > before["report_date"])
            if before["status"] in UNPROVEN and row.status in FAILED and waited:
                clock = row.open_since
    if row.status == OK or row.due:
        return row
    allowed = {BEHIND: "max_days_pending_security", RESTART: "max_days_pending_restart"}
    start = min(x for x in (row.due_from, row.since, clock) if x)
    row.due = start + timedelta(days=limits[allowed.get(row.status, "days_to_send_report")])
    return row


@dataclass
class Report:
    today: date
    rows: list
    extra: list
    policy: Policy
    bad_files: list
    warnings: list
    previous: dict | None = None

    def with_status(self, *statuses):
        return [r for r in self.rows if r.status in statuses]

    @property
    def exit_code(self):
        if self.with_status(*FAILED) or self.extra_work:
            return 1
        return 2 if self.with_status(*UNPROVEN) or self.unread_exceptions or self.bad_files else 0

    @property
    def extra_work(self):
        """Hosts that nobody listed and that need work."""
        return [r for r in self.extra if r.status in FAILED]

    @property
    def unread_exceptions(self):
        return [r for r in self.with_status(EXCEPTION) if r.unknown]


def build_report(servers, policy, evidence, bad_files, now, previous=None):
    best, extra, warnings = match(servers, evidence)
    broken = match_bad_files(servers, best, bad_files)
    rows = [build_row(s, best.get(key(s.name)), policy, now, (previous or {}).get(key(s.name)),
                      broken.get(key(s.name))) for s in servers]
    others = [build_row(Server(e.host), e, policy, now) for e in extra]
    for r in others:
        r.expected = False
    order = {s: n for n, s in enumerate(STATUSES)}
    rows.sort(key=lambda r: (order[r.status], rank(r), key(r.server.name)))
    return Report(now.date(), rows, sorted(others, key=lambda r: key(r.server.name)), policy, bad_files,
                  warnings, previous)


# --- What the report says (shared by Markdown and HTML) ---

def rank(row):
    levels = ("critical", "high", "medium", "low")
    c = row.server.criticality.lower()
    return levels.index(c) if c in levels else len(levels)


def percent(part, whole, floor=False):
    """One decimal. The compliant share is rounded down, so 99.96 never becomes 100.
    A few hosts never look like none, and nearly all never look like all."""
    tenths = part * 1000 // whole if floor else (part * 2000 + whole) // (2 * whole)
    if part and not tenths:
        return "<0.1%"
    if part < whole and tenths == 1000:
        return ">99.9%"
    return f"{tenths // 10}.{tenths % 10}%" if tenths % 10 else f"{tenths // 10}%"


def plural(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def names(rows):
    return ", ".join(r.server.name for r in rows)


def lead(rep):
    total, good = len(rep.rows), len(rep.with_status(OK))
    bad, blind, exc = len(rep.with_status(*FAILED)), len(rep.with_status(*UNPROVEN)), len(rep.with_status(EXCEPTION))
    text = f"{good} of {plural(total, 'expected server')} {'is' if good == 1 or total == 1 else 'are'} proven compliant ({percent(good, total, True)})"
    rest = []
    if bad:
        rest.append(f"{bad} {'needs' if bad == 1 else 'need'} work")
    if blind:
        rest.append(f"{blind} {'is' if blind == 1 else 'are'} unknown")
    if exc:
        rest.append(f"{exc} {'has' if exc == 1 else 'have'} a valid exception")
    text += ("; " + ", ".join(rest) if rest else "") + "."
    ageless, extra, unread = sum(bool(r.ageless) for r in rep.rows), len(rep.extra_work), len(rep.unread_exceptions)
    if ageless:
        text += f" On {plural(ageless, 'compliant server')}, other updates are pending and their age is unknown."
    if extra:
        text += (f" {plural(extra, 'host that is', 'hosts that are')} not on the server list "
                 f"{'needs' if extra == 1 else 'need'} work.")
    if unread:
        text += (f" {plural(unread, 'server')} with an exception {'has' if unread == 1 else 'have'} checks that "
                 "could not be read or are not proven.")
    if rep.bad_files:
        text += f" {plural(len(rep.bad_files), 'evidence file')} could not be used."
    return text


def trend(rep):
    if not rep.previous:
        return ""
    old = list(rep.previous.values())
    good = sum(r["status"] == OK for r in old)
    return (f"Last report ({old[0]['report_date']}): {good} of {len(old)} proven compliant "
            f"({percent(good, len(old), True)}).")


def count_table(rep):
    total = len(rep.rows)
    return [(s, len(rep.with_status(s)), percent(len(rep.with_status(s)), total, s == OK), MEANING[s])
            for s in (OK, *STATUSES[:-1])]


def overdue(row, today):
    return row.status not in (OK, EXCEPTION) and row.due < today


def due_text(row, today):
    if row.status == OK:
        return ""
    if row.status == EXCEPTION:
        return f"{row.due} (exception ends)"
    return f"{row.due} (overdue)" if overdue(row, today) else str(row.due)


def decisions(rep):
    out = []
    gone = [r for r in rep.rows if r.expired and r.status == BEHIND]
    if gone:
        out.append(f"Expired exceptions: fix now or approve a new end date? {names(gone)}")
    late = [r for r in rep.with_status(*FAILED) if not r.expired and overdue(r, rep.today)]
    if late:
        out.append(f"Past the due date: approve a maintenance window? {names(late)}")
    if rep.with_status(MISSING):
        out.append(f"No report: still in service, and who makes the collector run? {names(rep.with_status(MISSING))}")
    soon = [r for r in rep.with_status(EXCEPTION) if r.due <= rep.today + timedelta(days=30)]
    if soon:
        out.append(f"Exceptions that end within 30 days: will the fix be ready? {names(soon)}")
    if rep.unread_exceptions:
        out.append("Checks that could not be read or are not proven, on servers with an exception: who solves this? "
                   + names(rep.unread_exceptions))
    if rep.extra_work:
        out.append(f"Hosts that are not on the server list and need work: who fixes them? {names(rep.extra_work)}")
    if rep.extra:
        out.append(f"Reports from hosts that are not on the server list: add them? {names(rep.extra)}")
    nobody = [r for r in rep.rows if not r.server.owner]
    if nobody:
        out.append(f"No owner recorded: who is responsible? {names(nobody)}")
    return out


def actions(rep):
    """[(owner, rows)], the most urgent first in each group."""
    groups = {}
    for r in rep.with_status(*FAILED, *UNPROVEN):
        groups.setdefault(r.server.owner or "No owner", []).append(r)
    for rows in groups.values():
        rows.sort(key=lambda r: (r.due, rank(r), key(r.server.name)))
    return sorted(groups.items(), key=lambda g: (g[0] == "No owner", g[0].casefold()))


def open_for(row, today):
    days = (today - row.open_since).days
    return "since this report" if days == 0 else plural(days, "day")


def changes(rep):
    """[(change, host, before, now, open for)] against the previous result, or None."""
    if rep.previous is None:
        return None
    out, listed = [], set()
    for r in rep.rows:
        k = key(r.server.name)
        listed.add(k)
        before = rep.previous.get(k)
        was = before["status"] if before else "not listed"
        if r.status == OK:
            if before is None:
                out.append(("added", r.server.name, was, r.status_text, ""))
            elif was != OK:
                out.append(("fixed", r.server.name, was, r.status_text, ""))
        elif r.status == EXCEPTION:
            if was != EXCEPTION:
                out.append(("exception added", r.server.name, was, r.status, open_for(r, rep.today)))
        else:
            change = {"not listed": "new", OK: "new", EXCEPTION: "exception ended"}.get(was, "still open")
            out.append((change, r.server.name, was, r.status, open_for(r, rep.today)))
    for k, before in rep.previous.items():
        if k not in listed:
            out.append(("removed from list", before["host"], before["status"], "not listed", ""))
    order = ("new", "exception ended", "still open", "fixed", "exception added", "added", "removed from list")
    return sorted(out, key=lambda c: (order.index(c[0]), key(c[1])))


def change_summary(items):
    count = {}
    for c in items:
        count[c[0]] = count.get(c[0], 0) + 1
    return ", ".join(f"{count.get(k, 0)} {k}" for k in ("fixed", "new", "still open")) + "".join(
        f", {count[k]} {k}" for k in ("exception ended", "exception added", "added", "removed from list") if k in count) + "."


def unproven(rep):
    out = []
    for s, text in ((MISSING, "Nothing is known about"), (OLD, "Only an old report exists for"),
                    (UNKNOWN, "A needed value could not be read on")):
        if rep.with_status(s):
            out.append(f"{text}: {names(rep.with_status(s))}.")
    for r in rep.rows:
        if r.unknown:
            out.append(f"{r.server.name} is counted as {r.status}, and this is also unknown: {'; '.join(r.unknown)}.")
    out += [f"Evidence file not usable: {x}." for x in rep.bad_files]
    out += rep.warnings
    if any(r.value("os_release").startswith("windows") for r in rep.rows):
        out.append("Windows: the minimum revision comes from the policy file. This report does not check that it is current.")
    if any(r.evidence and not r.value("os_release").startswith("windows") for r in rep.rows):
        out.append("Linux: only updates from the package sources set up on each host are visible, "
                   "and only sources that mark security updates are counted as security.")
        out.append("Linux: a package that apt preferences pin to an older version counts as having no update, "
                   "also when the newer version is a security fix. Pins are not detected.")
        ages = [text for limit, text in ((rep.policy.max_other, "a known age above the limit"),
                                         (rep.policy.max_change, "a long time without any package change"))
                if limit is not None]
        out.append("Linux: a security fix that is folded into a later regular update is not labelled as security. "
                   "It is counted under other updates" +
                   (f", and there only {' or '.join(ages)} makes a host behind." if ages else "."))
        ageless = [f"{r.server.name} ({r.ageless})" for r in rep.rows + rep.extra if r.ageless]
        if ageless:
            out.append(f"Linux: other updates are pending on {', '.join(ageless)}, and their age is unknown, because "
                       "no older evidence names the ones listed now. An old image with one recent package change "
                       "looks the same. The next report can follow the listed names with --previous.")
        cut = [f"{r.server.name} ({n} not named)" for r in rep.rows + rep.extra
               if not r.ageless and other_count(r.evidence) and (n := not_named(r.evidence))]
        if cut:
            out.append(f"Linux: not every pending update is named on {', '.join(cut)}. The age of the others is not known.")
        if rep.policy.max_other is not None:
            out.append("Linux: the age of other updates counts from the first report that named them, "
                       "not from the day they came out.")
    for setting, name in DEFAULT_ON.items():
        if getattr(rep.policy, name) is None:
            out.append(f"The policy switches {setting} off, so an old Linux image can look compliant.")
    if not rep.policy.old_libraries:
        out.append("The policy does not judge services that still run replaced files.")
    out.append("Applications outside the system's update service, firmware and network devices are not covered.")
    return out


def host_table(rep):
    out = []
    for r in rep.rows + rep.extra:
        why = r.reason or "all checks passed"
        if r.ageless:       # the note that follows gives the number
            why = "all checks passed, but the age of the other updates is not known"
        if r.status == EXCEPTION:
            why += f"; accepted because: {r.server.exception_reason}"
        if r.expired and r.status != BEHIND:
            why += f"; exception expired on {r.server.exception_expires}"
        elif r.server.exception_expires and r.status == OK:
            why += "; the exception is no longer needed"
        if r.notes:
            why += ". Also: " + "; ".join(r.notes)
        if not r.expected:
            why = "NOT ON THE SERVER LIST, not counted. " + why
        out.append({"Host": r.server.name, "Status": r.status_text, "Why": why, "Due": due_text(r, rep.today),
                    "System": r.system, "Owner": r.server.owner, "Criticality": r.server.criticality or "not set",
                    "Last update": r.value("last_update")[:10], "Last start": r.value("last_start")[:10],
                    "Report from": str(r.evidence.collected.date()) if r.evidence else ""})
    return out


INTERNAL = "Internal only. This list shows which servers are weak and why; limit who can open it."


# --- Writers ---

def cell(text):
    """A CSV cell that a spreadsheet does not run as a formula."""
    text = str(text or "")
    return "'" + text if text[:1] in tuple("=+-@\t\r") else text


def render_csv(rep):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow((*RESULT_COLUMNS, OTHERS_COLUMN))
    for r in rep.rows + rep.extra:
        s = r.server
        w.writerow([cell(x) for x in (
            rep.today, s.name, "yes" if r.expected else "no", r.status, r.reason, s.owner, s.criticality, r.system,
            r.evidence.collected.strftime("%Y-%m-%dT%H:%M:%SZ") if r.evidence else "", r.value("last_start"),
            r.value("last_update"), r.since, r.open_since, r.due, r.step, s.exception_reason, s.exception_expires,
            ", ".join(f"{name} {day}" for name, day in r.others.items()))])
    return buf.getvalue()


def md(text):
    text = re.sub(r"\s+", " ", str(text)).strip()
    text = re.sub(r"([\\`*_\[\]|~#])", r"\\\1", text)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("@", "&#64;")


def md_table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + [
        "| " + " | ".join(r) + " |" for r in rows] + [""]


def render_markdown(rep):
    st = lambda s: f"{SHAPE[s.partition(',')[0]]} {s}"
    out = [f"# Patch report, {rep.today}", "", f"**{md(lead(rep))}**", ""]
    items = changes(rep)
    if items is not None:
        out += [f"{md(trend(rep))} Since then: {change_summary(items)}", ""]
    out += [f"*{INTERNAL}*", "", "## Counts", ""]
    out += md_table(("Status", "Hosts", "Share of expected", "Meaning"),
                    [(st(s), str(n), p, md(t)) for s, n, p, t in count_table(rep)])
    out += ["## Decisions needed", ""]
    out += [f"{n}. {md(d)}" for n, d in enumerate(decisions(rep), 1)] or ["None."]
    out += ["", "## Actions by owner", ""]
    for owner, rows in actions(rep):
        out += [f"### {md(owner)}", ""]
        out += md_table(("Host", "Status", "Next step", "Due", "Open for"),
                        [(md(r.server.name), st(r.status), md(r.step), md(due_text(r, rep.today)),
                          open_for(r, rep.today)) for r in rows])
    if not actions(rep):
        out += ["None.", ""]
    out += ["## Expired exceptions", ""]
    gone = [r for r in rep.rows if r.expired]
    if gone:
        out += md_table(("Host", "Expired on", "Reason given", "Owner", "Status now"),
                        [(md(r.server.name), str(r.server.exception_expires), md(r.server.exception_reason),
                          md(r.server.owner), st(r.status_text)) for r in gone])
    else:
        out += ["None.", ""]
    out += ["## Not proven", ""] + [f"- {md(x)}" for x in unproven(rep)] + [""]
    if items is not None:
        out += ["## Change since the last report", "", change_summary(items), ""]
        if items:
            out += md_table(("Change", "Host", "Before", "Now", "Open for"), [tuple(md(x) for x in c) for c in items])
    hosts = host_table(rep)
    out += ["## All hosts", ""]
    out += md_table(tuple(hosts[0]), [tuple(st(v) if k == "Status" else md(v) for k, v in h.items()) for h in hosts])
    return "\n".join(out)


# Every text colour has a contrast of at least 7:1 (checked in the tests).
PALETTE = {
    "light": {"bg": "#ffffff", "text": "#1a1f24", "soft": "#414b55", "line": "#7b8590",
              "bad": "#8a1c1c", "wait": "#633c00", "blind": "#4a2a7a", "good": "#14532d", "info": "#1d4380"},
    "dark": {"bg": "#14181c", "text": "#eceff2", "soft": "#c3ccd4", "line": "#7f8b96",
             "bad": "#ffb8b0", "wait": "#f3cf8a", "blind": "#d5c2fa", "good": "#92e0ae", "info": "#b7cffa"},
}
TONE = {BEHIND: "bad", RESTART: "wait", UNKNOWN: "blind", MISSING: "blind", OLD: "blind", EXCEPTION: "info", OK: "good"}
ICON = {  # 16 x 16, one outline per status
    OK: '<circle cx="8" cy="8" r="7" fill="currentColor"/><path d="M4.5 8.2 7 10.7l4.5-5" fill="none" stroke="var(--bg)" stroke-width="2"/>',
    BEHIND: '<path d="M8 1 15.5 15H.5z" fill="currentColor"/><path d="M8 6v4.5M8 12v1.6" stroke="var(--bg)" stroke-width="1.8"/>',
    RESTART: '<rect x="1" y="1" width="14" height="14" fill="currentColor"/><path d="M8 3.5V8M5.2 5.2a4 4 0 1 0 5.6 0" fill="none" stroke="var(--bg)" stroke-width="1.7"/>',
    UNKNOWN: '<path d="M8 .5 15.5 8 8 15.5.5 8z" fill="currentColor"/><path d="M4.8 8h.01M8 8h.01M11.2 8h.01" stroke="var(--bg)" stroke-width="2" stroke-linecap="round"/>',
    MISSING: '<circle cx="8" cy="8" r="6.6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-dasharray="3.2 2"/>',
    OLD: '<circle cx="8" cy="8" r="6.6" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M8 4v4.2l2.8 1.8" fill="none" stroke="currentColor" stroke-width="1.8"/>',
    EXCEPTION: '<rect x="1.9" y="1.9" width="12.2" height="12.2" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M5 8h6" stroke="currentColor" stroke-width="1.8"/>',
}


def css():
    def tokens(name):
        return "".join(f"--{k}:{v};" for k, v in PALETTE[name].items())
    return f""":root{{color-scheme:light dark;{tokens("light")}}}
@media (prefers-color-scheme:dark){{:root{{{tokens("dark")}}}}}
""" + """*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:1rem/1.5 "IBM Plex Sans",system-ui,"Segoe UI",sans-serif}
main{max-width:75rem;margin:0 auto;padding:2rem 1rem 3rem}
h1{font-size:1.125rem;font-weight:600;margin:0}
h2{font-size:1.25rem;line-height:1.3;margin:2.5rem 0 .5rem}
h3{font-size:1rem;margin:1.25rem 0 .25rem}
p,li{max-width:46rem;overflow-wrap:anywhere}
p{margin:.5rem 0}
.lead{font-size:1.75rem;line-height:1.3;font-weight:600;max-width:40rem;margin:.75rem 0;text-wrap:balance}
.soft{color:var(--soft)}
ol,ul{padding-left:1.4rem;margin:.5rem 0}
li{margin:.3rem 0}
.box{container-type:inline-size}
table{border-collapse:collapse;width:100%;font-size:.9375rem}
th,td{text-align:left;vertical-align:top;padding:.5rem .75rem .5rem 0;border-bottom:1px solid var(--line);overflow-wrap:break-word}
thead th{color:var(--soft);font-weight:600}
tbody th{font-weight:600;min-width:6em}
.act{table-layout:fixed}
.act th:nth-child(1){width:15%}.act th:nth-child(2){width:21%}.act th:nth-child(4){width:18%}.act th:nth-child(5){width:14%}
.num{font-variant-numeric:tabular-nums}
.date{white-space:nowrap}
.counts{max-width:60rem}
.st{font-weight:600;white-space:nowrap}
.st svg{width:1em;height:1em;vertical-align:-.12em;margin-right:.4em}
.bad{color:var(--bad)}.wait{color:var(--wait)}.blind{color:var(--blind)}.good{color:var(--good)}.info{color:var(--info)}
.late{color:var(--bad);font-weight:600}
@container (width < 52rem){
.hosts,.hosts tbody,.hosts tr,.hosts th,.hosts td{display:block}
.hosts thead{display:none}
.hosts tr{border-bottom:1px solid var(--line);padding:.75rem 0}
.hosts th,.hosts td{border:0;padding:.1rem 0}
.hosts td[data-label]:not(:empty)::before{content:attr(data-label) ": ";color:var(--soft);font-weight:400}
.hosts td:empty{display:none}
}
@container (width < 38rem){
.list,.list tbody,.list tr,.list th,.list td{display:block}
.list thead{display:none}
.list tr{border-bottom:1px solid var(--line);padding:.75rem 0}
.list th,.list td{border:0;padding:.1rem 0}
.list td[data-label]:not(:empty)::before{content:attr(data-label) ": ";color:var(--soft);font-weight:400}
.list td:empty{display:none}
.act th:nth-child(n){width:auto}
.counts tr{display:grid;grid-template-columns:1fr 3.5rem 5rem;border-bottom:1px solid var(--line);padding:.5rem 0}
.counts th,.counts td{border:0;padding:0}
.counts td:last-child{grid-column:1/-1;color:var(--soft)}
.counts thead th:last-child{display:none}
}
@page{size:A4;margin:14mm 12mm}
@media print{
:root{color-scheme:light;""" + tokens("light") + """}
body{font-size:9.5pt}
main{max-width:none;padding:0}
.lead{font-size:16pt}
h2{font-size:12pt;margin:14pt 0 4pt;break-after:avoid}
h3{font-size:10pt;break-after:avoid}
table{font-size:8.5pt}
.box{container-type:normal}
.hosts{font-size:7.5pt}
.hosts th,.hosts td{padding-right:5pt}
.hosts td:nth-child(2){min-width:14ch}
.hosts .st{white-space:normal}
tr,li{break-inside:avoid}
}
"""


def h(text):
    return html.escape(str(text), quote=True)


def html_status(text):
    s, comma, more = text.partition(",")
    return (f'<span class="st {TONE[s]}"><svg viewBox="0 0 16 16" aria-hidden="true">{ICON[s]}</svg>{h(s)}</span>'
            + h(comma + more))


def html_table(kind, head, rows, label):
    """rows: lists of (class, html). The first cell is the row header. Roles keep the table
    readable for screen readers when the phone layout changes 'display'."""
    out = [f'<div class="box"><table class="{kind}" role="table" aria-label="{h(label)}"><thead role="rowgroup"><tr role="row">']
    out += [f'<th scope="col" role="columnheader">{h(x)}</th>' for x in head]
    out.append('</tr></thead><tbody role="rowgroup">')
    for r in rows:
        out.append('<tr role="row">')
        for n, (cls, body) in enumerate(r):
            c = f' class="{cls}"' if cls else ""
            out.append(f'<th scope="row" role="rowheader"{c}>{body}</th>' if n == 0 else
                       f'<td role="cell" data-label="{h(head[n])}"{c}>{body}</td>')
        out.append("</tr>\n")
    out.append("</tbody></table></div>")
    return "".join(out)


def render_html(rep):
    def due(r):
        return ("late" if overdue(r, rep.today) else ""), h(due_text(r, rep.today))
    items = changes(rep)
    o = ['<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width,initial-scale=1">',
         '<meta name="color-scheme" content="light dark"><meta name="robots" content="noindex">',
         f"<title>Patch report, {rep.today}</title>\n<style>\n{css()}</style></head>\n<body><main>",
         f"<h1>Patch report, {rep.today}</h1>", f'<p class="lead">{h(lead(rep))}</p>']
    if items is not None:
        o.append(f"<p>{h(trend(rep))} Since then: {h(change_summary(items))}</p>")
    o.append(f'<p class="soft">{h(INTERNAL)}</p>')
    o.append("\n<h2>Counts</h2>")
    o.append(html_table("counts", ("Status", "Hosts", "Share of expected", "Meaning"),
                        [[("", html_status(s)), ("num", str(n)), ("num", p), ("", h(t))]
                         for s, n, p, t in count_table(rep)], "Hosts per status"))
    o.append("\n<h2>Decisions needed</h2>")
    d = decisions(rep)
    o.append("<ol>" + "".join(f"<li>{h(x)}</li>" for x in d) + "</ol>" if d else "<p>None.</p>")
    o.append("\n<h2>Actions by owner</h2>")
    for owner, rows in actions(rep):
        o.append(f"<h3>{h(owner)}</h3>")
        o.append(html_table("list act", ("Host", "Status", "Next step", "Due", "Open for"),
                            [[("", h(r.server.name)), ("", html_status(r.status)), ("", h(r.step)), due(r),
                              ("", h(open_for(r, rep.today)))] for r in rows], f"Actions for {owner}"))
    if not actions(rep):
        o.append("<p>None.</p>")
    o.append("\n<h2>Expired exceptions</h2>")
    gone = [r for r in rep.rows if r.expired]
    o.append(html_table("list", ("Host", "Expired on", "Reason given", "Owner", "Status now"),
                        [[("", h(r.server.name)), ("date", str(r.server.exception_expires)),
                          ("", h(r.server.exception_reason)), ("", h(r.server.owner)), ("", html_status(r.status_text))]
                         for r in gone], "Expired exceptions") if gone else "<p>None.</p>")
    o.append("\n<h2>Not proven</h2><ul>" + "".join(f"<li>{h(x)}</li>" for x in unproven(rep)) + "</ul>")
    if items is not None:
        o.append(f"\n<h2>Change since the last report</h2><p>{h(change_summary(items))}</p>")
        if items:
            o.append(html_table("list", ("Host", "Change", "Before", "Now", "Open for"),
                                [[("", h(c[1])), ("", h(c[0])), ("", h(c[2])),
                                  ("", html_status(c[3]) if c[3].partition(",")[0] in STATUSES else h(c[3])), ("", h(c[4]))]
                                 for c in items], "Change since the last report"))
    hosts = host_table(rep)
    dates = ("Last update", "Last start", "Report from")
    o.append("\n<h2>All hosts</h2>")
    o.append(html_table("hosts", tuple(hosts[0]),
                        [[(("date" if k in dates else ""), html_status(v) if k == "Status" else h(v))
                          for k, v in x.items()] for x in hosts], "All hosts"))
    o.append("\n</main></body></html>\n")
    return "".join(o)


# --- Command line ---

class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write(f"error: {message}\n")
        sys.exit(INPUT_ERROR)


def make_parser():
    ap = Parser(description="Merge patch evidence from many hosts into one report.",
                epilog="Exit codes: 0 compliant, 1 not compliant (also a host that is not on the list), 2 could not check or missing reports, "
                       "3 input or usage error.")
    ap.add_argument("evidence", help="folder with the CSV files from the collectors")
    ap.add_argument("--servers", required=True, help="CSV of the expected hosts")
    ap.add_argument("--policy", required=True, help="CSV of the limits")
    ap.add_argument("--previous", help="the CSV result of an earlier report")
    ap.add_argument("--out-dir", default=".", help="folder for the report files (default: this folder)")
    ap.add_argument("--date", help="report date YYYY-MM-DD, for a repeatable run (default: now, UTC)")
    return ap


def main(argv=None):
    a = make_parser().parse_args(argv)
    try:
        now = datetime.now(timezone.utc)
        if a.date:
            now = datetime.combine(parse_date(a.date, "--date"), time(23, 59, 59), timezone.utc)
        previous = read_previous(a.previous, now.date()) if a.previous else None
        servers, policy = read_servers(a.servers), read_policy(a.policy)
        evidence, bad = read_evidence_dir(a.evidence)
        rep = build_report(servers, policy, evidence, bad, now, previous)
        base = Path(a.out_dir) / f"patch-report-{rep.today}"
        base.parent.mkdir(parents=True, exist_ok=True)
        for ending, text in ((".md", render_markdown(rep)), (".html", render_html(rep)), (".csv", render_csv(rep))):
            # Excel needs the byte order mark to read accents in a CSV.
            Path(f"{base}{ending}").write_text(text, encoding="utf-8-sig" if ending == ".csv" else "utf-8", newline="\n")
    except (ReportError, OSError) as e:
        sys.stderr.write(f"error: {e}\n")
        return INPUT_ERROR
    print(lead(rep))
    print()
    for s, n, p, _ in count_table(rep):
        print(f"  {s:<20}{n:>4}  {p:>6}")
    print(f"\nwritten: {base.as_posix()}.md, .html, .csv")
    return rep.exit_code


if __name__ == "__main__":
    sys.exit(main())
