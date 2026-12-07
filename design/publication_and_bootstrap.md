# Versioned publication, key schema and bootstrap (Phase 2 design)

Status: **proposal (Phase 1)**. Goal from the acceptance gates: "Published governance matches its verified
source revision; a partial update must not be presented as a complete version. A clean Redis
restart/reload restores the released baseline and durable records designated for recovery."

## 1. Release identity

A release is a git commit of this repository that passes `tools/age_check.py`. Its manifest lists every
published file with its SHA-256; `manifest_sha256` is the SHA-256 of the sorted `path  sha256` lines.
Published files: `VERSION`, `governance/levels/*`, `registry/*.yaml`, `roles/cards/*`.

## 2. Key schema (namespace `sen05:age:`)

| Key | Type | Content |
|---|---|---|
| `sen05:age:current` | string | commit id of the active release (the only pointer readers follow) |
| `sen05:age:version` | hash | mirror of the active manifest header: version, state, commit, manifest_sha256, published_at, publisher |
| `sen05:age:rel:<commit>:manifest` | hash | path → sha256, plus header fields |
| `sen05:age:rel:<commit>:doc:<name>` | string | file content; `<name>` = `constitution` (L1), `domain` (L2), `system` (L3), `roles` (L4), `protocol` (L5), `technical` (TD), `preamble`, `card:SA` / `card:MA` / `card:IE`, `registry:systems` / `registry:modules` / `registry:roles` |
| `sen05:age:decisions:<id>` | hash | cache of a decision's front matter + file sha256 + commit |
| `sen05:age:tasks:<id>` | hash | cache of a task's front matter + file sha256 + commit |
| `sen05:age:sessions:<session_id>` | hash, TTL | instance, role, module, task, host, governance commit, started_at, heartbeat |
| `sen05:age:locks:workspace:<sha1(path)>` | string, TTL | session id holding the workspace |
| `sen05:age:events` | stream (MAXLEN ~10000) | `type` (release, decision, task, session), `id`, `commit` |

Deviation from the v1.1 candidate list (`constitution`, `domain`, … directly under `sen05:age:`): documents are
stored under an immutable per-release prefix and selected through `current`. Reason: switching one pointer
is atomic, so a reader can never combine documents from two releases. The names `constitution`, `domain`,
`system`, `roles`, `protocol`, `version` are kept as document names. This needs SA/Owner review.

## 3. Publication procedure (`age publish <commit>`; Phase 2)

1. Check the commit exists, the working tree is clean at that commit, and `age_check.py` passes on it.
2. (When available) require an Owner-signed tag on the commit; until then record provenance P1 in the
   publication event and never mark the release `released`.
3. Write `rel:<commit>:manifest` and every `rel:<commit>:doc:*` (idempotent). Read them back and compare digests.
4. In one `MULTI … EXEC`: `SET current <commit>`, `HSET version …`, `XADD events type=release …`.
5. Keep the last 5 release prefixes; delete older ones only after `current` points elsewhere.

Readers (`age context`): `GET current` → `HGETALL rel:<commit>:manifest` → fetch documents → recompute each
digest and the manifest digest. Any mismatch → treat AGE as unavailable (read-only, cached, labelled).

## 4. Bootstrap after restart

- The released commit is recorded in `~/.config/sen05_age/released_commit` (written only by `age publish`).
- On start of the AGE Redis unit, `age_bootstrap.py` republishes that commit (steps 1, 3, 4) and rebuilds the
  decision/task caches from `records/`. Sessions and locks are not restored: sessions re-register at their
  next hook event; locks fall back to the task file claims.
- Under the shared account `released_commit` is writable by any session (RISK-001); readers still verify
  digests against git, so a wrong pointer can select an older valid release but cannot inject unverified text.

## 5. Recovery test (Phase 2 gate)

Flush or restart the AGE instance → bootstrap → `age context` returns the same commit and manifest digest as
before; caches match `records/`; 6379 and 6380 unchanged.
