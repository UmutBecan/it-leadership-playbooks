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

A blank or unmatched value is unknown. It is named in the output and is never
read as zero or as "in time". A service that the seller does not provide needs
the word none as its transition_end; a blank there is a missing end date.

Exit codes: 0 every service leaves in time, 1 at least one is late,
2 nothing is late but something is unknown or there is no end date to compare,
3 input or usage error.
"""
import argparse
import calendar
import csv
import difflib
import json
import re
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from graphlib import CycleError, TopologicalSorter

INPUT_ERROR = 3
REQUIRED = ("service", "ready_date", "validation_days")
OPTIONAL = ("depends_on", "transition_end", "notice_days", "monthly_cost",
            "surcharge_pct", "min_extension_months", "decision", "exit_criteria",
            "criteria_met", "seller_copy_removed")
KEEP, RETIRE = "keep in transition", "retire"
DECISIONS = ("copy", "rebuild", KEEP, RETIRE)
NOT_NEEDED, ASK, PASSED, NO_NOTICE = (
    "Not needed", "Ask by this date", "Notice date passed", "Notice days missing")
SMALL, NO_END, NO_SERVICE = (
    "Not needed, small margin", "No end date", "No transition service")
NO_READY, NO_VALIDATION = "Ready date unknown", "Validation days missing"
SMALL_MARGIN = 14  # days; a smaller distance to the end date is pointed out


class RegisterError(Exception):
    """Bad input (shown to the user, not a crash)."""


def key_of(name):
    return " ".join((name or "").split()).casefold()


def parse_date(text, label, other=""):
    """ISO dates only: 03/04/2027 means different days in different countries."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            raise ValueError
        value = date.fromisoformat(text)
    except ValueError:
        raise RegisterError(f"{label}: write the date as YYYY-MM-DD{other}, got {text!r}")
    if not 2000 <= value.year <= 2199:
        raise RegisterError(f"{label}: year out of range: {text}")
    return value


def parse_whole(text, label, minimum=0):
    text = (text or "").strip()
    if not text:
        return None
    if not re.fullmatch(r"\d{1,4}", text) or int(text) < minimum:
        raise RegisterError(f"{label}: must be a whole number of at least {minimum}, got {text!r}")
    return int(text)


def parse_amount(text, label):
    """12.000 is twelve thousand in some countries and twelve in others, so it is refused."""
    text = (text or "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d{1,3}\.\d{3}", text):
        whole = int(text.replace(".", ""))
        raise RegisterError(f"{label}: {text!r} can mean two different numbers; write {whole} or {whole}.00 "
                            f"if the dot separates thousands, {text}0 if it is a decimal point")
    try:
        if not re.fullmatch(r"\d+(\.\d+)?", text):
            raise InvalidOperation
        return Decimal(text)
    except InvalidOperation:
        raise RegisterError(f"{label}: write a plain number such as 12000 or 12000.50, got {text!r}")


def check_header(path, names):
    """A misspelled column would otherwise be ignored, and its values would silently be missing."""
    known = REQUIRED + OPTIONAL
    for n in names:
        if n and names.count(n) > 1:
            raise RegisterError(f"{path}: column {n!r} is there twice")
        like = difflib.get_close_matches(re.sub(r"[^a-z0-9]+", "_", n), known, 1, 0.85)
        if n not in known and like and like[0] not in names:
            raise RegisterError(f"{path}: column {n!r} is not known; did you mean {like[0]!r}?")


def read_register(path):
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            text = f.read()
    except UnicodeDecodeError:
        raise RegisterError(f"{path}: not UTF-8 text; save it as 'CSV UTF-8'")
    header = text.split("\n", 1)[0]
    delimiter = ";" if header.count(";") > header.count(",") else ","
    reader = csv.DictReader(text.splitlines(keepends=True), delimiter=delimiter)
    names = [(n or "").strip().lower() for n in reader.fieldnames or []]
    check_header(path, names)
    reader.fieldnames = names
    absent = [c for c in ("depends_on", "transition_end") if c not in names]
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
        no_service = key_of(row["transition_end"]) == "none"
        services.append({
            "name": name, "key": key, "line": reader.line_num,
            "deps": list(dict.fromkeys(
                key_of(d) for d in re.split(r"[;|]", row["depends_on"]) if d.strip())),
            "ready": parse_date(row["ready_date"], f"{where} ready_date"),
            "validation": parse_whole(row["validation_days"], f"{where} validation_days"),
            "end": None if no_service else parse_date(row["transition_end"], f"{where} transition_end",
                                                      ", or none if the seller provides no such service"),
            "no_service": no_service,
            "notice": parse_whole(row["notice_days"], f"{where} notice_days"),
            "monthly": parse_amount(row["monthly_cost"], f"{where} monthly_cost"),
            "surcharge": parse_amount(row["surcharge_pct"].strip().rstrip("%").strip(),
                                      f"{where} surcharge_pct"),
            "min_months": parse_whole(row["min_extension_months"],
                                      f"{where} min_extension_months", minimum=1),
            "decision": key_of(row["decision"]), "absent": absent,
            "criteria": parse_whole(row["exit_criteria"], f"{where} exit_criteria"),
            "criteria_met": parse_whole(row["criteria_met"], f"{where} criteria_met"),
            "copy_removed": key_of(row["seller_copy_removed"]) == "yes",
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
    terms = ("notice", "monthly", "surcharge", "min_months")
    for s in services:
        k = s["key"]
        leave = ready[k] + timedelta(days=s["validation"]) if ready[k] and s["validation"] is not None else None
        ask_by = s["end"] - timedelta(days=s["notice"]) if s["end"] and s["notice"] is not None else None
        decision = s.get("decision", "")
        # "none" next to terms, or for a service that is kept in transition, is a contradiction.
        contradiction = s.get("no_service", False) and (
            decision == KEEP or any(s[t] is not None for t in terms))
        criteria, met = s.get("criteria") or 0, s.get("criteria_met") or 0
        closed = 0 < criteria <= met and s.get("copy_removed", False)
        margin = days_late = months = cost = cost_missing = None
        if leave is None:
            status = NO_VALIDATION if ready[k] else NO_READY
        elif s["end"] is None:
            status = NO_SERVICE if s.get("no_service") and not contradiction else NO_END
        else:
            margin = (s["end"] - leave).days
            days_late = max(0, -margin)
            if not days_late:
                months, cost = 0, Decimal(0)
                status = SMALL if margin <= SMALL_MARGIN else NOT_NEEDED
            else:
                if s["min_months"] is not None:
                    months = max(s["min_months"], months_to_cover(s["end"], leave))
                cost_missing = ("monthly cost" if s["monthly"] is None else
                                "surcharge" if s["surcharge"] is None else
                                "minimum extension" if months is None else None)
                if not cost_missing:
                    cost = (months * s["monthly"] * (1 + s["surcharge"] / 100)).quantize(
                        Decimal("0.01"), ROUND_HALF_UP)
                status = NO_NOTICE if ask_by is None else PASSED if ask_by < as_of else ASK
        results.append({
            "service": s["name"], "ready": ready[k], "earliest_exit": leave,
            "transition_end": s["end"], "margin_days": margin, "days_late": days_late,
            "months_billed": months, "extension_cost": cost, "cost_missing": cost_missing,
            "ask_by": ask_by, "extension": status,
            "date_set_by": by_key[set_by[k]]["name"], "waits": set_by[k] != k,
            "retired_dependencies": [by_key[d]["name"] for d in s["deps"]
                                     if by_key[d].get("decision") == RETIRE],
            "none_contradicted": contradiction,
            "end_passed": bool(s["end"]) and s["end"] < as_of and not closed,
            "ready_passed": bool(s["ready"]) and s["ready"] < as_of and met < criteria,
            "decision_unknown": bool(decision) and decision not in DECISIONS,
            "absent_columns": s.get("absent", []),
        })
    return results


def is_unknown(r):
    """True if a missing or contradictory input leaves any part of this row's answer open."""
    return bool(r["extension"] in (NO_READY, NO_VALIDATION, NO_END, NO_NOTICE) or r["cost_missing"]
                or r["retired_dependencies"] or r["decision_unknown"] or r["absent_columns"]
                or r["end_passed"] or r["ready_passed"])


def summarize(results):
    results = list(results)
    late = [r for r in results if r["days_late"]]
    asks = [r["ask_by"] for r in late if r["ask_by"]]
    names = lambda rows: [r["service"] for r in rows]
    status = lambda *wanted: names(r for r in results if r["extension"] in wanted)
    return {
        "late": names(late),
        "unknown": names(r for r in results if is_unknown(r)),
        "no_date": status(NO_READY, NO_VALIDATION),
        "no_ready_date": status(NO_READY),
        "no_validation_days": status(NO_VALIDATION),
        "no_end": status(NO_END),
        "no_service": status(NO_SERVICE),
        "no_cost": names(r for r in late if r["cost_missing"]),
        "extension_cost": sum((r["extension_cost"] or Decimal(0) for r in late), Decimal(0)),
        "first_ask_by": min(asks, default=None),
        "next_ask_by": min((r["ask_by"] for r in late if r["extension"] == ASK), default=None),
        "notice_passed": status(PASSED),
        "notice_missing": status(NO_NOTICE),
        "small_margin": status(SMALL),
        "end_passed": names(r for r in results if r["end_passed"]),
        "ready_passed": names(r for r in results if r["ready_passed"]),
        "nothing_to_compare": not any(r["transition_end"] for r in results),
    }


def cost_is_partial(summary):
    return bool(summary["no_cost"] or summary["no_date"] or summary["no_end"])


def compare(plan, case, keep_cost):
    """Pay to keep the date, or pay for the extension? Refuses to compare incomplete figures."""
    added = case["extension_cost"] - plan["extension_cost"]
    if keep_cost is None:
        choice = None
    elif cost_is_partial(case):
        choice = "Cannot compare: a cost, an exit date or an end date is missing"
    else:
        choice = ("Keeping the date costs less" if keep_cost < added else
                  "Extending costs less" if keep_cost > added else "Both cost the same")
        problem = "has passed" if case["notice_passed"] else "is unknown" if case["notice_missing"] else None
        if problem:
            choice += f"; a notice date {problem}, so confirm the seller will still extend"
    return {"added_cost": added, "keep_date_cost": keep_cost, "choice": choice,
            "difference": abs(added - keep_cost) if keep_cost is not None else None}


def money(value):
    if value is None:
        return "unknown"
    return f"{value:,.2f}".removesuffix(".00")


def cells(r):
    dash = lambda v: "-" if v is None else str(v)
    late = r["days_late"]
    return [r["service"], str(r["earliest_exit"] or "no date"), dash(r["transition_end"]),
            dash(r["margin_days"]), dash(late),
            "unknown" if late and r["months_billed"] is None else dash(r["months_billed"]),
            "-" if late is None else money(r["extension_cost"]), dash(r["ask_by"]),
            r["extension"] + (", retired dependency" if r["retired_dependencies"] else ""),
            r["date_set_by"] if r["waits"] else "own date"]


HEAD = ["Service", "Earliest exit", "Transition end", "Margin", "Days late", "Months billed",
        "Extension cost", "Last day to ask", "Extension", "Date set by"]
RIGHT = {3, 4, 5, 6}


def findings(results, as_of, summary, slip_note, comparison):
    out = []
    late = [r for r in results if r["days_late"]]
    small = [r for r in results if r["extension"] == SMALL]
    partial = ", known part only" if cost_is_partial(summary) else ""
    if late or partial:
        groups = [("no " + what, [r["service"] for r in late if r["cost_missing"] == what])
                  for what in ("monthly cost", "surcharge", "minimum extension")]
        groups += [("no exit date", summary["no_date"]), ("no end date", summary["no_end"])]
        left_out = "; ".join(f"{why}: {', '.join(who)}" for why, who in groups if who)
        out.append(f"Extension cost: {money(summary['extension_cost'])}{partial}"
                   + (f" (not counted, {left_out})" if left_out else ""))
    if summary["next_ask_by"]:
        out.append(f"Next notice date: {summary['next_ask_by']} ({(summary['next_ask_by'] - as_of).days} days left)")
    if summary["notice_passed"]:
        out.append("Notice date passed: " + ", ".join(
            f"{r['service']} ({r['ask_by']}, {(as_of - r['ask_by']).days} days ago)"
            for r in late if r["extension"] == PASSED))
    for text, who in (
        ("Notice days missing, so the last day to ask is unknown", summary["notice_missing"]),
        ("No exit date, because a ready date is missing", summary["no_ready_date"]),
        ("No exit date, because validation days are missing", summary["no_validation_days"]),
        ("Not judged, because the transition end is missing", summary["no_end"]),
        ("Transition end 'none' contradicts the terms or the decision",
         [r["service"] for r in results if r["none_contradicted"]]),
        ("End date passed, confirm that the exit happened",
         [f"{r['service']} ({r['transition_end']})" for r in results if r["end_passed"]]),
        ("Ready date passed with exit criteria still open, confirm the date", summary["ready_passed"]),
        ("Depends on a retired service", [f"{r['service']} ({', '.join(r['retired_dependencies'])})"
                                          for r in results if r["retired_dependencies"]]),
        ("Decision not recognised", [r["service"] for r in results if r["decision_unknown"]]),
        ("No transition service, so no end date to meet", summary["no_service"]),
        (f"Small margin, {SMALL_MARGIN} days or less",
         [f"{r['service']} {r['margin_days']}" for r in small]),
        ("Last day to ask for small-margin services",
         [f"{r['service']} {r['ask_by'] or 'unknown'}"
          + (" (passed)" if r["ask_by"] and r["ask_by"] < as_of else "") for r in small]),
    ):
        if who:
            out.append(f"{text}: {', '.join(who)}")
    for column in results[0]["absent_columns"]:
        out.append(f"The register has no {column} column, so no result here is complete")
    if slip_note:
        out.append(f"The slip adds {money(comparison['added_cost'])} to the plan{partial}")
    if comparison and comparison["choice"]:
        line, _, caution = comparison["choice"].partition("; ")
        if comparison["difference"] and not line.startswith("Cannot"):
            line += (f": {money(comparison['keep_date_cost'])} to keep it, "
                     f"{money(comparison['added_cost'])} to extend, "
                     f"difference {money(comparison['difference'])}")
        out.append(line + (f"; {caution}" if caution else ""))
    return out


def verdict(summary):
    n, unknown = len(summary["late"]), len(summary["unknown"])
    if not n and not unknown:
        return "INCOMPLETE, NO END DATE TO COMPARE" if summary["nothing_to_compare"] else "ALL IN TIME"
    return ((f"{n} SERVICE{'S' if n > 1 else ''} LATE" if n else "INCOMPLETE")
            + (f", {unknown} WITH UNKNOWNS" if unknown else ""))


def render(results, as_of, summary, slip_note, comparison, markdown=False):
    rows = [cells(r) for r in results]
    notes = findings(results, as_of, summary, slip_note, comparison)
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
                epilog="Exit codes: 0 all in time, 1 a service is late, 2 something is unknown or not comparable, "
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
    return 1 if summary["late"] else 2 if summary["unknown"] or summary["nothing_to_compare"] else 0


if __name__ == "__main__":
    sys.exit(main())
