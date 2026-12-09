@echo off & setlocal & (where py >nul 2>nul || (echo STOPPED: the Python launcher "py" was not found.& echo.& pause & exit /b 1)) & py -3 -I -x "%~f0" & echo.& pause & exit /b
"""BO20 only: remove the three SSH files of the old AGE pilot (condition of DEC-20261209-003). Double-click.

This is a host-specific step. It is not part of the universal AGE installation kit and does not need AGE.

Line 1 is a Windows batch command: it runs the rest of this file as Python (`py -x` skips line 1), keeps the window
open, and exits.

The script:
1. checks that this machine is VM-BO20 and that no Claude Code process runs;
2. confirms that the files belong only to the old AGE pilot and are no longer used:
   - the public key is labelled age-bo20-pilot;
   - it is not the backtest_system@BO20 key that OG8 accepts, which stays untouched;
   - the file names appear in no ssh config or Claude settings file;
   If any check fails, it stops before deleting anything.
3. records the key fingerprint (SHA256, as `ssh-keygen -lf` prints it) and the file list in
   ~/sen05_age_audit/bo20_ssh_pilot_<UTC time>/. The public key is recorded; the private key is never copied or read.
4. asks for YES, then deletes the three files and checks that they are gone.
Standard library only.
"""
import base64
import datetime
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

HOST = "VM-BO20"
PILOT_FILES = ("age_bo20_pilot", "age_bo20_pilot.pub", "known_hosts_age_pilot")
PILOT_COMMENT = "age-bo20-pilot"            # the key of the Phase 6 SSH pilot (AGE commit 497cd40)
BACKTEST_KEY_BODY = "AAAAC3NzaC1lZDI1NTE5AAAAIE3XwArXh339qOIhEr26nb9dPs09Igkm5C7dMxgTPghg"  # backtest_system@BO20, in use
ROBOTS_REL = "Documents/cAlgo/Sources/Robots"


class Stop(Exception):
    pass


def fingerprint(body: str) -> str:
    digest = hashlib.sha256(base64.b64decode(body, validate=True)).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def claude_running() -> str:
    if sys.platform == "win32":
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq claude.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True)
        return r.stdout.strip()[:500] if "claude.exe" in r.stdout.lower() else ""
    r = subprocess.run(["pgrep", "-af", "(^|/)claude( |$)"], capture_output=True, text=True)
    return r.stdout.strip()[:500]


def confirm_pilot(ssh: Path) -> dict:
    """The facts about the pilot files once they are confirmed as the unused AGE pilot files; Stop otherwise."""
    key, pub = ssh / "age_bo20_pilot", ssh / "age_bo20_pilot.pub"
    present = [n for n in PILOT_FILES if (ssh / n).exists()]
    facts = {"present": present}
    if not present:
        return facts
    if key.exists() and not pub.is_file():
        raise Stop("age_bo20_pilot has no .pub file, so it cannot be confirmed as the AGE pilot key")
    if pub.is_file():
        parts = pub.read_text(encoding="utf-8", errors="replace").split()
        if len(parts) < 3 or not parts[-1].startswith(PILOT_COMMENT):
            raise Stop(f"{pub} is not labelled {PILOT_COMMENT} (label: {parts[-1] if parts else 'none'})")
        if parts[1] == BACKTEST_KEY_BODY:
            raise Stop(f"{pub} is the backtest_system@BO20 key that OG8 accepts; it is in use")
        try:
            facts["fingerprint"] = f"{fingerprint(parts[1])} {parts[-1]} ({parts[0]})"
        except ValueError:
            raise Stop(f"{pub} does not hold a readable public key")
        facts["public_key"] = " ".join(parts)
    refs = []
    for f in (ssh / "config", Path.home() / ".claude" / "settings.json", Path.home() / ROBOTS_REL / ".claude" / "settings.json",
              Path.home() / ROBOTS_REL / ".claude" / "settings.local.json"):
        if f.is_file() and any(n in f.read_text(encoding="utf-8", errors="replace") for n in ("age_bo20_pilot", "known_hosts_age_pilot")):
            refs.append(str(f))
    if refs:
        raise Stop(f"the SSH pilot files are still referenced in: {', '.join(refs)}")
    return facts


def main() -> int:
    ssh = Path.home() / ".ssh"
    print("BO20: remove the SSH files of the old AGE pilot (DEC-20261209-003 condition)")
    try:
        if socket.gethostname().upper() != HOST:
            raise Stop(f"this machine is {socket.gethostname()}, not {HOST}")
        procs = claude_running()
        if procs:
            raise Stop(f"a Claude Code process is running; close every Claude session, then run again:\n{procs}")
        facts = confirm_pilot(ssh)
        if not facts["present"]:
            print("no SSH pilot files present: nothing to do")
            print("PILOT CLEAN-UP OK (nothing to remove)")
            return 0
        print(f"present in {ssh}: {', '.join(facts['present'])}")
        print(f"fingerprint: {facts.get('fingerprint', 'no public key')}")
        print(f"confirmed: labelled {PILOT_COMMENT}, not the backtest_system key that OG8 accepts, not referenced in "
              "ssh config or Claude settings (OG8 no longer accepts the pilot key)")
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        record = Path.home() / "sen05_age_audit" / f"bo20_ssh_pilot_{stamp}"
        record.mkdir(parents=True, exist_ok=True)
        facts.update({"host": socket.gethostname(), "recorded_at": stamp, "ssh_folder": str(ssh)})
        (record / "pilot_files.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")
        print(f"recorded: {record / 'pilot_files.json'}")
        try:
            answer = input("Type YES to delete these files: ").strip()
        except EOFError:
            answer = ""
        if answer != "YES":
            raise Stop("not confirmed (YES was not typed)")
        for name in facts["present"]:
            (ssh / name).unlink()
        left = [n for n in PILOT_FILES if (ssh / n).exists()]
        if left:
            raise Stop(f"still present after deletion: {', '.join(left)}")
        (record / "removed.txt").write_text("\n".join(facts["present"]) + "\n", encoding="utf-8")
        print(f"removed: {', '.join(facts['present'])}")
        print("PILOT CLEAN-UP OK")
        return 0
    except Stop as exc:
        print()
        print(f"STOPPED: {exc}")
        left = [n for n in PILOT_FILES if (ssh / n).exists()]
        print(f"Pilot files present now: {', '.join(left) or 'none'}. Send the text of this window to MA-AGE.")
        return 1
    except Exception as exc:  # noqa: BLE001
        print()
        print(f"STOPPED: unexpected error: {type(exc).__name__}: {exc}")
        left = [n for n in PILOT_FILES if (ssh / n).exists()]
        print(f"Pilot files present now: {', '.join(left) or 'none'}. Send the text of this window to MA-AGE.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
