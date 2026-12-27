"""patch-evidence.sh: kept back and deferred updates, and names for the services to restart."""
import unittest

from test_patch_evidence_sh import INST_OTHER, INST_SECURITY, Collector as Base

KEPT = "The following packages have been kept back:\n  linux-image-amd64 libfoo1\n"
PHASED = "The following upgrades have been deferred due to phasing:\n  tzdata\n"
SECURITY = """libfoo1:
  Installed: 1.0-1
  Candidate: 1.0-3
  Version table:
     1.0-3 500
        500 http://deb.example/debian bookworm/main amd64 Packages
     1.0-2 500
        500 http://security.example/debian-security bookworm-security/main amd64 Packages
 *** 1.0-1 100
        100 /var/lib/dpkg/status
"""
PLAIN = """linux-image-amd64:
  Installed: 6.1.1
  Candidate: 6.1.2
  Version table:
     6.1.2 500
        500 http://deb.example/debian bookworm/main amd64 Packages
 *** 6.1.1 100
        100 /var/lib/dpkg/status
        500 http://security.example/debian-security bookworm-security/main amd64 Packages
"""


def total(n):
    return f"0 upgraded, 0 newly installed, 0 to remove and {n} not upgraded.\n"


class More(Base):
    def policy(self, output, code=0):
        self.write("../policy.txt", output)
        self.stub("apt-cache", f'printf "%s " "$@" > "{(self.bin / "cache-args").as_posix()}"\n'
                               f'cat "{(self.root.parent / "policy.txt").as_posix()}"\nexit {code}')

    def pending(self):
        c = self.run_script()
        return c["pending_updates"], c["pending_security_updates"]

    def test_kept_back_security_update_counts(self):
        self.apt("Reading package lists...\n" + KEPT + total(2))
        self.policy(PLAIN + SECURITY)
        every, secure = self.pending()
        self.assertEqual(every, ("read", "2", "linux-image-amd64, libfoo1; kept back: linux-image-amd64, libfoo1"))
        self.assertEqual(secure, ("read", "1", "libfoo1; kept back: libfoo1"))
        args = (self.bin / "cache-args").read_text().split()
        self.assertEqual(args[-3:], ["policy", "linux-image-amd64", "libfoo1"])
        self.assertIn("Dir::Cache::pkgcache=/nonexistent/pkgcache.bin", args)

    def test_kept_back_and_installable_together(self):
        self.apt(KEPT + INST_SECURITY + INST_OTHER + total(2))
        self.policy(PLAIN + SECURITY)
        every, secure = self.pending()
        self.assertEqual((every[1], secure[1]), ("5", "3"))
        self.assertTrue(secure[2].startswith("libfoo1, openssl, libssl3"))

    def test_kept_back_without_an_answer_is_unknown(self):
        self.apt(KEPT + total(2))
        for output, code in ((PLAIN, 0), ("", 0), ("", 100)):
            self.policy(output, code)
            every, secure = self.pending()
            self.assertEqual((every[1], secure[0]), ("2", "could not check"))
            self.assertIn("kept back", secure[2])
        self.assertEqual(self.code, 2)

    def test_deferred_updates_are_pending_but_not_security(self):
        # Phasing is only used for regular updates.
        for text in (PHASED, "Not upgrading yet due to phasing:\n  tzdata\n"):
            self.apt(text + total(1))
            every, secure = self.pending()
            self.assertEqual(every, ("read", "1", "tzdata; deferred by phasing: tzdata"))
            self.assertEqual(secure[:2], ("read", "0"))

    def test_unnamed_updates_that_are_not_installed_are_unknown(self):
        self.apt("A new heading:\n  libfoo1\n" + total(1))
        every, secure = self.pending()
        self.assertEqual((every[1], secure[0]), ("1", "could not check"))

    def test_other_lists_are_not_kept_back(self):
        self.apt("The following packages were automatically installed and are no longer required:\n  liba libb\n"
                 "Use 'apt autoremove' to remove them.\n" + total(0))
        self.assertEqual([x[1] for x in self.pending()], ["0", "0"])

    def test_names_for_what_has_to_restart(self):
        gone = "7f00-7f01 r-xp 00000000 08:01 12 /usr/lib/libssl.so.3 (deleted)\n"
        for pid, group, comm in ((20, "/system.slice/nginx.service", "nginx"), (21, "/init.scope", "systemd"),
                                 (22, "/user.slice/user-1000.slice/user@1000.service/app.slice/x.service", "x"),
                                 (23, "/user.slice/user-0.slice/session-1.scope", "tmux: server")):
            self.write(f"proc/{pid}/maps", gone)
            self.write(f"proc/{pid}/cgroup", f"0::{group}\n")
            self.write(f"proc/{pid}/comm", comm + "\n")
        self.assertEqual(self.run_script()["restart_old_libraries"][2],
                         "nginx.service systemd tmux:_server user@1000.service")

    def test_long_service_list_says_how_many_are_left_out(self):
        for n in range(30):
            self.write(f"proc/{100 + n}/maps", "7f00-7f01 r-xp 00000000 08:01 12 /usr/lib/libssl.so.3 (deleted)\n")
            self.write(f"proc/{100 + n}/cgroup", f"0::/system.slice/a-service-{n:02}.service\n")
        detail = self.run_script()["restart_old_libraries"][2]
        self.assertTrue(detail.endswith(" a-service-19.service and 10 more"), detail)

    def test_long_names_do_not_push_out_the_count(self):
        for n in range(19):
            self.write(f"proc/{100 + n}/maps", "7f00-7f01 r-xp 00000000 08:01 12 /usr/lib/libssl.so.3 (deleted)\n")
            self.write(f"proc/{100 + n}/cgroup", f"0::/system.slice/{'long-' * 12}{n:02}.service\n")
        detail = self.run_script()["restart_old_libraries"][2]
        self.assertRegex(detail, r"\.service and [0-9]+ more$")
        shown, more = detail.split(" and ")
        self.assertEqual(len(shown.split()) + int(more.split()[0]), 19)


# Only the new tests; the inherited ones run in test_patch_evidence_sh.
for _name in [n for n in dir(Base) if n.startswith("test_")]:
    if _name not in More.__dict__:
        setattr(More, _name, None)
del Base

if __name__ == "__main__":
    unittest.main()
