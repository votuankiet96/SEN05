#!/bin/bash
# AGE v1.3 deployment stage [D] of TASK-20261208-003, as approved by DEC-20261208-008 (bound by SHA-256).
# The Owner runs it from a plain terminal (not under Claude), in one sitting (SA condition C4):
#   bash ~/.cache/age_v13_deploy/age_v13_deploy.sh deploy      # undo: ... rollback
# Every step before the "yes" prompt only reads. It stops at the first failure and says what was done.
# Log and state: ~/.cache/age_v13_deploy/{deploy.log,rollback.log,state}
# Test only: AGE_DEPLOY_REPO=<independent clone> with a temporary HOME (and AGE_REDIS_PORT for a test Redis).
set -euo pipefail
REAL_REPO=/home/administrator/Desktop/sen05_age
X=1d0f6a57e0870d91408dee956c250e5824d06462
BRANCH=task/TASK-20261208-003-v13
OLD_RELEASED=263ca0cab8b8f6b57d2b4b5e30a49cc4697f4562
BASE=497cd405bb292b32e288c1f0f443ea572bdf9c70
DEC=DEC-20261208-008
REPO=${AGE_DEPLOY_REPO:-$REAL_REPO}
DIR=$HOME/.cache/age_v13_deploy
STATE=$DIR/state
SETTINGS=$HOME/.claude/settings.json
gitw() { git -C "$1" -c user.name="System Owner (AGE deploy)" -c user.email=noreply@localhost "${@:2}"; }

say() { printf '%s %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
die() { say "STOP: $*"; [ -f "$STATE" ] && say "done so far: $(tr '\n' ' ' < "$STATE")" && say "undo: bash $0 rollback"; exit 1; }
put() { echo "$1=$2" >> "$STATE"; }
get() { sed -n "s/^$1=//p" "$STATE" | tail -1; }
age() { python3 -I "$REPO/tools/age_redis.py" "$@"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
under_claude() {
  local p=$$
  while [ -n "$p" ] && [ "$p" -gt 1 ]; do
    [ "$(ps -o comm= -p "$p" 2>/dev/null)" = claude ] && return 0
    p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')
  done
  return 1
}
preflight() {
  if [ -n "${AGE_DEPLOY_REPO:-}" ]; then
    [ "$(realpath "$REPO")" != "$REAL_REPO" ] || { echo "refused: AGE_DEPLOY_REPO is the real repository"; exit 1; }
    say "TEST MODE: repository $REPO, HOME $HOME"
  else
    unset AGE_REDIS_PORT
    if under_claude; then echo "refused: run this from a plain terminal, not under Claude (C4)"; exit 1; fi
  fi
  [ "$(uname -s)" = Linux ] || die "Linux only"
  for c in git python3 timeout sha256sum; do command -v "$c" >/dev/null || die "missing $c"; done
  [ "$(git -C "$REPO" symbolic-ref --short HEAD)" = main ] || die "the checkout $REPO is not on main"
  [ -z "$(git -C "$REPO" status --porcelain)" ] || die "the checkout $REPO has uncommitted changes"
}
confirm() { local a; read -r -p "$1 Type yes: " a; [ "$a" = yes ] || { say "nothing changed"; exit 0; }; }

deploy() {
  mkdir -p "$DIR"
  exec > >(tee -a "$DIR/deploy.log") 2>&1
  say "AGE v1.3 deploy, $DEC, final commit $X"
  preflight
  [ ! -e "$STATE" ] || { echo "refused: $STATE exists (an earlier run); see $DIR/deploy.log"; exit 1; }
  say "1/7 preflight (read only)"
  [ "$(git -C "$REPO" rev-parse "refs/heads/$BRANCH")" = "$X" ] || die "$BRANCH is not at $X"
  [ "$(git -C "$REPO" rev-parse refs/heads/released)" = "$OLD_RELEASED" ] || die "released is not at $OLD_RELEASED"
  [ "$(git -C "$REPO" merge-base main "$X")" = "$BASE" ] || die "merge base of main and $X is not $BASE"
  other=$(git -C "$REPO" diff --name-only "$BASE" main | grep -vE '^(records/|catchup\.md$)' || true)
  [ -z "$other" ] || die "main changed outside records/ and catchup.md since $BASE: $other"
  ! git -C "$REPO" worktree list --porcelain | grep -qx 'branch refs/heads/released' || die "released is checked out in a worktree"
  [ -f "$SETTINGS" ] || die "$SETTINGS not found"
  MAIN=$(git -C "$REPO" rev-parse main); PRE=$(sha "$SETTINGS")
  say "main $MAIN, released $OLD_RELEASED, settings sha256 $PRE"
  say "2/7 test the merge in a throwaway clone (about 2 minutes)"
  T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
  git clone -q --no-local "$REPO" "$T/c"
  gitw "$T/c" merge -q --no-ff --no-edit "$X" >/dev/null
  (cd "$T/c" && python3 -I tools/age_check.py "$T/c" >"$T/1" 2>&1) || { tail -5 "$T/1"; die "age_check failed on the merge"; }
  (cd "$T/c" && python3 -I tools/test_age_check.py >"$T/2" 2>&1) || { tail -5 "$T/2"; die "test_age_check failed"; }
  (cd "$T/c" && python3 -I tools/test_age_redis.py >"$T/3" 2>&1) || { tail -5 "$T/3"; die "test_age_redis failed"; }
  TREE=$(git -C "$T/c" rev-parse 'HEAD^{tree}')
  say "age_check: $(grep 'passed checks' "$T/1"); test_age_check: $(grep '^Ran' "$T/2"); test_age_redis: $(grep '^Ran' "$T/3"); $(grep 'max characters' "$T/3")"
  confirm "Preflight and tests passed. Merge $X into main, fast-forward released, publish to Redis 6381, install the AGE hooks into $SETTINGS?"
  put PRE_SHA "$PRE"; put MAIN_BEFORE "$MAIN"
  say "3/7 merge into main"
  [ "$(git -C "$REPO" rev-parse main)" = "$MAIN" ] || die "main moved during the tests"
  gitw "$REPO" merge -q --no-ff -m "Merge $BRANCH at ${X:0:7}: AGE v1.3 (TASK-20261208-003, $DEC)" "$X"
  MERGE=$(git -C "$REPO" rev-parse HEAD); put MERGE "$MERGE"
  [ "$(git -C "$REPO" rev-parse 'HEAD^{tree}')" = "$TREE" ] || die "merged tree differs from the tested tree"
  say "4/7 released -> $MERGE (fast-forward only)"
  git -C "$REPO" fetch -q . main:released || die "released cannot fast-forward to main"
  put RELEASED_MOVED 1
  [ "$(git -C "$REPO" rev-parse released)" = "$MERGE" ] || die "released is not $MERGE"
  git -C "$REPO" show released:roles/cards/MA.md | grep -qx 'governance_version: "1.3"' || die "released:roles/cards/MA.md does not say 1.3"
  say "released:roles/cards/MA.md says governance_version 1.3"
  say "5/7 publish to Redis 6381, check"
  age publish || die "publish failed"
  age check || die "check failed"
  say "6/7 install the hooks"
  out=$(age install) || { echo "$out"; die "install failed"; }
  echo "$out"
  BACKUP=$(sed -n 's/^backup: //p' <<<"$out"); [ -n "$BACKUP" ] || die "install printed no backup path"
  put BACKUP "$BACKUP"; put INSTALLED 1
  [ "$(sha "$BACKUP")" = "$PRE" ] || die "backup differs from the settings before install"
  age install --check || die "install --check does not report installed"
  say "7/7 restore drill: restore the backup, check, install again"
  cp -p "$BACKUP" "$SETTINGS"
  [ "$(sha "$SETTINGS")" = "$PRE" ] || die "restore did not give sha256 $PRE"
  if age install --check >/dev/null; then die "install --check reports installed after the restore"; fi
  say "restored: sha256 $PRE, not installed"
  out=$(age install) || { echo "$out"; die "second install failed"; }
  echo "$out"
  age install --check || die "install --check does not report installed after the second install"
  python3 -I -c 'import json,sys
a,b=(json.load(open(p)) for p in sys.argv[1:]); a.pop("hooks",None); b.pop("hooks",None); sys.exit(a!=b)' "$BACKUP" "$SETTINGS" \
    || die "settings keys other than hooks changed"
  say "DONE: main = released = $MERGE; hooks installed in $SETTINGS (backup $BACKUP)"
  say "Claude processes still running (their sessions run without the gate until reloaded): $(pgrep -c -x claude || true)"
  say "Next: in each VS Code window run 'Developer: Reload Window'; open a new Claude session in sen05_age, send ROLE: MA,"
  say "then ask the MA for the post-deploy checks (TASK-20261208-003 Handoff). Undo: bash $0 rollback"
}

rollback() {
  mkdir -p "$DIR"
  exec > >(tee -a "$DIR/rollback.log") 2>&1
  say "AGE v1.3 rollback, $DEC"
  preflight
  [ -f "$STATE" ] || { echo "no $STATE: nothing to roll back"; exit 1; }
  MERGE=$(get MERGE); BACKUP=$(get BACKUP); PRE=$(get PRE_SHA); MOVED=$(get RELEASED_MOVED)
  say "recorded: merge ${MERGE:-none}, released moved ${MOVED:-no}, backup ${BACKUP:-none}, settings sha256 before $PRE"
  confirm "Restore the settings backup (drops Claude Code preference changes made since install), revert the merge on main with -m 1, fast-forward released, publish?"
  if [ -n "$BACKUP" ]; then
    cp -p "$BACKUP" "$SETTINGS"
    say "settings restored: sha256 $(sha "$SETTINGS") (before install: $PRE)"
    if age install --check >/dev/null; then die "install --check still reports installed"; fi
  fi
  if [ -n "$MERGE" ]; then
    git -C "$REPO" merge-base --is-ancestor "$MERGE" main || die "merge $MERGE is not on main"
    gitw "$REPO" revert -m 1 --no-edit "$MERGE" >/dev/null
    say "reverted on main: $(git -C "$REPO" log -1 --format='%h %s')"
    [ -z "$(git -C "$REPO" diff "$(get MAIN_BEFORE)" HEAD -- . ':!records' ':!catchup.md')" ] \
      || die "main differs from $(get MAIN_BEFORE) outside records/ and catchup.md"
    if [ -n "$MOVED" ]; then
      git -C "$REPO" fetch -q . main:released || die "released cannot fast-forward to main"
      say "released -> $(git -C "$REPO" rev-parse released)"
      age publish || die "publish failed"
      age check || die "check failed"
    fi
  fi
  mv "$STATE" "$STATE.rolled-back-$(date -u +%Y%m%dT%H%M%SZ)"
  say "ROLLED BACK. Reload every VS Code window; sessions then run the earlier version."
}

case "${1:-}" in
  deploy) deploy ;;
  rollback) rollback ;;
  *) echo "usage: bash $0 deploy|rollback"; exit 2 ;;
esac
