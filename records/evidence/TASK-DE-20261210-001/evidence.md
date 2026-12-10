# Evidence — TASK-DE-20261210-001 (2026-12-10, MA-DE session 1fddc441, all read-only)

## Step 1: 05/12 real-close-time change, cut candles 07-09/12
- Publisher log 2026-12-05 18:01 -> 2026-12-10 05:35 UTC: 6.324 lines, 4 WARNING, 0 ERROR, 0 signal_skipped,
  0 trend_arrived_after_decision; 603 signal_published, 1.900 epoch_confirmed, 141 trading_hour_outside.
- The 4 WARNING are epoch_mismatch of one candle, ma_cross XAUUSD H1 2026-12-04 21:00 (macd@H2, sma20@H3,
  newer_candle_closed), logged at the publisher restarts 05/12 18:01:49 and 06/12 16:16:44 (same candle first flagged
  04/12 22:00:43, before the fix). Signal not re-published (signal_already_published).
- Core candles cut at 22:00 (closingtime != open + length): 07/12 H2 21:00, H3 20:00, H4 19:00 for US30, US500,
  US100, GER40, HK50, JP225, XAUUSD; 08/12 and 09/12 only XAUUSD (M45 21:30, H2 21:00, H3 20:00, H4 19:00).
- L_MODTRE close_time of 13 checked cut/edge candles = 22:00, equal to Core closingtime (old rule: 23:00 or 22:15).
- Epoch confirmations for decisions logged 21:59-23:10 on 07/08/09: 24/16/20, all checks ok, 0 mismatch.
- No decision in those nights used a cut trend candle; the decision side of the change is still unexercised in
  production. US30 H2 and US100 H2 (bar 09/12 20:00) fired early at 22:00:15/22:00:16 with macd@H3 19:00 and
  sma20@H4 18:00 (grid candles, not cut).

## Step 2: git baseline (proposal only, nothing staged or committed)
- History of DE lives in origin/main (SEN05 monorepo), folder decision_engine/; last snapshot 7d47c1e (2026-11-30),
  pushed via de-push-* branches. Last fetch 2026-12-02. Local og_program is an older layout.
- Working tree vs 7d47c1e:decision_engine: 22 files changed, 3 added (de/src/trading_hour.py,
  de/tests/test_trading_hour.py, docs/DE_He_Thong.html), 3 absent (de/src/de_config.example.yaml,
  docs/DE_Logic.html, docs/DE_Workflow.html). .gitignore identical.
- Secret check: the real Redis password (server de) appears in none of the 45 candidate files nor in graphify-out/.
  de_config.yaml and de/logs/ are ignored by .gitignore.
- pytest de/tests: 699 passed (147.85 s, -p no:cacheprovider --tb=no); ruff: all checks passed; vulture: clean.

## Step 4: AGE 1.5 acceptance
- AGE 1.4 uninstalled 05:34:21 UTC, 1.5 (b3de5eb) installed 05:34:42 UTC by the Owner; age.py verify: OK.
- Kit files: 10/10 match SHA256SUMS. Kit check: 15 PASS, 0 FAIL; GLOBAL RECORDS: NOT VERIFIED (share not connected:
  Owner answered 'no' at install step 7/7). Report ~/sen05_age_audit/check_20261210T054432Z.txt.
