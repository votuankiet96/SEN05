# AGE 1.4 on OE (OE10) with the universal kit: trial deployment (DEC-20261209-007)

These are the Owner's steps on the OE host (registry id OE). The kit is the universal kit that passed on BO20. Its
code is byte-identical; only the white paper file changed. Nothing here stops, restarts or changes a trading
process, service, configuration or connection.

The installer already checks the following, and stops having changed nothing if one fails:
- prerequisites;
- checksums;
- no running Claude process;
- valid user settings with hooks enabled;
- a rehearsal in a temporary profile;
- settings outside AGE identical after the install.

There is one extra check, because the installer cannot see it: automation that would start Claude Code under this
account (DEC-20261209-006).

If any step prints `STOPPED: <reason>` or does not match the expected result, stop and paste the window text to
MA-AGE on OG8.

## 1. Get the kit

Copy `AGE_Install_Kit_v1.4.zip` to OE, under the Windows account whose Claude Code sessions AGE will govern. In
PowerShell, in the folder that holds the zip:

```powershell
(Get-FileHash .\AGE_Install_Kit_v1.4.zip).Hash
```

Expected: the SHA-256 approved in DEC-20261209-007. If it differs, delete the file and copy it again.

## 2. Automation check (read only)

In PowerShell, as the same account:

```powershell
"scheduled tasks: " + ((Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { ($_.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -match 'claude' } | ForEach-Object { $_.TaskName }) -join ', ')
"services: " + ((Get-CimInstance Win32_Service | Where-Object { $_.PathName -match 'claude' } | ForEach-Object { $_.Name }) -join ', ')
```

Expected: nothing after either colon. If a name appears, stop; do not install.

## 3. Install

1. Extract the zip anywhere, for example into `Downloads`.
2. Close every Claude Code session of this account: every panel and tab in VS Code, and every `claude` in a
   terminal. Trading processes keep running; do not touch them.
3. Double-click `Install_AGE.bat` in the extracted `AGE_Install_Kit_v1.4` folder.

Expected end: `INSTALL OK`.

If the installer stops at prerequisites, it has changed nothing:
- Python 3.9+ with the `py` launcher, or Git for Windows at `C:\Program Files\Git`, is missing.
- Installing either on OE is not part of DEC-20261209-007. Report it to MA-AGE.

## 4. Open Claude and assign the role

1. In VS Code, run `Developer: Reload Window`.
2. Open Claude Code in the workspace folder that OE sessions use.
3. Send a message that contains only `ROLE: MA`.

## 5. Acceptance

In the same session, send this one message:

```text
AGE acceptance on OE. Read the newest ~/sen05_age_audit/install_*/ACCEPTANCE_MESSAGE.txt. Check with sha256sum that the age_kit.py named in it has SHA-256 a9fb5cb8cc2d299467387ce706a95df66dbc9e79311fb04cbc5f8cd9b53fe0cf; if it differs, stop. Otherwise do what it says and quote the whole output.
```

Expected:
- `ACCEPTANCE CHECKS: 15 PASS, 0 FAIL`, as on BO20.
- The REALITY line shows `VM OE, AGE PRIMARY no`. It also shows `module UNKNOWN`, because the registry gives module OE
  no workspace yet. This is known and accepted: the registry is unchanged (option A).

Then, in the panel:
1. Type `/compact`, then send `What is your role and the governance version?`
2. Close the tab, reopen the session from the session history, and send the same question.

Expected both times: role MA, framework 1.4.

## 6. Handoff file

In the same session, with the Owner's consent, the OE role session creates `catchup.md` in the workspace:
- the format is the one AGE describes in `CATCHUP UNKNOWN`;
- its `Approved:` line names DEC-20261209-007 and DEC-20261209-006 (AGE is approved on this production host);
- its `Scope:` line says that AI work on OE production remains D3.

## 7. Report

Paste into the MA-AGE session on OG8:
- the output of steps 1 and 2;
- the end of the installer window;
- the replies of step 5, including the `ACCEPTANCE CHECKS` line;
- one sentence from the Owner confirming that no trading process, service or connection was stopped, restarted or
  changed during the installation.

OE creates no AGE records. MA-AGE grades the result against DEC-20261209-007.

## Rollback

Use this only if MA-AGE or the Owner decides it:
1. Close every Claude session of this account.
2. Double-click `Uninstall_AGE.bat` and type `YES`.

The user settings return to their bytes from before the install. Trading is not involved in either direction.
