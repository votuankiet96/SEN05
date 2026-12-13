#!/usr/bin/env bash
# AGE v1.4 on OG8 in one run (DEC-20261208-011). The Owner runs it from a plain terminal after closing every Claude
# session. It only calls the approved age_deploy.sh with the approved zip, and adds checks before and after.
# Steps: no Claude session, approved files, state before, `age_deploy.sh deploy` (preflight, evidence, install, merge,
# verify --repo), checks after (verify, released, trading MainPIDs, Redis 6381 still up, bundle), backup copies.
# It stops at the first failure and says why. Log: ~/sen05_age_audit/v14/run_deploy_<time>.log
set -Eeuo pipefail
A="$HOME/sen05_age_audit/v14"
. "$A/deploy_vars.sh"
REPO="$HOME/Desktop/sen05_age"
T="$HOME/.local/share/sen05_age"
LOG="$A/run_deploy_$(date -u +%Y%m%dT%H%M%SZ).log"
STEP=start

stop() {
  echo
  echo "DỪNG ở bước: $STEP"
  echo "Nguyên nhân: $1"
  if [ -f "$T/install.json" ]; then
    echo "AGE v1.4 đã được cài (một phần hoặc toàn bộ). Chạy khối Rollback trong hướng dẫn, rồi gửi output cho MA."
  else
    echo "Chưa cài gì; hệ thống vẫn là AGE v1.3. Gửi output này cho MA."
  fi
  echo "Log: $LOG"
  exit 1
}
trap 'stop "lệnh ở dòng $LINENO lỗi (exit $?); xem dòng ngay phía trên"' ERR
pids() {
  for u in redis-server redis6380; do echo "$u MainPID $(systemctl show -p MainPID --value "$u")"; done
  echo "we-worker MainPID $(systemctl --user show -p MainPID --value we-worker)"
}
backup_of() { python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("first_transition_backup") or "")' "$1"; }

main() {
  STEP="1/5 không còn session Claude"; echo "== $STEP"
  local procs; procs=$( { pgrep -a -x claude; pgrep -af '(^|/)claude( |$)'; } | sort -u) || true
  [ -z "$procs" ] || stop "còn tiến trình claude, cần đóng mọi session Claude rồi chạy lại:
$procs"

  STEP="2/5 đúng file đã duyệt"; echo "== $STEP"
  [ "$(sha256sum < "$ZIP" | cut -c1-64)" = "$ZS" ] || stop "zip $ZIP khác SHA-256 đã duyệt"
  [ "$(sha256sum < "$DEPLOY" | cut -c1-64)" = "$DS" ] || stop "age_deploy.sh khác SHA-256 đã duyệt"
  git -C "$REPO" show "$SC:tools/age_deploy.sh" | cmp -s - "$DEPLOY" || stop "age_deploy.sh khác bản trong commit $SC"
  [ ! -e "$T/install.json" ] || stop "đã có bản cài trong $T; không chạy deploy lần hai"
  echo "zip, script: OK"

  STEP="3/5 ghi trạng thái trước"; echo "== $STEP"
  BEFORE=$(pids)
  { echo "pre-deploy $(date -u +%FT%TZ)"; sha256sum "$HOME/.claude/settings.json"
    echo "main $(git -C "$REPO" rev-parse main)  released $(git -C "$REPO" rev-parse released)"
    echo "$BEFORE"; echo "age-redis $(systemctl --user is-active age-redis || true)"; } | tee "$A/pre_deploy_state.txt"

  STEP="4/5 preflight, bằng chứng, cài, merge, verify --repo"; echo "== $STEP"
  bash "$DEPLOY" deploy "$ZIP" "$ZS" "$MS" "$SC" || stop "age_deploy.sh deploy dừng; lý do ở dòng STOP phía trên"

  STEP="5/5 kiểm tra sau deploy, lưu backup"; echo "== $STEP"
  python3 -I "$T/current/age.py" verify || stop "verify không đạt (A2)"
  python3 -I "$T/current/age.py" verify --repo "$REPO" || stop "verify --repo không đạt"
  [ "$(git -C "$REPO" rev-parse released)" = "$(git -C "$REPO" rev-parse main)" ] || stop "released khác main"
  local after; after=$(pids)
  [ "$after" = "$BEFORE" ] || stop "MainPID của Redis 6379/6380 hoặc we-worker đã đổi:
$BEFORE
->
$after"
  systemctl --user is-active --quiet age-redis || stop "age-redis (Redis 6381) không còn chạy; bước này không được dừng nó"
  ls "$HOME"/sen05_age_audit/*.bundle >/dev/null 2>&1 || stop "không có git bundle trong ~/sen05_age_audit"
  local b; b=$(backup_of "$T/install.json")
  [ -n "$b" ] && [ -f "$b" ] || stop "install.json không ghi first_transition_backup"
  cp -p "$b" "$A/settings_backups/"
  local ij; ij="install.json.at-deploy-$(date -u +%Y%m%dT%H%M%SZ)"
  cp -p "$T/install.json" "$A/$ij"
  chmod 600 "$A/settings_backups/$(basename "$b")" "$A/$ij"
  (cd "$A" && sha256sum "settings_backups/$(basename "$b")" "$ij" >> SHA256SUMS && sha256sum -c --quiet SHA256SUMS) \
    || stop "kiểm SHA256SUMS của thư mục audit không đạt"
  { echo "post-deploy $(date -u +%FT%TZ)"; sha256sum "$HOME/.claude/settings.json"
    echo "main $(git -C "$REPO" rev-parse main)  released $(git -C "$REPO" rev-parse released)"
    echo "$after"; echo "age-redis active"; ls "$HOME"/sen05_age_audit/*.bundle; } | tee "$A/post_deploy_state.txt"

  echo
  echo "DEPLOY OK: AGE v1.4 đã cài trên OG8 ($SC)."
  echo "Tiếp theo: Developer: Reload Window ở mọi cửa sổ VS Code, mở session mới trong sen05_age và gửi: ROLE: MA"
  echo "Chưa mở session trong ~/Desktop/sen05_age_worktrees/TASK-20261208-003 hoặc ~/.cache/age_v13_test cho tới khi cleanup."
}

trap - ERR
set +e
main 2>&1 | tee -a "$LOG"
exit "${PIPESTATUS[0]}"
