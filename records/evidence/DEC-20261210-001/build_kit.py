"""Build AGE_Install_Kit_v1.6.zip deterministically (DEC-20261210-001), with the method of DEC-20261209-012.

Usage:  python3 -I records/evidence/DEC-20261210-001/build_kit.py <package zip> <output folder>
Writes the four wrappers into records/evidence/DEC-20261210-001/kit/ (from the 1.5 wrappers of DEC-20261209-012,
with the SHA-256 of the 1.6 age_kit.py and without the Global Records step), SHA256SUMS beside them, and the kit zip
into the output folder. Connect_Records is not part of kit 1.6.
Zip: top folder AGE_Install_Kit_v1.6/, fixed time 2026-12-10 00:00:00, deflate, Unix mode 0644 (.sh 0755).
Standard library only.
"""
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE / "kit"
OLD = HERE.parent / "DEC-20261209-012" / "kit"
TOP = "AGE_Install_Kit_v1.6"
OLD_SHA = "49d238b091b08044965f1d2a52bee6f5bb4e283eb69df33b2e72444a24e51e77"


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
        ("# Run: bash Install_AGE.sh   (from any folder; sudo is asked only in step 7, after you confirm a listed change)",
         "# Run: bash Install_AGE.sh   (from any folder; no sudo)")])
    wrappers["Install_AGE.bat"] = edit(wrappers["Install_AGE.bat"], [
        ("processes, keeps a copy of the user settings, rehearses in a temporary profile, installs and verifies, then connects\n"
         "and verifies the read-only Global Records (step 7). Standard library only.",
         "processes, keeps a copy of the user settings, rehearses in a temporary profile, installs and verifies. Standard\n"
         "library only.")])
    for name, text in wrappers.items():
        (KIT / name).write_text(text, encoding="utf-8", newline="")
        if name.endswith(".sh"):
            (KIT / name).chmod(0o755)
    shutil.copy2(package, KIT / package.name)
    order = ["Install_AGE.bat", "Uninstall_AGE.bat", "Install_AGE.sh", "Uninstall_AGE.sh", "age_kit.py", "README.md",
             "SEN05_AGE_White_Paper.html"]
    sums = "".join(f"{sha((KIT / n).read_bytes())}  {n}\n" for n in order + [package.name])
    (KIT / "SHA256SUMS").write_text(sums, encoding="utf-8")
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{TOP}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for name in order + ["SHA256SUMS", package.name]:
            info = zipfile.ZipInfo(f"{TOP}/{name}", date_time=(2026, 12, 10, 0, 0, 0))
            info.create_system, info.compress_type = 3, zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            z.writestr(info, (KIT / name).read_bytes())
    (KIT / package.name).unlink()                       # the package stays outside the repository
    print(f"age_kit.py {helper_sha}\n{target} {sha(target.read_bytes())}")
    print(sums, end="")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
