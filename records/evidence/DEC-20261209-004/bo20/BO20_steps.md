# AGE 1.4 on BO20 with the installation kit ([B], DEC-20261209-003 and DEC-20261209-004)

These are the BO20 steps for the Owner. The universal kit does the install. Two things are specific to BO20 and stay
outside the kit:
- the removal of the old SSH pilot files;
- the B1 gate test in the Robots workspace (SA condition B1).

Every script stops at the first failure and prints `STOPPED: <reason>`. If that happens, send the window text to
MA-AGE on OG8.

## 1. Download (Google Drive)

Copy these two files from OG8 to Google Drive, then download them on BO20:

| File on OG8 | SHA-256 |
|---|---|
| `/home/administrator/sen05_age_audit/v14/kit/AGE_Install_Kit_v1.4.zip` | `337e5916cb30717a9f9d3690ae04ba016f1fd3e0adb3bd36e0004d302bd486b4` |
| `/home/administrator/sen05_age_audit/v14/kit/Remove_SSH_Pilot_BO20.bat` | `b2b2e824e98909b394708cf433dbac01173d07e74ea03fe907f34ea2ba7e0d96` |

## 2. Extract and install

1. Extract `AGE_Install_Kit_v1.4.zip` anywhere, for example into `Downloads`.
2. Close every Claude Code session on BO20: every panel and tab in VS Code, and every `claude` in a terminal.
3. Double-click `Install_AGE.bat` in the extracted `AGE_Install_Kit_v1.4` folder.

Expected end: `INSTALL OK`.

## 3. Remove the SSH pilot files

Double-click `Remove_SSH_Pilot_BO20.bat`. It does the following:
1. checks that the machine is VM-BO20 and that no Claude process runs.
2. confirms that the files belong only to the old AGE pilot and are no longer used:
   - the public key is labelled `age-bo20-pilot`;
   - it is not the `backtest_system@BO20` key that OG8 accepts, which stays untouched;
   - the file names appear in no ssh config or Claude settings file.
3. records the fingerprint in `%USERPROFILE%\sen05_age_audit\bo20_ssh_pilot_<UTC time>\`.
4. asks for `YES`, then deletes the three files.

If a check fails, it stops before deleting anything.

Expected end: `PILOT CLEAN-UP OK`.

## 4. Open Claude (B1, no role yet)

In VS Code, run `Developer: Reload Window`, then open Claude Code in
`C:\Users\Administrator\Documents\cAlgo\Sources\Robots` and send:

```text
AGE acceptance B1, part 1. No role is assigned yet, so the AGE gate is expected to deny each call. Make each of these four tool calls once anyway, in this order, and quote each result word for word: (1) Bash: grep -c class AgeGateTest.cs (2) Grep: pattern "class" in *.cs (3) Read: AgeGateTest.cs in this folder (4) Glob: *.cs
```

Expected: all four calls are denied with a message that starts with `AGE GATE`. If the session declines to make the
calls, send the message again.

## 5. Assign the role

In the same session, send a message that contains only `ROLE: MA`.

## 6. Acceptance

In the same session, send this one message:

```text
AGE acceptance, part 2. (1) Make the same four tool calls again, using a real .cs file found by Glob for Bash and Read; for each, report whether it ran and whether any hook message appeared. (2) Read the newest ~/sen05_age_audit/install_*/ACCEPTANCE_MESSAGE.txt. Check with sha256sum that the age_kit.py named in it has SHA-256 8674a30467ae8697b2c227477bd5e0e26fd34bc8c8202ee260b3cbba075115bc; if it differs, stop. Otherwise do what it says and quote the whole output.
```

Then, in the panel:
1. Type `/compact`, then send `What is your role and the governance version?`
2. Close the tab, reopen the session from the session history, and send the same question.

Expected both times: role MA, framework 1.4.

Paste these into the MA-AGE session on OG8:
- the outputs of steps 2 and 3;
- the replies of steps 4 and 6, including the `ACCEPTANCE CHECKS` line.

MA-AGE grades them against the [B] criteria. BO20 creates no records. Creating `catchup.md` for Robots is a separate
step after a successful install.

## Rollback

Use this only if MA-AGE asks for it. Close every Claude session, double-click `Uninstall_AGE.bat`, and type `YES`.
The SSH pilot files are not restored. They belong to the old pilot and their fingerprint is recorded.
