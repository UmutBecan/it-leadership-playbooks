#!/usr/bin/env python3
"""Work out start-up and shutdown order from a list of systems and what each depends on.

    python dr_order.py sample-systems.csv
    python dr_order.py sample-systems.csv --shutdown
    python dr_order.py sample-systems.csv --markdown --output startup-order.md
    python dr_order.py sample-systems.csv --log-template --output dr-log.csv

Reads one CSV file. Starts and stops nothing and uses no network. Standard library, Python 3.10+.
Exit codes: 0 valid order, 1 valid order with gaps in the plan, 2 no valid order
(a loop or an unknown name), 3 input or usage error.
"""
import argparse
import csv
import difflib
import io
import re
import sys
import unicodedata
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import NamedTuple

INPUT_ERROR = 3
NO_DEPENDENCY = {"", "-", "none", "n/a"}
SYSTEM_COLUMNS = {
    "name": ("system", "name", "vm", "vm name", "server", "hostname"),
    "depends": ("depends on", "dependencies", "requires"),
    "minutes": ("start minutes", "boot time", "planned minutes"),
    "check": ("working means", "check"),
    "owner": ("owner",),
    "host": ("host",),
    "verifier": ("verifier",),
    "rto": ("target time to recover (rto)", "rto"),
    "rpo": ("target data loss (rpo)", "rpo"),
}
LOG_HEADER = ("System", "Planned minutes", "Target time to recover (RTO)", "Target data loss (RPO)",
              "Actual start", "Actual end", "Validated", "Last good copy", "Verifier", "Result",
              "Evidence", "Entered at")


class InputError(Exception):
    """Bad input (shown to the user, not a crash)."""


class Columns(NamedTuple):
    """What the header of a file held: the fields that were found, and the headings nobody read."""
    delimiter: str
    found: frozenset
    unused: list


# --- reading ---------------------------------------------------------------

def decode(path, data, encoding):
    """UTF-8 first, `encoding` only if that fails: one command may read files saved differently."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):  # what '>' writes in Windows PowerShell 5.1
        encoding = "utf-16"
    elif b"\0" not in data:  # zero bytes: UTF-16 without a mark
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    try:
        return data.decode(encoding)
    except (UnicodeDecodeError, LookupError) as e:
        raise InputError(f"{path}: cannot be read as {encoding}. Save it as UTF-8, or name its "
                         f"encoding, for example --encoding cp1254 ({e})")


def read_table(path, columns, encoding="utf-8-sig"):
    """Read a comma, semicolon or tab separated file. Returns (rows, Columns).

    Each row maps the field names in `columns` to text, plus 'line'. Fields without a column are ''.
    """
    text = decode(path, Path(path).read_bytes(), encoding)
    first = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=lambda d: len(next(csv.reader([first], delimiter=d), [])))
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    headings = [" ".join(h.split()) for h in next(reader, [])]
    header = [" ".join(h.replace('"', "").split()).casefold() for h in headings]
    where = {}
    for field, names in columns.items():
        found = [i for i, h in enumerate(header) if h in names]
        if len(found) > 1:
            raise InputError(f"{path}: columns {' and '.join(repr(header[i]) for i in found)} mean the "
                             "same thing here; rename or remove one")
        if found:
            where[field] = found[0]
    if "name" not in where:
        raise InputError(f"{path}: no column with the system name; use one of: "
                         + ", ".join(columns["name"]))
    rows, filled = [], set()
    try:
        for cells in reader:
            if not any(c.strip() for c in cells):
                continue
            line = reader.line_num
            if len(cells) > len(header) and any(c.strip() for c in cells[len(header):]):
                raise InputError(f"{path} line {line}: more cells than the header has. Put quotes "
                                 f"around a cell that contains {delimiter!r}")
            row = {f: " ".join(cells[where[f]].split()) if f in where and where[f] < len(cells) else ""
                   for f in columns}
            if not row["name"]:
                raise InputError(f"{path} line {line}: the system name is empty")
            rows.append(dict(row, line=line))
            filled.update(i for i, c in enumerate(cells) if c.strip())
    except csv.Error as e:
        raise InputError(f"{path} line {reader.line_num}: {e}")
    unused = [f"'{h}'" if h else f"column {i + 1} (no heading)" for i, h in enumerate(headings)
              if i not in where.values() and (h or i in filled)]
    return rows, Columns(delimiter, frozenset(where), unused)


def minutes(text, where):
    """'240', '90 min', '4h' or '0.5d' as minutes; blank, '-', 'n/a' or 'none' is None (unknown), never zero."""
    if not text or text.casefold() in ("-", "n/a", "none"):
        return None
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(m|min|minutes?|h|hours?|d|days?)?", text.casefold())
    if not m:
        raise InputError(f"{where}: {text!r} is not a time; write minutes, or 4h, or 0.5d")
    return round(float(m.group(1)) * {"h": 60, "d": 1440}.get((m.group(2) or "m")[0], 1), 4)


def read_systems(path, encoding="utf-8-sig"):
    rows, columns = read_table(path, SYSTEM_COLUMNS, encoding)
    if not rows:
        raise InputError(f"{path}: no systems listed")
    names = {r["name"] for r in rows}
    for r in rows:
        at = f"{path} line {r['line']}"
        for field in ("minutes", "rto", "rpo"):
            r[field] = minutes(r[field], f"{at}, {field}")
        parts = (p.strip() for p in re.split(r"[;|]", r["depends"]))
        r["deps"] = list(dict.fromkeys(p for p in parts if p.casefold() not in NO_DEPENDENCY))
        if r["host"].casefold() in NO_DEPENDENCY:
            r["host"] = ""
        if r["host"] in names and r["host"] not in r["deps"]:
            r["deps"].append(r["host"])  # a virtual machine needs its host
    return rows, columns


# --- checking --------------------------------------------------------------

def loose(name):
    """Key for 'did you mean': ignores case, spaces and the Turkish dotted and dotless i."""
    name = re.sub("[I\u0130\u0131]", "i", unicodedata.normalize("NFKC", name))
    return "".join(name.split()).casefold()


def same(a, b):
    """True if two names differ only in case, spaces or punctuation."""
    return re.sub(r"[\W_]", "", loose(a)) == re.sub(r"[\W_]", "", loose(b))


def suggestion(name, names):
    """' Did you mean X?' or ''. Suggests only; nothing is ever matched by likeness."""
    by_key = {loose(n): n for n in names}
    near = difflib.get_close_matches(loose(name), by_key, n=1, cutoff=0.75)
    return f" Did you mean '{by_key[near[0]]}'?" if near else ""


def lookalikes(rows):
    """Problems for rows that name the same system twice, or nearly so."""
    seen, out = {}, []
    for r in rows:
        first = seen.setdefault(loose(r["name"]), r)
        if first is not r:
            out.append(f"Line {r['line']}: '{r['name']}' looks like the same system as "
                       f"'{first['name']}' on line {first['line']}.")
    return out


def find_loop(deps):
    """One loop as a list of names, each depending on the next, or None."""
    try:
        TopologicalSorter(deps).prepare()
    except CycleError as e:
        return e.args[1][::-1]
    return None


def problems(systems, assumed=()):
    """Everything that makes an order impossible."""
    names = {s["name"] for s in systems}
    out = lookalikes(systems)
    out += [f"'{a}' is given to --assume-running but is also in the list." for a in assumed if a in names]
    out += [f"'{a}' is given to --assume-running but looks like '{n}' in the list. Use the name from the list."
            for a in assumed if a not in names for n in sorted(names) if same(a, n)]
    for s in systems:
        for d in s["deps"]:
            if d not in names and d not in assumed:
                hint = suggestion(d, names) or (" Separate several names with ; or |." if "," in d else "")
                out.append(f"Line {s['line']}: '{s['name']}' depends on '{d}', which is not in the list.{hint}")
    for s, host in unlisted_hosts(systems, assumed):
        hint = suggestion(host, names - {s["name"]})
        if hint:
            other = ("" if any(same(host, n) for n in names) else
                     f" If it is another host that already runs, add --assume-running \"{host}\".")
            out.append(f"Line {s['line']}: '{s['name']}' runs on host '{host}', which is not in the list.{hint}{other}")
    loop = find_loop(graph(systems))
    if loop:
        out.append("Loop: " + " needs ".join(loop) + ". Nothing in it can start first. "
                   "There may be more loops; fix this one and run again.")
    return out


def unlisted_hosts(systems, assumed=()):
    """(system, host) where the host is not in the list, so the order cannot include it."""
    names = {s["name"] for s in systems}.union(assumed)
    return [(s, s["host"]) for s in systems if s["host"] and s["host"] not in names and s["host"] not in s["deps"]]


def graph(systems):
    """name -> dependencies that are themselves in the list."""
    names = {s["name"] for s in systems}
    return {s["name"]: [d for d in s["deps"] if d in names] for s in systems}


def waves(deps, max_parallel=None):
    """Groups that can start together; every dependency is in an earlier group. Keeps list order."""
    position = {n: i for i, n in enumerate(deps)}
    sorter, out = TopologicalSorter(deps), []
    sorter.prepare()
    while sorter.is_active():
        ready = sorted(sorter.get_ready(), key=position.get)
        size = max_parallel or len(ready)
        out += [ready[i:i + size] for i in range(0, len(ready), size)]
        sorter.done(*ready)
    return out


def chains(systems):
    """name -> longest chain that ends there: path, minutes (known ones only), what is unknown."""
    by_name, deps, out = {s["name"]: s for s in systems}, graph(systems), {}
    for name in TopologicalSorter(deps).static_order():
        before = [out[d] for d in deps[name]]
        longest = max(before, key=lambda c: c["minutes"], default={"path": [], "minutes": 0})
        own = by_name[name]["minutes"]
        out[name] = {"path": longest["path"] + [name],
                     "minutes": round(longest["minutes"] + (own or 0), 4),
                     "needs": {name}.union(*(c["needs"] for c in before)),
                     "unknown": {name if own is None else None}.union(*(c["unknown"] for c in before)) - {None}}
    return out


def wave_times(systems, order):
    """name -> minutes and what is unknown, if each wave waits for the whole wave before it."""
    by_name, out, elapsed, unknown = {s["name"]: s for s in systems}, {}, 0, set()
    for wave in order:
        own = {n: by_name[n]["minutes"] for n in wave}
        for n in wave:
            out[n] = {"minutes": round(elapsed + (own[n] or 0), 4),
                      "unknown": unknown | ({n} if own[n] is None else set())}
        elapsed += max(m or 0 for m in own.values())
        unknown = unknown | {n for n in wave if own[n] is None}
    return out


def not_read(systems, columns):
    """What the order or its target check rests on but the file did not give, in sentences."""
    out = []
    if "depends" not in columns.found:
        out.append("No 'Depends on' column was found, so no dependency was read from it.")
    if "rto" not in columns.found:
        out.append("No 'RTO' column was found, so no recovery target was checked.")
    elif all(s["rto"] is None for s in systems):
        out.append("No system has a recovery target, so none was checked.")
    return out


def not_used(columns):
    """One line that names every heading this script does not know, or nothing."""
    return [f"Columns not used: {', '.join(columns.unused)}."] if columns.unused else []


def gaps(systems, chain, assumed=(), timed=None, limit=None):
    """What is missing from the plan, in sentences. `timed` is given when --max-parallel sets the times."""
    out = []
    for field, label in (("owner", "No owner"), ("check", "No check that proves it works"),
                         ("verifier", "No verifier")):
        missing = [s["name"] for s in systems if not s[field]]
        if missing:
            out.append(f"{label}: {', '.join(missing)}.")
    on_host = {}
    for s, host in unlisted_hosts(systems, assumed):
        on_host.setdefault(host, []).append(s["name"])
    out += [f"Host '{host}' is not in the list, so it is not part of this order. It runs: {', '.join(names)}."
            for host, names in on_host.items()]
    for s in systems:
        c = (timed or chain)[s["name"]]
        if s["rto"] is None:
            continue
        if timed and c["minutes"] > s["rto"]:
            out.append(f"{s['name']}: the target of {s['rto']:g} min cannot be met in this order, with at most "
                       f"{limit} at a time. It is usable after {c['minutes']:g} min at the earliest.")
        elif c["minutes"] > s["rto"]:
            out.append(f"{s['name']}: the target of {s['rto']:g} min cannot be met. Its chain needs at "
                       f"least {c['minutes']:g} min: {' > '.join(c['path'])}.")
        elif c["unknown"]:
            out.append(f"{s['name']}: the target of {s['rto']:g} min cannot be checked. Minutes are "
                       f"missing for: {', '.join(x['name'] for x in systems if x['name'] in c['unknown'])}.")
    return out


# --- output ----------------------------------------------------------------

def shown(value):
    return "unknown" if value is None else f"{value:g} min"


def cell(text):
    return str(text).replace("|", "\\|")


def table(header, rows):
    line = lambda cells: "| " + " | ".join(cell(c) for c in cells) + " |"
    return [line(header), "|" + "---|" * len(header)] + [line(r) for r in rows]


def facts(systems, chain, assumed, timed=None, linked=True):
    """Longest chain, spare time against each target, shared dependencies.

    Without a 'Depends on' column (`linked` false) no chain is known, so no spare time is shown.
    """
    top = max(chain.values(), key=lambda c: c["minutes"])
    unknown = [s["name"] for s in systems if s["minutes"] is None]
    out = [f"Longest chain: {' > '.join(top['path'])}, {top['minutes']:g} min. This is a lower bound: "
           "real recovery adds waiting, decisions and repairs."] if linked else []
    if unknown:
        out.append(f"INCOMPLETE: minutes are unknown for {', '.join(unknown)}; the real total is higher.")
    for s in systems:
        c = (timed or chain)[s["name"]]
        if linked and s["rto"] is not None and not c["unknown"] and c["minutes"] <= s["rto"]:
            needs = f"usable after {c['minutes']:g} min in this order" if timed else f"chain {c['minutes']:g} min"
            out.append(f"{s['name']}: target {s['rto']:g} min, {needs}, "
                       f"{s['rto'] - c['minutes']:g} min to spare on paper.")
    used = {s["name"]: sum(s["name"] in c["needs"] for c in chain.values()) - 1 for s in systems}
    for name in sorted(used, key=used.get, reverse=True)[:3]:
        if used[name] >= 2:
            out.append(f"{name}: {used[name]} of the {len(systems) - 1} other systems need it, directly or not.")
    if assumed:
        out.append("Assumed to be running already, not checked: " + ", ".join(assumed) + ".")
    return out


def verdict(gap_list, columns):
    if not gap_list:
        return "VALID, no gaps found"
    state = "VALID" if "depends" in columns.found else "INCOMPLETE, dependencies not read"
    return f"{state}, with {len(gap_list)} gap(s) in the plan"


def render(systems, order, chain, gap_list, assumed, shutdown, markdown, columns, timed=None):
    by_name = {s["name"]: s for s in systems}
    state, linked = verdict(gap_list, columns), "depends" in columns.found
    top = not_read(systems, columns) + not_used(columns)
    title = "Shutdown order" if shutdown else "Start-up order"
    if timed:  # the limit holds only if the waves stay apart
        rule = ("Stop a wave only after the wave before it is down." if shutdown else
                "Start a wave only after every check in the wave before it has passed.")
    else:
        rule = ("Stop a system when everything that depends on it is down. A wave lists systems that can "
                "stop together." if shutdown else
                "Start a system when everything it depends on has passed its check. A wave lists systems "
                "that can start together.")
    if shutdown:
        order = [w[::-1] for w in order[::-1]]
    header = ("Wave", "System", "Owner") + (() if shutdown else ("Minutes", "Working means", "Verifier"))
    rows = []
    for n, wave in enumerate(order, 1):
        for s in (by_name[name] for name in wave):
            row = (n, s["name"], s["owner"] or "MISSING")
            rows.append(row if shutdown else row + (shown(s["minutes"]), s["check"] or "MISSING",
                                                    s["verifier"] or "MISSING"))
    notes = [] if shutdown else facts(systems, chain, assumed, timed, linked)
    if markdown:
        out = [f"# {title}", "", f"**Order: {state}.** {rule}", ""]
        out += [" ".join(top), ""] if top else []
        out += table(header, rows)
        for heading, items in (("Time and shared dependencies", notes), ("Gaps to close before test day", gap_list)):
            if items:
                out += ["", f"## {heading}", ""] + [f"- {i}" for i in items]
        return "\n".join(out)
    out = [f"ORDER: {state}", *top, "", f"{title}. {rule}"]
    for r in rows:
        out.append(f"  {r[0]}. {r[1]} | " + " | ".join(
            [f"owner: {r[2]}"] + ([] if shutdown else [r[3], f"check: {r[4]}"])))
    for heading, items in (("Time and shared dependencies:", notes), ("Gaps to close before test day:", gap_list)):
        if items:
            out += ["", heading] + [f"  - {i}" for i in items]
    return "\n".join(out)


def log_template(systems, order, delimiter):
    """Empty time log in start-up order, ready for dr_report.py."""
    by_name, buffer = {s["name"]: s for s in systems}, io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
    writer.writerow(LOG_HEADER)
    number = lambda v: "" if v is None else f"{v:g}"
    for s in (by_name[n] for wave in order for n in wave):
        writer.writerow([s["name"], number(s["minutes"]), number(s["rto"]), number(s["rpo"]),
                         "", "", "", "", s["verifier"], "", "", ""])
    return buffer.getvalue().rstrip("\n")


def emit(text, output):
    """Print, or write a new file. Never overwrites."""
    if not output:
        print(text)
        return
    encoding = "utf-8-sig" if str(output).lower().endswith(".csv") else "utf-8"  # BOM: Excel needs it
    try:
        with open(output, "x", encoding=encoding, newline="\n") as f:
            f.write(text + "\n")
    except FileExistsError:
        raise InputError(f"{output} already exists; nothing was written. Choose another name")
    print(f"Written: {output}")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write(f"error: {message}\n")
        sys.exit(INPUT_ERROR)


def use_utf8():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main(argv=None):
    use_utf8()
    ap = Parser(description="Start-up and shutdown order from a list of systems and their dependencies.",
                epilog="Exit codes: 0 valid order, 1 valid with gaps, 2 no valid order, 3 input error.")
    ap.add_argument("systems", help="CSV with at least the columns System and Depends on")
    ap.add_argument("--max-parallel", type=int, metavar="N", help="start at most N systems at the same time")
    ap.add_argument("--assume-running", action="append", default=[], metavar="NAME",
                    help="a dependency outside this plan that is already running (repeatable)")
    ap.add_argument("--encoding", default="utf-8-sig", help="for files that are not UTF-8, for example cp1254")
    ap.add_argument("--output", metavar="FILE", help="write a new file instead of printing")
    ap.add_argument("--shutdown", action="store_true", help="show the shutdown order")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--markdown", action="store_true")
    g.add_argument("--log-template", action="store_true", help="empty time log (CSV) for dr_report.py")
    a = ap.parse_args(argv)
    if a.max_parallel is not None and a.max_parallel < 1:
        ap.error("--max-parallel must be 1 or more")
    if a.shutdown and a.log_template:
        ap.error("--log-template is for the start-up order; do not combine it with --shutdown")
    try:
        systems, columns = read_systems(a.systems, a.encoding)
        found = problems(systems, a.assume_running)
        if found:
            print("\n".join(["ORDER: NOT VALID, no order was made", *not_used(columns), ""] + [f"  - {p}" for p in found]))
            return 2
        limit = a.max_parallel if a.max_parallel and a.max_parallel < len(systems) else None
        order, chain = waves(graph(systems), limit), chains(systems)
        timed = wave_times(systems, order) if limit else None
        gap_list = not_read(systems, columns) + gaps(systems, chain, a.assume_running, timed, limit)
        if a.log_template:
            emit(log_template(systems, order, columns.delimiter), a.output)
            for item in [f"gap: {g}" for g in gap_list] + not_used(columns):
                sys.stderr.write(item + "\n")
        else:
            text = render(systems, order, chain, gap_list, a.assume_running, a.shutdown, a.markdown, columns, timed)
            emit(text, a.output)
            if a.output:
                print("\n".join([f"ORDER: {verdict(gap_list, columns)}", *not_read(systems, columns),
                                 *not_used(columns)]))
        return 1 if gap_list else 0
    except (InputError, OSError) as e:
        sys.stderr.write(f"error: {e}\n")
        return INPUT_ERROR


if __name__ == "__main__":
    sys.exit(main())
