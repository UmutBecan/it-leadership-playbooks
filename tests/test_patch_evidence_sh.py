"""patch-evidence.sh against fixture directories and stub commands. Needs sh and GNU date."""
import csv
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "kits" / "patch-evidence" / "tools" / "patch-evidence.sh"
SH = shutil.which("sh")
NOW = 1798362000  # 2026-12-27T09:00:00Z
DAY = 86400
INST_SECURITY = ("Inst openssl [3.0.15-1] (3.0.17-1 Debian:12.9/stable, Debian-Security:12/stable-security [amd64])\n"
                 "Inst libssl3 [3.0.15-1] (3.0.17-1 Debian-Security:12/stable-security [amd64])\n")
INST_OTHER = "Inst my-security-tool [1] (2 Debian:12.9/stable [amd64])\nConf openssl (3.0.17-1 Debian:12.9/stable [amd64])\n"
RELEASE = "Origin: Debian\nDate: Sat, 26 Dec 2026 08:00:00 UTC\n"


@unittest.skipUnless(SH, "no sh on this system")
class Collector(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name) / "root"
        self.bin = Path(t.name) / "bin"
        self.bin.mkdir()
        self.env = {"PATCH_EVIDENCE_NOW": str(NOW), "PATCH_EVIDENCE_UID": "0", "TZ": "UTC"}
        self.write("etc/os-release", 'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nID=debian\nVERSION_ID="12"\n')
        self.write("proc/uptime", "864000.55 1.0\n")
        self.write("var/log/dpkg.log", "2026-12-20 02:55:01 startup archives unpack\n"
                   "2026-12-20 02:55:02 upgrade openssl:amd64 1 2\n2026-12-21 03:00:00 status installed x:amd64 1\n")
        self.lists = "var/lib/apt/lists/security.debian.org_debian-security_dists_bookworm-security_InRelease"
        self.write(self.lists, RELEASE)
        self.age("var/lib/apt/lists", 2)
        self.write("boot/vmlinuz-6.1.0-9-amd64", "")
        self.write("boot/vmlinuz-6.1.0-41-amd64", "")
        self.write("proc/10/maps", "7f00-7f01 r-xp 00000000 08:01 12 /usr/lib/x86_64-linux-gnu/libc.so.6\n")
        self.write("proc/10/comm", "sshd\n")
        self.stub("uname", 'case $1 in -n) echo host-a;; -r) echo ${KREL:-6.1.0-41-amd64};; '
                           '-v) echo "#1 SMP Debian 6.1.119-1 (2026-12-01)";; esac')
        self.stub("dpkg-query", "printf '%s' \"${KPKG:-6.1.119-1}\"")
        self.apt("")

    def write(self, path, text):
        f = self.root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8", newline="\n")
        return f

    def age(self, path, days):
        os.utime(self.root / path, (NOW - days * DAY,) * 2)

    def stub(self, name, body):
        f = self.bin / name
        f.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8", newline="\n")
        f.chmod(0o755)

    def apt(self, output, code=0):
        self.write("../apt.txt", output)
        self.stub("apt-get", f'printf "%s " "$@" > "{(self.bin / "args").as_posix()}"\n'
                             f'cat "{(self.root.parent / "apt.txt").as_posix()}"\nexit {code}')

    def run_script(self, piped=False, **env):
        e = {**os.environ, **self.env, "PATCH_EVIDENCE_ROOT": self.root.as_posix(), **env}
        e["PATH"] = str(self.bin) + os.pathsep + e["PATH"]
        if piped:
            r = subprocess.run([SH, "-s"], input=SCRIPT.read_bytes(), capture_output=True, env=e, timeout=120)
        else:
            r = subprocess.run([SH, SCRIPT.as_posix()], capture_output=True, env=e, timeout=120)
        # Git for Windows sometimes prints process-lock notes of its own ("[sig]").
        self.assertEqual([x for x in r.stderr.decode().splitlines() if "[sig]" not in x], [])
        self.code = r.returncode
        rows = list(csv.DictReader(io.StringIO(r.stdout.decode())))
        self.assertEqual({(x["host"], x["collected_utc"]) for x in rows}, {("host-a", "2026-12-27T09:00:00Z")})
        checks = {x["check"]: (x["result"], x["value"], x["detail"]) for x in rows}
        self.assertEqual(len(checks), len(rows))
        return checks

    def test_healthy_host(self):
        before = sorted((str(f), f.stat().st_mtime) for f in self.root.rglob("*"))
        c = self.run_script()
        self.assertEqual(self.code, 0)
        self.assertEqual(c["os_release"][:2], ("read", "debian 12"))
        self.assertEqual(c["last_start"][1], "2026-12-17T09:00:00Z")
        self.assertEqual(c["last_update"][1], "2026-12-20T02:55:02Z")
        self.assertEqual(c["security_list_date"][1], "2026-12-26T08:00:00Z")
        self.assertEqual(c["kernel_newest"][1], "6.1.0-41-amd64")
        for k in ("restart_kernel", "restart_flag", "restart_old_libraries"):
            self.assertEqual(c[k][0], "no", k)
        self.assertEqual(before, sorted((str(f), f.stat().st_mtime) for f in self.root.rglob("*")))

    def test_piped_like_ssh_gives_the_same(self):
        self.assertEqual(self.run_script(piped=True), self.run_script())

    def test_apt_only_simulates_and_keeps_its_cache_in_memory(self):
        self.run_script()
        args = (self.bin / "args").read_text().split()
        self.assertIn("-s", args)
        self.assertIn("Dir::Cache::pkgcache=/nonexistent/pkgcache.bin", args)
        self.assertIn("Dir::Cache::srcpkgcache=/nonexistent/srcpkgcache.bin", args)
        self.assertNotIn("update", args)

    def test_pending_and_security_updates(self):
        self.apt("NOTE: This is only a simulation!\n" + INST_SECURITY + INST_OTHER)
        c = self.run_script()
        self.assertEqual(c["pending_updates"], ("read", "3", "openssl, libssl3, my-security-tool"))
        self.assertEqual(c["pending_security_updates"], ("read", "2", "openssl, libssl3"))

    def test_ubuntu_security_label(self):
        self.apt("Inst curl [1] (2 Ubuntu:24.04/noble-updates, Ubuntu:24.04/noble-security [amd64])\n")
        self.assertEqual(self.run_script()["pending_security_updates"][1], "1")

    def test_failed_simulation_is_not_zero(self):
        self.apt("E: Unmet dependencies.\n", 100)
        c = self.run_script()
        self.assertEqual((c["pending_updates"][0], c["pending_security_updates"][0]), ("could not check",) * 2)
        self.assertIn("Unmet dependencies", c["pending_updates"][2])
        self.assertEqual(self.code, 2)

    def test_list_age_uses_the_newest_sign_and_the_oldest_security_list(self):
        self.write("var/lib/apt/lists/deb.example_debian_dists_x-security_InRelease", RELEASE.replace("26 Dec", "01 Dec"))
        self.write("var/lib/apt/lists/esm.example_dists_x-infra-security_InRelease", RELEASE.replace("26 Dec", "01 Nov"))
        self.age("var/lib/apt/lists", 9)
        self.write("var/lib/apt/periodic/update-success-stamp", "")
        self.age("var/lib/apt/periodic/update-success-stamp", 0)
        c = self.run_script()
        self.assertEqual(c["package_lists_updated"][1], "2026-12-27T09:00:00Z")
        self.assertEqual(c["security_list_date"][1], "2026-12-01T08:00:00Z")

    def test_no_lists_and_no_security_source(self):
        (self.root / self.lists).rename(self.root / "var/lib/apt/lists/deb.example_dists_bookworm_InRelease")
        self.assertEqual(self.run_script()["security_list_date"][0], "could not check")
        (self.root / "var/lib/apt/lists/deb.example_dists_bookworm_InRelease").unlink()
        self.assertEqual(self.run_script()["package_lists_updated"][0], "could not check")

    def test_newer_kernel_waits_for_a_restart(self):
        self.write("var/lib/dpkg/info/linux-image-6.1.0-41-amd64.list", "")
        self.age("var/lib/dpkg/info/linux-image-6.1.0-41-amd64.list", 5)
        c = self.run_script(KREL="6.1.0-9-amd64")
        self.assertEqual(c["restart_kernel"], ("yes", "", "running 6.1.0-9-amd64, installed 6.1.0-41-amd64"))
        self.assertEqual(c["restart_since"][1], "2026-12-22T09:00:00Z")

    def test_kernel_kinds_are_not_mixed(self):
        self.write("boot/vmlinuz-6.12.41+deb13-cloud-amd64", "")
        self.assertEqual(self.run_script()["restart_kernel"][0], "no")
        self.assertEqual(self.run_script(KREL="6.8.12-4-pve")["restart_kernel"][0], "could not check")
        self.write("boot/vmlinuz-6.12.48+deb13-cloud-amd64", "")
        self.assertEqual(self.run_script(KREL="6.12.41+deb13-cloud-amd64")["restart_kernel"][0], "yes")

    def test_same_kernel_name_rebuilt(self):
        self.assertEqual(self.run_script(KPKG="6.1.120-1")["restart_kernel"][0], "yes")

    def test_container_has_no_kernel_of_its_own(self):
        self.write("run/systemd/container", "lxc")
        c = self.run_script(KREL="6.8.12-4-pve")
        self.assertEqual(c["container"][:2], ("yes", "lxc"))
        for k in ("kernel_running", "kernel_newest", "restart_kernel"):
            self.assertEqual(c[k][0], "not applicable", k)

    def test_restart_flag_and_packages(self):
        self.write("run/reboot-required", "x")
        self.write("run/reboot-required.pkgs", "linux-base\nlibc6\nlibc6\n")
        c = self.run_script()
        self.assertEqual(c["restart_flag"][0], "yes")
        self.assertEqual(c["restart_flag"][2].split(), ["libc6", "linux-base"])
        self.assertEqual(c["restart_since"][0], "read")

    def test_services_on_replaced_libraries(self):
        gone = "7f00-7f01 r-xp 00000000 08:01 12 /usr/lib/libssl.so.3 (deleted)\n"
        self.write("proc/20/maps", gone)
        self.write("proc/20/cgroup", "0::/system.slice/nginx.service\n")
        self.write("proc/30/maps", gone)       # process of a container on this host
        self.write("proc/30/status", "Name:\tx\nNSpid:\t30\t7\n")
        self.write("proc/30/comm", "guest\n")
        self.write("proc/40/maps", "7f00-7f01 rw-s 00000000 00:01 12 /dev/shm/x (deleted)\n")
        c = self.run_script()
        self.assertEqual(c["restart_old_libraries"][0], "yes")
        self.assertEqual(c["restart_old_libraries"][2].split(), ["nginx.service"])

    def test_normal_user_cannot_prove_no_old_libraries(self):
        c = self.run_script(PATCH_EVIDENCE_UID="1000")
        self.assertEqual(c["restart_old_libraries"][0], "could not check")
        self.assertEqual(self.code, 2)

    def test_unreadable_process_is_not_a_no(self):
        (self.root / "proc/50").mkdir()        # a process without readable maps
        self.assertEqual(self.run_script()["restart_old_libraries"][0], "could not check")

    def test_empty_host_reports_unknown_everywhere(self):
        shutil.rmtree(self.root)
        self.root.mkdir()
        self.stub("apt-get", "exit 100")
        c = self.run_script()
        for k in ("os_release", "last_start", "last_update", "package_lists_updated", "security_list_date",
                  "pending_updates", "restart_kernel", "restart_old_libraries"):
            self.assertEqual(c[k][0], "could not check", k)

    def test_cells_are_quoted_and_formulas_disarmed(self):
        self.write("etc/os-release", "PRETTY_NAME==1+1 \"x\", y\nID=debian\nVERSION_ID=12\n")
        self.assertEqual(self.run_script()["os_name"][1], "'=1+1 \"x\", y")


if __name__ == "__main__":
    unittest.main()
