"""Regression test (DEC-20261209-012, 2026-12-10): the kit must not write bytecode into the installed release.

Usage (on OG8):  python3 -I -B records/evidence/DEC-20261209-012/test_bytecode_regression.py <kit zip>

Isolated, with real behaviour (no mock): a temporary folder is HOME, USERPROFILE and LOCALAPPDATA of every child
process. The kit zip is extracted there and its package is installed by the package's own installer. Then
`age_kit.py records` runs as the wrappers run it (python3 -I, as a script), so runtime() imports the installed
age.py. On OG8 the temporary HOME has no AGE repository, so the records step stops at detection ("primary ...
missing"): no sudo, no system change. Pass: no __pycache__ or .pyc under the installed release, `age.py verify` OK.
The real installation, user settings and audit folder are fingerprinted before and after.
Exit 0 = PASS, 1 = FAIL, 2 = test not valid here.
"""
import hashlib
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REAL_HOME = Path(os.path.expanduser("~"))
REAL_BASE = REAL_HOME / ".local" / "share" / "sen05_age"


def fingerprint() -> dict:
    files = sorted(p for p in REAL_BASE.rglob("*") if p.is_file() and "state" not in p.relative_to(REAL_BASE).parts[:1])
    result = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    settings = REAL_HOME / ".claude" / "settings.json"
    result["settings"] = hashlib.sha256(settings.read_bytes()).hexdigest() if settings.is_file() else None
    audit = REAL_HOME / "sen05_age_audit"
    result["audit entries"] = sorted(p.name for p in audit.iterdir()) if audit.is_dir() else None
    return result


def run(cmd, env, cwd):
    return subprocess.run(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=180)


def bytecode(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.name == "__pycache__" or p.suffix == ".pyc")


def main(kit_zip: Path) -> int:
    if socket.gethostname() != "vm-og":
        print("NOT VALID: run on OG8 (vm-og), where detection stops without a repository")
        return 2
    before = fingerprint()
    tmp = Path(tempfile.mkdtemp(prefix="age_bytecode_"))
    try:
        home = tmp / "home"
        (home / ".claude").mkdir(parents=True)
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "LOCALAPPDATA": str(tmp / "local")}
        with zipfile.ZipFile(kit_zip) as z:
            z.extractall(tmp / "kit")
        kit = tmp / "kit" / "AGE_Install_Kit_v1.5"
        helper = (kit / "age_kit.py").read_text(encoding="utf-8")
        const = {k: re.search(rf'(?m)^{k} = "([^"]+)"', helper).group(1)
                 for k in ("ZIP_NAME", "ZIP_SHA", "MANIFEST_SHA", "COMMIT")}
        print(f"kit {hashlib.sha256(kit_zip.read_bytes()).hexdigest()}; age_kit.py "
              f"{hashlib.sha256(helper.encode('utf-8')).hexdigest()}; python {sys.version.split()[0]}")
        with zipfile.ZipFile(kit / const["ZIP_NAME"]) as z:
            z.extractall(tmp / "pkg")
        r = run([sys.executable, "-I", str(tmp / "pkg" / "age.py"), "install", str(kit / const["ZIP_NAME"]),
                 const["ZIP_SHA"], const["MANIFEST_SHA"], const["COMMIT"]], env, tmp / "pkg")
        base = home / ".local" / "share" / "sen05_age"
        if r.returncode != 0 or not (base / "current" / "age.py").is_file():
            print(f"NOT VALID: package install failed: {(r.stdout + r.stderr)[-500:]}")
            return 2
        pre = bytecode(base)
        r = run([sys.executable, "-I", str(kit / "age_kit.py"), "records"], env, kit)
        detected = "OG8 is the AGE primary in the registry, but" in r.stdout
        print(f"age_kit.py records: exit {r.returncode}; runtime imported (detection line present): {detected}")
        if not detected:
            print(f"NOT VALID: detection did not run as expected:\n{(r.stdout + r.stderr)[-800:]}")
            return 2
        post = bytecode(base)
        v = run([sys.executable, "-I", str(base / "current" / "age.py"), "verify"], env, tmp)
        verify_ok = v.returncode == 0 and v.stdout.strip().endswith("OK")
        kit_pyc = bytecode(kit)
        print(f"bytecode in the installed release before: {pre or 'none'}; after: {post or 'none'}")
        print(f"bytecode in the kit folder: {kit_pyc or 'none'}")
        print(f"age.py verify after the import: {'OK' if verify_ok else 'FAIL: ' + (v.stdout + v.stderr).strip()[-300:]}")
        passed = not pre and not post and verify_ok
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    after = fingerprint()
    changed = [k for k in before if before[k] != after.get(k)] + [k for k in after if k not in before]
    print(f"real installation, settings and audit folder unchanged: {'yes' if not changed else 'NO ' + str(changed)}")
    passed = passed and not changed
    print("RESULT: " + ("PASS" if passed else "FAIL"))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve()))
