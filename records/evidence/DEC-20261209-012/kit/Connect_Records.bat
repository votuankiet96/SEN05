@echo off & setlocal & (where py >nul 2>nul || (echo STOPPED: the Python launcher "py" was not found. Install Python 3.9 or newer for this Windows user, then run again.& echo.& pause & exit /b 1)) & py -3 -I -x "%~f0" "%~dp0." & echo.& pause & exit /b
"""Connect or re-check the read-only AGE Global Records for this Windows user. Double-click this file.

Line 1 is a Windows batch command: it checks that the Python launcher "py" exists, runs the rest of this file as
Python (`py -x` skips line 1) with the folder of this file (%~dp0), keeps the window open, and exits. Nothing here
depends on where the folder is.

The Python part checks age_kit.py (next to this file) against its approved SHA-256 and runs
`age_kit.py records`. That uses an existing stored credential of the read account or, after you type YES, lets
cmdkey ask for its password, then verifies read-only access. AGE must be installed. Standard library only.
"""
import hashlib
import subprocess
import sys
from pathlib import Path

HELPER_SHA = "7d2d696f3203dc4c7c9fc3cd87a3b276377e59577dcca1e4e60036a60bc92640"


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
    return subprocess.run([sys.executable, "-I", str(helper), "records"], cwd=folder).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
