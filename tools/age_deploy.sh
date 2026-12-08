#!/usr/bin/env bash
# AGE v1.4 deployment on OG8 (TASK-20261208-004, Plan 6 and 7). Run by the Owner from a plain terminal, never under
# Claude, and only after a deployment decision that binds the three package values and this script's SHA-256.
#   age_deploy.sh preflight|deploy|verify|rollback|cleanup <zip> <zip_sha256> <manifest_sha256> <source_commit>
set -euo pipefail

CMD=${1:-}
[ $# -eq 5 ] || { echo "usage: $0 preflight|deploy|verify|rollback|cleanup <zip> <zip_sha256> <manifest_sha256> <source_commit>" >&2; exit 2; }
ZIP=$(realpath -- "$2"); ZIP_SHA=$3; MANIFEST_SHA=$4; COMMIT=$5

BASE_REVISION=aa3268bff7eb4c3dcbbb35481b726540e8f0fa69
V13_SCRIPT_SHA_HEAD=478ae593
V13_SCRIPT_SHA_TAIL=5875
REPO="$HOME/Desktop/sen05_age"
AUDIT="$HOME/sen05_age_audit"
INSTALL="$HOME/.local/share/sen05_age"
SETTINGS="$HOME/.claude/settings.json"
LEGACY_STATE="$HOME/.local/state/sen05_age"
V13_CACHE="$HOME/.cache/age_v13_deploy"
EV3=records/evidence/TASK-20261208-003
EV4=records/evidence/TASK-20261208-004
PY=$(command -v python3)
WHITELIST=(tools/age.py package VERSION governance/levels roles/conventions.md roles/cards registry)
GIT_ID=(-c user.name="AGE deploy (Owner-run)" -c user.email=noreply@localhost)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

die() { echo "STOP: $*" >&2; exit 1; }
say() { echo "== $*"; }
g() { git -C "$REPO" "$@"; }

no_claude() {
  if pgrep -x claude >/dev/null || pgrep -f '(^|/)claude( |$)' >/dev/null; then
    die "a claude process is running; close every Claude session first"
  fi
}

package_tool() {               # the age.py of the approved zip, after checking the zip
  [ "$(sha256sum "$ZIP" | cut -d' ' -f1)" = "$ZIP_SHA" ] || die "zip SHA-256 differs from the approved value"
  [ -f "$WORK/pkg/age.py" ] || "$PY" -I -c 'import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$ZIP" "$WORK/pkg"
  echo "$WORK/pkg/age.py"
}

reference_scan() {             # nothing outside AGE may still point at the legacy tool
  local f hits=0
  shopt -s nullglob
  local files=("$HOME"/.claude/settings*.json "$HOME"/.codex/AGENTS.md "$HOME"/.claude/CLAUDE.md
               "$HOME"/Desktop/*/.claude/settings*.json "$HOME"/Desktop/*/CLAUDE.md
               "$HOME"/Desktop/*_worktrees/*/.claude/settings*.json "$HOME"/Desktop/*_worktrees/*/CLAUDE.md
               "$HOME"/.claude/projects/*/memory/*)
  shopt -u nullglob
  for f in "${files[@]}"; do
    [ -f "$f" ] || continue
    case "$f" in
      "$SETTINGS"|"$REPO"/.claude/settings.json|"$HOME"/Desktop/sen05_age_worktrees/*) continue ;;   # replaced, merged away, cleaned up
    esac
    if grep -qE 'tools/age_redis\.py|sen05_age/tools' "$f"; then echo "legacy reference: $f" >&2; hits=1; fi
  done
  [ "$hits" = 0 ] || die "legacy references outside AGE (list above)"
}

preflight() {
  say "preflight"
  no_claude
  [ "$(g rev-parse --abbrev-ref HEAD)" = main ] || die "$REPO is not on branch main"
  [ -z "$(g status --porcelain)" ] || die "$REPO has uncommitted changes"
  g cat-file -e "$COMMIT^{commit}" || die "source_commit $COMMIT is not in the repository"
  g merge-base --is-ancestor released main || die "released is not an ancestor of main"
  if g merge-base --is-ancestor "$COMMIT" main; then      # only allowed after a rollback, which reverted it
    [ -n "$(merged_commit)" ] && ! on_main tools/age.py || die "source_commit is already in main"
  fi
  # N2: main must not have changed a whitelist file since the candidate's base
  g diff --quiet "$BASE_REVISION" main -- "${WHITELIST[@]}" \
    || die "main changed whitelist files since $BASE_REVISION: $(g diff --name-only "$BASE_REVISION" main -- "${WHITELIST[@]}" | tr '\n' ' ')"
  local tool; tool=$(package_tool)
  "$PY" -I - "$tool" "$ZIP" "$ZIP_SHA" "$MANIFEST_SHA" "$COMMIT" <<'PY'
import importlib.util, pathlib, sys
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("age", sys.argv[1]); age = importlib.util.module_from_spec(spec); spec.loader.exec_module(age)
age.read_package(pathlib.Path(sys.argv[2]), *sys.argv[3:6])
PY
  reference_scan
  echo "preflight OK"
}

preserve_evidence() {          # C1, before any change
  say "preserving evidence"
  mkdir -p "$AUDIT"; chmod 700 "$AUDIT"
  local bundle="$AUDIT/sen05_age-$(date -u +%Y%m%dT%H%M%SZ).bundle"
  g bundle create "$bundle" --all
  g bundle verify "$bundle" >/dev/null
  sha256sum "$bundle" | tee -a "$AUDIT/bundles.sha256"
  local tool; tool=$(package_tool)
  mkdir -p "$REPO/$EV3" "$REPO/$EV4"
  "$PY" -I "$tool" export-evidence "$LEGACY_STATE/sessions" "$REPO/$EV4/legacy_session_roles.jsonl"
  local script_sha; script_sha=$(sha256sum "$V13_CACHE/age_v13_deploy.sh" | cut -d' ' -f1)
  [[ $script_sha == "$V13_SCRIPT_SHA_HEAD"*"$V13_SCRIPT_SHA_TAIL" ]] || die "age_v13_deploy.sh differs from the bound script"
  cp "$V13_CACHE/age_v13_deploy.sh" "$V13_CACHE/deploy.log" "$REPO/$EV3/"
  local tests; tests=$(find "$HOME/.cache" -maxdepth 3 -name og8-local-tests-20261208.log -print -quit)
  [ -n "$tests" ] || die "og8-local-tests-20261208.log not found under ~/.cache"
  cp "$tests" "$REPO/$EV3/"
  "$PY" -I "$REPO/tools/age_check.py" "$REPO" >"$WORK/check.log" || { cat "$WORK/check.log"; die "validator (secret scan) failed; evidence not committed"; }
  g add -- "$EV3" "$EV4/legacy_session_roles.jsonl"
  g diff --cached --quiet || g "${GIT_ID[@]}" commit -q -m "TASK-20261208-004: legacy evidence preserved before deployment (C1)" \
    -- "$EV3" "$EV4/legacy_session_roles.jsonl"
}

merged_commit() {              # the merge of source_commit on main, if any
  g log --merges --format='%H %P' main | awk -v c="$COMMIT" '$3==c {print $1; exit}'
}

on_main() { g cat-file -e "main:$1" 2>/dev/null; }

last_change() {                # newest first-parent commit of main that added (A) or removed (D) tools/age.py
  g log --first-parent --diff-merges=first-parent --no-renames --diff-filter="$1" --format=%H -1 main -- tools/age.py | head -n1
}

revert_commit() {              # revert a commit on main and move released with it
  local parents; parents=$(g rev-list --parents -n1 "$1" | wc -w)
  local mainline=(); [ "$parents" -le 2 ] || mainline=(-m 1)
  g "${GIT_ID[@]}" revert --no-edit "${mainline[@]}" "$1" >/dev/null || { g revert --abort || true; die "revert of $1 failed"; }
  g update-ref refs/heads/released "$(g rev-parse main)" "$(g rev-parse released)"
}

deploy() {
  preflight
  preserve_evidence
  say "install (before the merge; tools/age_redis.py is still there)"
  local tool; tool=$(package_tool)
  "$PY" -I "$tool" install "$ZIP" "$ZIP_SHA" "$MANIFEST_SHA" "$COMMIT"
  "$PY" -I "$tool" verify
  say "merge"
  if [ -n "$(merged_commit)" ]; then
    revert_commit "$(last_change D)"                       # merged and rolled back before: bring the candidate back
  else
    g "${GIT_ID[@]}" merge --no-ff -q -m "Merge AGE v1.4 candidate $COMMIT (TASK-20261208-004)" "$COMMIT" \
      || { g merge --abort || true; die "merge failed; run: $0 rollback"; }
    g update-ref refs/heads/released "$(g rev-parse main)" "$(g rev-parse released)"
  fi
  say "released against the installed manifest"
  if ! "$PY" -I "$tool" verify --repo "$REPO"; then
    echo "released differs from the installed release: rolling back" >&2
    rollback
    die "deployment rolled back"
  fi
  echo "deploy OK: open new Claude sessions for the acceptance checks"
}

verify() {
  "$PY" -I "$INSTALL/current/age.py" verify --repo "$REPO"
}

rollback() {
  say "rollback to v1.3"
  no_claude
  if [ -n "$(merged_commit)" ] && on_main tools/age.py; then
    revert_commit "$(last_change A)"
  fi
  if [ -f "$INSTALL/install.json" ]; then
    local backup tool
    backup=$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("first_transition_backup") or "")' "$INSTALL/install.json")
    [ -n "$backup" ] && [ -f "$backup" ] || die "no first_transition_backup recorded; settings not changed"
    tool=$(package_tool)
    "$PY" -I "$tool" uninstall
    cp -p -- "$backup" "$SETTINGS"
    cmp -s "$backup" "$SETTINGS" || die "settings were not restored byte for byte"
    echo "settings restored from $backup"
  else
    echo "no AGE package installed; settings not changed"
  fi
  on_main tools/age_redis.py || die "tools/age_redis.py is not on main"
  "$PY" -I "$REPO/tools/age_redis.py" install --check
}

cleanup() {                    # only after the Owner accepted OG8
  say "cleanup"
  no_claude
  verify
  [ -n "$(merged_commit)" ] || die "the candidate is not merged"
  ! grep -qs 'tools/age_redis\.py' "$HOME"/.claude/settings*.json "$HOME"/Desktop/*/.claude/settings*.json \
    || die "a settings file still calls tools/age_redis.py"
  g cat-file -e "main:$EV4/legacy_session_roles.jsonl" || die "legacy_session_roles.jsonl is not committed"
  g diff --quiet main -- "$EV3" "$EV4" || die "evidence has uncommitted changes"
  ls "$AUDIT"/*.bundle >/dev/null || die "no git bundle in $AUDIT"
  local before after u
  before=$(for u in redis-server redis6380; do systemctl show -p MainPID --value "$u"; done; systemctl --user show -p MainPID --value we-worker)

  local first
  first=$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("first_transition_backup") or "")' "$INSTALL/install.json")
  if [ -n "$first" ]; then          # backups of v1.3 and the first transition backup: this one and older
    for f in "$SETTINGS".age-bak-*; do
      [ -f "$f" ] && [[ ! "$f" > "$first" ]] && rm -f -- "$f"
    done
  fi
  rm -rf -- "$LEGACY_STATE" "$HOME/.cache/age_v13_test" "$V13_CACHE"
  local name
  for name in TASK-20261208-003 TASK-20261208-004; do
    local wt="$HOME/Desktop/sen05_age_worktrees/$name" branch
    [ -d "$wt" ] || continue
    branch=$(git -C "$wt" rev-parse --abbrev-ref HEAD)
    g worktree remove "$wt"
    g branch -d "$branch"
  done

  systemctl --user stop age-redis.service
  systemctl --user disable age-redis.service
  rm -f -- "$HOME/.config/systemd/user/age-redis.service" "$HOME/.config/systemd/user/default.target.wants/age-redis.service"
  systemctl --user daemon-reload
  rm -rf -- "$HOME/.config/sen05_age"

  if ss -ltn | grep -q ':6381 '; then die "something still listens on 6381"; fi
  after=$(for u in redis-server redis6380; do systemctl show -p MainPID --value "$u"; done; systemctl --user show -p MainPID --value we-worker)
  [ "$before" = "$after" ] || die "MainPID of redis-server, redis6380 or we-worker changed: $before / $after"
  ls "$AUDIT"/*.bundle
  echo "cleanup OK"
}

case "$CMD" in
  preflight|deploy|verify|rollback|cleanup) "$CMD" ;;
  *) die "unknown command $CMD" ;;
esac
