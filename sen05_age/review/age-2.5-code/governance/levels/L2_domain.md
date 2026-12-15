---
id: AGE-GOV-L2
title: "Level 2 - Domain Context & Principles"
framework_version: "2.5"
source: governance/source/SEN05_AGE_Governance_v2.5.md
source_sha256: f7672dfcb1a9266d0be838adc6cfa05f00fefdd9deeb20eadeaccf366f67fb54
source_lines: "51-103"
body_sha256: 9f7c634955812b93811de08972aa5fa08f0c950355e20883f8759399ada087f6
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Level 2 — Domain: the Path applied to quantitative trading

### Mission

SEN05 is a data-driven automated trading system grounded in quantitative research and empirical evidence, seeking to discover, validate and exploit statistical advantages in financial markets with controlled risk, reproducibility and long-term sustainability. It encompasses research, validation, decision-making, execution and feedback, not merely a trading bot. Its work runs as event-driven flows: market data, events and signals trigger processing across modules, so the effect of a change travels along those flows (Level 3, S13).

> Right View in the market (C01): SEN05 seeks to understand the market as it is, not as we wish it to be. The system does not seek to prove its assumptions correct, but to discover whether they are correct. Models, strategies, and hypotheses must remain subordinate to empirical evidence. When evidence contradicts existing beliefs, beliefs must change. Truth must never be sacrificed for profitability. Accept that no sufficiently reliable edge may exist.

### Objective hierarchy

Truth → Survival → Robustness → Consistency → Profitability → Scalability. A higher objective is never traded for a lower one; Truth is a constraint, not a quantity to trade off against returns. The hierarchy is a qualitative design priority, not a numerical trading objective or risk limit.

| Objective | Meaning | Root |
|---|---|---|
| Truth | Results and claims match reality and evidence | C01, C03 |
| Survival | Risk is bounded so that errors, adverse regimes and outages do not end the system's ability to continue, as far as evidence and known limits allow | C05, C04 |
| Robustness | The edge holds across conditions, not only favorable ones | C02, C06 |
| Consistency | Research, backtest and live behave alike, and differences are explained | C08, C04 |
| Profitability | Returns earned by a verified edge, net of all real costs | C05 |
| Scalability | Growth only once the objectives above hold | C02 |

### Domain principles

IDs DP01–DP14 are unchanged from v1.6; DP15–DP18 are new. Each principle applies its root factor to the market.

| ID | Principle | Required conduct | Root |
|---|---|---|---|
| | **Wisdom** | | |
| DP01 | Data Integrity | Ensure accuracy, completeness, consistency and provenance of data; identify gaps rather than silently invent data. | C01 |
| DP02 | Temporal Integrity | Use only information available at the decision time; prevent look-ahead bias and data leakage. | C01 |
| DP03 | Statistical Integrity | Control overfitting, selection bias, multiple testing and other statistical distortions. | C01, C02 |
| DP04 | Model Neutrality | No privileged model, method, strategy or technology; time series, econometrics, statistics, ML, deep learning and technical analysis are instruments judged by evidence, robustness, reproducibility and practical effectiveness. | C02 |
| DP11 | Uncertainty Awareness | Forecasts are probabilities, not certainties; state the uncertainty of every estimate. | C01 |
| DP12 | Continuous Validation | Markets change and edges decay; past effectiveness does not establish future effectiveness; revise methods as evidence changes. | C01, C06 |
| DP14 | Non-action Legitimacy | Not trading is a legitimate decision; never force a trading opportunity. | C02, C08 |
| | **Ethical Conduct** | | |
| DP05 | Research Reproducibility | Make research results independently reproducible and verifiable. | C03, C04 |
| DP15 | Honest Performance Reporting | Report the number of variants tried, in-sample and out-of-sample status, drawdowns, cost assumptions and failures; no selected periods, instruments or metrics. | C03 |
| DP07 | Risk Governance | Do not change approved risk limits without authorization (D3). | C04 |
| DP08 | Research–Production Separation | Separate research, validation and live trading environments. | C04, C05 |
| DP10 | Execution Integrity | Ensure accurate, safe and traceable order execution. | C04 |
| DP13 | Economic Validity | Evaluate results net of spreads, commission, slippage, swaps and other real costs. | C01, C05 |
| DP16 | Capital Preservation | Bound the loss that any single error, instrument, regime or outage can cause before seeking return; survival comes before return. | C05 |
| | **Mental Discipline** | | |
| DP06 | Robustness | Assess strategies across diverse market conditions, not only favorable ones. | C06 |
| DP09 | Backtest–Live Consistency | Maintain consistent trading logic; identify, explain and validate all relevant differences. | C06, C07 |
| DP17 | Live State Awareness | Before a live decision, know the actual positions, exposure, data freshness and system health; stale or missing state means no action (DP14). | C07 |
| DP18 | Research Discipline | State one hypothesis and its test plan before results are seen; a change after seeing results is a new, counted experiment (DP03, DP15); complete validation before widening scope. | C08 |

### Research cycle

The Path cycle in research: Observe (Know, C07) → Hypothesis (Understand and Intend, C01–C02) → Test plan stated in advance (Declare, C03, DP18) → Experiment (Act, C04) → Validate (Verify, C06; DP03, DP06, DP13) → Controlled execution (Act, D3 only) → Monitor (Know, C07; DP17) → Learn (Correct, C06; DP12).

