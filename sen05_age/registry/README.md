# Registries

Reference data about SEN05, kept as YAML so sessions and tools can read it. Records that change over time
(decisions, tasks, risks) live in `../records/` instead.

| File | Schema id | Content |
|---|---|---|
| `systems.yaml` | `age.registry.systems/0.1` | Hosts, Redis instances, networks, access paths |
| `modules.yaml` | `age.registry.modules/0.1` | Modules with the eight record fields from Level 3 |
| `roles.yaml` | `age.registry.roles/0.1` | Roles, decision classes, planned role instances |

## Conventions

- Every entry has `verification: {status, observed, method}` where `status` is `VERIFIED`, `INFERRED`
  or `UNKNOWN`. When an entry mixes levels, the entry status is the weakest one and `notes`/`unknowns`
  say which parts are stronger or weaker.
- `observed` is the date of the observation (UTC). Values are point-in-time; recheck before acting.
- Record durable facts only: counts, PIDs and start times go in observed/method or in the module's own log, not in values.
- `method` says how the fact was obtained (command, file, note, Owner statement). An Owner statement in
  chat is recorded as `INFERRED` with `method: "Owner statement <date>"`: it is authoritative intent but
  not something an agent verified on the system.
- No credentials, tokens, cookies or passwords anywhere. Usernames of service accounts are omitted.
- The registries describe observed and declared state. They do not authorize any change. A deviation
  between approved architecture and observed state is recorded as a risk or decision, not silently fixed.
- Module records are drafts written from the OG8 vantage point. Each module's owner (its MA, or the Owner)
  must confirm or correct its own entry (`record_status`).
- `tools/age_check.py` validates structure, identifiers, labels and cross-references.
