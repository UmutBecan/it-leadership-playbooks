"""patch_report.py must say what it cannot know: ages, cut name lists, exceptions, hosts nobody listed."""
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from test_patch_report import KIT, NOW, TODAY, linux, p, policy, row, windows
from test_patch_report_trust import OPEN, build, previous, read

FIFTEEN = ", ".join(f"new{n:02}" for n in range(15))
SEEN = date(2026, 12, 26)       # the day of the test report


def cut(total=40, names=FIFTEEN, more=None):
    return linux(pending_updates=read(str(total), f"{names} and {more or total - 15} more"))


class AgeUnknown(unittest.TestCase):
    text = "compliant, 40 other updates pending, age unknown"

    def test_first_run_on_a_recently_touched_old_image(self):
        rep = build(["srv1", "srv2"], [cut(), linux("srv2")])
        r = next(x for x in rep.rows if x.server.name == "srv1")
        self.assertEqual((r.status, r.status_text, rep.exit_code), (p.OK, self.text, 0))
        self.assertIn("On 1 compliant server, other updates are pending and their age is unknown.", p.lead(rep))
        self.assertIn(self.text, p.render_markdown(rep))
        self.assertIn("</span>, 40 other updates pending, age unknown", p.render_html(rep))
        self.assertNotIn("all checks passed. Also: 40", p.render_markdown(rep))
        line = next(x for x in p.unproven(rep) if "srv1 (40)" in x)
        self.assertIn("age is unknown", line)
        self.assertIn("old image", line)
        self.assertNotIn("srv2", line)

    def test_result_csv_keeps_the_status_word_and_can_be_read_again(self):
        rep = build(["srv1"], [cut()])
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "r.csv"
            f.write_text(p.render_csv(rep), encoding="utf-8")
            got = p.read_previous(f, TODAY + timedelta(days=30))["srv1"]
        self.assertEqual((got["status"], got["reason"]), (p.OK, "40 other updates pending, age unknown"))

    def test_one_update_and_several_hosts(self):
        rep = build(["a", "b"], [linux(x, pending_updates=read("1", "curl")) for x in "ab"])
        self.assertEqual(rep.rows[0].status_text, "compliant, 1 other update pending, age unknown")
        self.assertIn("On 2 compliant servers, other updates", p.lead(rep))

    def test_known_age_is_shown_instead(self):
        e = linux(pending_updates=read("2", "curl, vim"))
        r = row(e, before=previous(p.OK, other_updates={"curl": date(2026, 12, 1)}))
        self.assertEqual((r.status, r.status_text), (p.OK, p.OK))
        self.assertEqual(r.notes, ["2 other updates pending, the oldest known one since 2026-12-01 (curl)"])

    def test_same_evidence_file_again_does_not_give_an_age(self):
        r = row(linux(pending_updates=read("1", "curl")), before=previous(p.OK, other_updates={"curl": SEEN}))
        self.assertIn("age unknown", r.status_text)

    def test_nothing_pending_or_windows_or_not_compliant(self):
        for e in (linux(), windows(), linux(**OPEN)):
            r = row(e)
            self.assertEqual(r.status_text, r.status)
        rep = build(["srv1"], [linux()])
        self.assertNotIn("age is unknown", p.lead(rep) + " ".join(p.unproven(rep)))

    def test_change_table_shows_the_text(self):
        rep = build(["srv1"], [cut()], previous={"srv1": previous(p.BEHIND)})
        self.assertEqual(p.changes(rep)[0][3], self.text)
        self.assertIn(self.text, p.render_markdown(rep))
        p.render_html(rep)


class CutNameList(unittest.TestCase):
    before = previous(p.OK, other_updates={"zlib1g": date(2026, 9, 1), "vim": date(2026, 12, 1)})

    def test_age_of_a_name_that_is_no_longer_shown_is_kept(self):
        r = row(cut(), before=self.before)
        self.assertEqual(r.others["zlib1g"], date(2026, 9, 1))
        self.assertEqual((r.status, r.due), (p.BEHIND, date(2026, 10, 30)))
        self.assertIn("zlib1g", r.reason)
        self.assertIn("may", r.reason)      # the tool cannot see whether it is still pending

    def test_complete_list_drops_what_is_gone(self):
        r = row(linux(pending_updates=read("15", FIFTEEN)), before=self.before)
        self.assertNotIn("zlib1g", r.others)
        self.assertEqual(r.status, p.OK)

    def test_not_more_old_names_than_hidden_updates(self):
        r = row(cut(16), before=self.before)
        self.assertEqual((r.others.get("zlib1g"), r.others.get("vim")), (date(2026, 9, 1), None))

    def test_all_shown_names_are_security_updates(self):
        e = linux(pending_updates=read("16", FIFTEEN + " and 1 more"),
                  pending_security_updates=read("12", ", ".join(FIFTEEN.split(", ")[:8]) + " and 4 more"))
        self.assertEqual(row(e, before=self.before).others["zlib1g"], date(2026, 9, 1))

    def test_name_that_is_now_a_security_update_is_not_kept(self):
        e = linux(pending_updates=read("40", FIFTEEN + " and 25 more"), pending_security_updates=read("1", "zlib1g"))
        self.assertNotIn("zlib1g", row(e, before=self.before).others)

    def test_a_name_that_is_not_shown_gives_no_certain_age(self):
        r = row(cut(), before=previous(p.OK, other_updates={"vim": date(2026, 12, 1)}))
        self.assertEqual((r.status, r.others["vim"]), (p.OK, date(2026, 12, 1)))
        self.assertIn("age unknown", r.status_text)

    def test_cut_list_with_a_known_age_is_disclosed(self):
        rep = build(["srv1"], [cut()], previous={"srv1": previous(p.OK, other_updates={"new00": date(2026, 12, 1)})})
        self.assertEqual(rep.rows[0].status_text, p.OK)
        self.assertTrue(any("not named" in x and "srv1" in x for x in p.unproven(rep)))


class ExceptionWithUnreadChecks(unittest.TestCase):
    server = p.Server("srv1", "Team", "high", "Vendor", TODAY + timedelta(days=90))

    def rep(self, **more):
        return p.build_report([self.server], policy(), [linux(**OPEN, **more)], [], NOW)

    def test_exit_code_is_2_and_the_checks_are_named(self):
        rep = self.rep(restart_kernel=(p.UNKNOWN, "", "no kernel in /boot"))
        self.assertEqual((rep.rows[0].status, rep.exit_code), (p.EXCEPTION, 2))
        self.assertIn("1 server with an exception has checks that could not be read or are not proven.", p.lead(rep))
        for text in (rep.rows[0].reason, p.render_csv(rep), " ".join(p.unproven(rep))):
            self.assertIn("no kernel in /boot", text)
        self.assertTrue(any("srv1" in x and "exception" in x for x in p.decisions(rep)))

    def test_exception_with_everything_read_is_still_0(self):
        self.assertEqual(self.rep().exit_code, 0)

    def test_work_elsewhere_still_gives_1(self):
        rep = p.build_report([self.server, p.Server("srv2")], policy(),
                             [linux(**OPEN, restart_kernel=(p.UNKNOWN, "", "x")), linux("srv2", **OPEN)], [], NOW)
        self.assertEqual(rep.exit_code, 1)


class HostOutsideTheList(unittest.TestCase):
    def test_needs_work(self):
        rep = build(["srv1"], [linux(), linux("ghost", **OPEN)])
        self.assertEqual(rep.exit_code, 1)
        self.assertIn("1 of 1 expected server is proven compliant (100%)", p.lead(rep))
        self.assertIn("1 host that is not on the server list needs work.", p.lead(rep))
        self.assertTrue(any("ghost" in x and "who fixes" in x for x in p.decisions(rep)))

    def test_compliant_one_changes_neither(self):
        rep = build(["srv1"], [linux(), linux("ghost")])
        self.assertEqual(rep.exit_code, 0)
        self.assertNotIn("server list", p.lead(rep))

    def test_several(self):
        rep = build(["srv1"], [linux(), linux("g1", **OPEN), linux("g2", **OPEN)])
        self.assertIn("2 hosts that are not on the server list need work.", p.lead(rep))


class Words(unittest.TestCase):
    def test_none_of_one(self):
        self.assertTrue(p.lead(build(["srv1"], [])).startswith("0 of 1 expected server is proven"))
        self.assertTrue(p.lead(build(["a", "b"], [])).startswith("0 of 2 expected servers are proven"))

    def test_pinning_is_disclosed_for_linux_only(self):
        self.assertIn("pin", " ".join(p.unproven(build(["srv1"], [linux()]))))
        self.assertNotIn("pin", " ".join(p.unproven(build(["srv1"], [windows()]))))
        self.assertIn("pin", (KIT / "README.md").read_text(encoding="utf-8").split("## 1.")[0])

    def test_only_active_limits_are_named(self):
        def text(**over):
            return " ".join(p.unproven(build(["srv1"], [linux()], pol=policy(**over))))
        self.assertIn("without any package change", text())
        self.assertNotIn("without any package change", text(max_change=None))
        self.assertNotIn("makes a host behind", text(max_change=None, max_other=None))


if __name__ == "__main__":
    unittest.main()
