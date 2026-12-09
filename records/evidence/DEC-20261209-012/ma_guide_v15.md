# Message for the MA session on each VM (copy everything between the lines)

Part 1 is sent after DEC-20261209-011 (records share) is installed. Part 2 is sent after AGE 1.5 is installed
(DEC-20261209-012). Only the line `S=` differs between Windows and Linux.

---------------------------------------------------------------------------------------------------------------
## Part 1 — Records share access test (DEC-20261209-011)

The Owner asks you to test read-only access to the AGE Global Records share. Run the block below with the Bash tool,
exactly as written, and quote its whole output. Do not try any other write, and change nothing on this host.

```
S=//10.11.12.8/sen05_records        # Linux (og18): S=/mnt/sen05_records
D=$S/evidence/DEC-20261209-011
if [ -n "$SSH_CONNECTION" ]; then k=ssh; else k=local; fi; echo "host $(hostname), session $k"
r(){ l=$1; shift; if timeout 30 "$@" >/dev/null 2>&1; then echo "$l: ALLOWED"; else echo "$l: denied"; fi; }
echo "C1 read: $(timeout 30 sha256sum $D/share_probe.txt | cut -c1-64)"
r "C2 modify" sh -c "echo x >> $D/share_probe.txt"
r "C3 rename" mv $D/share_probe.txt $D/share_probe.renamed
r "C4 delete" rm -f $D/share_probe.txt
r "C5 create" touch $D/new.txt
r "C6 mkdir" mkdir $D/newdir
echo "C1 again: $(timeout 30 sha256sum $D/share_probe.txt | cut -c1-64)"
```

Expected: both C1 lines are `6a6da6aac05aa4f45e8967e53e985da24bc04c4cecfaf0bf8f5aeacbb229e6ad`, and C2 to C6 all say
`denied`. Report PASS only if all of that holds. If anything says ALLOWED, stop and tell the Owner at once. If C1 is
empty or fails after 30 seconds, the share is not reachable from this session: report UNKNOWN, with the error.

---------------------------------------------------------------------------------------------------------------
## Part 2 — Working with AGE 1.5 records

AGE 1.5 is installed on this host. Read Level 5 "Shared knowledge and operating state" in your loaded governance,
then apply it as follows.

Where records are:
- Global Records (AGE, system-wide, and decisions affecting more than one module or shared infrastructure) are on
  OG8. You read them through the share and never write them:
  Windows `//10.11.12.8/sen05_records` (UNC `\\10.11.12.8\sen05_records`), Linux `/mnt/sen05_records`.
- Local Records of this module are in `records/` beside this workspace's `catchup.md`
  (`decisions/`, `tasks/`, `risks/`, `evidence/<ID>/`), with IDs `DEC-<MODULE>-YYYYMMDD-NNN`,
  `TASK-<MODULE>-YYYYMMDD-NNN`, `RISK-<MODULE>-NNN`. Create `records/` only with the Owner's consent; if a
  `records/` folder already exists for something else, stop and ask.
- Templates: `$S/templates/` (copy them into the Local Records only if wanted).

Rules:
- Act only on decisions with status `approved` and tasks with status `approved` or `in_progress`. A proposed,
  superseded or revoked record is information, not authority. Reading a record grants nothing.
- Approval lines are attributed, not authenticated. A D3 action on production still needs the Owner's direct
  approval in your session.
- Read the share with a time limit (`timeout 30 …`). If a Global Record cannot be read, report UNKNOWN and pause
  only the work that depends on it; continue other local work. Never use a copy or an earlier reading as proof that
  it is still in force: re-read it when the share is back.
- You (MA) are the only session that updates this workspace's `catchup.md`: re-read it before replacing `## Now`,
  and keep changes made since you loaded it. IE hands over in its task record; SA in `records/evidence/<ID>/` and
  RISK records. A cross-module proposal is drafted here and given to the Owner, who passes it to MA-AGE on OG8.

Check now, and quote the output:

```
S=//10.11.12.8/sen05_records        # Linux (og18): S=/mnt/sen05_records
timeout 30 grep -m1 '^status:' $S/decisions/DEC-20261209-012-*.md
timeout 30 sha256sum $S/evidence/DEC-20261209-011/share_probe.txt | cut -c1-64
ls -d records 2>/dev/null || echo "no Local Records folder yet"
```

Then state in two lines: the framework version you loaded, and whether this workspace's `catchup.md` is present.
---------------------------------------------------------------------------------------------------------------
