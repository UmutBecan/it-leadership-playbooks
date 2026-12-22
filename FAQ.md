# FAQ and known limitations

**Which license?** Documents: CC BY 4.0 (see LICENSE), attribution required (see ATTRIBUTION.md). Software in `scripts/`, `tests/`, `kits/microsoft-365-weekend-migration/tools/` and `academic/computer-service-records/`: MIT (see LICENSE-CODE). Contributions are accepted under the same terms.

**Is this real?** The content is sanitized from real work or a real small lab. Where a result is not mine to publish, the text says so. Nothing here is an employer document.

**Does it work on Windows and Linux?** The code is Python 3: `scripts/check_redaction.py`, the migration window planner in `kits/microsoft-365-weekend-migration/tools/` and the course program in `academic/computer-service-records/`. Written and tested on Windows 11, Python 3.12; CI runs the tests in `tests/` on Linux. macOS: not run (unverified).

**Can I reuse a case study?** Yes, including commercially, under CC BY 4.0: credit "Umut Becan, IT Leadership Playbooks" with a link to the repository and the license, and say if you changed it.

## Known limitations
- Reflects one person's experience; patterns need adapting to your size, law and risk.
- The redaction check is a first pass; human review is still required.
- The documents are in English; [README.tr.md](README.tr.md) is a Turkish overview.
- Documents can age. Each file should carry a date; if you find one outdated, open an issue.
