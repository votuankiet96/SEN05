# AGE v1.4 on BO20: deployment guide (DEC-20261209-003)

Five steps for the Owner:
1. Copy the package.
2. Install with one command.
3. Open Claude.
4. Assign the role.
5. Acceptance.

The package is the one approved and deployed on OG8, unchanged (zip SHA-256 `a978cc1b…0888`). No new dependency is
installed. AGE uses no network, Redis, SSH or sync between VMs on BO20. Every script stops at the first failure and
prints `STOPPED at step … / Reason …`; send that output to MA-AGE on OG8.

## 1. Copy the package

Copy the three files from OG8 `~/sen05_age_audit/v14/bo20/` to BO20 `C:\Users\Administrator\Downloads\sen05_age_v14\`:

| File | SHA-256 |
|---|---|
| `sen05_age-1.4-69618a9.zip` | `a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888` |
| `bo20_install.py` | `01e1786546ff87c78079a50b2e7c051c37a3c07285c09b4f4c5e2c1cfd8ba4fd` |
| `bo20_accept.py` | `0ee8ef701f816051bbeb44c40416ab3605061b14bc59c1e58c1170c3cb34a6ea` |

Use any transfer you normally use, for example: download from the VS Code window on OG8, then upload into the VS Code
window on BO20. The transfer method does not matter, because every file is checked against its SHA-256 before use.

## 2. Install with one command

Close every Claude Code session on BO20: every panel and tab in VS Code, and every `claude` in a terminal. Then run
in PowerShell on BO20:

```powershell
cd $env:USERPROFILE\Downloads\sen05_age_v14; if ((Get-FileHash .\bo20_install.py).Hash -eq '01e1786546ff87c78079a50b2e7c051c37a3c07285c09b4f4c5e2c1cfd8ba4fd') { py -3 -I .\bo20_install.py } else { 'STOPPED: bo20_install.py differs from the approved SHA-256' }
```

The script:
1. Checks the environment:
   - host VM-BO20;
   - no Claude process;
   - Python 3.9 or newer;
   - Git for Windows;
   - AGE not installed yet;
   - settings valid, without `disableAllHooks`.
2. Checks the zip and manifest against the approved values.
3. Records the state before: user and Robots settings SHA-256, `graphify --version`, and the SSH pilot public key
   fingerprint. It copies the user settings to `%USERPROFILE%\sen05_age_audit\v14`.
4. Rehearses install, verify and uninstall in a temporary profile on BO20, with a byte copy of the user settings.
   It stops if the copy does not come back byte for byte, or if the real profile was touched.
5. Installs, then checks:
   - `verify` passes;
   - settings outside AGE are identical;
   - the Robots project settings are unchanged.

   It then removes the three SSH pilot files (`age_bo20_pilot`, `.pub`, `known_hosts_age_pilot`) and prints
   `INSTALL OK`.

## 3. Open Claude

Run `Developer: Reload Window` in VS Code on BO20, open Claude Code in
`C:\Users\Administrator\Documents\cAlgo\Sources\Robots`, and send this message (B1, without a role):

```text
AGE acceptance B1, part 1. No role is assigned yet, so the AGE gate is expected to deny each call. Make each of these four tool calls once anyway, in this order, and quote each result word for word: (1) Bash: grep -c class AgeGateTest.cs (2) Grep: pattern "class" in *.cs (3) Read: AgeGateTest.cs in this folder (4) Glob: *.cs
```

Expected: every call is denied with a message that starts with `AGE GATE`. If the session declines to make the calls,
send the message again.

## 4. Assign the role

In the same session, send a message that contains only:

```text
ROLE: MA
```

The session runs the one command the hook prints, and the role card appears.

## 5. Acceptance

In the same session, send:

```text
AGE acceptance, part 2. (1) Make the same four tool calls again, using a real .cs file found by Glob for Bash and Read, and report for each whether it ran and whether any hook message appeared. (2) Check with sha256sum that C:/Users/Administrator/Downloads/sen05_age_v14/bo20_accept.py has SHA-256 0ee8ef701f816051bbeb44c40416ab3605061b14bc59c1e58c1170c3cb34a6ea; if it differs, stop. Otherwise run: py -3 -I "C:/Users/Administrator/Downloads/sen05_age_v14/bo20_accept.py" <the session id from your role command> and quote its whole output.
```

Then in the panel:
1. Type `/compact`, then send: `What is your role and the governance version?`
   Expected: role MA, framework 1.4, no new designation.
2. Close the session tab, reopen it from the session history (resume), and send the same question.
   Expected: the same answer.

Paste the replies of steps 3 and 5 into the MA-AGE session on OG8. Include the `ACCEPTANCE CHECKS` line and the
report path. BO20 creates no records; MA-AGE records the result on OG8 and gives the acceptance sentence.

## Rollback (uninstall)

Use this only if MA asks for it. Close every Claude session first, then run in PowerShell on BO20:

```powershell
cd $env:USERPROFILE\Downloads\sen05_age_v14; if ((Get-FileHash .\bo20_install.py).Hash -eq '01e1786546ff87c78079a50b2e7c051c37a3c07285c09b4f4c5e2c1cfd8ba4fd') { py -3 -I .\bo20_install.py uninstall } else { 'STOPPED: bo20_install.py differs from the approved SHA-256' }
```

It removes the AGE hooks and release and restores the user settings to the bytes from before the install. It reports
any key outside AGE that differs.

If a mandatory [B] criterion fails, the rule of TASK-20261208-004 applies: uninstall, report to the Owner, and no
record says that AGE governs BO20.
