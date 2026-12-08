---
id: RISK-006
type: risk
title: "WE Redis 6379 is non-persistent and restarted by package upgrades"
category: operations
status: open
severity: high
evidence: {status: VERIFIED, observed: "2026-12-08", method: "occurrence 2026-12-08: /var/log/apt/history.log, journalctl, systemctl show, ldd, we_run.log (SA, read-only); key counts by MA-WE (attributed). Earlier: CONFIG GET save/appendonly on OG8 :6379 (2026-12-07); incidents 2026-10-08, 2026-10-23, 2026-12-04 from notes (INFERRED)"}
affects: [OG8-6379, OG8-6380, WE, BO, DES, DF]
principles: [DP01, DP05, C04]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-08"
related: [TASK-20261207-001, TASK-20261208-002, RISK-014]
---

## Observation

Past signals and BO profiles on OG8 :6379 vanish on restart; we-worker does not detect a restart that happens without a connection error and must be reloaded by hand (about 38 minutes).

## Why it matters

BO20 reads db0; an unnoticed empty or partial db0 would silently change backtest inputs. Unattended upgrades run daily, so the restart recurs without anyone acting.

## Occurrence 2026-12-08 (fourth)

VERIFIED (SA, read-only, 2026-12-08 ~06:56Z):
- unattended-upgrade upgraded zstd and libzstd1 at 06:32:47-50Z (apt history.log). At 06:33:02Z systemd re-executed at the request of a `systemctl` client inside apt-daily-upgrade.service. At 06:33:04Z it stopped and started redis-server (6379), redis6380 and other system services, including ssh (journal).
- redis-server links libzstd.so.1 (ldd). Both Redis units have been running since 06:33:04Z: redis-server MainPID 1282212 and redis6380 MainPID 1282169, both NRestarts=0, so this was a stop and start, not a crash. The previous PIDs were 968693 and 968673.
- /var/lib/redis6380 holds no data file (directory unchanged since 2026-10-28).
- Not restarted:
  - we-worker (user unit, MainPID 1106196 since 2026-12-06);
  - dashboard 8517 (pid 1172749);
  - age-redis 6381 (user unit, since 2026-12-07).
- we-worker logged no error after 06:33. Its 06:42:06 heartbeat still reports `cells=2539` (counted in memory). Dashboard `/health` returns `{"redis":true,"status":"ok"}`. Neither signal shows that Redis is empty.
- Not caused by Phase 5: the restart came from apt-daily-upgrade.service, 10 minutes before the only WE change made after it, the og_program fast-forward at 06:43:17Z.

VERIFIED by MA-WE, session a4415442 (attributed; the SA does not read Redis credentials): 6379 db0, db10, db11, db12 and db15 all held 0 keys at about 06:46Z. WE past signals (db0) and the WE config store (db10) are lost.

INFERRED:
- needrestart, run by unattended-upgrade, restarted the services because they still used the replaced libzstd. Its own log line was not seen.
- 6379 is still empty, because the worker has not been restarted (Owner decision below).
- 6380 lost its data too, because it keeps no data file.
- A BO20 backtest started after 06:33Z would read an empty db0 (BO20 reading db0 is INFERRED, X08).

UNKNOWN:
- whether any BO20 backtest has run since 06:33Z;
- the content of 6380 and whether DF has rewritten it (RISK-014);
- which other consumers of 6379 and 6380 are affected;
- the current persistence settings (redis.conf is not readable by this account).

## Handling so far

Recorded only. The Owner decided on 2026-12-08, in a message to MA-WE (attributed), not to restart we-worker, not to restore Redis and not to start any remediation on WE yet. The only known recovery is a we-worker restart, which reloads from SQL.

Any prevention, such as persistence, a needrestart exception, an unattended-upgrade policy or empty-store detection in we-worker, changes OG8 infrastructure or the inputs of BO20 backtests. These are D3 decisions for the Owner. None has been chosen yet.

Relevant to the AGE design: a system Redis unit for 6381 would be exposed to the same restarts; the user unit was not restarted this time. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
- 2026-12-08: fourth occurrence recorded by the SA (Opus 5.5, session 3b710bfd), on the Owner's instruction to record the 6379 incident at D3 level. Changes: severity medium → high (it recurs automatically and is not detected); 6380, DES and DF added to affects; follow-up owner MA-WE → Owner (prevention is D3). No remediation done.
