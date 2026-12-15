"""Build AGE_Install_Kit_v2.5.zip deterministically (TASK-AGE-20261215-001, W5), by the method of TASK-20261213-001.

Usage:  python3 -I -B records/evidence/TASK-AGE-20261215-001/build_kit.py <package zip> <output folder>
Reads the 2.0 kit files of records/evidence/TASK-20261213-001/kit/ and writes the 2.5 kit into
records/evidence/TASK-AGE-20261215-001/kit/: age_kit.py (version and package constants only), README.md, the four wrappers (the
SHA-256 of age_kit.py replaced) and the white paper (design/governance-2.5/SEN05_AGE_White_Paper.html with its placeholders filled by the function of the
2.0 builder, which is reused, not copied, from the values of measured.json). SHA256SUMS is written beside them and the kit zip into the output folder.
Zip: top folder AGE_Install_Kit_v2.5/, fixed time 2026-12-15 00:00:00, deflate, Unix mode 0644 (.sh 0755). Standard library only.
"""
import importlib.util
import json
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
KIT = HERE / "kit"
OLD = ROOT / "records" / "evidence" / "TASK-20261213-001" / "kit"
TOP = "AGE_Install_Kit_v2.5"
MEASURED = HERE / "measured.json"
WHITE_PAPER = ROOT / "design" / "governance-2.5" / "SEN05_AGE_White_Paper.html"     # the 2.0 design file stays as released

spec = importlib.util.spec_from_file_location("build_kit_v20", ROOT / "records" / "evidence" / "TASK-20261213-001" / "build_kit.py")
v20 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v20)
v20.WHITE_PAPER = WHITE_PAPER                  # the 2.0 function fills the placeholders of the 2.5 design file
sha, edit = v20.sha, v20.edit
OLD_ZIP, OLD_ZIP_SHA = "sen05_age-2.0-2977c61.zip", "26aecaa074b7e485ebc6b044c5ce4da7b2905b0f098cffc157fc49ef50ce79fd"
OLD_MANIFEST = "0997f6a4763f4e80a71298c1c297906a7807b37f6633eb2fe64c058819427f06"
OLD_COMMIT = "2977c6187249734ec587af52cc0ff6b63c709c2b"


def kit_helper(zip_name: str, zip_sha: str, manifest_sha: str, commit: str) -> str:
    return edit((OLD / "age_kit.py").read_text(encoding="utf-8"), [
        ('VERSION = "2.0"', 'VERSION = "2.5"'),
        (f'ZIP_NAME = "{OLD_ZIP}"', f'ZIP_NAME = "{zip_name}"'),
        (f'ZIP_SHA = "{OLD_ZIP_SHA}"', f'ZIP_SHA = "{zip_sha}"'),
        (f'MANIFEST_SHA = "{OLD_MANIFEST}"', f'MANIFEST_SHA = "{manifest_sha}"'),
        (f'COMMIT = "{OLD_COMMIT}"', f'COMMIT = "{commit}"'),
    ])


def readme(zip_name: str, zip_sha: str, manifest_sha: str, commit: str) -> str:
    return edit((OLD / "README.md").read_text(encoding="utf-8"), [
        ("# AGE 2.0 installation kit", "# AGE 2.5 installation kit"),
        ("(AI Governance Engine) 2.0 for one user account", "(AI Governance Engine) 2.5 for one user account"),
        (f"`{OLD_ZIP}` | The approved AGE package, unchanged.", f"`{zip_name}` | The approved AGE package, unchanged."),
        (f"`{OLD_ZIP_SHA}`", f"`{zip_sha}`"),
        (f"`{OLD_MANIFEST}`", f"`{manifest_sha}`"),
        (f"`{OLD_COMMIT}`", f"`{commit}`"),
        ("1. Download `AGE_Install_Kit_v2.0.zip`.", "1. Download `AGE_Install_Kit_v2.5.zip`."),
        ("for example `Downloads\\AGE_Install_Kit_v2.0`.", "for example `Downloads\\AGE_Install_Kit_v2.5`."),
        (f"3. Do not extract the inner `{OLD_ZIP}`.", f"3. Do not extract the inner `{zip_name}`."),
        ("run `bash /path/to/AGE_Install_Kit_v2.0/Install_AGE.sh`.", "run `bash /path/to/AGE_Install_Kit_v2.5/Install_AGE.sh`."),
        ("Expected both times: the same role and framework 2.0.", "Expected both times: the same role and framework 2.5."),
    ])


def main(package: Path, out: Path) -> None:
    with zipfile.ZipFile(package) as z:
        raw = z.read("MANIFEST.json")
    manifest = json.loads(raw)
    commit, zip_sha, manifest_sha = manifest["source_commit"], sha(package.read_bytes()), sha(raw)
    assert package.name == f"sen05_age-{manifest['framework']}-{commit[:7]}.zip", package.name
    assert manifest["framework"] == "2.5", manifest["framework"]
    measured = json.loads(MEASURED.read_text(encoding="utf-8"))
    KIT.mkdir(exist_ok=True)
    helper = kit_helper(package.name, zip_sha, manifest_sha, commit)
    (KIT / "age_kit.py").write_text(helper, encoding="utf-8", newline="")
    helper_sha, old_helper_sha = sha(helper.encode("utf-8")), sha((OLD / "age_kit.py").read_bytes())
    (KIT / "README.md").write_text(readme(package.name, zip_sha, manifest_sha, commit), encoding="utf-8", newline="")
    (KIT / "SEN05_AGE_White_Paper.html").write_text(v20.white_paper(measured, commit[:7], commit, zip_sha, manifest_sha),
                                                    encoding="utf-8", newline="")
    for name in ("Install_AGE.sh", "Uninstall_AGE.sh", "Install_AGE.bat", "Uninstall_AGE.bat"):
        text = edit((OLD / name).read_text(encoding="utf-8"), [(old_helper_sha, helper_sha)])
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
            info = zipfile.ZipInfo(f"{TOP}/{name}", date_time=(2026, 12, 15, 0, 0, 0))
            info.create_system, info.compress_type = 3, zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            z.writestr(info, (KIT / name).read_bytes())
    (KIT / package.name).unlink()                       # the package stays outside the repository
    print(f"age_kit.py {helper_sha}\n{target} {sha(target.read_bytes())}")
    print(sums, end="")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
