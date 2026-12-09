---
id: DEC-20261209-011
type: decision
title: "DEC-A: read-only SMB3 share of the AGE records on OG8 for BO20, OE10, DP6 and og18"
class: D3
status: proposed
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: null, identity: null}
provenance: {level: P0, evidence: null}
subject_revision: {kind: git-commit, value: null}
scope: >
  Infrastructure only. On OG8: install the samba package, a read-only bind mount of
  ~/Desktop/sen05_age/records at /srv/sen05_age_records, the share [sen05_records], the system account age_ro and
  four ufw rules (445/tcp from 10.11.12.6, .10, .18, .20). On DP6, OE10 and BO20: one stored Windows credential for
  age_ro. On og18: cifs-utils if absent, mount point /mnt/sen05_records, one fstab automount line and a root-only
  credentials file. Security, offline and reconnect acceptance as below; rollback as below. Not in scope: governance,
  runtime, role cards, registry or kit (DEC-20261209-012); any trading process, service, configuration or
  connection; Redis, SQL Server, DE, OE, DF; any reboot; any other share, account or firewall rule.
date_proposed: "2026-12-09"
date_decided: null
supersedes: []
related: [DEC-20261209-012, DEC-20261209-006, RISK-001, RISK-006, RISK-017]
---

## Context

Owner decision "AGE 1.5 Architecture and Deployment" (2026-12-09): OG8 is the only AGE Primary; only `records/` of
sen05_age is shared, by SMB3, read-only for BO20, OE10, DP6 and og18; read-only is enforced by Samba, a bind mount
and the filesystem; every VM starts and works without OG8 (offline-first).

Read-only survey of OG8 by MA-AGE, 2026-12-09 (VERIFIED unless marked):

| Item | Finding |
|---|---|
| OS, network | Ubuntu 26.04 LTS; one interface eth0 10.11.12.8/24 (no ZeroTier on OG8) |
| Samba | not installed (no /etc/samba, smbd and nmbd inactive); candidate 2:4.23.6+dfsg-1ubuntu2.4; NFS not installed; cifs-utils installed |
| Ports | nothing listens on 139, 445 or 2049 |
| Firewall | ufw active; `/etc/default/ufw` DEFAULT_INPUT_POLICY="DROP"; the rules (user.rules, root only) are UNKNOWN until pre-check P1 |
| Filesystem | records and /srv on the same ext4 root; records 2.1 MB; every file o+r, every directory o+x; no symlink; no key-like file name; umask 0002 |
| Paths | /home/administrator is 750 (a bind mount avoids opening it); /srv/sen05 exists, purpose unknown, not touched |
| Accounts | no age_ro; interactive sudo only (the Owner runs every sudo command) |
| Clients | DP6, OE10 and BO20 run Windows (check outputs); og18 Ubuntu 26.04 (survey); cifs-utils on og18 UNKNOWN |

OG8 must not be rebooted for this work: WE's Redis 6379 on OG8 is not persistent (RISK-006).

## Decision (proposed)

### Pre-checks (read-only; the Owner sends the output; any STOP condition ends the run)

Commands: records/evidence/DEC-20261209-011/prechecks.md.
- P1 OG8 ufw: STOP if incoming is not deny/drop or any rule allows 139, 445, 137 or 138.
- P2 DP6, OE10, BO20, in the Claude Code session that will use the share: STOP for a client without SMB3 (older
  than Windows Server 2012 / Windows 8). A session that runs through SSH is not a stop, but test C1 must pass in that
  kind of session: a key-based SSH logon may be unable to use a stored Windows credential. This OG8 session itself
  runs through SSH from DEV22 (VERIFIED), so the Windows sessions may too (UNKNOWN).
- P3 og18: whether cifs-utils is installed; /mnt/sen05_records and the fstab entry must not exist yet.

### OG8 (the Owner runs; every command is sudo-gated)

1. Install with no service start: `printf '#!/bin/sh\nexit 101\n' | sudo tee /usr/sbin/policy-rc.d >/dev/null && sudo chmod 755 /usr/sbin/policy-rc.d && sudo apt-get install -y --no-install-recommends samba; sudo rm -f /usr/sbin/policy-rc.d; systemctl is-active smbd nmbd`
   (expected: inactive inactive; ufw DROP is the second barrier).
2. `sudo cp -n /etc/samba/smb.conf /etc/samba/smb.conf.dist`, then replace `/etc/samba/smb.conf` with exactly:

   ```
   [global]
      server role = standalone server
      interfaces = lo eth0
      bind interfaces only = yes
      disable netbios = yes
      smb ports = 445
      server min protocol = SMB3
      server signing = mandatory
      server smb encrypt = required
      map to guest = never
      restrict anonymous = 2
      load printers = no
      printing = bsd
      printcap name = /dev/null
      disable spoolss = yes
      hosts allow = 127.0.0.1 10.11.12.6 10.11.12.10 10.11.12.18 10.11.12.20
      hosts deny = ALL
      logging = file
      max log size = 1000
   [sen05_records]
      path = /srv/sen05_age_records
      read only = yes
      valid users = age_ro
      browseable = no
      follow symlinks = no
      wide links = no
      hide dot files = yes
      csc policy = disable
   ```
   `testparm -s` must report no error. `csc policy = disable` stops Windows Offline Files from caching the share.
3. `sudo systemctl disable --now nmbd; sudo systemctl mask nmbd`
4. `sudo useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin age_ro && sudo smbpasswd -a age_ro`
   (the Owner types the password; it is never written in a record, script, log or chat).
5. `sudo mkdir /srv/sen05_age_records && echo '/home/administrator/Desktop/sen05_age/records /srv/sen05_age_records none bind,ro 0 0' | sudo tee -a /etc/fstab && sudo systemctl daemon-reload && sudo mount /srv/sen05_age_records && findmnt -no OPTIONS /srv/sen05_age_records`
   (must contain `ro`; `findmnt --verify` must pass).
6. `sudo systemctl enable --now smbd`
7. Server-side tests S1-S5 (below), then `for ip in 10.11.12.6 10.11.12.10 10.11.12.18 10.11.12.20; do sudo ufw allow from $ip to any port 445 proto tcp comment 'AGE records'; done; sudo ufw status numbered`

### Clients

- Windows (DP6, OE10, BO20), as the account that runs Claude Code: `cmdkey /add:10.11.12.8 /user:age_ro /pass`
  (the Owner types the password at the prompt). No drive letter; sessions use the UNC path
  `\\10.11.12.8\sen05_records` (Git Bash: `//10.11.12.8/sen05_records`). The credential persists across reboots and
  is used again after each reconnect.
- og18: `sudo apt-get install -y cifs-utils` only if P3 shows it absent (client tools, no service). Then
  `sudo install -m 600 /dev/null /root/.sen05_records.cred && sudo nano /root/.sen05_records.cred` (the Owner types
  `username=age_ro` and `password=…`), `sudo mkdir /mnt/sen05_records`, and one line in /etc/fstab:

  ```
  //10.11.12.8/sen05_records /mnt/sen05_records cifs ro,credentials=/root/.sen05_records.cred,vers=3.1.1,seal,uid=administrator,gid=administrator,file_mode=0444,dir_mode=0555,cache=none,soft,echo_interval=10,noauto,nofail,_netdev,x-systemd.automount,x-systemd.mount-timeout=20,x-systemd.idle-timeout=300 0 0
  ```
  then `sudo systemctl daemon-reload && sudo systemctl start mnt-sen05_records.automount`. `noauto` with automount
  mounts only on first access; `nofail` and the mount timeout keep boot and access from waiting on OG8; `soft`
  returns an error instead of hanging; `cache=none` serves no stale data.

### Acceptance

Dedicated test data: `records/evidence/DEC-20261209-011/share_probe.txt`, SHA-256
`6a6da6aac05aa4f45e8967e53e985da24bc04c4cecfaf0bf8f5aeacbb229e6ad`, tracked in git, so an unexpected change is
detected and restored.

Server side, on OG8:
- S1 `findmnt -no OPTIONS /srv/sen05_age_records` contains `ro`.
- S2 `sudo -u age_ro touch /srv/sen05_age_records/evidence/DEC-20261209-011/x` fails (read-only file system).
- S3 `sudo -u age_ro ls /home/administrator` fails (permission denied).
- S4 anonymous access fails: `sudo mkdir /mnt/age_share_test && sudo mount -t cifs //127.0.0.1/sen05_records /mnt/age_share_test -o guest,vers=3.1.1`
  is refused; `testparm -s` shows only the share [sen05_records].
- S5 a read-write CIFS mount through localhost, so the server alone must refuse:
  `sudo mount -t cifs //127.0.0.1/sen05_records /mnt/age_share_test -o rw,username=age_ro,vers=3.1.1,seal`
  (password prompt), run the client tests C1-C6 against it with `S=/mnt/age_share_test` as root, then
  `sudo umount /mnt/age_share_test && sudo rmdir /mnt/age_share_test`.

Each client (DP6, OE10, BO20, og18), run by its MA session with the Bash tool (guide: DEC-20261209-012 evidence),
with `S=//10.11.12.8/sen05_records` on Windows or `S=/mnt/sen05_records` on og18, `D=$S/evidence/DEC-20261209-011`:
- C1 read: `timeout 30 sha256sum $D/share_probe.txt` gives the SHA-256 above.
- C2 modify: `timeout 30 sh -c "echo x >> $D/share_probe.txt"` fails.
- C3 rename: `timeout 30 mv $D/share_probe.txt $D/share_probe.renamed` fails.
- C4 delete: `timeout 30 rm -f $D/share_probe.txt` fails, and C1 still passes.
- C5 create: `timeout 30 touch $D/new.txt` fails.
- C6 create directory: `timeout 30 mkdir $D/newdir` fails.
Then on OG8: `git status --short records` is empty and the probe SHA-256 is unchanged.

Network scope:
- N1 from a host not in the list (for example DEV22): port 445 on 10.11.12.8 is closed
  (`Test-NetConnection 10.11.12.8 -Port 445` False).
- N2 `sudo ufw status numbered` shows exactly the four AGE rules for 445 and no rule for 139/137/138.

Offline and reconnect (controlled; OG8 only; no client is restarted; trading untouched):
- O1 the Owner stops the share on OG8 for at most 10 minutes: `sudo systemctl stop smbd`.
- O2 on each client, `time timeout 30 ls $S` fails within 30 s (no hang), and an ordinary tool call in the same
  Claude session still runs (gate unaffected).
- O3 a session asked to continue work that depends on a Global Record reports UNKNOWN and pauses only that work.
- O4 `sudo systemctl start smbd`; on each client C1 passes again without the Owner re-entering a credential.

Persistence across reboot is verified statically, because no VM is rebooted for this work:
`systemctl is-enabled smbd` = enabled; `systemctl is-enabled nmbd` = masked; `findmnt --verify` passes on OG8 and
og18; `cmdkey /list` shows the 10.11.12.8 entry on each Windows host. It stays INFERRED until a natural reboot, after
which C1 is run once.

## Consequences and limits

- New network service on OG8, limited by interface, ufw (4 IPs), Samba hosts allow, user age_ro, SMB3 with signing
  and encryption required. One read account is shared by four hosts; IP limits within one /24 are not strong
  identity (RISK-001 class).
- If a client cannot meet SMB3, signing or encryption, the run stops for that client; the standard is not lowered.
- Every AI session in an account that holds the credential can read `records/` (2.1 MB of records and evidence; no
  secret by the repository check). Nothing outside `records/` is shared.
- Readers may see a record while OG8 is editing it; the record's status and a re-read decide (DEC-20261209-012).
- Nothing in AGE runtime, gate, trading or boot depends on the share.

## Rollback

- OG8: `for ip in 10.11.12.6 10.11.12.10 10.11.12.18 10.11.12.20; do sudo ufw delete allow from $ip to any port 445 proto tcp; done; sudo systemctl disable --now smbd; sudo umount /srv/sen05_age_records`, remove the fstab line, `sudo rmdir /srv/sen05_age_records; sudo smbpasswd -x age_ro; sudo userdel age_ro; sudo systemctl unmask nmbd; sudo apt-get purge -y samba`.
- Windows: `cmdkey /delete:10.11.12.8`.
- og18: `sudo systemctl stop mnt-sen05_records.automount mnt-sen05_records.mount`, remove the fstab line,
  `sudo systemctl daemon-reload; sudo rm /root/.sen05_records.cred; sudo rmdir /mnt/sen05_records`; purge cifs-utils
  only if this decision installed it.
- AGE runtime and every session keep working throughout; rollback of DEC-20261209-012 is separate.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 after the read-only OG8 survey, on the Owner decision
  "AGE 1.5 Architecture and Deployment". Probe file created and hashed. Nothing installed or configured.
