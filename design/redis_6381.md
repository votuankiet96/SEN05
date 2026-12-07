# Redis 6381 for AGE (Phase 2 design)

Status: **proposal (Phase 1)**. Nothing deployed. Redis is the runtime distribution layer; the git
repository stays the source of truth and the store of decisions, tasks and risks.

## 1. Observed environment (VERIFIED on OG8, 2026-12-07)

| Item | Observation |
|---|---|
| Port 6381 | No listener |
| Redis binary | `/usr/bin/redis-server` 8.0.5 |
| Existing instances | `redis-server.service` (:6379), `redis6380.service` (:6380), template `redis-server@.service` (disabled); all system units bound to 127.0.0.1, 127.0.0.8, 10.11.12.8 |
| Config directory | `/etc/redis` owned by redis:redis, mode 2770; not readable by the agent account |
| Privilege | Agent account is in group sudo; sudo needs an interactive password |
| User services | Lingering enabled; `we-worker` already runs as a user unit |
| needrestart | `needrestart.conf` has no override for redis; OG8 6379 was restarted by package upgrades three times (INFERRED from notes) |
| Resources | 6.9 GiB RAM available, 27 GB disk free; AGE data expected below a few MB |

## 2. Deployment options

| | A. System unit `redis6381.service` | B. User unit `age-redis.service` |
|---|---|---|
| Needs Owner sudo | Yes (unit, config, data dir, user) | No |
| Who can read config/passwords | redis user only (agents cannot) | Every agent session (shared account) |
| Publication protection | Publisher password can be kept from agents, so only the Owner (via sudo) can publish | ACL is a guardrail only |
| Package restarts | Same exposure as 6379/6380 (needrestart) | Not a system service; whether needrestart touches user units is UNKNOWN (must be tested, not assumed) |
| Rollback | Owner with sudo | Stop, disable, delete user files |
| Consistency with existing ops | Same pattern as `redis6380` | Same pattern as `we-worker` |

Recommendation for Phase 2: **B**, because Redis is not authoritative: readers verify every published
document against the git commit and manifest digest (see `publication_and_bootstrap.md`), so tampering with
Redis is detected rather than trusted. A adds real protection of the publication path but requires the
Owner's sudo for every publication; it can follow once the pilot shows the mechanism works. The Owner decides.

## 3. Configuration draft (option B; no secrets in the repository)

```conf
# ~/.config/sen05_age/redis6381.conf  (mode 600; generated, not committed)
port 6381
bind 127.0.0.1
protected-mode yes
daemonize no
supervised systemd
databases 1
maxmemory 64mb
maxmemory-policy noeviction
save ""
appendonly no                 # disposable: bootstrap restores the release; records live in git
dir /home/administrator/.local/state/sen05_age/redis
aclfile /home/administrator/.config/sen05_age/users.acl
notify-keyspace-events ""     # change notification uses the events stream, not keyspace events
```

ACL users (`users.acl`, mode 600, passwords generated at install, never printed or committed):

| User | Rights | Used by |
|---|---|---|
| `default` | off | — |
| `age-admin` | `+@all ~*` | Owner, maintenance only |
| `age-publisher` | `~sen05:age:* +@all -@dangerous` | publish/bootstrap command |
| `age-session` | `%R~sen05:age:* ~sen05:age:sessions:* ~sen05:age:locks:* ~sen05:age:events +@read +@write -@dangerous` (read everything in the namespace, write only sessions, locks, events) | hooks, common CLI |
| `age-reader` | `%R~sen05:age:* +@read +ping` | read-only tools |

The `%R~` read-only key selector needs Redis 7 or later (8.0.5 is installed); the exact ACL lines are
validated in Phase 2 with `ACL DRYRUN` before use.

Under option B every agent can read `users.acl`; the users still prevent accidental writes from tools that
only hold the reader secret. AOF: off by default; enable only if session/event history must survive a
restart (not required by v1.1).

## 4. Unit draft (option B)

```ini
# ~/.config/systemd/user/age-redis.service  (Phase 2; not installed)
[Unit]
Description=AGE runtime Redis (port 6381, loopback only)
[Service]
Type=notify
ExecStart=/usr/bin/redis-server %h/.config/sen05_age/redis6381.conf
ExecStartPost=/usr/bin/python3 -I %h/Desktop/sen05_age/tools/age_bootstrap.py
Restart=on-failure
[Install]
WantedBy=default.target
```

## 5. Phase 2 acceptance tests

1. 6379 and 6380 unchanged: same `run_id`, keyspace counts within normal drift, no config change.
2. 6381 listens on 127.0.0.1 only; connection from another host's address is refused.
3. `default` user disabled; reader cannot write; session user cannot touch governance keys.
4. Publication of the Phase 1 commit: read-back manifest digest equals the git computation.
5. `systemctl --user restart age-redis`: bootstrap restores the same release; readers never see a partial release.
6. Redis stopped: tools fall back to files and label output "cached / not verified at runtime".
7. Memory stays under `maxmemory`; no eviction.

## 6. Open questions

- A or B (Owner).
- Whether needrestart restarts user units on OG8 (test with a dry run; do not assume).
- Who runs publication (Owner only, or SA with D2/D3 record) and with which credential.
