---
id: DEC-20261209-010
type: decision
title: "Deployment of AGE 1.4 on the DE production host og18 with the official kit"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Tiếp theo, Owner sẽ triển khai trên DE (Linux), sử dụng cùng Universal Installation
    Kit đã được phê duyệt theo DEC-20261209-009. Owner cho phép triển khai AGE ở cấp tài khoản người dùng trên DE
    theo phạm vi quản trị AI đã thống nhất. Không thay đổi hoặc can thiệp vào Decision Engine, Redis, Data Feed,
    trading services, SSH hoặc bất kỳ thành phần nghiệp vụ nào." The statement does not cite this ID; it is recorded
    as approval of this decision, the only proposal for DE, whose scope it matches (user account level, kit unchanged).
subject_revision: {kind: git-commit, value: 5a337bb3e8a84dea821bedfae7bcda299c021da0}
scope: >
  The Owner installs the official kit AGE_Install_Kit_v1.4.zip, SHA-256
  94a284cdf899c8b269118101ad04f18ec4bb88585374f2c85010d1be713b305b (DEC-20261209-009), unchanged, on og18 for the
  Linux account administrator, following the steps below, and performs acceptance. Conditions of DEC-20261209-006
  apply. Not in scope: any change to a trading process, service, configuration or connection; Redis 6379/6380;
  installing software on og18; the registry, governance, runtime, role cards or kit.
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: []
related: [DEC-20261209-006, DEC-20261209-009, DEC-20261209-007, RISK-001, RISK-018]
---

## Context

The Owner deployed the official kit on DP6, where the check gave 15 PASS, 0 FAIL. DE runs on og18, a production host
(registry), so DEC-20261209-006 requires a D3 decision for this host. That decision must rest on a read-only survey.
The survey was run by the Owner on 2026-12-09 and graded by MA-AGE: records/evidence/DEC-20261209-010/og18_survey_2026-12-09.txt.

## Decision

1. **Kit unchanged.** Step 1 checks the hash.
2. **No effect on trading.** The installer writes only:
   - `~/.claude/settings.json` of administrator, adding the AGE hooks after a backup;
   - `~/.local/share/sen05_age`;
   - `~/sen05_age_audit`;
   - a temporary folder for the rehearsal, which it removes.

   It reads no trading file and opens no Redis or network connection. It starts or stops no process except its own
   temporary ones. AGE hooks run only inside Claude Code sessions, and no DE process depends on AGE.
3. **Automation.** The survey found no crontab line and no user or system unit that starts Claude. Step 2 covers the
   places the survey does not read. Claude processes still running after every VS Code window is closed are
   treated as possible automation: stop and report.
4. **Handoff.** The `catchup.md` of the DE workspace is created only with the Owner's consent. Its Approved line
   names DEC-20261209-010 and DEC-20261209-006. Its Scope line says that AI work on DE production remains D3.

### Steps on og18 (as administrator)

1. Copy the kit to `~/Downloads`, then run `sha256sum ~/Downloads/AGE_Install_Kit_v1.4.zip`. The result must be
   `94a284cdf899c8b269118101ad04f18ec4bb88585374f2c85010d1be713b305b`.
2. Read-only pre-checks:
   - `df -h ~` shows free space.
   - `grep -rlis claude /etc/cron* /etc/systemd/system /usr/lib/systemd/system ~/.config/systemd 2>/dev/null; systemctl list-timers --all --no-pager 2>/dev/null | grep -ci claude`
     prints no file name and `0`.
3. Close every Claude Code session and VS Code window connected to og18. Do not stop any DE unit.
4. Extract and install. Remote SSH terminals and the VS Code panel both work.
   - `cd ~/Downloads && python3 -I -m zipfile -e AGE_Install_Kit_v1.4.zip .`
   - `bash ~/Downloads/AGE_Install_Kit_v1.4/Install_AGE.sh`

   The run must end with `INSTALL OK`. If it ends with `STOPPED:`, send the whole output.
5. In VS Code, run Developer: Reload Window, then open Claude Code in `~/Desktop/decision_engine`. Send `ROLE: MA`.
   Do not change the model before the check.
6. Send the text of `~/sen05_age_audit/install_<time>/ACCEPTANCE_MESSAGE.txt` to that session.
7. Type `/compact`, then ask the role and governance version. Resume the session and ask again.
8. With consent, create `catchup.md` as in point 4.

## Acceptance on og18

The deployment is accepted when all of these hold:
- the hash matches;
- the step 2 checks print no automation;
- the installer reports `INSTALL OK`;
- `ACCEPTANCE CHECKS: 15 PASS, 0 FAIL`;
- `/compact` and resume both answer "role MA, framework 1.4";
- the state of `catchup.md` is known;
- the Owner confirms that no trading process, service or connection was stopped, restarted or changed.

Expected and accepted:
- REALITY shows VM og18, AGE PRIMARY no and `module UNKNOWN`, because module DE has no workspace field (registry
  option A);
- a resumed session keeps the REALITY line and `## Now` from its last load (RISK-018). Re-read catchup.md after
  resume.

## Rollback

`bash ~/Downloads/AGE_Install_Kit_v1.4/Uninstall_AGE.sh` restores the user settings bytes. Trading is not involved.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 after the og18 survey. Kit, runtime, governance, registry
  and role cards unchanged.
- 2026-12-09: approved by the Owner (P1, quoted above), bound to commit 5a337bb (this record as proposed, unchanged
  in substance). The Owner's added limit (no change to DE, Redis, Data Feed, trading services, SSH or any business
  component) is within scope; copying the kit with scp/ssh uses SSH as a client and changes no SSH setting. Next: the
  Owner runs steps 1-8; MA-AGE grades against "Acceptance on og18" and records the evidence in
  records/evidence/DEC-20261209-010/.
- 2026-12-09: executed and closed by the Owner ("Đã xong tất cả VM nhé"): og18_acceptance_close_2026-12-09.md. No
  og18 output reached MA-AGE; the criteria rest on the Owner statement. The explicit no-trading-impact sentence is
  still open. The AGE 1.4 rollout on five VMs is closed: records/evidence/AGE14-rollout/rollout_close_2026-12-09.md.
