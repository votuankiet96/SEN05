---
id: RISK-DE-005
title: DE services stop when the administrator login session ends (Linger=no)
severity: medium
status: mitigated (2026-12-10 06:05 UTC)
owner: Owner (D3: production host setting)
created: 2026-12-10
evidence: ["loginctl show-user administrator: Linger=no (2026-12-10)", "CLAUDE.md 7.4"]
---
All DE units are systemd --user services. Without linger they live only while a session of the user exists. A
logout/reboot without login stops signal generation silently. Fix is `loginctl enable-linger administrator` (D3).

## Resolution 2026-12-10
Owner ran `sudo loginctl enable-linger administrator` (D3, Owner action) at 06:05 UTC. Verified by MA-DE at 06:05:39:
Linger=yes; /var/lib/systemd/linger/administrator present; 5 DE units active, NRestarts=0, start times unchanged
(runners 05/12 18:01:12, publisher 06/12 16:16:12); publisher still logging. Not yet verified: automatic start after
a real reboot (expected from WantedBy=default.target + linger). Rollback: `sudo loginctl disable-linger administrator`.
