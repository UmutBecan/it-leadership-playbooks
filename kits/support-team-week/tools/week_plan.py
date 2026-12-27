#!/usr/bin/env python3
"""Does this week's IT support work fit the people who are here?

Reads three CSV files from one folder and answers five questions: does the
work fit, how many tickets are added to the backlog, which assumption matters
most, which critical task depends on one person who is here, and how three
options compare over two weeks. Standard library only (Python 3.10+).

    python tools/week_plan.py sample --backlog 45 --external-hours 16

people.csv  person,contract_hours,leave_hours,meeting_pct,project_hours,
            next_leave_hours,next_project_hours
demand.csv  work_type,kind,number_per_week,minutes_each   (kind: queue or scheduled)
skills.csv  task,critical, then one column per person     (x = can do it)

The model is for tickets that can wait in a queue, not for live phone calls.
It plans team hours. It must not be used to rate or rank people.

An empty figure is unknown, not zero: the script names the cell and gives no
result. Write 0 when there is none. Without --backlog, every number of waiting
tickets is shown as a minimum (>=).

Exit codes: 0 fits and critical tasks are covered, 1 tight or a critical task
is not covered twice, 2 does not fit, 3 input or usage error.
"""
import argparse
import csv
import io
import json
import math
import re
import sys
from pathlib import Path

FITS, TIGHT, NO_FIT = "FITS", "TIGHT", "DOES NOT FIT"
INPUT_ERROR = 3
PEOPLE = ("person", "contract_hours", "leave_hours", "meeting_pct", "project_hours",
          "next_leave_hours", "next_project_hours")
DEMAND = ("work_type", "kind", "number_per_week", "minutes_each")
SKILLS = ("task", "critical")
YES, NO = {"x", "yes", "y", "1"}, {"", "no", "n", "0", "-"}
COVERED = "Covered"


class PlanError(Exception):
    """Bad input (shown to the user, not a crash)."""


def key(name):
    return " ".join((name or "").split()).casefold()


def read_table(path, need):
    """Return header, numbered rows and the separator. Accepts comma, semicolon or tab, as Excel writes any of them."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as e:
        raise PlanError(f"cannot read {path}: {e.strerror}")
    except UnicodeDecodeError:
        raise PlanError(f"{path}: not UTF-8. In Excel, save it as 'CSV UTF-8'.")
    lines = text.splitlines()
    if not lines:
        raise PlanError(f"{path}: empty file")
    sep = max(",;\t", key=lines[0].count)
    table = list(csv.reader(io.StringIO(text), delimiter=sep))
    head = [h.strip() for h in table[0]]
    names = [h.casefold() for h in head]
    missing = [c for c in need if c not in names]
    if missing:
        raise PlanError(f"{path}: missing column(s): {', '.join(missing)}. Found: {', '.join(head)}")
    twice = sorted({n for n in names if n and names.count(n) > 1})
    if twice:
        raise PlanError(f"{path}: column written twice: {', '.join(twice)}")
    rows = []
    for n, cells in enumerate(table[1:], start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(cells) > len(head) and any(c.strip() for c in cells[len(head):]):
            raise PlanError(f"{path} row {n}: more values than columns")
        cells = [c.strip() for c in cells] + [""] * (len(head) - len(cells))
        rows.append((n, dict(zip(names, cells))))
    if not rows:
        raise PlanError(f"{path}: no rows")
    return head, rows, sep


def two_ways(text):
    """1.200 may be 1200 or 1.2: do not guess. Returns the message, or None when the figure is clear."""
    if re.fullmatch(r"[+-]?[1-9]\d{0,2}([.,]\d{3})+", text):
        return f"can be read in two ways: {text!r}. Write it without a thousands separator, and with one or two decimals."


def typed_number(text):
    """A figure from the command line, where nothing shows which separator is meant."""
    if two_ways(text.strip()):
        raise argparse.ArgumentTypeError(two_ways(text.strip()))
    try:
        return float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}")


def number(row, col, where, sep=",", maximum=None):
    text = row[col]
    if text == "":
        raise PlanError(f"{where}: {col} is empty. Write 0 if there is none.")
    if sep != ",":
        if two_ways(text):
            raise PlanError(f"{where}: {col} {two_ways(text)}")
        text = text.replace(",", ".")  # decimal comma, only when it cannot be the separator
    try:
        v = float(text)
    except ValueError:
        raise PlanError(f"{where}: {col} is not a number: {row[col]!r}")
    if not math.isfinite(v) or v < 0 or (maximum is not None and v > maximum):
        limit = "0 or more" if maximum is None else f"0 to {maximum:g}"
        raise PlanError(f"{where}: {col} must be {limit}, got {row[col]!r}")
    return v


def unique(name, seen, where, col):
    if not name:
        raise PlanError(f"{where}: {col} is empty")
    if key(name) in seen:
        raise PlanError(f"{where}: {name!r} is listed twice")
    seen.add(key(name))


def read_people(path):
    _, rows, sep = read_table(path, PEOPLE)
    out, seen = [], set()
    for n, r in rows:
        where = f"{path} row {n}"
        unique(r["person"], seen, where, "person")
        p = {"person": r["person"]}
        for c in PEOPLE[1:]:
            p[c] = number(r, c, where, sep, 100 if c == "meeting_pct" else None)
        for c in ("leave_hours", "next_leave_hours"):
            if p[c] > p["contract_hours"]:
                raise PlanError(f"{where}: {c} is more than contract_hours")
        out.append(p)
    return out


def read_demand(path):
    _, rows, sep = read_table(path, DEMAND)
    out, seen = [], set()
    for n, r in rows:
        where = f"{path} row {n}"
        unique(r["work_type"], seen, where, "work_type")
        kind = key(r["kind"])
        if kind not in ("queue", "scheduled"):
            raise PlanError(f"{where}: kind must be queue or scheduled, got {r['kind']!r}")
        d = {"work_type": r["work_type"], "kind": kind,
             "number": number(r, "number_per_week", where, sep),
             "minutes": number(r, "minutes_each", where, sep)}
        if d["number"] and not d["minutes"]:
            raise PlanError(f"{where}: minutes_each must be more than 0")
        out.append(d)
    return out


def read_skills(path, people):
    head, rows, _ = read_table(path, SKILLS)
    known = {key(p["person"]) for p in people}
    columns = [h for h in head if h and h.casefold() not in SKILLS]
    unknown = [c for c in columns if key(c) not in known]
    if unknown:
        raise PlanError(f"{path}: not in people.csv: {', '.join(unknown)}")
    missing = [p["person"] for p in people if key(p["person"]) not in {key(c) for c in columns}]
    if missing:
        raise PlanError(f"{path}: no column for: {', '.join(missing)}. Add it, and leave it empty for a person "
                        "who can do none of the tasks.")
    out, seen = [], set()
    for n, r in rows:
        where = f"{path} row {n}"
        unique(r["task"], seen, where, "task")
        if not r["critical"]:
            raise PlanError(f"{where}: critical is empty. Write yes or no.")
        marks = {}
        for c in ["critical"] + columns:
            v = r[c.casefold()].casefold()
            if v not in YES | NO:
                raise PlanError(f"{where}: {c}: write x or leave it empty, got {r[c.casefold()]!r}")
            marks[c] = v in YES
        out.append({"task": r["task"], "critical": marks.pop("critical"),
                    "can": {key(c) for c, yes in marks.items() if yes}})
    return out


def week_hours(people, leave, project):
    """Team hours for one week, split into the parts that are taken away."""
    contract = sum(p["contract_hours"] for p in people)
    away = sum(p[leave] for p in people)
    meetings = sum((p["contract_hours"] - p[leave]) * p["meeting_pct"] / 100 for p in people)
    proj = sum(p[project] for p in people)
    return {"contract": contract, "leave": away, "meetings": meetings, "project": proj,
            "support": contract - away - meetings - proj}


def close_week(waiting, support, work):
    """One week for the backlog. Scheduled work is done first, tickets get the rest."""
    left = max(0.0, support - work["scheduled_hours"])
    done = left * 60 / work["average_minutes"] if work["average_minutes"] else 0.0
    return {"support": support, "balance": support - work["hours"],
            "waiting": max(0.0, waiting + work["tickets"] - done),
            "scheduled_not_covered": max(0.0, work["scheduled_hours"] - max(0.0, support))}


def coverage(tasks, people):
    out = []
    for t in tasks:
        can = [p for p in people if key(p["person"]) in t["can"]]
        here = [p for p in can if p["contract_hours"] > p["leave_hours"]]
        whole = [p for p in here if p["leave_hours"] == 0]
        if not can:
            status = "Nobody trained"
        elif not here:
            status = "Nobody here"
        elif len(here) == 1:
            status = "One person here"
        elif not whole:
            status = "Check days"  # two or more, all with some leave: they may be away on the same day
        else:
            status = COVERED
        only = ""
        if len(here) == 1:
            only = here[0]["person"] + ("" if whole else " (part of the week)")
        out.append({"task": t["task"], "critical": t["critical"], "trained": len(can),
                    "here": len(here), "status": status, "only_person": only,
                    "away": [p["person"] for p in can if p not in here]})
    return out


def sensitivity(demand, hours, balance, swing):
    """Move one assumption at a time and see how far the balance moves."""
    base = [(f"{d['work_type']}: number or minutes each", d["number"] * d["minutes"] / 60) for d in demand]
    base += [("Project hours", hours["project"]), ("Meetings and administration share", hours["meetings"])]
    out = []
    for name, h in sorted((b for b in base if b[1] > 0), key=lambda b: -round(b[1], 6)):
        effect = h * swing / 100
        worse, better = round(balance - effect, 9), round(balance + effect, 9)
        flips = "if higher" if balance >= 0 > worse else "if lower" if balance < 0 <= better else ""
        out.append({"assumption": name, "hours": h, "effect": effect, "worse": worse, "better": better,
                    "to_zero_pct": balance / h * 100, "changes_answer": flips})
    return out


def build_plan(people, demand, tasks, backlog=0.0, external=None, swing=20.0):
    """backlog=None means not known: the waiting tickets are then counted from 0, which gives a minimum."""
    this_week = week_hours(people, "leave_hours", "project_hours")
    next_week = week_hours(people, "next_leave_hours", "next_project_hours")
    if this_week["contract"] <= 0:
        raise PlanError("people.csv: no contract hours")
    queue = [d for d in demand if d["kind"] == "queue"]
    tickets = sum(d["number"] for d in queue)
    ticket_hours = sum(d["number"] * d["minutes"] / 60 for d in queue)
    scheduled = sum(d["number"] * d["minutes"] / 60 for d in demand if d["kind"] == "scheduled")
    if ticket_hours <= 0:
        raise PlanError("demand.csv: at least one queue row needs a number and minutes")
    work = {"tickets": tickets, "ticket_hours": ticket_hours, "scheduled_hours": scheduled,
            "hours": ticket_hours + scheduled, "average_minutes": ticket_hours * 60 / tickets}

    balance = round(this_week["support"] - work["hours"], 9)
    next_balance = round(next_week["support"] - work["hours"], 9)
    gap = max(0.0, -balance)
    sens = sensitivity(demand, this_week, balance, swing)
    verdict = NO_FIT if balance < 0 else TIGHT if any(s["changes_answer"] for s in sens) else FITS

    ext = gap if external is None else external
    options = []
    for name, now, later in (
            ("Accept the backlog and tell users", 0.0, 0.0),
            ("Move this week's project work to next week", this_week["project"], -this_week["project"]),
            (f"Bring in {ext:.1f} external hours", ext, 0.0)):
        a = close_week(backlog or 0.0, this_week["support"] + now, work)
        b = close_week(a["waiting"], next_week["support"] + later, work)
        options.append({"option": name, "balance": round(a["balance"], 9), "waiting": a["waiting"],
                        "next_balance": round(b["balance"], 9), "next_waiting": b["waiting"],
                        "scheduled_not_covered": a["scheduled_not_covered"] + b["scheduled_not_covered"]})

    def weeks(queue, b):
        if not queue:
            return 0.0
        return queue / (b * 60 / work["average_minutes"]) if b > 0 else None

    warnings = []
    for p in people:
        for label, leave, proj in (("this week", "leave_hours", "project_hours"),
                                   ("next week", "next_leave_hours", "next_project_hours")):
            free = (p["contract_hours"] - p[leave]) * (1 - p["meeting_pct"] / 100)
            if p[proj] > free + 1e-9:
                warnings.append(f"{p['person']}: project hours {label} are more than the hours available")
    return {"verdict": verdict, "balance": balance, "gap": gap, "hours": this_week, "next_hours": next_week,
            "work": work, "backlog": backlog, "waiting_is_a_minimum": backlog is None,
            "backlog_end": options[0]["waiting"],
            # next week starts with the queue that is left after this week
            "weeks_to_clear": None if backlog is None else weeks(backlog, balance),
            "weeks_to_clear_next": None if backlog is None else weeks(options[0]["waiting"], next_balance),
            "swing_pct": swing, "sensitivity": sens, "options": options,
            "coverage": coverage(tasks, people), "warnings": warnings}


def risks(plan):
    return [c for c in plan["coverage"] if c["critical"] and c["status"] != COVERED]


def exit_code(plan):
    if plan["verdict"] == NO_FIT:
        return 2
    return 1 if plan["verdict"] == TIGHT or risks(plan) else 0


def half_up(v, digits=0):
    """Round as Excel displays, so the script and the workbook never differ on a half."""
    f = 10 ** digits
    r = math.floor(abs(v) * f + 0.5 + 1e-9) / f
    return f"{math.copysign(r, v) if r else 0.0:.{digits}f}"


def signed(v, digits=1):
    t = half_up(v, digits)
    return t if t.startswith("-") or float(t) == 0 else "+" + t


def headline(plan):
    b = plan["balance"]
    text = f"{plan['verdict']}, {half_up(abs(b), 1)} h {'short' if b < 0 else 'spare'}"
    return text + ("; tickets waiting now: not given" if plan["backlog"] is None else "")


def waiting(plan, v):
    return (">=" if plan["waiting_is_a_minimum"] else "") + half_up(v)


def waiting_line(plan):
    if plan["backlog"] is None:
        return f"not given, at least {half_up(plan['backlog_end'])} at the end of the week"
    return f"{half_up(plan['backlog'])} now, {half_up(plan['backlog_end'])} at the end of the week"


def gap_line(plan):
    gap, proj = plan["gap"], plan["hours"]["project"]
    if gap <= 0:
        return "No gap to close this week."
    if proj >= gap:
        return (f"To close the gap this week: move {half_up(gap, 1)} of the {half_up(proj, 1)} project hours, "
                f"or add {half_up(gap, 1)} hours of help.")
    return (f"Moving all {half_up(proj, 1)} project hours is not enough: "
            f"{half_up(gap - proj, 1)} hours are still missing.")


def answer_line(plan):
    flips = [s for s in plan["sensitivity"] if s["changes_answer"]]
    pct = f"{plan['swing_pct']:g}%"
    if flips:
        return f"{len(flips)} of these changes the answer on its own at {pct}."
    return f"No single {pct} change makes the week {'fit' if plan['balance'] < 0 else 'fail'}."


def to_zero(s):
    return "not alone" if s["to_zero_pct"] < -100 else signed(s["to_zero_pct"], 0) + "%"


def clear_text(w):
    return "it does not shrink" if w is None else f"{half_up(w, 1)} weeks" if w else "none waiting"


def no_risk_text(plan):
    if any(c["critical"] for c in plan["coverage"]):
        return "None: two or more people here for each one."
    return "No critical task entered."


def cover_text(c):
    if c["status"] == "Nobody here":
        return f"nobody here can do it (away: {', '.join(c['away'])})"
    if c["status"] == "One person here":
        return f"only {c['only_person']} is here"
    if c["status"] == "Check days":
        return "everyone who can do it has leave this week; compare the days"
    return "nobody is trained"


def text_report(plan):
    h, w = plan["hours"], plan["work"]
    n = lambda v: half_up(v, 1)
    out = [f"RESULT: {headline(plan)}", "",
           f"Hours for support  {n(h['support'])} = {n(h['contract'])} contract - {n(h['leave'])} leave"
           f" - {n(h['meetings'])} meetings - {n(h['project'])} project",
           f"Work this week     {n(w['hours'])} = {n(w['ticket_hours'])} tickets + {n(w['scheduled_hours'])} scheduled",
           f"Tickets waiting    {waiting_line(plan)}"
           + ("" if plan["backlog"] is None else f" ({signed(plan['backlog_end'] - plan['backlog'], 0)})")
           + f", {n(w['average_minutes'])} minutes each on average"]
    if plan["backlog"] is not None and (plan["backlog"] or plan["backlog_end"]):
        out.append(f"Clearing them      the {half_up(plan['backlog'])} now, this week's hours: "
                   f"{clear_text(plan['weeks_to_clear'])}\n"
                   f"                   the {half_up(plan['backlog_end'])} left, next week's hours: "
                   f"{clear_text(plan['weeks_to_clear_next'])}")
    out += ["", f"Which assumption matters most (each one moved by {plan['swing_pct']:g}%, alone)",
            f"  {'':<44}{'effect':>9}{'zero at':>11}"]
    for s in plan["sensitivity"]:
        out.append(f"  {s['assumption']:<44}{'+/-' + n(s['effect']):>9}{to_zero(s):>11}")
    out += ["  " + answer_line(plan), "",
            "Options                                       this week        next week",
            "                                              hours waiting    hours waiting"]
    for o in plan["options"]:
        out.append(f"  {o['option']:<43}{signed(o['balance']):>6}{waiting(plan, o['waiting']):>8}"
                   f"{signed(o['next_balance']):>9}{waiting(plan, o['next_waiting']):>8}")
        if o["scheduled_not_covered"] > 0:
            out.append(f"    scheduled work not covered: {n(o['scheduled_not_covered'])} h")
    out += ["  " + gap_line(plan), "", "Critical tasks at risk this week"]
    found = risks(plan)
    out += [f"  {c['task']}: {cover_text(c)}" for c in found] or ["  " + no_risk_text(plan)]
    if plan["warnings"]:
        out += ["", "Check the input"] + ["  " + x for x in plan["warnings"]]
    return "\n".join(out)


def markdown_report(plan):
    esc = lambda s: s.replace("|", "\\|")
    out = [f"**{headline(plan)}** | Tickets waiting: {waiting_line(plan)}", "",
           "| Option | Hours this week | Waiting | Hours next week | Waiting |", "|---|---:|---:|---:|---:|"]
    out += [f"| {o['option']} | {signed(o['balance'])} | {waiting(plan, o['waiting'])} | {signed(o['next_balance'])}"
            f" | {waiting(plan, o['next_waiting'])} |" for o in plan["options"]]
    out += ["", gap_line(plan) + " " + answer_line(plan)]
    late = [o for o in plan["options"] if o["scheduled_not_covered"] > 0]
    out += [f"Scheduled work not covered, {o['option'].lower()}: {half_up(o['scheduled_not_covered'], 1)} h" for o in late]
    if risks(plan):
        out += ["", "| Critical task | This week |", "|---|---|"]
        out += [f"| {esc(c['task'])} | {esc(cover_text(c))} |" for c in risks(plan)]
    else:
        out += ["", "Critical tasks at risk: " + no_risk_text(plan)]
    if plan["warnings"]:
        out += [""] + ["- Check: " + esc(x) for x in plan["warnings"]]
    return "\n".join(out)


def main(argv=None):
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            self.print_usage(sys.stderr)
            self.exit(INPUT_ERROR, f"error: {message}\n")

    ap = Parser(description="Does this week's support work fit the people who are here?",
                epilog="Plans team hours. Must not be used to rate or rank people.")
    ap.add_argument("folder", help="folder with people.csv, demand.csv and skills.csv")
    ap.add_argument("--backlog", type=typed_number, default=None,
                    help="tickets waiting now; without it, waiting tickets are shown as a minimum")
    ap.add_argument("--external-hours", type=typed_number, default=None,
                    help="hours of outside help to compare (default: the size of the gap)")
    ap.add_argument("--swing", type=float, default=20.0,
                    help="percentage each assumption is moved by (default 20)")
    fmt = ap.add_mutually_exclusive_group()
    fmt.add_argument("--markdown", action="store_true", help="table to paste into a page or a message")
    fmt.add_argument("--json", action="store_true", help="all figures, for scripts")
    a = ap.parse_args(argv)
    try:
        for label, v, top in (("--backlog", a.backlog or 0.0, math.inf), ("--swing", a.swing, 100),
                              ("--external-hours", a.external_hours or 0.0, math.inf)):
            if not math.isfinite(v) or not 0 <= v <= top:
                raise PlanError(f"{label}: out of range: {v}")
        folder = Path(a.folder)
        people = read_people(folder / "people.csv")
        demand = read_demand(folder / "demand.csv")
        tasks = read_skills(folder / "skills.csv", people)
        plan = build_plan(people, demand, tasks, a.backlog, a.external_hours, a.swing)
    except PlanError as e:
        print(f"error: {e}", file=sys.stderr)
        return INPUT_ERROR
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # names the console cannot show must not stop the report
    print(json.dumps(plan, indent=2) if a.json else markdown_report(plan) if a.markdown else text_report(plan))
    return exit_code(plan)


if __name__ == "__main__":
    sys.exit(main())
