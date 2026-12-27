"""Runs the folder identity tests of the file server migration kit on Windows; skipped elsewhere."""
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[1] / "kits" / "file-server-migration" / "tests"
          / "Test-FolderIdentity.ps1")


class FolderIdentityTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "needs Windows PowerShell 5.1")
    def test_powershell_suite(self):
        run = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT)],
            capture_output=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
