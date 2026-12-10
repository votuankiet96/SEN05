---
id: RISK-DE-007
title: Trading-hour rule runs with enforce=false (signals outside the window are published)
severity: medium
status: accepted (Owner decision 2026-12-03, recorded only in Claude notes)
owner: Owner (D3 to change)
created: 2026-12-10
evidence: ["publisher log 2026-12-05 18:01 -> 2026-12-10: 141 trading_hour_outside"]
---
OE applies its own broker-schedule check, so many of these never become orders. Enabling would have blocked
166/695 MA Cross signals in the 7 days measured on 03/12. Kept as accepted risk until the Owner decides.
