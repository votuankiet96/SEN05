# DEC-20261209-011 read-only pre-checks (the Owner runs them and sends the output)

OG8 (terminal, sudo asks for the Owner's password):

```
sudo ufw status verbose
```
STOP if incoming is not deny/drop, or a rule allows 139, 445, 137 or 138.

DP6, OE10, BO20: ask the MA session on the host to run this with the Bash tool and quote the output:

```
cmd //c ver
if [ -n "$SSH_CONNECTION" ]; then echo "session: ssh"; else echo "session: local"; fi
powershell -NoProfile -Command "(Get-CimInstance Win32_OperatingSystem).Caption; (Get-SmbClientConfiguration).RequireSecuritySignature"
```
STOP for a client older than Windows Server 2012 / Windows 8 (no SMB3). "session: ssh" is not a stop, but test C1
must then pass in an SSH session too.

og18 (terminal or the MA session):

```
dpkg -l cifs-utils 2>/dev/null | grep ^ii || echo "cifs-utils absent"
ls -ld /mnt/sen05_records 2>&1
grep -c sen05 /etc/fstab
```
