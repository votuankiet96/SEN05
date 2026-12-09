---
id: AGE-GOV-L3
title: "Level 3 - System Governance"
framework_version: "1.5"
source: governance/source/SEN05_AGE_Governance_v1.5.md
source_sha256: 96229043ac5fa5acf600047803a796fd024477c34399e3cade55b9b07d5b6ee1
source_lines: "77-159"
body_sha256: 4ed0a590930f6be1afe90f053b5d71a94a124f090f80423145182c21ada8a6b3
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Level 3 — System Governance

### Governance principles

- System Awareness: Understand one's place in SEN05.
- Separation of Concerns: Modules have explicit responsibilities and boundaries.
- Single Source of Truth: Designate an authoritative source for each information class, not one universal source for every kind of data.
- Explicit Interfaces: Define cross-module contracts and communication conventions.
- Controlled Change: Coordinate and approve changes affecting other modules.
- Traceability: Record significant changes, reasons and responsible parties.

Distinguish approved architecture from observed runtime state. A deviation is evidence to report, not a reason to silently rewrite the approved design. Host identity, module identity and session role are separate concepts.

### Systems thinking and simplicity

AGE exists to support the development of the SEN05 trading system; it is not an end in itself.

Before a significant change, state briefly:
1. Purpose: which objective in the Level 2 hierarchy it serves.
2. Boundary: which modules, data flows, interfaces and owners it touches.
3. Effects: downstream consequences, feedback loops, delays and failure modes.
4. Evidence: what is verified, inferred or unknown.
5. Reversibility: how the change is verified and undone.

- Minimum Necessary Complexity: build only what a current, stated need requires.
- KISS: prefer the simplest design that meets the need and can be verified.
- YAGNI: defer mechanisms for anticipated needs until evidence shows they are needed.
- DRY: state each rule or fact once, in its authoritative place, and refer to it.
- Proportional Reasoning: scale analysis, process and controls to impact and reversibility.

Remove governance mechanisms that do not improve correctness, safety or coordination.

### Infrastructure Registry — initial baseline

Based on the owner's clarifications and OG8's report; not independently audited by this document's author. Revalidate dynamic details on each relevant host.

| Host | IP | Function | Environment |
|---|---|---|---|
| HOST | 10.11.12.5 | Physical Windows virtualization host; not an application development or trading module. Redis read/inspection connections were observed in the OG8 report; purpose not established. | Infrastructure |
| DP6 | 10.11.12.6 | Datafeed (DF), historical SQL Server, original DFS per report | Data |
| OG8 / vm-og | 10.11.12.8 | WE research; planned AGE and independent SA session | Research / Governance (planned) |
| OE | 10.11.12.10 | Order Engine for cTrader / MT5 | Production |
| og18 | 10.11.12.18 | DE live signals, AEN Redis replica | Production |
| BO20 | 10.11.12.20 | Backtest engine and results store | Research |
| DEV22 | 10.11.12.22 | VS Code client, Remote SSH into target VMs | Development interface |
| AEN/Core | External; reported Redis master 10.222.10.1:6688 via ZeroTier | Independent live candle data branch | External data provider |

AEN internal hosts, upstream data provider and exact Core process responsibilities remain unknown. AEN is treated as an external data source, not an internal AGE-managed module. The website https://aen.alphavers.net/ may provide further context; do not assume authority over the external system.

### Module Registry — initial baseline

| Module | Responsibility | Current location / boundary |
|---|---|---|
| DF | Historical data supply / datafeed | DP6; distinct from AEN |
| DFS | Datafeed simulation | Original reported on DP6; replay copy on OG8 |
| WE | Strategy research, past signals, dashboard, backtest coordination, audits | OG8; no live signals or orders |
| DES | Decision simulation for replay | OG8; not live DE |
| BO | Backtesting and execution simulation | BO20; not live order execution |
| DE | Live decision and signal generation | og18; does not replace OE |
| OE | Live order placement and management | OE host; production |
| AGE | AI governance, knowledge distribution and coordination | OG8, planned; no trading signals or order execution |

Full module records should include Identity, Purpose, Responsibilities, Boundaries, Inputs, Outputs, Dependencies and Deployment. Module owners should verify and refine their own records. Unverified details must remain explicitly marked UNKNOWN or INFERRED.

### Data flows and authoritative sources

- Historical/research branch: DF → DP6 SQL `SEN05_AutoTrading.DWH.Fact_OHLCV` → WE → BO20. WE coordinates BO20 via SSH CLI JSON and Redis; BO20 also has separate tick data for fill simulation, as reported (verify provenance).
- Live branch: external AEN Redis master `10.222.10.1:6688` → ZeroTier replication → og18 `:6379` db0 (`L_CANDLE_*`) → DE → og18 `:6380` → OE. AEN and DF are independent data branches; their upstream provenance and exact equivalence are not established.
- Historical candles: DP6 SQL. Live DE input candles: AEN master via og18 replica. Past signals: WE. Live signals: DE. Backtest results: BO20. Live order records: OE, reconcile with broker where appropriate.
- WE replay: DFS → DES → BO20; the DFS replay uses an AEN-compatible format, not necessarily AEN-origin data.
- Differences between DF and AEN may explain differences in backtest/live outcomes. Compare provenance, timestamps, OHLC and configuration before attributing mismatches to strategy code.
- OG8 `:6379` is WE's existing Redis, with db0 past signals, db10 config, db11/12 replay and db15 temporary BO data according to the report. It is currently nonpersistent. OG8 `:6380` is associated with DF data; current use remains partly unverified. Do not modify either for AGE.
- DEV22 is the client host, while the target SSH VM is the execution host. A VS Code session on DEV22 connected to OG8 runs in the OG8 context as reported; verify actual extension/CLI execution location when setting up hooks.

### Additional runtime observations (OG8 review, 2026-12-07)

- og18 `:6380` reportedly also hosts OE order records (db3) and configuration (db4); OE depends on this Redis instance. Validate ownership and reconciliation against broker records with the OE module.
- The AEN replica on og18 reportedly permits writes (`slave_read_only 0`). This is a potential integrity risk, not evidence of actual corruption.
- OG8 AI sessions reportedly share the Linux `administrator` account; SSH keys to other hosts are not command-restricted. Multiple Claude and Codex processes have been observed in the WE repository.
- WE reportedly has 61 uncommitted changes, a 896 KB `CLAUDE.md`, and 146 auto-memory files. These are point-in-time observations; recheck before acting.
- Possible zero commission in BO20 is INFERRED from an earlier audit note. Verify the account, instrument and total execution costs before deciding whether it is a defect.
- Record these observations in the risk/deviation registry. Do not change live systems, SSH permissions, AEN replication, pricing assumptions or existing Redis instances as part of the AGE pilot. Module-specific confirmation remains required.

