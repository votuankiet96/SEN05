---
id: AGE-GOV-00
title: "Title, status and revision scope"
framework_version: "1.6"
source: governance/source/SEN05_AGE_Governance_v1.6.md
source_sha256: a05ec395656855c0174bda2d4eaa8cd9b33662e9523f62bd04c0d6cb8e25b6ae
source_lines: "1-6"
body_sha256: 0aa24dcfd0ccf97108fa87b29b4af0519ecd480985c39f0a134a49506353fbdc
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
# SEN05 — AI Governance Framework v1.6

Status: Governance text for the AGE pilot. Supersedes v1.5. Levels 1, 2, 3 and 4 are unchanged. Approval is given directly by the System Owner and recorded as attributed, not cryptographically authenticated.

Revision scope: Level 5 only: the read-only records share is removed; sessions on other hosts receive a Global Record as text provided by the Owner. Records stay Global (OG8) or Local (module workspace), and the workspace's MA updates catchup.md. Sessions still load governance from an installed release package identified by a digest the Owner approves; loading needs no Redis, Git or network. AGE has no cross-host synchronization.

