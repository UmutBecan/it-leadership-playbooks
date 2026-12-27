#!/usr/bin/env python3
"""Plan a Microsoft 365 weekend migration window from measured throughput.

Answers three questions before the weekend: does the data fit the window,
which batch runs when, and by what time must the go/no-go (rollback) decision
be taken. Standard library only (Python 3.10+).

    python window_plan.py sample-mailboxes.csv \\
        --tolerance ../../../templates/business-unit-tolerance-matrix.csv \\
        --window-start 2026-11-20T18:00 --window-end 2026-11-23T06:00 \\
        --mail-gb-per-hour 20 --files-gb-per-hour 40 --concurrency 4 \\
        --safety-margin-pct 20 --dns-ttl-min 30 \\
        --validation-min 240 --rollback-min 60

Throughput MUST be the aggregate figure measured in your own rehearsal at the
stated concurrency. This tool contains no vendor throughput numbers.

Exit codes: 0 FITS, 1 AT RISK, 2 DOES NOT FIT, 3 input or usage error.
"""
import argparse
import csv
import heapq
import json
import re
import sys
from datetime import datetime, timedelta

FITS, AT_RISK, NO_FIT = "FITS", "AT RISK", "DOES NOT FIT"
EXIT = {FITS: 0, AT_RISK: 1, NO_FIT: 2}
INPUT_ERROR = 3
INPUT_COLUMNS = ("id", "business_unit", "mailbox_gb", "items", "drive_gb")
LAST = 10 ** 6  # sort key for a missing tier or wave


class PlanError(Exception):
    """Bad input (shown to the user, not a crash)."""


def strip_example(name):
    """The template prefixes its sample rows with 'Example:'."""
    return re.sub(r"^\s*example\s*:\s*", "", name or "", flags=re.I).strip()


def unit_key(name):
    return " ".join(strip_example(name).split()).casefold()


def parse_time(text, label):
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        raise PlanError(f"{label}: not an ISO datetime: {text!r}")


def number(text, label, row=None, minimum=0.0):
    where = f" (row {row})" if row else ""
    try:
        v = float(str(text).strip())
    except ValueError:
        raise PlanError(f"{label}{where}: not a number: {text!r}")
    if v != v or v in (float("inf"), float("-inf")) or v < minimum:
        raise PlanError(f"{label}{where}: must be >= {minimum:g}, got {text!r}")
    return v


def read_inventory(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(line for line in f if not line.lstrip().startswith("#"))
        missing = [c for c in INPUT_COLUMNS if c not in (rd.fieldnames or [])]
        if missing:
            raise PlanError(f"{path}: missing column(s): {', '.join(missing)}")
        rows, seen = [], set()
        for n, r in enumerate(rd, start=2):
            if not any((v or "").strip() for v in r.values()):
                continue
            rid = (r["id"] or "").strip()
            if not rid or rid in seen:
                raise PlanError(f"{path} row {n}: empty or duplicate id {rid!r}")
            seen.add(rid)
            rows.append({
                "id": rid,
                "unit": (r["business_unit"] or "").strip(),
                "mailbox_gb": number(r["mailbox_gb"] or 0, "mailbox_gb", n),
                "items": int(number(r["items"] or 0, "items", n)),
                "drive_gb": number(r["drive_gb"] or 0, "drive_gb", n),
            })
    if not rows:
        raise PlanError(f"{path}: no mailboxes or drives listed")
    return rows


def merge_strictest(a, b):
    """Combine two rows of one unit: lowest tier, latest wave, smallest outage. Blanks do not count."""
    outages = [x["max_outage_h"] for x in (a, b) if x["max_outage_h"] is not None]
    waves = [x["wave"] for x in (a, b) if x["wave"] != LAST]
    out = {"name": a["name"], "tier": min(a["tier"], b["tier"]),
           "wave": max(waves, default=LAST), "max_outage_h": min(outages, default=None)}
    if a.get("unclear") or b.get("unclear"):
        out["unclear"] = True
    return out


def priority(entry):
    """Wave ascending, then tolerant tiers (T3) before strict ones (T0).

    Units without a tier or a wave come after the complete ones, units missing from the matrix last.
    """
    if entry is None:
        return (2, LAST, 0)
    incomplete = LAST in (entry["tier"], entry["wave"])
    return (int(incomplete), entry["wave"], -entry["tier"])


def read_tolerance(path):
    """Read the repo's tolerance matrix: tier, wave and max outage per unit.

    A unit with several service rows is planned by its strictest values.
    """
    need = ("Business unit", "Max outage (hours)", "Tier (T0-T3)", "Wave")
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        missing = [c for c in need if c not in (rd.fieldnames or [])]
        if missing:
            raise PlanError(f"{path}: missing column(s): {', '.join(missing)}")
        for r in rd:
            key = unit_key(r["Business unit"])
            if not key:
                continue
            m = re.fullmatch(r"\s*T([0-3])\s*", r["Tier (T0-T3)"] or "", flags=re.I)
            wave = (r["Wave"] or "").strip()
            outage = (r["Max outage (hours)"] or "").strip()
            entry = {
                "name": strip_example(r["Business unit"]),
                "tier": int(m.group(1)) if m else LAST,
                "wave": int(wave) if wave.isdecimal() else LAST,
                "max_outage_h": number(outage, "Max outage (hours)") if outage else None,
            }
            if (not m and (r["Tier (T0-T3)"] or "").strip()) or (wave and not wave.isdecimal()):
                entry["unclear"] = True  # written but unreadable; the plan warns even if another row is clear
            out[key] = merge_strictest(out[key], entry) if key in out else entry
    return out


def hours(seconds):
    return round(seconds / 3600, 2)


def build_plan(rows, tol, start, end, mail_rate, file_rate, concurrency,
               margin_pct, ttl_min, validation_min, rollback_min):
    if (start.tzinfo is None) != (end.tzinfo is None):
        raise PlanError("window start and end must both have, or both lack, a UTC offset")
    if end <= start:
        raise PlanError("window end must be after window start")
    if mail_rate <= 0 or file_rate <= 0:
        raise PlanError("measured throughput must be greater than zero (GB/hour)")
    if concurrency < 1:
        raise PlanError("concurrency must be at least 1")
    if margin_pct < 0 or min(ttl_min, validation_min, rollback_min) < 0:
        raise PlanError("margin, TTL, validation and rollback must not be negative")
    if not rows:
        raise PlanError("no mailboxes or drives to plan")

    # Rates are aggregate figures measured at `concurrency`; each lane gets a share.
    lane_mail, lane_file = mail_rate / concurrency, file_rate / concurrency
    unknown = sorted({r["unit"] for r in rows if unit_key(r["unit"]) not in tol})
    items = []
    for r in rows:
        t = tol.get(unit_key(r["unit"]))
        secs = round(r["mailbox_gb"] / lane_mail * 3600 + r["drive_gb"] / lane_file * 3600)
        items.append(dict(r, secs=secs, key=(
            priority(t), unit_key(r["unit"]), -secs, r["id"])))
    items.sort(key=lambda i: i["key"])

    lanes = [(0, n) for n in range(concurrency)]
    heapq.heapify(lanes)
    for i in items:  # list scheduling: next item goes to the lane that frees first
        free, lane = heapq.heappop(lanes)
        i["s"], i["e"] = free, free + i["secs"]
        heapq.heappush(lanes, (i["e"], lane))

    batches = {}
    for i in items:
        k = unit_key(i["unit"])
        b = batches.setdefault(k, {
            "unit": tol[k]["name"] if k in tol else i["unit"], "in_matrix": k in tol,
            "priority": i["key"][0],
            "items": 0, "mailbox_gb": 0.0, "drive_gb": 0.0, "s": i["s"], "e": i["e"]})
        b["items"] += 1
        b["mailbox_gb"] += i["mailbox_gb"]
        b["drive_gb"] += i["drive_gb"]
        b["s"], b["e"] = min(b["s"], i["s"]), max(b["e"], i["e"])
    ordered = sorted(batches.items(), key=lambda kv: (kv[1]["priority"], kv[0]))

    window_s = round((end - start).total_seconds())
    transfer_s = max(i["e"] for i in items)
    val_s, roll_s, ttl_s = round(validation_min * 60), round(rollback_min * 60), round(ttl_min * 60)
    transfer_end = start + timedelta(seconds=transfer_s)
    validation_end = transfer_end + timedelta(seconds=val_s)
    latest_decision = end - timedelta(seconds=roll_s + ttl_s)
    slack_s = round((latest_decision - validation_end).total_seconds())
    margin_s = round(transfer_s * margin_pct / 100)

    warnings = []
    longest = max(items, key=lambda i: i["secs"])
    too_short = window_s < val_s + roll_s + ttl_s
    too_big = longest["secs"] > window_s
    if too_short:
        warnings.append("Window is shorter than validation + rollback + DNS TTL; no transfer time is left.")
    if too_big:
        warnings.append(f"{longest['id']} alone needs {hours(longest['secs'])} h, longer than the "
                        f"{hours(window_s)} h window.")
    if latest_decision < start:
        warnings.append("The latest safe go/no-go time falls before the window opens.")
    if unknown:
        warnings.append("Business unit(s) not in the tolerance matrix, scheduled last with unknown "
                        "tolerance: " + ", ".join(u or "(blank)" for u in unknown) + ".")
    rollback_outage_h = (roll_s + ttl_s) / 3600
    for k, b in ordered:
        t = tol.get(k)
        if t and (t.get("unclear") or LAST in (t["tier"], t["wave"])):
            warnings.append(f"{b['unit']}: a tier or wave in the matrix is blank or cannot be read; "
                            "write tiers as T0 to T3 and waves as whole numbers.")
        if tol.get(k, {}).get("tier") == 0:
            warnings.append(f"{b['unit']}: tier T0 needs a parallel run, not a cutover window.")
        mo = tol.get(k, {}).get("max_outage_h")
        if mo is not None and rollback_outage_h > mo:
            warnings.append(f"{b['unit']}: a rollback means up to {rollback_outage_h:g} h of disruption "
                            f"(rollback + DNS TTL), above its maximum outage of {mo:g} h.")

    if slack_s < 0 or too_short or too_big:
        verdict = NO_FIT
    elif slack_s < margin_s or warnings:
        verdict = AT_RISK
    else:
        verdict = FITS

    iso = lambda t: t.isoformat(timespec="seconds")
    at = lambda s: start + timedelta(seconds=s)
    return {
        "verdict": verdict,
        "window": {"start": iso(start), "end": iso(end), "hours": hours(window_s)},
        "inputs": {"mail_gb_per_hour": mail_rate, "files_gb_per_hour": file_rate,
                   "concurrency": concurrency, "safety_margin_pct": margin_pct,
                   "dns_ttl_min": ttl_min, "validation_min": validation_min,
                   "rollback_min": rollback_min},
        "totals": {"mailboxes": len(items), "mailbox_gb": round(sum(i["mailbox_gb"] for i in items), 2),
                   "drive_gb": round(sum(i["drive_gb"] for i in items), 2),
                   "mail_items": sum(i["items"] for i in items)},
        "transfer_hours": hours(transfer_s),
        "transfer_end": iso(transfer_end),
        "validation_end": iso(validation_end),
        "latest_go_no_go": iso(latest_decision),
        "slack_hours": hours(slack_s),
        "required_slack_hours": hours(margin_s),
        "batches": [{"order": n, "business_unit": b["unit"], "in_tolerance_matrix": b["in_matrix"],
                     "items": b["items"], "mailbox_gb": round(b["mailbox_gb"], 2),
                     "drive_gb": round(b["drive_gb"], 2),
                     "start": iso(at(b["s"])), "end": iso(at(b["e"]))}
                    for n, (k, b) in enumerate(ordered, 1)],
        "warnings": warnings,
    }


def short(iso_text):
    return iso_text[:16].replace("T", " ")


def render_text(p):
    w, t = p["window"], p["totals"]
    lines = [f"VERDICT: {p['verdict']}", "",
             f"Window:            {short(w['start'])} -> {short(w['end'])} ({w['hours']} h)",
             f"Data:              {t['mailboxes']} mailboxes/drives, {t['mailbox_gb']} GB mail, {t['drive_gb']} GB files",
             f"Transfer:          {p['transfer_hours']} h, ends {short(p['transfer_end'])}",
             f"Validation ends:   {short(p['validation_end'])}",
             f"Latest go/no-go:   {short(p['latest_go_no_go'])}  (window end - rollback - DNS TTL)",
             f"Slack:             {p['slack_hours']} h (required for FITS: {p['required_slack_hours']} h)", "",
             "Batches (business-unit priority, then size):"]
    for b in p["batches"]:
        lines.append(f"  {b['order']}. {b['business_unit']}: {b['items']} items, {b['mailbox_gb']} GB mail, "
                     f"{b['drive_gb']} GB files, {short(b['start'])} -> {short(b['end'])}")
    if p["warnings"]:
        lines += ["", "Warnings:"] + [f"  - {x}" for x in p["warnings"]]
    return "\n".join(lines)


def render_markdown(p):
    out = [f"**Verdict: {p['verdict']}** | Window {short(p['window']['start'])} to {short(p['window']['end'])} "
           f"| Latest go/no-go: **{short(p['latest_go_no_go'])}** | Slack {p['slack_hours']} h", "",
           "| # | Business unit | Items | Mail GB | Files GB | Start | End |",
           "|---|---|---|---|---|---|---|"]
    for b in p["batches"]:
        out.append(f"| {b['order']} | {b['business_unit']} | {b['items']} | {b['mailbox_gb']} | "
                   f"{b['drive_gb']} | {short(b['start'])} | {short(b['end'])} |")
    out += ["", f"Transfer ends {short(p['transfer_end'])}; validation ends {short(p['validation_end'])}."]
    if p["warnings"]:
        out += [""] + [f"- Warning: {x}" for x in p["warnings"]]
    return "\n".join(out)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write(f"error: {message}\n")
        sys.exit(INPUT_ERROR)


def make_parser():
    ap = Parser(description="Plan a Microsoft 365 weekend migration window from measured "
                            "rehearsal throughput.",
                epilog="Exit codes: 0 FITS, 1 AT RISK, 2 DOES NOT FIT, 3 input or usage error.")
    ap.add_argument("inventory", help="CSV: id,business_unit,mailbox_gb,items,drive_gb")
    ap.add_argument("--tolerance", required=True, help="business-unit-tolerance-matrix.csv")
    ap.add_argument("--window-start", required=True, help="ISO datetime, e.g. 2026-11-20T18:00")
    ap.add_argument("--window-end", required=True, help="ISO datetime")
    ap.add_argument("--mail-gb-per-hour", type=float, required=True,
                    help="aggregate mail throughput MEASURED in your rehearsal")
    ap.add_argument("--files-gb-per-hour", type=float, required=True,
                    help="aggregate file throughput MEASURED in your rehearsal")
    ap.add_argument("--concurrency", type=int, default=1,
                    help="parallel lanes; the rates above must have been measured at this concurrency")
    ap.add_argument("--safety-margin-pct", type=float, default=20.0,
                    help="slack required as a percent of transfer time for FITS (default 20)")
    ap.add_argument("--dns-ttl-min", type=float, required=True, help="MX record TTL in minutes")
    ap.add_argument("--validation-min", type=float, required=True, help="time for validation")
    ap.add_argument("--rollback-min", type=float, required=True, help="time to execute a rollback")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--json", action="store_true")
    g.add_argument("--markdown", action="store_true")
    return ap


def main(argv=None):
    a = make_parser().parse_args(argv)
    try:
        plan = build_plan(read_inventory(a.inventory), read_tolerance(a.tolerance),
                          parse_time(a.window_start, "--window-start"),
                          parse_time(a.window_end, "--window-end"),
                          a.mail_gb_per_hour, a.files_gb_per_hour, a.concurrency,
                          a.safety_margin_pct, a.dns_ttl_min, a.validation_min, a.rollback_min)
    except (PlanError, OSError) as e:
        sys.stderr.write(f"error: {e}\n")
        return INPUT_ERROR
    if a.json:
        print(json.dumps(plan, indent=2))
    elif a.markdown:
        print(render_markdown(plan))
    else:
        print(render_text(plan))
    return EXIT[plan["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
