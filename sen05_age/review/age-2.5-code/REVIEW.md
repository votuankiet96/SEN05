# AGE 2.5 — code for review (Claude-only candidate)

**Status: candidate. Not accepted by the PA, not approved by the Owner at Gate 2, not released.**
Source: branch `task/TASK-AGE-20261215-001-v25` at commit `cccaaa3` (TASK-AGE-20261215-001, DEC-AGE-20261215-001).
Release package under review: `sen05_age-2.5-e504ac7.zip` sha256 `5fea078621838f6c27768e2e37e29041e4c3be664421b5b5e08018dc2f8a230a`;
kit `AGE_Install_Kit_v2.5.zip` sha256 `d9b00a2b49177bd1b83a046b8bc2bec8f87ac0e083f115483cf7618e4a0ab022`.

## What changed against AGE 2.0

- Governance text: one rule, Level 5 "Concurrency" (4 lines differ from v2.0): `governance/source/SEN05_AGE_Governance_v2.5.md`
  against `governance/source/history/SEN05_AGE_Governance_v2.0.md`; `governance/levels/*` are regenerated slices.
- `.claude/settings.json`: `{"autoMemoryEnabled": false}` (project scope only).
- `tools/age_check.py`: new `check_project_settings()` (fails on a missing file, bad JSON, any other key, or a `settings.local.json`).
- `tools/test_age.py`, `tools/test_age_check.py`: version and test updates. `tools/age.py` is unchanged.
- Install kit 2.5: `records/evidence/TASK-AGE-20261215-001/` (`build_kit.py`, `test_age_kit.py`, `measure_kit.py`, `measured.json`, `kit/`).
- `CHANGELOG.md`, `README.md`, `VERSION`, `design/governance-2.5/` (White Paper design file).

## What is not here, and what that means

- Excluded on purpose: `records/` (decisions, tasks, risks, evidence), `registry/systems.yaml` and `registry/modules.yaml`
  (internal addresses and ports), old governance sources v1.x (they contain addresses), `catchup.md`, session state, credentials.
- Consequence: **the test suites and `age_check.py` cannot run from this folder alone** (they read the registry and records).
  Without them, 52 of 52 tests in `tools/test_age.py` fail at the "validator failed" step (checked 2026-12-15). `test_age_kit.py` needs
  the built package folder as its first argument. Read the code; to run it, use the full repository.
- Results measured in the full repository (branch cccaaa3, temporary HOME): `test_age.py` OK, `test_age_check.py` 28 OK,
  `test_age_kit.py` 9 OK, `age_check.py` 2991 checks / 0 failures, gate median 152 ms.
- Codex is not part of 2.5 (deferred by the Owner). The Level 5 text and the settings file are Claude-only.

## Where to look first

1. `governance/source/SEN05_AGE_Governance_v2.5.md`, section Level 5, "Concurrency".
2. `tools/age_check.py`, function `check_project_settings`, and its test `test_project_settings_only_the_approved_key`.
3. `records/evidence/TASK-AGE-20261215-001/build_kit.py` (reuses the 2.0 builder, which is not included) and `kit/age_kit.py`.
