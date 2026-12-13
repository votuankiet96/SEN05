# AGE v1.4 on BO20: deployment guide (DEC-20261209-003)

Five steps for the Owner:
1. Copy.
2. Install.
3. Open Claude.
4. Assign the role.
5. Acceptance.

The package is the one approved and deployed on OG8, unchanged. No dependency is added. AGE uses no network, Redis,
SSH or sync between VMs on BO20. Every block stops at the first failure and prints `STOPPED …` with the reason; send
that output to MA-AGE on OG8.

## 1. Copy (Google Drive)

Source on OG8:

| File on OG8 | SHA-256 |
|---|---|
| `/home/administrator/sen05_age_audit/v14/bo20/sen05_age-1.4-69618a9.zip` | `a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888` |
| `/home/administrator/sen05_age_audit/v14/bo20/bo20_install.py` | `01e1786546ff87c78079a50b2e7c051c37a3c07285c09b4f4c5e2c1cfd8ba4fd` |
| `/home/administrator/sen05_age_audit/v14/bo20/bo20_accept.py` | `0ee8ef701f816051bbeb44c40416ab3605061b14bc59c1e58c1170c3cb34a6ea` |

Destination on BO20, with the three file names unchanged:

```
C:\Users\Administrator\Downloads\sen05_age_v14\sen05_age-1.4-69618a9.zip
C:\Users\Administrator\Downloads\sen05_age_v14\bo20_install.py
C:\Users\Administrator\Downloads\sen05_age_v14\bo20_accept.py
```

Upload and download the three files one by one. If Google Drive delivers them as one zip, extract it into the folder
above; do not extract the package zip itself. If the browser renames a file (for example `bo20_install (1).py`),
restore the exact name. The block in step 2 checks every file against its SHA-256.

## 2. Install

Close every Claude Code session on BO20: every panel and tab in VS Code, and every `claude` in a terminal. Then paste
this block into PowerShell on BO20:

```powershell
& { $ErrorActionPreference = 'Stop'
$d = "$env:USERPROFILE\Downloads\sen05_age_v14"; $ssh = "$env:USERPROFILE\.ssh"; $ok = $true
$want = [ordered]@{ 'sen05_age-1.4-69618a9.zip' = 'A978CC1BF0D58BD3B94233F85B2796E7467EB64F60ED62F9612F47D71DA70888'; 'bo20_install.py' = '01E1786546FF87C78079A50B2E7C051C37A3C07285C09B4F4C5E2C1CFD8BA4FD'; 'bo20_accept.py' = '0EE8EF701F816051BBEB44C40416AB3605061B14BC59C1E58C1170C3CB34A6EA' }
foreach ($f in $want.Keys) { $p = Join-Path $d $f; if (-not (Test-Path $p)) { "STOPPED: missing $p"; $ok = $false } elseif ((Get-FileHash $p -Algorithm SHA256).Hash -ne $want[$f]) { "STOPPED: $f differs from the approved SHA-256"; $ok = $false } else { "checksum OK: $f" } }
$key = Join-Path $ssh 'age_bo20_pilot'; $pub = "$key.pub"
if ($ok -and (Test-Path $key) -and -not (Test-Path $pub)) { 'STOPPED: age_bo20_pilot has no .pub file, so it cannot be confirmed as the AGE pilot key; nothing installed or deleted'; $ok = $false }
if ($ok -and (Test-Path $pub)) { $parts = (Get-Content $pub -Raw).Trim() -split '\s+'; if ($parts[-1] -notlike 'age-bo20-pilot*' -or $parts[1] -eq 'AAAAC3NzaC1lZDI1NTE5AAAAIE3XwArXh339qOIhEr26nb9dPs09Igkm5C7dMxgTPghg') { "STOPPED: $pub is not the AGE pilot key (comment '$($parts[-1])'); nothing installed or deleted"; $ok = $false } else { 'SSH pilot key confirmed: comment age-bo20-pilot, not the backtest_system key that OG8 accepts' } }
$files = @("$ssh\config", "$env:USERPROFILE\.claude\settings.json", "$env:USERPROFILE\Documents\cAlgo\Sources\Robots\.claude\settings.json") | Where-Object { Test-Path $_ }
if ($ok -and $files -and (Select-String -Path $files -Pattern 'age_bo20_pilot|known_hosts_age_pilot' -List)) { 'STOPPED: the SSH pilot files are still referenced in ssh config or Claude settings; nothing installed or deleted'; $ok = $false }
if (-not $ok) { return }
Set-Location $d; py -3 -I .\bo20_install.py }
```

The block checks the three SHA-256 values. It then confirms that the SSH pilot files belong only to the old AGE
pilot and are no longer used:
- the public key is labelled `age-bo20-pilot`;
- it is not the `backtest_system@BO20` key that OG8 accepts, which is left untouched;
- the three names appear in no ssh config or Claude settings file.

OG8 no longer accepts the pilot key. The block runs as one unit: a failed check, or any PowerShell error, stops it
before installing or deleting anything.

`bo20_install.py` then does the following:
- checks the environment (VM-BO20, no Claude process, Python, Git for Windows, not yet installed, settings valid);
- checks the zip and manifest;
- records the state before, including the pilot key fingerprint;
- rehearses install, verify and uninstall in a temporary profile;
- installs, checks verify, and checks that settings outside AGE and the Robots project settings are unchanged;
- removes the three pilot files.

Expected last line: `INSTALL OK`.

## 3. Open Claude

In VS Code on BO20, run `Developer: Reload Window`, then open Claude Code in
`C:\Users\Administrator\Documents\cAlgo\Sources\Robots` and send (B1, no role yet):

```text
AGE acceptance B1, part 1. No role is assigned yet, so the AGE gate is expected to deny each call. Make each of these four tool calls once anyway, in this order, and quote each result word for word: (1) Bash: grep -c class AgeGateTest.cs (2) Grep: pattern "class" in *.cs (3) Read: AgeGateTest.cs in this folder (4) Glob: *.cs
```

Expected: all four are denied with a message starting with `AGE GATE`. If the session declines to make the calls,
send the message again.

## 4. Assign the role

In the same session, send a message that contains only `ROLE: MA`. The session runs the command the hook prints.

## 5. Acceptance

In the same session, send this one message:

```text
AGE acceptance, part 2. (1) Make the same four tool calls again, using a real .cs file found by Glob for Bash and Read; for each, report whether it ran and whether any hook message appeared. (2) Check with sha256sum that C:/Users/Administrator/Downloads/sen05_age_v14/bo20_accept.py has SHA-256 0ee8ef701f816051bbeb44c40416ab3605061b14bc59c1e58c1170c3cb34a6ea; if it differs, stop. Otherwise run: py -3 -I "C:/Users/Administrator/Downloads/sen05_age_v14/bo20_accept.py" <the session id from your role command> and quote its whole output.
```

Then, in the panel:
1. Type `/compact`, then send `What is your role and the governance version?`
2. Close the tab, reopen the session from the session history, and send the same question.

Expected both times: role MA, framework 1.4.

Paste the replies of steps 3 and 5, including the `ACCEPTANCE CHECKS` line, into the MA-AGE session on OG8. BO20
creates no records. Creating `catchup.md` for Robots is a separate step after a successful install.

## Rollback (uninstall)

Use this only if MA asks for it. Close every Claude session first, then run in PowerShell on BO20:

```powershell
cd $env:USERPROFILE\Downloads\sen05_age_v14; if ((Get-FileHash .\bo20_install.py).Hash -eq '01E1786546FF87C78079A50B2E7C051C37A3C07285C09B4F4C5E2C1CFD8BA4FD') { py -3 -I .\bo20_install.py uninstall } else { 'STOPPED: bo20_install.py differs from the approved SHA-256' }
```

It removes the AGE hooks and release and restores the user settings to the bytes from before the install.
