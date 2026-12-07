# Redis 6381 for AGE (Phase 2 design)

Status: **deployed as a pilot on 2026-12-07 (Phase 2).** Git is the source of truth; Redis only distributes the
released governance text, registries and role cards to sessions.

## Preconditions for Phase 2

- A separate Owner D3 authorization: given in chat on 2026-12-07. At the Owner's direction no TASK, DEC or
  commit was created for Phase 2, so this note is the only record.
- The git branch `released` exists (it does).
- The Owner's independent copy of the repository (RISK-017) was **deferred** by the Owner; it is still open.

## Service

- User unit `~/.config/systemd/user/age-redis.service`: `Type=notify`;
  `ExecStart=/usr/bin/redis-server %h/.config/sen05_age/redis6381.conf`;
  `ExecStartPost=-/usr/bin/python3 -I %h/Desktop/sen05_age/tools/age_redis.py publish` (the `-` lets Redis start
  even if publishing fails; `context` then falls back to files);
  `Restart=on-failure`; `WantedBy=default.target`.
- No sudo needed.
- Limit: every session of the shared Linux user can stop, change or read the unit, the config and the
  credentials (RISK-001).

## Config

Port 6381, bind 127.0.0.1, protected-mode yes, supervised systemd, databases 1, maxmemory 64mb,
maxmemory-policy noeviction, save "", appendonly no, dir `~/.local/state/sen05_age`, aclfile
`~/.config/sen05_age/users.acl`.

## ACL

| User | Rights |
|---|---|
| `default` | off |
| `age-writer` | `~sen05:age:* +@all -@dangerous` |
| `age-reader` | `~sen05:age:* +@read +ping` |

- `users.acl` stores SHA-256 hashes, not passwords. The rules were checked by trying forbidden commands
  (`ACL DRYRUN` needs an admin user, which this design does not have).
- Credentials are generated at install, stored in `~/.config/sen05_age/{writer,reader}.pass` (mode 600), never
  printed, never committed. They only prevent accidental writes.

## Client

- `redis-cli` 8.0.5 is installed; call it through `subprocess`. No own client, no extra library.
- The credential goes in the environment variable `REDISCLI_AUTH`, never in an argument; the user name goes in
  `--user`. Tested: `--user` works together with `REDISCLI_AUTH`. `redis-cli` exits 0 on error replies, so the
  tool checks the reply content.

## Versioning

- `VERSION` (framework version) plus the git commit.
- Branch `released` = the commit the Owner approved (with a DEC). It moves only on a new approval.
- `publish` always reads files with `git show released:<path>`, never from the working tree.

## Keys (flat, prefix `sen05:age:`)

- `constitution`, `domain`, `system`, `roles`, `protocol` (bodies of L1–L5)
- `registry:systems`, `registry:modules`, `registry:roles`
- `card:SA`, `card:MA`, `card:IE`
- `version`: JSON `{framework_version, commit, published_at, keys: {key: sha256}}`

## Publish (atomic)

- One command: `redis-cli --user age-writer MSET <key> <value> … sen05:age:version <json>`. MSET is atomic; no Lua.
- Each value must be under 100 KB (the largest today is about 11 KB); above that, stop.
- Then read back and compare SHA-256.
- Old keys not listed in `version.keys` are ignored by readers; no delete logic.

## Read (consistent)

- One command: `redis-cli --user age-reader --json MGET sen05:age:version <keys…>`.
- Check the SHA-256 of every value against `version.keys`; a mismatch means Redis is treated as unavailable.

## `tools/age_redis.py` (Phase 2; stdlib + redis-cli)

- `publish`: clone the repository into a temporary directory and check out `released` (the validator needs the
  `.git` directory), run `age_check.py` there, then MSET and read back.
- `check`: compare Redis with `released`; exit 0 or 1.
- `context --role <SA|MA|IE> [--task <TASK-id>] [--doc <key>]`: print the mandatory context:
  - every role: version and commit, full text of all five levels (L1 constitution, L2 domain, L3 system,
    L4 roles, L5 protocol) and the role card; L3 carries the system architecture, the registries are on demand;
  - with `--task` (any role): also a task summary (front matter, Handoff, module record from `registry/modules.yaml`,
    at most 4,000 characters; read from the working tree and labelled `working tree`);
  - `--doc` fetches more on demand;
  - the output starts with `SOURCE: redis` or `SOURCE: files (Redis unavailable)` (read from `released` via
    git) and the total number of characters.

## Recovery

- Restart (including a package update): `ExecStartPost` publishes again.
- Flush or corruption: run `publish`.
- Redis stopped: `context` falls back to files, labelled.
- Repository lost: the Owner's copy (RISK-017).

## Phase 2 acceptance

1. Listens only on 127.0.0.1:6381.
2. The `default` user is refused.
3. The reader cannot SET.
4. `publish`, then `check` returns 0.
5. `systemctl --user restart age-redis`, then `check` returns 0.
6. Empty Redis, `publish`, `check` returns 0 (the writer may not run `FLUSHALL`; every key is deleted instead).
7. With Redis stopped, `context` is labelled `files`.
8. `context --role IE --task <id>` contains the full L1–L5, the IE card, the task and the module record.
9. `redis-server` and `redis6380` keep the same MainPID and ActiveEnterTimestamp (`systemctl show`).

Rollback: `systemctl --user disable --now age-redis`; delete the unit file, `~/.config/sen05_age` and
`~/.local/state/sen05_age`. The repository is not affected.
