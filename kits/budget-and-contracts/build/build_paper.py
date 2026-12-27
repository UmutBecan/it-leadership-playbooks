"""Build the filled decision paper from the same example data. Needs python-docx.

Every amount and date is calculated with tools/contract_decision.py, not typed."""
import re
import sys
import zipfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

import example_data as d

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT / "tools"))
import contract_decision as cd  # noqa: E402

NAVY = RGBColor(0x1F, 0x3A, 0x5F)
WIDTH = 17.4
SLACK = 15  # days kept free between signature and the last day to give notice


def shade(cell, colour):
    e = OxmlElement("w:shd")
    for k, v in (("val", "clear"), ("color", "auto"), ("fill", colour)):
        e.set(qn("w:" + k), v)
    cell._tc.get_or_add_tcPr().append(e)


def write(cell, text, bold=False, right=False, colour=None):
    par = cell.paragraphs[0]
    par.paragraph_format.space_after = Pt(0)
    if right:
        par.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = par.add_run(text)
    run.bold = bold
    run.font.size = Pt(9)
    if colour:
        run.font.color.rgb = colour


def table(doc, rows, widths, head=True, right=(), strong=()):
    t = doc.add_table(rows=len(rows), cols=len(widths))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for i, row in enumerate(rows):
        t.rows[i]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for j, text in enumerate(row):
            c = t.cell(i, j)
            c.width = Cm(widths[j])
            top = head and i == 0
            write(c, text, bold=top or i in strong or (not head and j == 0), right=j in right,
                  colour=RGBColor(255, 255, 255) if top else None)
            if top:
                shade(c, "1F3A5F")
            elif i in strong:
                shade(c, "E3ECF9")
            elif not head and j == 0:
                shade(c, "F3F4F6")
    if head:
        t.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    gap = doc.add_paragraph()
    gap.paragraph_format.space_after = Pt(0)
    gap.paragraph_format.line_spacing = Pt(6)


def heading(doc, text):
    h = doc.add_heading(text, 2)
    h.paragraph_format.space_before, h.paragraph_format.space_after = Pt(5), Pt(2)
    run = h.runs[0]
    run.font.size, run.font.color.rgb, run.font.name = Pt(12), NAVY, "Calibri"


def para(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    for i, part in enumerate(text.split("**")):
        p.add_run(part).bold = i % 2 == 1


def build(target, stamp):
    c = next(x for x in cd.read_contracts(KIT / "example-contracts.csv") if x["service"] == d.OPTIONS["contract"])
    notice, start, _ = cd.dates(c, d.AS_OF)
    r = cd.compare(c)
    o, money = r["options"], cd.money
    stay, small, move = o[cd.STAY], o[cd.SMALL], o[cd.MOVE]
    s_in, years = c["smaller"], c["years"]
    decide = d.DECISIONS[0][1]
    left = (notice - decide).days
    offers, approvals, preparation = next(x for x in d.CONTRACTS if x[0] == c["service"])[8:11]
    offers_in = decide + timedelta(days=offers)
    approved = offers_in + timedelta(days=approvals)
    # Clean-up runs beside the talks and approvals; signature ends well before the last notice day.
    clean = decide + timedelta(days=31)
    cleaned = clean + timedelta(days=preparation)
    signed = notice - timedelta(days=SLACK)
    checkpoint = approved
    assert cleaned < approved < signed, "the example plan has no slack"
    # What would change the advice
    factor = sum(cd.yearly(Decimal(1), s_in["increase"], years, True))
    units = (1 - (move["total"] - s_in["one_off"]) / (c["annual"] * factor)) * 100
    no_cap = sum(cd.yearly(c["annual"] * (1 - s_in["units"] / 100), c["change_pct"], years, True)) + s_in["one_off"]
    parallel = r["break_even"][cd.SMALL]

    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(1.8)
    s.top_margin, s.bottom_margin = Cm(1.4), Cm(1.4)
    s.footer_distance = Cm(0.7)
    base = doc.styles["Normal"]
    base.font.name, base.font.size = "Calibri", Pt(10)
    run = s.footer.paragraphs[0].add_run("Example, invented. No organization, supplier or contract is described.")
    run.font.size = Pt(8)

    h = doc.add_paragraph()
    h.paragraph_format.space_after = Pt(0)
    x = h.add_run("Decision paper: renewal of the hosting contract")
    x.bold, x.font.size, x.font.color.rgb = True, Pt(17), NAVY
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(5)
    x = p.add_run("Filled example. All roles, dates and amounts are invented. Amounts in EUR, without tax.")
    x.bold, x.font.color.rgb = True, RGBColor(0x7A, 0x1F, 0x00)

    table(doc, [
        ("Decision requested", f"Approve option C: renew for {years} years with {s_in['units']}% fewer units and a written cap of {s_in['increase']}% a year. Open the talks now."),
        ("Decide by", f"{decide}. The last day to give notice is {notice}; the contract ends on {c['end']}."),
        ("Decision maker", "Managing director. Prepared by the IT manager with finance and purchasing."),
        ("Date of this paper", f"{d.AS_OF}"),
    ], [3.6, WIDTH - 3.6], head=False)

    heading(doc, "1. Why now, and the cost of not deciding")
    para(doc, f"Offers, internal approvals and preparation need {c['work_days']} days before notice can be given safely, so the work had to start by {start}. "
         f"On {decide}, {left} days are left. That count puts the steps one after another. The plan in section 6 runs the clean-up beside the talks and approvals instead, "
         f"which recovers the missing {c['work_days'] - left} days and keeps {SLACK} days free before the notice date.")
    para(doc, f"**If nobody decides,** the contract renews by itself at {money(stay['years'][0])} for the first year and rises {c['change_pct']}% a year. "
         f"Over {years} years that is {money(stay['total'] - small['total'])} more than option C.")

    heading(doc, "2. Options")
    table(doc, [
        ("Option", f"Cost over {years} years", "Result", "Reason"),
        ("A. Do nothing", money(stay["total"]), "Rejected", "Highest cost. No price cap. Unused units stay on the bill."),
        ("B. Extend one year unchanged, to gain time", f"{money(stay['years'][0])} for year 1 only", "Rejected", "Same increase, no cap, and the same decision again in a year. Kept only as a fallback if the talks fail near the notice date."),
        ("C. Renew smaller", money(small["total"]), "Recommended", "Lowest cost over the term, no move. Needs the clean-up finished before the new term starts."),
        ("D. Change provider", money(move["total"]), "Rejected", "Cheapest per year, but the move and the parallel months cost more than the lower price returns in this term. The indicative quote is used in the talks."),
    ], [4.2, 3.0, 2.4, WIDTH - 9.6], right=(1,), strong=(3,))

    heading(doc, "3. Whole-term cost")
    table(doc, [("", *[f"Year {n + 1}" for n in range(years)], "One-off", "Parallel running", "Total")] + [
        (label, *[money(y) for y in v["years"]], money(v["one_off"]), money(v["parallel"]), money(v["total"]))
        for label, v in (("A. Do nothing", stay), ("C. Renew smaller", small), ("D. Change provider", move))],
        [4.2] + [(WIDTH - 4.2) / (years + 3)] * (years + 3), right=range(1, years + 4), strong=(2,))
    para(doc, f"**Basis of the figures.** Quote: {money(c['move']['annual'])} for option D, indicative and not binding. Contract: today's {money(c['annual'])} and the {c['change_pct']}% increase. "
         f"Assumptions until a written offer confirms them: {s_in['units']}% fewer units, {s_in['increase']}% cap for C and D, and all one-off costs.")
    para(doc, f"**Against today.** Year 1 of option C is {money(small['years'][0])}, which is {money(c['annual'] - small['years'][0])} below the {money(c['annual'])} paid now. Year 1 of option A is {money(stay['years'][0] - c['annual'])} above it.")
    para(doc, f"The one-off cost is shown separately from the years: for option C it is paid in {cleaned.year}, before the new term. Option D assumes {c['move']['months']} months in which both providers are paid, with {money(r['month'])} a month going to the current one. "
         f"Against staying, option D is cheaper from year {r['cheaper_from'][cd.STAY]}. Against option C, it is not cheaper within the term.")
    para(doc, f"**What would change this advice.** Option D becomes cheaper than option C if parallel running is shorter than {parallel:.2f} months, "
         f"or if fewer than {units:.1f}% of the units can really be removed. Without the {s_in['increase']}% cap, option C costs {money(no_cap)}: "
         f"still the lowest, but only {money(move['total'] - no_cap)} below option D.")

    heading(doc, "4. Exit and data return")
    para(doc, "To be written into the contract before signature, whichever option is chosen:")
    for text in ("Data returned in a documented, usable format within an agreed number of days, tested once during the term.",
                 "Written confirmation of deletion after the return, backup copies included.",
                 "Help during exit at a price fixed now, and the right to extend month by month at the current price.",
                 "Notice possible by e-mail to a named role, with confirmation of receipt."):
        doc.add_paragraph(text, style="List Bullet").paragraph_format.space_after = Pt(0)

    heading(doc, "5. Risks of the recommended option")
    doc.paragraphs[-1].paragraph_format.page_break_before = True
    table(doc, [
        ("Risk", "Effect", "Action", "Owner"),
        ("Fewer units can be removed than planned", f"Below {units:.1f}%, option D is cheaper", "Confirm the list with each system owner before the offer is signed", "Infrastructure lead"),
        ("The supplier refuses the cap", f"{money(no_cap - small['total'])} more over the term", "Get a binding option D offer that stays valid until the cap is in writing", "Purchasing"),
        ("Approvals take longer than planned", "The notice date passes and option A happens", f"Weekly check. On {checkpoint}, decide whether to give notice as a precaution", "IT manager"),
        ("A removed unit is still needed", "Service interruption", "Switch off first, delete later; keep a backup that has been restored once", "Infrastructure lead"),
    ], [4.6, 4.0, 6.0, WIDTH - 14.6])

    heading(doc, "6. Plan to the notice date")
    table(doc, [
        ("Step", "From", "To", "Result"),
        ("Offers and talks", f"{decide}", f"{offers_in}", "Written offer with the cap, and a valid offer from the alternative"),
        ("Clean-up and data export test", f"{clean}", f"{cleaned}", "Unit list confirmed, data return tested. Runs beside the talks"),
        ("Legal, finance and purchasing", f"{offers_in}", f"{approved}", "Approved text"),
        ("Signature, or decision to give notice", f"{approved}", f"{signed}", "The new contract is signed, or the notice letter is ready to send"),
        ("Free days", f"{signed}", f"{notice}", f"{SLACK} days for a late signature or for sending notice with proof of receipt"),
        ("Last day to give notice", "", f"{notice}", "The supplier must have the notice by this day"),
    ], [5.0, 2.4, 2.4, WIDTH - 9.8])

    heading(doc, "7. Internal approvals")
    table(doc, [
        ("Function", "Confirms", "Status in this example"),
        ("Legal", "Notice, price cap, liability, data return and exit terms", "Not started: asked to begin with the exit terms"),
        ("Finance", f"{cleaned.year}: {money(small['one_off'])} one-off for the clean-up, not in the plan, proposed from the contingency. {c['end'].year + 1}: {money(small['years'][0])} running cost", "Draft figures shared"),
        ("Purchasing", "Comparable offers, supplier check, signature route", "Both suppliers asked. Indicative quote from the alternative received, no binding offer yet"),
    ], [2.6, 8.4, WIDTH - 11.0])

    heading(doc, "8. Recommendation")
    para(doc, f"Approve option C. Give the IT manager and purchasing the mandate to negotiate {s_in['units']}% fewer units and a {s_in['increase']}% cap, "
         f"and to come back before {checkpoint} if either cannot be reached.")
    table(doc, [("Decision", "Role", "Date"), ("Approved  /  Approved with changes  /  Rejected", "Managing director", "")],
          [8.4, 5.0, WIDTH - 13.4])

    props = doc.core_properties
    props.author = props.last_modified_by = "Umut Becan"
    props.title, props.comments = "Decision paper: renewal of the hosting contract (example, invented)", ""
    props.revision = 1
    doc.save(target)
    # Fixed time stamps, so that the same data gives the same file.
    with zipfile.ZipFile(target) as z:
        files = {i.filename: z.read(i) for i in z.infolist()}
    core = files["docProps/core.xml"].decode()
    files["docProps/core.xml"] = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", stamp, core).encode()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, (2026, 12, 27, 9, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
