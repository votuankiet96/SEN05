---
id: RISK-019
type: risk
title: "WE reads the DF SQL Server with the `sa` login (sysadmin)"
category: security
status: closed
severity: high
evidence: {status: VERIFIED, observed: "2026-12-11", method: "SA session 74a77566, 2026-12-11T07:22:21Z, read-only pyodbc connection (readonly=True) with the WE configuration, credentials read inside the script and never printed: SUSER_SNAME() = sa; IS_SRVROLEMEMBER('sysadmin') = 1; IS_ROLEMEMBER('db_owner') = 1; HAS_PERMS_BY_NAME('DWH.Fact_OHLCV','OBJECT','INSERT') = 1 and 'DELETE' = 1; DB_NAME() = SEN05_AutoTrading. First observed by MA-WE (docs/audit/2026-12-11_we_system_map.md section 8, WE commit a057dea)"}
affects: [DP6, DF, WE]
principles: [C04, C05, DP01, DP05]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-11"
updated: "2026-12-11"
related: [RISK-001, RISK-002, RISK-003]
---

## Observation

WE connects to the SQL Server on DP6 (database `SEN05_AutoTrading`, historical candles `DWH.Fact_OHLCV`) with the `sa` login. The login is
a member of the server role `sysadmin`: it can insert, update and delete candle history and change any database or server setting on
that instance. WE's "read-only towards DP6" (registry WE.boundaries) holds only because its code issues SELECT statements
(`we_module/db_connector.py`). It is not a permission.

The password is stored in `core_engine/src/we_module/we_config.yaml` on OG8 (mode 600, gitignored), which every session of the shared
Linux account can read (RISK-001). Whether other modules or hosts also use `sa` on this instance is UNKNOWN.

## Why it matters

Every past signal, backtest and research result rests on `Fact_OHLCV` (DP01, DP05). A code defect, a mistaken command or an AI session
holding this configuration can alter or delete that history. `Fact_OHLCV` has no temporal table, CDC, change tracking or trigger
(VERIFIED 2026-12-11, WE evidence `records/evidence/SYSMAP-WE-20261211/dp6_tracking_output_20261211.txt`), so such a change would leave
no trace in the database.

## Handling so far

Recorded only, on the Owner's decision of 2026-12-11 ("chốt theo đề xuất SA", item 7 of the WE audit charter r6, WE commit `99ee6ac`;
attributed, not authenticated, RISK-011). Nothing was changed. A least-privilege login for WE (SELECT on the tables it reads), and
rotation of the `sa` password, are infrastructure and security changes: D3, for the Owner, with the DF module. Recording a risk does not
authorize changing any live system. Remediation is a separate decision.

## Log

- 2026-12-11: recorded by SA (session 74a77566) on the Owner's decision; evidence re-measured by SA, adds `sysadmin` and DELETE to the
  MA-WE observation.
- 2026-12-11: closed HERE ONLY, not resolved: moved by SA to the WE Local Record RISK-WE-001
  (`~/Desktop/wisdom_engine/records/risks/RISK-WE-001-we-reads-df-sql-as-sa.md`) on the Owner's decision ("1 nhé"; the Owner does not use
  Global Records). The risk stays open there. This file is kept because records are never deleted.
