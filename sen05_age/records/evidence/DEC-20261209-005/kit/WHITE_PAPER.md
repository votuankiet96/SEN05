# AGE: AI Governance Engine for SEN05

White paper: the system as built, version 1.4 (2026-12-09)

## Summary

SEN05 is a data-driven automated trading system. Several AI sessions (Claude Code) work on it, on several virtual
machines, in different roles. AGE (AI Governance Engine) makes every one of those sessions work under the same
approved rules, in a role the System Owner assigned, and leaves a durable record of significant decisions.

AGE 1.4 does this with three parts:

1. **One governance source.** A local Git repository on OG8 holds the governance text, reference registries,
   role cards and records. The branch `released` is the approved governance.
2. **One release package.** A zip built from `released` is identified by three values the Owner approves. The same
   zip is installed once per user account on each host.
3. **Claude Code hooks.** The installed package adds hooks to the user settings. They load the governance into
   every session and deny every tool until the Owner has assigned the session a role.

AGE needs no Redis, no SSH, no network and no synchronisation between machines. It produces no trading signals,
places no orders, and no trading process depends on it. It is an application guardrail inside one user account,
not a security boundary.

## 1. Why AGE exists

AI sessions on SEN05 read code, run tests, write records and propose changes. Without a common frame:
- each session works from whatever context it happens to have;
- a session can act beyond its authority, for example approve its own plan or touch production;
- decisions and their reasons get lost between sessions.

AGE addresses these problems in a few ways:
- **Shared rules.** Every session starts with the same approved text.
- **Owner-assigned roles.** A session has no role until the Owner gives it one, and no tool works before that.
- **Durable records.** Decisions, tasks and risks are stored as files under version control, with the Owner's
  approval quoted and bound to an exact revision.
- **Handoff.** Each workspace keeps a short `catchup.md` that the next session reads.

AGE serves SEN05; it is not an end in itself (Level 3, Systems thinking and simplicity).

## 2. What AGE is and is not

| AGE is | AGE is not |
|---|---|
| Approved governance text delivered to Claude Code sessions | A trading component; nothing in SEN05 depends on it |
| A gate on tool use until the Owner assigns a role | A security boundary between processes of one user account |
| A record of decisions, tasks and risks in one repository on OG8 | An approval authority; only the Owner (and an MA for D1) approves |
| One package and one installation kit for Windows and Linux | A service, daemon, database or network component |

## 3. The governance model

### 3.1 Five levels

The governance source is `governance/source/SEN05_AGE_Governance_v1.4.md` (SHA-256 `508b03ec…85c5`). It is split
byte for byte into five levels:

| Level | Content |
|---|---|
| L1 Constitution | Eight principles for every AI role, an engineering adaptation of the Noble Eightfold Path (Right View … Right Concentration). |
| L2 Domain | The mission and philosophy of SEN05. Objective hierarchy: Truth → Survival → Robustness → Consistency → Profitability → Scalability. Domain principles DP01–DP14. |
| L3 System | Governance principles, systems thinking and simplicity (KISS, YAGNI, DRY), the host and module baseline, data flows and authoritative sources. |
| L4 Roles | Roles, decision classes D1–D3, work modes and approval provenance. |
| L5 Protocol | Knowledge and state, session lifecycle, work coordination, concurrency and handoff, security boundaries. |

A sixth file, the technical direction, keeps the history of the design.

### 3.2 Roles

| Role | Scope | Authority |
|---|---|---|
| System Owner (human) | Entire system | Final authority; approves D2 and D3; designates every session's role |
| Senior Auditor (SA) | Entire SEN05 | Audits and challenges with evidence; no implementation, no approval in the pilot |
| Module Architect (MA) | One module | Designs, plans, reviews the engineer's work; approves D1 in its module |
| Implementation Engineer (IE) | One module and one approved task | Implements, tests and reports evidence |

Role identity, not model capability, grants authority. A session never chooses, changes or raises its own role,
and no session designates a role for another.

### 3.3 Decision classes and approvals

| Class | Scope | Approver |
|---|---|---|
| D1 | Local work inside one module within approved boundaries | MA of the module |
| D2 | Interfaces, schemas or outputs another module consumes | Owner (pilot), after SA review |
| D3 | Production, live strategy, risk limits, infrastructure or security authority, governance text | Owner |

Every significant decision is recorded in `records/decisions/` with the following fields:
- an id and its class;
- the proposer and the approver;
- the scope;
- the exact revision approved (a Git commit or the SHA-256 of a file);
- the evidence and the status.

During the pilot an approval is **attributed, not authenticated** (provenance level P1). The record quotes the
Owner's words, but nothing proves who typed them, because every session shares one OS account (RISK-011). No agent
may record an approval the Owner did not give.

### 3.4 Evidence labels

Every statement about the running system carries one of three labels:
- `VERIFIED`: checked directly, with date and method;
- `INFERRED`: derived from notes or indirect evidence;
- `UNKNOWN`: not established.

## 4. Architecture as built

### 4.1 Components

```
OG8 (primary)                                    Any host with AGE (OG8, BO20, ...)
┌──────────────────────────────────┐             ┌──────────────────────────────────────────────┐
│ ~/Desktop/sen05_age (local Git)  │             │ per user account                             │
│  governance/  registry/  roles/  │  build      │  <base>/current/   installed release         │
│  records/  tools/age.py          │──zip──┐     │  <base>/install.json                         │
│  branch `released` = approved    │       │     │  <base>/state/     sessions, roles.jsonl     │
└──────────────────────────────────┘       │     │                                              │
                                           ▼     │  ~/.claude/settings.json  (AGE hooks added)  │
                       Installation kit (zip) ──►│        │                                     │
                       Owner copies it (Drive)   │        ▼                                     │
                                                 │  Claude Code session: context, role, gate    │
                                                 └──────────────────────────────────────────────┘
<base> = ~/.local/share/sen05_age (Linux) or %LOCALAPPDATA%\sen05_age (Windows)
```

| Component | What it is |
|---|---|
| Primary repository | `~/Desktop/sen05_age` on OG8: local Git, no remote. Holds the source, the registries and the only authoritative records. |
| Branch `released` | The approved governance. A revision takes effect when the Owner approves that commit and `released` points to it. |
| Release package | `sen05_age-1.4-69618a9.zip`, built by `tools/age.py build` from one commit; the same commit gives the same bytes. |
| Installed release | The package unpacked into `<base>/current` for one user account, checked against the manifest digest on every load. |
| Hooks | Entries in the user `settings.json` that run the installed `age.py`. Project settings, `CLAUDE.md` and memory are never written. |
| Session state | `<base>/state`: one file set per session, pruned after 30 days. `roles.jsonl` keeps one line per confirmed role and is never pruned. |
| Installation kit | `AGE_Install_Kit_v1.4.zip`: the unchanged package, the install and uninstall wrappers, `age_kit.py`, `README.md` and this paper. |

### 4.2 The release package

The Owner approves three values:

| Value | AGE 1.4 |
|---|---|
| `source_commit` | `69618a9a180bf8ae5baf5bf70e40c826e14c18c4` |
| SHA-256 of `MANIFEST.json` | `319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446` |
| SHA-256 of the zip | `a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888` |

The package holds:
- the five levels, the technical direction and the conventions;
- the three registries and the three role cards;
- `age.py` (the runtime);
- `install.sh` and `install.cmd`.

`MANIFEST.json` lists the source path and SHA-256 of every file. `age.py install` refuses, and writes nothing, if
any value differs.

### 4.3 What a session receives

Claude Code calls the installed `age.py` at three hook events.

**SessionStart** (`startup`, `clear`, `compact`) runs four parts. Each part reads only the installed release and
checks it against the manifest digest:

| Part | Content |
|---|---|
| 1 | L1 Constitution and L2 Domain |
| 2 | L3 System |
| 3 | L4 Roles and L5 Protocol |
| 4 | The role line, the REALITY line, the Owner's conventions, the role card (once a role is set), `## Now` of the workspace's `catchup.md`, the module record and its dependencies, and how to retrieve more on demand |

A load counts only when all four parts succeed from the installed release, with the mandatory text in full, within
120 seconds. The whole context is about 26,000–28,000 characters (about 8,000 tokens) and is injected once per
start, not on every prompt.

The **REALITY** line is measured at load time:

```
REALITY (measured now, local): hostname VM-BO20, VM BO20, AGE PRIMARY no, workspace Robots, module BO,
not a git repository, role MA
```

- **Hostname → VM:** looked up in `registry/systems.yaml`.
- **Workspace → module:** looked up in `registry/modules.yaml`.
- **AGE PRIMARY:** yes only on a host listed under the AGE module's `hosts`; today that is only OG8. Only the primary
  host holds records.

**UserPromptSubmit** does three things:
- **Designation.** A message that contains only `ROLE: SA`, `ROLE: MA` or `ROLE: IE` records the Owner's
  designation. The hook then prints one command, which the session runs to confirm the role. A designation is
  refused when the session already has a role, or when the Claude process runs under another Claude process (a
  nested session).
- **Release update.** If the installed release changed since the session loaded, the session gets `AGE UPDATE` with
  the changed text.
- **CLAUDE.md notice.** If the project `CLAUDE.md` changed, the hook says so once.

A fallback loads the four parts once if SessionStart never ran in that process.

**PreToolUse** (every tool, including subagents) runs the gate. A tool is allowed only when:
- the installed release can be verified;
- the session's load is complete and current;
- the session has a confirmed role. Without a role, only the exact role command is allowed.

Every failure denies the tool. A stopped process exits with code 2, which Claude Code treats as a denial:

| Failure | How it is denied |
|---|---|
| No role | the gate's own decision |
| Interpreter missing | the `\|\| exit 2` in the hook command |
| Crash | the `\|\| exit 2` in the hook command |
| Hang before Python starts | outer `timeout` 10 s (coreutils on Linux, Git for Windows `timeout.exe` on Windows) |
| Hang inside Python | a 10-second watchdog thread |

Measured gate latency (20 runs, p95): about 170 ms on OG8 (Linux) and about 404 ms on BO20 (Windows, Git Bash).

### 4.4 Role flow

1. A new session loads; part 4 says `ROLE NOT SET` and every tool is denied with `AGE GATE: no confirmed role`.
2. The Owner sends a message with only `ROLE: MA` (or SA or IE).
3. The session runs the printed command:

   ```
   "<python>" -I "<base>/current/age.py" role MA <session id>
   ```

   It writes one line to `roles.jsonl` with these fields: session id, role, designation and confirmation times,
   hostname, workspace, module, source commit and manifest digest.
4. The role card appears and tools work. After `/compact`, the governance reloads and the role stays. After resume,
   the session keeps its role and its load. Neither needs a new designation.

### 4.5 Handoff

Each workspace keeps `catchup.md` in its main checkout. Its `## Now` section has eight labelled lines and at most
1,500 characters:
- Updated, Scope, Branch, State;
- Done, Approved, Pending, Next.

A `## Log` section follows. AGE never writes this file. It injects `## Now` into every new session, or reports
`CATCHUP UNKNOWN` with a hint. The session of the module's role creates or updates the file, with the Owner's
consent.

### 4.6 Records

Records exist only in the primary repository on OG8. Other hosts use the governance read-only and create no
records. The repository holds:
- `records/decisions/` (DEC), `records/tasks/` (TASK) and `records/risks/` (RISK);
- `records/evidence/`.

`tools/age_check.py` validates the structure, the identifiers, the evidence labels, the approval bindings and the
byte-exact level slices.

## 5. Deployment and operation

### 5.1 The installation kit

The Owner deploys AGE on a host in six steps: download, extract, install, open Claude, assign the role, work.

| Kit file | Purpose |
|---|---|
| `Install_AGE.bat` / `Install_AGE.sh` | Install on Windows (double-click) or Linux (`bash`) |
| `Uninstall_AGE.bat` / `Uninstall_AGE.sh` | Uninstall; asks for `YES` |
| `sen05_age-1.4-69618a9.zip` | The approved package, unchanged |
| `age_kit.py` | Install, uninstall and the acceptance check; standard library only |
| `README.md`, `WHITE_PAPER.md`, `SHA256SUMS` | Instructions, this paper, checksums |

The wrappers find their own folder and check `age_kit.py` against its SHA-256 before running it. `age_kit.py
install` stops at the first failure and says whether anything changed. It runs six steps:
1. **Prerequisites:** Python 3.9 or newer; `timeout`, or Git for Windows.
2. **Checksums:** the zip and its manifest.
3. **Environment:**
   - no Claude process runs;
   - AGE is not installed yet;
   - the user settings are valid and do not disable hooks.
4. **Backup:** a copy of the user settings.
5. **Rehearsal:** install, verify and uninstall in a temporary profile. The settings copy must come back byte for
   byte.
6. **Install and verify:** the package's own installer, then `verify`, then a check that every setting outside AGE
   is identical to before.

`age_kit.py check <session id>`, run by the new role session, automates acceptance:
- verify, role and REALITY;
- handoff between two new sessions;
- the gate cases above and the gate latency;
- the refusal of a nested designation;
- settings outside AGE.

Only `/compact` and resume are checked by hand in the Claude panel. Uninstall restores the user settings to their
bytes before the install, or removes only the AGE hooks if other settings changed since.

Host-specific steps are never part of the kit. Examples are the removal of the old SSH pilot files on BO20 and the
clean-up on OG8. Each is a separate script with its own approval.

### 5.2 Deployment status (snapshot, 2026-12-09)

The authoritative state is in the records named here, not in this paper.

| Host | OS | Installed by | Decision | Result |
|---|---|---|---|---|
| OG8 (vm-og), primary | Ubuntu 26.04 | `run_deploy.sh` | DEC-20261208-011; clean-up DEC-20261209-002 | Accepted by the Owner ([D-OG8]) |
| BO20 (VM-BO20) | Windows Server 2022 | installation kit | DEC-20261209-003, DEC-20261209-004 | Accepted by the Owner ([B]), 19/19 criteria |

### 5.3 Changing AGE

These changes are D3 decisions approved by the Owner:
- a change to the governance text, the registries or the role cards;
- a new release package;
- a deployment on a new host.

A new package means three steps on each host: Uninstall_AGE, then the new kit, then acceptance. AGE does not update
itself.

## 6. Security and known limits

- **Guardrail, not boundary (RISK-001).** All AI sessions on a host run as one OS user. Any process of that user can:
  - edit the hooks, the state files or the installed release;
  - bypass the nested-designation refusal with `setsid` or a double fork.
- **Hooks can be switched off.** `disableAllHooks` in any settings layer turns AGE off. A session whose hooks never
  run is not gated.
- **Approvals are attributed (RISK-011).** Git authors and quoted statements are labels, not identities.
- **Single copy (RISK-017).** The primary repository has no remote. An Owner-held copy outside OG8 is the only
  independent reference.
- **Claude Code only (RISK-010).** Codex sessions do not run Claude Code hooks and are not governed by AGE.
- **Windows dependency.** Windows hosts need Git for Windows at `C:\Program Files\Git`, because hooks run in Git
  Bash.

## 7. Glossary

| Term | Meaning |
|---|---|
| Released | The Git branch holding the approved governance |
| Release package | The zip built from one commit of `released`, identified by its three values |
| Installed release | `<base>/current` on a host, verified against the manifest digest |
| Designation | The Owner's `ROLE: X` message; confirmed by the session's role command |
| Gate | The PreToolUse hook that allows or denies each tool call |
| REALITY | The line of facts measured at load time: host, VM, primary or not, workspace, module, Git state, role |
| catchup.md | The handoff file of a workspace: `## Now` and `## Log` |
| Primary host | The host of the AGE repository and records (OG8) |

## 8. References

Files in the primary repository on OG8:
- `README.md`: repository layout and validation.
- `governance/levels/`: the governance text.
- `design/session_integration.md`: hooks, load, role and gate.
- `design/approval_and_tasks.md`: decision classes, approvals and tasks.
- `package/README.md`: the release package and its installer.
- `registry/`: systems, modules and roles.
- `records/`: decisions, tasks, risks and evidence.
