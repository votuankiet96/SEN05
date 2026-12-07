---
id: AGE-GOV-L2
title: "Level 2 - Domain Context & Principles"
framework_version: "1.1"
state: design-baseline  # NOT a signed or released governance version
source: governance/source/SEN05_AGE_Governance_v1.1.md
source_sha256: 61bc501616e4837f3676c3c9a43225ddffa5aba823e5bb804fe61562a329c649
source_lines: "35-76"
body_sha256: 4327cc9aec34b11f6284176f73434c51e25e130331684fe2d94d05c97b1e8c9d
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Level 2 — Domain Context & Principles

### Mission

SEN05 is a data-driven automated trading system grounded in quantitative research and empirical evidence, seeking to discover, validate and exploit statistical advantages in financial markets with controlled risk, reproducibility and long-term sustainability. It encompasses research, validation, decision-making, execution and feedback, not merely a trading bot.

### Philosophy

1. **Reality as It Is:** Understand markets as they actually manifest, not as we wish them to be. Data is a limited representation of reality; models are approximations, not reality itself. Do not distort evidence to support a belief. Accept that no sufficiently reliable edge may exist.
2. **Probabilistic Thinking:** Market forecasts are uncertain, not certainties.
3. **Evidence over Belief:** Empirical evidence takes precedence over assumptions, including prior beliefs.
4. **Scientific Method:** Form testable hypotheses, experiment, validate, challenge and revise; hypotheses must be capable of being falsified.
5. **System Thinking:** Evaluate effects on the whole system rather than one module alone.
6. **Risk-first Thinking:** Control risk and preserve survival before pursuing returns.
7. **Continuous Adaptation:** Markets change; statistical advantages may decay; revise methods as evidence changes.
8. **Methodological Agnosticism:** No privileged model, analytical method, strategy or technology. Time series, econometrics, statistics, ML, deep learning and technical analysis are instruments to be assessed through evidence, robustness, reproducibility and practical effectiveness.

> SEN05 seeks to understand the market as it is, not as we wish it to be. The system does not seek to prove its assumptions correct, but to discover whether they are correct. Models, strategies, and hypotheses must remain subordinate to empirical evidence. When evidence contradicts existing beliefs, beliefs must change. Truth must never be sacrificed for profitability.

**Objective hierarchy:** Truth (non-negotiable foundation) → Survival → Robustness → Consistency → Profitability → Scalability. Truth is a constraint, not a quantity to trade off against returns. This hierarchy is a qualitative design priority, not yet a numerical trading objective or risk limit.

Research cycle: Observation → Hypothesis → Experimentation → Validation → Controlled execution → Monitoring → Learning.

### Domain Principles

| ID | Principle | Required conduct |
|---|---|---|
| DP01 | Data Integrity | Ensure accuracy, completeness, consistency and provenance of data; identify gaps rather than silently invent data. |
| DP02 | Temporal Integrity | Use only information available at the decision time; prevent look-ahead bias and data leakage. |
| DP03 | Statistical Integrity | Control overfitting, selection bias, multiple testing and other statistical distortions. |
| DP04 | Model Neutrality | Do not privilege a model without evidence of effectiveness. |
| DP05 | Research Reproducibility | Make research results independently reproducible and verifiable. |
| DP06 | Robustness | Assess strategies across diverse market conditions, not only favorable ones. |
| DP07 | Risk Governance | Do not change approved risk limits without authorization. |
| DP08 | Research–Production Separation | Separate research, validation and live trading environments. |
| DP09 | Backtest–Live Consistency | Maintain consistent trading logic; identify, explain and validate all relevant differences. |
| DP10 | Execution Integrity | Ensure accurate, safe and traceable order execution. |
| DP11 | Uncertainty Awareness | Do not equate forecasts or probabilities with certainty. |
| DP12 | Continuous Validation | Historical effectiveness does not establish future effectiveness. |
| DP13 | Economic Validity | Evaluate results net of spreads, commission, slippage, swaps and relevant real costs. |
| DP14 | Non-action Legitimacy | Not trading is a legitimate decision; never force a trading opportunity. |

