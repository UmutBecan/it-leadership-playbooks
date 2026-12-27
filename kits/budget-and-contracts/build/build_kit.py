#!/usr/bin/env python3
"""Build budget-and-contracts.xlsx and the CSV files from example_data.py.

For maintainers only; readers of the kit do not need it. Needs openpyxl, Windows and
Excel. Excel calculates the formulas once and the results are stored in the file, so
that previews show numbers.

    python build_kit.py              build the workbook, the CSV files and the decision paper
    python build_kit.py --pictures   also renew the README images
"""
import csv
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.pagebreak import Break
from openpyxl.worksheet.datavalidation import DataValidation

import example_data as d

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
ROOT = KIT.parent.parent
XLSX = KIT / "budget-and-contracts.xlsx"
STAMP = "2026-12-27T09:00:00Z"
LABEL = "Example data, invented. No figure comes from a real organization."

NAVY, GREY, INPUT, PALE, LINE = "1F3A5F", "44546A", "E3ECF9", "F3F4F6", "B8C0CC"
AMOUNT, CENTS, SIGNED = "#,##0", "#,##0.00", "+#,##0.00;-#,##0.00;0.00"
SIGNED0, DATE, PCT, QTY = "+#,##0;-#,##0;0", "yyyy-mm-dd", '0.0"%"', "General"
MONTH = "[$-409]mmm"
thin = Side(style="thin", color=LINE)
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
STATUS_COLOURS = {"Notice passed": ("F8D7DA", "5C0A14"), "End date passed": ("F8D7DA", "5C0A14"),
                  "Act now": ("FBDDBB", "4F2700"), "Prepare": ("FFF2BF", "463700"),
                  "On track": ("DCEFE0", "123D1E")}


class Sheets:
    """One set of linked sheets: the filled example, or the reader's blank copies."""

    def __init__(self, mine):
        self.mine = mine
        self.col = "D" if mine else "C"  # settings column on the Read me sheet
        self.n_contracts = 30 if mine else len(d.CONTRACTS)
        self.n_lines = 25 if mine else len(d.BUDGET)
        self.n_revisions = 30 if mine else len(d.REVISIONS)

    def name(self, base):
        return ("My " + base[0].lower() + base[1:]) if self.mine else base

    def ref(self, base, cell):
        return f"'{self.name(base)}'!{cell}"

    def setting(self, key):
        return f"'Read me'!${self.col}${SETTING_ROW[key]}"


SETTINGS = [
    ("as_of", "As-of date", d.AS_OF, DATE, "All statuses are counted from this date. It is typed, so the example never changes. In your own column you may type =TODAY()."),
    ("year", "First day of the budget year", d.YEAR_START, DATE, "Any month may be the first."),
    ("closed", "Months closed so far", d.CLOSED, "0", "Months with final actuals, 0 to 12."),
    ("currency", "Currency", "EUR", "@", "One currency for the whole file. Nothing is converted."),
    ("window", "'Prepare' window, days", 60, "0", "A contract shows Prepare this many days before the work must start."),
    ("ahead", "Look-ahead on the one page, days", 90, "0", "Contracts whose work must start within this many days are listed for management."),
    ("threshold", "Variance that needs a reason", d.THRESHOLD, AMOUNT, "Amount to date, over or under. Smaller differences are not discussed."),
    ("entity_a", "First entity", d.A, "@", "Write it the same way on the other sheets."),
    ("entity_b", "Second entity", d.B, "@", "Leave empty if there is only one."),
]
SETTING_FIRST = 13
SETTING_ROW = {s[0]: SETTING_FIRST + i for i, s in enumerate(SETTINGS)}


# ---------- small drawing helpers ----------

def put(ws, ref, value=None, fmt=None, bold=False, fill=None, color="1B1F24", size=11,
        wrap=False, h=None, v="center", box=False):
    c = ws[ref]
    c.value = value
    c.font = Font(name="Calibri", size=size, bold=bold, color=color)
    c.alignment = Alignment(horizontal=h, vertical=v, wrap_text=wrap, indent=1 if h == "left" else 0)
    if fmt:
        c.number_format = fmt
    if fill:
        c.fill = PatternFill("solid", fgColor=fill)
    if box:
        c.border = BOX
    return c


def title(ws, text, note, mine):
    put(ws, "A1", text, bold=True, size=16, color=NAVY)
    put(ws, "A2", "Your own data. Overwrite the blue cells." if mine else LABEL, bold=True, color="7A1F00")
    put(ws, "A3", note, color="3A424D")


def band(ws, row, first, last, text, colour):
    for c in range(first, last + 1):
        put(ws, f"{L(c)}{row}", None, fill=colour)
    put(ws, f"{L(first)}{row}", text, bold=True, color="FFFFFF", fill=colour)


def heads(ws, row, first, labels, colour, height=48):
    for i, text in enumerate(labels):
        put(ws, f"{L(first + i)}{row}", text, bold=True, color="FFFFFF", fill=colour, wrap=True,
            h="center", box=True)
    ws.row_dimensions[row].height = height


def cell(ws, ref, value=None, fmt=None, inp=False, **kw):
    return put(ws, ref, value, fmt, fill=INPUT if inp else kw.pop("fill", None), box=True, **kw)


def widths(ws, values):
    for i, w in enumerate(values):
        ws.column_dimensions[L(i + 1)].width = w


def page(ws, area, titles=None, tall=0, orientation="landscape"):
    ws.print_area = area
    ws.page_setup.orientation = orientation
    ws.page_setup.paperSize = 9
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, tall
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top, ws.page_margins.bottom = 0.45, 0.7
    ws.print_options.horizontalCentered = True
    ws.oddFooter.left.text = "&A"
    ws.oddFooter.center.text = "" if ws.title.startswith("My ") else "Example data, invented"
    ws.oddFooter.right.text = "Page &P of &N"
    if titles:
        ws.print_title_rows = titles
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 90


def choices(ws, ref, options):
    v = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True,
                       showErrorMessage=True, errorTitle="Choose from the list", error=" or ".join(options))
    ws.add_data_validation(v)
    v.add(ref)


def numeric(ws, ref, kind="decimal", low=0, high=10 ** 12, what="Type a number, 0 or more."):
    v = DataValidation(type=kind, operator="between", formula1=str(low), formula2=str(high),
                       allow_blank=True, showErrorMessage=True, errorTitle="Not usable", error=what)
    ws.add_data_validation(v)
    v.add(ref)


def dates_only(ws, ref):
    numeric(ws, ref, "date", 36526, 73050, "Type a real date, for example 2027-12-31.")


def status_colours(ws, ref, anchor):
    for text, (back, front) in STATUS_COLOURS.items():
        ws.conditional_formatting.add(ref, FormulaRule(
            formula=[f'{anchor}="{text}"'], fill=PatternFill("solid", bgColor=back),
            font=Font(color=front, bold=True)))


# ---------- sheets ----------
C0 = 7        # first contract row
B0 = 7        # first budget row
V0 = 7
R0 = 7


def contracts_sheet(wb, s):
    ws = wb.create_sheet(s.name("Contracts"))
    n, last = s.n_contracts, C0 + s.n_contracts - 1
    title(ws, "Contracts: what must be decided, and by when",
          "Notice deadline = end date - notice days. Start by = notice deadline - days needed to decide.", s.mine)
    band(ws, 5, 1, 13, "INPUT: type here", NAVY)
    band(ws, 5, 14, 18, "CALCULATED: do not type", GREY)
    heads(ws, 6, 1, ["Service", "Entity", "Budget line", "Owner", "Annual value now", "End date", "Notice, days",
                     "Renews by itself?", "Offers, days", "Legal, finance, purchasing, days",
                     "Preparation before notice, days", "Expected price change", "Change already in plan?"], NAVY, 64)
    heads(ws, 6, 14, ["Notice deadline", "Start by", "Days until start", "Status", "If nobody acts"], GREY, 64)
    asof, year = s.setting("as_of"), s.setting("year")
    band(ws, 5, 20, 34, "CALCULATED: next budget year by month, before and after the renewal", GREY)
    heads(ws, 6, 20, ["Service"], GREY, 64)
    for m in range(12):
        c = put(ws, f"{L(21 + m)}6", f'=IF({year}="","Month {m + 1}",EDATE({year},{12 + m}))', MONTH, bold=True, color="FFFFFF", fill=GREY, h="center", box=True)
    heads(ws, 6, 33, ["Next year", "Against today's value"], GREY, 64)
    put(ws, "AI6", "Order on the one page", color="5A6472", wrap=True, h="center")
    fmts = [None, None, None, None, AMOUNT, DATE, "0", None, "0", "0", "0", PCT, None]
    for i in range(n):
        r = C0 + i
        row = d.CONTRACTS[i] if not s.mine else [None] * 13
        for j in range(13):
            cell(ws, f"{L(j + 1)}{r}", row[j], fmts[j], inp=True, h="center" if j in (5, 7, 12) else None)
        cell(ws, f"N{r}", f'=IF(OR(A{r}="",F{r}=""),"",F{r}-G{r})', DATE, h="center")
        cell(ws, f"O{r}", f'=IF(N{r}="","",N{r}-I{r}-J{r}-K{r})', DATE, h="center")
        cell(ws, f"P{r}", f'=IF(OR(N{r}="",{asof}=""),"",O{r}-{asof})', "0")
        cell(ws, f"Q{r}", f'=IF(N{r}="","",IF({asof}="","Set as-of date",IF({asof}>F{r},"End date passed",'
             f'IF({asof}>N{r},"Notice passed",IF({asof}>=O{r},"Act now",IF(O{r}-{asof}<={s.setting("window")},"Prepare","On track"))))))', h="center")
        cell(ws, f"R{r}", f'=IF(N{r}="","",IF(H{r}="yes","Renews, new price",IF(H{r}="no","Service ends","Check contract")))', h="left")
        cell(ws, f"T{r}", f'=IF(A{r}="","",A{r})')
        for m in range(12):
            c = L(21 + m)
            cell(ws, f"{c}{r}", f'=IF(OR($N{r}="",{year}=""),"",$E{r}/12*(1+IF({c}$6>$F{r},$L{r}/100,0)))', AMOUNT)
        cell(ws, f"AG{r}", f'=IF(OR(N{r}="",{year}=""),"",SUM(U{r}:AF{r}))', AMOUNT, bold=True)
        cell(ws, f"AH{r}", f'=IF(AG{r}="","",AG{r}-E{r})', SIGNED0)
        put(ws, f"AI{r}", f'=IF(P{r}="","",IF(P{r}<={s.setting("ahead")},O{r}+ROW()/10000,""))', "0.0000", color="5A6472")
    t = last + 1
    for c in range(1, 19):
        cell(ws, f"{L(c)}{t}", None, fill=PALE)
    cell(ws, f"A{t}", "Total", bold=True, fill=PALE)
    cell(ws, f"E{t}", f"=SUM(E{C0}:E{last})", AMOUNT, bold=True, fill=PALE)
    cell(ws, f"T{t}", "Total", bold=True, fill=PALE)
    for c in range(21, 35):
        cell(ws, f"{L(c)}{t}", f"=SUM({L(c)}{C0}:{L(c)}{last})", SIGNED0 if c == 34 else AMOUNT, bold=True, fill=PALE)
    notes = ["Status: Act now = less time is left than the decision needs. Prepare = the work starts soon. Notice passed = the date to give notice has gone.",
             "Preparation counts only the work that must be finished before you can safely give notice. The rest of a move fits into the notice period.",
             "A month is charged at the new price if it begins after the end date. Only one renewal is applied."]
    for i, text in enumerate(notes):
        put(ws, f"A{t + 2 + i}", text, color="3A424D")
    status_colours(ws, f"Q{C0}:Q{last}", f"$Q{C0}")
    choices(ws, f"H{C0}:H{last}", ["yes", "no"])
    choices(ws, f"M{C0}:M{last}", ["yes", "no"])
    dates_only(ws, f"F{C0}:F{last}")
    numeric(ws, f"E{C0}:E{last}")
    numeric(ws, f"G{C0}:G{last}", "whole", 0, 1500, "Type whole days.")
    numeric(ws, f"I{C0}:K{last}", "whole", 0, 1500, "Type whole days.")
    numeric(ws, f"L{C0}:L{last}", "decimal", -100, 1000, "Type 8 for 8 percent.")
    widths(ws, [25, 10, 20, 19, 11, 12, 8, 9, 8, 12, 12, 10, 9, 12, 12, 9, 15, 19, 3, 25] + [9.5] * 12 + [11, 11, 11])
    ws.freeze_panes = f"B{C0}"
    page(ws, f"A1:R{t + 4},T5:AH{t}")
    return ws


def budget_rows(s):
    """First row of the plan, actuals and forecast blocks."""
    n = s.n_lines
    return B0, B0 + n + 5, B0 + 2 * (n + 5)


def budget_sheet(wb, s):
    ws = wb.create_sheet(s.name("Budget"))
    n = s.n_lines
    p, a, f = budget_rows(s)
    title(ws, "Budget: plan, actuals and forecast",
          "Forecast = actuals of closed months + remaining plan + contract price changes + lasting variances + amounts that move to a later month.", s.mine)
    first = {"p": p, "a": a, "f": f}
    text = {"p": ("PLAN. Input: line, type, entity, driver, price, quantity, first month, months. The months are calculated.", NAVY),
            "a": ("ACTUALS. Input: the invoiced amount for each closed month.", NAVY),
            "f": ("FORECAST. Calculated: do not type.", GREY)}
    labels = {"p": ["Driver", "Price a month", "Quantity", "First month, 1-12", "Months charged"],
              "a": ["Driver", "Plan to date", "Actual to date", "", ""],
              "f": ["Driver", "Moves to a later month", "Forecast less plan", "", ""]}
    closed, V = s.setting("closed"), s.name("Variance")
    cn = s.name("Contracts")
    c1, c2 = C0, C0 + s.n_contracts - 1

    def rng(col):
        return f"'{cn}'!${col}${c1}:${col}${c2}"

    for key, r0 in first.items():
        band(ws, r0 - 2, 1, 21, *text[key])
        heads(ws, r0 - 1, 1, ["Line", "Type", "Entity"] + labels[key], text[key][1], 48)
        for m in range(12):
            put(ws, f"{L(9 + m)}{r0 - 1}", f'=IF({s.setting("year")}="","Month {m + 1}",EDATE({s.setting("year")},{m}))', MONTH, bold=True,
                color="FFFFFF", fill=text[key][1], h="center", box=True)
        heads(ws, r0 - 1, 21, ["Year"], text[key][1], 48)
        for i in range(n):
            r, rp, ra = r0 + i, p + i, a + i
            row = d.BUDGET[i] if not s.mine else None
            if key == "p":
                vals = [row[0], row[2], row[3], row[4], row[5], row[6], row[7], row[8]] if row else [None] * 8
                for j, v in enumerate(vals):
                    cell(ws, f"{L(j + 1)}{r}", v, [None, None, None, None, CENTS, QTY, "0", "0"][j], inp=True)
            else:
                for j in range(4):
                    cell(ws, f"{L(j + 1)}{r}", f'=IF({L(j + 1)}{rp}="","",{L(j + 1)}{rp})')
                for j in range(5, 9):
                    cell(ws, f"{L(j)}{r}", None, fill=PALE if j > 6 else None)
            for m in range(12):
                c = L(9 + m)
                if key == "p":
                    cell(ws, f"{c}{r}", f'=IF($A{r}="","",IF(AND({m + 1}>=$G{r},{m + 1}<$G{r}+$H{r}),$E{r}*$F{r},0))', AMOUNT)
                elif key == "a":
                    v = row[9][m] if row and m < d.CLOSED else None
                    cell(ws, f"{c}{r}", v, AMOUNT, inp=True)
                else:
                    changes = (f'SUMPRODUCT(({rng("C")}=$A{rp})*({rng("F")}<{c}${r0 - 1})*({rng("M")}<>"yes")'
                               f'*{rng("E")}*{rng("L")})/1200')
                    lasting = f"IF('{V}'!$O{V0 + i}=\"yes\",'{V}'!$D{V0 + i}*'{V}'!$E{V0 + i}-$E{rp}*$F{rp},0)"
                    cell(ws, f"{c}{r}", f'=IF(OR($A{rp}="",{s.setting("year")}=""),"",IF({m + 1}<={closed},{c}{ra},IF({c}{rp}=0,0,{c}{rp}+{changes}+{lasting})))', AMOUNT)
            if key == "a":
                cell(ws, f"E{r}", f'=IF(A{rp}="","",SUMPRODUCT((COLUMN(I{rp}:T{rp})-8<={closed})*I{rp}:T{rp}))', AMOUNT)
                cell(ws, f"F{r}", f'=IF(A{rp}="","",SUMPRODUCT((COLUMN(I{r}:T{r})-8<={closed})*I{r}:T{r}))', AMOUNT)
            if key == "f":
                cell(ws, f"E{r}", f"=IF(A{rp}=\"\",\"\",IF('{V}'!P{V0 + i}=\"yes\",-'{V}'!M{V0 + i},0))", AMOUNT)
                cell(ws, f"F{r}", f'=IF(U{r}="","",U{r}-U{rp})', SIGNED0)
            total = f"SUM(I{r}:T{r})"
            if key == "f":
                total = f'IF({s.setting("year")}="","",{total}+E{r})'
            cell(ws, f"U{r}", f'=IF($A{rp}="","",{total})', AMOUNT, bold=True)
        t = r0 + n
        for c in range(1, 22):
            cell(ws, f"{L(c)}{t}", None, fill=PALE)
        cell(ws, f"A{t}", "Total", bold=True, fill=PALE)
        for c in ([5, 6] if key != "p" else []) + list(range(9, 22)):
            cell(ws, f"{L(c)}{t}", f"=SUM({L(c)}{r0}:{L(c)}{t - 1})", SIGNED0 if key == "f" and c == 6 else AMOUNT, bold=True, fill=PALE)
    choices(ws, f"B{p}:B{p + n - 1}", ["OPEX", "CAPEX"])
    numeric(ws, f"E{p}:F{p + n - 1}")
    numeric(ws, f"G{p}:G{p + n - 1}", "whole", 1, 12, "Type 1 to 12.")
    numeric(ws, f"H{p}:H{p + n - 1}", "whole", 1, 12, "Type 1 to 12.")
    numeric(ws, f"I{a}:T{a + n - 1}", "decimal", -10 ** 12, 10 ** 12, "Type a number. A credit note is negative.")
    widths(ws, [22, 8, 10, 12, 12, 11, 8, 9] + [9] * 12 + [11])
    ws.freeze_panes = "B5"
    end = f + n
    put(ws, f"A{end + 2}", "Write each line name once. The contract, variance and revision sheets find the line by its name. "
        "An amount that moves to a later month is added to the year, not to one month.", color="3A424D")
    page(ws, f"A1:U{end + 2}")
    # Excel ignores manual page breaks when it fits to a width, so this sheet uses a fixed scale.
    ws.sheet_properties.pageSetUpPr.fitToPage = False
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = None
    ws.page_setup.scale = 60
    for r in (a - 3, f - 3) if s.mine else (f - 3,):
        ws.row_breaks.append(Break(id=r))
    return ws


def variance_sheet(wb, s):
    ws = wb.create_sheet(s.name("Variance"))
    n, last = s.n_lines, V0 + s.n_lines - 1
    p, a, _ = budget_rows(s)
    bn, closed = s.name("Budget"), s.setting("closed")
    title(ws, "Variance to date: price, volume or timing",
          "Price = (actual price - planned price) x actual quantity. Volume = (actual quantity - planned quantity) x planned price. "
          "Timing = months not charged as planned. A late start is timing, not a saving.", s.mine)
    band(ws, 5, 1, 3, "CALCULATED", GREY)
    band(ws, 5, 4, 5, "INPUT: type here", NAVY)
    band(ws, 5, 6, 14, "CALCULATED: do not type", GREY)
    band(ws, 5, 15, 17, "INPUT: mark by hand, give a reason", NAVY)
    band(ws, 5, 18, 19, "CALCULATED", GREY)
    heads(ws, 6, 1, ["Line", "Planned price", "Planned quantity"], GREY, 64)
    heads(ws, 6, 4, ["Actual price a month", "Actual quantity"], NAVY, 64)
    heads(ws, 6, 6, ["Months planned", "Months charged", "Plan to date", "Actual to date", "Variance", "Price effect",
                     "Volume effect", "Timing effect", "Not explained"], GREY, 64)
    heads(ws, 6, 15, ["Price or volume change lasts?", "Missing months still to pay this year?", "Reason"], NAVY, 64)
    heads(ws, 6, 18, ["Price effect, full year", "Volume effect, full year"], GREY, 64)
    put(ws, "T6", "Main cause", color="5A6472", wrap=True, h="center")
    put(ws, "U6", "Order on the one page", color="5A6472", wrap=True, h="center")
    for i in range(n):
        r, rp, ra = V0 + i, p + i, a + i
        v = d.VARIANCE[d.BUDGET[i][0]] if not s.mine else (None,) * 5
        b = f"'{bn}'!"
        blank = f'IF($A{r}="","",'
        cell(ws, f"A{r}", f'=IF({b}A{rp}="","",{b}A{rp})')
        cell(ws, f"B{r}", f"={blank}{b}E{rp})", CENTS)
        cell(ws, f"C{r}", f"={blank}{b}F{rp})", QTY)
        cell(ws, f"D{r}", v[0], CENTS, inp=True)
        cell(ws, f"E{r}", v[1], QTY, inp=True)
        cell(ws, f"F{r}", f"={blank}SUMPRODUCT((COLUMN({b}I{rp}:T{rp})-8<={closed})*({b}I{rp}:T{rp}<>0)))", "0")
        cell(ws, f"G{r}", f"={blank}SUMPRODUCT((COLUMN({b}I{ra}:T{ra})-8<={closed})*({b}I{ra}:T{ra}<>0)))", "0")
        cell(ws, f"H{r}", f"={blank}{b}E{ra})", CENTS)
        cell(ws, f"I{r}", f"={blank}{b}F{ra})", CENTS)
        cell(ws, f"J{r}", f"={blank}I{r}-H{r})", SIGNED, bold=True)
        cell(ws, f"K{r}", f"={blank}(D{r}-B{r})*E{r}*G{r})", SIGNED)
        cell(ws, f"L{r}", f"={blank}(E{r}-C{r})*B{r}*G{r})", SIGNED)
        cell(ws, f"M{r}", f"={blank}(G{r}-F{r})*B{r}*C{r})", SIGNED)
        cell(ws, f"N{r}", f"={blank}ROUND(J{r}-K{r}-L{r}-M{r},2))", SIGNED)
        cell(ws, f"O{r}", v[2] or None, inp=True, h="center")
        cell(ws, f"P{r}", v[3] or None, inp=True, h="center")
        cell(ws, f"Q{r}", v[4] or None, inp=True, wrap=True, h="left")
        full = f"SUMPRODUCT((COLUMN({b}I{rp}:T{rp})-8>{closed})*({b}I{rp}:T{rp}<>0))"
        cell(ws, f"R{r}", f'={blank}IF(O{r}="yes",(D{r}-B{r})*E{r}*(G{r}+{full}),K{r}))', SIGNED)
        cell(ws, f"S{r}", f'={blank}IF(O{r}="yes",(E{r}-C{r})*B{r}*(G{r}+{full}),L{r}))', SIGNED)
        put(ws, f"T{r}", f'={blank}IF(ABS(J{r})<0.005,"",IF(ABS(N{r})>=MAX(ABS(K{r}),ABS(L{r}),ABS(M{r})),"Not explained",'
            f'IF(ABS(M{r})>=MAX(ABS(K{r}),ABS(L{r})),"Timing",IF(AND(ABS(K{r})>0.005,ABS(L{r})>0.005),"Price and volume",IF(ABS(K{r})>ABS(L{r}),"Price","Volume"))))))', color="5A6472")
        put(ws, f"U{r}", f'=IF($A{r}="",0,IF(ABS(J{r})<0.005,0,ABS(J{r})+ROW()/1000000))', "0.000000", color="5A6472")
        if not s.mine:
            ws.row_dimensions[r].height = 31
    t = last + 1
    for c in range(1, 20):
        cell(ws, f"{L(c)}{t}", None, fill=PALE)
    cell(ws, f"A{t}", "Total", bold=True, fill=PALE)
    for c in (8, 9, 10, 11, 12, 13, 14, 18, 19):
        cell(ws, f"{L(c)}{t}", f"=SUM({L(c)}{V0}:{L(c)}{last})", CENTS if c < 10 else SIGNED, bold=True, fill=PALE)
    put(ws, f"A{t + 2}", "Price goes to the contract owner, volume to the department that uses the service. "
        "A bold orange variance is over the threshold on the Read me sheet and needs a reason.", color="3A424D")
    put(ws, f"A{t + 3}", "'Not explained' above zero means the typed price and quantity do not match the invoices: check them first.", color="3A424D")
    ws.conditional_formatting.add(f"J{V0}:J{last}", FormulaRule(
        formula=[f'AND(ISNUMBER($J{V0}),ABS($J{V0})>={s.setting("threshold")},{s.setting("threshold")}<>"")'],
        fill=PatternFill("solid", bgColor="FBDDBB"), font=Font(color="4F2700", bold=True)))
    choices(ws, f"O{V0}:P{last}", ["yes", "no"])
    numeric(ws, f"D{V0}:E{last}")
    widths(ws, [21, 10.5, 9, 10.5, 9, 8.5, 8.5, 11, 11, 12, 10.5, 10.5, 12, 10, 10, 12, 36, 11, 11, 17, 13])
    ws.freeze_panes = f"B{V0}"
    page(ws, f"A1:S{t + 3}", tall=1 if not s.mine else 0)
    return ws


O_YEAR, O_TOTAL, O_RUN, O_EVEN = 20, 27, 32, 39


def options_sheet(wb, s):
    ws = wb.create_sheet(s.name("Renewal options"))
    title(ws, "Renewal options: cost over the whole term",
          "One contract at a time. Copy this sheet for the next one.", s.mine)
    o = None if s.mine else d.OPTIONS
    cn, c1, c2 = s.name("Contracts"), C0, C0 + s.n_contracts - 1
    band(ws, 5, 1, 5, "INPUT: type in the blue cells", NAVY)

    def lab(r, text, note=""):
        cell(ws, f"A{r}", text)
        cell(ws, f"E{r}", note, color="3A424D", wrap=True, h="left")

    lab(6, "Contract", "Written as on the Contracts sheet.")
    lab(7, "Term to compare, years", "1 to 5. Use the same term for every option.")
    lab(8, "Annual value now", "Found on the Contracts sheet.")
    cell(ws, "B6", o and o["contract"], inp=True)
    cell(ws, "B7", o and o["years"], "0", inp=True)
    cell(ws, "B8", f"=IF(B6=\"\",\"\",IFERROR(INDEX('{cn}'!E{c1}:E{c2},MATCH(B6,'{cn}'!A{c1}:A{c2},0)),\"Not found\"))", AMOUNT, h="right")
    heads(ws, 10, 1, ["", "Stay as is", "Renew smaller", "Change provider", "Note"], NAVY, 20)
    rows = [
        (11, "Price a year at the start", '=IF(ISNUMBER(B8),B8,"")', '=IF(ISNUMBER(B8),B8,"")', o and o["change"]["annual"], AMOUNT, "New provider: the price quoted for year 1."),
        (12, "Units removed", 0, o and o["smaller"]["units"], 0, PCT, "Unused servers, users or capacity. Type 15 for 15 percent."),
        (13, "Yearly price increase", f"=IF(B6=\"\",\"\",IFERROR(INDEX('{cn}'!L{c1}:L{c2},MATCH(B6,'{cn}'!A{c1}:A{c2},0)),\"\"))",
         o and o["smaller"]["increase"], o and o["change"]["increase"], PCT, "Stay: from the Contracts sheet. Others: the cap you can get in writing."),
        (14, "Increase already in year 1?", "yes", "yes", "no", None, "The current price rises at renewal. A new quote starts at the quoted price."),
        (15, "One-off cost", 0, o and o["smaller"]["one_off"], o and o["change"]["one_off"], AMOUNT, "Clean-up, migration, exit fee, internal days."),
        (16, "Months of parallel running", 0, 0, o and o["change"]["months"], "0.0", "Both providers are paid. Be honest here: it decides the result."),
        (17, "Cost of a parallel month", None, None, '=IF(ISNUMBER(B11),B11*(1+IF(B14="yes",B13/100,0))/12,"")', AMOUNT, "The current provider at the renewed price."),
    ]
    for r, text, b, c, dd, fmt, note in rows:
        lab(r, text, note)
        for col, v in zip("BCD", (b, c, dd)):
            calc = isinstance(v, str) and v.startswith("=")
            cell(ws, f"{col}{r}", v, fmt, inp=not calc and r != 17, h="right", **({"fill": PALE} if r == 17 and col != "D" else {}))
    band(ws, 19, 1, 5, "CALCULATED: cost of each year", GREY)
    ok = 'OR($B$6="",{c}11="",$B$7="")'
    for k in range(5):
        r = O_YEAR + k
        lab(r, f"Year {k + 1}")
        for c in "BCD":
            cell(ws, f"{c}{r}", f'=IF({ok.format(c=c)},"",IF({k + 1}>$B$7,0,{c}$11*(1-{c}$12/100)*(1+{c}$13/100)^({k}+IF({c}$14="yes",1,0))))', AMOUNT)
    lab(25, "One-off cost")
    lab(26, "Parallel running")
    lab(O_TOTAL, "Whole-term cost", "")
    lab(28, "Average a year")
    lab(29, "Against staying")
    for c in "BCD":
        e = ok.format(c=c)
        cell(ws, f"{c}25", f'=IF({e},"",{c}15)', AMOUNT)
        cell(ws, f"{c}26", f'=IF({e},"",{c}16*N($D$17))', AMOUNT)
        cell(ws, f"{c}{O_TOTAL}", f'=IF({e},"",SUM({c}{O_YEAR}:{c}26))', AMOUNT, bold=True, fill=PALE)
        cell(ws, f"{c}28", f'=IF({e},"",{c}{O_TOTAL}/$B$7)', AMOUNT)
        cell(ws, f"{c}29", f'=IF({e},"",{c}{O_TOTAL}-$B${O_TOTAL})', SIGNED0)
    cell(ws, f"A{O_TOTAL}", "Whole-term cost", bold=True, fill=PALE)
    cell(ws, f"E{O_TOTAL}", f'=IF(COUNT(B{O_TOTAL}:D{O_TOTAL})<3,"","Lowest: "&INDEX(B10:D10,MATCH(MIN(B{O_TOTAL}:D{O_TOTAL}),B{O_TOTAL}:D{O_TOTAL},0)))', bold=True, fill=PALE, h="left")
    band(ws, 31, 1, 5, "CALCULATED: running total, one-off costs paid in year 1", GREY)
    for k in range(5):
        r = O_RUN + k
        lab(r, f"End of year {k + 1}")
        for c in "BCD":
            cell(ws, f"{c}{r}", f'=IF({ok.format(c=c)},"",IF({k + 1}>$B$7,"",SUM({c}${O_YEAR}:{c}{O_YEAR + k})+{c}$25+{c}$26))', AMOUNT)
    band(ws, 38, 1, 5, "CALCULATED: break-even of changing provider", GREY)
    heads_row = O_EVEN
    for c, text in zip("ABCDE", ("", "Against staying", "Against renewing smaller", "", "How to read it")):
        cell(ws, f"{c}{heads_row}", text, bold=True, wrap=True, fill=PALE, h="left" if c == "E" else "center")
    ws.row_dimensions[heads_row].height = 32
    ready = f"COUNT($B${O_TOTAL}:$D${O_TOTAL})<3"
    lab(40, "Parallel months at which the cost is equal", "Changing is cheaper only below this number. A minus sign: never cheaper.")
    lab(41, "One-off cost at which the cost is equal", "With the parallel months typed above.")
    lab(42, "Running total is lower from year", "'Not in term' means the move does not pay back before the contract ends.")
    for c, other in (("B", "B"), ("C", "C")):
        cell(ws, f"{c}40", f'=IF({ready},"",IF($D$17=0,"",({other}{O_TOTAL}-($D${O_TOTAL}-$D$26))/$D$17))', "0.00;-0.00")
        cell(ws, f"{c}41", f'=IF({ready},"",{other}{O_TOTAL}-($D${O_TOTAL}-$D$25))', AMOUNT)
        test = '"Not in term"'
        for k in reversed(range(5)):
            r = O_RUN + k
            test = f"IF(AND(ISNUMBER($D{r}),$D{r}<{other}{r}),{k + 1},{test})"
        cell(ws, f"{c}42", f'=IF({ready},"",{test})', "0", h="right")
    for r in (40, 41, 42):
        cell(ws, f"D{r}", None, fill=PALE)
    for r in (13, 14, 40, 42):
        ws.row_dimensions[r].height = 31
    choices(ws, "B14:D14", ["yes", "no"])
    numeric(ws, "B7", "whole", 1, 5, "Type 1 to 5.")
    numeric(ws, "B15:D16")
    numeric(ws, "B12:D12", "decimal", 0, 100, "Type 15 for 15 percent.")
    numeric(ws, "B13:D13", "decimal", -100, 1000, "Type 8 for 8 percent.")
    if not s.mine:
        put(ws, "A44", "In this example the new provider is the cheapest per year and beats staying, but renewing smaller costs less over the term.", bold=True, color=NAVY)
    widths(ws, [40, 17, 17, 17, 52])
    page(ws, "A1:E44", tall=1)
    return ws


def revisions_sheet(wb, s):
    ws = wb.create_sheet(s.name("Revisions"))
    n, last = s.n_revisions, R0 + s.n_revisions - 1
    p, _, _ = budget_rows(s)
    bn = s.name("Budget")
    lines = f"'{bn}'!$A${p}:$A${p + s.n_lines - 1}"
    totals = f"'{bn}'!$U${p}:$U${p + s.n_lines - 1}"
    title(ws, "Revisions: every approved change to the plan",
          "First log the change here, then change the price or quantity on the Budget sheet. The last column checks that both agree.", s.mine)
    band(ws, 5, 1, 6, "INPUT: type here", NAVY)
    band(ws, 5, 7, 8, "CALCULATED: do not type", GREY)
    heads(ws, 6, 1, ["Date", "Line", "Old value, year", "New value, year", "Reason", "Approved by (role)"], NAVY, 34)
    heads(ws, 6, 7, ["Change", "Agrees with Budget?"], GREY, 34)
    for i in range(n):
        r = R0 + i
        row = d.REVISIONS[i] if not s.mine else [None] * 6
        for j, fmt in enumerate((DATE, None, AMOUNT, AMOUNT, None, None)):
            cell(ws, f"{L(j + 1)}{r}", row[j], fmt, inp=True, wrap=j == 4, h="center" if j == 0 else None)
        cell(ws, f"G{r}", f'=IF(B{r}="","",D{r}-C{r})', SIGNED0)
        later = f"COUNTIF(B{r + 1}:B{last + 1},B{r})>0"
        cell(ws, f"H{r}", f'=IF(B{r}="","",IF(COUNTIF({lines},B{r})=0,"Line not found",IF({later},"Replaced later",'
             f'IF(ABS(SUMIF({lines},B{r},{totals})-D{r})<0.5,"Yes","No: check Budget"))))', h="center")
    t = last + 1
    for c in range(1, 9):
        cell(ws, f"{L(c)}{t}", None, fill=PALE)
    cell(ws, f"A{t}", "Total", bold=True, fill=PALE)
    cell(ws, f"G{t}", f"=SUM(G{R0}:G{last})", SIGNED0, bold=True, fill=PALE)
    dates_only(ws, f"A{R0}:A{last}")
    numeric(ws, f"C{R0}:D{last}")
    widths(ws, [13, 24, 14, 14, 52, 22, 12, 20])
    ws.freeze_panes = f"A{R0}"
    page(ws, f"A1:H{t}")
    return ws


def one_page(wb, s):
    ws = wb.create_sheet(s.name("One page"))
    p, a, f = budget_rows(s)
    n = s.n_lines
    bn, cn, vn, on = (s.name(x) for x in ("Budget", "Contracts", "Variance", "Renewal options"))
    c1, c2 = C0, C0 + s.n_contracts - 1
    v1, v2 = V0, V0 + n - 1
    rt = R0 + s.n_revisions
    title(ws, "IT budget and contracts: one page for management", None, s.mine)
    put(ws, "A3", "As of")
    put(ws, "B3", f'=IF({s.setting("as_of")}="","",{s.setting("as_of")})', DATE, bold=True, h="left")
    put(ws, "C3", "Currency", h="right")
    put(ws, "D3", f'=IF({s.setting("currency")}="","",{s.setting("currency")})', bold=True)
    put(ws, "E3", "Months closed", h="right")
    put(ws, "F3", f'=IF({s.setting("closed")}="","",{s.setting("closed")})', "0", bold=True, h="left")

    band(ws, 5, 1, 8, "1. Budget and forecast for the year", GREY)
    heads(ws, 6, 1, ["", "OPEX", "CAPEX", None, None, "Total"], NAVY, 20)
    for c, key in (("D", "entity_a"), ("E", "entity_b")):
        put(ws, f"{c}6", f'=IF({s.setting(key)}="","",{s.setting(key)})', bold=True, color="FFFFFF", fill=NAVY, h="center", box=True)

    def total(r0, col, by, crit):
        return f"SUMIF('{bn}'!${by}${p}:${by}${p + n - 1},{crit},'{bn}'!${col}${r0}:${col}${r0 + n - 1})"

    def line(r, label, r0, col):
        cell(ws, f"A{r}", label, bold=r in (7, 9))
        for c, by, crit in (("B", "B", '"OPEX"'), ("C", "B", '"CAPEX"'), ("D", "C", "D$6"), ("E", "C", "E$6")):
            cell(ws, f"{c}{r}", "=" + total(r0, col, by, crit), AMOUNT)
        cell(ws, f"F{r}", f"='{bn}'!{col}{r0 + n}", AMOUNT, bold=True)

    line(7, "Current budget", p, "U")
    line(8, "Actual to date", a, "F")
    line(9, "Forecast for the year", f, "U")
    cell(ws, "A10", "Forecast less budget")
    for c in "BCDEF":
        cell(ws, f"{c}10", f"={c}9-{c}7", SIGNED0, bold=c == "F")
    cell(ws, "G6", "Original budget", fill=PALE, h="left")
    cell(ws, "H6", f"=F7-H7", AMOUNT, h="right")
    cell(ws, "G7", "Approved revisions", fill=PALE, h="left")
    cell(ws, "H7", f"='{s.name('Revisions')}'!G{rt}", SIGNED0, h="right")
    cell(ws, "G8", "Contracts, today's value", fill=PALE, h="left")
    cell(ws, "H8", f"='{cn}'!E{c2 + 1}", AMOUNT, h="right")
    cell(ws, "G9", "Contracts, next year", fill=PALE, h="left")
    cell(ws, "H9", f"='{cn}'!AG{c2 + 1}", AMOUNT, h="right")

    band(ws, 12, 1, 8, "2. Five largest variances to date", GREY)
    for c, x in zip("ABCD", ("Line", "Variance", "Main cause", "Reason")):
        cell(ws, f"{c}13", x, bold=True, fill=PALE, h="left" if c in "CD" else "right" if c == "B" else None)
    for c in "EFGH":
        cell(ws, f"{c}13", None, fill=PALE)
    ws.merge_cells("D13:H13")
    key = f"'{vn}'!$U${v1}:$U${v2}"
    for k in range(5):
        r = 14 + k
        big = f"LARGE({key},{k + 1})"
        pos = f"MATCH({big},{key},0)"

        def pick(col):
            return f"=IF({big}=0,\"\",INDEX('{vn}'!${col}${v1}:${col}${v2},{pos}))"
        cell(ws, f"A{r}", pick("A"))
        cell(ws, f"B{r}", pick("J"), SIGNED0, bold=True)
        cell(ws, f"C{r}", pick("T"), h="left")
        cell(ws, f"D{r}", f"=IF({big}=0,\"\",IF(INDEX('{vn}'!$Q${v1}:$Q${v2},{pos})=\"\",\"No reason given\",INDEX('{vn}'!$Q${v1}:$Q${v2},{pos})))", h="left")
        for c in "EFGH":
            cell(ws, f"{c}{r}")
        ws.merge_cells(f"D{r}:H{r}")

    band(ws, 20, 1, 8, "3. Contracts that need a decision soon", GREY)
    for c, x in zip("ABCDEFGH", ("Service", "Status", "Start by", "Notice deadline", "End date", "Annual value", "If nobody acts", "Owner")):
        cell(ws, f"{c}21", x, bold=True, fill=PALE, h="center" if c in "BCDE" else "left" if c in "GH" else None)
    order = f"'{cn}'!$AI${c1}:$AI${c2}"
    for k in range(6):
        r = 22 + k
        for c, col, fmt in zip("ABCDEFGH", "AQONFERD", (None, None, DATE, DATE, DATE, AMOUNT, None, None)):
            cell(ws, f"{c}{r}", f"=IF(COUNT({order})<{k + 1},\"\",INDEX('{cn}'!${col}${c1}:${col}${c2},MATCH(SMALL({order},{k + 1}),{order},0)))",
                 fmt, h="center" if c in "BCDE" else "left" if c in "GH" else None)
    put(ws, "A28", f'=IF(COUNT({order})>6,COUNT({order})-6&" more on the Contracts sheet.","No other contract must start within the look-ahead period.")', color="3A424D")
    status_colours(ws, "B22:B27", "$B22")

    band(ws, 30, 1, 8, "4. Whole-term cost of the contract under review", GREY)
    cell(ws, "A31", f"=IF('{on}'!B6=\"\",\"\",'{on}'!B6&\", \"&'{on}'!B7&\" years\")", bold=True, fill=PALE)
    for c, src in zip("BCD", "BCD"):
        cell(ws, f"{c}31", f"='{on}'!{src}10", bold=True, fill=PALE, h="center")
        cell(ws, f"{c}32", f"='{on}'!{src}{O_TOTAL}", AMOUNT)
    cell(ws, "A32", "Whole-term cost")
    for c in "EFGH":
        cell(ws, f"{c}31", None, fill=PALE)
        cell(ws, f"{c}32")
    cell(ws, "E32", f"='{on}'!E{O_TOTAL}", bold=True, h="left")
    ws.merge_cells("E31:H31")
    ws.merge_cells("E32:H32")

    band(ws, 34, 1, 8, "5. Decisions requested. INPUT: type here", NAVY)
    for c, x in zip("ABCDEFGH", ("Decision", "", "", "", "", "", "By when", "From whom")):
        cell(ws, f"{c}35", x, bold=True, fill=PALE, h="center" if c == "G" else "left" if c == "H" else None)
    ws.merge_cells("A35:F35")
    for k in range(3):
        r = 36 + k
        row = d.DECISIONS[k] if not s.mine else (None,) * 3
        for c in "ABCDEF":
            cell(ws, f"{c}{r}", None, inp=True)
        ws[f"A{r}"].value = row[0]
        ws.merge_cells(f"A{r}:F{r}")
        cell(ws, f"G{r}", row[1], DATE, inp=True, h="center")
        cell(ws, f"H{r}", row[2], inp=True, h="left")
    widths(ws, [27, 17, 17, 17, 14, 14, 24, 21])
    page(ws, "A1:H38", tall=1)
    return ws


def read_me(ws, sets):
    put(ws, "A1", "IT budget and contract decision workbook", bold=True, size=16, color=NAVY)
    put(ws, "A2", LABEL, bold=True, color="7A1F00")
    text = [
        "Answers three questions: which contract must be decided now, what staying, renewing smaller or changing provider costs over the whole term,",
        "and whether an overspend comes from price, volume or timing. Plain formulas: no macros, no links to other files, nothing to sign in to.",
        "",
        "1. Read the filled sheets first: Contracts, Budget, Variance, Renewal options, Revisions, One page.",
        "2. Fill column D below, then the blue cells on the sheets whose names begin with 'My'. They have the same formulas and are empty.",
        "3. Typing in a white or grey cell overwrites a formula. Keep an untouched copy of the file.",
    ]
    for i, t in enumerate(text):
        put(ws, f"A{4 + i}", t)
    band(ws, 11, 1, 5, "SETTINGS. INPUT: type in the blue cells. The first two are required", NAVY)
    for c, x in zip("ABCDE", ("Setting", "", "Example", "Yours (My sheets)", "Meaning")):
        cell(ws, f"{c}12", x, bold=True, fill=PALE, h="center" if c in "CD" else "left" if c == "E" else None)
    ws.merge_cells("A12:B12")
    for i, (key, label, value, fmt, note) in enumerate(SETTINGS):
        r = SETTING_FIRST + i
        cell(ws, f"A{r}", label)
        cell(ws, f"B{r}")
        ws.merge_cells(f"A{r}:B{r}")
        cell(ws, f"C{r}", value, fmt, inp=True, h="center")
        cell(ws, f"D{r}", value if key in ("window", "ahead") else None, fmt, inp=True, h="center")
        cell(ws, f"E{r}", note, wrap=True, color="3A424D", h="left")
    ws.row_dimensions[SETTING_FIRST].height = 31
    r = SETTING_FIRST + len(SETTINGS) + 1
    band(ws, r, 1, 5, "CHECKS. CALCULATED: every line should be 0", GREY)
    checks = ["Contracts whose budget line is not on the Budget sheet", "Budget lines written more than once",
              "Variances over the threshold without a reason", "Variances not explained by price, volume or timing",
              "Revisions that do not agree with the Budget sheet"]
    for i, label in enumerate(checks):
        q = r + 1 + i
        cell(ws, f"A{q}", label)
        cell(ws, f"B{q}")
        ws.merge_cells(f"A{q}:B{q}")
        cell(ws, f"E{q}", ("A contract without a line is missing from the forecast.", "Sums by name would count twice.",
                           "", "The typed price or quantity does not match the invoices.", "")[i], color="3A424D", h="left")
        for s in sets:
            p, _, _ = budget_rows(s)
            lines = f"'{s.name('Budget')}'!$A${p}:$A${p + s.n_lines - 1}"
            cl = f"'{s.name('Contracts')}'!$C${C0}:$C${C0 + s.n_contracts - 1}"
            cs = f"'{s.name('Contracts')}'!$A${C0}:$A${C0 + s.n_contracts - 1}"
            v, e = f"'{s.name('Variance')}'!", V0 + s.n_lines - 1
            rv = f"'{s.name('Revisions')}'!$H${R0}:$H${R0 + s.n_revisions - 1}"
            formula = [
                f'=SUMPRODUCT(({cs}<>"")*(COUNTIF({lines},{cl})=0))',
                f'=SUMPRODUCT(({lines}<>"")*(COUNTIF({lines},{lines})>1))',
                f'=IF({s.setting("threshold")}="",0,SUMPRODUCT(({v}$U${V0}:$U${e}>={s.setting("threshold")})*({v}$Q${V0}:$Q${e}="")*({v}$U${V0}:$U${e}>0)))',
                f'=COUNTIF({v}$N${V0}:$N${e},">0.5")+COUNTIF({v}$N${V0}:$N${e},"<-0.5")',
                f'=COUNTIF({rv},"Line not found")+COUNTIF({rv},"No*")',
            ][i]
            cell(ws, f"{s.col}{q}", formula, "0", h="center", bold=True)
    last = r + len(checks)
    ws.conditional_formatting.add(f"C{r + 1}:D{last}", FormulaRule(
        formula=[f"C{r + 1}>0"], fill=PatternFill("solid", bgColor="F8D7DA"), font=Font(color="5C0A14", bold=True)))
    q = last + 2
    band(ws, q, 1, 5, "LIMITS", GREY)
    for i, t in enumerate([
        "No tax, no currency conversion, no discounting of later years, no depreciation of CAPEX. This is not accounting or legal advice.",
        "Notice days are calendar days to the day the supplier must have the notice. Read the contract: some ask for a set form, or for the end of a month or quarter.",
        "After a renewal, enter the new end date and set the price change again. Otherwise the increase is counted twice.",
        "Prices and quantities are averages for the period. A line that changes in mid-period shows a remainder under 'Not explained'.",
    ]):
        put(ws, f"A{q + 1 + i}", t)
    put(ws, f"A{q + 6}", "Umut Becan. CC BY 4.0. Source and updates: it-leadership-playbooks on GitHub.", color="3A424D")
    dates_only(ws, f"C{SETTING_ROW['as_of']}:D{SETTING_ROW['year']}")
    numeric(ws, f"C{SETTING_ROW['closed']}:D{SETTING_ROW['closed']}", "whole", 0, 12, "Type 0 to 12.")
    widths(ws, [30, 25, 14, 18, 78])
    page(ws, f"A1:E{q + 6}", tall=1)


def workbook():
    wb = Workbook()
    ws = wb.active
    ws.title = "Read me"
    sets = [Sheets(False), Sheets(True)]
    for s in sets:
        for make in (contracts_sheet, budget_sheet, variance_sheet, options_sheet, revisions_sheet, one_page):
            sheet = make(wb, s)
            sheet.sheet_properties.tabColor = "8A93A0" if s.mine else NAVY
    read_me(ws, sets)
    wb.active = 1
    for sheet in wb:
        sheet.sheet_view.tabSelected = sheet.title == "Contracts"
    wb.properties.creator = wb.properties.lastModifiedBy = "Umut Becan"
    wb.properties.title = "IT budget and contract decision workbook (example data, invented)"
    wb.calculation.fullCalcOnLoad = True
    return wb


# ---------- store the results Excel calculated ----------

def office(job, source, target):
    out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "excel.ps1"),
                          "-Job", job, "-Source", str(source), "-Target", str(target)],
                         capture_output=True, text=True)
    if out.returncode or not Path(target).exists():
        raise SystemExit(f"Office failed on {source}:\n{out.stdout}\n{out.stderr}")
    return out.stdout.strip()


def store_values(raw, tsv, target):
    """Copy raw to target with Excel's results as cached values, and fixed time stamps."""
    values = {}
    for text in Path(tsv).read_text(encoding="utf-8").splitlines():
        sheet, r, c, kind, value = text.split("\t")
        if kind == "e":
            raise SystemExit(f"formula error in {sheet} {L(int(c))}{r}")
        values[sheet, f"{L(int(c))}{r}"] = kind, value
    with zipfile.ZipFile(raw) as z:
        names = re.findall(r'<sheet [^>]*?name="([^"]+)"', z.read("xl/workbook.xml").decode())
        files = {i.filename: z.read(i) for i in z.infolist()}
    count = 0
    for i, sheet in enumerate(names, 1):
        def fill(m):
            nonlocal count
            count += 1
            kind, value = values.get((sheet, m.group(1)), ("s", ""))
            kinds = {"s": ' t="str"', "b": ' t="b"', "n": ""}[kind]
            return f'<c r="{m.group(1)}"{m.group(2)}{kinds}>{m.group(3)}<v>{escape(value)}</v></c>'
        part = f"xl/worksheets/sheet{i}.xml"
        files[part] = re.sub(r'<c r="([A-Z]+\d+)"((?: s="\d+")?)>(<f>.*?</f>)<v ?/?>(?:</v>)?</c>',
                             fill, files[part].decode(), flags=re.S).encode()
    core = files["docProps/core.xml"].decode()
    files["docProps/core.xml"] = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", STAMP, core).encode()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, (2026, 12, 27, 9, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return count


# ---------- CSV files ----------

def csv_files():
    o = d.OPTIONS
    with open(KIT / "example-contracts.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow("service entity budget_line owner annual_value end_date notice_days auto_renews offers_days approvals_days "
                   "preparation_days price_change_pct term_years smaller_units_pct smaller_increase_pct smaller_one_off "
                   "change_annual change_increase_pct change_one_off change_parallel_months note".split())
        for c in d.CONTRACTS:
            opt = [""] * 8
            if c[0] == o["contract"]:
                opt = [o["years"], *o["smaller"].values(), *o["change"].values()]
            w.writerow([*c[:12], *opt, "Example, invented"])
    ends = {c[2]: (c[5], c[3]) for c in d.CONTRACTS}
    with open(ROOT / "templates" / "it-budget-template.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["Category", "Line item", "Type (CAPEX/OPEX)", "Driver", "Unit cost (per month charged)", "Quantity",
                    "Months charged", "Annual cost", "Contract end", "Owner", "Notes"])
        for line, cat, kind, entity, driver, price, qty, _, months, _ in d.BUDGET:
            end, owner = ends.get(line, ("", "IT manager"))
            w.writerow([cat, line, kind, driver, f"{price:.2f}", qty, months, f"{price * qty * months:.2f}", end, owner,
                        f"Example, invented. {entity}"])


def pictures():
    """README images, taken from what Excel prints. Needs Poppler (pdftoppm) and Pillow."""
    from PIL import Image, ImageChops, ImageOps
    with tempfile.TemporaryDirectory() as tmp:
        office("pdf", XLSX, Path(tmp) / "kit.pdf")
        for number, name in ((2, "contracts"), (9, "one-page")):
            subprocess.run(["pdftoppm", "-r", "150", "-f", str(number), "-l", str(number), "-singlefile", "-png",
                            str(Path(tmp) / "kit.pdf"), str(Path(tmp) / name)], check=True)
            image = Image.open(Path(tmp) / f"{name}.png").convert("RGB")
            image = image.crop((0, 0, image.width, int(image.height * 0.905)))  # leave the page footer out
            left, top, right, bottom = ImageChops.difference(image, Image.new("RGB", image.size, "white")).getbbox()
            image = ImageOps.expand(image.crop((left, top, right, bottom)), 16, "white")
            image.quantize(128).save(KIT / "images" / f"{name}.png", optimize=True)


def main():
    csv_files()
    with tempfile.TemporaryDirectory() as tmp:
        raw, tsv = Path(tmp) / "raw.xlsx", Path(tmp) / "values.tsv"
        workbook().save(raw)
        office("values", raw, tsv)
        print("formulas stored:", store_values(raw, tsv, XLSX))
    import build_paper
    build_paper.build(KIT / "renewal-decision-paper-example.docx", STAMP)
    if "--pictures" in sys.argv:
        pictures()


if __name__ == "__main__":
    main()
