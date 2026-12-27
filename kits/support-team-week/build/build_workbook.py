"""Build support-team-week.xlsx. Needed only to change the workbook, not to use it.

    pip install openpyxl==3.1.5
    python build/build_workbook.py            (Windows with Excel)

The example figures come from ../sample, so the script and the workbook show the same week.
openpyxl writes formulas without results. Excel calculates a temporary copy (excel_values.ps1)
and the results are then written into the file, so it also shows values in a preview pane.
Excel never saves the shipped file: it holds no user name, path or printer data from this PC.
"""
import argparse
import csv
import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.formatting.rule import DataBarRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.datavalidation import DataValidation

KIT = Path(__file__).resolve().parent.parent
SAMPLE = KIT / "sample"
TARGET = KIT / "support-team-week.xlsx"
DATE = dt.datetime(2026, 12, 27)
BACKLOG, EXTERNAL, SWING = 45, 16, 0.2
PEOPLE_ROWS, DEMAND_ROWS, TASK_ROWS = 10, 12, 15

NAVY, INK, LINE = "1F3A4D", "1A1A1A", "B8C2CA"
INPUT_FILL, HEAD_FILL, TOTAL_FILL = "FFF6D6", NAVY, "E8EDF1"
BAD, WARN, GOOD = ("FBE3E0", "7A1610"), ("FFE9C7", "6B3F00"), ("E1F0E4", "174D27")
H1 = "0.0"
SIGNED = "+0.0;-0.0;0.0"
NOTE = "Example figures, invented. Replace the yellow cells with your own."

thin = Side(style="thin", color=LINE)
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)


def fill(c):
    return PatternFill("solid", start_color=c, end_color=c)


def cell(ws, ref, value=None, kind="text", fmt=None, bold=False, align=None, wrap=False, size=10):
    c = ws[ref]
    c.value = value
    c.font = Font(name="Arial", size=size, bold=bold, color=INK)
    boxed = kind != "text"
    if boxed and align is None:
        align = "right" if fmt else "left"
    c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap,
                            indent=int(boxed and align in ("left", "right")))
    if kind in ("input", "calc", "head", "total"):
        c.border = BOX
    if kind == "input":
        c.fill = fill(INPUT_FILL)
    elif kind == "head":
        c.fill = fill(HEAD_FILL)
        c.font = Font(name="Arial", size=size, bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=True, indent=int(align == "left"))
    elif kind == "total":
        c.fill = fill(TOTAL_FILL)
        c.font = Font(name="Arial", size=size, bold=True, color=INK)
    if fmt:
        c.number_format = fmt
    return c


def merged(ws, area, value, **kw):
    first, last = area.split(":")
    ws.merge_cells(area)
    c = cell(ws, first, value, **kw)
    if kw.get("kind") in ("input", "calc", "head", "total"):
        for row in ws[area]:
            for x in row:
                x.border = BOX
    return c


def sheet(wb, name, title, sub, widths, area):
    ws = wb.create_sheet(name)
    ws.sheet_view.showGridLines = False
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[L(i)].width = w
    cell(ws, "A1", title, bold=True, size=16)
    ws["A1"].font = Font(name="Arial", size=16, bold=True, color=NAVY)
    cell(ws, "A2", sub)
    ws.row_dimensions[1].height = 26
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top, ws.page_margins.bottom = 0.5, 0.6
    ws.oddFooter.left.text = "Example figures, invented"
    ws.oddFooter.right.text = "&A"
    ws.print_area = area
    return ws


def heads(ws, row, names, height=32, first=1, plain=False):
    for i, n in enumerate(names, first):
        cell(ws, f"{L(i)}{row}", n, "head", align="left" if i == first or plain else "center")
    ws.row_dimensions[row].height = height


def heights(ws, first, last, height=18):
    for r in range(first, last + 1):
        ws.row_dimensions[r].height = height


def state(ws, area, ref, bad, warn, good):
    """Colour repeats what the text already says."""
    for values, (bg, fg) in ((bad, BAD), (warn, WARN), (good, GOOD)):
        if not values:
            continue
        test = ",".join(f'{ref}="{v}"' for v in values)
        ws.conditional_formatting.add(area, FormulaRule(
            formula=[f"OR({test})"], fill=fill(bg), font=Font(color=fg, bold=True)))


def rows(name):
    with open(SAMPLE / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(text):
    v = float(text)
    return int(v) if v == int(v) else v


def at_least(ws, area, top=None):
    v = DataValidation(type="decimal", operator="between", formula1="0", formula2=str(top or 100000),
                       allow_blank=True, showErrorMessage=True, errorTitle="Not a valid figure",
                       error=f"Enter a number from 0 to {top or 100000}.")
    ws.add_data_validation(v)
    v.add(area)


def choice(ws, area, options, message):
    v = DataValidation(type="list", formula1=f'"{options}"', allow_blank=True, showErrorMessage=True,
                       errorTitle="Choose from the list", error=message)
    ws.add_data_validation(v)
    v.add(area)


def people_sheet(wb):
    ws = sheet(wb, "People", "People and hours", NOTE,
               [22, 11, 11, 13, 11, 12, 12, 12, 13, 12, 13, 38], "A1:L18")
    heads(ws, 4, ["Person or role", "Contract hours", "Leave this week", "Meetings and admin, %",
                  "Project hours", "Leave next week", "Project next week", "Here this week, h",
                  "For support this week, h", "Here next week, h", "For support next week, h", "Check"], 46)
    data = rows("people.csv")
    for i in range(PEOPLE_ROWS):
        r = 5 + i
        p = data[i] if i < len(data) else None
        keys = ["person", "contract_hours", "leave_hours", "meeting_pct", "project_hours",
                "next_leave_hours", "next_project_hours"]
        for col, k in zip("ABCDEFG", keys):
            v = None if p is None else p[k] if k == "person" else num(p[k])
            if k == "meeting_pct" and v is not None:
                v = v / 100
            cell(ws, f"{col}{r}", v, "input", None if col == "A" else "0%" if col == "D" else H1)
        for col, f in (("H", f"B{r}-C{r}"), ("I", f"(B{r}-C{r})*(1-D{r})-E{r}"),
                       ("J", f"B{r}-F{r}"), ("K", f"(B{r}-F{r})*(1-D{r})-G{r}")):
            cell(ws, f"{col}{r}", f'=IF(A{r}="","",{f})', "calc", H1)
        cell(ws, f"L{r}", f'=IF(A{r}="",IF(COUNT(B{r}:G{r})>0,"Name is missing",""),'
             f'IF(COUNTIF($A$5:$A${4 + PEOPLE_ROWS},A{r})>1,"Name is written twice",'
             f'IF(OR(C{r}>B{r},F{r}>B{r}),"Leave is more than contract hours",'
             f'IF(OR(I{r}<-0.000001,K{r}<-0.000001),"Project hours are more than the hours left","OK"))))', "calc")
    end = 4 + PEOPLE_ROWS
    t = end + 1
    cell(ws, f"A{t}", "Team", "total")
    for col in "BCEFGHIJK":
        cell(ws, f"{col}{t}", f"=SUM({col}5:{col}{end})", "total", H1)
    cell(ws, f"D{t}", None, "total")
    cell(ws, f"L{t}", None, "total")
    cell(ws, "A17", "Plans hours only. Use roles or labels instead of names, and never write the reason for leave. "
                    "Do not use these figures to rate or rank people.")
    cell(ws, "A18", "Hours for support = (contract - leave) x (1 - meetings and admin share) - project hours.")
    at_least(ws, f"B5:C{end}")
    at_least(ws, f"E5:G{end}")
    at_least(ws, f"D5:D{end}", 1)
    state(ws, f"L5:L{end}", "$L5", ["Name is missing", "Name is written twice", "Leave is more than contract hours"],
          ["Project hours are more than the hours left"], [])
    heights(ws, 5, 18)
    ws.freeze_panes = "B5"


def demand_sheet(wb):
    ws = sheet(wb, "Demand", "Work expected this week", NOTE, [34, 16, 14, 14, 14, 34], "A1:F26")
    heads(ws, 4, ["Work type", "Queue or scheduled", "Number per week", "Minutes each", "Hours needed", "Check"], 32)
    data = rows("demand.csv")
    for i in range(DEMAND_ROWS):
        r = 5 + i
        d = data[i] if i < len(data) else None
        cell(ws, f"A{r}", d and d["work_type"], "input")
        cell(ws, f"B{r}", d and d["kind"].capitalize(), "input", align="center")
        cell(ws, f"C{r}", d and num(d["number_per_week"]), "input", "0")
        cell(ws, f"D{r}", d and num(d["minutes_each"]), "input", "0")
        cell(ws, f"E{r}", f'=IF(A{r}="","",C{r}*D{r}/60)', "calc", H1)
        cell(ws, f"F{r}", f'=IF(A{r}="",IF(COUNTA(B{r}:D{r})>0,"Work type is missing",""),'
             f'IF(AND(B{r}<>"Queue",B{r}<>"Scheduled"),"Choose Queue or Scheduled","OK"))', "calc")
    q = lambda col: f'SUMIFS({col}5:{col}16,B5:B16,"Queue",A5:A16,"<>")'
    lines = [
        ("Hours needed in total", "=B19+B20", H1, "total"),
        ("Hours for tickets in the queue", f"={q('E')}", H1, "calc"),
        ("Hours for scheduled work", '=SUMIFS(E5:E16,B5:B16,"Scheduled",A5:A16,"<>")', H1, "calc"),
        ("Tickets expected", f"={q('C')}", "0", "calc"),
        ("Average minutes per ticket", "=IF(B21=0,0,B19*60/B21)", H1, "calc"),
        ("Tickets waiting now", BACKLOG, "0", "input"),
    ]
    for r, (label, v, fmt, kind) in enumerate(lines, 18):
        cell(ws, f"A{r}", label, "total" if kind == "total" else "calc")
        cell(ws, f"B{r}", v, kind, fmt)
    cell(ws, "A25", "Queue = tickets that can wait. Scheduled = work with a date, done before the queue. "
                    "Next week is planned with the same demand.")
    cell(ws, "A26", "Not for live phone calls: callers do not wait in a weekly total. Use a call-centre staffing method for those.")
    choice(ws, "B5:B16", "Queue,Scheduled", "Choose Queue or Scheduled.")
    at_least(ws, "C5:D16")
    at_least(ws, "B23")
    state(ws, "F5:F16", "$F5", ["Work type is missing", "Choose Queue or Scheduled"], [], [])
    heights(ws, 5, 26)
    ws.freeze_panes = "B5"


def assumptions_sheet(wb):
    n = DEMAND_ROWS + 2
    ws = sheet(wb, "Assumptions", "Which assumption matters most", NOTE,
               [46, 14, 15, 17, 17, 19, 20], f"A1:G{8 + n}")
    cell(ws, "A4", "Change each assumption by, one at a time", "calc")
    cell(ws, "B4", SWING, "input", "0%")
    cell(ws, "D4", "Spare (+) or short (-) hours with your figures", align="right")
    ws.merge_cells("D4:F4")
    cell(ws, "G4", "=Options!B10", "total", SIGNED)
    heads(ws, 6, ["Assumption, largest effect first", "Hours in the plan", "Effect on the week, h",
                  "Hours balance if higher", "Hours balance if lower", "Change that brings it to zero",
                  "Changes the answer alone?"], 34)
    first, calc = 7, 26
    keys = f"$C${calc}:$C${calc + n - 1}"
    for k in range(1, n + 1):
        r = first + k - 1
        pos = f"MATCH(LARGE({keys},{k}),{keys},0)"
        ok = f"COUNT({keys})<{k}"
        cell(ws, f"A{r}", f'=IF({ok},"",INDEX($A${calc}:$A${calc + n - 1},{pos}))', "calc")
        cell(ws, f"B{r}", f'=IF({ok},"",INDEX($B${calc}:$B${calc + n - 1},{pos}))', "calc", H1)
        cell(ws, f"C{r}", f'=IF(B{r}="","",B{r}*$B$4)', "calc", '"+/-" 0.0')
        cell(ws, f"D{r}", f'=IF(B{r}="","",ROUND($G$4-C{r},9))', "calc", SIGNED)
        cell(ws, f"E{r}", f'=IF(B{r}="","",ROUND($G$4+C{r},9))', "calc", SIGNED)
        cell(ws, f"F{r}", f'=IF(B{r}="","",IF($G$4/B{r}<-1,"Not alone",$G$4/B{r}))', "calc", "+0%;-0%;0%", align="right")
        cell(ws, f"G{r}", f'=IF(B{r}="","",IF(AND($G$4>=0,D{r}<0),"Yes, if higher",'
             f'IF(AND($G$4<0,E{r}>=0),"Yes, if lower","No")))', "calc", align="center")
    cell(ws, f"A{8 + n}", "Each one is moved alone. Errors with the same cause add up, for example when every "
                          "handling time comes from the same estimate.")
    cell(ws, f"A{calc - 2}", "Working table for the list above (not printed)", bold=True)
    heads(ws, calc - 1, ["Assumption", "Hours in the plan", "Sort value"], 20)
    for i in range(n):
        r = calc + i
        if i < DEMAND_ROWS:
            name = f'=IF(Demand!A{5 + i}="","",Demand!A{5 + i}&": number or minutes each")'
            hours = f'=IF(Demand!A{5 + i}="",0,Demand!E{5 + i})'
        elif i == DEMAND_ROWS:
            name, hours = "Project hours", "=People!E15"
        else:
            name = "Meetings and administration share"
            hours = '=SUMPRODUCT((People!A5:A14<>"")*(People!B5:B14-People!C5:C14)*People!D5:D14)'
        cell(ws, f"A{r}", name, "calc")
        cell(ws, f"B{r}", hours, "calc", H1)
        cell(ws, f"C{r}", f'=IF(B{r}>0,ROUND(B{r},6)-ROW()/100000000,"")', "calc", "0.0")
    heights(ws, first, 8 + n)
    at_least(ws, "B4", 1)
    ws.conditional_formatting.add(f"G{first}:G{first + n - 1}", FormulaRule(
        formula=[f'LEFT(G{first},3)="Yes"'], fill=fill(WARN[0]), font=Font(color=WARN[1], bold=True)))
    ws.conditional_formatting.add(f"C{first}:C{first + n - 1}", DataBarRule(
        start_type="num", start_value=0, end_type="max", color="9DB9CC", showValue=True))


def options_sheet(wb):
    ws = sheet(wb, "Options", "Three options over two weeks", NOTE, [44, 26, 26, 26], "A1:D22")
    cell(ws, "A4", "External hours to compare", "calc")
    cell(ws, "B4", EXTERNAL, "input", H1)
    heads(ws, 6, ["", "Accept the backlog and tell users", "Move this week's project work to next week",
                  "Bring in external hours"], 34)
    cell(ws, "A6", "Option", "head")
    done = "IF(Demand!$B$22=0,0,MAX(0,{c}{h}-Demand!$B$20)*60/Demand!$B$22)"
    bad = "MAX(0,Demand!$B$20-MAX(0,{c}{h}))"
    for col, now, later in (("B", "", ""), ("C", "+People!$E$15", "-People!$E$15"), ("D", "+$B$4", "")):
        d1, d2 = done.format(c=col, h=8), done.format(c=col, h=13)
        lines = {
            8: (f"=People!$I$15{now}", H1, "calc"),
            9: ("=Demand!$B$18", H1, "calc"),
            10: (f"=ROUND({col}8-{col}9,9)", SIGNED, "total"),
            11: (f"=MAX(0,Demand!$B$23+Demand!$B$21-{d1})", "0", "total"),
            13: (f"=People!$K$15{later}", H1, "calc"),
            14: ("=Demand!$B$18", H1, "calc"),
            15: (f"=ROUND({col}13-{col}14,9)", SIGNED, "total"),
            16: (f"=MAX(0,{col}11+Demand!$B$21-{d2})", "0", "total"),
            17: (f"={bad.format(c=col, h=8)}+{bad.format(c=col, h=13)}", H1, "calc"),
        }
        for r, (f, fmt, kind) in lines.items():
            cell(ws, f"{col}{r}", f, kind, fmt)
    for r, text, kind in ((8, "Hours for support", "calc"), (9, "Hours of work", "calc"),
                          (10, "Spare (+) or short (-)", "total"), (11, "Tickets waiting at the end", "total"),
                          (13, "Hours for support", "calc"), (14, "Hours of work, same demand", "calc"),
                          (15, "Spare (+) or short (-)", "total"), (16, "Tickets waiting at the end", "total"),
                          (17, "Scheduled work not covered in the two weeks, h", "calc")):
        cell(ws, f"A{r}", text, kind)
    merged(ws, "A7:D7", "This week", bold=True)
    merged(ws, "A12:D12", "Next week", bold=True)
    cell(ws, "A18", "What it depends on", "calc")
    for col, t in (("B", "Users accept the wait and are told how long it is."),
                   ("C", "The project owner agrees, and next week's leave plan holds."),
                   ("D", "The outside help can start this week, has access and knows the work.")):
        cell(ws, f"{col}18", t, "calc", wrap=True)
    heights(ws, 7, 22)
    ws.row_dimensions[4].height = 18
    ws.row_dimensions[18].height = 48
    cell(ws, "A20", "Hours missing this week", "calc")
    cell(ws, "B20", "=MAX(0,-B10)", "calc", H1)
    cell(ws, "A21", "Project hours that could move", "calc")
    cell(ws, "B21", "=People!E15", "calc", H1)
    cell(ws, "A22", "Moving project work adds no hours over the two weeks. It changes who waits, and when.")
    at_least(ws, "B4")
    for area in ("B10:D10", "B15:D15"):
        ref = area.split(":")[0]
        ws.conditional_formatting.add(area, FormulaRule(formula=[f"{ref}<0"], fill=fill(BAD[0]),
                                                        font=Font(color=BAD[1], bold=True)))


def coverage_sheet(wb):
    last = 2 + PEOPLE_ROWS
    a, z = "C", L(last)
    cols = [40, 10] + [7.5] * PEOPLE_ROWS + [9, 9, 17, 30, 7]
    ws = sheet(wb, "Coverage", "Who can do each critical task this week", NOTE, cols, "A1:Q23")
    T, H, S, O, N = (L(last + i) for i in range(1, 6))
    heads(ws, 4, ["Task", "Critical?"], 112)
    for i in range(PEOPLE_ROWS):
        c = cell(ws, f"{L(3 + i)}4", f'=IF(People!A{5 + i}="","",People!A{5 + i})', "head", align="center")
        c.alignment = Alignment(horizontal="center", vertical="center", text_rotation=90, wrap_text=True)
        cell(ws, f"{L(3 + i)}5", f'=IF(People!A{5 + i}="","",IF(People!B{5 + i}<=People!C{5 + i},"No",'
             f'IF(People!C{5 + i}>0,"Part","Yes")))', "total", align="center")
    for col, t in ((T, "People trained"), (H, "Here this week"), (S, "Status"),
                   (O, "Only person here"), (N, "Risk no.")):
        cell(ws, f"{col}4", t, "head", align="center")
        cell(ws, f"{col}5", None, "total")
    cell(ws, "A5", "Here this week?", "total")
    cell(ws, "B5", None, "total")
    tasks = rows("skills.csv")
    names = [p["person"] for p in rows("people.csv")]
    for i in range(TASK_ROWS):
        r = 6 + i
        t = tasks[i] if i < len(tasks) else None
        cell(ws, f"A{r}", t and t["task"], "input")
        cell(ws, f"B{r}", t and t["critical"].capitalize(), "input", align="center")
        for k in range(PEOPLE_ROWS):
            v = "x" if t and k < len(names) and t[names[k]] else None
            cell(ws, f"{L(3 + k)}{r}", v, "input", align="center")
        x = f'({a}{r}:{z}{r}="x")'
        here = f'(({a}$5:{z}$5="Yes")+({a}$5:{z}$5="Part"))'
        cell(ws, f"{T}{r}", f'=IF(A{r}="","",SUMPRODUCT({x}*({a}$4:{z}$4<>"")))', "calc", "0", align="center")
        cell(ws, f"{H}{r}", f'=IF(A{r}="","",SUMPRODUCT({x}*{here}))', "calc", "0", align="center")
        cell(ws, f"{S}{r}", f'=IF(A{r}="","",IF({T}{r}=0,"Nobody trained",IF({H}{r}=0,"Nobody here",'
             f'IF({H}{r}=1,"One person here",IF(SUMPRODUCT({x}*({a}$5:{z}$5="Yes"))=0,"Check days","Covered")))))',
             "calc", align="center")
        who = f"INDEX({a}$4:{z}$4,SUMPRODUCT({x}*{here}*(COLUMN({a}$4:{z}$4)-2)))"
        part = f'IF(SUMPRODUCT({x}*({a}$5:{z}$5="Part"))=1," (part of the week)","")'
        cell(ws, f"{O}{r}", f'=IF({H}{r}=1,{who}&{part},"")', "calc")
        cell(ws, f"{N}{r}", f'=IF(AND(A{r}<>"",B{r}="Yes",{S}{r}<>"Covered"),COUNT({N}$5:{N}{r - 1})+1,"")',
             "calc", "0", align="center")
    cell(ws, "A22", "x = can do the task without help. It records training, not how well or how fast somebody works.")
    cell(ws, "A23", "Check days = everyone who can do it has some leave this week, so they may be away on the same day. "
                    "Tasks that are not critical get a status but no risk number.")
    heights(ws, 5, 23)
    choice(ws, "B6:B20", "Yes,No", "Choose Yes or No.")
    choice(ws, f"{a}6:{z}20", "x", "Write x, or leave the cell empty.")
    state(ws, f"{S}6:{S}20", f"${S}6", ["Nobody trained", "Nobody here"], ["One person here", "Check days"], ["Covered"])
    ws.freeze_panes = "C6"


def result_sheet(wb):
    ws = sheet(wb, "Result", "Support team week", "Example figures, invented. This page fills itself, "
               "except the yellow decision cells.", [40, 19, 3, 46, 15, 16, 15, 15], "A1:H29")
    empty = "OR(People!B15=0,Demand!B19=0)"
    merged(ws, "A4:B4", f'=IF({empty},"ENTER YOUR FIGURES",IF(Options!B10<0,"DOES NOT FIT",'
           'IF(COUNTIF(Assumptions!G7:G20,"Yes*")>0,"TIGHT","FITS")))', kind="calc", bold=True, size=18, align="center")
    c = cell(ws, "D4", "=Options!B10", "calc", '0.0 "hours spare";0.0 "hours short";0.0 "hours spare"', size=18,
             bold=True, align="center")
    merged(ws, "E4:H4", '=IF(COUNTIF(People!L5:L14,"OK")+COUNTIF(Demand!F5:F16,"OK")'
           '=COUNTA(People!A5:A14)+COUNTA(Demand!A5:A16),IF(SUMPRODUCT(--(LEFT(People!L5:L14,4)="Name"))'
           '+SUMPRODUCT(--(LEFT(Demand!F5:F16,4)="Work"))=0,"Input checks: OK","Check the marked rows on People and Demand"),'
           '"Check the marked rows on People and Demand")', kind="calc", align="center")
    ws.row_dimensions[4].height = 38
    state(ws, "A4:B4", "$A$4", ["DOES NOT FIT"], ["TIGHT", "ENTER YOUR FIGURES"], ["FITS"])

    cell(ws, "A6", "Hours this week", "head")
    cell(ws, "B6", "Hours", "head", align="center")
    for r, (t, f, kind, fmt) in enumerate((
            ("Contract hours", "=People!B15", "calc", H1),
            ("Leave", "=-People!C15", "calc", H1),
            ("Meetings and administration", "=-Assumptions!B39", "calc", H1),
            ("Project work", "=-People!E15", "calc", H1),
            ("Hours for support", "=SUM(B7:B10)", "total", H1),
            ("Work this week", "=Demand!B18", "calc", H1),
            ("Spare (+) or short (-)", "=ROUND(B11-B12,9)", "total", SIGNED)), 7):
        cell(ws, f"A{r}", t, kind)
        cell(ws, f"B{r}", f, kind, fmt)

    cell(ws, "A15", "Tickets waiting", "head")
    cell(ws, "B15", "Tickets", "head", align="center")
    rate = lambda ref: (f'=IF(Demand!B23=0,"None waiting",IF(OR({ref}<=0,Demand!B22=0),"Does not shrink",'
                        f'Demand!B23/({ref}*60/Demand!B22)))')
    for r, (t, f, kind, fmt) in enumerate((
            ("Waiting now", "=Demand!B23", "calc", "0"),
            ("Waiting at the end of this week", "=Options!B11", "total", "0"),
            ("Added this week", "=B17-B16", "calc", "+0;-0;0"),
            ("Weeks to clear, this week's hours", rate("Options!B10"), "calc", H1),
            ("Weeks to clear, next week's hours", rate("Options!B15"), "calc", H1)), 16):
        cell(ws, f"A{r}", t, kind)
        cell(ws, f"B{r}", f, kind, fmt, align="right")

    heads(ws, 6, ["Options compared", "This week, h", "Waiting after", "Next week, h", "Waiting after"], 20, first=4)
    for r, col in enumerate("BCD", 7):
        cell(ws, f"D{r}", f"=Options!{col}6", "calc")
        for k, src, fmt in (("E", 10, SIGNED), ("F", 11, "0"), ("G", 15, SIGNED), ("H", 16, "0")):
            cell(ws, f"{k}{r}", f"=Options!{col}{src}", "calc", fmt)
    cell(ws, "D10", "Hours to move or add to close the gap this week", "total")
    cell(ws, "E10", "=Options!B20", "total", H1)
    for area in ("E7:E9", "G7:G9"):
        ref = area.split(":")[0]
        ws.conditional_formatting.add(area, FormulaRule(formula=[f"{ref}<0"], fill=fill(BAD[0]),
                                                        font=Font(color=BAD[1], bold=True)))

    heads(ws, 12, ["Assumptions that matter most", "Effect, h", "Zero balance at"], 20, first=4)
    merged(ws, "G12:H12", "Changes the answer?", kind="head", align="center")
    for r in range(13, 16):
        s = r - 6
        cell(ws, f"D{r}", f"=Assumptions!A{s}", "calc")
        cell(ws, f"E{r}", f"=Assumptions!C{s}", "calc", '"+/-" 0.0')
        cell(ws, f"F{r}", f"=Assumptions!F{s}", "calc", "+0%;-0%;0%", align="right")
        merged(ws, f"G{r}:H{r}", f"=Assumptions!G{s}", kind="calc", align="center")

    cell(ws, "D17", "Critical tasks at risk this week", "head")
    merged(ws, "E17:F17", "Status", kind="head", align="center")
    merged(ws, "G17:H17", "Only person here", kind="head", align="center")
    for k in range(1, 6):
        r = 17 + k
        get = lambda col: (f'IF(MAX(Coverage!$Q$6:$Q$20)<{k},"",'
                           f'INDEX(Coverage!${col}$6:${col}$20,MATCH({k},Coverage!$Q$6:$Q$20,0)))')
        first = get("A")
        if k == 1:
            first = ('IF(COUNTIF(Coverage!$B$6:$B$20,"Yes")=0,"No critical task entered",'
                     'IF(MAX(Coverage!$Q$6:$Q$20)=0,"None",' + first + "))")
        cell(ws, f"D{r}", "=" + first, "calc")
        merged(ws, f"E{r}:F{r}", "=" + get("O"), kind="calc", align="center")
        merged(ws, f"G{r}:H{r}", "=" + get("P"), kind="calc", align="center")
    state(ws, "E18:F22", "$E18", ["Nobody trained", "Nobody here"], ["One person here", "Check days"], [])
    cell(ws, "D23", '=IF(MAX(Coverage!Q6:Q20)>5,"More on the Coverage sheet, in total:","")')
    cell(ws, "E23", '=IF(MAX(Coverage!Q6:Q20)>5,MAX(Coverage!Q6:Q20),"")', fmt="0")

    merged(ws, "A25:H25", "Decision (example)", kind="head")
    for r, t, v in ((26, "Decision", "Move this week's project work to next week."),
                    (27, "Reason", "Same backlog after two weeks as accepting it, but users do not wait longer now. "
                                   "Outside help cannot start this week."),
                    (28, "What to watch", "Next week is slightly short, so no other work is added to it."),
                    (29, "Who is told", "Project owner; users who asked for work that can wait.")):
        cell(ws, f"A{r}", t, "calc")
        merged(ws, f"B{r}:H{r}", v, kind="input")
    for r in list(range(6, 24)) + list(range(25, 30)):
        ws.row_dimensions[r].height = 20


def readme_sheet(wb):
    ws = sheet(wb, "Read me", "Support team week: capacity and coverage",
               "Does this week's support work fit the people who are here? All figures in this file are an invented example.",
               [26, 104], "A1:B23")
    heads(ws, 4, ["Sheet", "What it does"], 20, plain=True)
    lines = [
        ("Result", "One page for the decision: fit or not, backlog, options, risks. Prints on one A4 page."),
        ("People", f"Enter contract hours, leave, meetings and project hours. Up to {PEOPLE_ROWS} people."),
        ("Demand", f"Enter the expected work, minutes for each item and the tickets waiting now. Up to {DEMAND_ROWS} types."),
        ("Assumptions", "Moves each assumption by the same percentage and lists the largest effect first."),
        ("Options", "Compares accepting the backlog, moving project work and bringing in outside help, over two weeks."),
        ("Coverage", f"Mark who can do each task. Shows critical tasks with nobody or one person here. Up to {TASK_ROWS} tasks."),
    ]
    for r, (n, t) in enumerate(lines, 5):
        cell(ws, f"A{r}", n, "calc", bold=True)
        cell(ws, f"B{r}", t, "calc", wrap=True)
    cell(ws, "A12", "Yellow cells", "input")
    cell(ws, "B12", "Your input. Every other cell is calculated. To start your own week, clear the yellow cells and fill them in.", "calc")
    heads(ws, 14, ["Limits", ""], 20)
    limits = [
        ("Not for ranking people", "It has no tickets per person, no speed and no rating, and must not be used to judge or compare people."),
        ("Weekly totals", "It does not show the day or the hour. A week that fits can still have a bad Monday."),
        ("Tickets, not calls", "For work that can wait in a queue. Live phone calls need a call-centre staffing method."),
        ("Averages", "One long incident can use a day. Take the minutes from your own records, not from this example."),
        ("Any person, any ticket", "Hours are added together as if everyone can take every ticket. Coverage checks only the tasks you list."),
        ("Two weeks", "Next week uses the same demand as this week. Later weeks are not planned."),
        ("Personal data", "Leave is personal data. Use roles or labels, keep the file private and never write a reason for leave."),
    ]
    for r, (n, t) in enumerate(limits, 15):
        cell(ws, f"A{r}", n, "calc", bold=True)
        cell(ws, f"B{r}", t, "calc", wrap=True)
    for r in [*range(5, 11), 12, *range(15, 22)]:
        ws.row_dimensions[r].height = 21
    cell(ws, "A23", "it-leadership-playbooks, kits/support-team-week. Text CC BY 4.0, scripts MIT.")


def make():
    wb = Workbook()
    wb.remove(wb.active)
    for f in (readme_sheet, result_sheet, people_sheet, demand_sheet, assumptions_sheet, options_sheet, coverage_sheet):
        f(wb)
    wb.active = 1
    for i, ws in enumerate(wb.worksheets):
        ws.sheet_view.tabSelected = i == 1
    p = wb.properties
    p.creator = p.lastModifiedBy = "Umut Becan"
    p.title = "Support team week: capacity and coverage"
    p.created = p.modified = DATE
    return wb


def excel_values(path, pdf=None):
    """Formula results of a workbook, calculated by Excel: {(sheet, 'A1'): value}."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "values.json"
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
               str(Path(__file__).with_name("excel_values.ps1")), "-Path", str(Path(path).resolve()), "-Json", str(out)]
        if pdf:
            cmd += ["-Pdf", str(Path(pdf).resolve())]
        subprocess.run(cmd, check=True)
        data = json.loads(out.read_text(encoding="utf-8"))
    errors = [f"{v['sheet']}!{L(v['col'])}{v['row']}" for v in data if v["error"]]
    if errors:
        raise SystemExit("formula errors: " + ", ".join(errors))
    return {(v["sheet"], f"{L(v['col'])}{v['row']}"): v["value"] for v in data}


def add_results(path, values, names):
    """Write the results beside the formulas. Everything else in the file stays as openpyxl wrote it."""
    pattern = re.compile(r'<c r="([A-Z]+\d+)"([^>]*)><f>(.*?)</f><v\s*(?:/>|></v>)</c>', re.S)
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    done = 0
    for i, name in enumerate(names, 1):
        def put(m, name=name):
            nonlocal done
            done += 1
            v = values[(name, m.group(1))]
            attrs = re.sub(r'\s+t="\w+"', "", m.group(2))
            if v is None or isinstance(v, str):
                return f'<c r="{m.group(1)}"{attrs} t="str"><f>{m.group(3)}</f><v>{escape(v or "")}</v></c>'
            return f'<c r="{m.group(1)}"{attrs}><f>{m.group(3)}</f><v>{v!r}</v></c>'
        part = f"xl/worksheets/sheet{i}.xml"
        parts[part] = pattern.sub(put, parts[part].decode("utf-8")).encode("utf-8")
    if done != len(values):
        raise SystemExit(f"{done} formulas in the file, {len(values)} results from Excel")
    core = parts["docProps/core.xml"].decode("utf-8")
    stamp = DATE.strftime("%Y-%m-%dT%H:%M:%SZ")
    parts["docProps/core.xml"] = re.sub(r"\d{4}-\d\d-\d\dT[\d:]+Z", stamp, core).encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            info = zipfile.ZipInfo(n, DATE.timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)


def main():
    ap = argparse.ArgumentParser(description="Build support-team-week.xlsx")
    ap.add_argument("--out", type=Path, default=TARGET)
    ap.add_argument("--pdf", type=Path, help="also export the sheets, to look at them")
    a = ap.parse_args()
    wb = make()
    wb.save(a.out)
    values = excel_values(a.out, a.pdf)
    add_results(a.out, values, wb.sheetnames)
    print(f"{a.out.name}: {len(wb.sheetnames)} sheets, {len(values)} formulas calculated by Excel")


if __name__ == "__main__":
    sys.exit(main())
