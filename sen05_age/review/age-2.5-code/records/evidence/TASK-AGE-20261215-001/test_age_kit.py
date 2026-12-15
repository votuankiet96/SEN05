"""Tests for the AGE 2.5 kit helper (TASK-AGE-20261215-001, from the tests of TASK-20261213-001), stdlib unittest.

Usage:  python3 -I -B records/evidence/TASK-AGE-20261215-001/test_age_kit.py <folder with the 2.5 package zip>
Kit 2.5 is kit 2.0 with only the version and the package constants changed and the white paper placeholders refilled. These tests check that, that nothing of the share or of Global Records is left, that the white paper
equals design/governance-2.0/SEN05_AGE_White_Paper.html except the listed placeholders, and run the real install and
uninstall in a temporary HOME (the Claude process check is replaced).

Isolation (as DEC-20261209-012 after the incident of 2026-12-09): every test sets HOME, USERPROFILE and LOCALAPPDATA
in os.environ to its own temporary folder, so child processes (the package installer included) inherit them; setUp
refuses to run if the kit base is not inside that folder. The real AGE installation, user settings and audit folder
are fingerprinted before the first test and compared after the last one; any difference fails the run.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pwd
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
PKG_DIR = Path(sys.argv.pop(1)) if len(sys.argv) > 1 else None
SOURCE = (HERE / "kit" / "age_kit.py").read_text(encoding="utf-8")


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
    files = sorted(p for p in REAL_BASE.rglob("*") if p.is_file() and p.relative_to(REAL_BASE).parts[0] != "state")
    result = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    for f in (REAL_BASE / "state" / "roles.jsonl", REAL_HOME / ".claude" / "settings.json"):
        result[str(f)] = hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None
    audit = REAL_HOME / "sen05_age_audit"
    result["audit entries"] = sorted(p.name for p in audit.iterdir()) if audit.is_dir() else None
    return result


def setUpModule() -> None:
    SNAPSHOT.update(fingerprint())


def tearDownModule() -> None:
    after = fingerprint()
    changed = sorted(set(SNAPSHOT) ^ set(after)) + [k for k in SNAPSHOT if k in after and SNAPSHOT[k] != after[k]]
    if changed:
        raise AssertionError(f"REAL ENVIRONMENT CHANGED by the tests: {changed}")
    print(f"real environment unchanged: {len(SNAPSHOT)} fingerprints")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home),
                                           "LOCALAPPDATA": str(self.home / "AppData" / "Local")})
        env.start()
        self.addCleanup(env.stop)
        if Path.home().resolve() != self.home or not str(KIT.base()).startswith(str(self.tmp)):
            self.fail(f"test home not isolated: Path.home() {Path.home()}, kit base {KIT.base()}")
        KIT.LOG = None

    def patch(self, target, value=None):
        p = mock.patch.object(KIT, target, value) if isinstance(target, str) else target
        p.start()
        self.addCleanup(p.stop)


class RemovalTest(unittest.TestCase):
    def test_no_global_records_code(self):
        for name in ("records_step", "records_check", "records_command", "server_remove", "rehearse_command",
                     "windows_client", "linux_client", "cmdkey_users", "sudo", "SHARE_HOST", "RECORDS_COMMANDS"):
            self.assertFalse(hasattr(KIT, name), name)
        for text in ("GLOBAL RECORDS", "Connect_Records", "records-", "cmdkey", "smbpasswd", "ufw", "fstab",
                     '"sudo"', "/7"):
            self.assertNotIn(text, SOURCE, text)

    def test_usage_lists_three_commands(self):
        for argv in (["records"], ["records-disconnect"], ["records-server-remove"], ["records-rehearse"], []):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(KIT.main(argv), 2)
            self.assertEqual(buf.getvalue().strip(), "usage: age_kit.py install | uninstall | check <session_id>")

    def test_wrappers(self):
        helper = hashlib.sha256((HERE / "kit" / "age_kit.py").read_bytes()).hexdigest()
        kit = HERE / "kit"
        self.assertEqual(sorted(p.name for p in kit.iterdir()),
                         ["Install_AGE.bat", "Install_AGE.sh", "README.md", "SEN05_AGE_White_Paper.html", "SHA256SUMS",
                          "Uninstall_AGE.bat", "Uninstall_AGE.sh", "age_kit.py"])
        for name in ("Install_AGE.bat", "Install_AGE.sh", "Uninstall_AGE.bat", "Uninstall_AGE.sh"):
            text = (kit / name).read_text(encoding="utf-8")
            self.assertEqual(text.count(helper), 1, name)
            self.assertNotIn("step 7", text, name)
            self.assertNotIn("Global Records", text, name)
            if name.endswith(".bat"):
                compile(text.split("\n", 1)[1], name, "exec")             # the Python part after line 1

    def test_documents_name_no_share(self):
        for name in ("README.md", "SEN05_AGE_White_Paper.html"):
            text = (HERE / "kit" / name).read_text(encoding="utf-8")
            for word in ("Connect_Records", "cmdkey", "sen05_records", "Samba", "smbpasswd", "GLOBAL RECORDS",
                         "Global Records", "records-", "b3de5eb", "AGE 1.5", "AGE 1.6", "v1.5", "v1.6"):
                self.assertNotIn(word, text, f"{name}: {word}")


@unittest.skipIf(PKG_DIR is None, "needs the folder with the 2.5 package zip")
class TextsTest(unittest.TestCase):
    """The role and part texts of the helper follow governance 2.5."""

    def test_helper_texts(self):
        self.assertEqual(KIT.VERSION, "2.5")
        self.assertIn("for part in (1, 2, 3, 4, 5, 6):", SOURCE)
        self.assertIn("characters in parts 1-6", SOURCE)
        self.assertIn('"-p", "ROLE: PA"', SOURCE)
        self.assertIn('".part5", ".part6"', SOURCE)
        for text in ("ROLE: SA", "ROLE: MA", "ROLE: IE", "parts 1-4", "(1, 2, 3, 4):", "1.6"):
            self.assertNotIn(text, SOURCE, text)

    def test_readme_texts(self):
        text = (HERE / "kit" / "README.md").read_text(encoding="utf-8")
        for word in ("ROLE: PA", "ROLE: PM", "AGE 2.5 installation kit", "AGE_Install_Kit_v2.5", KIT.ZIP_NAME, KIT.ZIP_SHA,
                     KIT.MANIFEST_SHA, KIT.COMMIT, "framework 2.5"):
            self.assertIn(word, text, word)
        for word in ("ROLE: SA", "ROLE: MA", "ROLE: IE", "MA-AGE", "Global Records", "1.6", "English and Vietnamese"):
            self.assertNotIn(word, text, word)

    def test_white_paper_differs_from_the_design_only_in_the_listed_placeholders(self):
        design = (HERE.parents[2] / "design" / "governance-2.5" / "SEN05_AGE_White_Paper.html").read_text(encoding="utf-8")
        kit = (HERE / "kit" / "SEN05_AGE_White_Paper.html").read_text(encoding="utf-8")
        listed = re.compile(r"&lt;(?:commit|digest|commit phát hành|ghi khi phát hành|đo: [^&]*)&gt;")
        self.assertIsNone(listed.search(kit), "a listed placeholder remains")
        d_lines, k_lines = design.split("\n"), kit.split("\n")
        self.assertEqual(len(d_lines), len(k_lines))
        changed = 0
        for d, k in zip(d_lines, k_lines):
            if d == k:
                continue
            changed += 1
            parts = listed.split(d)
            self.assertGreater(len(parts), 1, f"a line changed without a listed placeholder: {d[:100]}")
            pattern = ".+?".join(re.escape(x) for x in parts)
            self.assertIsNotNone(re.fullmatch(pattern, k), f"changed beyond the placeholders: {k[:100]}")
        self.assertGreater(changed, 10)
        self.assertEqual(kit.count("Tri thức dự án chỉ ở một nơi"), 1)       # the 2.5 principle is stated once (PA R1)
        measured = json.loads((HERE / "measured.json").read_text(encoding="utf-8"))
        self.assertEqual(set(measured), set(re.findall(r"&lt;đo: ([^&]*)&gt;", design)))        # every measured value is used
        for value in measured.values():
            self.assertIn(str(value), kit)


@unittest.skipIf(PKG_DIR is None, "needs the folder with the 2.5 package zip")
class PackageTest(unittest.TestCase):
    def test_constants_match_the_package(self):
        zip_path = PKG_DIR / KIT.ZIP_NAME
        self.assertEqual(hashlib.sha256(zip_path.read_bytes()).hexdigest(), KIT.ZIP_SHA)
        with zipfile.ZipFile(zip_path) as z:
            raw = z.read("MANIFEST.json")
        self.assertEqual(hashlib.sha256(raw).hexdigest(), KIT.MANIFEST_SHA)
        manifest = json.loads(raw)
        self.assertEqual(manifest["source_commit"], KIT.COMMIT)
        self.assertEqual(manifest["framework"], KIT.VERSION)
        self.assertEqual(KIT.ZIP_NAME, f"sen05_age-{KIT.VERSION}-{KIT.COMMIT[:7]}.zip")


@unittest.skipIf(PKG_DIR is None, "needs the folder with the 2.5 package zip")
class InstallIntegrationTest(Base):
    """install() and uninstall() for real, into the temporary HOME; nothing asks for a password or sudo."""

    def test_install_then_uninstall(self):
        kit = self.tmp / "kit"
        kit.mkdir()
        shutil.copy2(PKG_DIR / KIT.ZIP_NAME, kit / KIT.ZIP_NAME)
        self.patch("HERE", kit)
        self.patch("no_claude", lambda: None)
        asked = []
        self.patch(mock.patch("builtins.input", lambda prompt="": asked.append(prompt) or "YES"))
        settings = self.home / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text('{"theme": "dark"}\n', encoding="utf-8")
        before = settings.read_bytes()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            KIT.install()
        text = buf.getvalue()
        self.assertEqual(text.count(f"INSTALL OK: AGE 2.5 ({KIT.COMMIT[:7]})"), 1, text[-1500:])
        self.assertEqual(re.findall(r"== (\d)/(\d) ", text), [(str(i), "6") for i in range(1, 7)])
        self.assertNotIn("GLOBAL RECORDS", text)
        self.assertTrue(text.rstrip().endswith("4. Work."), text[-300:])
        self.assertIn("send a message that contains only ROLE: PA or ROLE: PM.", text)
        self.assertNotIn("ROLE: SA", text)
        self.assertEqual(asked, [])                                          # install asks nothing
        current = KIT.base() / "current"
        self.assertEqual(json.loads((current / "MANIFEST.json").read_text())["framework"], "2.5")
        installed = json.loads(settings.read_text())["hooks"]
        self.assertEqual([len(g["hooks"]) for g in installed["SessionStart"]], [6])
        self.assertEqual([len(g["hooks"]) for g in installed["UserPromptSubmit"]], [7])
        self.assertEqual(len(installed["PreToolUse"]), 1)
        self.assertEqual([p for p in KIT.base().rglob("*") if p.name == "__pycache__" or p.suffix == ".pyc"], [])
        audit = sorted((self.home / "sen05_age_audit").glob("install_*"))
        self.assertEqual(len(audit), 1)
        self.assertIn("check <your session id", (audit[0] / "ACCEPTANCE_MESSAGE.txt").read_text())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            KIT.uninstall()
        text = buf.getvalue()
        self.assertIn("UNINSTALL OK", text)
        self.assertIn("Kept on purpose: the audit folder, Local Records, catchup.md and every workspace.", text)
        self.assertFalse(current.exists())
        self.assertEqual(settings.read_bytes(), before)


if __name__ == "__main__":
    unittest.main(verbosity=1)
