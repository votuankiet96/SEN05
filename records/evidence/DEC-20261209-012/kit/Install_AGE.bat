@echo off & setlocal & (where py >nul 2>nul || (echo STOPPED: the Python launcher "py" was not found. Install Python 3.9 or newer for this Windows user, then run again.& echo.& pause & exit /b 1)) & py -3 -I -x "%~f0" "%~dp0." & echo.& pause & exit /b
"""Install AGE for this Windows user. Double-click this file.

Line 1 is a Windows batch command: it checks that the Python launcher "py" exists, runs the rest of this file as
Python (`py -x` skips line 1) with the folder of this file (%~dp0), keeps the window open, and exits. Nothing here
depends on where the folder is.

The Python part checks age_kit.py (next to this file) against its approved SHA-256 and runs
`age_kit.py install`. That checks the prerequisites, the package checksum, the environment and running Claude
processes, keeps a copy of the user settings, rehearses in a temporary profile, installs and verifies, then connects
and verifies the read-only Global Records (step 7). Standard library only.
"""
import hashlib
import subprocess
import sys
from pathlib import Path

HELPER_SHA = "214b9b6631c5aedc34f9c7663c72035ded12144b64eedfc59cbda26149a13cde"


def main(argv):
    folder = Path(argv[0]).resolve() if argv else Path(sys.argv[0]).resolve().parent
    helper = folder / "age_kit.py"
    if not helper.is_file():
        print(f"STOPPED: age_kit.py is missing in {folder}; extract the whole kit zip, then run again.")
        return 1
    if hashlib.sha256(helper.read_bytes()).hexdigest() != HELPER_SHA:
        print(f"STOPPED: {helper} differs from the approved SHA-256 {HELPER_SHA}; download the kit again.")
        return 1
    sys.stdout.flush()
    return subprocess.run([sys.executable, "-I", str(helper), "install"], cwd=folder).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
