#!/usr/bin/env python3
"""Turn the time log of a disaster recovery test into a management report.

    python dr_report.py sample-dr-log.csv --declared 2026-11-14T09:00 --tz=+03:00
    python dr_report.py sample-dr-log.csv --declared 2026-11-14T09:00 --tz=+03:00 \\
        --systems sample-systems.csv --what-if "Network and name service=10" \\
        --markdown --output report.md

Keep dr_order.py in the same folder; this script uses its CSV reader. Reads local files only.
Standard library, Python 3.10+.
Exit codes: 0 all targets met and validated, 1 a target was missed or a system failed,
2 not proven (a missing time, validation, verifier, target or column), 3 input or usage error.
"""
import re
import sys
from datetime import datetime, timedelta, timezone
from graphlib import TopologicalSorter
from pathlib import Path

from dr_order import (INPUT_ERROR, NO_DEPENDENCY, InputError, Parser, emit, find_loop, graph, lookalikes, minutes,
                      read_systems, read_table, suggestion, table, unlisted_hosts, use_utf8)

LATE_ENTRY_MINUTES = 60
LOG_COLUMNS = {
    "name": ("system", "step or system", "name"),
    "start": ("actual start", "started"),
    "up": ("actual end", "recovered", "up"),
    "validated": ("validated", "business check time"),
    "copy": ("last good copy", "backup time", "recovery point"),
    "entered": ("entered at",),
    "rto": ("target time to recover (rto)", "rto"),
    "rpo": ("target data loss (rpo)", "rpo"),
    "verifier": ("verifier",),
    "result": ("result",),
    "evidence": ("evidence", "evidence (screenshot or log)"),
    "planned": ("planned minutes",),  # in the template for the people running the test; not judged here
}
NO_RESULT = "no result could be read"
NO_VERIFIER = "validated, but no verifier named"
ON_PAPER = {NO_RESULT: "record in a column named 'Result' whether it worked",
            NO_VERIFIER: "record who verified it, or repeat the check with a named verifier"}
NEEDED = (("result", "Result", "a system that failed cannot be seen"),
          ("up", "Actual end", "no time is known at which a system came up"),
          ("validated", "Validated", "nothing shows that a system was checked"),
          ("verifier", "Verifier", "nobody is named who checked"))
TARGETS = (("rto", "RTO", "recovery target (RTO)"), ("rpo", "RPO", "data loss target (RPO)"))
TIMES = {"start": "Actual start", "up": "Actual end", "validated": "Validated",
         "copy": "Last good copy", "entered": "Entered at"}
PASSED = {"", "ok", "pass", "passed", "working", "yes"}
FAILED = {"fail", "failed", "not ok", "not working"}
ISO = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}(:\d{2})?( ?(Z|[+-]\d{2}:\d{2}))?", re.ASCII)


# --- times -----------------------------------------------------------------

def parse_zone(text):
    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", text, re.ASCII)
    if m and int(m[2]) < 24 and int(m[3]) < 60:
        offset = timedelta(hours=int(m[2]), minutes=int(m[3]))
        return timezone(-offset if m[1] == "-" else offset)
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(text)
    except (KeyError, ValueError, OSError):  # ZoneInfoNotFoundError is a KeyError
        raise InputError(f"--tz: time zone {text!r} was not found. Python on Windows has no time zone "
                         "list of its own: give a fixed offset such as --tz=+03:00, or install the "
                         "'tzdata' package")


def parse_time(text, where, zone, time_format=None):
    """An exact moment in UTC. Refuses anything that could be read in two ways."""
    try:
        if ISO.fullmatch(text):
            iso = re.sub(r"^(.{10}).(\d):", r"\1T0\2:", text)  # spreadsheets write 9:30
            t = datetime.fromisoformat(iso.replace(" ", "T", 1).replace(" ", "").replace("Z", "+00:00"))
        elif time_format:
            t = datetime.strptime(text, time_format)
        else:
            raise ValueError
    except ValueError:
        raise InputError(f"{where}: cannot read {text!r}. Write 2026-11-14 09:30, or describe your format, "
                         'for example --time-format "%d.%m.%Y %H:%M"')
    if t.tzinfo is None:
        if zone is None:
            raise InputError(f"{where}: {text!r} has no UTC offset. Add --tz, for example --tz=+03:00")
        t = t.replace(tzinfo=zone)
        if t.utcoffset() != t.replace(fold=1).utcoffset():
            raise InputError(f"{where}: {text!r} happens twice or not at all, because the clocks change "
                             "then. Write this time with its UTC offset, for example 02:30+01:00")
    return t.astimezone(timezone.utc)


def read_log(path, declared, zone, time_format, encoding):
    """Log rows with times as minutes since the declaration (None when blank), and the columns."""
    rows, columns = read_table(path, LOG_COLUMNS, encoding)
    for r in rows:
        at = f"{path} line {r['line']}"
        if r["verifier"].casefold() in NO_DEPENDENCY:
            r["verifier"] = ""
        for field, label in TIMES.items():
            t = parse_time(r[field], f"{at}, {label}", zone, time_format) if r[field] else None
            r[field] = None if t is None else round((t - declared).total_seconds() / 60, 4)
        for field in ("rto", "rpo"):
            r[field] = minutes(r[field], f"{at}, {field}")
        for field in ("start", "up", "validated"):
            if r[field] is not None and r[field] < 0:
                raise InputError(f"{at}: {TIMES[field]} is before the declaration")
        for early, late in (("start", "up"), ("up", "validated"), ("start", "validated")):
            if None not in (r[early], r[late]) and r[late] < r[early]:
                raise InputError(f"{at}: {TIMES[late]} is before {TIMES[early]}")
        if r["copy"] is not None and r["copy"] > 0:
            raise InputError(f"{at}: Last good copy is later than the declaration")
    twice = lookalikes(rows)
    if twice:
        raise InputError(f"{path}: {twice[0]} Use one row per system and one log per test")
    return rows, columns


def not_read(rows, files):
    """Missing columns that the result rests on, in sentences. `files` is [(name, columns)], the log first.

    A target may stand in the log or in the system list. If it has no value anywhere, a file without the
    column blocks the result when no file has it, or when that file has headings nobody read.
    """
    out = [f"No '{label}' column was found in {files[0][0]}, so {effect}"
           for field, label, effect in NEEDED if field not in files[0][1].found]
    for field, label, what in TARGETS:
        lacking = [(name, c) for name, c in files if field not in c.found]
        if any(r[field] is not None for r in rows) or not lacking:
            continue
        if len(lacking) == len(files) or any(c.unused for _, c in lacking):
            out.append(f"No '{label}' column was found in {' or '.join(name for name, _ in lacking)}, "
                       f"so no {what} was checked")
    return out


def add_plan(rows, systems, notes):
    """Take targets and checks from the system list and add systems the log does not mention."""
    twice, loop = lookalikes(systems), find_loop(graph(systems))
    if twice or loop:
        raise InputError("--systems: " + (twice[0] if twice else "loop: " + " needs ".join(loop))
                         + " Correct the list with dr_order.py first")
    plan, logged = {s["name"]: s for s in systems}, {r["name"] for r in rows}
    for r in rows:
        s = plan.get(r["name"])
        if not s:
            hint = suggestion(r["name"], [n for n in plan if n not in logged])
            if hint:
                raise InputError(f"log line {r['line']}: '{r['name']}' is not in the system list.{hint}")
            notes.append(f"{r['name']} is in the log but not in the system list.")
            continue
        r["check"] = s["check"]
        for field, label in (("rto", "recovery target"), ("rpo", "data loss target")):
            if None not in (r[field], s[field]) and r[field] != s[field]:
                notes.append(f"{r['name']}: the log says {label} {r[field]:g} min, the system list says "
                             f"{s[field]:g} min. The system list is used.")
            r[field] = r[field] if s[field] is None else s[field]
    for s, host in unlisted_hosts(systems):
        notes.append(f"{s['name']} runs on host {host}, which is not in the system list; "
                     f"waiting times do not include it.{suggestion(host, set(plan) - {s['name']})}")
    for s in systems:
        for d in s["deps"]:
            if d not in plan:
                hint = suggestion(d, set(plan) - {s["name"]})
                if hint or "," in d:
                    raise InputError(f"--systems: '{s['name']}' depends on '{d}', which is not in the list."
                                     f"{hint or ' Separate names with a semicolon.'} Correct the list with dr_order.py first")
                notes.append(f"{s['name']} depends on {d}, which is not in the system list; "
                             "waiting times do not include it.")
        if s["name"] not in logged:
            rows.append(dict.fromkeys(LOG_COLUMNS, None) | {
                "name": s["name"], "rto": s["rto"], "rpo": s["rpo"], "verifier": s["verifier"],
                "result": "", "evidence": "", "check": s["check"], "absent": True})


# --- judging ---------------------------------------------------------------

def judge(r, has_result=True):
    """Set 'why' (reasons it is not confirmed), 'rto_result', 'loss' and 'rpo_result'.

    `has_result` is false when the log has no 'Result' column: then a blank does not mean passed.
    """
    result, why = r["result"].casefold(), []
    failed = result in FAILED
    if r.get("absent"):
        why.append("not in the log")
    elif result not in PASSED:
        why.append(f"recorded as '{r['result']}'")
    if not r.get("absent"):
        if r["up"] is None:
            why.append("no end time")
        if r["validated"] is None:
            why.append("no validation" if r["up"] is None else "came up, but nobody validated it")
        elif not r["verifier"]:
            why.append(NO_VERIFIER)
        if not has_result:
            why.append(NO_RESULT)
    r["why"], r["failed"] = why, failed
    reached = ready_time(r)
    late = r["rto"] is not None and reached is not None and reached > r["rto"]
    r["rto_result"] = ("Failed" if failed else "Missed" if late else "Not confirmed" if why
                       else "No target" if r["rto"] is None else "Met")
    r["loss"] = None if r["copy"] is None else -r["copy"]
    r["rpo_result"] = ("No target" if r["rpo"] is None else "Not measured" if r["loss"] is None
                       else "Missed" if r["loss"] > r["rpo"] else "Not confirmed" if why else "Met")


def verdict(rows, unread=()):
    """(exit code, sentence). `unread` comes from not_read()."""
    missed = [f"{r['name']} missed its {num(r['rto'])} min recovery target by {over(r)} min"
              for r in rows if r["rto_result"] == "Missed"]
    missed += [f"{r['name']} failed" for r in rows if r["failed"]]
    missed += [f"{r['name']} missed its {num(r['rpo'])} min data loss target by {num(r['loss'] - r['rpo'])} min"
               for r in rows if r["rpo_result"] == "Missed"]
    open_ = [r["name"] for r in rows if (r["why"] and not r["failed"]) or r["rpo_result"] == "Not measured"]
    parts = []
    if missed:
        parts.append("; ".join(missed))
    if open_:
        parts.append("not proven: " + ", ".join(open_))
    targets = any(r["rto"] is not None or r["rpo"] is not None for r in rows)
    if not rows:
        parts.append("not proven: the log has no systems in it")
    elif not targets:
        parts.append("not proven: no targets are set, so nothing can be met")
    unnamed = [r["name"] for r in rows if NO_VERIFIER in r["why"]]
    if unnamed:
        parts.append("Validated, but no verifier named: " + ", ".join(unnamed))
    if not missed and not open_ and targets and not unread:
        unset = [f" No {what} is set, so none was checked." for field, _, what in TARGETS
                 if all(r[field] is None for r in rows)]
        return 0, "All targets were met and every system was validated." + "".join(unset)
    if unread and not missed and not open_ and targets:
        parts.append("not proven")
    parts += unread
    text = ". ".join(p[0].upper() + p[1:] for p in parts) + "."
    return (1 if missed else 2), text


def over(r):
    """Minutes over target as text. Without a validation the real figure can only be higher."""
    return ("at least " if r["validated"] is None else "") + num(ready_time(r) - r["rto"])


def ready_time(r):
    """When dependents could go on: validated, or up if nobody validated it."""
    return r["validated"] if r["validated"] is not None else r["up"]


def timeline(rows, systems, change=None):
    """name -> finish, waited, slowest dependency. With `change` (name -> minutes), recalculated.

    Each step keeps its measured length and its measured gap after its slowest dependency. If it
    started before that dependency was ready, moving the dependency tells little about it: it never
    starts before the declaration, and it and everything after it are marked 'uncertain'.
    """
    by_name = {r["name"]: r for r in rows}
    deps = {n: [d for d in ds if d in by_name] for n, ds in graph(systems).items() if n in by_name}
    out = {}
    for name in TopologicalSorter(deps).static_order():
        r, before = by_name[name], deps.get(name, [])
        measured, done = [ready_time(by_name[d]) for d in before], ready_time(r)
        if None in (r["start"], done) or None in measured:
            out[name] = {"finish": None, "waited": None, "after": None, "uncertain": False}
            continue
        waited = r["start"] - max(measured, default=0)
        length = (change or {}).get(name, done - r["start"])
        new = [out[d]["finish"] for d in before]
        finish = None if None in new else round(max(max(new, default=0) + waited, 0) + length, 4)
        moved = finish is not None and (max(new, default=0) != max(measured, default=0) or name in (change or {}))
        after = max(before, key=lambda d: ready_time(by_name[d]), default=None)
        out[name] = {"finish": finish, "waited": round(waited, 4), "after": after,
                     "uncertain": (waited < 0 and moved) or any(out[d]["uncertain"] for d in before)}
    return out


def path_to(name, line, by_name):
    """The steps that set the time for one system, first to last, as text."""
    steps = []
    while name is not None and line.get(name, {}).get("waited") is not None:
        r, waited = by_name[name], line[name]["waited"]
        text = f"{name} {num(ready_time(r) - r['start'])}"
        if waited > 0:
            text += f" (after waiting {num(waited)})"
        elif waited < 0:
            text += f" (started {num(-waited)} early)"
        steps.insert(0, text)
        name = line[name]["after"]
    if name is not None and steps:
        steps.insert(0, "(earlier steps not measured)")
    return " > ".join(steps)


def parse_changes(items, rows, systems):
    known, out = {r["name"]: r for r in rows}, {}
    listed = {s["name"] for s in systems}
    for item in items:
        name, eq, value = (p.strip() for p in item.rpartition("="))
        if not eq or not value:
            raise InputError(f'--what-if {item!r}: write it as "System name=minutes"')
        if name not in known or name not in listed:
            raise InputError(f"--what-if: '{name}' must be in the log and in the system list."
                             + suggestion(name, known))
        if None in (known[name]["start"], ready_time(known[name])):
            raise InputError(f"--what-if: '{name}' has no start or end time in the log, so nothing can be calculated")
        out[name] = minutes(value, "--what-if")
    return out


# --- output ----------------------------------------------------------------

def num(value):
    return "" if value is None else f"{round(value, 2):g}"


def difference(r):
    if r["rto_result"] == "Missed":
        return f"{over(r)} over"
    if None in (r["validated"], r["rto"]):
        return ""
    gap = r["validated"] - r["rto"]
    return f"{num(gap)} over" if gap > 0 else f"{num(-gap)} under"


def log_gaps(rows, line):
    """Weak spots in the record that do not change a result but that an auditor will ask about."""
    out = []
    for r in rows:
        last = max((r[f] for f in ("start", "up", "validated") if r[f] is not None), default=None)
        missing = [f for f in ("verifier", "evidence") if r["validated"] is not None and not r[f]]
        if missing:
            out.append(f"{r['name']}: validated, but no {' and no '.join(missing)} recorded.")
        if r["start"] is None and not r.get("absent"):
            out.append(f"{r['name']}: no start time.")
        if None not in (last, r["entered"]):
            if r["entered"] - last > LATE_ENTRY_MINUTES:
                out.append(f"{r['name']}: late entry, written {num(r['entered'] - last)} min after the event.")
            elif r["entered"] < last:
                out.append(f"{r['name']}: 'Entered at' is before the last time in the row.")
        if (line.get(r["name"], {}).get("waited") or 0) < 0:
            out.append(f"{r['name']}: started before {line[r['name']]['after']} was ready.")
    return out


def what_if_rows(rows, new):
    out = []
    for r in rows:
        before, after = ready_time(r), new.get(r["name"], {}).get("finish")
        if after is None:
            result = "Cannot be calculated"
        elif r["why"]:
            result = "Still not confirmed"
        elif r["rto"] is None:
            result = "No target"
        elif new[r["name"]]["uncertain"]:
            result = "Not certain, because of an early start"
        elif after <= r["rto"]:
            result = "Would meet the target"
        else:
            result = "Would still miss the target" if r["rto_result"] == "Missed" else "Would miss the target"
        out.append((r["name"], num(r["rto"]) or "none", num(before), num(after), result))
    return out


def next_step(r):
    """What to do about a system that is not confirmed and did not fail."""
    if set(r["why"]) <= set(ON_PAPER):
        return "; ".join(ON_PAPER[w] for w in r["why"])
    return f"repeat the check with {r['verifier']}" if r["verifier"] else "name a verifier and repeat the check"


def build(rows, systems, changes, notes, linked=True):
    """All report sections as (heading, intro, header, table rows, bullet lines).

    `linked` is false when the system list has no 'Depends on' column: then no waiting time is known.
    """
    line = timeline(rows, systems) if systems and linked else {}
    by_name = {r["name"]: r for r in rows}
    missed = [r for r in rows if r["rto_result"] == "Missed"]
    good, bad = [r for r in rows if not r["why"]], [r for r in rows if r["why"]]
    sections = [("What was confirmed", "", ("System", "What was shown to work", "Verifier", "Evidence"),
                 [(r["name"], r.get("check") or "Not described", r["verifier"] or "Not recorded",
                   r["evidence"] or "Not recorded") for r in good], [] if good else ["Nothing."]),
                ("What was NOT confirmed", "", ("System", "What happened", "Effect in a real disaster"),
                 [(r["name"], "; ".join(r["why"]), "") for r in bad],
                 [] if bad else ["Nothing recorded as not confirmed." if rows else "The log is empty."]),
                ("Recovery time against target", "Minutes after the declaration. \"Usable\" is the time the "
                 "business check passed.", ("System", "Target", "Up", "Usable", "Difference", "Result"),
                 [(r["name"], num(r["rto"]) or "none", num(r["up"]) or "not measured",
                   num(r["validated"]) or "not confirmed", difference(r),
                   r["rto_result"]) for r in rows],
                 [f"What set the time for {r['name']}: {path_to(r['name'], line, by_name)}."
                  for r in missed if path_to(r["name"], line, by_name)]),
                ("Data loss against target", "Minutes between the last good copy and the declaration.",
                 ("System", "Target", "Measured", "Result"),
                 [(r["name"], num(r["rpo"]) or "none", num(r["loss"]) or "not measured", r["rpo_result"])
                  for r in rows], [])]
    spans = []
    for r in rows:
        length = lambda a, b: "not measured" if None in (r[a], r[b]) else num(r[b] - r[a])
        waited = line.get(r["name"], {}).get("waited")
        spans.append((r["name"],) + (("not known" if waited is None else num(max(waited, 0)),) if systems else ())
                     + (length("start", "up"), length("up", "validated")))
    sections.append(("Where the time went", "Minutes.", ("System",) + (("Waiting after its dependencies were ready",)
                     if systems else ()) + ("Recovery work", "Business check"), spans, []))
    actions = []
    if changes:
        new = timeline(rows, systems, changes)
        results = what_if_rows(rows, new)
        broken = [row for row in results if row[-1] == "Would miss the target"]
        remarks = [f"{n} started before {line[n]['after']} was ready, so its calculated time, and that of every "
                   "system after it, is not certain." for n in new if new[n]["uncertain"] and line[n]["waited"] < 0]
        if broken:
            remarks.append("This change would break a target that was met: "
                           + ", ".join(f"{row[0]}, {row[3]} min against {row[1]}" for row in broken) + ".")
        said = "; ".join(f"{n} takes {num(m)} min instead of "
                         f"{num(ready_time(by_name[n]) - by_name[n]['start'])}" for n, m in changes.items())
        sections.append(("What if", f"Calculated, not tested: {said}. All other steps keep their measured "
                         "length.", ("System", "Target", "Measured", "Calculated", "Result"),
                         results, remarks))
        would_meet = {row[0] for row in results if row[-1] == "Would meet the target"}
        fixed = [r for r in missed if r["name"] in would_meet]
        if fixed:
            actions.append((f"Decide whether to make this change: {said}. By calculation "
                            + ", ".join(f"{r['name']} would be usable after {num(new[r['name']]['finish'])} min"
                                        for r in fixed) + "."
                            + (f" {', '.join(row[0] for row in broken)} would then miss its target." if broken else "")
                            + " Repeat the test to prove it.", "", ""))
            missed = [r for r in missed if r not in fixed]
    actions += [(f"{r['name']}: shorten its path by at least {over(r).removeprefix('at least ')} min, or have the business accept "
                 "a longer target", "", "") for r in missed]
    actions += [(f"{r['name']}: find the cause of the failure, correct it and test again", "", "")
                for r in rows if r["failed"]]
    actions += [(f"{r['name']}: {next_step(r)}", "", "") for r in bad if not r["failed"]]
    actions += [(f"{r['name']}: data loss was above target; copy more often, or change the target", "", "")
                for r in rows if r["rpo_result"] == "Missed"]
    actions += [(f"{r['name']}: record the time of the last good copy in the next test", "", "")
                for r in rows if r["rpo_result"] == "Not measured"]
    sections.append(("Actions", "Give each action one owner and a date.", ("Action", "Owner", "Date"), actions,
                     [] if actions else ["None from the log."]))
    gaps = notes + log_gaps(rows, line)
    if gaps:
        sections.append(("Gaps in the log", "", (), [], gaps))
    return sections


def render(title, declared_text, log_name, sentence, sections, markdown, remarks=()):
    if markdown:
        out = [f"# {title}", "", f"**Result: {sentence}**", ""]
        out += [" ".join(remarks), ""] if remarks else []
        out += [f"Disaster declared: {declared_text}. "
               f"Made by dr_report.py from {log_name}. The report is only as true as the log."]
        for heading, intro, header, rows, bullets in sections:
            out += ["", f"## {heading}"] + (["", intro] if intro else [])
            out += [""] + table(header, rows) if rows else []
            out += [""] + [f"- {b}" for b in bullets] if bullets else []
        return "\n".join(out)
    out = [f"RESULT: {sentence}", *remarks, f"Declared: {declared_text}"]
    for heading, intro, header, rows, bullets in sections:
        out += ["", heading + (f" ({intro.rstrip('.')})" if intro else "")]
        if rows:
            grid = [header] + rows
            widths = [max(len(str(r[i])) for r in grid) for i in range(len(header))]
            out += ["  " + "  ".join(str(c).ljust(w) for c, w in zip(r, widths)).rstrip() for r in grid]
        out += [f"  - {b}" for b in bullets]
    return "\n".join(out)


def main(argv=None):
    use_utf8()
    ap = Parser(description="Recovery time and data loss achieved in a test, against target.",
                epilog="Exit codes: 0 all met and validated, 1 missed or failed, 2 not proven, 3 input error.")
    ap.add_argument("log", help="CSV time log, one row per system")
    ap.add_argument("--declared", required=True, help="when the disaster was declared, e.g. 2026-11-14T09:00")
    ap.add_argument("--tz", help="time zone of times written without an offset: Europe/Istanbul or --tz=+03:00")
    ap.add_argument("--systems", help="the CSV given to dr_order.py; explains waiting and finds systems missing "
                                      "from the log")
    ap.add_argument("--what-if", action="append", default=[], metavar="NAME=MIN",
                    help="recalculate with another length for one step (repeatable; needs --systems)")
    ap.add_argument("--time-format", help='for logs saved by a spreadsheet, e.g. "%%d.%%m.%%Y %%H:%%M"')
    ap.add_argument("--encoding", default="utf-8-sig", help="for files that are not UTF-8, for example cp1254")
    ap.add_argument("--title", default="Disaster recovery test report")
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--output", metavar="FILE", help="write a new file instead of printing")
    a = ap.parse_args(argv)
    if a.what_if and not a.systems:
        ap.error("--what-if needs --systems, because the calculation follows the dependencies")
    try:
        zone, notes = parse_zone(a.tz) if a.tz else None, []
        declared = parse_time(a.declared, "--declared", zone)
        rows, log_columns = read_log(a.log, declared, zone, a.time_format, a.encoding)
        files, systems, remarks, linked = [(Path(a.log).name, log_columns)], [], [], True
        if a.systems:
            systems, columns = read_systems(a.systems, a.encoding)
            files.append((Path(a.systems).name, columns))
            add_plan(rows, systems, notes)
            linked = "depends" in columns.found
        if not linked:
            missing = f"No 'Depends on' column was found in {files[1][0]}, so "
            if a.what_if:
                raise InputError(f"--what-if: {missing}nothing can be calculated")
            remarks.append(missing + "waiting times are not known.")
        unused = [f"{', '.join(c.unused)} ({name})" for name, c in files if c.unused]
        if unused:
            remarks.append(f"Columns not used: {', '.join(unused)}.")
        for r in rows:
            judge(r, "result" in log_columns.found)
        sections = build(rows, systems, parse_changes(a.what_if, rows, systems), notes, linked)
        code, sentence = verdict(rows, not_read(rows, files))
        when = a.declared.replace("T", " ") + (f" ({a.tz})" if a.tz else "")
        if a.output:
            print("\n".join([f"RESULT: {sentence}", *remarks]))
        emit(render(a.title, when, Path(a.log).name, sentence, sections, a.markdown, remarks), a.output)
        return code
    except (InputError, OSError) as e:
        sys.stderr.write(f"error: {e}\n")
        return INPUT_ERROR


if __name__ == "__main__":
    sys.exit(main())
