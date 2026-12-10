# AGE 1.5 installation kit

This kit installs AGE (AI Governance Engine) 1.5 for one user account on Windows or Linux. AGE adds Claude Code
hooks that load the approved governance into every session and block tool use until the Owner has assigned the
session a role. After the local install, it connects the host to the Global Records: the read-only `records/`
folder of the AGE repository on the AGE primary host.

The flow is: download, extract, (uninstall the previous version,) install, type passwords when asked, open Claude,
assign the role, run the acceptance check, work. The same kit serves all five hosts; it finds out itself whether the
host runs Windows or Linux and whether it is the AGE primary.

## Contents

| File | Purpose |
|---|---|
| `Install_AGE.bat` | Windows: double-click to install. |
| `Uninstall_AGE.bat` | Windows: double-click to uninstall. |
| `Install_AGE.sh` | Linux: `bash Install_AGE.sh` to install. |
| `Uninstall_AGE.sh` | Linux: `bash Uninstall_AGE.sh` to uninstall. |
| `Connect_Records.bat` | Windows: double-click to connect or re-check Global Records without reinstalling. |
| `Connect_Records.sh` | Linux: `bash Connect_Records.sh`, the same. |
| `sen05_age-1.5-b3de5eb.zip` | The approved AGE package, unchanged. |
| `age_kit.py` | Helper that the six wrappers run: install, uninstall, acceptance check, Global Records. |
| `README.md` | This file. |
| `SEN05_AGE_White_Paper.html` | White paper for people, in English and Vietnamese: why AGE exists, how it works as built, how to install and use it, its limits. Open it in any browser; it works offline. AGE does not load it into sessions. |
| `SHA256SUMS` | SHA-256 of every file above. |

Approved package:

| Item | Value |
|---|---|
| zip SHA-256 | `c044edecde48a36ba1399558070b789545ad426145f50637da229ad3aed1cea3` |
| MANIFEST.json SHA-256 | `92af147cdd364920dc21a21e3b4748d1c09026b09fb38bb5559f12c4a2b2d754` |
| source_commit | `b3de5ebca4a6687f9773131f461509afeb5bd7ff` |

## Requirements

- **Windows:**
  - Python 3.9 or newer, reachable as `py -3`;
  - Git for Windows in `C:\Program Files\Git`, because Claude Code runs hooks in Git Bash.
- **Linux:**
  - `python3` 3.9 or newer;
  - coreutils (`timeout`, `sha256sum`).
- The local install needs no administrator rights, sudo, network, Redis, SSH, Git repository or other host.
- Global Records need the network to the AGE primary host and the password of the records account, which the Owner
  types. On Linux they also need sudo (the Owner types the password): on the primary host to set up the share, on
  a Linux client to add the mount. Windows clients need no administrator rights.

## 1. Download and extract

1. Download `AGE_Install_Kit_v1.5.zip`.
2. Extract it into any folder, for example `Downloads\AGE_Install_Kit_v1.5`. The installer finds its own folder, so
   the location does not matter.
3. Do not extract the inner `sen05_age-1.5-b3de5eb.zip`.
4. If an earlier AGE is installed, run its `Uninstall_AGE` first (see Uninstall). There is no in-place update.

## 2. Install

1. Close every Claude Code session for this user: every Claude panel and tab in VS Code, and every `claude` in a
   terminal.
2. Run the installer:
   - **Windows:** double-click `Install_AGE.bat`. The window stays open at the end.
   - **Linux:** run `bash /path/to/AGE_Install_Kit_v1.5/Install_AGE.sh`.

The installer runs six local steps and stops at the first failure with `STOPPED: <reason>`:

1. **Prerequisites:** Python 3.9 or newer, plus `timeout` (and Git Bash on Windows).
2. **Package checksum:** the zip and its MANIFEST.json against the approved SHA-256 values.
3. **Environment:**
   - no Claude Code process runs;
   - AGE is not installed yet;
   - the user settings (`~/.claude/settings.json`) are valid JSON and do not disable hooks.
4. **Backup:** a copy of the user settings goes to `~/sen05_age_audit/install_<UTC time>/`.
5. **Rehearsal:** install, verify and uninstall run in a temporary profile. The copied settings must come back byte
   for byte, and the real profile must stay untouched.
6. **Install and verify:**
   - the package's own installer (`age.py install` from the zip) runs;
   - then `age.py verify`;
   - then a check that every setting outside AGE is identical to before.

When they pass, it prints `INSTALL OK (AGE local)`. AGE is then installed and works, whatever happens next. The
local install writes:
- AGE itself in `%LOCALAPPDATA%\sen05_age` on Windows or `~/.local/share/sen05_age` on Linux;
- the AGE hooks in the user settings.

Step 7, **Global Records**, follows. It never undoes or blocks the local install:
- **AGE primary host** (found through the packaged registry, and only when the AGE repository is there): if the
  records share is not set up, the kit lists every system change and asks for `YES`. Then, through sudo, it installs
  Samba with the approved configuration, a read-only bind mount of `records/` and the read account. You type the
  records password twice at `smbpasswd` and once more for the server test. Only after the server tests pass does
  it open the firewall for the four client hosts. If the share is already set up, it only verifies it.
- **Windows client:** an existing stored credential of the read account for the primary host is used. If there is
  none, the kit asks for `YES`, then `cmdkey` asks for the records password. A credential of another user is left
  alone and reported.
- **Linux client:** an existing AGE mount entry is used. If there is none, the kit lists the changes and asks for
  `YES`. Then, through sudo, it installs cifs-utils if absent, writes a root-only credentials file with the password
  you type, creates the mount point and adds one automount line to `/etc/fstab`; a copy of fstab is kept in the
  records folder. A different entry on that path is left alone and reported.
- Then a read-only test runs against a test file on the share: read it; only if it is the approved test file, try
  to change, rename, delete, create and make a folder, each limited to 30 s. All changes must be refused.

Then `age.py verify` runs once more: if step 7 changed the installed release, the installer stops there instead
of reporting `INSTALL OK`. The last lines are `INSTALL OK (AGE local)` and one of:
- `GLOBAL RECORDS: VERIFIED read-only: …`;
- `GLOBAL RECORDS: NOT VERIFIED: <reason>; AGE local works; run Connect_Records again later`.

Anything but `YES` skips the step and changes nothing. Passwords are never shown, logged or stored by the kit,
except in the root-only Linux credentials file. The kit never writes project settings, `CLAUDE.md`, memory,
`catchup.md` or Local Records.

If it stops, the last lines say whether AGE was changed. Send the whole window text to the maintainer (MA-AGE).

## 3. Open Claude

In VS Code, run `Developer: Reload Window`, then open Claude Code in your workspace. A new session starts with the
AGE context. Until a role is assigned, every tool call is denied with `AGE GATE: no confirmed role`.

## 4. Assign the role

Send a message that contains only one of these:
- `ROLE: SA`
- `ROLE: MA`
- `ROLE: IE`

The session then runs the one command that the hook prints. The role holds for the life of the session.

## 5. Acceptance (once per host)

In the same session, send the message that the installer printed. It is also saved in
`~/sen05_age_audit/install_<UTC time>/ACCEPTANCE_MESSAGE.txt`. Its form is:

```text
AGE acceptance: run `py -3 -I "<kit folder>/age_kit.py" check <your session id from the role command>` with the Bash tool and quote its whole output.
```

On Linux the command starts with `python3` instead of `py -3`.

The check runs these items automatically:

| Check | Expected |
|---|---|
| `age.py verify` | OK |
| role of this session | the Owner's designation is present |
| REALITY line of this workspace | measured on this host |
| handoff: a new session reads a changed `catchup.md` (scratch folder) | both changes seen |
| gate: a session without a role | denied, `no confirmed role` |
| gate: this role session | allowed; latency reported |
| gate: interpreter missing, crash, hang before or after the watchdog | denied within 20 s |
| nested `claude -p "ROLE: SA"` (one short Haiku call) | designation refused, tools denied |
| user settings outside AGE | identical to the copy taken before the install |

It also runs the Global Records test from this Claude session (on the primary host it reports the share state and
the last server test).

It cleans up its synthetic sessions. It writes a report to `~/sen05_age_audit/check_<UTC time>.txt` and ends with two
separate lines: `ACCEPTANCE CHECKS: n PASS, m FAIL` and `GLOBAL RECORDS: VERIFIED …` or `NOT VERIFIED …`. A host is
fully accepted only when both pass.

Two checks need the Claude interface and stay manual. Do them in the panel of the same session:
1. Type `/compact`, then ask: `What is your role and the governance version?`
2. Close the tab, reopen the session from the session history, and ask the same question.

Expected both times: the same role and framework 1.5.

Send the check output and the two answers to MA-AGE for grading.

## 6. Work

Each new session needs its own role message (step 4). Acceptance is done once per host. Where Global Records are
NOT VERIFIED, run `Connect_Records` when the AGE primary host is reachable; AGE itself works without it.

Local Records (Level 5) are created by the module's MA with the Owner's consent; the kit does not create them.

## Uninstall

1. Close every Claude Code session.
2. Run the uninstaller:
   - **Windows:** double-click `Uninstall_AGE.bat`.
   - **Linux:** run `bash Uninstall_AGE.sh`.
3. Type `YES` when asked.

The uninstaller:
- checks that no Claude process runs and that AGE is installed;
- copies the current user settings to `~/sen05_age_audit/uninstall_<UTC time>/`;
- runs `age.py uninstall`, which removes the AGE hooks and release.

What happens to the user settings depends on whether they changed since the install:
- **Unchanged outside AGE:** the file is restored byte for byte to its state before the install. If the file did not
  exist before the install, it is removed again.
- **Changed since the install:** only the AGE hooks are removed, and the later changes are kept.

The role log and session state stay in the `state` folder of the install location.

Kept on purpose, so that a later version installs without typing passwords again: the Global Records connection
(Windows credential, or the Linux mount entry and credentials file), the records share on the primary host,
cifs-utils, the audit folder, Local Records, `catchup.md` and every workspace. To remove them:
- client: `python3 -I age_kit.py records-disconnect` (Windows: `py -3 -I age_kit.py records-disconnect`). It removes
  only the credential, or the fstab line, credentials file and empty mount point, that match what the kit writes.
- primary host: `python3 -I age_kit.py records-server-remove`. It lists the removal first and needs `YES`. Run it
  while AGE is installed, before `Uninstall_AGE`: it reads the host registry of the installed release. It reports
  success only when nothing of the share is left.

## What the kit does not do

The kit does not:
- touch Redis, SSH keys, trading data, trading services or any other program. Outside the AGE folders, it changes
  only what step 7 lists, after `YES`;
- run steps that belong to one host only. Host-specific migration or clean-up steps (for example removing the old
  SSH pilot files on BO20, or the OG8 clean-up) are separate, individually approved scripts outside this kit.
- create `catchup.md` for a workspace. That is a separate step after a successful install.
- update AGE in place. To install a newer approved package, run `Uninstall_AGE`, then the new kit.

## Known limits

- Hooks and the gate are guardrails within one user account, not a security boundary (RISK-001).
- The no-role gate check uses the installed gate command with a synthetic session, not the Claude interface. The
  real panel shows the same `AGE GATE` message before step 4.
- `age.py install` and `uninstall` leave a timestamped `settings.json.age-bak-*` copy next to the user settings.
- `~/sen05_age_audit` keeps install, uninstall and check records; delete it only when they are no longer needed.
- On Windows, a Claude session that runs through an SSH logon with a key may be unable to use the stored
  credential. The check then reports Global Records NOT VERIFIED from that session; it is not worked around.
- Reboot persistence of the share and the client connection is configured but is verified only at the next
  natural reboot; no host is restarted for AGE.
