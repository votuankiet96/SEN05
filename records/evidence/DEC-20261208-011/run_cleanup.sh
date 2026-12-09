#!/usr/bin/env bash
# AGE v1.4 on OG8: clean-up in one run. Run only after the Owner has accepted [D-OG8] and approved the clean-up
# (SA A3); MA records both before handing out this block. Calls the approved `age_deploy.sh cleanup`. That step
# removes the legacy state, the v1.3 caches, the settings backups up to the first transition, the TASK-003 and
# TASK-004 worktrees and branches, age-redis.service (Redis 6381) and ~/.config/sen05_age.
# It also checks, and stops if one fails:
#   C1 acceptance recorded on main; C2 and C3 audit copies intact (SHA256SUMS);
#   C5 verify and verify --repo pass and no Claude session is open; trading MainPIDs unchanged.
# C4 (off-VM copy) is the Owner's statement in the clean-up approval.
set -Eeuo pipefail
A="$HOME/sen05_age_audit/v14"
. "$A/deploy_vars.sh"
REPO="$HOME/Desktop/sen05_age"
T="$HOME/.local/share/sen05_age"
ACCEPT=records/evidence/DEC-20261208-011/og8_acceptance.md
LOG="$A/run_cleanup_$(date -u +%Y%m%dT%H%M%SZ).log"
STEP=start
stop() { echo; echo "DỪNG ở bước: $STEP"; echo "Nguyên nhân: $1"; echo "Log: $LOG"; echo "Gửi output này cho MA."; exit 1; }
trap 'stop "lệnh ở dòng $LINENO lỗi (exit $?); xem dòng ngay phía trên"' ERR

main() {
  STEP="1/3 điều kiện C1, C2, C3, C5"; echo "== $STEP"
  local procs; procs=$( { pgrep -a -x claude; pgrep -af '(^|/)claude( |$)'; } | sort -u) || true
  [ -z "$procs" ] || stop "còn tiến trình claude, cần đóng mọi session Claude rồi chạy lại:
$procs"
  [ "$(sha256sum < "$DEPLOY" | cut -c1-64)" = "$DS" ] || stop "age_deploy.sh khác SHA-256 đã duyệt"
  git -C "$REPO" cat-file -e "main:$ACCEPT" 2>/dev/null || stop "C1: chưa có biên bản nghiệm thu $ACCEPT trên main"
  local b; b=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("first_transition_backup") or "")' "$T/install.json")
  [ -n "$b" ] && [ -f "$A/settings_backups/$(basename "$b")" ] || stop "C2: chưa có bản sao first_transition_backup trong $A/settings_backups"
  (cd "$A" && sha256sum -c --quiet SHA256SUMS) || stop "C2/C3: bản sao trong $A không khớp SHA256SUMS"
  python3 -I "$T/current/age.py" verify || stop "C5: verify không đạt"
  echo "C1, C2, C3, C5: OK"

  STEP="2/3 cleanup"; echo "== $STEP"
  bash "$DEPLOY" cleanup "$ZIP" "$ZS" "$MS" "$SC" || stop "age_deploy.sh cleanup dừng; lý do ở dòng STOP phía trên"

  STEP="3/3 kiểm tra sau cleanup"; echo "== $STEP"
  python3 -I "$T/current/age.py" verify --repo "$REPO" || stop "verify --repo không đạt sau cleanup"
  ! ss -ltn | grep -q ':6381 ' || stop "vẫn có tiến trình nghe cổng 6381"
  (cd "$A" && sha256sum -c --quiet SHA256SUMS) || stop "bản sao audit không còn khớp SHA256SUMS"
  ls "$HOME"/sen05_age_audit/*.bundle
  echo
  echo "CLEANUP OK: legacy AGE v1.3 và Redis 6381 đã gỡ; bằng chứng giữ trong ~/sen05_age_audit."
}

trap - ERR
set +e
main 2>&1 | tee -a "$LOG"
exit "${PIPESTATUS[0]}"
