"""dr_order.py: waves, loops, names, chains and input files."""
import contextlib
import csv
import io
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "kits" / "disaster-recovery-test" / "tools"
sys.path.insert(0, str(TOOLS))
import dr_order as d


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = d.main([str(a) for a in argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class FileCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def file(self, text, encoding="utf-8", name="systems.csv"):
        path = self.dir / name
        path.write_bytes(text.encode(encoding))
        return path


class OrderTests(FileCase):
    def test_sample_waves_and_gap(self):
        systems, _ = d.read_systems(TOOLS / "sample-systems.csv")
        self.assertEqual(d.waves(d.graph(systems)), [
            ["Network and name service"], ["Directory"], ["Database", "Mail", "Document archive"], ["ERP"]])
        code, out, _ = run(TOOLS / "sample-systems.csv")
        self.assertEqual(code, 1)
        self.assertIn("No verifier: Document archive.", out)
        self.assertIn("ERP: target 120 min, chain 115 min, 5 min to spare on paper.", out)

    def test_random_graphs_keep_dependencies_first(self):
        rnd = random.Random(7)
        for _ in range(1000):
            names = [f"s{i}" for i in range(rnd.randint(1, 12))]
            deps = {n: rnd.sample(names[:i], rnd.randint(0, min(i, 3))) for i, n in enumerate(names)}
            items = list(deps.items())
            rnd.shuffle(items)
            deps = dict(items)
            limit = rnd.choice([None, 1, 2])
            groups = d.waves(deps, limit)
            wave = {n: i for i, g in enumerate(groups) for n in g}
            self.assertEqual(sorted(wave), sorted(names))
            self.assertTrue(all(wave[x] < wave[n] for n in names for x in deps[n]))
            self.assertTrue(limit is None or max(map(len, groups)) <= limit)

    def test_longest_chain_matches_brute_force(self):
        rnd = random.Random(11)
        for _ in range(200):
            names = [f"s{i}" for i in range(rnd.randint(1, 8))]
            systems = [{"name": n, "deps": rnd.sample(names[:i], rnd.randint(0, min(i, 3))),
                        "minutes": rnd.choice([None, 5, 10, 20])} for i, n in enumerate(names)]
            by_name = {s["name"]: s for s in systems}

            def paths(n):
                own = by_name[n]["minutes"] or 0
                return [own + p for x in by_name[n]["deps"] for p in paths(x)] or [own]
            for n, c in d.chains(systems).items():
                self.assertEqual(c["minutes"], max(paths(n)))
                self.assertEqual(sum(by_name[x]["minutes"] or 0 for x in c["path"]), c["minutes"])

    def test_shutdown_is_exact_reverse(self):
        names = lambda out: [l.split(". ", 1)[1].split(" | ")[0] for l in out.splitlines() if l[:3] == "  " + l[2:3] and " | " in l]
        _, start, _ = run(TOOLS / "sample-systems.csv")
        _, stop, _ = run(TOOLS / "sample-systems.csv", "--shutdown")
        self.assertEqual(len(names(start)), 6)
        self.assertEqual(names(stop), names(start)[::-1])


class ProblemTests(FileCase):
    def test_loops_are_named_in_order(self):
        self.assertEqual(d.find_loop({"A": ["A"]}), ["A", "A"])
        for size in (2, 5):
            deps = {f"s{i}": [f"s{(i + 1) % size}"] for i in range(size)}
            loop = d.find_loop(deps)
            self.assertEqual(len(loop), size + 1)
            self.assertEqual(loop[0], loop[-1])
            self.assertTrue(all(b in deps[a] for a, b in zip(loop, loop[1:])))

    def test_host_that_needs_a_service_it_hosts(self):
        code, out, _ = run(TOOLS / "sample-systems-loop.csv")
        self.assertEqual(code, 2)
        self.assertIn("Virtualization host needs Name service needs Virtualization host", out)
        self.assertIn("Did you mean 'Name service'?", out)

    def test_near_names_are_reported_not_merged(self):
        path = self.file("System,Depends on\nI\u015fIK,\n\u0131\u015f\u0131k,\nMail,I\u015e\u0131k\n")
        code, out, _ = run(path)
        self.assertEqual(code, 2)
        self.assertIn("Line 3:", out)
        self.assertIn("Did you mean", out)

    def test_assume_running(self):
        path = self.file("System,Depends on\nMail,Internet line\n")
        self.assertEqual(run(path)[0], 2)
        code, out, _ = run(path, "--assume-running", "Internet line")
        self.assertEqual(code, 1)
        self.assertIn("Assumed to be running already, not checked: Internet line.", out)

    def test_comma_between_names_gets_a_hint(self):
        code, out, _ = run(self.file('System,Depends on\nA,\nB,\nC,"A, B"\n'))
        self.assertEqual(code, 2)
        self.assertIn("Separate several names with ; or |.", out)


class TimeTests(FileCase):
    HEAD = "System,Owner,Depends on,Check,Verifier,Start minutes,RTO\n"

    def test_complete_plan_is_zero(self):
        code, out, _ = run(self.file(self.HEAD + "A,o,,c,v,30,\nB,o,A,c,v,30,60\n"))
        self.assertEqual(code, 0)
        self.assertIn("0 min to spare on paper", out)

    def test_target_shorter_than_chain(self):
        code, out, _ = run(self.file(self.HEAD + "A,o,,c,v,30,\nB,o,A,c,v,31,1h\n"))
        self.assertEqual(code, 1)
        self.assertIn("target of 60 min cannot be met", out)

    def test_blank_minutes_are_unknown_not_zero(self):
        code, out, _ = run(self.file(self.HEAD + "A,o,,c,v,,\nB,o,A,c,v,10,60\n"))
        self.assertEqual(code, 1)
        self.assertIn("cannot be checked. Minutes are missing for: A.", out)
        self.assertIn("INCOMPLETE", out)
        self.assertNotIn("to spare", out)

    def test_minutes_formats(self):
        for text, want in (("240", 240), ("4h", 240), ("0.5d", 720), ("90 min", 90), ("", None)):
            self.assertEqual(d.minutes(text, "x"), want)
        for bad in ("1,5h", "-5", "4:00", "soon", "nan"):
            with self.assertRaises(d.InputError):
                d.minutes(bad, "x")


class FileTests(FileCase):
    def test_semicolon_bom_and_cp1254(self):
        text = "Sunucu;System;Requires\nx;Dizin \u0130\u015f;\ny;ERP;Dizin \u0130\u015f|Dizin \u0130\u015f\n"
        self.assertEqual(run(self.file(text, "utf-8-sig"))[0], 1)
        code, _, err = run(self.file(text, "cp1254"))
        self.assertEqual(code, 3)
        self.assertIn("--encoding cp1254", err)
        self.assertEqual(run(self.file(text, "cp1254"), "--encoding", "cp1254")[0], 1)
        self.assertEqual(run(self.file(text, "utf-16"))[0], 1)

    def test_bad_files(self):
        for text, want in (("", "no column"), ("System\n", "no systems"), ("Owner\nx\n", "no column"),
                           ("System,Owner\n,x\n", "line 2: the system name is empty"),
                           ("System,Name\na,b\n", "mean the same thing"),
                           ("System;Requires\nA;\nB;A;C\n", "line 3: more cells"),
                           ("System,RTO\nA,soon\n", "line 2, rto")):
            code, _, err = run(self.file(text))
            self.assertEqual(code, 3, text)
            self.assertIn(want, err)
        self.assertEqual(run(self.dir / "absent.csv")[0], 3)
        self.assertEqual(run()[0], 3)

    def test_plan_template_columns_are_understood(self):
        header = next(l for l in (ROOT / "templates" / "disaster-recovery-test-plan.md").read_text(
            encoding="utf-8").splitlines() if l.startswith("| Start-up order"))
        buffer = io.StringIO()
        csv.writer(buffer).writerows([[c.strip() for c in header.strip("|").split("|")],
                                      ["1", "A", "o", "", "c", "v", "4h", "1h"]])
        (row,), _ = d.read_systems(self.file(buffer.getvalue()))
        self.assertEqual((row["name"], row["check"], row["rto"], row["rpo"]), ("A", "c", 240, 60))

    def test_output_never_overwrites(self):
        target = self.dir / "order.md"
        self.assertEqual(run(TOOLS / "sample-systems.csv", "--markdown", "--output", target)[0], 1)
        before = target.read_bytes()
        code, _, err = run(TOOLS / "sample-systems.csv", "--output", target)
        self.assertEqual(code, 3)
        self.assertIn("already exists", err)
        self.assertEqual(target.read_bytes(), before)

    def test_example_file_is_current_output(self):
        want = (ROOT / "kits/disaster-recovery-test/example/startup-order.md").read_text(encoding="utf-8")
        self.assertEqual(run(TOOLS / "sample-systems.csv", "--markdown")[1], want)


if __name__ == "__main__":
    unittest.main()
