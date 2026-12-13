"""Build AGE_Install_Kit_v1.5.zip deterministically (DEC-20261209-012), with the method of DEC-20261209-009.

Usage:  python3 -I records/evidence/DEC-20261209-012/build_kit.py <package zip> <output folder>
Writes the six wrappers into records/evidence/DEC-20261209-012/kit/ (from the 1.4 wrappers of DEC-20261209-009, with
the SHA-256 of the 1.5 age_kit.py), SHA256SUMS beside them, and the kit zip into the output folder.
Zip: top folder AGE_Install_Kit_v1.5/, fixed time 2026-12-09 00:00:00, deflate, Unix mode 0644 (.sh 0755).
Standard library only.
"""
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE / "kit"
OLD = HERE.parent / "DEC-20261209-009" / "kit"
TOP = "AGE_Install_Kit_v1.5"
OLD_SHA = "4af55a1bf33c31efee338fca9c0431f9370751fd8367672e8e522000c47a2da9"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def edit(text: str, pairs) -> str:
    for old, new in pairs:
        assert text.count(old) == 1, (old[:60], text.count(old))
        text = text.replace(old, new)
    return text


def main(package: Path, out: Path) -> None:
    helper_sha = sha((KIT / "age_kit.py").read_bytes())
    wrappers = {}
    for name in ("Install_AGE.sh", "Uninstall_AGE.sh", "Install_AGE.bat", "Uninstall_AGE.bat"):
        wrappers[name] = edit((OLD / name).read_text(encoding="utf-8"), [(OLD_SHA, helper_sha)])
    wrappers["Install_AGE.sh"] = edit(wrappers["Install_AGE.sh"], [
        ("# Run: bash Install_AGE.sh   (from any folder; no sudo)",
         "# Run: bash Install_AGE.sh   (from any folder; sudo is asked only in step 7, after you confirm a listed change)")])
    wrappers["Install_AGE.bat"] = edit(wrappers["Install_AGE.bat"], [
        ("processes, keeps a copy of the user settings, rehearses in a temporary profile, installs and verifies. Standard library only.",
         "processes, keeps a copy of the user settings, rehearses in a temporary profile, installs and verifies, then connects\n"
         "and verifies the read-only Global Records (step 7). Standard library only.")])
    wrappers["Connect_Records.sh"] = edit(wrappers["Install_AGE.sh"], [
        ("# Install AGE for this Linux user.",
         "# Connect or re-check the read-only AGE Global Records for this Linux user (AGE must be installed)."),
        ("# Run: bash Install_AGE.sh   (from any folder; sudo is asked only in step 7, after you confirm a listed change)",
         "# Run: bash Connect_Records.sh   (from any folder; sudo is asked only after you confirm a listed change)"),
        ("then runs `age_kit.py install` with python3.", "then runs `age_kit.py records` with python3."),
        ('exec "$PY" -I "$DIR/age_kit.py" install', 'exec "$PY" -I "$DIR/age_kit.py" records')])
    wrappers["Connect_Records.bat"] = edit(wrappers["Install_AGE.bat"], [
        ('"""Install AGE for this Windows user. Double-click this file.',
         '"""Connect or re-check the read-only AGE Global Records for this Windows user. Double-click this file.'),
        ("`age_kit.py install`. That checks the prerequisites, the package checksum, the environment and running Claude\n"
         "processes, keeps a copy of the user settings, rehearses in a temporary profile, installs and verifies, then connects\n"
         "and verifies the read-only Global Records (step 7). Standard library only.",
         "`age_kit.py records`. That uses an existing stored credential of the read account or, after you type YES, lets\n"
         "cmdkey ask for its password, then verifies read-only access. AGE must be installed. Standard library only."),
        ('[sys.executable, "-I", str(helper), "install"]', '[sys.executable, "-I", str(helper), "records"]')])
    for name, text in wrappers.items():
        (KIT / name).write_text(text, encoding="utf-8", newline="")
        if name.endswith(".sh"):
            (KIT / name).chmod(0o755)
    shutil.copy2(package, KIT / package.name)
    order = ["Install_AGE.bat", "Uninstall_AGE.bat", "Connect_Records.bat", "Install_AGE.sh", "Uninstall_AGE.sh",
             "Connect_Records.sh", "age_kit.py", "README.md", "SEN05_AGE_White_Paper.html"]
    sums = "".join(f"{sha((KIT / n).read_bytes())}  {n}\n" for n in order + [package.name])
    (KIT / "SHA256SUMS").write_text(sums, encoding="utf-8")
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{TOP}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for name in order + ["SHA256SUMS", package.name]:
            info = zipfile.ZipInfo(f"{TOP}/{name}", date_time=(2026, 12, 9, 0, 0, 0))
            info.create_system, info.compress_type = 3, zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            z.writestr(info, (KIT / name).read_bytes())
    (KIT / package.name).unlink()                       # the package stays outside the repository
    print(f"age_kit.py {helper_sha}\n{target} {sha(target.read_bytes())}")
    print(sums, end="")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
