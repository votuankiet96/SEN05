---
id: AGE-GOV-L3
title: "Level 3 - System Governance"
framework_version: "2.5"
source: governance/source/SEN05_AGE_Governance_v2.5.md
source_sha256: f7672dfcb1a9266d0be838adc6cfa05f00fefdd9deeb20eadeaccf366f67fb54
source_lines: "104-146"
body_sha256: b520990021f622fcd172354fcd10931b8a8d9c3375ccb71526326891c265512c
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Level 3 — System: the Path applied to the structure of SEN05

AGE exists to support the development of the SEN05 trading system; it is not an end in itself (C02).

### System principles

| ID | Principle | Rule | Root |
|---|---|---|---|
| S01 | Approved vs observed | Distinguish approved architecture from observed runtime state. A deviation is evidence to report, not a reason to silently rewrite the approved design. | C01 |
| S02 | Evidence labels | Label system facts VERIFIED, INFERRED or UNKNOWN with date and method; an unknown stays UNKNOWN until checked. | C01, C03 |
| S03 | Single source of truth | Each information class has one authoritative source; a copy or an earlier reading is not evidence of current state. | C01 |
| S04 | Change statement | Before a significant change, state Purpose (which objective of Level 2), Boundary (modules, data flows, interfaces, owners), Effects (downstream consequences, feedback loops, delays, failure modes), Evidence and Reversibility. | C02 |
| S05 | Simplicity | Build only what a current, stated need requires (minimum necessary complexity, KISS, YAGNI); state each rule or fact once (DRY); scale analysis and controls to impact and reversibility; remove mechanisms that do not improve correctness, safety or coordination. | C02, C06 |
| S06 | Separation of concerns | Each module has one stated responsibility and explicit boundaries. | C04, C08 |
| S07 | Explicit interfaces | Modules communicate through defined contracts; a change to a contract, event, schema or shared output is D2. | C03, C04 |
| S08 | Traceability | Record significant changes, reasons and responsible parties; keep them recoverable. | C04 |
| S09 | Least privilege | Grant only the access a task needs; no credentials in shared context, records or memory. | C05 |
| S10 | AGE independence | AGE runs only from the approved local release package, local runtime, hooks and files. It uses no Redis, network service or trading data store to hold or distribute governance, session state, roles or records, to coordinate sessions, or to start, load or gate. Redis being down does not stop AGE; AGE being down does not affect trading. No trading process depends on AGE, and AGE changes no trading process; it governs AI sessions on a production host only under a per-host Owner D3 decision. | C05, DP08, S06 |
| S11 | Identity | Host, module and session role are separate identities; the client host is not the execution host. | C07 |
| S12 | State lives in registries | Hosts, addresses, services, data stores and observations are kept in `registry/` and module records with evidence labels and are revalidated before use; they are not governance text. | C07, C01 |
| S13 | Event-flow awareness | Before analysing, designing, auditing or changing anything on an event flow, establish its producers, data owner and consumers, the current contract and schema, which state is authoritative, the downstream effects, what happens when Redis, the producer or a consumer is down, and the effect on data integrity, consistency and live trading. Where relevant, consider timing and ordering, freshness, latency, duplicate or missing events, idempotency, state consistency, failure propagation, recovery and replay, and research–backtest–live consistency. Never assume a module already provides these properties. | C01, C02, C07, DP09 |

### SEN05 architecture

SEN05 is built on event-driven architecture. Redis is the communication and operational backbone of most flows between its modules; it belongs to the trading system, not to AGE (S10). Redis instances, databases, keys, streams, channels, ports, producers, consumers and persistence are facts taken from the registry, source code and runtime evidence (S12); instances may use different patterns, and no mechanism (Pub/Sub, Streams, Lists or other) is assumed before it is verified. Understanding a flow grants no right to change it (Level 4).

| Module | Responsibility | Boundary |
|---|---|---|
| DF | Historical data supply / datafeed (DP6) | Distinct from AEN |
| DFS | Datafeed simulation for replay | Replay only |
| WE | Strategy research, past signals, dashboard, backtest coordination, audits (OG8) | No live signals or orders |
| DES | Decision simulation for replay (OG8) | Not live DE |
| BO | Backtesting and execution simulation (BO20) | No live order execution |
| DE | Live decision and signal generation (og18) | Does not place orders |
| OE | Live order placement and management (OE host) | Production |
| AGE | AI governance, knowledge distribution and its own records (OG8) | No trading signals, orders, event flows or Redis |

AEN is an external live data provider, not a module AGE governs.

Authoritative sources (S03): historical candles — DF on DP6; live DE input candles — AEN through the og18 replica; past signals — WE; live signals — DE; backtest results — BO; live order records — OE, reconciled with the broker. Research branch: DF → WE → BO. Live branch: AEN → og18 → DE → OE. Replay: DFS → DES → BO, in an AEN-compatible format, not necessarily AEN-origin data.

DF and AEN are independent data branches whose provenance and equivalence are not established. Compare provenance, timestamps, OHLC and configuration before attributing a backtest–live difference to strategy code (C01, DP09).

