---
id: AGE-GOV-00
title: "Title, status and revision scope"
framework_version: "1.4"
source: governance/source/SEN05_AGE_Governance_v1.4.md
source_sha256: 508b03eccc702bc6d94ba198724500b10e9ced8b70999ebe07f3834c173e85c5
source_lines: "1-6"
body_sha256: 455d89ba6fca6a07b3fcc2512075741ec394516b6b8a8ca157e752285c9252f9
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
# SEN05 — AI Governance Framework v1.4

Status: Governance text for the AGE pilot. Supersedes v1.3. Levels 1, 2, 3 and 4 are unchanged. Approval is given directly by the System Owner and recorded as attributed, not cryptographically authenticated.

Revision scope: sessions load governance from an installed AGE release package, built from the Git branch `released` and identified by a digest the Owner approves; loading needs no Redis, Git or network. One package and one installation method serve Linux and Windows. The Redis pilot mirror is retired; AGE has no cross-host synchronization.

