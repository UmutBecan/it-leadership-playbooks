#!/usr/bin/env python3
"""Which contract must be decided now, and what does each option cost over the whole term?

Reads a CSV of contracts. Prints, for each one, the last day to give notice, the last
day to start the decision, and what happens if nobody acts. For rows with the option
columns filled, prints the whole-term cost of staying, renewing smaller and changing
provider, and the break-even. Standard library only (Python 3.10+). Reads one file,
writes nothing, needs no network.

    python contract_decision.py ../example-contracts.csv --as-of 2027-05-10

Exit codes: 0 nothing to do yet, 1 at least one contract needs action, 3 input error.
"""
import argparse
import csv
import re
import sys
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ENDED, PASSED, ACT, PREPARE, ON_TRACK = (
    "End date passed", "Notice passed", "Act now", "Prepare", "On track")
ORDER = (ENDED, PASSED, ACT, PREPARE, ON_TRACK)
INPUT_ERROR = 3
REQUIRED = ("service", "annual_value", "end_date", "notice_days", "auto_renews",
            "offers_days", "approvals_days", "preparation_days", "price_change_pct")
SMALLER = ("smaller_units_pct", "smaller_increase_pct", "smaller_one_off")
CHANGE = ("change_annual", "change_increase_pct", "change_one_off", "change_parallel_months")
STAY, SMALL, MOVE = "Stay as is", "Renew smaller", "Change provider"


class InputError(Exception):
    """Bad input (shown to the user, not a crash)."""


def number(text, name, low=None, high=None, whole=False):
    raw = text.strip().replace("\u00a0", "").replace(" ", "")
    if not re.fullmatch(r"-?\d+([.,]\d+)?", raw):
        raise InputError(f"{name} '{text}' is not a plain number; write 1234.50, "
                         "without thousands separators, currency or % signs")
    if re.fullmatch(r"-?[1-9]\d{0,2}[.,]\d{3}", raw):
        raise InputError(f"{name} '{text}' is ambiguous (thousands or decimals?); "
                         "write it without a separator, or with two decimals")
    value = Decimal(raw.replace(",", "."))
    if whole and value != value.to_integral_value():
        raise InputError(f"{name} '{text}' must be a whole number")
    if low is not None and value < low:
        raise InputError(f"{name} '{text}' is below {low}")
    if high is not None and value > high:
        raise InputError(f"{name} '{text}' is above {high}")
    return int(value) if whole else value


def day(text, name):
    for form in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text.strip(), form).date()
        except ValueError:
            pass
    raise InputError(f"{name} '{text}' is not a date; write YYYY-MM-DD")


def option_block(row, columns, label):
    """All columns filled, or none. A half-filled option would look cheaper than it is."""
    filled = [c for c in columns if row.get(c)]
    if not filled:
        return False
    missing = [c for c in columns if not row.get(c)]
    if missing:
        raise InputError(f"{label}: fill {', '.join(missing)} too (type 0 if there is none)")
    return True


def parse_row(row):
    missing = [c for c in REQUIRED if not row.get(c)]
    if missing:
        raise InputError("missing " + ", ".join(missing))
    auto = row["auto_renews"].lower()
    if auto not in ("yes", "no"):
        raise InputError(f"auto_renews '{row['auto_renews']}' must be yes or no")
    c = {
        "service": row["service"], "owner": row.get("owner", ""), "auto": auto == "yes",
        "annual": number(row["annual_value"], "annual_value", 0),
        "end": day(row["end_date"], "end_date"),
        "notice_days": number(row["notice_days"], "notice_days", 0, 1500, whole=True),
        "change_pct": number(row["price_change_pct"], "price_change_pct", -100, 1000),
        "smaller": None, "move": None,
    }
    c["work_days"] = sum(number(row[n], n, 0, 1500, whole=True)
                         for n in ("offers_days", "approvals_days", "preparation_days"))
    has_small = option_block(row, SMALLER, "renew smaller")
    has_move = option_block(row, CHANGE, "change provider")
    c["years"] = number(row["term_years"], "term_years", 1, 10, whole=True) \
        if row.get("term_years") else None
    if (has_small or has_move) and not c["years"]:
        raise InputError("fill term_years to compare options")
    if has_small:
        c["smaller"] = {
            "units": number(row["smaller_units_pct"], "smaller_units_pct", 0, 100),
            "increase": number(row["smaller_increase_pct"], "smaller_increase_pct", -100, 1000),
            "one_off": number(row["smaller_one_off"], "smaller_one_off", 0)}
    if has_move:
        c["move"] = {
            "annual": number(row["change_annual"], "change_annual", 0),
            "increase": number(row["change_increase_pct"], "change_increase_pct", -100, 1000),
            "one_off": number(row["change_one_off"], "change_one_off", 0),
            "months": number(row["change_parallel_months"], "change_parallel_months", 0, 60)}
    return c


def read_contracts(path):
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise InputError(f"{path} is not UTF-8; in Excel use 'CSV UTF-8 (Comma delimited)'")
    except OSError as e:
        raise InputError(f"cannot read {path}: {e.strerror}")
    first = text.split("\n", 1)[0]
    reader = csv.reader(text.splitlines(), delimiter=";" if first.count(";") > first.count(",") else ",")
    header = [re.sub(r"[\s-]+", "_", h.strip().lower()) for h in next(reader, [])]
    absent = [c for c in REQUIRED if c not in header]
    if absent:
        raise InputError("missing columns: " + ", ".join(absent))
    contracts, problems = [], []
    for cells in reader:
        if not any(x.strip() for x in cells):
            continue
        if len(cells) > len(header) and any(x.strip() for x in cells[len(header):]):
            problems.append(f"line {reader.line_num}: more cells than headers "
                            "(a number with a comma inside?)")
            continue
        try:
            contracts.append(parse_row({h: v.strip() for h, v in zip(header, cells)}))
        except InputError as e:
            problems.append(f"line {reader.line_num}: {e}")
    if problems:
        raise InputError("\n  ".join(["nothing was calculated, fix these rows first:"] + problems))
    if not contracts:
        raise InputError("no contracts in the file")
    return contracts


def dates(c, as_of, window=60):
    """Notice deadline, last day to start the decision, and status."""
    notice = c["end"] - timedelta(days=c["notice_days"])
    start = notice - timedelta(days=c["work_days"])
    if as_of > c["end"]:
        status = ENDED
    elif as_of > notice:
        status = PASSED
    elif as_of >= start:
        status = ACT
    elif (start - as_of).days <= window:
        status = PREPARE
    else:
        status = ON_TRACK
    return notice, start, status


def yearly(base, increase, years, first_increased):
    step = 1 + increase / 100
    return [base * step ** (n + (1 if first_increased else 0)) for n in range(years)]


def compare(c):
    """Whole-term cost per option. The current provider's increase applies from year 1;
    the new provider's quote is the year 1 price. Parallel running is paid to the
    current provider at the renewed monthly price."""
    years = c["years"]
    month = c["annual"] * (1 + c["change_pct"] / 100) / 12
    options = {STAY: {"years": yearly(c["annual"], c["change_pct"], years, True),
                      "one_off": Decimal(0), "parallel": Decimal(0)}}
    if c["smaller"]:
        s = c["smaller"]
        options[SMALL] = {"years": yearly(c["annual"] * (1 - s["units"] / 100), s["increase"], years, True),
                          "one_off": s["one_off"], "parallel": Decimal(0)}
    if c["move"]:
        m = c["move"]
        options[MOVE] = {"years": yearly(m["annual"], m["increase"], years, False),
                         "one_off": m["one_off"], "parallel": m["months"] * month}
    for o in options.values():
        o["total"] = sum(o["years"]) + o["one_off"] + o["parallel"]
        running, o["running"] = o["one_off"] + o["parallel"], []
        for y in o["years"]:
            running += y
            o["running"].append(running)
    result = {"options": options, "month": month, "break_even": {}, "cheaper_from": {}}
    if c["move"] and month:
        moved = options[MOVE]
        for other in (STAY, SMALL):
            if other in options:
                gap = options[other]["total"] - (moved["total"] - moved["parallel"])
                result["break_even"][other] = gap / month
                result["cheaper_from"][other] = next(
                    (n + 1 for n in range(years)
                     if moved["running"][n] < options[other]["running"][n]), None)
    return result


def money(value):
    return f"{value.quantize(Decimal(1), ROUND_HALF_UP):,}"


def days_text(n):
    return f"{n} day" + ("" if n == 1 else "s")


def consequence(c, as_of, notice, start, status):
    renewed = money(c["annual"] * (1 + c["change_pct"] / 100))
    if status == ENDED:
        return f"ended {c['end']}. Enter the new end date, or remove the row."
    if status == PASSED:
        late = f"notice was due {days_text((as_of - notice).days)} ago. "
        return late + (f"It renews at {renewed} a year unless the supplier agrees otherwise."
                       if c["auto"] else f"The service ends on {c['end']}; agree an extension now.")
    if_nobody = f"it renews at {renewed} a year" if c["auto"] else f"the service ends on {c['end']}"
    left = f"{days_text((notice - as_of).days)} left to give notice, {c['work_days']} needed to decide"
    if status == ACT:
        return f"{left}. If nobody acts, {if_nobody}."
    return f"start within {days_text((start - as_of).days)}. If nobody acts, {if_nobody}."


def report(contracts, as_of, window=60):
    rows = sorted(((*dates(c, as_of, window), c) for c in contracts),
                  key=lambda r: (ORDER.index(r[2]), r[1], r[3]["service"]))
    counts = ", ".join(f"{sum(r[2] == s for r in rows)} {s.lower()}"
                       for s in ORDER if any(r[2] == s for r in rows))
    out = [f"{len(rows)} contract{'s' if len(rows) > 1 else ''} on {as_of}: {counts}", "",
           f"{'STATUS':<16}{'START BY':<12}{'NOTICE BY':<12}{'ENDS':<12}{'A YEAR':>10}  SERVICE"]
    for notice, start, status, c in rows:
        owner = f" ({c['owner']})" if c["owner"] else ""
        out.append(f"{status:<16}{start!s:<12}{notice!s:<12}{c['end']!s:<12}"
                   f"{money(c['annual']):>10}  {c['service']}{owner}")
    todo = [r for r in rows if r[2] != ON_TRACK]
    if todo:
        out += ["", "WHAT TO DO"]
        out += [f"- {c['service']}: {consequence(c, as_of, n, s, st)}" for n, s, st, c in todo]
    for *_, c in rows:
        if c["smaller"] or c["move"]:
            out += [""] + option_report(c)
    return "\n".join(out), bool(todo)


def option_report(c):
    r, years = compare(c), c["years"]
    options = r["options"]
    head = "".join(f"{'YEAR ' + str(n + 1):>11}" for n in range(years))
    out = [f"{c['service'].upper()}: COST OVER {years} YEAR{'S' if years > 1 else ''}",
           f"{'':<17}{head}{'ONE-OFF':>10}{'PARALLEL':>10}{'TOTAL':>12}"]
    for name, o in options.items():
        cells = "".join(f"{money(y):>11}" for y in o["years"])
        out.append(f"{name:<17}{cells}{money(o['one_off']):>10}{money(o['parallel']):>10}{money(o['total']):>12}")
    best = min(options, key=lambda n: options[n]["total"])
    out.append(f"Lowest over the term: {best}.")
    for other, months in r["break_even"].items():
        against = "staying" if other == STAY else "renewing smaller"
        if months < 0:
            out.append(f"Changing never beats {against}: it costs more even with no parallel running.")
            continue
        planned = c["move"]["months"]
        out.append(f"Changing beats {against} only below {months:.2f} months of parallel running "
                   f"(planned: {planned}).")
        year = r["cheaper_from"][other]
        out.append(f"  Running total falls below {against}: "
                   + (f"in year {year}." if year else f"not within {years} years."))
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("csv", help="your contracts; copy the columns of example-contracts.csv")
    p.add_argument("--as-of", help="date to calculate for, YYYY-MM-DD (default: today)")
    p.add_argument("--prepare-days", type=int, default=60,
                   help="show 'Prepare' this many days before the start date (default: 60)")
    try:
        a = p.parse_args(argv)
    except SystemExit as e:
        return INPUT_ERROR if e.code else 0
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        as_of = day(a.as_of, "--as-of") if a.as_of else date.today()
        text, todo = report(read_contracts(a.csv), as_of, a.prepare_days)
    except InputError as e:
        print(f"input error: {e}", file=sys.stderr)
        return INPUT_ERROR
    print(text)
    return 1 if todo else 0


if __name__ == "__main__":
    sys.exit(main())
