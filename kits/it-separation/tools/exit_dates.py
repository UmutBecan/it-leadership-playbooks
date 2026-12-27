#!/usr/bin/env python3
"""Work out when each service can leave the seller in an IT separation.

Reads a service register (CSV) and follows the dependencies between services:
a service cannot be validated before everything it depends on is ready.
Standard library only (Python 3.10+). Reads one file, writes nothing.

    python exit_dates.py ../example-service-register.csv --as-of 2027-03-22
    python exit_dates.py ../example-service-register.csv --as-of 2027-03-22 \\
        --slip "Identity=21" --keep-date-cost 9000

A general calculation, not legal advice. Your agreement decides how notice
and extension months are counted.

Exit codes: 0 every service leaves in time, 1 at least one is late,
2 nothing is late but a ready date is missing, 3 input or usage error.
"""
import argparse
import calendar
import csv
import json
import re
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from graphlib import CycleError, TopologicalSorter

INPUT_ERROR = 3
REQUIRED = ("service", "ready_date", "validation_days")
OPTIONAL = ("depends_on", "transition_end", "notice_days", "monthly_cost",
            "surcharge_pct", "min_extension_months")
NOT_NEEDED, ASK, PASSED, NO_NOTICE = (
    "Not needed", "Ask by this date", "Notice date passed", "Notice days missing")


class RegisterError(Exception):
    """Bad input (shown to the user, not a crash)."""


def key_of(name):
    return " ".join((name or "").split()).casefold()


def parse_date(text, label):
    """ISO dates only: 03/04/2027 means different days in different countries."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            raise ValueError
        value = date.fromisoformat(text)
    except ValueError:
        raise RegisterError(f"{label}: write the date as YYYY-MM-DD, got {text!r}")
    if not 2000 <= value.year <= 2199:
        raise RegisterError(f"{label}: year out of range: {text}")
    return value


def parse_whole(text, label, default=None, minimum=0):
    text = (text or "").strip()
    if not text:
        return default
    if not re.fullmatch(r"\d{1,4}", text) or int(text) < minimum:
        raise RegisterError(f"{label}: must be a whole number of at least {minimum}, got {text!r}")
    return int(text)


def parse_amount(text, label, default=None):
    text = (text or "").strip()
    if not text:
        return default
    try:
        if not re.fullmatch(r"\d+(\.\d+)?", text):
            raise InvalidOperation
        return Decimal(text)
    except InvalidOperation:
        raise RegisterError(f"{label}: write a plain number such as 12000 or 12000.50, got {text!r}")


def read_register(path):
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            text = f.read()
    except UnicodeDecodeError:
        raise RegisterError(f"{path}: not UTF-8 text; save it as 'CSV UTF-8'")
    header = text.split("\n", 1)[0]
    delimiter = ";" if header.count(";") > header.count(",") else ","
    reader = csv.DictReader(text.splitlines(keepends=True), delimiter=delimiter)
    reader.fieldnames = [(n or "").strip().lower() for n in reader.fieldnames or []]
    missing = [c for c in REQUIRED if c not in reader.fieldnames]
    if missing:
        raise RegisterError(f"{path}: missing column(s): {', '.join(missing)}")
    services, seen = [], {}
    for raw in reader:
        if None in raw or None in raw.values():
            raise RegisterError(f"line {reader.line_num}: number of columns differs from the header")
        if not any(v.strip() for v in raw.values()):
            continue
        row = {c: raw.get(c, "") for c in REQUIRED + OPTIONAL}
        name = " ".join(row["service"].split())
        where = f"line {reader.line_num} ({name or 'no name'})"
        key = key_of(name)
        if not key:
            raise RegisterError(f"{where}: service name is empty")
        if key in seen:
            raise RegisterError(f"{where}: same service as line {seen[key]}")
        seen[key] = reader.line_num
        services.append({
            "name": name, "key": key, "line": reader.line_num,
            "deps": list(dict.fromkeys(
                key_of(d) for d in re.split(r"[;|]", row["depends_on"]) if d.strip())),
            "ready": parse_date(row["ready_date"], f"{where} ready_date"),
            "validation": parse_whole(row["validation_days"], f"{where} validation_days", 0),
            "end": parse_date(row["transition_end"], f"{where} transition_end"),
            "notice": parse_whole(row["notice_days"], f"{where} notice_days"),
            "monthly": parse_amount(row["monthly_cost"], f"{where} monthly_cost"),
            "surcharge": parse_amount(row["surcharge_pct"].strip().rstrip("%").strip(),
                                      f"{where} surcharge_pct", Decimal(0)),
            "min_months": parse_whole(row["min_extension_months"],
                                      f"{where} min_extension_months", 1, minimum=1),
        })
    if not services:
        raise RegisterError(f"{path}: no services listed")
    for s in services:
        for d in s["deps"]:
            if d not in seen:
                raise RegisterError(f"line {s['line']} ({s['name']}): depends on {d!r}, "
                                    "which is not in the register")
    return services


def months_to_cover(end, leave):
    """Whole months after `end` needed to reach `leave`. A month-end stays a month-end."""
    if leave <= end:
        return 0
    n = (leave.year - end.year) * 12 + leave.month - end.month
    last = calendar.monthrange(end.year, end.month)[1]
    if end.day == last:
        return n
    anniversary = min(end.day, calendar.monthrange(leave.year, leave.month)[1])
    return n + (leave.day > anniversary)


def calculate(services, as_of, slip=None):
    """One result per service, in register order. `slip` is (service name, days) or None."""
    by_key = {s["key"]: s for s in services}
    own = {s["key"]: s["ready"] for s in services}
    if slip:
        key = key_of(slip[0])
        if key not in own:
            raise RegisterError(f"--slip: {slip[0]!r} is not in the register")
        if own[key] is None:
            raise RegisterError(f"--slip: {by_key[key]['name']} has no ready date to move")
        own[key] += timedelta(days=slip[1])
    try:
        order = list(TopologicalSorter({s["key"]: s["deps"] for s in services}).static_order())
    except CycleError as e:
        loop = " -> ".join(by_key[k]["name"] for k in e.args[1])
        raise RegisterError(f"services depend on each other in a loop: {loop}")

    late_first = lambda k: ready[k] or date.max  # a missing date is later than any date
    ready, set_by = {}, {}
    for k in order:
        ready[k], set_by[k] = own[k], k
        for d in by_key[k]["deps"]:
            if late_first(d) > late_first(k):
                ready[k], set_by[k] = ready[d], set_by[d]

    results = []
    for s in services:
        k = s["key"]
        leave = ready[k] + timedelta(days=s["validation"]) if ready[k] else None
        ask_by = s["end"] - timedelta(days=s["notice"]) if s["end"] and s["notice"] is not None else None
        days_late = months = cost = status = None
        if leave and s["end"]:
            days_late = max(0, (leave - s["end"]).days)
            months = max(s["min_months"], months_to_cover(s["end"], leave)) if days_late else 0
            if not months:
                cost = Decimal(0)
            elif s["monthly"] is not None:
                cost = (months * s["monthly"] * (1 + s["surcharge"] / 100)).quantize(
                    Decimal("0.01"), ROUND_HALF_UP)
            status = (NOT_NEEDED if not days_late else NO_NOTICE if ask_by is None
                      else PASSED if ask_by < as_of else ASK)
        results.append({
            "service": s["name"], "ready": ready[k], "earliest_exit": leave,
            "transition_end": s["end"], "days_late": days_late, "months_billed": months,
            "extension_cost": cost, "ask_by": ask_by, "extension": status,
            "date_set_by": by_key[set_by[k]]["name"], "waits": set_by[k] != k,
        })
    return results


def summarize(results):
    late = [r for r in results if r["days_late"]]
    asks = [r["ask_by"] for r in late if r["ask_by"]]
    return {
        "late": [r["service"] for r in late],
        "no_date": [r["service"] for r in results if r["earliest_exit"] is None],
        "no_cost": [r["service"] for r in late if r["extension_cost"] is None],
        "extension_cost": sum((r["extension_cost"] or Decimal(0) for r in late), Decimal(0)),
        "first_ask_by": min(asks, default=None),
    }


def compare(plan, case, keep_cost):
    """Pay to keep the date, or pay for the extension? Refuses to compare incomplete figures."""
    added = case["extension_cost"] - plan["extension_cost"]
    if keep_cost is None:
        choice = None
    elif case["no_cost"] or case["no_date"]:
        choice = "Cannot compare: a cost or a ready date is missing"
    elif keep_cost < added:
        choice = "Keeping the date costs less"
    elif keep_cost > added:
        choice = "Extending costs less"
    else:
        choice = "Both cost the same"
    return {"added_cost": added, "keep_date_cost": keep_cost, "choice": choice,
            "difference": abs(added - keep_cost) if keep_cost is not None else None}


def money(value):
    if value is None:
        return "no cost"
    return f"{value:,.2f}".removesuffix(".00")


def cells(r):
    dash = lambda v: "-" if v is None else str(v)
    return [r["service"], str(r["earliest_exit"] or "no date"), dash(r["transition_end"]),
            dash(r["days_late"]), dash(r["months_billed"]),
            "-" if r["days_late"] is None else money(r["extension_cost"]),
            dash(r["ask_by"]), r["date_set_by"] if r["waits"] else "own date"]


HEAD = ["Service", "Earliest exit", "Transition end", "Days late", "Months billed",
        "Extension cost", "Last day to ask", "Date set by"]
RIGHT = {3, 4, 5}


def findings(as_of, summary, slip_note, comparison):
    out = []
    n = len(summary["late"])
    if n:
        out.append(f"Extension cost: {money(summary['extension_cost'])}"
                   + (f" (not counted, no monthly cost: {', '.join(summary['no_cost'])})"
                      if summary["no_cost"] else ""))
        ask = summary["first_ask_by"]
        if ask is None:
            out.append("Last day to ask for an extension: unknown, notice days are missing")
        else:
            left = (ask - as_of).days
            out.append(f"First notice date: {ask} "
                       + (f"({left} days left)" if left >= 0 else f"(passed {-left} days ago)"))
    if summary["no_date"]:
        out.append("No exit date, because a ready date is missing: " + ", ".join(summary["no_date"]))
    if slip_note:
        out.append(f"The slip adds {money(comparison['added_cost'])} to the plan")
    if comparison and comparison["choice"]:
        line = f"{comparison['choice']}"
        if comparison["difference"] and not line.startswith("Cannot"):
            line += (f": {money(comparison['keep_date_cost'])} to keep it, "
                     f"{money(comparison['added_cost'])} to extend, "
                     f"difference {money(comparison['difference'])}")
        out.append(line)
    return out


def verdict(summary):
    n = len(summary["late"])
    if n:
        return f"{n} SERVICE{'S' if n > 1 else ''} LATE"
    return "INCOMPLETE" if summary["no_date"] else "ALL IN TIME"


def render(results, as_of, summary, slip_note, comparison, markdown=False):
    rows = [cells(r) for r in results]
    notes = findings(as_of, summary, slip_note, comparison)
    case = slip_note or "register as written"
    if markdown:
        esc = lambda row: "| " + " | ".join(c.replace("|", "\\|") for c in row) + " |"
        return "\n".join([f"**{verdict(summary)}** | As of {as_of} | Case: {case}", "", esc(HEAD),
                          "|" + "|".join("---:" if i in RIGHT else "---" for i in range(len(HEAD))) + "|",
                          *map(esc, rows), "", *(f"- {n}" for n in notes)]).rstrip()
    width = [max(len(r[i]) for r in [HEAD, *rows]) for i in range(len(HEAD))]
    line = lambda row: "  ".join(c.rjust(w) if i in RIGHT else c.ljust(w)
                                 for i, (c, w) in enumerate(zip(row, width))).rstrip()
    return "\n".join([f"VERDICT: {verdict(summary)}", f"As of {as_of}. Case: {case}", "",
                      line(HEAD), line(["-" * w for w in width]), *map(line, rows), "", *notes]).rstrip()


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write(f"error: {message}\n")
        sys.exit(INPUT_ERROR)


def make_parser():
    ap = Parser(description="Earliest exit dates, extension cost and notice dates for the services "
                            "a seller still provides after an IT separation.",
                epilog="Exit codes: 0 all in time, 1 a service is late, 2 a ready date is missing, "
                       "3 input or usage error.")
    ap.add_argument("register", help="service register CSV")
    ap.add_argument("--as-of", metavar="YYYY-MM-DD", help="date of the review (default: today)")
    ap.add_argument("--slip", metavar="'SERVICE=DAYS'", help="what if this service is ready DAYS later")
    ap.add_argument("--keep-date-cost", metavar="AMOUNT",
                    help="cost of avoiding the slip, compared with the extension (needs --slip)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--json", action="store_true")
    g.add_argument("--markdown", action="store_true")
    return ap


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # service names may not fit the Windows code page
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    a = make_parser().parse_args(argv)
    try:
        as_of = parse_date(a.as_of, "--as-of") or date.today()
        slip = None
        if a.slip is not None:
            name, sep, days = a.slip.rpartition("=")
            if not sep or not name.strip() or not days.strip():
                raise RegisterError("--slip: write it as 'SERVICE=DAYS', for example 'Identity=21'")
            slip = (name, parse_whole(days, "--slip"))
        if a.keep_date_cost is not None and not slip:
            raise RegisterError("--keep-date-cost needs --slip")
        keep = parse_amount(a.keep_date_cost, "--keep-date-cost")
        services = read_register(a.register)
        plan = summarize(calculate(services, as_of))
        results = calculate(services, as_of, slip)
    except (RegisterError, OSError, csv.Error) as e:
        sys.stderr.write(f"error: {e}\n")
        return INPUT_ERROR
    summary = summarize(results)
    slip_note = comparison = None
    if slip:
        name = next(s["name"] for s in services if s["key"] == key_of(slip[0]))
        slip_note = f"{name} is ready {slip[1]} days later"
        comparison = compare(plan, summary, keep)
    if a.json:
        print(json.dumps({"as_of": as_of, "case": slip_note, "verdict": verdict(summary),
                          "services": results, "summary": summary, "comparison": comparison},
                         indent=2, ensure_ascii=False,
                         default=lambda v: float(v) if isinstance(v, Decimal) else v.isoformat()))
    else:
        print(render(results, as_of, summary, slip_note, comparison, a.markdown))
    return 1 if summary["late"] else 2 if summary["no_date"] else 0


if __name__ == "__main__":
    sys.exit(main())
