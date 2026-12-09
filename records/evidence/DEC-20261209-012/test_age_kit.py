"""Unit and isolated integration tests for the AGE 1.5 kit helper (DEC-20261209-012), stdlib unittest.

Usage:  python3 -I records/evidence/DEC-20261209-012/test_age_kit.py <folder with the 1.5 package zip>
Every system command of the Global Records code is replaced by a fake: nothing runs as root, nothing is mounted,
no network is used. The read-only test runs against real folders in a temporary directory. The integration test
installs AGE into a temporary HOME (the Claude process check is replaced) and answers "no" to every Global Records
question, so the real host is only read.

Isolation (after the incident of 2026-12-09, DEC-20261209-012 Log): every test runs with HOME, USERPROFILE and
LOCALAPPDATA set in os.environ to its own temporary folder, so child processes (the package installer included)
inherit them; setUp refuses to run if Path.home() is not inside that folder. The real AGE installation, user
settings and audit folder are fingerprinted before the first test and compared after the last one, even when tests
fail; any difference fails the run.
"""
from __future__ import annotations

import contextlib
import hashlib
import pwd
import importlib.util
import io
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PKG_DIR = Path(sys.argv.pop(1)) if len(sys.argv) > 1 else None


def load_kit():
    spec = importlib.util.spec_from_file_location("age_kit", HERE / "kit" / "age_kit.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


KIT = load_kit()
REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir)
REAL_BASE = REAL_HOME / ".local" / "share" / "sen05_age"
SNAPSHOT: dict = {}


def fingerprint() -> dict:
    """SHA-256 of the real installation files and settings, and the names in the real audit folder."""
    files = [REAL_BASE / "install.json", REAL_BASE / "current" / "MANIFEST.json", REAL_BASE / "previous" / "MANIFEST.json",
             REAL_BASE / "state" / "roles.jsonl", REAL_HOME / ".claude" / "settings.json"]
    result = {str(f): hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None for f in files}
    audit = REAL_HOME / "sen05_age_audit"
    result["audit entries"] = sorted(p.name for p in audit.iterdir()) if audit.is_dir() else None
    return result


def setUpModule() -> None:
    SNAPSHOT.update(fingerprint())


def tearDownModule() -> None:
    after = fingerprint()
    changed = [k for k in SNAPSHOT if SNAPSHOT[k] != after.get(k)]
    if changed:
        raise AssertionError(f"REAL ENVIRONMENT CHANGED by the tests: {changed}")
    print(f"real environment unchanged: {len(SNAPSHOT)} fingerprints")
PROBE = (ROOT / "records" / "evidence" / "DEC-20261209-011" / "share_probe.txt").read_bytes()


class Fake:
    """Replaces run(), subprocess.run (interactive calls), input() and getpass(); records every call."""

    def __init__(self, answers=("YES",), rc=None, outputs=None):
        self.calls, self.stdins, self.answers = [], [], list(answers)
        self.rc, self.outputs = rc or {}, outputs or {}

    def run(self, cmd, env=None, cwd=None, timeout=300, stdin=None):
        self.calls.append(list(cmd))
        self.stdins.append(stdin)
        key = " ".join(cmd)
        rc = next((v for k, v in self.rc.items() if k in key), 0)
        out = next((v for k, v in self.outputs.items() if k in key), "")
        return subprocess.CompletedProcess(cmd, rc, out, "")

    def interactive(self, cmd, *a, **k):
        self.calls.append(list(cmd))
        self.stdins.append(None)
        return subprocess.CompletedProcess(cmd, 0)

    def input(self, prompt=""):
        return self.answers.pop(0) if self.answers else "no"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        fake_home = self.tmp / "home"
        fake_home.mkdir()
        env = mock.patch.dict(os.environ, {"HOME": str(fake_home), "USERPROFILE": str(fake_home),
                                           "LOCALAPPDATA": str(fake_home / "AppData" / "Local")})
        env.start()
        self.addCleanup(env.stop)
        if Path.home().resolve() != fake_home or REAL_HOME.resolve() == fake_home or \
                str(REAL_BASE) in str(KIT.base()) or not str(KIT.base()).startswith(str(self.tmp)):
            self.fail(f"test home not isolated: Path.home() {Path.home()}, kit base {KIT.base()}")
        self.log = self.tmp / "kit.log"
        KIT.LOG = self.log
        self.addCleanup(setattr, KIT, "LOG", None)

    def patch(self, target, value=None):
        p = mock.patch.object(KIT, target, value) if isinstance(target, str) else target
        p.start()
        self.addCleanup(p.stop)

    def fake(self, **kw) -> Fake:
        f = Fake(**kw)
        self.patch("run", f.run)
        self.patch(mock.patch("builtins.input", f.input))
        self.patch(mock.patch.object(KIT.subprocess, "run", f.interactive))
        return f

    def share(self, writable: bool) -> Path:
        root = self.tmp / "share"
        d = root.joinpath(*KIT.PROBE_DIR)
        d.mkdir(parents=True)
        (d / KIT.PROBE_FILE).write_bytes(PROBE)
        if not writable:
            (d / KIT.PROBE_FILE).chmod(0o444)
            for p in (d, d.parent, root):
                p.chmod(0o555)
            self.addCleanup(lambda: [p.chmod(0o755) for p in (root, d.parent, d)])
        return root


class ReadOnlyTest(Base):
    @unittest.skipIf(os.geteuid() == 0, "root ignores file modes")
    def test_read_only_folder_passes(self):
        ok, lines = KIT.verify_readonly(str(self.share(writable=False)))
        self.assertTrue(ok, lines)
        self.assertEqual(sum("denied" in x for x in lines), 5)
        self.assertEqual(sum(KIT.PROBE_SHA in x for x in lines), 2)

    def test_writable_folder_fails(self):
        ok, lines = KIT.verify_readonly(str(self.share(writable=True)))
        self.assertFalse(ok)
        self.assertTrue(any("ALLOWED" in x for x in lines), lines)

    def test_unreachable_root_is_not_denied(self):
        ok, lines = KIT.verify_readonly(str(self.tmp / "absent"))
        self.assertFalse(ok)
        self.assertFalse(any(": denied" in x for x in lines), lines)          # missing is an error, not a denial

    def test_wrong_probe_fails(self):
        root = self.share(writable=True)
        root.joinpath(*KIT.PROBE_DIR, KIT.PROBE_FILE).write_bytes(b"other")
        self.assertFalse(KIT.verify_readonly(str(root))[0])

    def test_hanging_operation_times_out(self):
        self.patch("OP_SECONDS", 1)
        with mock.patch.object(KIT, "CHILD", "import time; time.sleep(5)"):
            outcome, detail = KIT.child("read", "x", "y")
        self.assertEqual((outcome, detail), ("error", "no answer within 1 s"))


class DetectTest(Base):
    def setUp(self):
        super().setUp()
        if PKG_DIR is None:
            self.skipTest("package folder not given")
        self.home = Path.home()
        current = self.home / ".local" / "share" / "sen05_age" / "current"
        zpath = next(PKG_DIR.glob("sen05_age-1.5-*.zip"))
        with zipfile.ZipFile(zpath) as z:
            z.extractall(current)
        self.patch("WINDOWS", False)

    def detect(self, hostname):
        with mock.patch.object(socket, "gethostname", lambda: hostname):
            return KIT.detect()

    def test_primary_needs_repository(self):
        self.assertEqual(self.detect("vm-og")[0], "primary-missing")
        (self.home / "Desktop" / "sen05_age" / "records").mkdir(parents=True)
        self.assertEqual(self.detect("VM-OG")[:2], ("primary", "OG8"))           # any letter case, as the runtime

    def test_clients(self):
        (self.home / "Desktop" / "sen05_age" / "records").mkdir(parents=True)
        self.assertEqual(self.detect("og18")[:2], ("client", "og18"))
        self.assertEqual(self.detect("WIN-B8609EA108T")[:2], ("client", None))   # DP6 has no hostname in the registry
        self.assertEqual(self.detect("WIN-LJ33FHB00VT")[:2], ("client", "OE"))

    def test_windows_is_never_primary(self):
        (self.home / "Desktop" / "sen05_age" / "records").mkdir(parents=True)
        linux_base = KIT.base()
        self.patch("WINDOWS", True)
        self.patch("base", lambda: linux_base)                        # the registry is the same on Windows
        self.assertEqual(self.detect("vm-og")[0], "primary-missing")

    def test_smb_conf_matches_dec_a(self):
        dec = (ROOT / "records/decisions/DEC-20261209-011-records-share-og8-readonly.md").read_text(encoding="utf-8")
        block = re.search(r"```\n(\s*\[global\].*?)```", dec, re.S).group(1)
        approved = "\n".join(line[2:] if line.startswith("  ") else line for line in block.splitlines()).rstrip() + "\n"
        self.assertEqual(KIT.smb_conf(), approved)
        self.assertEqual(KIT.client_ips(), ["10.11.12.6", "10.11.12.10", "10.11.12.18", "10.11.12.20"])


class TextTest(unittest.TestCase):
    def test_level5_names_the_kit_paths(self):
        l5 = (ROOT / "governance/levels/L5_protocol.md").read_text(encoding="utf-8")
        self.assertIn(f"`\\\\{KIT.SHARE_HOST}\\{KIT.SHARE_NAME}`", l5)
        self.assertIn(f"`{KIT.LINUX_MOUNT}`", l5)

    def test_client_line_matches_dec_a(self):
        dec = (ROOT / "records/decisions/DEC-20261209-011-records-share-og8-readonly.md").read_text(encoding="utf-8")
        approved = re.search(r"(?m)^  (//10\.11\.12\.8/sen05_records .*)$", dec).group(1)
        with mock.patch("pwd.getpwuid") as pw, mock.patch("grp.getgrgid") as gr:
            pw.return_value.pw_name = "administrator"
            gr.return_value.gr_name = "administrator"
            line = KIT.fstab_client_line(KIT.SHARE_HOST, KIT.LINUX_MOUNT, KIT.LINUX_CRED)
        self.assertEqual(line, approved)

    def test_ufw_problems(self):
        good = "Status: active\nDefault: deny (incoming), allow (outgoing)\n22/tcp ALLOW Anywhere\n"
        self.assertEqual(KIT.ufw_problems(good), [])
        self.assertTrue(KIT.ufw_problems("Status: inactive\n"))
        self.assertTrue(KIT.ufw_problems(good.replace("deny (incoming)", "allow (incoming)")))
        self.assertTrue(KIT.ufw_problems(good + "445/tcp ALLOW Anywhere\n"))
        self.assertTrue(KIT.ufw_problems(good + "Samba ALLOW Anywhere\n"))
        self.assertTrue(KIT.ufw_problems(good + "139 ALLOW 10.0.0.1\n"))
        self.assertEqual(KIT.ufw_problems(good + "445/tcp ALLOW 10.11.12.6 # AGE records\n"), [])


class LinuxClientTest(Base):
    TYPED = "Pw-only-in-cred-9"

    def setUp(self):
        super().setUp()
        self.fstab = self.tmp / "fstab"
        self.other = "UUID=abc / ext4 defaults 0 1\n# a comment\n/dev/sdb1 /data ext4 defaults 0 2\n"
        self.fstab.write_text(self.other, encoding="utf-8")
        self.patch("FSTAB", self.fstab)
        self.patch("LINUX_MOUNT", str(self.tmp / "mnt" / "sen05_records"))
        self.patch("verify_readonly", lambda root: (True, ["C1 read: ok"]))
        self.patch(mock.patch("getpass.getpass", lambda prompt="": self.TYPED))

    def test_new_connection_keeps_password_out_of_logs(self):
        f = self.fake(answers=["YES"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ok, detail = KIT.linux_client(self.tmp)
        self.assertTrue(ok, detail)
        self.assertNotIn(self.TYPED, buf.getvalue())
        self.assertNotIn(self.TYPED, self.log.read_text(encoding="utf-8"))
        holders = [c for c, s in zip(f.calls, f.stdins) if s and self.TYPED in s]
        self.assertEqual(len(holders), 1)
        self.assertIn(KIT.LINUX_CRED, holders[0])                     # only the root-only credentials file gets it
        self.assertTrue((self.tmp / "fstab.before-records").is_file())

    def test_not_confirmed_changes_nothing(self):
        f = self.fake(answers=["no"])
        with contextlib.redirect_stdout(io.StringIO()):
            ok, detail = KIT.linux_client(self.tmp)
        self.assertFalse(ok)
        self.assertFalse([c for c in f.calls if c[:1] == ["sudo"]])

    def test_different_entry_is_left_alone(self):
        self.fstab.write_text(self.other + f"//x/y {KIT.LINUX_MOUNT} cifs ro 0 0\n", encoding="utf-8")
        f = self.fake()
        with contextlib.redirect_stdout(io.StringIO()):
            ok, detail = KIT.linux_client(self.tmp)
        self.assertFalse(ok)
        self.assertIn("different entry", detail)
        self.assertFalse([c for c in f.calls if c[:1] == ["sudo"]])

    def test_existing_entry_needs_the_read_account(self):
        line = KIT.fstab_client_line(KIT.SHARE_HOST, KIT.LINUX_MOUNT, KIT.LINUX_CRED)
        self.fstab.write_text(self.other + line + "\n", encoding="utf-8")
        self.fake(rc={"grep -qx": 1})
        with contextlib.redirect_stdout(io.StringIO()):
            ok, detail = KIT.linux_client(self.tmp)
        self.assertFalse(ok)
        self.assertIn("not for the read account", detail)
        f = self.fake(outputs={"is-active": "active"})
        with contextlib.redirect_stdout(io.StringIO()):
            ok, detail = KIT.linux_client(self.tmp)
        self.assertTrue(ok, detail)
        self.assertFalse([c for c in f.calls if "tee" in c or "apt-get" in c or "getpass" in c])

    def test_disconnect_removes_only_its_line(self):
        line = KIT.fstab_client_line(KIT.SHARE_HOST, KIT.LINUX_MOUNT, KIT.LINUX_CRED)
        self.fstab.write_text(self.other + line + "\n", encoding="utf-8")
        f = self.fake(answers=["YES"])
        with contextlib.redirect_stdout(io.StringIO()):
            KIT.linux_disconnect(self.tmp)
        written = [s for c, s in zip(f.calls, f.stdins) if s is not None and str(self.fstab) in c]
        self.assertEqual(written, [self.other])                       # every other byte kept


class WindowsClientTest(Base):
    def setUp(self):
        super().setUp()
        self.patch("WINDOWS", True)
        self.patch("verify_readonly", lambda root: (True, ["C1 read: ok"]))

    def run_client(self, users, answers=("YES",)):
        self.patch("cmdkey_users", lambda: users)
        f = self.fake(answers=answers)
        with contextlib.redirect_stdout(io.StringIO()):
            return KIT.windows_client(), f

    def test_other_user_left_alone(self):
        (ok, detail), f = self.run_client(["someone"])
        self.assertFalse(ok)
        self.assertFalse([c for c in f.calls if c and c[0] == "cmdkey"])

    def test_existing_read_account_reused(self):
        (ok, detail), f = self.run_client(["AGE_RO"])
        self.assertTrue(ok)
        self.assertFalse([c for c in f.calls if c and c[0] == "cmdkey" and c[1].startswith("/add")])

    def test_new_credential_prompted_by_cmdkey(self):
        (ok, detail), f = self.run_client([])
        self.assertTrue(ok)
        self.assertIn(["cmdkey", "/add:10.11.12.8", "/user:age_ro", "/pass"], f.calls)

    def test_not_confirmed(self):
        (ok, detail), f = self.run_client([], answers=["no"])
        self.assertFalse(ok)
        self.assertFalse([c for c in f.calls if c and c[0] == "cmdkey"])


class PrimaryTest(Base):
    def state(self, value):
        return {k: value for k in ("samba installed", "smb.conf as approved", "account age_ro", "fstab bind line",
                                   "bind mount read-only", "smbd active", "nmbd masked")}

    def test_not_confirmed_changes_nothing(self):
        self.patch("server_state", lambda: self.state(False))
        self.patch("client_ips", lambda: ["10.11.12.6"])
        self.patch("SERVER_PATH", str(self.tmp / "srv"))
        self.patch("POLICY_RC", str(self.tmp / "policy-rc.d"))
        f = self.fake(answers=["no"])
        with contextlib.redirect_stdout(io.StringIO()):
            ok, detail = KIT.primary(self.tmp)
        self.assertFalse(ok)
        self.assertFalse([c for c in f.calls if c[:1] == ["sudo"]])

    def test_partial_state_changes_nothing(self):
        st = self.state(False)
        st["samba installed"] = True
        self.patch("server_state", lambda: st)
        self.patch("SERVER_PATH", str(self.tmp / "srv"))
        f = self.fake(answers=["YES"])
        with contextlib.redirect_stdout(io.StringIO()):
            ok, detail = KIT.primary(self.tmp)
        self.assertFalse(ok)
        self.assertIn("partly configured", detail)
        self.assertFalse([c for c in f.calls if c[:1] == ["sudo"]])

    def test_firewall_problem_stops_before_install(self):
        self.patch("server_state", lambda: self.state(False))
        self.patch("client_ips", lambda: ["10.11.12.6"])
        self.patch("SERVER_PATH", str(self.tmp / "srv"))
        self.patch("POLICY_RC", str(self.tmp / "policy-rc.d"))
        f = self.fake(answers=["YES"], outputs={"ufw status verbose": "Status: active\nDefault: allow (incoming)\n"})
        with contextlib.redirect_stdout(io.StringIO()):
            ok, detail = KIT.primary(self.tmp)
        self.assertFalse(ok)
        self.assertIn("firewall pre-check failed", detail)
        self.assertFalse([c for c in f.calls if "apt-get" in c or "tee" in c])

    def test_records_step_never_raises(self):
        self.patch("detect", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        with contextlib.redirect_stdout(io.StringIO()):
            line = KIT.records_step(self.tmp)
        self.assertTrue(line.startswith("GLOBAL RECORDS: NOT VERIFIED"), line)


@unittest.skipIf(PKG_DIR is None or sys.platform == "win32", "needs the package folder, Linux")
class InstallIntegrationTest(Base):
    """install() into a temporary HOME; Global Records questions answered 'no'; the real host is only read."""

    def test_install_reports_local_and_records_apart(self):
        kit = self.tmp / "kit"
        kit.mkdir()
        for p in PKG_DIR.glob("sen05_age-1.5-*.zip"):
            shutil.copy2(p, kit / p.name)
        home = Path.home()                                             # the isolated HOME of setUp
        self.patch("HERE", kit)
        self.patch("no_claude", lambda: None)
        self.patch(mock.patch("builtins.input", lambda prompt="": "no"))
        KIT.LOG = None
        for has_repo, expect in ((False, "is missing"), (True, "not set up (not confirmed)")):
            if has_repo:
                (home / "Desktop" / "sen05_age" / "records").mkdir(parents=True)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                KIT.install()
            text = buf.getvalue()
            self.assertEqual(text.count("INSTALL OK (AGE local)"), 2, text[-2000:])
            self.assertIn("GLOBAL RECORDS: NOT VERIFIED", text)
            if socket.gethostname().lower() == "vm-og":
                self.assertIn(expect, text)
            with contextlib.redirect_stdout(io.StringIO()):
                with mock.patch("builtins.input", lambda prompt="": "YES"):
                    KIT.uninstall()
            self.assertFalse((home / ".local" / "share" / "sen05_age" / "current").exists())
        self.assertFalse(os.path.exists(KIT.SERVER_PATH))              # the real host got no share


if __name__ == "__main__":
    unittest.main(verbosity=1)
