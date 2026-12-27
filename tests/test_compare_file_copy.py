"""Runs the PowerShell tests of the file server migration kit on Windows; skipped elsewhere."""
import subprocess
import sys
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1] / "kits" / "file-server-migration"


class CompareFileCopyTest(unittest.TestCase):
    def test_scripts_are_ascii(self):
        # Windows PowerShell 5.1 misreads UTF-8 source that has no byte order mark.
        scripts = list(KIT.rglob("*.ps1"))
        self.assertTrue(scripts)
        for script in scripts:
            self.assertTrue(script.read_bytes().isascii(), script.name)

    @unittest.skipUnless(sys.platform == "win32", "needs Windows PowerShell 5.1")
    def test_powershell_suite(self):
        script = KIT / "tests" / "Test-CompareFileCopy.ps1"
        run = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            capture_output=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
