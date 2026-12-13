---
id: DEC-20261213-001
type: decision
title: "Governance 2.0: every level derived from Level 1; roles SA, MA, IE replaced by Principle Auditor (Wisdom and Concentration) and Project Manager (Ethical Conduct)"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: 2070e763-5de0-4d99-ba18-b331a5db08c1, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Gate 1 approval, Owner to MA-AGE session 2070e763, 2026-12-13 (attributed, not authenticated; RISK-011), in answer
    to MA-AGE's three questions (1 Gate 1 for draft r1 2e73a91d, 2 transition, 3 hold the 1.6 rollout): "1. Ok 2. Ok 3.
    Chưa. Hãy làm xong, commit, xong tôi sẽ review cùng 1 bên thứ 3, nhớ hoàn tất luôn cả file html"; then "Ko cần bản
    tiếng anh, chỉ 1 bản tiếng Việt là được rồi" and "Sau khi xong hãy commit lên main nhé". Earlier Owner request to MA-AGE session 2070e763, 2026-12-13 (a request, not an approval): "Tối ưu hóa lại thành 2 module:
    Principle Auditor (giữ vai trò định và tuệ trong bát chánh đạo) và PM (Project Manager - Coder) (Giữ giới) ...
    phải phân tích tất cả các tầng dưới dựa trên L1". Owner answers to MA-AGE's four questions, same session: D1 is
    approved by the PA; one PA and one PM per workspace; Level 1 may receive additions; "2 module" means two roles.
    Owner clarification: "Cả 2 đều tuân theo bát chánh đạo, nhưng mỗi bên phải giữ vững vai trò của mình nhiều hơn,
    tức PA phải nắm định và tuệ ..., còn PM phải giữ giới - điều này phân vai vì trị cũng như quyền được làm và ko
    được làm".
subject_revision: {kind: sha256, value: 2e73a91d3b3b20ec3fa3acf1d23bc49cf9d536d7d6cddcde25cbae8c8c6d17a4}
scope: >
  Gate 1 (text): the draft design/governance-2.0/SEN05_AGE_Governance_v2.0_draft.md r1 at the digest above. Approving
  Gate 1 approves the text only; it changes no tool, package, kit, host or session. Gate 2 (release) is a later Owner
  approval bound to a candidate commit, package, kit and white paper, as for 1.6.
date_proposed: "2026-12-13"
date_decided: "2026-12-13"
supersedes: []
related: [DEC-20261210-001, DEC-20261209-006, TASK-20261213-001, RISK-001, RISK-011]
---

## Context

Levels 2–5 of 1.6 were not derived from Level 1. They grew from operational needs: the OG8 report, incidents and
rollout decisions. Level 1 sits on top with no trace from C01–C08 to the rules below. Findings of MA-AGE's review of 1.6:

| Level | Finding | Factor violated |
|---|---|---|
| L1 | Four unlinked cycles: the operating cycle (L1), the research cycle (L2), the session lifecycle (L5) and the MA card's work cycle | C08 |
| L2 | Philosophy items 1, 3 and 5 restate C01/C02 without saying so; DP01–DP14 name no root; C03, C07 and C08 have no domain principle; Survival is only a philosophy line | C02, DRY |
| L3 | Durable principles mixed with point-in-time data (hosts, ports, Redis databases, "observations 2026-12-07", "61 uncommitted changes") that also live in `registry/` and `records/risks/`; injected into every session | C07, S03 |
| L4 | Roles defined by an organization chart, not by the Path; dead mechanisms (Lightweight mode never activated, Advisor without a card, signed approvals never built); "pilot" clauses with no end condition | C02, C03 |
| L5 | One paragraph mixes distribution, records and approval rules (repeats L4); WE-specific rules in a system protocol; "Production is excluded from the AGE pilot" contradicts the installs on OE10 and og18 (DEC-20261209-006 reinterprets it) | C03, C07 |
| TD | Mostly history (Redis 6381 retired, phases past) yet shipped as governance | C07 |
| Cards | Repeat L4; the shared-account limitation is stated in six places | DRY |

## Options considered

1. Edit 1.6 in place: add roots to existing rules. Keeps the inconsistent structure and the role model. Rejected.
2. Rederive every level from Level 1, with two roles custodian of the trainings (this proposal).

## Decision (proposed)

1. **Level 1:** C01–C08 unchanged word for word. Added: T1 Interdependence, T2 All eight for everyone, T3 Custodianship
   (PA: C01, C02, C06, C07, C08; PM: C03, C04, C05), T4 Seeing is separate from acting; one Path cycle (Know →
   Understand → Intend → Declare → Act → Verify and correct → Complete); a derivation rule (every rule below names
   its root; a rule without a root has no standing).
2. **Level 2:** mission and objective hierarchy kept; each objective given its root. DP01–DP14 kept, with their IDs,
   regrouped by training, each with its root; philosophy items merged into the C01 quote, DP04, DP11 and DP12. New:
   DP15 Honest Performance Reporting (C03), DP16 Capital Preservation (C05), DP17 Live State Awareness (C07), DP18
   Research Discipline (C08). The research cycle is the Path cycle.
3. **Level 3:** principles S01–S12, each with its root; architecture limited to module responsibilities, authoritative
   sources and data branches; addresses, ports, Redis databases and observations stay only in `registry/` and
   `records/risks/` (S12). S10 states the DEC-20261209-006 principle in the text.
4. **Level 4:** Owner, PA, PM; rights and prohibitions of each with their roots; D1 approved by the PA, D2 by the Owner
   after review by the PA of each affected module, D3 by the Owner; one PA and one PM per workspace. Removed:
   Lightweight mode, the pilot-only target sessions, the plan for signed approvals (stays as RISK-011).
5. **Level 5:** one session cycle (the Path cycle) with what PM and PA each do at each step; records, concurrency,
   security boundaries (single home of the shared-account limitation) and coordination kept, each with its root.
6. **Technical direction** leaves the governance text (to `design/`), unchanged in content.

## Consequences and limits

- **Implementation after Gate 1** (a task under the 1.6 rules: MA-AGE plans, an IE-AGE session implements, MA-AGE
  reviews; 1.6 stays in force until 2.0 is released): source `governance/source/SEN05_AGE_Governance_v2.0.md`;
  `tools/age_split.py` and the level files without TD; `tools/age.py` roles PA and PM (designations `ROLE: PA`,
  `ROLE: PM`), injected parts and retrieval text; cards `roles/cards/PA.md` and `PM.md` replacing SA, MA, IE;
  `registry/roles.yaml`; `tools/age_check.py` (D1 approver PA, follow_up_owner PA-<module> or Owner); record
  templates; tests; CHANGELOG and VERSION; package, kit 2.0 and white paper.
- **Records:** existing records keep their roles as written (history). Open records naming MA or SA as the owner of a
  follow-up are reassigned to PM or PA at release.
- **Lost by merging MA and IE:** design review inside the module (replaced by PA plan approval) and the model cost
  split (the model becomes a per-task choice, not a role default).
- **Risk inside the PA role:** the PA approves the plan and verifies the result, and may anchor on its own approval
  (C02). Mitigation: verification is against the acceptance criteria and evidence, the PM may challenge, and the
  Owner decides disagreements.
- **Rollout of 1.6:** to avoid installing twice, MA-AGE recommends installing 1.6 on OG8 only and holding BO20, DP6,
  OE10 and og18 until 2.0 (Owner decision).

## Rollback

Before Gate 2 nothing changes. After release: kit 1.6 (9ec49b7f) by Uninstall_AGE then Install_AGE.

## Log

- 2026-12-13: proposed by MA-AGE session 2070e763 on the Owner request quoted above; draft r1 sha256 2e73a91d.
- 2026-12-13: Gate 1 approved by the Owner (P1, quoted above), bound to draft r1 sha256 2e73a91d. Transition approved:
  1.6 stays in force; MA-AGE plans, IE-AGE implements (TASK-20261213-001), MA-AGE reviews, the Owner approves Gate 2 by
  the digests. Answer "3. Chưa": the Owner does not decide now on holding the 1.6 rollout; catchup.md keeps it pending.
- 2026-12-13: white paper 2.0 drafted by MA-AGE on the Owner request above: Vietnamese only (Owner: no English version;
  this overrides the English-deliverable convention of DEC-20261209-001 for the white paper only); EN article and
  language switch removed; Part 2 rewritten from Level 1 (Eightfold Path root, three trainings and T1-T4, Path cycle,
  five derived levels, L2 objectives and DP01-DP18 with roots, L3 S01-S12, L4 PA and PM rights and prohibitions);
  Parts 3-4 follow the PM-PA flow; Parts 5-7 name ROLE: PA / ROLE: PM and 2.0, with commit and digests left as
  placeholders for the build. File design/governance-2.0/SEN05_AGE_White_Paper.html sha256 8314688b581e1ef9...;
  HTML tags balanced, anchors resolved, Part 2 rendered and checked in headless Chrome. Third-party review by the Owner
  follows.
