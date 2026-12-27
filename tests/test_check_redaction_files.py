"""The redaction check also reads CSV files and the text inside Word and Excel files."""
import contextlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_redaction as c


class OtherFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def office(self, name, member, text):
        with zipfile.ZipFile(self.dir / name, "w") as z:
            z.writestr(member, text)

    def test_csv(self):
        (self.dir / "a.csv").write_text("host,address\nweb-01,10.1.2.3\n", encoding="utf-8")
        self.assertEqual(c.main(self.dir), 1)

    def test_workbook_and_document(self):
        self.office("a.xlsx", "xl/sharedStrings.xml", "<t>someone@firm.com.tr</t>")
        self.assertEqual(c.main(self.dir), 1)
        (self.dir / "a.xlsx").unlink()
        self.office("a.docx", "docProps/core.xml", "<dc:creator>someone@firm.com.tr</dc:creator>")
        self.assertEqual(c.main(self.dir), 1)

    def test_address_split_over_word_runs(self):
        self.office("a.docx", "word/document.xml", "<w:t>10.1.</w:t></w:r><w:r><w:t>2.3</w:t>")
        self.assertEqual(c.main(self.dir), 1)

    def test_clean_files_and_example_addresses(self):
        (self.dir / "a.csv").write_text("from,address\nm@example.com,192.0.2.4\n", encoding="utf-8")
        self.office("a.xlsx", "xl/sharedStrings.xml", "<t>Contract A</t>")
        self.assertEqual(c.main(self.dir), 0)

    def test_unreadable_office_file_is_a_problem(self):
        (self.dir / "a.xlsx").write_bytes(b"not a zip")
        self.assertEqual(c.main(self.dir), 1)


if __name__ == "__main__":
    unittest.main()
