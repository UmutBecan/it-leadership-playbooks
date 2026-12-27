"""Runs the Windows PowerShell 5.1 tests of Get-PatchEvidence.ps1 (Windows only)."""
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent / "kits" / "patch-evidence" / "tools"
POWERSHELL = shutil.which("powershell") if sys.platform == "win32" else None


class PowerShellCollector(unittest.TestCase):
    @unittest.skipUnless(POWERSHELL, "needs Windows PowerShell 5.1")
    def test_checks_with_replaced_readers(self):
        r = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(HERE / "patch_evidence_ps_tests.ps1")], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertGreaterEqual(r.stdout.count("ok   "), 25)
        names = re.search(r"^checks: (.*)$", r.stdout, re.M).group(1).split()
        shell = (TOOLS / "patch-evidence.sh").read_text(encoding="utf-8")
        for n in names:
            self.assertIn(n, shell, "both collectors must report the same checks")

    def test_file_is_ascii(self):
        """PowerShell 5.1 misreads other characters in a file without a byte order mark."""
        (TOOLS / "Get-PatchEvidence.ps1").read_bytes().decode("ascii")


if __name__ == "__main__":
    unittest.main()
