"""Fail if a Markdown, CSV, Word or Excel file contains an IPv4 address outside the RFC 5737
documentation ranges or an e-mail address. A first-pass guard, not a substitute for human review (see REDACTION.md).
Usage: python scripts/check_redaction.py [root]
"""
import ipaddress
import re
import sys
import zipfile
from pathlib import Path

DOC = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]
IP = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
MAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
# The author's own public contact address, published deliberately in ATTRIBUTION.md.
ALLOWED_MAIL = {"support@korantix.io"}
# Domains reserved for examples (RFC 2606), and systemd units such as postgresql@15-main.service.
EXAMPLE_MAIL = re.compile(r"[@.]example(\.(com|net|org))?\.?$|\.service\.?$", re.I)


def scan(text):
    problems = []
    for m in IP.finditer(text):
        try:
            ip = ipaddress.ip_address(m.group(1))
        except ValueError:
            continue
        if not any(ip in n for n in DOC):
            problems.append("ip " + m.group(1))
    for m in MAIL.finditer(text):
        if m.group(0).lower() not in ALLOWED_MAIL and not EXAMPLE_MAIL.search(m.group(0)):
            problems.append("email " + m.group(0))
    return problems


def texts(path):
    """The text of a file; for Word and Excel, each XML part without its tags (Word splits text over runs)."""
    if path.suffix in (".md", ".csv"):
        return [path.read_text(encoding="utf-8", errors="replace")]
    with zipfile.ZipFile(path) as z:
        parts = [z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith((".xml", ".rels"))]
    # Word splits a word over runs, so inside a paragraph its tags join; every other tag separates.
    parts = [re.sub(r"</w:p>|<w:(?:br|tab)\b[^>]*>", "\n", t) for t in parts]
    return [re.sub(r"<[^>]*>", "\n", re.sub(r"</?w:[^>]*>", "", t)) for t in parts]


def main(root="."):
    bad = 0
    for p in sorted(q for q in Path(root).rglob("*") if q.suffix in (".md", ".csv", ".xlsx", ".docx")):
        if p.name.startswith("~$"):  # lock file of an open Office document
            continue
        try:
            found = [pr for text in texts(p) for pr in scan(text)]
        except zipfile.BadZipFile:
            found = ["cannot be read"]
        for pr in found:
            print(f"{p}: {pr}")
            bad += 1
    print("problems:", bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
