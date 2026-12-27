"""week_plan.py and the shipped workbook, checked against figures worked out by hand here.

Standard library only: the workbook is read as a zip of XML files.
"""
import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kits" / "support-team-week"
BOOK = KIT / "support-team-week.xlsx"
sys.path.insert(0, str(KIT / "tools"))
import week_plan as w

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
PEOPLE = ("person,contract_hours,leave_hours,meeting_pct,project_hours,next_leave_hours,next_project_hours\n"
          "A,40,0,10,4,0,4\nB,40,0,10,0,0,0\n")
DEMAND = "work_type,kind,number_per_week,minutes_each\nTickets,queue,60,30\nChecks,scheduled,5,60\n"
SKILLS = "task,critical,A,B\nRestore,yes,x,x\n"


def run(folder, *extra):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = w.main([str(folder), *extra])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def run_text(*extra, people=PEOPLE, demand=DEMAND, skills=SKILLS, encoding="utf-8"):
    with tempfile.TemporaryDirectory() as d:
        for name, text in (("people.csv", people), ("demand.csv", demand), ("skills.csv", skills)):
            (Path(d) / name).write_text(text, encoding=encoding)
        return run(d, *extra)


def sample():
    code, out, _ = run(KIT / "sample", "--backlog", "45", "--external-hours", "16", "--json")
    return code, json.loads(out)


class Sample(unittest.TestCase):
    """The worked example: 160 - 40 = 120; 10% leaves 108; 24 project hours leave 84. Work is 99.5."""

    def test_balance_and_backlog(self):
        code, p = sample()
        self.assertEqual((code, p["verdict"]), (2, "DOES NOT FIT"))
        self.assertAlmostEqual(p["hours"]["support"], 84.0)
        self.assertAlmostEqual(p["work"]["hours"], 37.5 + 40 + 12 + 10)
        self.assertAlmostEqual(p["balance"], -15.5)
        self.assertAlmostEqual(p["work"]["average_minutes"], 31.0)
        self.assertAlmostEqual(p["backlog_end"] - 45, 15.5 * 60 / 31)
        self.assertIsNone(p["weeks_to_clear"])
        self.assertAlmostEqual(p["weeks_to_clear_next"], 75 / (20.5 * 60 / 31))

    def test_options(self):
        accept, move, external = sample()[1]["options"]
        self.assertAlmostEqual(accept["balance"], -15.5)
        self.assertAlmostEqual(move["balance"], 8.5)
        self.assertAlmostEqual(external["balance"], 0.5)
        self.assertAlmostEqual(move["next_balance"], 120 - 24 - 99.5)
        # Moving project work adds no hours: both end with 45 tickets less 5 spare hours of work.
        for o in (accept, move):
            self.assertAlmostEqual(o["next_waiting"], 45 - 5 * 60 / 31)
        self.assertAlmostEqual(external["next_waiting"], 45 - 21 * 60 / 31)

    def test_sensitivity(self):
        s = sample()[1]["sensitivity"]
        self.assertEqual([round(x["effect"], 6) for x in s], [8.0, 7.5, 4.8, 2.4, 2.4, 2.0])
        self.assertTrue(s[0]["assumption"].startswith("User requests"))
        self.assertAlmostEqual(s[0]["to_zero_pct"], -38.75)
        self.assertFalse(any(x["changes_answer"] for x in s))

    def test_coverage(self):
        c = {x["task"]: x for x in sample()[1]["coverage"]}
        self.assertEqual(c["Restore files from backup"]["status"], "Nobody here")
        self.assertEqual(c["Restore files from backup"]["away"], ["Technician D"])
        self.assertEqual(c["Change call routing on the phone system"]["only_person"], "Technician B")
        self.assertEqual(c["Block a lost or stolen laptop"]["status"], "Covered")
        self.assertFalse(c["Set up a meeting room"]["critical"])

    def test_readme_shows_the_real_output(self):
        readme = (KIT / "README.md").read_text(encoding="utf-8")
        _, out, _ = run(KIT / "sample", "--backlog", "45", "--external-hours", "16")
        self.assertIn(out.strip(), readme)

    def test_markdown(self):
        out = run(KIT / "sample", "--backlog", "45", "--external-hours", "16", "--markdown")[1]
        self.assertIn("| Accept the backlog and tell users | -15.5 | 75 | +20.5 | 35 |", out)


class Rules(unittest.TestCase):
    # 80 - 8 meetings - 4 project = 68 h; work is 30 + 5 = 35 h.
    def test_fits(self):
        code, out, _ = run_text()
        self.assertEqual(code, 0)
        self.assertIn("RESULT: FITS, 33.0 h spare", out)
        self.assertIn("None: two or more people here", out)

    def test_exactly_full_week_fits_but_is_tight(self):
        code, out, _ = run_text(demand=DEMAND.replace("60,30", "126,30"))
        self.assertEqual(code, 1)
        self.assertIn("RESULT: TIGHT, 0.0 h spare", out)

    def test_one_person_makes_a_fitting_week_exit_1(self):
        self.assertEqual(run_text(skills="task,critical,A,B\nRestore,yes,x,\n")[0], 1)
        self.assertEqual(run_text(skills="task,critical,A,B\nRestore,no,x,\n")[0], 0)

    def test_part_leave(self):
        people = PEOPLE.replace("A,40,0,", "A,40,8,").replace("B,40,0,", "B,40,8,")
        self.assertIn("compare the days", run_text(people=people)[1])
        self.assertIn("only A (part of the week) is here",
                      run_text(people=people, skills="task,critical,A,B\nRestore,yes,x,\n")[1])
        self.assertIn("nobody is trained", run_text(skills="task,critical,A,B\nRestore,yes,,\n")[1])

    def test_scheduled_work_that_does_not_fit_is_reported(self):
        code, out, _ = run_text("--json", demand=DEMAND.replace("5,60", "5,900"))  # 75 h scheduled, 68 h here
        first = json.loads(out)["options"][0]
        self.assertEqual(code, 2)
        self.assertAlmostEqual(first["scheduled_not_covered"], 14.0)  # 7 h in each of two weeks
        self.assertAlmostEqual(first["waiting"], 60.0)  # no ticket is handled

    def test_backlog_never_goes_below_zero(self):
        self.assertEqual(json.loads(run_text("--backlog", "3", "--json")[1])["backlog_end"], 0.0)

    def test_external_hours_default_to_the_gap(self):
        out = json.loads(run_text("--json", demand=DEMAND.replace("60,30", "140,30"))[1])
        self.assertAlmostEqual(out["gap"], 7.0)
        self.assertAlmostEqual(out["options"][2]["balance"], 0.0)

    def test_project_work_that_cannot_close_the_gap(self):
        out = run_text(demand=DEMAND.replace("60,30", "140,30"))[1]
        self.assertIn("not enough: 3.0 hours are still missing", out)

    def test_overbooked_person_is_a_warning(self):
        out = run_text(people=PEOPLE.replace("10,4,0,4", "10,39,0,4"))[1]
        self.assertIn("A: project hours this week are more than the hours available", out)

    def test_semicolon_file_with_decimal_comma(self):
        people = PEOPLE.replace(",", ";").replace("A;40", "A;37,5")
        out = json.loads(run_text("--json", people=people, demand=DEMAND.replace(",", ";"),
                                  skills=SKILLS.replace(",", ";"), encoding="utf-8-sig")[1])
        self.assertAlmostEqual(out["hours"]["contract"], 77.5)

    def test_team_results_hold_no_figures_per_person(self):
        text = json.dumps(sample()[1])
        self.assertNotIn('"person":', text)
        self.assertNotIn("Technician A", text)


class BadInput(unittest.TestCase):
    def refused(self, needle, *extra, **files):
        code, _, err = run_text(*extra, **files)
        self.assertEqual(code, 3, err)
        self.assertIn(needle, err)

    def test_messages(self):
        self.refused("missing column", people=PEOPLE.replace("leave_hours", "holiday", 1))
        self.refused("not a number", people=PEOPLE.replace("A,40", "A,forty"))
        self.refused("leave_hours is more than", people=PEOPLE.replace("A,40,0", "A,40,41"))
        self.refused("listed twice", people=PEOPLE.replace("B,40", "a,40"))
        self.refused("0 to 100", people=PEOPLE.replace("A,40,0,10", "A,40,0,110"))
        self.refused("must be 0 or more", demand=DEMAND.replace("60,30", "-1,30"))
        self.refused("queue or scheduled", demand=DEMAND.replace("queue", "phone"))
        self.refused("at least one queue row", demand=DEMAND.replace("60,30", "0,30"))
        self.refused("not in people.csv: C", skills="task,critical,A,C\nRestore,yes,x,x\n")
        self.refused("write x", skills="task,critical,A,B\nRestore,yes,good,x\n")
        self.refused("more values than columns", skills="task,critical,A,B\nRestore,yes,x,x,x\n")
        self.refused("not UTF-8", people=PEOPLE.replace("A,", "\u00c7,"), encoding="cp1254")
        self.refused("--backlog", "--backlog", "-1")
        self.refused("--swing", "--swing", "nan")

    def test_missing_folder_and_usage(self):
        self.assertEqual(run(KIT / "nowhere")[0], 3)
        done = subprocess.run([sys.executable, "-B", str(KIT / "tools" / "week_plan.py")], capture_output=True)
        self.assertEqual(done.returncode, 3)


class Workbook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zip = zipfile.ZipFile(BOOK)
        cls.addClassCleanup(cls.zip.close)
        cls.sheets = [s.attrib for s in ET.fromstring(cls.zip.read("xl/workbook.xml")).iterfind(".//m:sheet", NS)]
        cls.cells, cls.formulas = {}, {}
        for i, s in enumerate(cls.sheets, 1):
            for c in ET.fromstring(cls.zip.read(f"xl/worksheets/sheet{i}.xml")).iterfind(".//m:c", NS):
                v, f = c.find("m:v", NS), c.find("m:f", NS)
                ref = (s["name"], c.get("r"))
                if f is not None:
                    cls.formulas[ref] = f.text
                    if v is None:
                        raise AssertionError(f"no saved result in {ref}")
                if c.get("t") == "inlineStr":
                    cls.cells[ref] = "".join(t.text or "" for t in c.iterfind(".//m:t", NS))
                elif v is not None:
                    cls.cells[ref] = (v.text or "") if c.get("t") == "str" else float(v.text)

    def value(self, sheet, ref):
        return self.cells[(sheet, ref)]

    def test_saved_results_match_the_hand_calculation(self):
        expected = {
            ("Result", "A4"): "DOES NOT FIT", ("Result", "D4"): -15.5, ("Result", "E4"): "Input checks: OK",
            ("Result", "B7"): 160, ("Result", "B8"): -40, ("Result", "B9"): -12, ("Result", "B10"): -24,
            ("Result", "B11"): 84, ("Result", "B12"): 99.5, ("Result", "B13"): -15.5,
            ("Result", "B16"): 45, ("Result", "B17"): 75, ("Result", "B18"): 30,
            ("Result", "B19"): "Does not shrink", ("Result", "B20"): 75 / (20.5 * 60 / 31),
            ("Result", "E10"): 15.5, ("Demand", "B22"): 31,
            ("Options", "B16"): 45 - 5 * 60 / 31, ("Options", "C16"): 45 - 5 * 60 / 31,
            ("Options", "D16"): 45 - 21 * 60 / 31, ("Options", "C15"): -3.5,
            ("Assumptions", "C7"): 8.0, ("Assumptions", "F7"): -0.3875,
            ("Coverage", "O6"): "Nobody here", ("Coverage", "P7"): "Technician B",
        }
        for (sheet, ref), want in expected.items():
            got = self.value(sheet, ref)
            if isinstance(want, str):
                self.assertEqual(got, want, (sheet, ref))
            else:
                self.assertAlmostEqual(got, want, 6, (sheet, ref))

    def test_script_and_workbook_agree(self):
        p = sample()[1]
        for col, o in zip("BCD", p["options"]):
            for row, k in ((10, "balance"), (11, "waiting"), (15, "next_balance"), (16, "next_waiting"),
                           (17, "scheduled_not_covered")):
                self.assertAlmostEqual(self.value("Options", f"{col}{row}"), o[k], 6)
        for r, s in enumerate(p["sensitivity"], 7):
            self.assertEqual(self.value("Assumptions", f"A{r}"), s["assumption"])
            self.assertAlmostEqual(self.value("Assumptions", f"C{r}"), s["effect"], 6)
        for r, c in enumerate(p["coverage"], 6):
            self.assertEqual(self.value("Coverage", f"O{r}"), c["status"])
            self.assertEqual(self.value("Coverage", f"P{r}"), c["only_person"])

    def test_no_error_values(self):
        self.assertFalse([k for k, v in self.cells.items() if isinstance(v, str) and v.startswith("#")])

    def test_file_is_clean(self):
        names = self.zip.namelist()
        self.assertFalse([n for n in names if re.search(r"vba|comment|externalLink|printerSettings|connection", n, re.I)])
        self.assertFalse([s for s in self.sheets if s.get("state", "visible") != "visible"])
        core = self.zip.read("docProps/core.xml").decode()
        self.assertEqual(re.findall(r"<(?:dc:creator|cp:lastModifiedBy)[^>]*>(.*?)<", core), ["Umut Becan"] * 2)
        self.assertNotIn("<Company>", self.zip.read("docProps/app.xml").decode())
        everything = b"".join(self.zip.read(n) for n in names if n.endswith((".xml", ".rels"))).decode()
        self.assertNotRegex(everything, r"[A-Z]:\\|[\\\\/]Users[\\\\/]|absPath")
        for f in self.formulas.values():
            self.assertNotRegex(f, r"_xlfn|_xlws|\[|INDIRECT|WEBSERVICE")

    def test_every_sheet_says_the_figures_are_an_example(self):
        for s in self.sheets:
            self.assertIn("invented", self.value(s["name"], "A2"))


if __name__ == "__main__":
    unittest.main()
