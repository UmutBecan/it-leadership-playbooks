"""The front pages list every kit, and all code in kits/ is in a folder named in the license scope."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("README.md", "README.tr.md")
CODE_SUFFIXES = {".py", ".ps1", ".sh"}


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def kit_links(name):
    return set(re.findall(r"\]\((kits/[^)#]+)", read(name)))


class FrontPageTests(unittest.TestCase):
    def test_every_kit_is_linked_from_both_pages(self):
        kits = [p.parent.name for p in (ROOT / "kits").glob("*/README.md")]
        self.assertTrue(kits)
        for page in PAGES:
            links = kit_links(page)
            for kit in kits:
                with self.subTest(page=page, kit=kit):
                    self.assertIn(f"kits/{kit}/README.md", links)

    def test_both_languages_link_the_same_kit_pages(self):
        self.assertEqual(kit_links("README.md"), kit_links("README.tr.md"))

    def test_kit_code_is_inside_the_mit_scope(self):
        scope = read("ATTRIBUTION.md")
        for path in (ROOT / "kits").rglob("*"):
            if path.suffix in CODE_SUFFIXES:
                parts = path.relative_to(ROOT).parts
                with self.subTest(path="/".join(parts)):
                    self.assertIn(f"`kits/*/{parts[2]}/`", scope)


if __name__ == "__main__":
    unittest.main()
