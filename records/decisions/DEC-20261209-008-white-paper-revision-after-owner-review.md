---
id: DEC-20261209-008
type: decision
title: "White paper revised after the Owner's review (foundations, technical accuracy, mobile layout); installation kit rebuilt with it"
class: D3
status: proposed
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: null, identity: null}
provenance: {level: P0, evidence: null}
subject_revision: {kind: sha256, value: 465822fec0a8514db284cd62e523a060dc700f00b13444e90d86d2fdd931c07f}
scope: >
  AGE_Install_Kit_v1.4.zip, SHA-256 465822fec0a8514db284cd62e523a060dc700f00b13444e90d86d2fdd931c07f (OG8
  ~/sen05_age_audit/v14/kit/candidate/). Its files are in records/evidence/DEC-20261209-008/kit/. It is the kit of
  DEC-20261209-007 (aedcddba…) with one file changed: SEN05_AGE_White_Paper.html
  1b048004446ba2ae85b73c24348921c35679068dffde591185054bb0a7ab940f. age_kit.py, the four wrappers, README.md and the
  approved package are byte-identical. On approval this kit replaces aedcddba… as the official kit. Hosts already
  installed (OG8, BO20, OE) need no reinstall: the installed AGE and the kit code are unchanged.
  Not changed: AGE runtime, governance, registry, role cards, installation logic, OE_steps.md, the OE acceptance.
date_proposed: "2026-12-09"
date_decided: null
supersedes: []
related: [DEC-20261209-007, DEC-20261209-006, DEC-20261209-005]
---

## Context

The Owner reviewed SEN05_AGE_White_Paper.html with the External Architecture Advisor. The overall assessment was
good, with structure, design, EN/VI toggle, diagrams and gate simulator kept. The Owner asked for these changes only:
1. **Foundations:**
   - add Reality as It Is as an independent foundation, from the current governance text;
   - relate it to the Noble Eightfold Path, the objective hierarchy, the governance and AGE, without new principles;
   - add a DP01–DP14 summary.
2. **Technical accuracy:**
   - review absolute wording;
   - distinguish technical enforcement, behavioral compliance and decision authority.
3. **Mobile:** fix the horizontal overflow of `.steps` in section 5.2. The Advisor measured a document scrollWidth of
   562 px at a 390 px viewport.
4. **Finalization:** keep the rest, check the HTML, update the document status, rebuild the kit and give the new SHA-256.

## Decision (proposed)

1. **Foundations.**
   - New 2.1 Reality as It Is: the chain reality → data → models → hypotheses → evidence → Truth, using the Level 2
     wording, the Level 2 statement quoted, and the eight philosophy statements and the research cycle (expandable).
   - New 2.4: DP01–DP14, quoted from Level 2 (expandable).
   - New 2.5: how Reality as It Is, the objective hierarchy, the Constitution, governance L3–L5 and AGE relate. The
     paper states that the relations are read from the existing text and add no principle.
   - Existing 2.1–2.3 renumbered 2.2, 2.3, 2.6.
2. **Accuracy.**
   - "every AI session" and "every tool" are scoped to governed sessions and tool calls.
   - "No runtime dependencies" becomes "No service or network dependency"; Python, Claude Code and Git for Windows are
     named.
   - "Every gate failure mode denies" becomes "each tested failure mode", with the condition that hooks run.
   - Subagent gating is labelled INFERRED (by design, not tested separately), with a row in section 7.
   - New table in section 5: technical enforcement, behavioral compliance and decision authority. It states that the
     gate checks that a role exists, not whether an action is within the role's authority. Section 8 repeats this.
3. **Mobile.** `.steps` uses `minmax(0,1fr)` columns, and its items and code blocks are limited to the column width.
4. **Status.** The status chip reads "Reviewed by the Owner · release: DEC-20261209-008". It does not say "approved":
   the approval is recorded here, so the file needs no change after approval. The OE row of the deployment snapshot
   now reads "approved; installed; acceptance in progress".

## Evidence (VERIFIED, OG8, 2026-12-09)

- **Overflow** (headless Chrome, page in a 390 px iframe, EN and VI):
  - before: scrollWidth 562 px, overflowing elements are the `.steps` items (as reported by the Advisor);
  - after: 375 px, equal to the viewport, with no element past the right edge.
- **Structure:** the tags balance, no id is duplicated, every anchor resolves, and nothing external is referenced.
- **Sensitive data:** no IP address, account name, session id, key fingerprint or hostname.
- **Rendering:** the new sections render correctly in Vietnamese at desktop width.
- **Kit:** extracted from the zip, `sha256sum -c` gives OK for all eight files. Every file except the HTML equals the
  DEC-20261209-007 kit.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 after the Owner's review.
- 2026-12-09: Owner statement (P1, attributed, not authenticated; RISK-011): "Owner và External Architecture Advisor
  đã review bản White Paper HTML mới. Chấp thuận nội dung và visual design hiện tại. Không yêu cầu chỉnh sửa thêm.
  Giữ nguyên White Paper này để tích hợp vào Universal Installation Kit cuối cùng sau khi xử lý xong vấn đề
  acceptance trên OE10." Recorded meaning:
  - SEN05_AGE_White_Paper.html 1b048004446ba2ae85b73c24348921c35679068dffde591185054bb0a7ab940f is accepted as
    content, unchanged.
  - Kit 465822fe… is not released. The final kit, after the OE10 acceptance issue, carries this file byte for byte
    under its own decision, which supersedes this one.
  - The official kit stays aedcddba… (DEC-20261209-007) until then.
- 2026-12-09: superseded in proposal by DEC-20261209-009 (final kit 5a40c07a…, which carries the white paper
  1b048004… byte for byte).
