#!/usr/bin/env bash
# AGE v1.4 on OG8: clean-up in one run (DEC-20261209-002, TASK-20261208-004 Plan section 6, SA A3).
#
# Every condition is checked before the first change. The first failure stops the run and prints the reason.
# The clean-up itself is the approved `age_deploy.sh cleanup`, which is not changed. It removes only:
#   - the legacy v1.3 state (~/.local/state/sen05_age) and the v1.3 caches (~/.cache/age_v13_test,
#     ~/.cache/age_v13_deploy);
#   - the Claude settings backups up to the first transition (copies stay in the audit folder, C2);
#   - the merged TASK-20261208-003 and TASK-20261208-004 worktrees and branches;
#   - age-redis.service (Redis 6381) and ~/.config/sen05_age.
# Trading components (Redis 6379, Redis 6380, we-worker) are only read. Their MainPIDs must be the same before and
# after the run.
set -Eeuo pipefail
umask 077
A="$HOME/sen05_age_audit/v14"
. "$A/deploy_vars.sh"
REPO="$HOME/Desktop/sen05_age"
T="$HOME/.local/share/sen05_age"
ACCEPT=records/evidence/DEC-20261208-011/og8_acceptance.md
APPROVAL=records/decisions/DEC-20261209-002-approve-age-v14-cleanup-og8.md
LOG="$A/run_cleanup_$(date -u +%Y%m%dT%H%M%SZ).log"
STEP=start
CHANGED=no

# The user systemd bus is set explicitly. A terminal can carry a wrong DBUS_SESSION_BUS_ADDRESS
# (deployment defect D-W1, 2026-12-09).
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"

stop() {
  echo; echo "STOPPED at step: $STEP"; echo "Reason: $1"
  if [ "$CHANGED" = no ]; then
    echo "Nothing was changed; AGE v1.4 keeps running. Send this output to MA."
  else
    echo "The clean-up had started; some legacy items may already be removed. Do not rerun. Send this output to MA."
  fi
  echo "Log: $LOG"
  exit 1
}
trap 'stop "command at line $LINENO failed (exit $?); see the line above"' ERR

running() {                    # unit, scope ("" or --user): prints the MainPID if the unit is active, else nothing
  local pid
  systemctl $2 is-active --quiet "$1" || return 0
  pid=$(systemctl $2 show -p MainPID --value "$1")
  [ -n "$pid" ] && [ "$pid" != 0 ] && echo "$pid"
  return 0
}
trading() {
  echo "redis-server MainPID $(running redis-server '')"
  echo "redis6380 MainPID $(running redis6380 '')"
  echo "we-worker MainPID $(running we-worker --user)"
}
gone() { [ ! -e "$1" ] || stop "still present after clean-up: $1"; }

main() {
  STEP="1/4 environment"; echo "== $STEP"
  local procs; procs=$( { pgrep -a -x claude; pgrep -af '(^|/)claude( |$)'; } | sort -u) || true
  [ -z "$procs" ] || stop "a claude process is running; close every Claude session (VS Code panels and terminals), then run again:
$procs"
  systemctl --user show-environment >/dev/null 2>&1 \
    || stop "the user systemd bus is not reachable at $DBUS_SESSION_BUS_ADDRESS; run this block as the desktop user on OG8"
  local u
  for u in redis-server redis6380; do [ -n "$(running "$u" '')" ] || stop "$u is not active or has no MainPID"; done
  [ -n "$(running we-worker --user)" ] || stop "we-worker is not active or has no MainPID (user service)"
  [ -n "$(running age-redis --user)" ] || stop "age-redis (Redis 6381) is not active; the clean-up expects it before removal"
  local clients; clients=$(ss -Htn state established '( sport = :6381 )')
  [ -z "$clients" ] || stop "a client is connected to Redis 6381:
$clients"
  BEFORE=$(trading); echo "$BEFORE"
  SETTINGS_SHA=$(sha256sum < "$HOME/.claude/settings.json" | cut -c1-64)
  echo "environment: OK"

  STEP="2/4 conditions C1-C5"; echo "== $STEP"
  [ "$(sha256sum < "$DEPLOY" | cut -c1-64)" = "$DS" ] || stop "age_deploy.sh differs from the approved SHA-256"
  [ "$(git -C "$REPO" rev-parse --abbrev-ref HEAD)" = main ] || stop "$REPO is not on branch main"
  git -C "$REPO" cat-file -e "main:$ACCEPT" 2>/dev/null || stop "C1: the acceptance record $ACCEPT is not on main"
  local approval; approval=$(git -C "$REPO" show "main:$APPROVAL" 2>/dev/null) || approval=""
  grep -qx 'status: approved' <<<"$approval" || stop "A3/C4: the clean-up approval $APPROVAL is not recorded as approved on main"
  local b; b=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("first_transition_backup") or "")' "$T/install.json")
  [ -n "$b" ] && [ -f "$A/settings_backups/$(basename "$b")" ] \
    || stop "C2: no copy of the first transition settings backup in $A/settings_backups"
  if [ -f "$b" ]; then
    cmp -s "$b" "$A/settings_backups/$(basename "$b")" || stop "C2: the audit copy differs from $b"
  fi
  (cd "$A" && sha256sum -c --quiet SHA256SUMS) || stop "C2/C3: the audit folder does not match SHA256SUMS"
  (cd "$HOME/sen05_age_audit" && sha256sum -c --quiet bundles.sha256) || stop "the git bundle does not match bundles.sha256"
  python3 -I "$T/current/age.py" verify || stop "C5: verify failed"
  python3 -I "$T/current/age.py" verify --repo "$REPO" || stop "C5: verify --repo failed"
  local wt
  for wt in TASK-20261208-003 TASK-20261208-004; do
    wt="$HOME/Desktop/sen05_age_worktrees/$wt"
    [ -d "$wt" ] || continue
    [ -z "$(git -C "$wt" status --porcelain)" ] || stop "worktree $wt has uncommitted or untracked files"
    git -C "$REPO" merge-base --is-ancestor "$(git -C "$wt" rev-parse HEAD)" main || stop "the branch of $wt is not merged into main"
  done
  echo "C1, A3/C4, C2, C3, C5: OK"

  STEP="3/4 clean-up"; echo "== $STEP"
  CHANGED=yes
  bash "$DEPLOY" cleanup "$ZIP" "$ZS" "$MS" "$SC" || stop "age_deploy.sh cleanup stopped; its reason is on the STOP line above"

  STEP="4/4 checks after clean-up"; echo "== $STEP"
  python3 -I "$T/current/age.py" verify || stop "verify failed after clean-up"
  python3 -I "$T/current/age.py" verify --repo "$REPO" || stop "verify --repo failed after clean-up"
  local after; after=$(trading)
  [ "$after" = "$BEFORE" ] || stop "trading MainPIDs changed:
$BEFORE
->
$after"
  [ -z "$(ss -Htln '( sport = :6381 )')" ] || stop "something still listens on port 6381"
  gone "$HOME/.config/systemd/user/age-redis.service"
  gone "$HOME/.config/sen05_age"
  gone "$HOME/.local/state/sen05_age"
  gone "$HOME/.cache/age_v13_test"
  gone "$HOME/.cache/age_v13_deploy"
  gone "$HOME/Desktop/sen05_age_worktrees/TASK-20261208-003"
  gone "$HOME/Desktop/sen05_age_worktrees/TASK-20261208-004"
  [ "$(sha256sum < "$HOME/.claude/settings.json" | cut -c1-64)" = "$SETTINGS_SHA" ] || stop "~/.claude/settings.json changed"
  (cd "$A" && sha256sum -c --quiet SHA256SUMS) || stop "the audit folder no longer matches SHA256SUMS"
  { echo "post-cleanup $(date -u +%FT%TZ)"; echo "$after"; echo "settings.json $SETTINGS_SHA (unchanged)"
    echo "main $(git -C "$REPO" rev-parse main)  released $(git -C "$REPO" rev-parse released)"
    ls "$HOME"/sen05_age_audit/*.bundle; } > "$A/post_cleanup_state.txt"
  (cd "$A" && sha256sum post_cleanup_state.txt >> SHA256SUMS)
  cat "$A/post_cleanup_state.txt"
  echo
  echo "CLEANUP OK: legacy AGE v1.3 and Redis 6381 removed; AGE v1.4 verified; trading MainPIDs unchanged."
  echo "Evidence stays in ~/sen05_age_audit. Next: reopen Claude in sen05_age, send ROLE: MA, and paste this output."
}

trap - ERR
set +e
main 2>&1 | tee -a "$LOG"
exit "${PIPESTATUS[0]}"
