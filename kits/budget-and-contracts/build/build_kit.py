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
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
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
UNKNOWN = ("E6DDF3", "3B1560")  # an input is missing: not good and not bad
for _text in ("Data missing", "End date missing", "Name missing", "Set as-of date", "Set Prepare days"):
    STATUS_COLOURS[_text] = UNKNOWN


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
    ("closed", "Months closed so far", d.CLOSED, "0", "Months with final actuals, 0 to 12. Type 0 at the start of the year."),
    ("currency", "Currency", "EUR", "@", "One currency for the whole file. Nothing is converted."),
    ("window", "'Prepare' window, days", 60, "0", "A contract shows Prepare this many days before the work must start."),
    ("ahead", "Look-ahead on the one page, days", 90, "0", "Contracts whose work must start within this many days are listed for management."),
    ("threshold", "Variance that needs a reason", d.THRESHOLD, AMOUNT, "Amount to date, over or under. Smaller differences are not discussed."),
    ("entity_a", "First entity", d.A, "@", "Write it the same way on the other sheets."),
    ("entity_b", "Second entity", d.B, "@", "Leave empty if there is only one."),
]
SETTING_FIRST = 13
CHECK_FIRST, N_CHECKS = SETTING_FIRST + len(SETTINGS) + 2, 15
INPUT_CHECK, ROWS_CHECK, ERROR_CHECK = CHECK_FIRST + 5, CHECK_FIRST + 13, CHECK_FIRST + 14
WIDE = 2000  # rows read by those two checks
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
        if fill == INPUT:
            c.protection = Protection(locked=False)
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


def colour_if(ws, ref, formula, colours=UNKNOWN):
    ws.conditional_formatting.add(ref, FormulaRule(
        formula=[formula], fill=PatternFill("solid", bgColor=colours[0]), font=Font(color=colours[1], bold=True)))


def unknown_colour(ws, ref, anchor):
    colour_if(ws, ref, f'OR({anchor}="Unknown",{anchor}="Incomplete",LEFT({anchor},4)="Set ")')


def check_colour(ws, ref, anchor):
    colour_if(ws, ref, f'AND({anchor}<>"",{anchor}<>"OK")')


def from_list(ws, ref, source):
    """Offer the plan's line names; another name is allowed, and then reported as unmatched."""
    v = DataValidation(type="list", formula1=source, allow_blank=True, showErrorMessage=False)
    ws.add_data_validation(v)
    v.add(ref)


# ---------- sheets ----------
# A blank or unmatched input gives the text "Unknown" (or a message), never 0. Totals over
# such a row are "Unknown" too. Typed rows find their budget line by name, not by position.
C0 = 7        # first contract row
B0 = 7        # first budget row
V0 = 7
R0 = 7
KNOWN = '{"End date passed","Notice passed","Act now","Prepare","On track"}'
NO_ROWS = "Do not insert or delete rows: clear the cells instead. "
CONTINUED = "Next year's cost assumes that every contract is continued at the expected price, including those that do not renew by themselves."


def filled(first, last):
    return f'SUMPRODUCT(({first}:{last}<>"")*1)'


def unset(ref):
    """Blank or text where a number or a date belongs."""
    return f"COUNT({ref})=0"


def wide(sheet, first, last=None):
    """The same fixed rows of whole columns, whatever is inserted or deleted on the sheet."""
    return f"INDEX({sheet}${first}:${first},1):INDEX({sheet}${last or first}:${last or first},{WIDE})"


def has_entry(ref):
    return f'SUMPRODUCT(({ref}<>"")*1)'


def fixed_rows(ws, columns, *tables):
    """Rows with a heading, a total or a note in these columns, outside the tables."""
    inside = {r for first, count in tables for r in range(first, first + count)}
    return sum(any(ws[f"{c}{r}"].value is not None for c in columns)
               for r in range(1, ws.max_row + 1) if r not in inside)


def total(ref, bad="0"):
    """Sum of a calculated column. One unknown row, or one row in 'bad', makes it unknown."""
    return f'IF(COUNTIF({ref},"Unknown")+{bad}>0,"Unknown",IF(COUNT({ref})=0,"",SUM({ref})))'


def contracts_sheet(wb, s):
    ws = wb.create_sheet(s.name("Contracts"))
    n, last = s.n_contracts, C0 + s.n_contracts - 1
    title(ws, "Contracts: what must be decided, and by when",
          "Notice deadline = end date - notice days. Start by = notice deadline - days needed to decide.", s.mine)
    band(ws, 5, 1, 13, "INPUT: type here. A blank is not a zero: type 0 if there is none", NAVY)
    band(ws, 5, 14, 18, "CALCULATED: do not type", GREY)
    heads(ws, 6, 1, ["Service", "Entity", "Budget line", "Owner", "Annual value now", "End date", "Notice, days",
                     "Renews by itself?", "Offers, days", "Legal, finance, purchasing, days",
                     "Preparation before notice, days", "Expected price change", "Change already in plan?"], NAVY, 64)
    heads(ws, 6, 14, ["Notice deadline", "Start by", "Days until start", "Status", "If nobody acts"], GREY, 64)
    asof, year, window = s.setting("as_of"), s.setting("year"), s.setting("window")
    bp = budget_rows(s)[0]
    lines = f"'{s.name('Budget')}'!$A${bp}:$A${bp + s.n_lines - 1}"
    band(ws, 5, 20, 34, "CALCULATED: next budget year by month, before and after the renewal", GREY)
    heads(ws, 6, 20, ["Service"], GREY, 64)
    for m in range(12):
        c = put(ws, f"{L(21 + m)}6", f'=IF({unset(year)},"Month {m + 1}",EDATE({year},{12 + m}))', MONTH, bold=True, color="FFFFFF", fill=GREY, h="center", box=True)
    heads(ws, 6, 33, ["Next year", "Against today's value"], GREY, 64)
    put(ws, "AI6", "Order on the one page", color="5A6472", wrap=True, h="center")
    put(ws, "AJ6", "Can the forecast use it?", color="5A6472", wrap=True, h="center")
    fmts = [None, None, None, None, AMOUNT, DATE, "0", None, "0", "0", "0", PCT, None]
    for i in range(n):
        r = C0 + i
        row = d.CONTRACTS[i] if not s.mine else [None] * 13
        for j in range(13):
            cell(ws, f"{L(j + 1)}{r}", row[j], fmts[j], inp=True, h="center" if j in (5, 7, 12) else None)
        cell(ws, f"N{r}", f'=IF(COUNT(F{r}:G{r})<2,"",F{r}-G{r})', DATE, h="center")
        cell(ws, f"O{r}", f'=IF(COUNT(F{r}:G{r},I{r}:K{r})<5,"",N{r}-I{r}-J{r}-K{r})', DATE, h="center")
        cell(ws, f"P{r}", f'=IF(OR(O{r}="",{unset(asof)}),"",O{r}-{asof})', "0")
        cell(ws, f"Q{r}", f'=IF({filled(f"A{r}", f"M{r}")}=0,"",IF(A{r}="","Name missing",IF(F{r}="","End date missing",'
             f'IF({unset(asof)},IF(O{r}="","Data missing","Set as-of date"),IF({asof}>F{r},"End date passed",'
             f'IF({asof}>N{r},"Notice passed",IF(O{r}="","Data missing",IF({asof}>=O{r},"Act now",IF({unset(window)},"Set Prepare days",'
             f'IF(O{r}-{asof}<={window},"Prepare","On track"))))))))))', h="center")
        cell(ws, f"R{r}", f'=IF(Q{r}="","",IF(H{r}="yes","Renews, new price",IF(H{r}="no","Service ends","Check contract")))', h="left")
        cell(ws, f"T{r}", f'=IF(Q{r}="","",IF(A{r}="","(no name)",A{r}))')
        for m in range(12):
            c = L(21 + m)
            cell(ws, f"{c}{r}", f'=IF(ISNUMBER($AG{r}),$E{r}/12*(1+IF({c}$6>$F{r},$L{r}/100,0)),"")', AMOUNT)
        # The year is counted from the months after the end date, so that the months can depend on it.
        cell(ws, f"AG{r}", f'=IF(Q{r}="","",IF(OR(COUNT(E{r}:F{r},L{r})<3,{unset(year)}),"Unknown",'
             f'E{r}+E{r}/12*L{r}/100*SUMPRODUCT((U$6:AF$6>F{r})*1)))', AMOUNT, bold=True)
        cell(ws, f"AH{r}", f'=IF(ISNUMBER(AG{r}),AG{r}-E{r},AG{r})', SIGNED0)
        put(ws, f"AI{r}", f'=IF(Q{r}="","",IF(AND(O{r}="",OR(Q{r}="End date passed",Q{r}="Notice passed")),MIN(N{r},F{r})+ROW()/10000,IF(OR(P{r}="",A{r}=""),100000+ROW()/10000,IF(P{r}<=N({s.setting("ahead")}),O{r}+ROW()/10000,""))))', "0.0000", color="5A6472")
        put(ws, f"AJ{r}", f'=IF(Q{r}="","",IF(COUNTIF(A${C0}:A${last},A{r})>1,"Service name twice",IF(M{r}="yes","OK",IF(C{r}="","No budget line",IF(COUNTIF({lines},C{r})=0,"Line not on Budget",'
            f'IF(AND(M{r}="no",COUNT(E{r}:F{r},L{r})=3),"OK","Data missing"))))))', color="5A6472")
    t = last + 1
    for c in range(1, 19):
        cell(ws, f"{L(c)}{t}", None, fill=PALE)
    cell(ws, f"A{t}", "Total", bold=True, fill=PALE)
    rows = f'SUMPRODUCT((Q{C0}:Q{last}<>"")*1)'
    cell(ws, f"E{t}", f'=IF({rows}=0,"",IF(COUNT(E{C0}:E{last})<{rows},"Unknown",SUM(E{C0}:E{last})))', AMOUNT, bold=True, fill=PALE)
    cell(ws, f"T{t}", "Total", bold=True, fill=PALE)
    for c in range(21, 35):
        ref = f"{L(c)}{C0}:{L(c)}{last}"
        cell(ws, f"{L(c)}{t}", "=" + (total(ref) if c > 32 else f'IF(ISNUMBER($AG{t}),SUM({ref}),"")'),
             SIGNED0 if c == 34 else AMOUNT, bold=True, fill=PALE)
    notes = ["Status: Act now = less time is left than the decision needs. Prepare = the work starts soon. Notice passed = the date to give notice has gone.",
             "Preparation counts only the work that must be finished before you can safely give notice. The rest of a move fits into the notice period.",
             "A month is charged at the new price if it begins after the end date. Only one renewal is applied. A contract with a blank end date has no status. Blank days give none either, unless the end date or the notice deadline has already gone.",
             CONTINUED,
             NO_ROWS + "The empty copy holds 30 contracts at most. To sort, select all blue columns (A to M) of the rows and use Data > Sort."]
    for i, text in enumerate(notes):
        put(ws, f"A{t + 2 + i}", text, color="3A424D")
    status_colours(ws, f"Q{C0}:Q{last}", f"$Q{C0}")
    unknown_colour(ws, f"AG{C0}:AH{t}", f"AG{C0}")
    unknown_colour(ws, f"E{t}", f"E{t}")
    from_list(ws, f"C{C0}:C{last}", lines)
    choices(ws, f"H{C0}:H{last}", ["yes", "no"])
    choices(ws, f"M{C0}:M{last}", ["yes", "no"])
    dates_only(ws, f"F{C0}:F{last}")
    numeric(ws, f"E{C0}:E{last}")
    numeric(ws, f"G{C0}:G{last}", "whole", 0, 1500, "Type whole days.")
    numeric(ws, f"I{C0}:K{last}", "whole", 0, 1500, "Type whole days.")
    numeric(ws, f"L{C0}:L{last}", "decimal", -100, 1000, "Type 8 for 8 percent.")
    widths(ws, [25, 10, 20, 19, 11, 12, 8, 9, 8, 12, 12, 10, 9, 12, 12, 9, 17, 19, 3, 25] + [9.5] * 12 + [11, 11, 11, 18])
    ws.freeze_panes = f"B{C0}"
    page(ws, f"A1:R{t + 1 + len(notes)},T5:AH{t}")
    return ws


def budget_rows(s):
    """First row of the plan, actuals and forecast blocks."""
    n = s.n_lines
    return B0, B0 + n + 5, B0 + 2 * (n + 5)


def once(names, key):
    """Position of a name in a list; text if it is not there, or there more than once."""
    return f'IF(COUNTIF({names},{key})=1,MATCH({key},{names},0),IF(COUNTIF({names},{key})=0,"None","Twice"))'


def budget_sheet(wb, s):
    ws = wb.create_sheet(s.name("Budget"))
    n = s.n_lines
    p, a, f = budget_rows(s)
    title(ws, "Budget: plan, actuals and forecast",
          "Forecast = actuals of closed months + remaining plan + contract price changes + lasting variances + amounts that move to a later month.", s.mine)
    first = {"p": p, "a": a, "f": f}
    text = {"p": ("PLAN. Input: line, type, entity, driver, price, quantity, first month, months. The months are calculated.", NAVY),
            "a": ("ACTUALS. Input: line name as in the plan, and the invoiced amount for each closed month. Type 0 if nothing was invoiced: a blank is a missing invoice.", NAVY),
            "f": ("FORECAST. Calculated: do not type.", GREY)}
    labels = {"p": ["Driver", "Price a month", "Quantity", "First month, 1-12", "Months charged this year"],
              "a": ["Driver", "Plan to date", "Actual to date", "Months charged", "Months missing"],
              "f": ["Driver", "Moves to a later month", "Forecast less plan", "Place in actuals", "Place in variance"]}
    last_head = {"p": ["Year", "Check", "Plan to date", "Months planned to date", "Months planned later"],
                 "a": ["Typed so far", "Check"],
                 "f": ["Year", "Check", "Variance to date", "Order on the one page", "Lasting change a month"]}
    year, cn, vn = s.setting("year"), s.name("Contracts"), s.name("Variance")
    c1, c2, v1, v2 = C0, C0 + s.n_contracts - 1, V0, V0 + n - 1
    CL = "$B$4"
    given = s.setting("closed")
    put(ws, "A4", "Months closed")
    put(ws, "B4", f'=IF(COUNT({given})=0,"Unknown",IF(AND({given}>=0,{given}<=12,ROUND({given},0)={given}),{given},"Unknown"))', "0", bold=True, h="left")

    def rng(col):
        return f"'{cn}'!${col}${c1}:${col}${c2}"

    def var(col):
        return f"'{vn}'!${col}${v1}:${col}${v2}"

    def block(col, r0):
        return f"${col}${r0}:${col}${r0 + n - 1}"

    names, act = block("A", p), block("A", a)
    for key, r0 in first.items():
        band(ws, r0 - 2, 1, 22, *text[key])
        heads(ws, r0 - 1, 1, ["Line", "Type", "Entity"] + labels[key], text[key][1], 48)
        for m in range(12):
            put(ws, f"{L(9 + m)}{r0 - 1}", f'=IF({unset(year)},"Month {m + 1}",EDATE({year},{m}))', MONTH, bold=True,
                color="FFFFFF", fill=text[key][1], h="center", box=True)
        heads(ws, r0 - 1, 21, last_head[key][:2], text[key][1], 48)
        for j, x in enumerate(last_head[key][2:]):
            put(ws, f"{L(23 + j)}{r0 - 1}", x, color="5A6472", wrap=True, h="center")

    for i in range(n):
        row = d.BUDGET[i] if not s.mine else None
        # Plan
        r = p + i
        vals = [row[0], row[2], row[3], row[4], row[5], row[6], row[7], row[8]] if row else [None] * 8
        for j, v in enumerate(vals):
            cell(ws, f"{L(j + 1)}{r}", v, [None, None, None, None, CENTS, QTY, "0", "0"][j], inp=True)
        for m in range(12):
            cell(ws, f"{L(9 + m)}{r}", f'=IF(COUNT($E{r}:$H{r})<4,"",IF(AND({m + 1}>=$G{r},{m + 1}<$G{r}+$H{r}),$E{r}*$F{r},0))', AMOUNT)
        empty = filled(f"$A{r}", f"$H{r}") + "=0"
        cell(ws, f"U{r}", f'=IF({empty},"",IF(COUNT($E{r}:$H{r})<4,"Unknown",SUM(I{r}:T{r})))', AMOUNT, bold=True)
        ea, eb = s.setting("entity_a"), s.setting("entity_b")
        cell(ws, f"V{r}", f'=IF({empty},"",IF($A{r}="","Name missing",IF(COUNTIF({names},$A{r})>1,"Name twice",IF(U{r}="Unknown","Data missing",'
             f'IF(OR($G{r}<1,$G{r}>12,$H{r}<1,ROUND($G{r},0)<>$G{r},ROUND($H{r},0)<>$H{r}),"Month not 1 to 12",IF($G{r}+$H{r}>13,"Runs past the year",'
             f'IF(AND(OR($B{r}="OPEX",$B{r}="CAPEX"),$C{r}<>"",OR($C{r}={ea},$C{r}={eb})),"OK","Type or entity?")))))))')
        put(ws, f"W{r}", f'=IF(ISNUMBER(U{r}),IF({CL}="Unknown","Unknown",IF({CL}=0,0,SUM(I{r}:INDEX(I{r}:T{r},MAX(1,{CL}))))),U{r})', AMOUNT, color="5A6472")
        put(ws, f"X{r}", f'=IF(ISNUMBER(W{r}),MAX(0,MIN({CL},$G{r}+$H{r}-1)-$G{r}+1),W{r})', "0", color="5A6472")
        put(ws, f"Y{r}", f'=IF(ISNUMBER(W{r}),MAX(0,MIN(12,$G{r}+$H{r}-1)-MAX({CL},$G{r}-1)),W{r})', "0", color="5A6472")

        # Actuals: tied to the plan by the typed name
        q = a + i
        cell(ws, f"A{q}", row and row[0], inp=True)
        for col in "BCD":
            cell(ws, f"{col}{q}", f'=IF($A{q}="","",IF(COUNTIF({names},$A{q})=1,INDEX({block(col, p)},MATCH($A{q},{names},0))&"",""))')
        for m in range(12):
            cell(ws, f"{L(9 + m)}{q}", row[9][m] if row and m < d.CLOSED else None, AMOUNT, inp=True)
        empty = f'AND($A{q}="",{filled(f"$I{q}", f"$T{q}")}=0)'
        upto = f"$I{q}:INDEX($I{q}:$T{q},MAX(1,{CL}))"
        cell(ws, f"E{q}", f'=IF($A{q}="","",IF(COUNTIF({names},$A{q})=1,INDEX({block("W", p)},MATCH($A{q},{names},0)),"Unknown"))', AMOUNT)
        cell(ws, f"H{q}", f'=IF({empty},"",IF({CL}="Unknown","Unknown",IF({CL}=0,0,{CL}-COUNT({upto}))))', "0")
        cell(ws, f"F{q}", f'=IF({empty},"",IF(H{q}<>0,"Unknown",IF({CL}=0,0,SUM({upto}))))', AMOUNT)
        cell(ws, f"G{q}", f'=IF(ISNUMBER(F{q}),IF({CL}=0,0,COUNTIF({upto},"<>0")),F{q})', "0")
        cell(ws, f"U{q}", f'=IF({empty},"",SUM(I{q}:T{q}))', AMOUNT, bold=True)
        cell(ws, f"V{q}", f'=IF({empty},"",IF($A{q}="","Name missing",IF(COUNTIF({names},$A{q})=0,"Not in plan",IF(COUNTIF({act},$A{q})>1,"Name twice",'
             f'IF(H{q}="Unknown","Set months closed",IF(H{q}>0,H{q}&" month(s) missing",IF({filled(f"$I{q}", f"$T{q}")}>{CL},"Later month typed","OK")))))))')

        # Forecast: one row for each plan row, all calculated
        k = f + i
        cell(ws, f"A{k}", f'=IF(U{r}="","",IF($A{r}="","(no name)",$A{r}))')
        for col in "BCD":
            cell(ws, f"{col}{k}", f'=IF({col}{r}="","",{col}{r})')
        cell(ws, f"G{k}", f'=IF(U{r}="","",{once(act, f"$A{r}")})', "0", h="right")
        cell(ws, f"H{k}", f'=IF(U{r}="","",{once(var("A"), f"$A{r}")})', "0", h="right")
        put(ws, f"W{k}", f'=IF(U{r}="","",IF(ISNUMBER(W{r}),IF(ISNUMBER(G{k}),IF(ISNUMBER(INDEX({block("F", a)},G{k})),INDEX({block("F", a)},G{k})-W{r},"Unknown"),'
            f'IF(AND({CL}=0,G{k}="None"),0,"Unknown")),"Unknown"))', SIGNED0, color="5A6472")
        put(ws, f"X{k}", f'=IF(ISNUMBER(W{k}),IF(ABS(W{k})<0.005,0,ABS(W{k})+ROW()/1000000),0)', "0.000000", color="5A6472")
        bad = f'SUMPRODUCT(({rng("C")}=$A{r})*({rng("AJ")}="Data missing"))'
        cell(ws, f"V{k}", f'=IF(U{r}="","",IF({unset(year)},"Set budget year",IF({CL}="Unknown","Set months closed",IF(U{r}="Unknown","Plan data missing",'
             f'IF(OR($A{r}="",COUNTIF({names},$A{r})>1),"Name missing or twice",IF(G{k}="Twice","Actuals twice",IF(AND(G{k}="None",{CL}>0),"No actuals row",IF(W{k}="Unknown","Actuals missing",'
             f'IF({bad}>0,"Contract data missing",IF(H{k}="Twice","Variance twice",IF(H{k}="None",IF(X{k}=0,"OK","No variance row"),'
             f'IF(OR(INDEX({var("X")},H{k})="Unknown",INDEX({var("Y")},H{k})="Unknown"),"Variance input missing","OK"))))))))))))')
        cell(ws, f"E{k}", f'=IF(V{k}="OK",IF(ISNUMBER(H{k}),INDEX({var("Y")},H{k}),0),"")', AMOUNT)
        put(ws, f"Y{k}", f'=IF(V{k}="OK",IF(ISNUMBER(H{k}),INDEX({var("X")},H{k}),0),"")', SIGNED0, color="5A6472")
        for m in range(12):
            c = L(9 + m)
            changes = (f'SUMPRODUCT(({rng("C")}=$A{r})*({rng("F")}<{c}${f - 1})*({rng("M")}<>"yes")'
                       f',{rng("E")},{rng("L")})/1200')  # commas: a text in another row counts as 0
            cell(ws, f"{c}{k}", f'=IF($V{k}<>"OK","",IF({m + 1}<={CL},INDEX({c}${a}:{c}${a + n - 1},$G{k}),'
                 f'IF(AND({m + 1}>=$G{r},{m + 1}<$G{r}+$H{r}),{c}{r}+{changes}+$Y{k},0)))', AMOUNT)
        cell(ws, f"U{k}", f'=IF(V{k}="","",IF(V{k}="OK",SUM(I{k}:T{k})+E{k},"Unknown"))', AMOUNT, bold=True)
        cell(ws, f"F{k}", f'=IF(ISNUMBER(U{k}),U{k}-U{r},U{k})', SIGNED0)

    for r0 in (p, a, f):
        t = r0 + n
        for c in range(1, 23):
            cell(ws, f"{L(c)}{t}", None, fill=PALE)
        cell(ws, f"A{t}", "Total", bold=True, fill=PALE)

    def tot(ref, formula, fmt=AMOUNT):
        cell(ws, ref, "=" + formula, fmt, bold=True, fill=PALE)

    tp, ta, tf = p + n, a + n, f + n
    tot(f"U{tp}", total(block("U", p)))
    put(ws, f"W{tp}", "=" + total(block("W", p)), AMOUNT, bold=True, color="5A6472")
    no_row = f'SUMPRODUCT(({block("U", p)}<>"")*(COUNTIF({act},{names})=0))*({CL}<>0)'
    tot(f"E{ta}", f"W{tp}")
    tot(f"F{ta}", f'IF({CL}="Unknown","Set months closed",IF(COUNTIF({block("F", a)},"Unknown")+{no_row}>0,"Unknown",'
        f'IF(COUNT({block("U", p)})+COUNT({block("F", a)})=0,"",SUM({block("F", a)}))))')
    tot(f"U{ta}", total(block("U", a)))
    lost = (f'COUNTIF({block("V", a)},"Not in plan")+COUNTIF({block("V", a)},"Name missing")'
            f'+COUNTIF({rng("AJ")},"No budget line")+COUNTIF({rng("AJ")},"Line not on Budget")'
            f'+COUNTIF({rng("AJ")},"Service name twice")')
    tot(f"U{tf}", f'IF({unset(year)},"Set budget year",IF({CL}="Unknown","Set months closed",{total(block("U", f), lost)}))')
    tot(f"F{tf}", f'IF(ISNUMBER(U{tf}),U{tf}-U{tp},U{tf})', SIGNED0)
    tot(f"E{tf}", f'IF(ISNUMBER(U{tf}),SUM({block("E", f)}),"")')
    for m in range(12):
        c = L(9 + m)
        for r0, t in ((p, tp), (a, ta), (f, tf)):
            tot(f"{c}{t}", f'IF(AND(ISNUMBER($U{t}),COUNT({c}{r0}:{c}{t - 1})>0),SUM({c}{r0}:{c}{t - 1}),"")')
    for r0 in (p, a, f):
        for area in (f"E{r0}:H{r0 + n}", f"U{r0}:U{r0 + n}"):
            unknown_colour(ws, area, area.split(":")[0])
        check_colour(ws, f"V{r0}:V{r0 + n - 1}", f"V{r0}")
    # A closed month without an amount is marked in the grid.
    ws.conditional_formatting.add(f"I{a}:T{a + n - 1}", FormulaRule(
        formula=[f'AND($A{a}<>"",ISNUMBER({CL}),COLUMN(I{a})-8<={CL},I{a}="")'], fill=PatternFill("solid", bgColor=UNKNOWN[0])))
    choices(ws, f"B{p}:B{p + n - 1}", ["OPEX", "CAPEX"])
    from_list(ws, f"A{a}:A{a + n - 1}", names)
    numeric(ws, f"E{p}:F{p + n - 1}")
    numeric(ws, f"G{p}:G{p + n - 1}", "whole", 1, 12, "Type 1 to 12.")
    numeric(ws, f"H{p}:H{p + n - 1}", "whole", 1, 12, "Type 1 to 12.")
    numeric(ws, f"I{a}:T{a + n - 1}", "decimal", -10 ** 12, 10 ** 12, "Type a number. A credit note is negative.")
    widths(ws, [22, 9, 10, 12, 12, 11, 9, 9] + [9] * 12 + [11, 20, 11, 10, 10])
    ws.freeze_panes = "B5"
    put(ws, f"A{tf + 2}", "Actuals, contracts, variances and revisions find the budget line by its name, so the order of the rows does not matter. Write each name once in the plan and once in the actuals. "
        "An amount that moves to a later month is added to the year, not to one month.", color="3A424D")
    put(ws, f"A{tf + 3}", NO_ROWS + f"The empty copy holds 25 lines at most. 'Unknown' means an input is missing; the Check column says which one. "
        "Months after the end of the budget year are not counted: type only the months charged in this year.", color="3A424D")
    put(ws, f"A{tf + 4}", "Sorting: the plan by all its blue columns (A to H). To sort actuals, first use Review > Unprotect Sheet, sort whole rows (A to T), then protect the sheet again. "
        "Never sort only some of the blue columns: names and amounts would come apart.", color="3A424D")
    page(ws, f"A1:V{tf + 4}")
    # Excel ignores manual page breaks when it fits to a width, so this sheet uses a fixed scale.
    ws.sheet_properties.pageSetUpPr.fitToPage = False
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = None
    ws.page_setup.scale = 55
    for r in (a - 3, f - 3) if s.mine else (f - 3,):
        ws.row_breaks.append(Break(id=r))
    return ws


def variance_sheet(wb, s):
    ws = wb.create_sheet(s.name("Variance"))
    n, last = s.n_lines, V0 + s.n_lines - 1
    p, a, fc = budget_rows(s)
    bn, thr = s.name("Budget"), s.setting("threshold")
    CL = f"'{bn}'!$B$4"
    title(ws, "Variance to date: price, volume or timing",
          "Price = (actual price - planned price) x actual quantity. Volume = (actual quantity - planned quantity) x planned price. "
          "Timing = months not charged as planned. A late start is timing, not a saving.", s.mine)
    band(ws, 5, 1, 1, "INPUT: name", NAVY)
    band(ws, 5, 2, 3, "CALCULATED", GREY)
    band(ws, 5, 4, 5, "INPUT: type here", NAVY)
    band(ws, 5, 6, 14, "CALCULATED: do not type", GREY)
    band(ws, 5, 15, 17, "INPUT: answer where there is a difference, give a reason", NAVY)
    band(ws, 5, 18, 21, "CALCULATED", GREY)
    heads(ws, 6, 1, ["Line, as on the Budget sheet"], NAVY, 64)
    heads(ws, 6, 2, ["Planned price", "Planned quantity"], GREY, 64)
    heads(ws, 6, 4, ["Actual price a month", "Actual quantity"], NAVY, 64)
    heads(ws, 6, 6, ["Months planned", "Months charged", "Plan to date", "Actual to date", "Variance", "Price effect",
                     "Volume effect", "Timing effect", "Not explained"], GREY, 64)
    heads(ws, 6, 15, ["Price or volume change lasts?", "Missing months still to pay this year?", "Reason"], NAVY, 64)
    heads(ws, 6, 18, ["Price effect, full year", "Volume effect, full year", "Main cause", "Input still needed"], GREY, 64)
    for c, x in zip("VWXY", ("Place in plan", "Place in actuals", "Lasting change a month", "Moves to a later month")):
        put(ws, f"{c}6", x, color="5A6472", wrap=True, h="center")

    def plan(col):
        return f"INDEX('{bn}'!${col}${p}:${col}${p + n - 1},$V{{r}})"

    def acts(col):
        return f"INDEX('{bn}'!${col}${a}:${col}${a + n - 1},$W{{r}})"

    names, act = (f"'{bn}'!$A${x}:$A${x + n - 1}" for x in (p, a))
    mine = f"$A${V0}:$A${last}"
    for i in range(n):
        r = V0 + i
        line = d.BUDGET[i][0] if not s.mine else None
        v = d.VARIANCE[line] if line else (None,) * 5

        def f(text):
            return "=" + text.replace("{r}", str(r))
        cell(ws, f"A{r}", line, inp=True)
        for col, src, fmt in (("B", "E", CENTS), ("C", "F", QTY)):
            cell(ws, f"{col}{r}", f(f'IF(ISNUMBER($V{{r}}),IF(ISNUMBER({plan("U")}),{plan(src)},"Unknown"),"")'), fmt, h="right")
        cell(ws, f"D{r}", v[0], CENTS, inp=True)
        cell(ws, f"E{r}", v[1], QTY, inp=True)
        for col, src, fmt in (("F", "X", "0"), ("H", "W", CENTS)):
            cell(ws, f"{col}{r}", f(f'IF(ISNUMBER($V{{r}}),{plan(src)},"")'), fmt, h="right")
        for col, src, fmt in (("G", "G", "0"), ("I", "F", CENTS)):
            cell(ws, f"{col}{r}", f(f'IF(ISNUMBER($V{{r}}),IF(ISNUMBER($W{{r}}),{acts(src)},IF(AND({CL}=0,$W{{r}}="None"),0,"Unknown")),"")'), fmt, h="right")
        cell(ws, f"J{r}", f('IF(ISNUMBER($V{r}),IF(COUNT(H{r}:I{r})=2,I{r}-H{r},"Unknown"),"")'), SIGNED, bold=True, h="right")
        cell(ws, f"K{r}", f('IF(ISNUMBER($J{r}),IF($G{r}=0,0,IF(COUNT($D{r}:$E{r})=2,(D{r}-B{r})*E{r}*G{r},"Unknown")),$J{r})'), SIGNED, h="right")
        cell(ws, f"L{r}", f('IF(ISNUMBER($J{r}),IF($G{r}=0,0,IF(COUNT($D{r}:$E{r})=2,(E{r}-C{r})*B{r}*G{r},"Unknown")),$J{r})'), SIGNED, h="right")
        cell(ws, f"M{r}", f("IF(ISNUMBER($K{r}),(G{r}-F{r})*B{r}*C{r},$K{r})"), SIGNED, h="right")
        cell(ws, f"N{r}", f("IF(ISNUMBER($K{r}),ROUND(J{r}-K{r}-L{r}-M{r},2),$K{r})"), SIGNED, h="right")
        cell(ws, f"O{r}", v[2] or None, inp=True, h="center")
        cell(ws, f"P{r}", v[3] or None, inp=True, h="center")
        cell(ws, f"Q{r}", v[4] or None, inp=True, wrap=True, h="left")
        for col, one, eff in (("R", "(D{r}-B{r})*E{r}", "K{r}"), ("S", "(E{r}-C{r})*B{r}", "L{r}")):
            cell(ws, f"{col}{r}", f(f'IF(ISNUMBER($K{{r}}),IF($X{{r}}="Unknown","Unknown",IF($O{{r}}="yes",{one}*($G{{r}}+{plan("Y")}),{eff})),$K{{r}})'), SIGNED, h="right")
        cell(ws, f"T{r}", f('IF(ISNUMBER(K{r}),IF(ABS(J{r})<0.005,"",IF(ABS(N{r})>=MAX(ABS(K{r}),ABS(L{r}),ABS(M{r})),"Not explained",'
             'IF(ABS(M{r})>=MAX(ABS(K{r}),ABS(L{r})),"Timing",IF(AND(ABS(K{r})>0.005,ABS(L{r})>0.005),"Price and volume",IF(ABS(K{r})>ABS(L{r}),"Price","Volume"))))),K{r})'))
        cell(ws, f"U{r}", f(f'IF($A{{r}}&$D{{r}}&$E{{r}}&$O{{r}}&$P{{r}}&$Q{{r}}="","",IF($A{{r}}="","Name missing",IF(COUNTIF({mine},$A{{r}})>1,"Name twice",'
             f'IF($V{{r}}="None","Not in plan",IF($V{{r}}="Twice","Name twice in plan",IF($J{{r}}="Unknown","Plan or actuals missing",'
             f'IF(AND(OR($G{{r}}>0,$O{{r}}="yes"),COUNT($D{{r}}:$E{{r}})<2),"Price or quantity missing",IF($X{{r}}="Unknown","Answer: does it last?",'
             f'IF($Y{{r}}="Unknown","Answer: still to pay?",IF({unset(thr)},"Set threshold",IF(AND(ABS($J{{r}})>={thr},ABS($J{{r}})>=0.005,$Q{{r}}=""),"Reason missing","OK")))))))))))'), wrap=True)
        put(ws, f"V{r}", f(f'IF($A{{r}}="","",{once(names, "$A{r}")})'), "0", color="5A6472")
        put(ws, f"W{r}", f(f'IF($A{{r}}="","",{once(act, "$A{r}")})'), "0", color="5A6472")
        put(ws, f"X{r}", f('IF(ISNUMBER(J{r}),IF(O{r}="yes",IF(COUNT(D{r}:E{r})=2,D{r}*E{r}-B{r}*C{r},"Unknown"),IF(O{r}="no",0,'
                           'IF(ISNUMBER(K{r}),IF(ABS(K{r})+ABS(L{r})<0.005,0,"Unknown"),IF(ABS(J{r})<0.005,0,"Unknown")))),J{r})'), SIGNED, color="5A6472")
        put(ws, f"Y{r}", f('IF(ISNUMBER(J{r}),IF(ISNUMBER(M{r}),IF(ABS(M{r})<0.005,0,IF(P{r}="yes",-M{r},IF(P{r}="no",0,"Unknown"))),'
                           'IF(ABS(J{r})<0.005,0,"Unknown")),J{r})'), SIGNED, color="5A6472")
        if not s.mine:
            ws.row_dimensions[r].height = 31
    t = last + 1
    for c in range(1, 22):
        cell(ws, f"{L(c)}{t}", None, fill=PALE)
    cell(ws, f"A{t}", "Total", bold=True, fill=PALE)
    # Plan and actuals are the totals of the Budget sheet; a line without a difference needs no row here.
    cell(ws, f"H{t}", f"='{bn}'!W{p + n}", CENTS, bold=True, fill=PALE, h="right")
    cell(ws, f"I{t}", f"='{bn}'!F{a + n}", CENTS, bold=True, fill=PALE, h="right")
    absent = f"SUMPRODUCT(('{bn}'!$X${fc}:$X${fc + n - 1}>0)*(COUNTIF({mine},'{bn}'!$A${fc}:$A${fc + n - 1})=0))"
    for c in (10, 11, 12, 13, 14, 18, 19):
        cell(ws, f"{L(c)}{t}", "=" + total(f"{L(c)}{V0}:{L(c)}{last}", absent), SIGNED, bold=True, fill=PALE, h="right")
    for i, x in enumerate((
            "Price goes to the contract owner, volume to the department that uses the service. "
            "A bold orange variance is over the threshold on the Read me sheet and needs a reason.",
            "'Not explained' above zero means the typed price and quantity do not match the invoices: check them first.",
            "'Unknown' = the last column names the input that is missing. Until it is typed, the line is unknown in the forecast and on the one page.",
            NO_ROWS + "The row finds its budget line by name, so the order of the rows does not matter.",
            "Sorting: first use Review > Unprotect Sheet, sort whole rows (A to Q), then protect the sheet again. Never sort only some of the columns: names and amounts would come apart.")):
        put(ws, f"A{t + 2 + i}", x, color="3A424D")
    ws.conditional_formatting.add(f"J{V0}:J{last}", FormulaRule(
        formula=[f'AND(ISNUMBER($J{V0}),ABS($J{V0})>={thr},COUNT({thr})=1)'],
        fill=PatternFill("solid", bgColor="FBDDBB"), font=Font(color="4F2700", bold=True)))
    unknown_colour(ws, f"B{V0}:T{t}", f"B{V0}")
    check_colour(ws, f"U{V0}:U{last}", f"U{V0}")
    choices(ws, f"O{V0}:P{last}", ["yes", "no"])
    from_list(ws, f"A{V0}:A{last}", names)
    numeric(ws, f"D{V0}:E{last}")
    widths(ws, [21, 10.5, 9, 10.5, 9, 8.5, 8.5, 11, 11, 12, 10.5, 10.5, 12, 10, 10, 12, 36, 11, 11, 17, 18, 9, 9, 12, 12])
    ws.freeze_panes = f"B{V0}"
    page(ws, f"A1:U{t + 6}", tall=1 if not s.mine else 0)
    return ws


O_YEAR, O_TOTAL, O_RUN, O_EVEN = 20, 27, 32, 39


def options_sheet(wb, s):
    ws = wb.create_sheet(s.name("Renewal options"))
    title(ws, "Renewal options: cost over the whole term",
          "One contract at a time. The one page shows this sheet only; copy it for the next contract.", s.mine)
    o = None if s.mine else d.OPTIONS
    cn, c1, c2 = s.name("Contracts"), C0, C0 + s.n_contracts - 1
    band(ws, 5, 1, 5, "INPUT: type in the blue cells", NAVY)

    def lab(r, text, note=""):
        cell(ws, f"A{r}", text)
        cell(ws, f"E{r}", note, color="3A424D", wrap=True, h="left")

    hits = f"COUNTIF('{cn}'!A{c1}:A{c2},B6)"

    def at(col):
        return f"INDEX('{cn}'!{col}{c1}:{col}{c2},MATCH(B6,'{cn}'!A{c1}:A{c2},0))"

    lab(6, "Contract", "Written as on the Contracts sheet.")
    lab(7, "Term to compare, years", "1 to 5. Use the same term for every option.")
    lab(8, "Annual value now", "Found on the Contracts sheet.")
    cell(ws, "B6", o and o["contract"], inp=True)
    cell(ws, "B7", o and o["years"], "0", inp=True)
    cell(ws, "B8", f"=IF(B6=\"\",\"\",IF({hits}=0,\"Not found\",IF({hits}>1,\"Name used twice\",IF({at('E')}=\"\",\"Value missing\",{at('E')}))))", AMOUNT, h="right")
    heads(ws, 10, 1, ["", "Stay as is", "Renew smaller", "Change provider", "Note"], NAVY, 20)
    rows = [
        (11, "Price a year at the start", '=IF(ISNUMBER(B8),B8,"")', '=IF(ISNUMBER(B8),B8,"")', o and o["change"]["annual"], AMOUNT, "New provider: the price quoted for year 1."),
        (12, "Units removed", 0, o and o["smaller"]["units"], 0, PCT, "Unused servers, users or capacity. Type 15 for 15 percent."),
        (13, "Yearly price increase", f"=IF(ISNUMBER(B8),IF({at('L')}=\"\",\"Missing\",{at('L')}),\"\")",
         o and o["smaller"]["increase"], o and o["change"]["increase"], PCT, "Stay: from the Contracts sheet. Others: the cap you can get in writing."),
        (14, "Increase already in year 1?", "yes", "yes", "no", None, "The current price rises at renewal. A new quote starts at the quoted price."),
        (15, "One-off cost", 0, o and o["smaller"]["one_off"], o and o["change"]["one_off"], AMOUNT, "Clean-up, migration, exit fee, internal days. Type 0 if there is none."),
        (16, "Months of parallel running", 0, 0, o and o["change"]["months"], "0.0", "Both providers are paid. Be honest here: it decides the result."),
        (17, "Cost of a parallel month", None, None, '=IF(AND(COUNT(B11,B13)=2,OR(B14="yes",B14="no")),B11*(1+IF(B14="yes",B13/100,0))/12,"")', AMOUNT, "The current provider at the renewed price. Overwrite it if the extension has its own price."),
    ]
    for r, text, b, c, dd, fmt, note in rows:
        lab(r, text, note)
        for col, v in zip("BCD", (b, c, dd)):
            calc = isinstance(v, str) and v.startswith("=")
            cell(ws, f"{col}{r}", v, fmt, inp=not calc and r != 17, h="right", **({"fill": PALE} if r == 17 and col != "D" else {}))
    ws["D17"].protection = Protection(locked=False)
    lab(18, "Every input typed?", "A blank is not a zero. An option with a blank gets no cost and no rank.")
    for c in "BCD":
        need = f'COUNT($B$7,{c}11:{c}13,{c}15:{c}16)=6,$B$7>=1,$B$7<=5,OR({c}14="yes",{c}14="no")'
        if c == "D":
            need += ',OR(D16=0,ISNUMBER(D17))'
        cell(ws, f"{c}18", f'=IF($B$6="","",IF(AND({need}),"Yes","Incomplete"))', h="right")
    band(ws, 19, 1, 5, "CALCULATED: cost of each year", GREY)
    ok = '{c}$18<>"Yes"'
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
        cell(ws, f"{c}26", f'=IF({e},"",IF({c}16=0,0,{c}16*$D$17))', AMOUNT)
        cell(ws, f"{c}{O_TOTAL}", f'=IF({e},{c}18,SUM({c}{O_YEAR}:{c}26))', AMOUNT, bold=True, fill=PALE)
        cell(ws, f"{c}28", f'=IF({e},"",{c}{O_TOTAL}/$B$7)', AMOUNT)
        cell(ws, f"{c}29", f'=IF(COUNT({c}{O_TOTAL},$B${O_TOTAL})<2,"",{c}{O_TOTAL}-$B${O_TOTAL})', SIGNED0)
    cell(ws, f"A{O_TOTAL}", "Whole-term cost", bold=True, fill=PALE)
    cell(ws, f"E{O_TOTAL}", f'=IF(B6="","",IF(COUNT(B{O_TOTAL}:D{O_TOTAL})<3,"Not ranked: an option has a blank input","Lowest: "&INDEX(B10:D10,MATCH(MIN(B{O_TOTAL}:D{O_TOTAL}),B{O_TOTAL}:D{O_TOTAL},0))))', bold=True, fill=PALE, h="left")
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
        cell(ws, f"{c}40", f'=IF({ready},"",IF(N($D$17)=0,"",({other}{O_TOTAL}-($D${O_TOTAL}-$D$26))/$D$17))', "0.00;-0.00")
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
    unknown_colour(ws, f"B18:D{O_TOTAL}", "B18")
    from_list(ws, "B6", f"'{cn}'!$A${c1}:$A${c2}")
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
        cell(ws, f"G{r}", f'=IF({filled(f"A{r}", f"F{r}")}=0,"",IF(OR(B{r}="",COUNT(C{r}:D{r})<2),"Unknown",D{r}-C{r}))', SIGNED0)
        a, b = f"$A${R0}:$A${last}", f"$B${R0}:$B${last}"
        later = f"SUMPRODUCT(({b}=B{r})*(({a}>A{r})+({a}=A{r})*(ROW({a})>ROW())))>0"
        cell(ws, f"H{r}", f'=IF(G{r}="","",IF(OR(G{r}="Unknown",COUNT(A{r})=0,E{r}="",F{r}=""),"Data missing",IF(COUNTIF({lines},B{r})=0,"Line not found",IF({later},"Replaced later",'
             f'IF(ABS(SUMIF({lines},B{r},{totals})-D{r})<0.5,"Yes","No: check Budget")))))', h="center")
    t = last + 1
    for c in range(1, 9):
        cell(ws, f"{L(c)}{t}", None, fill=PALE)
    cell(ws, f"A{t}", "Total", bold=True, fill=PALE)
    cell(ws, f"G{t}", f'=IF(COUNTIF(G{R0}:G{last},"Unknown")>0,"Unknown",SUM(G{R0}:G{last}))', SIGNED0, bold=True, fill=PALE)
    put(ws, f"A{t + 2}", NO_ROWS + "A later date replaces an earlier change of the same line. To sort, select all blue columns (A to F) of the rows and use Data > Sort.", color="3A424D")
    colour_if(ws, f"H{R0}:H{last}", f'AND(H{R0}<>"",H{R0}<>"Yes",H{R0}<>"Replaced later")')
    from_list(ws, f"B{R0}:B{last}", lines)
    dates_only(ws, f"A{R0}:A{last}")
    numeric(ws, f"C{R0}:D{last}")
    widths(ws, [13, 24, 14, 14, 52, 22, 12, 20])
    ws.freeze_panes = f"A{R0}"
    page(ws, f"A1:H{t + 2}")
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

    all_contracts = f"SUMPRODUCT(('{cn}'!$Q${c1}:$Q${c2}<>\"\")*1)"
    all_lines = f"SUMPRODUCT(('{bn}'!$U${p}:$U${p + n - 1}<>\"\")*1)"
    unassessed = f"({all_contracts}-SUM(COUNTIF('{cn}'!$Q${c1}:$Q${c2},{KNOWN})))"
    no_forecast = f"COUNTIF('{bn}'!$U${f}:$U${f + n - 1},\"Unknown\")"
    unusable = f"N('Read me'!${s.col}${INPUT_CHECK})"
    checks = f"'Read me'!${s.col}${CHECK_FIRST}:${s.col}${CHECK_FIRST + N_CHECKS - 1}"
    entered = "+".join([all_contracts, all_lines] + [has_entry(x) for x in (
        f"'{bn}'!$V${a}:$V${a + n - 1}", f"'{vn}'!$U${v1}:$U${v2}", f"'{s.name('Revisions')}'!$G${R0}:$G${rt - 1}")])
    rows_off, errors = (f"'Read me'!${s.col}${x}" for x in (ROWS_CHECK, ERROR_CHECK))
    stop = "Data check: NOT complete. CHECK INPUT: "
    put(ws, "A4", f'=IFERROR(IF(N({errors})<>0,"{stop}"&{errors}&" cell(s) give an error. Do not use the figures on this page. See CHECKS on the Read me sheet.",'
        f'IF(N({rows_off})<>0,"{stop}"&{rows_off}&" row(s) typed but not calculated, or not in the forecast. See CHECKS on the Read me sheet.",'
        f'IF({entered}=0,"Nothing entered yet: this page says nothing about your contracts or budget.",'
        f'IF(AND(COUNT({checks})={N_CHECKS},SUM({checks})=0),"Data check: complete. Every contract and budget line could be calculated.",'
        f'"Data check: NOT complete."&IF({unusable}=0,""," Input missing or not usable for "&{unusable}&" of "&{all_contracts}&" contracts.")'
        f'&IF({no_forecast}=0,""," No forecast for "&{no_forecast}&" of "&{all_lines}&" budget lines.")'
        f'&IF({unusable}+{no_forecast}=0," Checks that are not 0: "&({N_CHECKS}-COUNTIF({checks},0))&" of {N_CHECKS}.","")'
        f'&" See CHECKS on the Read me sheet."))))'
        f',"{stop}a formula gives an error. Do not use the figures on this page. See CHECKS on the Read me sheet.")', bold=True)
    colour_if(ws, "A4:H4", 'LEFT($A$4,20)<>"Data check: complete"')

    def part(r0, col, by, crit):
        return f"SUMIF('{bn}'!${by}${r0}:${by}${r0 + n - 1},{crit},'{bn}'!${col}${r0}:${col}${r0 + n - 1})"

    def line(r, label, r0, col):
        cell(ws, f"A{r}", label, bold=r in (7, 9))
        # A split is shown only if its two parts add up to the total, so no line drops out unseen.
        for by, pair in (("B", (("B", '"OPEX"'), ("C", '"CAPEX"'))), ("C", (("D", "D$6"), ("E", "E$6")))):
            both = "+".join(f"IF({crit}=\"\",0,{part(r0, col, by, crit)})" for _, crit in pair)
            for c, crit in pair:
                cell(ws, f"{c}{r}", f'=IF({crit}="","",IF(ISNUMBER($F{r}),IF(ABS({both}-$F{r})<0.5,{part(r0, col, by, crit)},"Unknown"),$F{r}))',
                     AMOUNT, h="right")
        cell(ws, f"F{r}", f"='{bn}'!{col}{r0 + n}", AMOUNT, bold=True, h="right")

    line(7, "Current budget", p, "U")
    line(8, "Actual to date", a, "F")
    line(9, "Forecast for the year", f, "U")
    cell(ws, "A10", "Forecast less budget")
    for c in "BCDEF":
        cell(ws, f"{c}10", f"=IF(COUNT({c}7,{c}9)=2,{c}9-{c}7,{c}9)", SIGNED0, bold=c == "F", h="right")
    cell(ws, "G6", "Original budget", fill=PALE, h="left")
    rh = f"'{s.name('Revisions')}'!$H${R0}:$H${rt - 1}"
    agree = f'COUNTIF({rh},"Line not found")+COUNTIF({rh},"No*")+COUNTIF({rh},"Data missing")=0'
    cell(ws, "H6", f'=IF(F7="","",IF(AND(COUNT(F7,H7)=2,{agree}),F7-H7,"Unknown"))', AMOUNT, h="right")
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
    # Ranked over the budget lines, so a line without a variance row is not lost.
    key = f"'{bn}'!$X${f}:$X${f + n - 1}"
    for k in range(5):
        r = 14 + k
        big = f"LARGE({key},{k + 1})"
        pos = f"MATCH({big},{key},0)"

        def pick(col):
            return f"=IF({big}=0,\"\",INDEX('{bn}'!${col}${f}:${col}${f + n - 1},{pos}))"

        place = f"INDEX('{bn}'!$H${f}:$H${f + n - 1},{pos})"

        def noted(col, missing):
            x = f"INDEX('{vn}'!${col}${v1}:${col}${v2},{place})"
            return f'=IF({big}=0,"",IF(ISNUMBER({place}),IF({x}="","{missing}",{x}),"{missing}"))'
        cell(ws, f"A{r}", pick("A"))
        cell(ws, f"B{r}", pick("W"), SIGNED0, bold=True)
        cell(ws, f"C{r}", noted("T", "Unknown"), h="left")
        cell(ws, f"D{r}", noted("Q", "No reason given"), h="left")
        for c in "EFGH":
            cell(ws, f"{c}{r}")
        ws.merge_cells(f"D{r}:H{r}")

    unknown_var = f"COUNTIF('{bn}'!$W${f}:$W${f + n - 1},\"Unknown\")"
    put(ws, "A19", f'=IF({all_lines}=0,"No budget lines entered.",IF({unknown_var}=0,"",{unknown_var}&" of "&{all_lines}'
        f'&" budget lines have no known variance and are not in this list. See the Check column on the Budget sheet."))', color="3A424D")
    colour_if(ws, "A19:H19", '$A$19<>""')
    colour_if(ws, "C14:C18", 'C14="Unknown"')

    band(ws, 20, 1, 8, "3. Contracts that need a decision soon", GREY)
    for c, x in zip("ABCDEFGH", ("Service", "Status", "Start by", "Notice deadline", "End date", "Annual value", "If nobody acts", "Owner")):
        cell(ws, f"{c}21", x, bold=True, fill=PALE, h="center" if c in "BCDE" else "left" if c in "GH" else None)
    order = f"'{cn}'!$AI${c1}:$AI${c2}"
    for k in range(6):
        r = 22 + k
        for c, col, fmt in zip("ABCDEFGH", "AQONFERD", (None, None, DATE, DATE, DATE, AMOUNT, None, None)):
            x = f"INDEX('{cn}'!${col}${c1}:${col}${c2},MATCH(SMALL({order},{k + 1}),{order},0))"
            cell(ws, f"{c}{r}", f'=IF(COUNT({order})<{k + 1},"",IF({x}="","Missing",{x}))',
                 fmt, h="center" if c in "BCDE" else "left" if c in "GH" else None)
    ahead = s.setting("ahead")
    put(ws, "A28", f'=IFERROR(IF(N({errors})+N({rows_off})<>0,"This list may not be complete: see the first line of this page.",IF({all_contracts}=0,"No contracts entered: nothing was assessed.",IF({unset(s.setting("as_of"))},"As-of date missing: no contract can be assessed.",'
        f'IF({unset(ahead)},"Look-ahead days missing on the Read me sheet: this list is not complete.",'
        f'IF({unassessed}>0,{unassessed}&" of "&{all_contracts}&" contracts cannot be assessed: data missing. ","")'
        f'&IF(COUNT({order})>6,COUNT({order})-6&" more on the Contracts sheet.",IF({unassessed}>0,"See the Status column on the Contracts sheet.",'
        f'"No other contract must start within "&{ahead}&" days."))))))'
        f',"This list is not complete: a formula gives an error.")', color="3A424D")
    colour_if(ws, "A28:H28", 'ISERROR(SEARCH("No other contract",$A$28))')
    colour_if(ws, "C22:H27", 'C22="Missing"')
    colour_if(ws, "B7:F10", 'ISTEXT(B7)*(B7<>"")')
    colour_if(ws, "H6:H9", 'ISTEXT(H6)*(H6<>"")')
    unknown_colour(ws, "B32:D32", "B32")
    colour_if(ws, "E32:H32", 'LEFT($E$32,3)="Not"')
    status_colours(ws, "B22:B27", "$B22")

    band(ws, 30, 1, 8, "4. Whole-term cost of the contract under review", GREY)
    cell(ws, "A31", f"=IF('{on}'!B6=\"\",\"No contract chosen\",'{on}'!B6&\", \"&IF('{on}'!B7=\"\",\"term missing\",'{on}'!B7&\" years\"))", bold=True, fill=PALE)
    for c, src in zip("BCD", "BCD"):
        cell(ws, f"{c}31", f"='{on}'!{src}10", bold=True, fill=PALE, h="center")
        cell(ws, f"{c}32", f"='{on}'!{src}{O_TOTAL}", AMOUNT, h="right")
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
    widths(ws, [27, 17, 17, 17, 17, 18, 24, 21])
    page(ws, "A1:H38", tall=1)
    return ws


def read_me(ws, sets):
    put(ws, "A1", "IT budget and contract decision workbook", bold=True, size=16, color=NAVY)
    put(ws, "A2", LABEL, bold=True, color="7A1F00")
    text = [
        "Answers three questions: which contract must be decided now, what staying, renewing smaller or changing provider costs over the whole term,",
        "and whether an overspend comes from price, volume or timing. Plain formulas: no macros, no links to other files, nothing to sign in to.",
        "1. Read the filled sheets first: Contracts, Budget, Variance, Renewal options, Revisions, One page.",
        "2. Fill column D below, then the blue cells on the sheets whose names begin with 'My'. They have the same formulas and are empty.",
        "3. Only the blue cells can be changed. Rows cannot be inserted or deleted: clear the cells instead. The sheets are protected without a password (Review > Unprotect Sheet).",
        "4. A blank is never read as zero. The row, the totals and the one page show 'Unknown' until it is typed. Type 0 if there is none.",
    ]
    for i, t in enumerate(text):
        put(ws, f"A{4 + i}", t)
    band(ws, 11, 1, 5, "SETTINGS. INPUT: type in the blue cells. All are required except the second entity", NAVY)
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
              "Revisions that do not agree with the Budget sheet",
              "Contracts with an input missing or not usable", "Budget lines with an input missing or not usable",
              "Closed months or lines without an actual amount",
              "Actuals or variance rows: input, name or row missing",
              "Budget lines that cannot be forecast", "Entries below or on a Total row, which are not counted",
              "Settings not filled, or text where a number belongs",
              "Contracts whose service name is written more than once", "Rows typed but not calculated, or not in the forecast",
              "Cells that give an error"]
    for i, label in enumerate(checks):
        q = r + 1 + i
        cell(ws, f"A{q}", label)
        cell(ws, f"B{q}")
        ws.merge_cells(f"A{q}:B{q}")
        cell(ws, f"E{q}", ("A contract without a line is missing from the forecast.", "Sums by name would count twice.",
                           "", "The typed price or quantity does not match the invoices.", "",
                           "Contracts sheet: see Status, If nobody acts, Start by (empty) and the last column.", "See the Check column of the plan.",
                           "A missing invoice is not a saving. Type 0 if nothing was invoiced.", "See the Check columns on the Budget sheet and the last column on the Variance sheet.",
                           "See the Check column of the forecast.", "Move them into the table, or use a second file.",
                           "Only the second entity may stay empty. Type numbers without a unit or a currency.",
                           "They would count twice. Give each contract its own name.",
                           "A row was inserted, deleted or typed outside the table. Move the entry into an empty blue row.",
                           "See the cells that begin with #. The figures on the one page cannot be used.")[i], color="3A424D", h="left")
        for s in sets:
            p, a, f = budget_rows(s)
            n = s.n_lines
            b, ct = f"'{s.name('Budget')}'!", f"'{s.name('Contracts')}'!"
            ce, re_, ve = C0 + s.n_contracts, R0 + s.n_revisions, V0 + n  # Total rows

            def col(sheet, letter, first, count):
                return f"{sheet}${letter}${first}:${letter}${first + count - 1}"
            cq = col(ct, "Q", C0, s.n_contracts)
            good = "*".join(f"ISNUMBER({col(ct, x, C0, s.n_contracts)})" for x in ("P", "AG"))
            av, vu, pv = col(b, "V", a, n), col(s_v := f"'{s.name('Variance')}'!", "U", V0, n), col(b, "V", p, n)
            rn = f"'{s.name('Revisions')}'!"
            below = "+".join(
                [f'({sh}$A${t}<>"Total")' for sh, t in ((ct, ce), (b, p + n), (b, a + n), (b, f + n), (s_v, ve), (rn, re_))]
                + [f'SUMPRODUCT(({area}<>"")*1)' for area in (
                    f"{ct}$A${ce + 1}:$M${ce + 1}", f"{ct}$C${ce + 2}:$M${ce + 100}", f"{b}$A${p + n + 1}:$T${p + n + 2}", f"{b}$A${a + n + 1}:$T${a + n + 2}",
                    f"{s_v}$A${ve + 1}:$Q${ve + 1}", f"{s_v}$D${ve + 2}:$Q${ve + 100}", f"{rn}$A${re_ + 1}:$F${re_ + 1}", f"{rn}$B${re_ + 2}:$F${re_ + 100}")])
            lines = f"'{s.name('Budget')}'!$A${p}:$A${p + s.n_lines - 1}"
            cl = f"'{s.name('Contracts')}'!$C${C0}:$C${C0 + s.n_contracts - 1}"
            cs = f"'{s.name('Contracts')}'!$A${C0}:$A${C0 + s.n_contracts - 1}"
            v, e = f"'{s.name('Variance')}'!", V0 + s.n_lines - 1
            numbers = f"{s.setting('as_of')}:{s.setting('closed').split('!')[1]},{s.setting('window')}:{s.setting('threshold').split('!')[1]}"
            days = numbers.split(",")[1]
            # Rows with an entry anywhere on the sheet, less the headings and notes, less the rows that got a result.
            uncounted = []
            for base, columns, tables, results in (
                    ("Contracts", "ABCDEFGHIJKLM", [(C0, s.n_contracts)], [cq]),
                    ("Budget", "ABCDEFGHIJKLMNOPQRST", [(p, n), (a, n), (f, n)], [pv, av, col(b, "V", f, n)]),
                    ("Variance", "ADEOPQ", [(V0, n)], [vu]),
                    ("Revisions", "ABCDEF", [(R0, s.n_revisions)], [col(rn, "G", R0, s.n_revisions)])):
                sheet = ws.parent[s.name(base)]
                any_entry = "+".join(f"({wide(chr(39) + sheet.title + chr(39) + '!', x)}<>\"\")" for x in columns)
                uncounted.append(f"SUMPRODUCT(({any_entry}>0)*1)-{fixed_rows(sheet, columns, *tables)}-" + "-".join(map(has_entry, results)))
            rv = f"'{s.name('Revisions')}'!$H${R0}:$H${R0 + s.n_revisions - 1}"
            formula = [
                f'=SUMPRODUCT(({cs}<>"")*(COUNTIF({lines},{cl})=0))',
                f'=SUMPRODUCT(({lines}<>"")*(COUNTIF({lines},{lines})>1))',
                f'=IF({unset(s.setting("threshold"))},IF({filled(cs.split(":")[0], cs.split(":")[1])}+{filled(*lines.split(":"))}=0,0,"Set threshold"),COUNTIF({v}$U${V0}:$U${e},"Reason missing"))',
                f'=COUNTIF({v}$N${V0}:$N${e},">0.5")+COUNTIF({v}$N${V0}:$N${e},"<-0.5")',
                f'=COUNTIF({rv},"Line not found")+COUNTIF({rv},"No*")+COUNTIF({rv},"Data missing")',
                f'=SUMPRODUCT(({cq}<>"")*1)-SUMPRODUCT({good}*ISNUMBER(MATCH({cq},{KNOWN},0))*({col(ct, "AJ", C0, s.n_contracts)}="OK")*({col(ct, "R", C0, s.n_contracts)}<>"Check contract"))',
                f'=SUMPRODUCT(({pv}<>"")*({pv}<>"OK"))',
                f'=SUM({col(b, "H", a, n)})+SUMPRODUCT(({pv}<>"")*(COUNTIF({col(b, "A", a, n)},{lines})=0))*({b}$B$4<>0)',
                f'=SUMPRODUCT(({av}<>"")*({av}<>"OK"))+SUMPRODUCT(({vu}<>"")*({vu}<>"OK")*({vu}<>"Reason missing"))'
                f'+SUMPRODUCT(({col(b, "X", f, n)}>0)*(COUNTIF({col(s_v, "A", V0, n)},{col(b, "A", f, n)})=0))',
                f'=COUNTIF({col(b, "U", f, n)},"Unknown")',
                f"={below}",
                f'=IF({filled(*cs.split(":"))}+{filled(*lines.split(":"))}=0,0,6-COUNT({numbers})+COUNTIF({days},"<0")+({s.setting("currency")}="")+({s.setting("entity_a")}=""))',
                f'=SUMPRODUCT(({cs}<>"")*(COUNTIF({cs},{cs})>1))',
                "=" + "+".join([f"ABS({x})" for x in uncounted] + [f'ABS({has_entry(pv)}-{has_entry(col(b, "V", f, n))})']),
                "=" + "+".join(f'SUMPRODUCT(1-ISNUMBER(({wide(sh, "A", end)}="")*1))' for sh, end in (
                    (ct, "AJ"), (b, "Y"), (s_v, "Y"), (f"'{s.name('Renewal options')}'!", "E"), (rn, "H"))),
            ][i]
            cell(ws, f"{s.col}{q}", f'=IFERROR({formula[1:]},"Error")', "0", h="center", bold=True)
    assert (r + 1, len(checks)) == (CHECK_FIRST, N_CHECKS)
    last = r + len(checks)
    ws.conditional_formatting.add(f"C{r + 1}:D{last}", FormulaRule(
        formula=[f"C{r + 1}<>0"], fill=PatternFill("solid", bgColor="F8D7DA"), font=Font(color="5C0A14", bold=True)))
    q = last + 2
    band(ws, q, 1, 5, "LIMITS", GREY)
    for i, t in enumerate([
        "No tax, no currency conversion, no discounting of later years, no depreciation of CAPEX. This is not accounting or legal advice.",
        "Notice days are calendar days to the day the supplier must have the notice. Read the contract: some ask for a set form, or for the end of a month or quarter.",
        CONTINUED,
        "After a renewal, enter the new end date and set the price change again. Otherwise the increase is counted twice.",
        "Every closed month needs an actual amount and every difference an answer (does it last, is it still to pay). Until then the forecast stays unknown.",
        "Prices and quantities are averages for the period. A line that changes in mid-period shows a remainder under 'Not explained'.",
    ]):
        put(ws, f"A{q + 1 + i}", t)
    put(ws, f"A{q + 8}", "Umut Becan. CC BY 4.0. Source and updates: it-leadership-playbooks on GitHub.", color="3A424D")
    dates_only(ws, f"C{SETTING_ROW['as_of']}:D{SETTING_ROW['year']}")
    numeric(ws, f"C{SETTING_ROW['closed']}:D{SETTING_ROW['closed']}", "whole", 0, 12, "Type 0 to 12.")
    numeric(ws, f"C{SETTING_ROW['window']}:D{SETTING_ROW['ahead']}", "whole", 0, 3650, "Type whole days, 0 or more.")
    numeric(ws, f"C{SETTING_ROW['threshold']}:D{SETTING_ROW['threshold']}", what="Type a number, 0 or more, without the currency.")
    widths(ws, [30, 25, 14, 18, 78])
    page(ws, f"A1:E{q + 8}", tall=1)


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
    for sheet in wb:
        lock = sheet.protection
        lock.sheet = True  # no password: it stops slips, not people
        lock.formatCells = lock.formatColumns = lock.formatRows = lock.sort = lock.autoFilter = False
        if sheet.title.lower().endswith("variance"):
            lock.sort = True  # Excel could sort only part of a row here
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
