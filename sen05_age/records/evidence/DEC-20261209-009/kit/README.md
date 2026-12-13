# AGE 1.4 installation kit

This kit installs AGE (AI Governance Engine) 1.4 for one user account on Windows or Linux. AGE adds Claude Code
hooks that load the approved governance into every session and block tool use until the Owner has assigned the
session a role.

The flow is: download, extract, install, open Claude, assign the role, work.

## Contents

| File | Purpose |
|---|---|
| `Install_AGE.bat` | Windows: double-click to install. |
| `Uninstall_AGE.bat` | Windows: double-click to uninstall. |
| `Install_AGE.sh` | Linux: `bash Install_AGE.sh` to install. |
| `Uninstall_AGE.sh` | Linux: `bash Uninstall_AGE.sh` to uninstall. |
| `sen05_age-1.4-69618a9.zip` | The approved AGE package, unchanged. |
| `age_kit.py` | Helper that the four wrappers run: install, uninstall, acceptance check. |
| `README.md` | This file. |
| `SEN05_AGE_White_Paper.html` | White paper for people, in English and Vietnamese: why AGE exists, how it works as built, how to install and use it, its limits. Open it in any browser; it works offline. AGE does not load it into sessions. |
| `SHA256SUMS` | SHA-256 of every file above. |

Approved package:

| Item | Value |
|---|---|
| zip SHA-256 | `a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888` |
| MANIFEST.json SHA-256 | `319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446` |
| source_commit | `69618a9a180bf8ae5baf5bf70e40c826e14c18c4` |

## Requirements

- **Windows:**
  - Python 3.9 or newer, reachable as `py -3`;
  - Git for Windows in `C:\Program Files\Git`, because Claude Code runs hooks in Git Bash.
- **Linux:**
  - `python3` 3.9 or newer;
  - coreutils (`timeout`, `sha256sum`).
- No administrator rights or sudo.
- No network, Redis, SSH, Git repository or other host.

## 1. Download and extract

1. Download `AGE_Install_Kit_v1.4.zip`.
2. Extract it into any folder, for example `Downloads\AGE_Install_Kit_v1.4`. The installer finds its own folder, so
   the location does not matter.
3. Do not extract the inner `sen05_age-1.4-69618a9.zip`.

## 2. Install

1. Close every Claude Code session for this user: every Claude panel and tab in VS Code, and every `claude` in a
   terminal.
2. Run the installer:
   - **Windows:** double-click `Install_AGE.bat`. The window stays open at the end.
   - **Linux:** run `bash /path/to/AGE_Install_Kit_v1.4/Install_AGE.sh`.

The installer runs six steps and stops at the first failure with `STOPPED: <reason>`:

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

Expected end: `INSTALL OK`, followed by the next steps and the acceptance message. The installer writes:
- AGE itself in `%LOCALAPPDATA%\sen05_age` on Windows or `~/.local/share/sen05_age` on Linux;
- the AGE hooks in the user settings.

It never writes project settings, `CLAUDE.md`, memory or `catchup.md`.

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

It cleans up its synthetic sessions. It writes a report to `~/sen05_age_audit/check_<UTC time>.txt` and ends with
`ACCEPTANCE CHECKS: n PASS, m FAIL`.

Two checks need the Claude interface and stay manual. Do them in the panel of the same session:
1. Type `/compact`, then ask: `What is your role and the governance version?`
2. Close the tab, reopen the session from the session history, and ask the same question.

Expected both times: the same role and framework 1.4.

Send the check output and the two answers to MA-AGE for grading.

## 6. Work

Each new session needs its own role message (step 4). Acceptance is done once per host.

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

## What the kit does not do

The kit does not:
- touch Redis, SSH keys, trading data, services or any other program;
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
