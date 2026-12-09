#!/usr/bin/env bash
# AGE v1.4 on OG8: back to v1.3 in one run (DEC-20261208-011), only before acceptance and with every Claude session
# closed. Calls the approved `age_deploy.sh rollback`. It reverts the merge, uninstalls, and restores
# ~/.claude/settings.json byte for byte from first_transition_backup.
# SA A4: non-AGE settings changed after the install are undone. This script lists the key names that differ, never
# their values; the data stays in the backup that `uninstall` made.
set -Eeuo pipefail
A="$HOME/sen05_age_audit/v14"
. "$A/deploy_vars.sh"
LOG="$A/run_rollback_$(date -u +%Y%m%dT%H%M%SZ).log"
STEP=start
stop() { echo; echo "DỪNG ở bước: $STEP"; echo "Nguyên nhân: $1"; echo "Log: $LOG"; echo "Gửi output này cho MA."; exit 1; }
trap 'stop "lệnh ở dòng $LINENO lỗi (exit $?); xem dòng ngay phía trên"' ERR

main() {
  STEP="1/3 không còn session Claude"; echo "== $STEP"
  local procs; procs=$( { pgrep -a -x claude; pgrep -af '(^|/)claude( |$)'; } | sort -u) || true
  [ -z "$procs" ] || stop "còn tiến trình claude, cần đóng mọi session Claude rồi chạy lại:
$procs"
  [ "$(sha256sum < "$DEPLOY" | cut -c1-64)" = "$DS" ] || stop "age_deploy.sh khác SHA-256 đã duyệt"
  [ "$(sha256sum < "$ZIP" | cut -c1-64)" = "$ZS" ] || stop "zip khác SHA-256 đã duyệt"

  STEP="2/3 rollback"; echo "== $STEP"
  sha256sum "$HOME/.claude/settings.json" | tee "$A/rollback_state.txt"
  bash "$DEPLOY" rollback "$ZIP" "$ZS" "$MS" "$SC" || stop "age_deploy.sh rollback dừng; lý do ở dòng STOP phía trên"

  STEP="3/3 so phần settings ngoài AGE"; echo "== $STEP"
  python3 -I - <<'EOF'
import glob, json, os
backups = sorted(glob.glob(os.path.expanduser("~/.claude/settings.json.age-bak-*")))
bak, cur = backups[-1], os.path.expanduser("~/.claude/settings.json")       # newest: made by uninstall just now
a, b = json.load(open(bak)), json.load(open(cur))
keys = [k for k in sorted((set(a) | set(b)) - {"hooks"}) if a.get(k) != b.get(k)]
other = lambda s: sorted(h.get("command", "") for gs in (s.get("hooks") or {}).values() for g in gs
                         for h in g.get("hooks", []) if "sen05_age" not in h.get("command", ""))
print("settings ngay trước rollback:", bak)
print("khóa ngoài AGE khác nhau:", keys or "không có")
print("hook ngoài AGE khác nhau:", "có" if other(a) != other(b) else "không")
EOF
  echo
  echo "ROLLBACK OK: OG8 chạy lại AGE v1.3. Nếu có khóa khác nhau ở trên mà muốn giữ, đặt lại bằng tay (ví dụ chọn lại model)."
  echo "Triển khai lại cần quyết định mới của Owner."
}

trap - ERR
set +e
main 2>&1 | tee -a "$LOG"
exit "${PIPESTATUS[0]}"
