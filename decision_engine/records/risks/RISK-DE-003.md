---
id: RISK-DE-003
title: Audit page history ("e" flag) judged on the grid close time around 22:00
severity: low
status: open
owner: MA-DE
created: 2026-12-10
evidence: ["audit 2026-12-06 (Claude notes)"]
---
chart/audit_data.build_history uses the grid close time; a valid early decision near a cut candle may show a red mark.
Viewer only (de-chart); DE decisions unaffected. Owner 06/12: record, do not fix yet.
