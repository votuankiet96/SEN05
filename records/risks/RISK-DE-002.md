---
id: RISK-DE-002
title: False epoch_mismatch WARNING when the TRIGGER candle (M45/H2) is cut at 22:00
severity: low
status: open (latent; not seen in production through 2026-12-10 05:40 UTC)
owner: MA-DE
created: 2026-12-10
evidence: ["audit 2026-12-06 (Claude notes)", "publisher log 2026-12-05 18:01 -> 2026-12-10 05:35"]
---
decision_engine._trigger_close_time compares Core closingtime with the GRID close of the trigger candle. A raw signal
on a cut trigger candle (e.g. H2 opened 21:00 closed 22:00) would log a WARNING epoch_mismatch although the decision is
right. Log-only: signals are not affected. Found 06/12; Owner then said "chưa cần, ghi nhận lại".
07-09/12: no raw signal on a cut trigger candle, so it has not fired.
