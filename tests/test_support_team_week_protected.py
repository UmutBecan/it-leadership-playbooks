"""The workbook accepts input in the yellow cells only, and the script does not misread "1.200".

Standard library only. The Excel side is in test_support_team_week_rows_excel.py.
"""
import json
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_support_team_week as base
from test_support_team_week import DEMAND, NS, PEOPLE, SKILLS, run_text


def cells(area):
    first, last = area.split(":")
    return {f"{chr(c)}{r}" for c in range(ord(first[0]), ord(last[0]) + 1) for r in range(int(first[1:]), int(last[1:]) + 1)}


INPUT = {
    "Read me": set(),
    "Result": cells("B26:H29"),
    "People": cells("A5:G14"),
    "Demand": cells("A5:D16") | {"B23"},
    "Assumptions": {"B4"},
    "Options": {"B4"},
    "Coverage": cells("C4:L4") | cells("A6:L20"),
}


class ProtectedWorkbook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.Workbook.setUpClass.__func__(cls)
        cls.trees = {s["name"]: ET.fromstring(cls.zip.read(f"xl/worksheets/sheet{i}.xml"))
                     for i, s in enumerate(cls.sheets, 1)}

    def test_every_sheet_is_protected_without_a_password(self):
        for name, tree in self.trees.items():
            p = tree.find("m:sheetProtection", NS)
            self.assertIsNotNone(p, name)
            self.assertEqual(p.get("sheet"), "1", name)
            self.assertFalse({"password", "hashValue"} & set(p.keys()), name)
            for k in ("insertRows", "deleteRows", "insertColumns", "deleteColumns"):
                self.assertEqual(p.get(k, "1"), "1", (name, k))      # 1 = not allowed
            self.assertEqual(p.get("sort"), "0", name)               # 0 = allowed

    def test_only_the_input_cells_are_unlocked(self):
        styles = ET.fromstring(self.zip.read("xl/styles.xml"))
        free = set()
        for i, xf in enumerate(styles.find("m:cellXfs", NS)):
            p = xf.find("m:protection", NS)
            if p is not None and p.get("locked") in ("0", "false"):
                free.add(str(i))
        for name, tree in self.trees.items():
            got = {c.get("r") for c in tree.iterfind(".//m:c", NS) if c.get("s") in free}
            self.assertEqual(got, INPUT[name], name)

    def test_the_file_says_how_to_sort(self):
        text = " ".join(str(v) for (s, _), v in self.cells.items() if s == "Read me")
        self.assertIn("select all yellow cells of the list", text)


class ThousandsSeparator(unittest.TestCase):
    def test_refused_when_the_file_is_not_comma_separated(self):
        for sep in ";\t":
            for value in ("1.200", "1,200", "12.345.678"):
                with self.subTest(sep=sep, value=value):
                    demand = DEMAND.replace(",", sep).replace(f"queue{sep}60", f"queue{sep}{value}")
                    code, out, err = run_text(demand=demand, people=PEOPLE, skills=SKILLS)
                    self.assertEqual((code, out), (3, ""))
                    self.assertIn("row 2: number_per_week", err)
                    self.assertIn("without a thousands separator", err)

    def test_other_decimals_still_work(self):
        for value, hours in (("37,5", 37.5), ("37.25", 37.25), ("0,125", 0.125), ("1200", 1200)):
            people = PEOPLE.replace(",", ";").replace("A;40;0;10;4;0;4", f"A;{value};0;0;0;0;0")
            with self.subTest(value):
                self.assertAlmostEqual(json.loads(run_text("--json", people=people)[1])["hours"]["contract"], hours + 40)


if __name__ == "__main__":
    unittest.main()
