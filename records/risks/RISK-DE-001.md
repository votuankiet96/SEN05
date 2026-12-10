---
id: RISK-DE-001
title: Live DE code is not under version control since 2026-11-30
severity: high
status: open
owner: MA-DE (proposal); Owner (baseline approval)
created: 2026-12-10
evidence: [TASK-DE-20261210-001]
---
Last DE snapshot in git: origin/main 7d47c1e (2026-11-30, folder decision_engine/). Running code differs in 22 files and
adds trading_hour.py + test (changes of 02/12, 03/12, 05/12, 06/12). Checked-out branch og_program holds an older
layout; de/ is untracked there. The only copies of these changes are the live tree and tarballs in ~/de_backups/.
Effect: no diff or history to audit or roll back a live signal change; recovery depends on tarballs.
Mitigation proposed: baseline snapshot branch from origin/main (TASK-DE-20261210-001, step 2).
