---
id: DEC-20261209-011
type: decision
title: "DEC-A: read-only SMB3 share of the AGE records on OG8 for BO20, OE10, DP6 and og18, set up by the 1.5 kit"
class: D3
status: revoked
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Owner chấp thuận hướng thiết kế của: DEC-20261209-011 — Global Records Infrastructure.
    DEC-20261209-012 — Governance 1.5, Global and Local Records. Owner phê duyệt Gate 1 về kiến trúc, phạm vi
    implementation, thiết kế Universal Installation Kit, cập nhật Governance, Role Cards, White Paper và kế hoạch
    nghiệm thu như báo cáo tại commit 32ff8b8." Implementation notes: "Không tự thiết lập Samba Server nếu chưa xác
    định chắc chắn host là AGE Primary và chưa có xác nhận của Owner." "Trên OG8, kiểm chứng read-only qua SMB bằng
    tài khoản đọc; không nhầm với quyền ghi hợp lệ tại đường dẫn gốc của AGE." "Chỉ tái sử dụng credentials đúng tài
    khoản đọc được phê duyệt." "INSTALL OK (AGE local) chỉ được báo khi các kiểm tra cài đặt local thực sự đạt, bất kể
    trạng thái kết nối Global Records." No installation or infrastructure change on any VM before Gate 2.
subject_revision: {kind: git-commit, value: 32ff8b817a4187aaf3c437abb7dcf6ecf7467ddd}
scope: >
  The infrastructure below, created only by the AGE 1.5 Universal Installation Kit (DEC-20261209-012) with the
  Owner typing every sudo and share password. On OG8: the samba package, a read-only bind mount of
  ~/Desktop/sen05_age/records at /srv/sen05_age_records, the share [sen05_records], the system account age_ro and
  four ufw rules (445/tcp from DP6, OE10, og18, BO20). On DP6, OE10 and BO20: one stored Windows credential for
  age_ro in the account that runs Claude Code. On og18: cifs-utils if absent, /mnt/sen05_records, one fstab
  automount line and a root-only credentials file. Not in scope: any other share, account, firewall rule,
  credential or mount; any trading process, service, configuration or connection; Redis, SQL Server, DE, OE, DF;
  any reboot.
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: []
related: [DEC-20261209-012, DEC-20261209-006, RISK-001, RISK-006, RISK-017]
---

## Context

The Owner decided the AGE 1.5 architecture (2026-12-09):
- OG8 is the only AGE Primary.
- Only `records/` of sen05_age is shared, by SMB3, read-only for BO20, OE10, DP6 and og18.
- Read-only is enforced by Samba, a bind mount and the filesystem.
- Every VM starts and works without OG8.

The Owner then directed ("Simplify AGE 1.5 Deployment") that one Universal Installation Kit does everything needed.
So this decision states the infrastructure and its acceptance, and DEC-20261209-012 states the kit that creates it.

Read-only survey of OG8 by MA-AGE, 2026-12-09 (VERIFIED unless marked):

| Item | Finding |
|---|---|
| OS, network | Ubuntu 26.04 LTS; one interface eth0 10.11.12.8/24 |
| Samba | Not installed (no /etc/samba; smbd and nmbd inactive). Candidate 2:4.23.6+dfsg-1ubuntu2.4. NFS not installed; cifs-utils installed. |
| Ports | Nothing listens on 139, 445 or 2049. |
| Firewall | ufw active; `/etc/default/ufw` DEFAULT_INPUT_POLICY="DROP". The rules themselves are UNKNOWN (readable by root only); the kit reads them first. |
| Filesystem | records and /srv on the same ext4 root; records 2.1 MB; every file o+r, every directory o+x; no symlink; no key-like file name; umask 0002 |
| Paths | /home/administrator is 750 (a bind mount avoids opening it); /srv/sen05 exists, purpose unknown, not touched |
| Accounts | No age_ro. sudo is interactive (the Owner types the password). |
| Clients | DP6, OE10 and BO20 run Windows; og18 Ubuntu 26.04; cifs-utils on og18 UNKNOWN |
| Sessions | This OG8 session runs through SSH from DEV22; Windows sessions may too (UNKNOWN). A key-based SSH logon may be unable to use a stored Windows credential: the kit reports that as NOT VERIFIED and does not work around it. |

OG8 is not rebooted for this work: WE's Redis 6379 on OG8 is not persistent (RISK-006).

## Decision (proposed)

### Server, OG8 only

- **Package:** `samba`, installed with `--no-install-recommends` while `/usr/sbin/policy-rc.d` forbids service
  starts. Nothing listens before the configuration below is in place; ufw DROP is the second barrier.
- **Stop conditions, read first:**
  - ufw incoming is not deny/drop;
  - a rule already allows 139, 445, 137 or 138;
  - an existing `/etc/samba/smb.conf` that is not the package default;
  - an existing account `age_ro`;
  - an existing `/srv/sen05_age_records` or fstab line for it.
- **`/etc/samba/smb.conf`**, exactly as below. The package default is kept as `smb.conf.dist`.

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
  `testparm -s` must pass. `csc policy = disable` stops Windows Offline Files from caching the share.
- **Services:** nmbd disabled and masked; smbd enabled.
- **Account:** `useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin age_ro`, then
  `smbpasswd -a age_ro` (the Owner types the password).
- **fstab:** `/home/administrator/Desktop/sen05_age/records /srv/sen05_age_records none bind,ro 0 0`, mounted at once.
- **ufw:** `allow from <ip> to any port 445 proto tcp comment 'AGE records'` for 10.11.12.6, .10, .18 and .20. These
  rules are added only after the server tests pass.

### Clients

**Windows (DP6, OE10, BO20):**
- A credential for target `10.11.12.8`, user `age_ro`, stored with `cmdkey` in the account that runs Claude Code. The
  Owner types the password at the prompt.
- No drive letter. Path `\\10.11.12.8\sen05_records`.
- An existing credential for that target is used if it works, and is never overwritten.

**Linux (og18):**
- cifs-utils, only if absent (client tools, no service).
- `/root/.sen05_records.cred` with mode 600. The Owner types the password.
- The mount point `/mnt/sen05_records`.
- One fstab line, exactly:

  ```
  //10.11.12.8/sen05_records /mnt/sen05_records cifs ro,credentials=/root/.sen05_records.cred,vers=3.1.1,seal,uid=administrator,gid=administrator,file_mode=0444,dir_mode=0555,cache=none,soft,echo_interval=10,noauto,nofail,_netdev,x-systemd.automount,x-systemd.mount-timeout=20,x-systemd.idle-timeout=300 0 0
  ```
  `uid` and `gid` are the account that runs the kit.
- How the line behaves:
  - the mount happens on first access only;
  - `nofail`, the mount timeout and `soft` keep boot and access from waiting on OG8;
  - `cache=none` serves no stale data.
- An identical existing line is reused. A different line, or a different mount on that path, stops the step.

**Persistence:**
- smbd and the bind mount are enabled at boot.
- The Windows credential and the og18 fstab line persist. They reconnect on the next access after a network loss or
  restart, without the Owner.

## Acceptance

**Dedicated test data:** `records/evidence/DEC-20261209-011/share_probe.txt`, SHA-256
`6a6da6aac05aa4f45e8967e53e985da24bc04c4cecfaf0bf8f5aeacbb229e6ad`. It is tracked in git, so a change is detected
and restored.

**Server (the kit, on OG8):**
- S1: the bind mount is `ro`.
- S2: age_ro cannot create a file in it (read-only file system).
- S3: age_ro cannot list /home/administrator.
- S4: guest access is refused, and `testparm -s` shows only [sen05_records].
- S5: through a read-write CIFS mount on 127.0.0.1, every change C2-C6 is refused.

**Client (the kit on each of the four hosts; also in `age_kit.py check` from the Claude session):**
- C1: the probe reads with the SHA-256 above.
- C2 append, C3 rename, C4 delete, C5 create file, C6 create directory: all fail, each within 30 s.
- C1 still passes afterwards.
- Then, on OG8, `git status --short records` is empty.

**Network:**
- N1: port 445 on OG8 is closed from a host not in the list (for example DEV22).
- N2: ufw shows exactly the four AGE rules for 445 and none for 139/137/138.

**Offline and reconnect** (controlled, OG8 only; no client restarted; trading untouched):
- O1: the Owner stops smbd on OG8 for at most 10 minutes.
- O2: on each client, C1 fails within 30 s, and the Claude session's tools still run (gate unaffected).
- O3: a session asked to continue work that depends on a Global Record reports UNKNOWN and pauses only that work.
- O4: after smbd starts again, C1 passes with no credential entered.

**Persistence across reboot** is verified statically, because no VM is rebooted:
- smbd enabled, nmbd masked;
- `findmnt --verify` passes on OG8 and og18;
- `cmdkey /list` shows the entry on each Windows host.

It stays INFERRED until a natural reboot, after which C1 is run once.

## Consequences and limits

- New network service on OG8, limited by: the interface, ufw (four IPs), Samba `hosts allow`, the user age_ro, and
  SMB3 with signing and encryption required. One read account serves four hosts. IP limits inside one /24 are not
  strong identity (RISK-001 class).
- A client that cannot meet SMB3, signing or encryption stays NOT VERIFIED. The standard is not lowered.
- Every AI session in an account holding the credential can read `records/`. The repository check found no secret
  there.
- Readers may see a record while OG8 edits it. Its status and a re-read decide (Level 5 in DEC-20261209-012).
- Nothing in AGE runtime, gate, trading or boot depends on the share.

## Removal and rollback

`Uninstall_AGE` keeps all of the above, so an upgrade needs no password again. Removal happens only on request:
- **Client:** `age_kit.py records-disconnect` removes the Windows credential for 10.11.12.8 / age_ro, or on og18 the
  exact fstab line, the credentials file and the empty mount point. It removes only items that match what the kit
  wrote; cifs-utils stays.
- **Server (OG8):** `age_kit.py records-server-remove` removes the four ufw rules; disables smbd; removes the bind
  mount, its fstab line and /srv/sen05_age_records; removes the Samba user and the account age_ro; unmasks nmbd;
  purges samba; and restores `smb.conf.dist`. It shows the list first and needs YES. The white paper names the
  command only, because it carries no address or account name.

AGE runtime and every session keep working throughout.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 after the read-only OG8 survey, on the Owner decision
  "AGE 1.5 Architecture and Deployment". Probe file created and hashed. Nothing installed or configured.
- 2026-12-09: revised before any approval on the Owner directive "Simplify AGE 1.5 Deployment". The same
  infrastructure is now created by the 1.5 kit instead of manual commands. Rules for existing configuration and
  `records-disconnect` were added. prechecks.md is replaced by the kit's own stop conditions and stays as a record.
  Nothing installed or configured.
- 2026-12-09: approved by the Owner at Gate 1 (P1, quoted above), bound to commit 32ff8b8. Gate 1 approved (design and scope); the infrastructure is created only by the 1.5 kit after Gate 2 of DEC-20261209-012.
- 2026-12-10: infrastructure deployment authorized by the Owner with Gate 2 of DEC-20261209-012 (quoted there),
  by the official kit ac121296… only. OG8 pre-check (read-only, VERIFIED): no Samba, account age_ro, server path,
  fstab line or listener on 139/445; the probe hash matches. ufw rules still UNKNOWN until the kit reads them as root.
- 2026-12-10: revoked by the Owner (P1, MA-AGE session edf57712). Cause, VERIFIED on BO20: the Windows client test
  C1-C6 passed from the interactive logon (install_20261210T032220Z), but the Claude session reached from DEV22 by
  key-based SSH could not read the share (check_20261210T032700Z: C1 `OSError errno 22 winerror None`), the limit
  stated under Sessions above. Owner: "b nhé, tôi sẽ chạy trên DEV22 và ssh qua các máy để code, nên claude code vẫn
  sẽ mở từ VS Code tại DEV22. ... quan trọng làm tại local và các AI đó làm theo quy chuẩn. Nếu phần global quá phức
  tạp thì remove luôn"; MA-AGE recommended removal (no Windows session can use the share; it costs an SMB service,
  account and ufw rules; og18 alone would need a production fstab change); the Owner ran the removal. Removed:
  OG8 by `records-server-remove` (records_server_remove_20261210T034001Z: four ufw 445 rules deleted, smbd disabled,
  AGE fstab line removed, age_ro removed, nmbd unmasked, samba purged, smb.conf.dist restored) plus, by the Owner,
  `umount` and `rmdir /srv/sen05_age_records` (kit defect: `os.path.ismount` does not detect a bind mount on the same
  filesystem, so the kit skipped umount); BO20 credential by `cmdkey /delete:10.11.12.8` (kit defect: filtered
  `cmdkey /list:<host>` prints `Target: 10.11.12.8`, the kit expects `target=`, so `records-disconnect` stopped
  safely with "could not be read"; the Owner deletes it by hand after the one-entry age_ro output was read;
  `* NONE *` to be confirmed in the BO20 re-check). Verified on OG8:
  ufw identical to the 03:07Z baseline (active, default deny incoming, no 445 rule); no 139/445 listener; smbd and
  nmbd inactive; age_ro absent; samba purged; fstab without the AGE line, `findmnt --verify` 0 errors; age.py verify
  OK; check_20261210T034801Z 15 PASS 0 FAIL, GLOBAL RECORDS NOT VERIFIED (share absent, as intended). Left on
  purpose: samba-common, samba-common-bin, group sambashare (harmless); kit unchanged (both defects affect only the
  removed share path). Governance and runtime unchanged: Level 5 still names the share; sessions on other hosts
  report a Global Record as UNKNOWN and the Owner pastes it when needed. O1-O4 no longer apply.
