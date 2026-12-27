# FAQ and known limitations

**Which license?** Documents, templates and workbooks: CC BY 4.0 (see LICENSE), attribution required (see ATTRIBUTION.md). Software in `scripts/`, `tests/`, `academic/computer-service-records/` and the scripts in `kits/` (folders `tools/`, `build/`, `demo/` and `tests/`): MIT (see LICENSE-CODE). Contributions are accepted under the same terms.

**Is this real?** The method notes come from my own experience. Where a result is not mine to publish, the text says so. Everything is written fresh; the example data of the tools is invented, and the page of each kit says what was and was not tested. Nothing here is an employer document.

**Does it work on Windows and Linux?** It depends on the tool; the page of each kit says what it needs. The file copy check needs Windows PowerShell 5.1. `scripts/check_redaction.py`, the migration window planner and the course program in `academic/computer-service-records/` are Python 3, written and tested on Windows 11 with Python 3.12. CI runs the tests in `tests/` on Linux and the PowerShell tool tests on Windows. macOS: not run (unverified).

**Can I reuse a case study?** Yes, including commercially, under CC BY 4.0: credit "Umut Becan, IT Leadership Playbooks" with a link to the repository and the license, and say if you changed it.

## Known limitations
- Reflects one person's experience; patterns need adapting to your size, law and risk.
- The redaction check is a first pass; human review is still required.
- The documents are in English; [README.tr.md](README.tr.md) is a Turkish overview.
- Documents can age. Each file should carry a date; if you find one outdated, open an issue.
