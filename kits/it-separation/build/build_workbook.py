#!/usr/bin/env python3
"""Build it-separation-workbook.xlsx from the example register.

Maintainers only; users of the workbook do not need this file.
Needs Windows, Excel and `pip install openpyxl`. Excel calculates the formulas,
so the published file opens with its results already in place.

    python build_workbook.py
    python build_workbook.py --pdf FOLDER      also export every sheet as PDF
"""
import argparse
import csv
import re
import subprocess
import tempfile
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.pagebreak import Break

KIT = Path(__file__).resolve().parent.parent
AUTHOR = "Umut Becan"
LABEL = "Worked example. Every name, date and amount is invented. Replace the yellow cells with your own."
ROWS = 30          # services the workbook can hold
PASSES = 10        # dependency chains of up to PASSES - 1 links
SMALL_MARGIN = 14  # days; same value as in exit_dates.py
NO_DATE = 2958465  # 9999-12-31: stands for "no ready date" so that it wins every MAX

FONT = "Calibri"
INK, MUTED, HEAD = "1B2A33", "44525B", "1F3A4D"
INPUT, CALC, BAD, GOOD = "FFF8DC", "FFFFFF", "FBE4E1", "E3F1E6"
BAD_INK, GOOD_INK = "7A1410", "14492A"
TIGHT, TIGHT_INK = "FFDDB0", "5A3200"
LINE = Side(style="thin", color="B9C2C8")
GRID = Border(left=LINE, right=LINE, top=LINE, bottom=LINE)
DATE, MONEY = "yyyy-mm-dd", "#,##0"


def fill(color):
    return PatternFill("solid", start_color=color, end_color=color)


class Sheet:
    """A worksheet with the kit's title, table and print settings."""

    def __init__(self, book, title, heading, purpose, widths, label=LABEL):
        self.ws = ws = book.create_sheet(title)
        self.cols = len(widths)
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[L(i)].width = w
        self.put(1, 1, heading, size=16, bold=True, height=26)
        self.put(2, 1, purpose, height=18)
        self.put(3, 1, label, color=MUTED, italic=True, height=18)
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation, ws.page_setup.paperSize = "landscape", 9
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_margins.left = ws.page_margins.right = 0.4
        ws.page_margins.top, ws.page_margins.bottom = 0.45, 0.7
        ws.print_options.horizontalCentered = True
        ws.oddFooter.left.text = "&A - example data"
        ws.oddFooter.right.text = "Page &P of &N"
        # No password: this stops accidents. Rows cannot be inserted or deleted, unlocked blocks can be sorted.
        ws.protection.sheet = True
        ws.protection.sort = ws.protection.autoFilter = ws.protection.formatColumns = False

    def put(self, row, col, value, size=11, bold=False, color=INK, italic=False, bg=None,
            fmt=None, align="left", wrap=False, border=False, height=None):
        c = self.ws.cell(row, col, value)
        c.font = Font(name=FONT, size=size, bold=bold, color=color, italic=italic)
        c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap,
                                indent=1 if border and align != "center" else 0)
        if bg:
            c.fill = fill(bg)
        if fmt:
            c.number_format = fmt
        if border:
            c.border = GRID
        if height:
            self.ws.row_dimensions[row].height = height
        return c

    def head(self, row, names, height=33):
        for i, n in enumerate(names, 1):
            self.put(row, i, n, bold=True, color="FFFFFF", bg=HEAD, align="center", wrap=True, border=True)
        self.ws.row_dimensions[row].height = height
        self.ws.print_title_rows = f"{row}:{row}"

    def body(self, row, col, value, given, fmt=None, align="left", wrap=False, tight=False):
        c = self.put(row, col, value, bg=INPUT if given else CALC, fmt=fmt, align=align,
                     wrap=wrap, border=True)
        c.protection = Protection(locked=not given)
        if tight:
            c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
        return c

    def field(self, row, name, value, given, fmt=None, col=1, span=1, bold=False):
        """Label in `col`, value `span` columns further on."""
        c = self.put(row, col, name, height=21)
        c.alignment = Alignment(horizontal="left", vertical="center", indent=0 if col == 1 else 1)
        c = self.put(row, col + span, value, bg=INPUT if given else CALC, fmt=fmt, bold=bold,
                     align="right" if fmt else "left", border=True)
        c.protection = Protection(locked=not given)
        return c

    def mark(self, area, formula, good=False, tight=False):
        back, ink = (GOOD, GOOD_INK) if good else (TIGHT, TIGHT_INK) if tight else (BAD, BAD_INK)
        self.ws.conditional_formatting.add(area, FormulaRule(
            formula=[formula], fill=fill(back), font=Font(color=ink, bold=not good)))

    def choices(self, area, options):
        f = options if options.startswith("=") else f'"{options}"'
        dv = DataValidation(type="list", formula1=f, allow_blank=True, showErrorMessage=True,
                            errorTitle="Not in the list", error="Choose a value from the list.")
        self.ws.add_data_validation(dv)
        dv.add(area)

    def limit(self, area, kind, low, high, message):
        dv = DataValidation(type=kind, operator="between", formula1=str(low), formula2=str(high),
                            allow_blank=True, showErrorMessage=True, errorTitle="Check the value",
                            error=message)
        self.ws.add_data_validation(dv)
        dv.add(area)

    def dates(self, area):
        self.limit(area, "date", 36526, 109574, "Enter a date.")

    def freeze(self, cell, last_row):
        self.ws.freeze_panes = cell
        self.ws.print_area = f"A1:{L(self.cols)}{last_row}"


REG, EXIT, WHATIF, CALCS = "Service register", "Transition and exit", "What-if slip", "Calculation"
F, E = 6, 5 + ROWS                       # first and last register row
XF, XE = 11, 10 + ROWS                   # Transition and exit
WF, WE = 16, 15 + ROWS                   # What-if slip
LAST = 1048576                           # last row of a sheet
AS_OF, DAY1 = "INDEX('Read me'!$B:$B,6)", "INDEX('Read me'!$B:$B,7)"


def reg(col, row):
    """A register cell by position. INDEX on a whole column still reads the same row after rows were
    inserted, deleted or cells were dragged; a plain reference would follow the old cell or break."""
    return f"INDEX('{REG}'!${col}:${col},{row})"


NAMES = f"{reg('A', F)}:{reg('A', E)}"


def own(col, head):
    """A cell in the same row of the same sheet, for the same reason counted down from the locked heading."""
    return f"INDEX(${col}${head}:${col}${LAST},ROW()-ROW(${col}${head})+1)"


def table_problem(head, inputs, answer):
    """Text when a filled row, also far below the table, has no answer; an error value makes it an error."""
    area = lambda c: f"INDEX(${c}${head}:${c}${LAST},2):INDEX(${c}${head}:${c}${LAST},3000)"
    filled = "&".join(area(c) for c in inputs)
    return f'SUMPRODUCT((({filled})<>"")*({area(answer)}=""))'


def table_answer(problem, answer):
    return (f'IFERROR(IF({problem}>0,"INCOMPLETE: "&{problem}&" row(s) not calculated",{answer}),'
            f'"CHECK INPUT: error value in the table")')


def day(text):
    return date.fromisoformat(text) if text else None


def number(text):
    return (float(text) if "." in text else int(text)) if text else None


def read_me(book):
    s = Sheet(book, "Read me", "IT separation workbook",
              "Which services can leave the seller in time, and what does a slip cost?", [30, 18, 82])
    s.field(6, "As-of date (review date)", date(2027, 3, 22), True, DATE)
    s.field(7, "Day 1 (new company starts)", date(2027, 4, 1), True, DATE)
    s.put(6, 3, "  Every status is judged against this date. Enter =TODAY() if you want it to move.", color=MUTED)
    s.put(7, 3, "  Transition services usually run from Day 1 until their end date.", color=MUTED)
    s.dates("B6:B7")
    s.put(9, 1, "Sheets, in the order you fill them", bold=True, size=12, height=22)
    r = 10
    for name, text in [
        (REG, "One row per service: decision, owners, dependencies, ready date, and the terms of the transition service."),
        (EXIT, "Calculated: earliest exit, days of margin or days late, extension cost, last day to ask."),
        (WHATIF, "One service slips by some days: what moves, what it costs, pay for speed or for an extension."),
        ("Day 1 readiness", "The few services the new company cannot work without. Ready or Not ready, with the reason."),
        ("Contracts and licences", "Transfer, new contract or end. Supplier consent, date and owner."),
        ("Access", "Who has access to which side, until when, and what should already be removed."),
        ("Decision log", "What was decided, against which alternative, and by whom."),
        (CALCS, "How dependencies are followed. Nothing to fill in."),
    ]:
        c = s.put(r, 1, name, height=19)
        c.hyperlink = f"#'{name}'!A1"
        c.font = Font(name=FONT, size=11, color="0B4F8A", underline="single")
        s.put(r, 2, text)
        r += 1
    s.put(19, 1, "Words used here", bold=True, size=12, height=22)
    r = 20
    for name, text in [
        ("Transition service", "A service the seller keeps providing for a limited time after the sale."),
        ("Own ready date", "When the replacement is ready for validation. For a retired service: when nobody needs it any more."),
        ("Earliest exit", "Latest ready date of the service and everything it depends on, plus its validation days."),
        ("Months billed", "Whole months after the end date needed to reach the exit, never less than the minimum extension."),
        ("Extension cost", "Months billed x monthly cost x (1 + surcharge). Use one currency everywhere."),
        ("Days of margin", f"Transition end minus earliest exit. {SMALL_MARGIN} days or less is marked as a small margin."),
        ("Last day to ask", "Transition end date minus the notice days."),
    ]:
        s.put(r, 1, name, height=19)
        s.put(r, 2, text)
        r += 1
    s.put(28, 1, "Rules and limits", bold=True, size=12, height=22)
    for r, text in enumerate([
        "A blank is unknown, not zero: type 0 for zero. Unknowns are named in the row and counted in the verdict.",
        "No transition service at all? Type none as the transition end. A blank there means the end date is missing, and the plan is INCOMPLETE.",
        "Every sheet is protected without a password: only yellow cells change, and rows cannot be inserted or deleted.",
        "To add a service, type in the next empty yellow row. To remove one, clear its yellow cells. Copy and paste values; do not cut or drag cells.",
        "Sort the register with its filter arrows. Other lists: select the yellow rows from first to last yellow column, then Data > Sort.",
        "Day 1 readiness cannot be sorted: it has calculated columns between the yellow ones. Type its rows in the order you want.",
        "If you unprotect a sheet and a row falls outside the calculation, the headline says INCOMPLETE or CHECK INPUT.",
        "A general method, not legal advice. Your agreement decides how notice and extension months are counted; check it first.",
        "The cost sheets are a general method too. They count the extension fee only, not delay, staff time or penalties.",
        f"Holds {ROWS} services and dependency chains of up to {PASSES - 1} links. exit_dates.py in the same kit has no such limit.",
        "Employee transfer, tax and competition questions are out of scope.",
    ], 29):
        s.put(r, 1, text, height=19)
    s.put(41, 1, "Yellow cell: you fill it in", bg=INPUT, border=True, height=19)
    s.put(42, 1, "White cell: calculated", bg=CALC, border=True, height=19)
    s.ws.print_area = "A1:C42"
    s.ws.page_setup.fitToHeight = 1


def register(book, services):
    s = Sheet(book, REG, "Service register",
              "Decide per service.",
              [20, 16, 38, 18, 19, 14, 14, 14, 11, 10, 8, 8, 21, 9, 14, 11, 12, 13, 13, 28])
    s.head(F - 1, ["Service", "Decision", "Reason", "Owner, seller side", "Owner, new company",
                   "Depends on 1", "Depends on 2", "Depends on 3", "Own ready date", "Validation days",
                   "Exit criteria", "Criteria met", "Data to filter out", "Seller's copy removed",
                   "Transition end", "Notice days", "Monthly cost", "Surcharge if extended",
                   "Minimum extension, months", "Check"], 48)
    # Column A repeats on the second printed page, so its texts are short and continue in column B.
    s.put(2, 2, "The dependencies set the exit date, so list only what must be ready first.")
    s.put(3, 1, LABEL.split(". ")[0] + ".", color=MUTED, italic=True)
    s.put(3, 2, LABEL.split(". ", 1)[1], color=MUTED, italic=True)
    for i in range(ROWS):
        r, v = F + i, services[i] if i < len(services) else None
        deps = ((v["depends_on"].split(";") if v and v["depends_on"] else []) + [None] * 3)[:3]
        vals = [v["service"], v["decision"], v["reason"], v["seller_owner"], v["new_owner"], *deps,
                day(v["ready_date"]), number(v["validation_days"]), number(v["exit_criteria"]),
                number(v["criteria_met"]), v["data_to_filter_out"], v["seller_copy_removed"]] if v else [None] * 14
        for c, x in enumerate(vals, 1):
            s.body(r, c, x, True, fmt=DATE if c == 9 else None, wrap=c in (3, 13), tight=True,
                   align="center" if c in (9, 10, 11, 12, 14) else "left")
        none = v and v["transition_end"] == "none"
        terms = ["none" if none else day(v["transition_end"]), number(v["notice_days"]), number(v["monthly_cost"]),
                 number(v["surcharge_pct"]) / 100 if v["surcharge_pct"] else None,
                 number(v["min_extension_months"])] if v else [None] * 5
        for c, (x, fmt) in enumerate(zip(terms, (DATE, "0", MONEY, "0%", "0")), 15):
            s.body(r, c, x, True, fmt=fmt, align="right" if c == 17 else "center")
        # Sorting moves this formula, but not its plain references to other sheets, so look up by row number.
        calc = lambda c: f"INDEX({CALCS}!${c}${CB}:${c}${CB + ROWS - 1},ROW()-{F - 1})"
        status = f"INDEX('{EXIT}'!$L${XF}:$L${XE},ROW()-{F - 1})"
        i_ = lambda c: f"INDEX(${c}:${c},ROW())"      # this row, also after a cell was dragged away
        span = lambda a, b: f"{i_(a)}:{i_(b)}"
        retired = ",".join(f'IF({calc(d)}>0,INDEX($B:$B,{F - 1}+{calc(d)})="Retire",FALSE)' for d in "EFG")
        whole = lambda c: f"{i_(c)}<>INT({i_(c)})"
        outside = ",".join([f"{i_('I')}<36526", f"{i_('I')}>109574", *(f"{i_(c)}<0" for c in "JKLPQR"),
                            f"{i_('R')}>10", f'AND({i_("S")}<>"",{i_("S")}<1)',
                            f"AND(ISNUMBER({i_('O')}),OR({i_('O')}<36526,{i_('O')}>109574))",
                            *map(whole, "IJKLPS")])
        s.body(r, 20, f'=IF({i_("A")}="",IF(COUNTA({span("B", "S")})>0,"Service name missing",""),'
                      f'IF(COUNTIF(INDEX($A:$A,{F}):INDEX($A:$A,{LAST}),{i_("A")})>1,"Duplicate name",'
                      f"IF(MIN({calc('E')},{calc('F')},{calc('G')})<0,\"Unknown dependency\","
                      f'IF({calc("K")}>0,"Loop or long chain",'
                      f'IF(OR({retired}),"Depends on a retired service",'
                      f'IF(NOT(ISNUMBER({i_("I")})),"Ready date missing",'
                      f'IF(NOT(ISNUMBER({i_("J")})),"Validation days missing",'
                      f'IF(AND({i_("B")}<>"",ISNA(MATCH({i_("B")},{{"Copy","Rebuild","Keep in transition","Retire"}},0))),"Decision not recognised",'
                      f'IF(COUNTA({span("K", "L")})<>COUNT({span("K", "L")}),"Criteria not a number",'
                      f'IF(COUNTA({span("O", "S")})-IF({i_("O")}="none",1,0)<>COUNT({span("O", "S")}),"Term is not a number or date",'
                      f'IF(OR({outside}),"Value not allowed",'
                      f'IF({status}="No end date",IF({i_("O")}="none","\'none\' contradicts the row","No end date"),"OK"))))))))))))', False)
        s.ws.row_dimensions[r].height = 32 if v else 18
    s.choices(f"B{F}:B{E}", "Copy,Rebuild,Keep in transition,Retire")
    s.choices(f"F{F}:H{E}", f"=$A${F}:$A${E}")
    s.choices(f"N{F}:N{E}", "Yes,No")
    s.dates(f"I{F}:I{E}")
    s.limit(f"J{F}:L{E}", "whole", 0, 9999, "Enter a whole number, 0 or more.")
    end = DataValidation(type="custom", allow_blank=True, showErrorMessage=True, errorTitle="Check the value",
                         formula1=f'OR(O{F}="none",AND(ISNUMBER(O{F}),O{F}>=36526,O{F}<=109574))',
                         error="Enter a date, or the word none if the seller provides no such service.")
    s.ws.add_data_validation(end)
    end.add(f"O{F}:O{E}")
    s.limit(f"P{F}:P{E}", "whole", 0, 9999, "Enter whole days, 0 or more.")
    s.limit(f"Q{F}:Q{E}", "decimal", 0, 10 ** 12, "Enter the monthly amount, 0 or more.")
    s.limit(f"R{F}:R{E}", "decimal", 0, 10, "Enter a percentage, for example 25%.")
    s.limit(f"S{F}:S{E}", "whole", 1, 120, "Enter whole months, 1 or more.")
    s.mark(f"T{F}:T{E}", f'AND($T{F}<>"",$T{F}<>"OK")')
    s.put(F - 2, 15, "Terms of the transition service. No such service: type none as the transition end", bold=True, height=20)
    s.ws.auto_filter.ref = f"A{F - 1}:S{E}"     # yellow cells only: Excel sorts no locked cell
    s.freeze(f"B{F}", E)
    s.ws.sheet_properties.pageSetUpPr.fitToPage = False   # two pages wide: the plan, then the terms
    s.ws.page_setup.scale = 54
    s.ws.print_title_cols = "A:A"
    s.ws.col_breaks.append(Break(id=14))


CB = 7  # first data row of the first block on the Calculation sheet
CHECK_BLOCK = 5
POINTS = CB + CHECK_BLOCK * (ROWS + 3)   # first data row of block 6 there
PROBLEM_ROW = POINTS + ROWS + 3 + 6
PROBLEM = f"{CALCS}!$C${PROBLEM_ROW}"
PROBLEM_FILLED = f"{CALCS}!$C${PROBLEM_ROW - 6}"  # number of services typed


def points(col):
    return f"{CALCS}!{col}{POINTS}:{col}{POINTS + ROWS - 1}"


def calculation(book):
    """Follows dependencies with repeated passes, so no circular reference and no macro is needed."""
    s = Sheet(book, CALCS, "Calculation",
              "Follows the dependencies. Nothing to fill in. Dates are shown as day numbers here.",
              [5, 19] + [11] * 15, label="Shows the example data until you replace it on the other sheets.")
    step = ROWS + 3

    def block(n, title, heads, height=33):
        top = CB + n * step
        s.put(top - 2, 1, title, bold=True, height=20)
        s.head(top - 1, heads, height)
        return top

    b0 = block(0, "1. Inputs and results", [
        "No", "Service", "Own ready, plan", "Own ready, slip", "Dep. 1 row", "Dep. 2 row", "Dep. 3 row",
        "Validation days", "Final ready, plan", "Final ready, slip", "Loop or long chain",
        "Set by row, plan", "Set by row, slip", "Notice if late, plan", "Notice if late, slip",
        "Has unknowns, plan", "Has unknowns, slip"], 48)
    b1 = block(1, "2. Latest ready date, plan: each pass looks one dependency further",
               ["No", "Service"] + [f"Pass {p}" for p in range(PASSES + 1)])
    b2 = block(2, "3. Latest ready date, with the slip",
               ["No", "Service"] + [f"Pass {p}" for p in range(PASSES + 1)])
    b3 = block(3, "4. Chain length: still growing in the last pass means a loop or a chain that is too long",
               ["No", "Service"] + [f"Pass {p}" for p in range(PASSES + 1)])
    b4 = block(4, "5. Which service sets the date: follow the pointer, twice as far each time",
               ["No", "Service"] + [f"Plan {p}" for p in range(5)] + [f"Slip {p}" for p in range(5)])
    b5 = block(CHECK_BLOCK, "6. Points the headlines and warnings use", [
        "No", "Service", "Register check", "End passed, exit open", "Ready passed, criteria open",
        "Small margin notice, plan", "Small margin notice, slip"], 48)
    b6 = block(CHECK_BLOCK + 1, "7. Is every filled row calculated?", ["No", "Check", "Result"])
    assert b0 == CB
    last_pass = L(3 + PASSES)

    for i in range(ROWS):
        rr, k = F + i, b0 + i
        for b in (b0, b1, b2, b3, b4, b5):
            s.body(b + i, 1, i + 1, False, align="center")
            s.body(b + i, 2, f'=IF({reg("A", rr)}="","",{reg("A", rr)})', False)
        named = f'$B{k}=""'
        c = lambda col, f: s.body(k, col, f, False, align="center")
        c(3, f"=IF({named},0,IF(ISNUMBER({reg('I', rr)}),{reg('I', rr)},{NO_DATE}))")
        c(4, f"=IF(AND(C{k}<{NO_DATE},NOT({named}),B{k}='{WHATIF}'!$C$5),C{k}+N('{WHATIF}'!$C$6),C{k})")
        for col, src in ((5, "F"), (6, "G"), (7, "H")):
            c(col, f'=IF({reg(src, rr)}="",0,IFERROR(MATCH({reg(src, rr)},{NAMES},0),-1))')
        c(8, f'=IF(ISNUMBER({reg("J", rr)}),{reg("J", rr)},"")')
        c(9, f"={last_pass}{b1 + i}")
        c(10, f"={last_pass}{b2 + i}")
        c(11, f"=IF({last_pass}{b3 + i}<>{L(2 + PASSES)}{b3 + i},1,0)")
        c(12, f"=G{b4 + i}")
        c(13, f"=L{b4 + i}")
        for col, sheet, row, late, ask in ((14, EXIT, XF + i, "H", "K"), (15, WHATIF, WF + i, "F", "I")):
            c(col, f"=IF(AND(N('{sheet}'!{late}{row})>0,ISNUMBER('{sheet}'!{ask}{row})),'{sheet}'!{ask}{row},\"\")")
        for col, sheet, row, leave, late, cost, ask, status in (
                (16, EXIT, XF + i, "G", "H", "J", "K", "L"), (17, WHATIF, WF + i, "C", "F", "H", "I", "J")):
            at = lambda x: f"'{sheet}'!{x}{row}"
            c(col, f'=IF(OR(AND($C{b5 + i}<>"",$C{b5 + i}<>"OK"),$D{b5 + i}=1,$E{b5 + i}=1,{at(leave)}="No date",{at(leave)}="Check",'
                   f'{at(status)}="No end date",AND(N({at(late)})>0,OR(NOT(ISNUMBER({at(cost)})),'
                   f'NOT(ISNUMBER({at(ask)})),{at(status)}="As-of date missing"))),1,0)')

        # An inserted register row has no Check formula, so a name without a check is a finding too.
        d = lambda col, f: s.body(b5 + i, col, f, False, align="center")
        check = reg("T", rr)
        d(3, f'=IF({check}<>"",{check},IF({named},"","Check formula missing"))')
        closed = (f"AND(N({reg('K', rr)})>0,N({reg('L', rr)})>=N({reg('K', rr)}),{reg('N', rr)}=\"Yes\")")
        d(4, f'=IF({named},0,IF(AND(ISNUMBER({reg("O", rr)}),ISNUMBER({AS_OF})),IF(AND({reg("O", rr)}<{AS_OF},NOT({closed})),1,0),0))')
        d(5, f'=IF({named},0,IF(AND(ISNUMBER({reg("I", rr)}),ISNUMBER({AS_OF})),'
             f"IF(AND({reg('I', rr)}<{AS_OF},N({reg('L', rr)})<N({reg('K', rr)})),1,0),0))")
        for col, sheet, row, ask, status in ((6, EXIT, XF + i, "K", "L"), (7, WHATIF, WF + i, "I", "J")):
            d(col, f"=IF('{sheet}'!{status}{row}=\"Not needed, small margin\","
                   f"IF(ISNUMBER('{sheet}'!{ask}{row}),'{sheet}'!{ask}{row},\"Unknown\"),\"\")")

        for b, src in ((b1, "C"), (b2, "D")):
            s.body(b + i, 3, f"={src}{k}", False, align="center")
            for p in range(1, PASSES + 1):
                prev = L(2 + p)
                look = ",".join(f"IF(${d}{k}>0,INDEX({prev}${b}:{prev}${b + ROWS - 1},${d}{k}),"
                                f"IF(${d}{k}<0,{NO_DATE},0))" for d in "EFG")
                s.body(b + i, 3 + p, f"=MAX({prev}{b + i},{look})", False, align="center")
        s.body(b3 + i, 3, 0, False, align="center")
        for p in range(1, PASSES + 1):
            prev = L(2 + p)
            look = ",".join(f"IF(${d}{k}>0,1+INDEX({prev}${b3}:{prev}${b3 + ROWS - 1},${d}{k}),0)" for d in "EFG")
            s.body(b3 + i, 3 + p, f"=MAX({look})", False, align="center")
        for first, own, final in ((3, "C", "I"), (8, "D", "J")):
            hit = lambda d: f"IF(${d}{k}>0,INDEX(${final}${b0}:${final}${b0 + ROWS - 1},${d}{k})=${final}{k},FALSE)"
            s.body(b4 + i, first, f"=IF(${own}{k}=${final}{k},$A{k},IF({hit('E')},$E{k},"
                                  f"IF({hit('F')},$F{k},IF({hit('G')},$G{k},$A{k}))))", False, align="center")
            for p in range(1, 5):
                prev = L(first + p - 1)
                s.body(b4 + i, first + p, f"=INDEX({prev}${b4}:{prev}${b4 + ROWS - 1},{prev}{b4 + i})",
                       False, align="center")
    below = lambda a, b: f"{reg(a, E + 1)}:{reg(b, LAST)}"
    filled = f"{reg('A', F)}:{reg('A', LAST)}"
    listed = lambda sheet, col, a, z: f"COUNTIF('{sheet}'!{col}{a}:{col}{z},\"?*\")"
    errors = "+".join(f"SUMPRODUCT(--ISERROR({area}))" for area in (
        f"$A${b0}:$Q${b5 + ROWS - 1}", f"'{EXIT}'!A{XF}:O{XE}", f"'{WHATIF}'!A{WF}:L{WE}", NAMES.replace("$A:$A", "$T:$T")))
    c = lambda n, text, f: (s.body(b6 + n, 1, n + 1, False, align="center"), s.body(b6 + n, 2, text, False),
                            s.body(b6 + n, 3, f, False))
    c(0, "Services typed", f'=COUNTIF({filled},"?*")+COUNT({filled})')
    c(1, "Calculated, plan", "=" + listed(EXIT, "L", XF, XE))
    c(2, "Calculated, slip", "=" + listed(WHATIF, "J", WF, WE))
    c(3, "Cells below table", f"=COUNTA({below('A', 'S')})")
    c(4, "Error values", "=" + errors)
    c(5, "Headings in place", f'=IF(AND({reg("A", F - 1)}="Service",{reg("O", F - 1)}="Transition end",{reg("T", F - 1)}="Check"),1,0)')
    at = lambda n: f"$C${b6 + n}"
    c(6, "Problem", f'=IF({at(4)}>0,"CHECK INPUT: ERROR VALUES IN THE CALCULATION",IF({at(5)}=0,"CHECK INPUT: REGISTER ROWS MOVED",'
                    f'IF({at(0)}>MIN({at(1)},{at(2)}),"INCOMPLETE: "&({at(0)}-MIN({at(1)},{at(2)}))&" SERVICE"&IF({at(0)}-MIN({at(1)},{at(2)})=1,"","S")&" NOT CALCULATED",'
                    f'IF({at(3)}>0,"INCOMPLETE: ENTRIES OUTSIDE THE TABLE",'
                    f'IF(OR({at(1)}<>{at(0)},{at(2)}<>{at(0)}),"CHECK INPUT: ROWS MOVED IN A CALCULATED SHEET","")))))')
    assert b6 + 6 == PROBLEM_ROW
    s.cols = 17
    s.freeze("C5", b6 + 6)
    s.ws.print_title_rows = None
    for b in (b1, b2, b3, b4, b5):
        s.ws.row_breaks.append(Break(id=b - 3))


def exit_formulas(k, name, leave, end, late, months, ask, margin, final, setby):
    """Calculated columns shared by the plan and the slip case. All arguments are cell references;
    `final` and `setby` are columns on the Calculation sheet, where the service is in row `k`."""
    x, decision = XF + k - CB, reg("B", F + k - CB)
    notice, cost, surcharge, least = (f"'{EXIT}'!{c}{x}" for c in "CDEF")
    terms = "&".join(f"'{EXIT}'!{c}{x}" for c in "CDEF")
    span = f"(YEAR({leave})-YEAR({end}))*12+MONTH({leave})-MONTH({end})"
    return {
        "exit": f'=IF({name}="","",IF({CALCS}!K{k}>0,"Check",IF(OR({CALCS}!{final}{k}>={NO_DATE},'
                f'{CALCS}!H{k}=""),"No date",{CALCS}!{final}{k}+{CALCS}!H{k})))',
        "margin": f'=IF(AND(ISNUMBER({leave}),ISNUMBER({end})),{end}-{leave},"")',
        "late": f'=IF(AND(ISNUMBER({leave}),ISNUMBER({end})),MAX(0,{leave}-{end}),"")',
        "months": f'=IF({late}="","",IF({late}=0,0,IF(NOT(ISNUMBER({least})),"Minimum missing",MAX(1,{least},{span}'
                  f"+IF({end}=EOMONTH({end},0),0,IF({leave}>EDATE({end},{span}),1,0))))))",
        "cost": f'=IF({late}="","",IF({late}=0,0,IF(NOT(ISNUMBER({cost})),"Cost unknown",'
                f'IF(NOT(ISNUMBER({surcharge})),"Surcharge missing",IF(NOT(ISNUMBER({months})),"Minimum missing",'
                f'ROUND({months}*{cost}*(1+{surcharge}),2))))))',
        "ask": f'=IF(AND(ISNUMBER({end}),ISNUMBER({notice})),{end}-{notice},"")',
        "status": f'=IF({name}="","",IF({leave}="Check","Loop or long chain",IF(NOT(ISNUMBER({leave})),'
                  f'IF({CALCS}!{final}{k}>={NO_DATE},"Ready date unknown","Validation days missing"),'
                  f'IF(NOT(ISNUMBER({end})),IF(AND({end}="none",{terms}="",'
                  f'{decision}<>"Keep in transition"),"No transition service","No end date"),'
                  f'IF({late}=0,IF({margin}<={SMALL_MARGIN},"Not needed, small margin","Not needed"),'
                  f'IF({ask}="","Notice days missing",IF(NOT(ISNUMBER({AS_OF})),"As-of date missing",'
                  f'IF({ask}<{AS_OF},"Notice date passed","Ask by this date"))))))))',
        "setby": f'=IF({name}="","",IF({CALCS}!{setby}{k}={CALCS}!A{k},"Own date",'
                 f"INDEX({CALCS}!$B${CB}:$B${CB + ROWS - 1},{CALCS}!{setby}{k})))",
    }


def first_notice(col, late_cell):
    area = f"{CALCS}!{col}{CB}:{col}{CB + ROWS - 1}"
    return f'=IF({late_cell}=0,"None",IF(COUNT({area})=0,"Unknown",MIN({area})))'


def next_notice(col, late_cell):
    """The earliest notice date that has not passed."""
    area = f"{CALCS}!{col}{CB}:{col}{CB + ROWS - 1}"
    passed = f'COUNTIF({area},"<"&{AS_OF})'
    return (f'=IF({late_cell}=0,"None",IF(OR(COUNT({area})=0,NOT(ISNUMBER({AS_OF}))),"Unknown",'
            f'IF(COUNT({area})={passed},"All passed",SMALL({area},{passed}+1))))')


def unknown_count(col):
    return f"SUM({CALCS}!{col}{CB}:{col}{CB + ROWS - 1})"


def verdict(late_cell, unknown_cell, ends, otherwise=None):
    """The same words as verdict() in exit_dates.py, after anything the calculation could not reach."""
    words = (f'IF(AND({late_cell}=0,{unknown_cell}=0),IF(COUNT({ends})=0,"INCOMPLETE, NO END DATE TO COMPARE","ALL IN TIME"),'
             f'IF({late_cell}=0,"INCOMPLETE",{late_cell}&IF({late_cell}=1," SERVICE LATE"," SERVICES LATE"))'
             f'&IF({unknown_cell}=0,"",", "&{unknown_cell}&" WITH UNKNOWNS"))')
    first = f'IF({PROBLEM}<>"",{PROBLEM},IF(ISNUMBER({AS_OF}),"","CHECK INPUT: AS-OF DATE MISSING"))'
    return (f'=IFERROR(IF({first}<>"",{first}&IF({late_cell}>0,"; "&{words},""),{otherwise(words) if otherwise else words}),'
            '"CHECK INPUT: ERROR VALUES IN THE CALCULATION")')


def small_notices(col):
    """Notice dates of services that are in time by a few days only. No TEXT(): its codes depend on the language."""
    area = points(col)
    passed = f'COUNTIF({area},"<"&{AS_OF})'
    first = f"SMALL({area},{passed}+1)"
    iso = f'YEAR({first})&"-"&RIGHT("0"&MONTH({first}),2)&"-"&RIGHT("0"&DAY({first}),2)'
    return (f'=IFERROR(IF(COUNT({area})+COUNTIF({area},"Unknown")=0,"",IF(NOT(ISNUMBER({AS_OF})),"Small-margin services: as-of date missing",'
            f'"Small-margin services: next notice date "&IF(COUNT({area})={passed},"none open",{iso})'
            f'&", passed "&{passed}&", unknown "&COUNTIF({area},"Unknown"))),"Check input: error value")')


def partial_cost(leave, status, cost):
    """Counts the rows that the cost total leaves out."""
    return (f'(COUNTIF({leave},"No date")+COUNTIF({leave},"Check")+COUNTIF({status},"No end date")'
            f'+SUMPRODUCT(ISTEXT({cost})*({cost}<>"")))')


def register_warning(s, row):
    area = points("$C")
    open_points = f'SUMPRODUCT(({area}<>"")*({area}<>"OK"))'
    s.put(row, 1, f'=IFERROR(IF(LEFT({PROBLEM},10)="INCOMPLETE","Register check needs attention: only rows 6 to 35 are calculated. '
                  f'Move the others into an empty yellow row there",IF({PROBLEM}<>"","Register check needs attention: cells or rows were moved or hold an error. '
                  f'Undo, or start from a new copy",IF({open_points}=0,"Register check: no open points",'
                  f'"Register check: "&{open_points}&" row(s) need attention, see the Check column"))),'
                  '"Register check needs attention: a cell holds an error value")', color=MUTED, height=20)
    s.mark(f"A{row}", f'ISNUMBER(SEARCH("attention",$A${row}))')


def transition(book):
    s = Sheet(book, EXIT, "Transition and exit",
              "The plan as written in the service register, with its terms. Nothing to fill in here.",
              [20, 14, 9, 11, 11, 14, 12, 10, 10, 12, 12, 24, 18, 10, 26],
              label="Shows the example data until you replace it in the service register.")
    rng = lambda col: f"{col}{XF}:{col}{XE}"
    s.field(5, "Services late", f'=COUNTIF({rng("H")},">0")', False, "0", bold=True)
    out = partial_cost(rng("G"), rng("L"), rng("J"))
    s.put(4, 1, verdict("B5", "N6", rng("B"), lambda words: f'IF({PROBLEM_FILLED}=0,"NO SERVICES LISTED",{words})'),
          size=13, bold=True, height=24)
    s.field(6, f'=IF({out}=0,"Extension cost","Known cost only")', f'=SUM({rng("J")})', False, MONEY, bold=True)
    s.field(7, "First notice date", first_notice("N", "B5"), False, DATE, bold=True)
    s.field(5, "No exit date", f'=COUNTIF({rng("G")},"No date")+COUNTIF({rng("G")},"Check")', False, "0",
            col=4, span=2, bold=True)
    s.field(6, "Late, cost unknown", f'=SUMPRODUCT(ISTEXT({rng("J")})*({rng("J")}<>""))', False, "0", col=4, span=2, bold=True)
    s.field(7, "As-of date", f'=IF(ISNUMBER({AS_OF}),{AS_OF},"Missing")', False, DATE, col=4, span=2)
    s.field(5, "Next open notice date", next_notice("N", "B5"), False, DATE, col=8, span=3, bold=True)
    s.field(6, "Notice dates passed", f'=COUNTIF({rng("L")},"Notice date passed")', False, "0", col=8, span=3, bold=True)
    s.field(7, "Notice days missing", f'=COUNTIF({rng("L")},"Notice days missing")', False, "0", col=8, span=3, bold=True)
    s.field(5, f"Small margin, {SMALL_MARGIN} days or less", f'=COUNTIF({rng("L")},"Not needed, small margin")', False, "0",
            col=12, span=2, bold=True)
    s.field(6, "Services with unknowns", "=" + unknown_count("P"), False, "0", col=12, span=2, bold=True)
    s.field(7, "No end date", f'=COUNTIF({rng("L")},"No end date")', False, "0", col=12, span=2, bold=True)
    s.field(4, "No transition service", f'=COUNTIF({rng("L")},"No transition service")', False, "0", col=12, span=2, bold=True)
    s.field(8, "End passed, exit not closed", f'=SUM({points("$D")})', False, "0", col=12, span=2, bold=True)
    s.field(9, "Ready passed, criteria open", f'=SUM({points("$E")})', False, "0", col=12, span=2, bold=True)
    register_warning(s, 8)
    s.put(9, 1, small_notices("$F"), height=21)
    s.head(XF - 1, ["Service", "Transition end", "Notice days", "Monthly cost", "Surcharge if extended",
                    "Minimum extension, months", "Earliest exit", "Days late", "Months billed", "Extension cost",
                    "Last day to ask", "Extension", "Date set by", "Days of margin", "Exit evidence"], 48)
    for i in range(ROWS):
        r, rr, k = XF + i, F + i, CB + i
        s.body(r, 1, f'=IF({reg("A", rr)}="","",{reg("A", rr)})', False)
        for c, (src, fmt) in enumerate(zip("OPQRS", (DATE, "0", MONEY, "0%", "0")), 2):
            s.body(r, c, f'=IF({reg(src, rr)}="","",{reg(src, rr)})', False, fmt, "right" if c == 4 else "center")
        f = exit_formulas(k, *(f"{c}{r}" for c in "AGBHIKN"), "I", "L")
        s.body(r, 7, f["exit"], False, DATE, "center")
        s.body(r, 8, f["late"], False, "0", "center")
        s.body(r, 9, f["months"], False, "0", "center")
        s.body(r, 10, f["cost"], False, MONEY, "right")
        s.body(r, 11, f["ask"], False, DATE, "center")
        s.body(r, 12, f["status"], False)
        s.body(r, 13, f["setby"], False)
        s.body(r, 14, f["margin"], False, "0", "center")
        need, met = f"N({reg('K', rr)})", f"N({reg('L', rr)})"
        s.body(r, 15, f'=IF(A{r}="","",IF({CALCS}!D{POINTS + i}=1,"End passed, confirm exit",'
                      f'IF({CALCS}!E{POINTS + i}=1,"Ready passed, confirm date",IF({need}=0,"No criteria written",'
                      f'IF({met}<{need},"Open criteria: "&({need}-{met}),'
                      f'IF({reg("N", rr)}<>"Yes","Seller\'s copy remains","Closed"))))))', False)
        s.ws.row_dimensions[r].height = 18
    s.mark(f"G{XF}:L{XE}", f'N($H{XF})>0')
    s.mark(f"G{XF}:L{XE}", f'OR($G{XF}="No date",$G{XF}="Check",$L{XF}="No end date")')
    s.mark(f"L{XF}:L{XE}", f'$L{XF}="Not needed, small margin"', tight=True)
    s.mark(rng("N"), f'AND(ISNUMBER($N{XF}),N($N{XF})<0)')
    s.mark(rng("N"), f'AND(ISNUMBER($N{XF}),N($N{XF})<={SMALL_MARGIN})', tight=True)
    s.mark(rng("O"), f'$O{XF}="Closed"', good=True)
    s.mark(rng("O"), f'OR($O{XF}="End passed, confirm exit",$O{XF}="Ready passed, confirm date")')
    s.mark("N8:N9", "N8>0")
    s.mark("B5", "$B$5>0")
    s.mark("F5:F6", "F5>0")
    s.mark("F7", 'F7="Missing"')
    s.mark("K6:K7", "K6>0")
    s.mark("N6:N7", "N6>0")
    s.mark("N5", "N5>0", tight=True)
    s.freeze(f"B{XF}", XE)


def what_if(book):
    s = Sheet(book, WHATIF, "What if one service slips?",
              "Pick the service, the days it slips and what it would cost to keep the date.",
              [20, 13, 17, 12, 14, 10, 10, 17, 14, 24, 18, 10])
    rng = lambda col: f"{col}{WF}:{col}{WE}"
    plan = lambda col: f"'{EXIT}'!{col}{XF}:{col}{XE}"
    s.field(5, "Service that slips", "Identity", True, span=2)
    s.field(6, "Days later than its ready date", 21, True, "0", span=2)
    s.field(7, "Cost of keeping the date", 9000, True, MONEY, span=2)
    s.field(8, "New ready date", f'=IF(COUNTIF({CALCS}!$B${CB}:$B${CB + ROWS - 1},C5)=0,"Not in register",IF(NOT(AND(ISNUMBER(C6),N(C6)>=0)),"Days missing",'
                                 f"IF(INDEX({CALCS}!$D${CB}:$D${CB + ROWS - 1},MATCH(C5,{CALCS}!$B${CB}:$B${CB + ROWS - 1},0))>={NO_DATE},"
                                 f"\"No date\",INDEX({CALCS}!$D${CB}:$D${CB + ROWS - 1},MATCH(C5,{CALCS}!$B${CB}:$B${CB + ROWS - 1},0)))))",
            False, DATE, span=2)
    s.field(9, "No exit date or end date", f'=COUNTIF({rng("C")},"No date")+COUNTIF({rng("C")},"Check")+COUNTIF({rng("J")},"No end date")',
            False, "0", span=2)
    s.put(4, 1, verdict("H5", "K9", rng("E"), lambda words: f'IF(ISNUMBER(C8),{words},"SLIP NOT APPLIED: "&C8)'),
          size=13, bold=True, height=24)
    out = partial_cost(rng("C"), rng("J"), rng("H"))
    s.field(5, "Services late after the slip", f'=COUNTIF({rng("F")},">0")', False, "0", col=5, span=3, bold=True)
    s.field(6, f'=IF({out}=0,"Extension cost after the slip","Extension cost, known part only")', f'=SUM({rng("H")})', False, MONEY, col=5, span=3, bold=True)
    s.field(7, f'=IF({out}=0,"Added by the slip","Added by the slip, known part")', f"=H6-'{EXIT}'!B6", False, MONEY, col=5, span=3, bold=True)
    s.field(8, "First notice date", first_notice("O", "H5"), False, DATE, col=5, span=3, bold=True)
    s.field(9, "Days left to give notice", f'=IF(AND(ISNUMBER(H8),ISNUMBER({AS_OF})),H8-{AS_OF},"")', False, "0", col=5, span=3, bold=True)
    s.field(5, "Next open notice date", next_notice("O", "H5"), False, DATE, col=9, span=2, bold=True)
    s.field(6, "Notice dates passed", f'=COUNTIF({rng("J")},"Notice date passed")', False, "0", col=9, span=2, bold=True)
    s.field(7, "Notice days missing", f'=COUNTIF({rng("J")},"Notice days missing")', False, "0", col=9, span=2, bold=True)
    s.field(8, f"Small margin, {SMALL_MARGIN} days or less", f'=COUNTIF({rng("J")},"Not needed, small margin")', False, "0",
            col=9, span=2, bold=True)
    s.field(9, "Services with unknowns", "=" + unknown_count("Q"), False, "0", col=9, span=2, bold=True)
    s.field(4, "No transition service", f'=COUNTIF({rng("J")},"No transition service")', False, "0", col=9, span=2, bold=True)
    s.field(10, "End passed, exit not closed", f'=SUM({points("$D")})', False, "0", col=9, span=2, bold=True)
    s.field(10, "Ready passed, criteria open", f'=SUM({points("$E")})', False, "0", col=5, span=3, bold=True)
    s.put(11, 1, f'=IFERROR(IF({PROBLEM}<>"","Cannot compare: see the headline",IF(C8="Days missing","Enter the days the service slips",IF(OR(NOT(ISNUMBER(C8)),' + out + '>0),'
                 '"Cannot compare: a cost, an exit date, an end date or the service is missing",'
                 'IF(NOT(AND(ISNUMBER(C7),N(C7)>=0)),"Enter the cost of keeping the date to compare",'
                 'IF(C7<H7,"Keeping the date costs less",IF(C7>H7,"Extending costs less","Both cost the same"))'
                 '&IF(K6>0,"; a notice date has passed, so confirm the seller will still extend",'
                 f'IF(OR(K7>0,COUNTIF({rng("J")},"As-of date missing")>0),'
                 '"; a notice date is unknown, so confirm the seller will still extend","")))))),"Cannot compare: an error value")',
          size=14, bold=True, height=26)
    s.put(14, 1, small_notices("$G"), height=20)
    s.put(12, 1, '=IF(OR(LEFT(A11,6)="Cannot",LEFT(A11,5)="Enter",C7=H7),"",'
                 '"Difference between the two, in your currency:")', height=19)
    s.put(12, 5, '=IF(A12="","",ABS(H7-C7))', bold=True, fmt=MONEY)
    register_warning(s, 13)
    s.head(WF - 1, ["Service", "Exit in plan", "Exit after slip", "Days of margin", "Transition end", "Days late",
                    "Months billed", "Extension cost", "Last day to ask", "Extension", "Date set by", "Days moved"], 33)
    for i in range(ROWS):
        r, x, k = WF + i, XF + i, CB + i
        t = f"'{EXIT}'!"
        s.body(r, 1, f'=IF({t}A{x}="","",{t}A{x})', False)
        f = exit_formulas(k, *(f"{c}{r}" for c in "ACEFGID"), "J", "M")
        s.body(r, 2, f"={t}G{x}", False, DATE, "center")
        s.body(r, 3, f["exit"], False, DATE, "center")
        s.body(r, 4, f["margin"], False, "0", "center")
        s.body(r, 12, f'=IF(AND(ISNUMBER(B{r}),ISNUMBER(C{r})),C{r}-B{r},"")', False, "0", "center")
        s.body(r, 5, f'={t}B{x}', False, DATE, "center")
        s.body(r, 6, f["late"], False, "0", "center")
        s.body(r, 7, f["months"], False, "0", "center")
        s.body(r, 8, f["cost"], False, MONEY, "right")
        s.body(r, 9, f["ask"], False, DATE, "center")
        s.body(r, 10, f["status"], False)
        s.body(r, 11, f["setby"], False)
        s.ws.row_dimensions[r].height = 18
    for r in range(4, 11):
        s.ws.row_dimensions[r].height = 24 if r == 4 else 21
    s.choices("C5", f"='{REG}'!$A${F}:$A${E}")
    s.limit("C6", "whole", 0, 9999, "Enter whole days, 0 or more.")
    s.limit("C7", "decimal", 0, 10 ** 12, "Enter an amount, 0 or more.")
    s.mark(f"C{WF}:J{WE}", f"N($F{WF})>0")
    s.mark(f"C{WF}:J{WE}", f'OR($C{WF}="No date",$C{WF}="Check",$J{WF}="No end date")')
    s.mark(f"J{WF}:J{WE}", f'$J{WF}="Not needed, small margin"', tight=True)
    s.mark(f"D{WF}:D{WE}", f'AND(ISNUMBER($D{WF}),N($D{WF})<={SMALL_MARGIN})', tight=True)
    s.mark("H5", "$H$5>0")
    s.mark("C8", 'AND(C8<>"",ISTEXT(C8))')
    s.mark("C9", "C9>0")
    s.mark("K6:K7", "K6>0")
    s.mark("K8", "K8>0", tight=True)
    s.mark("K9:K10", "K9>0")
    s.mark("H9", "N($H$9)<0")
    s.mark("H10", "H10>0")
    s.freeze(None, WE)


def day_one(book):
    rows = [
        ("Sign-in", "Identity", "Seller", "Yes", date(2027, 3, 18)),
        ("Mail", "Mail", "Seller", "Yes", date(2027, 3, 18)),
        ("Network", "Office network", "Own service", None, None),
        ("Finance", "ERP", "Seller", "Yes", date(2027, 3, 19)),
        ("Payroll", "Payroll", "Seller", "No", date(2027, 3, 17)),
        ("Phones", "Phones", "Seller", "Yes", date(2027, 3, 16)),
    ]
    first, last = 11, 22
    s = Sheet(book, "Day 1 readiness", "Day 1 readiness",
              "Only the services the new company cannot work without. One blocking item means Not ready; there is no score.",
              [20, 20, 16, 17, 16, 16, 15, 14, 40])
    s.field(5, "Day 1", f'=IF(ISNUMBER({DAY1}),{DAY1},"Missing")', False, DATE, bold=True)
    s.field(6, "Answer", "=" + table_answer(table_problem(first - 1, "ABCDG", "H"),
                                                f'IF(COUNTIF(H{first}:H{last},"?*")=0,"Nothing listed",IF(COUNTIF(H{first}:H{last},"Not ready")>0,"Not ready","Ready"))'),
            False, bold=True)
    s.field(7, "Blocking items", f'=COUNTIF(H{first}:H{last},"Not ready")', False, "0", bold=True)
    register_warning(s, 8)
    s.head(first - 1, ["What must work", "Service in the register", "Who runs it on Day 1", "Agreement signed (seller)",
                       "Own exit date", "Transition end", "Tested by users on", "Answer", "Blocking item"], 33)
    q = lambda c: own(c, first - 1)
    pos = f"MATCH({q('B')},{NAMES},0)"
    for i, r in enumerate(range(first, last + 1)):
        v = rows[i] if i < len(rows) else [None] * 5
        for c, x in zip((1, 2, 3, 4, 7), v):
            s.body(r, c, x, True, DATE if c == 7 else None, "left" if c < 3 else "center")
        ends = f"INDEX('{EXIT}'!$B${XF}:$B${XE},{pos})"
        s.body(r, 5, f"=IF({q('B')}=\"\",\"\",IFERROR(INDEX('{EXIT}'!$G${XF}:$G${XE},{pos}),\"Not found\"))", False, DATE, "center")
        s.body(r, 6, f'=IF({q("B")}="","",IFERROR(IF({ends}="","Missing",{ends}),"Not found"))', False, DATE, "center")
        tested = f'IF(NOT(ISNUMBER({q("G")})),"Not tested by users",IF({q("G")}>{AS_OF},"Test is still planned",""))'
        s.body(r, 9, f'=IF({q("A")}="",IF({q("B")}&{q("C")}&{q("D")}&{q("G")}<>"","What must work is not named",""),'
                     f'IF(NOT(ISNUMBER($B$5)),"Day 1 date missing",IF(OR({q("B")}="",E{r}="Not found"),"Not in the service register",'
                     f'IF({q("C")}="Own service",IF(NOT(ISNUMBER(E{r})),"No exit date for the own service",'
                     f'IF(E{r}>$B$5,"Own service is validated after Day 1",{tested})),'
                     f'IF({q("C")}="Seller",IF({q("D")}<>"Yes","Transition agreement not signed",'
                     f'IF(NOT(ISNUMBER(F{r})),"No transition end date",IF(F{r}<$B$5,"Transition ends before Day 1",{tested}))),'
                     f'"Decide who runs it")))))', False)
        s.body(r, 8, f'=IF(I{r}<>"","Not ready",IF({q("A")}="","","Ready"))', False, align="center")
        s.ws.row_dimensions[r].height = 20
    s.choices(f"B{first}:B{last}", f"='{REG}'!$A${F}:$A${E}")
    s.choices(f"C{first}:C{last}", "Own service,Seller")
    s.choices(f"D{first}:D{last}", "Yes,No")
    s.dates(f"G{first}:G{last}")
    s.mark(f"H{first}:I{last}", f'$H{first}="Not ready"')
    s.mark(f"H{first}:H{last}", f'$H{first}="Ready"', good=True)
    s.mark("B6:B7", 'AND($B$6<>"Ready",$B$6<>"Nothing listed")')
    s.freeze(f"B{first}", last)


def listing(book, title, purpose, widths, heads, rows, dates, blank, status_formula, bad, good=None, center=()):
    """A tracking sheet: inputs, then one calculated status column on the right."""
    first, last = 7, 6 + blank
    s = Sheet(book, title, title, purpose, widths)
    col = len(heads)
    s.put(4, 1,  "=" + table_answer(
            table_problem(first - 1, [L(c) for c in range(1, col)], L(col)),
            f'"Rows that need action: "&SUMPRODUCT({bad.format(a=f"{L(col)}{first}:{L(col)}{last}")})')
          if bad else None, bold=True, height=20)
    s.head(first - 1, heads, 48 if "Supplier consent needed" in heads else 33)
    for i in range(blank):
        r, v = first + i, rows[i] if i < len(rows) else []
        n = col - 1 if status_formula else col
        for c in range(1, n + 1):
            x = v[c - 1] if c <= len(v) else None
            s.body(r, c, x, True, DATE if c in dates else None,
                   "center" if c in dates or c in center else "left", wrap=c not in dates)
        if status_formula:
            s.body(r, col, re.sub(r"\[([A-Z])\]", lambda m: own(m[1], first - 1), status_formula), False)
        s.ws.row_dimensions[r].height = 33 if v else 18
    for c in dates:
        s.dates(f"{L(c)}{first}:{L(c)}{last}")
    if bad:
        s.mark(f"{L(col)}{first}:{L(col)}{last}", bad.format(a=f"${L(col)}{first}") + ">0")
    if good:
        s.mark(f"{L(col)}{first}:{L(col)}{last}", f'${L(col)}{first}="{good}"', good=True)
    s.freeze(f"B{first}", last)
    return s, first, last


def contracts(book):
    d = date
    s, a, z = listing(
        book, "Contracts and licences",
        "Inventory contracts as carefully as systems. A licence does not move to the new company by itself.",
        [32, 19, 15, 12, 14, 14, 23, 14, 34, 22],
        ["Contract or licence", "Service", "Action", "Supplier consent needed", "Consent received on", "Needed by",
         "Owner", "Done on", "Note", "Status"],
        [("Directory and sign-in licences", "Identity", "New contract", "No", None, d(2027, 5, 14), "IT manager", None, "Order for the new company's user count"),
         ("ERP user licences", "ERP", "Transfer", "Yes", None, d(2027, 4, 9), "Finance systems lead", None, "Ask whether the supplier charges for the transfer"),
         ("ERP support", "ERP", "New contract", "No", None, d(2027, 5, 28), "Finance systems lead", None, "Must start before validation"),
         ("Office internet line", "Office network", "New contract", "No", None, d(2027, 3, 12), "Network engineer", d(2027, 3, 10), "Line is live"),
         ("Payroll provider", "Payroll", "New contract", "No", None, d(2027, 3, 19), "HR manager", None, "Waiting for the signature"),
         ("Telephone number range", "Phones", "Transfer", "Yes", d(2027, 3, 15), d(2027, 4, 23), "Office manager", None, "Consent letter filed"),
         ("Reporting tool licence", "Reporting archive", "End", "No", None, d(2027, 5, 24), "Applications lead", None, "Check the renewal date before you let it run")],
        (5, 6, 8), 20,
        f'=IF([A]="",IF(COUNTA([B]:[I])>0,"Name missing",""),IF(ISNUMBER([H]),"Done",'
        f'IF(ISNA(MATCH([B],{NAMES},0)),"Service not in register",'
        f'IF(NOT(ISNUMBER([F])),"No date",IF(NOT(ISNUMBER({AS_OF})),"As-of date missing",'
        f'IF([F]<{AS_OF},"Overdue",IF(AND([D]<>"Yes",[D]<>"No"),"Consent not checked",IF(AND([D]="Yes",NOT(ISNUMBER([E]))),"Consent outstanding",'
        f'IF([F]<={AS_OF}+30,"Due within 30 days","On plan")))))))))',
        '({a}<>"")*({a}<>"Done")*({a}<>"On plan")*({a}<>"Due within 30 days")', "Done", center=(3, 4))
    s.choices(f"B{a}:B{z}", f"='{REG}'!$A${F}:$A${E}")
    s.choices(f"C{a}:C{z}", "Transfer,New contract,End")
    s.choices(f"D{a}:D{z}", "Yes,No")


def access(book):
    d = date
    s, a, z = listing(
        book, "Access", "Access across the two companies is given by name, approved, and always has an end date.",
        [29, 15, 38, 37, 23, 13, 13, 13, 24],
        ["Who (use names in your copy)", "Works for", "Needs access to", "Why", "Approved by", "Start", "End date",
         "Removed on", "Status"],
        [("New company IT manager", "New company", "Seller: service desk queue, read only", "Follow open tickets of moving users", "Infrastructure lead", d(2027, 3, 1), d(2027, 6, 30), None),
         ("Migration engineer 1", "Supplier", "Seller: file shares in scope, read only", "First copy of the file service", "Infrastructure lead", d(2027, 2, 15), d(2027, 3, 15), None),
         ("Migration engineer 2", "Supplier", "New company: server administration", "Build the new servers", "IT manager", d(2027, 2, 15), d(2027, 7, 30), None),
         ("Seller ERP analyst", "Seller", "New company: ERP test system", "Compare test results", "Finance systems lead", d(2027, 5, 3), d(2027, 6, 30), None),
         ("Seller network engineer", "Seller", "New company: network equipment", "Hand over the office network", "Network engineer", d(2027, 3, 8), None, None),
         ("Seller auditor", "Seller", "Seller: moved user list, read only", "Check who moved", "Infrastructure lead", d(2027, 2, 1), d(2027, 2, 26), d(2027, 2, 26))],
        (6, 7, 8), 20,
        f'=IF([A]="",IF(COUNTA([B]:[H])>0,"Name missing",""),IF(ISNUMBER([H]),"Removed",'
        f'IF(NOT(ISNUMBER([G])),"No end date",IF(NOT(ISNUMBER({AS_OF})),"As-of date missing",'
        f'IF([G]<{AS_OF},"Past end date, remove",IF([E]="","Not approved",IF(NOT(ISNUMBER([F])),"No start date",IF([F]>{AS_OF},"Not started","Active"))))))))',
        '({a}<>"")*({a}<>"Removed")*({a}<>"Active")*({a}<>"Not started")', "Removed", center=(2,))
    s.choices(f"B{a}:B{z}", "Seller,New company,Supplier")


def decisions(book):
    d = date
    s, a, z = listing(
        book, "Decision log", "One line per decision, written on the day. Scope changes go here too.",
        [6, 13, 44, 44, 46, 23, 14],
        ["No", "Date", "Decision", "Alternative considered", "Reason", "Decided by", "Status"],
        [(1, d(2027, 2, 8), "Rebuild identity instead of copying it", "Copy the seller's directory", "A copy brings the seller's accounts and history with it", "Both IT leads", "Agreed"),
         (2, d(2027, 2, 15), "Later end date for mail: one month after the other services", "Same end date for every service", "Mail depends on identity and has the most users", "Both IT leads", "Agreed"),
         (3, d(2027, 3, 1), "Retire the reporting archive after a read-only export", "Copy the reporting system", "Nobody on the new side needs live reports", "Finance systems lead", "Agreed"),
         (4, d(2027, 3, 22), "Pay 9,000 for extra help to keep the identity date", "Accept the slip and extend three paid services for 22,500", "Costs 13,500 less and removes the need for an extension; see What-if slip", "Steering group", "Proposed")],
        (2,), 20, None, None, center=(1, 7))
    s.choices(f"G{a}:G{z}", "Proposed,Agreed,Rejected,Replaced")


def clean(path):
    """Excel stamps the user name and the local folder into the file. Take them out."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>IT separation workbook</dc:title><dc:creator>{AUTHOR}</dc:creator>"
            f"<cp:lastModifiedBy>{AUTHOR}</cp:lastModifiedBy>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>')
    with zipfile.ZipFile(path) as z:
        parts = [(i.filename, z.read(i)) for i in z.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts:
            if name == "docProps/core.xml":
                data = core.encode()
            elif name == "docProps/app.xml":
                data = re.sub(rb"<(Company|Manager)>.*?</\1>|<(Company|Manager)/>", b"", data)
                # Sheet and print-area labels in the language of the Windows that built the file.
                data = re.sub(rb"<(HeadingPairs|TitlesOfParts)>.*?</\1>", b"", data, flags=re.S)
            elif name == "xl/workbook.xml":
                data = re.sub(rb"<mc:AlternateContent.*?</mc:AlternateContent>", b"", data, flags=re.S)
                data = re.sub(rb"<xr:revisionPtr[^>]*/>", b"", data)
            z.writestr(name, data)


def excel(**args):
    command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
               str(Path(__file__).with_name("recalculate.ps1"))]
    for k, v in args.items():
        command += [f"-{k}", str(v)]
    subprocess.run(command, check=True, timeout=600)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=KIT / "it-separation-workbook.xlsx")
    ap.add_argument("--pdf", type=Path)
    a = ap.parse_args()
    with open(KIT / "example-service-register.csv", newline="", encoding="utf-8") as f:
        services = list(csv.DictReader(f))
    book = Workbook()
    book.remove(book.active)
    read_me(book)
    register(book, services)
    transition(book)
    what_if(book)
    day_one(book)
    contracts(book)
    access(book)
    decisions(book)
    calculation(book)
    with tempfile.TemporaryDirectory() as tmp:
        raw, done = Path(tmp) / "raw.xlsx", Path(tmp) / "done.xlsx"
        book.save(raw)
        excel(InputFile=raw, SaveAs=done)
        clean(done)
        a.out.write_bytes(done.read_bytes())
        if a.pdf:
            a.pdf.mkdir(parents=True, exist_ok=True)
            # Pictures for an English page: write the comma out, whatever the Windows locale is.
            for ws in book:
                for row in ws.iter_rows():
                    for cell in row:
                        if cell.number_format == MONEY:
                            cell.number_format = '[>=1000]#","##0;0'
            book.save(raw)
            excel(InputFile=raw, PdfFolder=a.pdf.resolve())
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
