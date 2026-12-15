# AGE release package

One package for Linux and Windows. It installs once per user account. Needs Python 3.9 or newer, plus coreutils
`timeout` (Linux) or Git for Windows in `C:\Program Files\Git` (Windows); nothing else is installed. Loading governance needs no Redis, Git or network.

The Owner approves three values for a package: `source_commit`, the SHA-256 of `MANIFEST.json` and the SHA-256 of
the zip file. The same zip file is used on every host.

## Install

Close every Claude Code session. Check the zip's SHA-256 (`sha256sum <zip>` / `Get-FileHash <zip>`), unzip it into
an empty folder, then run from that folder:

```
Linux:    sh install.sh    <zip> <zip_sha256> <manifest_sha256> <source_commit>
Windows:  install.cmd      <zip> <zip_sha256> <manifest_sha256> <source_commit>
```

The installer refuses, and writes nothing, if a value does not match or the user `settings.json` is not valid JSON.
It copies the package to `~/.local/share/sen05_age` (Linux) or `%LOCALAPPDATA%\sen05_age` (Windows) and adds the AGE
hooks to the **user** `settings.json`, keeping a byte-exact backup. Project settings are never written.

## Verify, roll back, uninstall

Run with the same Python, using the installed tool (`<base>` is the install folder above):

```
python3 -I <base>/current/age.py verify                 # exit 0: files, manifest, digests, hooks, interpreter in order
python3 -I <base>/current/age.py verify --repo <repo>   # primary host: released equals the installed release
python3 -I <base>/current/age.py rollback               # back to the previous release
python3 -I <base>/current/age.py uninstall              # remove the AGE hooks and release; state and role log stay
```

## Use

1. Open Claude Code. The governance loads; part 6 says `ROLE NOT SET` and every tool is denied.
2. The Owner sends a message that contains only `ROLE: PA` or `ROLE: PM`. A session that holds a role of AGE 1.x (SA, MA, IE) is not designated again: open a new session.
3. The AI runs the one command the hook prints; the role card appears and tools work.

## catchup.md

Each workspace keeps `catchup.md` in its main checkout. AGE never writes it. With the Owner's consent, the session of
the module's role creates it, and never overwrites an existing file:

```markdown
## Now
- Updated: <date, session>
- Scope: <host, workspace>
- Branch: <branch, or: not a git repository>
- State: <current state>
- Done: <completed>
- Approved: <approved decisions>
- Pending: <open work>
- Next: <next permitted step>

## Log
- <date>: <line>
```

## Known limits

- AGE is an application guardrail, not a security boundary: whoever can write the user account's files can change
  hooks, state or the installed release.
- If any settings layer (user, project, local, managed) sets `disableAllHooks`, no AGE hook runs and there is no gate.
  `verify` reports it for the user settings only.
- A session whose hooks never run is not gated.
