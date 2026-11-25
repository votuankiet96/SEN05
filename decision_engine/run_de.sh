#!/usr/bin/env bash

# DE launcher for Ubuntu/Linux: operates DE the way the operator really works with it, grouped by how risky each action is.
#   VIEW (changes nothing):                  1 Status, 2 View logs
#   CHANGE (asks first, states consequences): 3 Load config, 4 Restart, 5 Start / Stop
#   ADVANCED:                                6 Run one process by hand, view the journal
# DE is 5 systemd user processes (de-runner@<module>.<source>, de-publisher@<source>).
# The process list is derived from de/src/de_config.yaml (every candle source that has symbols: one runner per name under strategies: and trends:, and one publisher)
# and is re-read every time an item is chosen, so you can edit the config and use it straight away. The config on Redis is versioned: item 3 loads it and the
# running processes switch to the new version by themselves, no restart. Python code, Redis addresses and BRAND-NEW strategies/trends need a restart or an extra
# process (items 4, 5).
# Environment: DE_LAUNCH_MODE=current (do not open new terminal windows, run in the current terminal), DE_SAFE_WAIT=off (restart without waiting for a quiet moment),
# DE_VERIFY_WAIT=<seconds> (longest wait for the check after a change, default 40).
# Application logs go ONLY to files de/logs/de_run_*.log.

set -u
export PYTHONDONTWRITEBYTECODE=1

APP_TITLE="DE Launcher"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY_CMD="./.venv/bin/python"
UNIT_SRC_DIR="$APP_DIR/de/deploy"
UNIT_DEST_DIR="$HOME/.config/systemd/user"
RUNNER_TEMPLATE="de-runner@.service"
PUBLISHER_TEMPLATE="de-publisher@.service"
CONFIG_FILE="de/src/de_config.yaml"

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

cd "$APP_DIR" || exit 1

quote() {
  printf "%q" "$1"
}

pause() {
  echo
  read -r -p "Press Enter to continue..." || true
}

confirm() {
  local answer
  read -r -p "$1 [y/N]: " answer || return 1
  [[ "${answer,,}" == "y" ]]
}

# =============================================================================
# The xrdp screen and new terminal windows
# =============================================================================

has_desktop() {
  [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]
}

# This machine can have SEVERAL X displays at once: the local display :0 (nobody sits in front of it) and the display of the xrdp session (the screen the user
# really sees over RDP). Look for the xrdp display first: if :0 is trusted by mistake, the browser "starts" but nothing appears on the user's screen.
detect_xrdp_display() {
  local line display
  line="$(ps -eo args 2>/dev/null | grep -m1 '[X]org .*xrdp/xorg\.conf')" || return 1
  display="$(printf '%s\n' "$line" | grep -oE ':[0-9]+' | head -1)"
  [[ -n "$display" ]] || return 1
  export DISPLAY="$display"
  [[ -f "$HOME/.Xauthority" ]] && export XAUTHORITY="$HOME/.Xauthority"
  return 0
}

# A terminal started without the desktop environment (VS Code, SSH to this machine) has no DISPLAY; the desktop session publishes it into the systemd --user environment.
detect_desktop_env() {
  detect_xrdp_display && return 0
  has_desktop && return 0
  command -v systemctl >/dev/null 2>&1 || return 1

  local env_output display wayland_display xauthority runtime_dir
  env_output="$(systemctl --user show-environment 2>/dev/null)" || return 1
  display="$(printf '%s\n' "$env_output" | sed -n 's/^DISPLAY=//p')"
  wayland_display="$(printf '%s\n' "$env_output" | sed -n 's/^WAYLAND_DISPLAY=//p')"
  xauthority="$(printf '%s\n' "$env_output" | sed -n 's/^XAUTHORITY=//p')"
  runtime_dir="$(printf '%s\n' "$env_output" | sed -n 's/^XDG_RUNTIME_DIR=//p')"

  [[ -n "$display" || -n "$wayland_display" ]] || return 1
  export DISPLAY="${display:-}"
  export WAYLAND_DISPLAY="${wayland_display:-}"
  [[ -n "$xauthority" ]] && export XAUTHORITY="$xauthority"
  [[ -n "$runtime_dir" ]] && export XDG_RUNTIME_DIR="$runtime_dir"
  return 0
}

detect_desktop_env || true

launch_terminal() {
  local title="$1"
  local cmd="$2"
  local script
  script="cd $(quote "$APP_DIR") && $cmd; rc=\$?; echo; read -r -p 'Press Enter to close...'; exit \$rc"

  if ! has_desktop; then
    return 1
  fi

  if command -v gnome-terminal >/dev/null 2>&1; then
    gnome-terminal --title="$title" -- bash -lc "$script" >/dev/null 2>&1 &
    return 0
  fi
  if command -v x-terminal-emulator >/dev/null 2>&1; then
    x-terminal-emulator -T "$title" -e bash -lc "$script" >/dev/null 2>&1 &
    return 0
  fi
  if command -v xterm >/dev/null 2>&1; then
    xterm -T "$title" -e bash -lc "$script" >/dev/null 2>&1 &
    return 0
  fi
  return 1
}

# Run a long command (following a log...) in a new terminal window when there is a screen, otherwise right here in the current terminal.
run_task() {
  local title="$1"
  local cmd="$2"

  if [[ "${DE_LAUNCH_MODE:-auto}" != "current" ]] && launch_terminal "$title" "$cmd"; then
    echo "Opened the window \"$title\" on the screen."
    return 0
  fi

  clear 2>/dev/null || printf "\033c"
  echo "==================== $title ===================="
  echo "(Ctrl+C to stop watching)"
  echo
  bash -lc "cd $(quote "$APP_DIR") && $cmd"
}

# =============================================================================
# The process list: derived from de_config.yaml, re-read every time an item is chosen
# =============================================================================

# Names (one per line) of the candle sources that HAVE symbols in redis.candles.sources ('default' is the default source).
de_sources() {
  "$PY_CMD" -c '
import yaml
cfg = yaml.safe_load(open("de/src/de_config.yaml", encoding="utf-8"))
redis = cfg.get("redis") or {}
for name, block in ((redis.get("candles") or {}).get("sources") or {}).items():
    if (block or {}).get("symbols"):
        print(str(name).strip().lower())
' 2>/dev/null | sed '/^$/d'
}

# Names (one per line) of the strategies and trend factors (sections strategies: and trends:): one runner per name per source.
de_modules() {
  "$PY_CMD" -c '
import yaml
cfg = yaml.safe_load(open("de/src/de_config.yaml", encoding="utf-8"))
for section in ("strategies", "trends"):
    for name in (cfg.get(section) or {}):
        print(str(name).strip().lower())
' 2>/dev/null | sed '/^$/d'
}

SOURCES=()
MODULES=()
refresh_lists() {
  mapfile -t SOURCES < <(de_sources)
  mapfile -t MODULES < <(de_modules)
  if [[ ${#SOURCES[@]} -eq 0 ]]; then
    echo "No candle source with symbols found in redis.candles.sources of $CONFIG_FILE." >&2
    return 1
  fi
  if [[ ${#MODULES[@]} -eq 0 ]]; then
    echo "No strategy or trend found in the strategies: and trends: sections of $CONFIG_FILE." >&2
    return 1
  fi
  return 0
}

# Every process label in START ORDER: runners first (per source: each module), publishers after. Runner label = <module>.<source>, publisher label = publisher.<source>.
all_labels() {
  local source module
  for source in "${SOURCES[@]}"; do
    for module in "${MODULES[@]}"; do echo "${module}.${source}"; done
  done
  for source in "${SOURCES[@]}"; do echo "publisher.${source}"; done
}

unit_of_label() {
  local label="$1"
  if [[ "$label" == publisher.* ]]; then
    echo "de-publisher@${label#publisher.}.service"
  else
    echo "de-runner@${label}.service"
  fi
}

all_units() {
  local label
  while IFS= read -r label; do unit_of_label "$label"; done < <(all_labels)
}

# Label -> application log file: runner de_run_runner_<module>[_<source>].log, publisher de_run_publisher[_<source>].log (the default source is left out of the name).
log_of_label() {
  local label="$1" module source
  if [[ "$label" == publisher.* ]]; then
    source="${label#publisher.}"
    if [[ "$source" == "default" ]]; then
      echo "$APP_DIR/de/logs/de_run_publisher.log"
    else
      echo "$APP_DIR/de/logs/de_run_publisher_${source}.log"
    fi
    return
  fi
  module="${label%%.*}"
  source="${label#*.}"
  if [[ "$source" == "default" ]]; then
    echo "$APP_DIR/de/logs/de_run_runner_${module}.log"
  else
    echo "$APP_DIR/de/logs/de_run_runner_${module}_${source}.log"
  fi
}

# Name typed by the user -> matching labels (one per line, in start order). Blank = all; runner | publisher = a whole kind; a module name = its runners; or exactly one label.
labels_matching() {
  local answer="$1" label found=1
  while IFS= read -r label; do
    if [[ -z "$answer" || "$label" == "$answer" || "$label" == "$answer".* \
          || ( "$answer" == runner && "$label" != publisher.* ) || ( "$answer" == publisher && "$label" == publisher.* ) ]]; then
      echo "$label"
      found=0
    fi
  done < <(all_labels)
  return $found
}

# Ask for a DE process name, then print the matching labels. $1 = extra prompt text (optional).
choose_labels() {
  local answer
  read -r -p "DE process (blank = all | runner | publisher | ${MODULES[*]} | <module>.<source>) ${1:-}: " answer >&2 || return 1
  answer="${answer,,}"
  if labels_matching "$answer"; then
    return 0
  fi
  echo "There is no process '$answer'." >&2
  return 1
}

# Every DE process that is running but is NOT in the current list: old-version processes (de-signal@*, de-trend@*...) write to the same db and use the same channel names
# as the new version, so they must not run at the same time.
legacy_active_units() {
  systemctl --user list-units 'de-signal@*' 'de-trend@*' 'de-publisher.service' 'de-runner@*' 'de-publisher@*' --state=active --no-legend --plain 2>/dev/null \
    | awk '{print $1}' | grep -vxFf <(all_units)
}

unit_active() {
  [[ "$(systemctl --user is-active "$1" 2>/dev/null)" == "active" ]]
}

# =============================================================================
# Reading config / Redis (Python in the venv, READ-ONLY unless stated)
# =============================================================================

# de_py <action>: header | version | status | diff. Runs from the repo root so de.src.* can be imported.
# diff: exit code 0 = same as the running version, 2 = different (prints the differences; lines starting with '@@' are for the machine), 1 = invalid config or error.
de_py() {
  DE_CONFIG_FILE="${DE_CONFIG_FILE:-$CONFIG_FILE}" "$PY_CMD" - "$1" <<'PYEOF'
import collections, datetime as dt, json, os, sys
import yaml

action = sys.argv[1]
CONFIG_FILE = os.environ["DE_CONFIG_FILE"]
TIMEOUT = {"socket_timeout": 4.0, "connect_timeout": 4.0}


def ago(seconds):
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds} s ago"
    if seconds < 5400:
        return f"{seconds // 60} min ago"
    return f"{seconds // 3600} h {seconds % 3600 // 60} min ago"


try:
    from de.src import configuration
    from de.src.redis_connector import make_client, read_config
    from de.src.util import channel_name

    local = configuration.load_bootstrap()
    store = local["store"]
    store_client = make_client(host=store["host"], port=store["port"], password=store["password"], db=store["db"], **TIMEOUT)
    latest = read_config(store_client, key_prefix=store["key_prefix"])

    if action == "version":
        print("" if latest is None else latest[0])
        sys.exit(0)

    if latest is None:
        print("Redis has no config yet: use item 3 to load de_config.yaml.")
        sys.exit(1 if action == "diff" else 0)
    version, plan = configuration.fetch_plan(local)
    out = plan.output
    client = make_client(host=out["host"], port=out["port"], password=out["password"], db=out["db"], **TIMEOUT)
    channels = [channel_name(out["channel_prefix"], name, symbol, profile.trigger) for name, strategy in plan.strategies.items() for profile in strategy.profiles for symbol in profile.symbols]

    if action == "header":
        numsub = dict(client.pubsub_numsub(*channels))
        heard = sum(1 for channel in channels if numsub.get(channel, 0) > 0)
        print(f"config v{version} | channels with listeners {heard}/{len(channels)}")
        sys.exit(0)

    file_config = yaml.safe_load(open(CONFIG_FILE, encoding="utf-8")) or {}
    shared = json.loads(json.dumps(configuration.shared_config(file_config)))
    running = json.loads(latest[1])

    if action == "diff":
        try:
            configuration.parse_plan(shared, configuration.load_bootstrap()["servers"])
        except Exception as exc:  # noqa: BLE001 -- invalid config: say why, load nothing
            print(f"The config in the file is INVALID, it cannot be loaded: {exc}")
            sys.exit(1)

        def diff(old, new, path=""):
            if isinstance(old, dict) and isinstance(new, dict):
                for key in sorted(set(old) | set(new), key=str):
                    sub = f"{path}.{key}" if path else str(key)
                    if key not in old:
                        yield "+", sub, None, new[key]
                    elif key not in new:
                        yield "-", sub, old[key], None
                    else:
                        yield from diff(old[key], new[key], sub)
            elif old != new:
                yield "~", path, old, new

        def short(value):
            text = json.dumps(value, ensure_ascii=False)
            return text if len(text) <= 90 else text[:87] + "..."

        changes = list(diff(running, shared))
        if not changes:
            print(f"Identical to the running version (v{latest[0]}).")
            sys.exit(0)
        print(f"Differs from the running version v{latest[0]}: {len(changes)} change(s)")
        for mark, path, old, new in changes[:40]:
            if mark == "+":
                print(f"  + {path} = {short(new)}")
            elif mark == "-":
                print(f"  - {path}  (removed; it was {short(old)})")
            else:
                print(f"  ~ {path}: {short(old)} -> {short(new)}")
        if len(changes) > 40:
            print(f"  ... and {len(changes) - 40} more change(s)")
        for kind in ("strategies", "trends"):
            old_names, new_names = set(running.get(kind) or {}), set(shared.get(kind) or {})
            for name in sorted(new_names - old_names):
                print(f"@@ADD {kind} {str(name).lower()}")
            for name in sorted(old_names - new_names):
                print(f"@@DEL {kind} {str(name).lower()}")
        if (shared.get("redis") or {}).get("enabled") is False:
            print("@@WARN redis.enabled=false: the processes will exit quietly and will NOT start again by themselves")
        sys.exit(2)

    if action == "status":
        print("[Config]")
        same = running == shared
        print(f"  de_config.yaml {'MATCHES' if same else 'DIFFERS from'} the running version v{latest[0]}" + ("" if same else ": not loaded yet, use item 3 to see the difference and load it"))

        print("[Latest final signals (db0)]")
        prefix = out["signal_prefix"]
        newest = []
        for key in client.scan_iter(match=prefix + "_*", count=5000):
            if ":" in key or len(key[len(prefix) + 1:].split("_")) != 3:
                continue  # only keys that carry the strategy name; the old keys (without it) are expiring by themselves
            stamp = client.lindex(key, -1)
            if stamp:
                newest.append((stamp, key))
        now = dt.datetime.now(dt.UTC)
        for stamp, key in sorted(newest, reverse=True)[:3]:
            fields = client.hgetall(f"{key}:{stamp}")
            closed = dt.datetime.fromisoformat(fields["valid_from"].replace("Z", "+00:00")) if fields.get("valid_from") else None
            print(f"  {stamp} UTC  {key[len(prefix) + 1:]}  {fields.get('tradeSide', '?')} {fields.get('orderType', '?')}" + (f"  ({ago((now - closed).total_seconds())})" if closed else ""))
        if not newest:
            print("  (no signal yet)")

        print("[Who listens to the channels]")
        numsub = dict(client.pubsub_numsub(*channels))
        silent = [channel for channel in channels if numsub.get(channel, 0) == 0]
        print(f"  {len(channels) - len(silent)}/{len(channels)} channels have a listener" + ("" if not silent else "; NO listener on: " + ", ".join(silent[:8]) + (" ..." if len(silent) > 8 else "")))
        remote = collections.defaultdict(lambda: {"listen": [], "other": 0})
        for connection in client.client_list():
            ip = connection["addr"].rsplit(":", 1)[0]
            if ip.startswith("127."):
                continue
            if int(connection["sub"]) + int(connection["psub"]) > 0:
                remote[ip]["listen"].append(int(connection["sub"]) + int(connection["psub"]))
            else:
                remote[ip]["other"] += 1
        for ip, info in sorted(remote.items()):
            kinds = f"{len(info['listen'])} connection(s) listening (channels per connection: {sorted(set(info['listen']))})" if info["listen"] else "no channel listened to"
            print(f"  host {ip}: {kinds}; {info['other']} other connection(s) (reads/ledger)")
        if not remote:
            print("  no host outside localhost is connected")

        sys.exit(0)
except SystemExit:
    raise
except Exception as exc:  # noqa: BLE001 -- launcher: a short error instead of a long traceback
    print(f"Cannot read Redis/config: {type(exc).__name__}: {str(exc)[:160]}")
    sys.exit(1)
PYEOF
}

# =============================================================================
# Logs: chain of rotated files, filtered by time (UTC)
# =============================================================================

# Print the log files of a base path OLDEST -> NEWEST (including the rotated copies .3 .2 .1).
log_chain() {
  local base="$1" f
  for f in "$base.3" "$base.2" "$base.1" "$base"; do
    [[ -f "$f" ]] && echo "$f"
  done
}

# The log lines at or after $1 ("YYYY-MM-DD HH:MM:SS", UTC) of the log with base path $2 (traceback lines without a time stamp are skipped).
log_since() {
  local cut="$1" base="$2"
  log_chain "$base" | xargs -r cat | awk -v cut="$cut" '/^[0-9][0-9][0-9][0-9]-/ && (($1" "$2) >= cut)'
}

# The config version a process last rebuilt its work with (the last event=startup ... config_version=N line), empty if none yet.
proc_version() {
  log_chain "$(log_of_label "$1")" | xargs -r cat | grep "event=startup" | tail -1 | sed -nE 's/.*config_version=([0-9]+).*/\1/p'
}

utc_now() {
  date -u '+%F %T'
}

utc_ago() {  # $1 = minutes
  date -u -d "$1 minutes ago" '+%F %T'
}

# =============================================================================
# The short status line at the top of the menu
# =============================================================================

de_status_word() {
  local active=0 total=0 unit legacy
  while IFS= read -r unit; do
    total=$((total + 1))
    unit_active "$unit" && active=$((active + 1))
  done < <(all_units)
  printf "DE %s/%s running" "$active" "$total"
  legacy="$(legacy_active_units | wc -l)"
  [[ "$legacy" -gt 0 ]] && printf " (!%s OLD-version process(es) running)" "$legacy"
  return 0
}

status_line() {
  local redis_part
  redis_part="$(de_py header 2>/dev/null)" || redis_part="Redis unreadable"
  [[ -n "$redis_part" ]] || redis_part="Redis unreadable"
  echo "$(de_status_word) | $redis_part"
}

# =============================================================================
# 1. Status
# =============================================================================

mode_status() {
  local label unit info state since restarts mem version expected cut warn total_warn=0 published expired failed lost base lines
  clear 2>/dev/null || printf "\033c"
  echo "=============== DE status — $(utc_now) UTC ==============="
  expected="$(de_py version 2>/dev/null)" || expected=""
  [[ "$expected" =~ ^[0-9]+$ ]] || expected=""
  echo
  echo "[Processes]"
  while IFS= read -r label; do
    unit="$(unit_of_label "$label")"
    info="$(systemctl --user show "$unit" -p ActiveState -p NRestarts -p MemoryCurrent -p ActiveEnterTimestamp 2>/dev/null)"
    state="$(sed -n 's/^ActiveState=//p' <<<"$info")"
    restarts="$(sed -n 's/^NRestarts=//p' <<<"$info")"
    mem="$(sed -n 's/^MemoryCurrent=//p' <<<"$info")"
    since="$(sed -n 's/^ActiveEnterTimestamp=//p' <<<"$info")"
    [[ "$mem" =~ ^[0-9]+$ ]] && mem="$((mem / 1048576)) MB" || mem="-"
    version="$(proc_version "$label")"
    printf "  %-24s %-9s auto-restarts %-2s | %-7s | uses config v%-3s%s\n" "$label" "${state:-?}" "${restarts:-?}" "$mem" "${version:-?}" \
      "$([[ -n "$expected" && -n "$version" && "$version" != "$expected" ]] && echo "  <-- DIFFERENT from the latest v$expected")"
    [[ -n "$since" ]] && printf "  %-24s running since %s\n" "" "$since"
  done < <(all_labels)
  if [[ -n "$(legacy_active_units)" ]]; then
    echo "  (!) OLD-version processes are running: $(legacy_active_units | tr '\n' ' ')"
  fi

  echo
  echo "[Last 30 minutes in the DE logs]"
  cut="$(utc_ago 30)"
  published=0; expired=0; skipped=0; failed=0; lost=0
  while IFS= read -r label; do
    base="$(log_of_label "$label")"
    lines="$(log_since "$cut" "$base")"
    published=$((published + $(grep -c "event=signal_published" <<<"$lines")))
    expired=$((expired + $(grep -c "event=signal_expired" <<<"$lines")))
    skipped=$((skipped + $(grep -c "event=signal_skipped" <<<"$lines")))
    failed=$((failed + $(grep -c "event=process_failed" <<<"$lines")))
    lost=$((lost + $(grep -c "event=redis_connection_lost" <<<"$lines")))
    warn="$(grep -E "^[^ ]+ [^ ]+ +(WARNING|ERROR|CRITICAL) " <<<"$lines")"
    if [[ -n "$warn" ]]; then
      total_warn=$((total_warn + $(wc -l <<<"$warn")))
      echo "  $label:"
      head -3 <<<"$warn" | cut -c1-200 | sed 's/^/    /'
    fi
  done < <(all_labels)
  echo "  warnings/errors: $total_warn | signals published: $published | signals expired (dropped): $expired | signals skipped (trend candle too late, dropped): $skipped | failed jobs (process_failed): $failed | Redis connection lost: $lost"

  echo
  de_py status
  pause
}

# =============================================================================
# 2. View logs
# =============================================================================

mode_logs() {
  local answer how label base cut lines files="" total=0 warn
  read -r -p "View the log of (blank = all DE | ${MODULES[*]} | publisher): " answer || return
  answer="${answer,,}"
  echo "  1. Errors and warnings in the last 2 hours"
  echo "  2. Follow live (opens a new window)"
  read -r -p "Choose [1]: " how || return
  how="${how:-1}"

  local labels
  labels="$(labels_matching "$answer")" || { echo "There is no process '$answer'."; pause; return; }
  if [[ "$how" == "2" ]]; then
    while IFS= read -r label; do files+=" $(quote "$(log_of_label "$label")")"; done <<<"$labels"
    run_task "DE log" "tail -n 100 -f${files}"
    return
  fi
  cut="$(date -u -d '2 hours ago' '+%F %T')"
  while IFS= read -r label; do
    base="$(log_of_label "$label")"
    lines="$(log_since "$cut" "$base")"
    warn="$(grep -E "^[^ ]+ [^ ]+ +(WARNING|ERROR|CRITICAL) " <<<"$lines")"
    if [[ -n "$warn" ]]; then
      echo "--- $label: $(wc -l <<<"$warn") warning/error line(s) (showing at most the latest 15)"
      tail -15 <<<"$warn" | cut -c1-230
      total=$((total + $(wc -l <<<"$warn")))
    fi
    printf "    %-24s published %s | already there %s | expired %s | skipped (trend late) %s | failed jobs %s | Redis lost %s\n" "$label" \
      "$(grep -c 'event=signal_published' <<<"$lines")" "$(grep -c 'event=signal_already_published' <<<"$lines")" "$(grep -c 'event=signal_expired' <<<"$lines")" \
      "$(grep -c 'event=signal_skipped' <<<"$lines")" "$(grep -c 'event=process_failed' <<<"$lines")" "$(grep -c 'event=redis_connection_lost' <<<"$lines")"
  done <<<"$labels"
  [[ "$total" -eq 0 ]] && echo "No warnings or errors in the last 2 hours."
  pause
}

# =============================================================================
# The check after a change: every process running, rebuilt its work after time $1, on the right config version, no warnings/errors
# =============================================================================

verify_labels() {  # $1 = UTC time when the action started; the rest = the labels to check
  local since="$1" label unit expected waited=0 ready all restarts version warn problems=0
  shift
  local labels=("$@")
  expected="$(de_py version 2>/dev/null)" || expected=""
  [[ "$expected" =~ ^[0-9]+$ ]] || expected=""
  local max_wait="${DE_VERIFY_WAIT:-40}"
  echo "Checking afterwards (waiting up to ${max_wait} seconds for the processes to rebuild their work)..."
  while (( waited < max_wait )); do
    all=1
    for label in "${labels[@]}"; do
      unit="$(unit_of_label "$label")"
      if ! unit_active "$unit" || ! log_since "$since" "$(log_of_label "$label")" | grep -q "event=startup"; then all=0; break; fi
    done
    [[ "$all" -eq 1 ]] && break
    sleep 2
    waited=$((waited + 2))
  done
  for label in "${labels[@]}"; do
    unit="$(unit_of_label "$label")"
    restarts="$(systemctl --user show "$unit" -p NRestarts --value 2>/dev/null)"
    version="$(proc_version "$label")"
    warn="$(log_since "$since" "$(log_of_label "$label")" | grep -c -E "^[^ ]+ [^ ]+ +(WARNING|ERROR|CRITICAL) ")"
    ready="OK"
    if ! unit_active "$unit"; then ready="NOT RUNNING"; problems=$((problems + 1))
    elif ! log_since "$since" "$(log_of_label "$label")" | grep -q "event=startup"; then ready="has not rebuilt its work yet"; problems=$((problems + 1))
    elif [[ -n "$expected" && "$version" != "$expected" ]]; then ready="uses config v${version:-?}, the latest is v$expected"; problems=$((problems + 1))
    elif [[ "${warn:-0}" -gt 0 ]]; then ready="${warn} warning/error line(s) in the log"; problems=$((problems + 1))
    elif [[ "${restarts:-0}" != "0" ]]; then ready="restarted by itself ${restarts} time(s)"; problems=$((problems + 1))
    fi
    printf "  %-24s %s\n" "$label" "$ready"
  done
  if [[ "$problems" -eq 0 ]]; then
    echo "RESULT: OK. Every process is running again, uses config v${expected:-?}, no warnings or errors."
  else
    echo "RESULT: $problems PROBLEM(S) above. See the details with item 2 (View logs)."
  fi
}

# =============================================================================
# 3. Load config
# =============================================================================

mode_load_config() {
  local out rc human machine name kind units unit since labels
  refresh_lists || { pause; return; }
  echo "Validating de_config.yaml and comparing it with the running version on Redis..."
  out="$(de_py diff 2>&1)"; rc=$?
  machine="$(grep '^@@' <<<"$out")"
  human="$(grep -v '^@@' <<<"$out")"
  echo "$human"
  case "$rc" in
    0) echo "Nothing to load."; pause; return ;;
    2) ;;
    *) pause; return ;;
  esac

  local added=() removed=() warns=()
  while read -r mark kind name; do
    case "$mark" in
      @@ADD) added+=("$kind:$name") ;;
      @@DEL) removed+=("$kind:$name") ;;
      @@WARN) warns+=("$kind $name") ;;
    esac
  done <<<"$machine"

  echo
  echo "What can be loaded live (no restart): strategies/profiles, symbols, timeframes, parameters, validity, order type, log level."
  echo "What can NOT be loaded live: Python code, the Redis address/password (redis.servers, redis.store), and BRAND-NEW strategies/trends (they need an extra runner)."
  for item in "${warns[@]}"; do echo "(!) ${item}"; done
  if [[ ${#removed[@]} -gt 0 ]]; then
    echo
    echo "(!) The config removes: ${removed[*]}. Their runners will report a config error, exit and be restarted by systemd again and again if they keep running."
    units="$(for item in "${removed[@]}"; do name="${item#*:}"; systemctl --user list-units "de-runner@${name}.*" --state=active --no-legend --plain 2>/dev/null | awk '{print $1}'; done)"
    if [[ -n "$units" ]]; then
      echo "    Running runners that must be stopped BEFORE loading: $(echo $units)"
      if confirm "    Stop and disable these runners now?"; then
        for unit in $units; do systemctl --user disable --now "$unit" 2>&1; done
      else
        echo "Cancelled: stop those runners first, then load again."; pause; return
      fi
    fi
  fi
  echo
  confirm "Load this version to Redis (running processes use it immediately, no restart)?" || { echo "Cancelled."; pause; return; }

  since="$(utc_now)"
  "$PY_CMD" -m de.src.main --load-config
  rc=$?
  if [[ "$rc" -ne 0 ]]; then
    echo "LOAD FAILED (code $rc): nothing went to Redis. See de/logs/de_run_load_config.log"
    tail -n 3 "$APP_DIR/de/logs/de_run_load_config.log" 2>/dev/null | cut -c1-220
    pause; return
  fi
  tail -n 1 "$APP_DIR/de/logs/de_run_load_config.log" 2>/dev/null | cut -c1-200
  refresh_lists
  labels="$(all_labels)"
  mapfile -t label_array <<<"$labels"
  local missing=()
  for label in "${label_array[@]}"; do
    unit_active "$(unit_of_label "$label")" || missing+=("$label")
  done
  echo
  verify_labels "$since" "${label_array[@]}"
  if [[ ${#missing[@]} -gt 0 ]]; then
    echo
    echo "(!) No process is running for: ${missing[*]}"
    if [[ ${#added[@]} -gt 0 ]]; then
      if confirm "Start these missing processes now?"; then
        for label in "${missing[@]}"; do systemctl --user enable --now "$(unit_of_label "$label")" 2>&1; done
      fi
    fi
  fi
  pause
}

# =============================================================================
# 4. Restart
# =============================================================================

# Wait until we are clear of a candle close (the first 45 seconds of every 10-minute mark, when DE is publishing signals): press Enter to skip; DE_SAFE_WAIT=off disables the wait.
wait_safe_moment() {
  [[ "${DE_SAFE_WAIT:-on}" == "off" ]] && return 0
  local s m remain rc
  while true; do
    s="$(date -u +%s)"; m=$((s % 600))
    (( m >= 45 && m <= 540 )) && return 0
    remain=$(( m < 45 ? 45 - m : 645 - m ))
    printf "Too close to a candle close (DE is publishing signals); waiting %3s s to be safe (press Enter to skip)...\r" "$remain"
    read -r -t 5; rc=$?
    if (( rc < 128 )); then echo; return 0; fi   # 0 = Enter pressed, 1 = end of input: stop waiting; >128 = the 5 seconds ran out, keep waiting
  done
}

# Restart ALL of DE in the right order: stop the publisher first, then the runners; start the runners first, wait 5 seconds, start the publisher.
restart_all_de() {
  local since label units=() unit labels_array
  refresh_lists || return 1
  echo "Restarting all of DE: stop the publisher and the runners, start the runners, wait 5 seconds, start the publisher (this picks up the latest Python code)."
  echo "For about 10 seconds OE receives no new signals; signals that are still valid are recovered when the publisher starts again, signals already published are not published again."
  confirm "Restart all of DE?" || { echo "Cancelled."; return 0; }
  wait_safe_moment
  since="$(utc_now)"
  mapfile -t labels_array < <(all_labels)
  mapfile -t units < <(all_units)
  local i
  for (( i=${#units[@]}-1; i>=0; i-- )); do systemctl --user stop "${units[$i]}" 2>&1; done
  echo "Stopped ${#units[@]} process(es)."
  for label in "${labels_array[@]}"; do
    [[ "$label" == publisher.* ]] && continue
    systemctl --user start "$(unit_of_label "$label")" 2>&1
  done
  echo "Runners started, waiting 5 seconds for the runners to write their first results..."
  sleep 5
  for label in "${labels_array[@]}"; do
    [[ "$label" == publisher.* ]] && systemctl --user start "$(unit_of_label "$label")" 2>&1
  done
  verify_labels "$since" "${labels_array[@]}"
}

mode_restart() {
  local choice labels since label_array
  refresh_lists || { pause; return; }
  echo "  1. All of DE (right order, waits for a quiet moment, checks afterwards) - use it after a code change"
  echo "  2. One DE process"
  echo "  0. Back"
  read -r -p "Choose: " choice || return
  case "$choice" in
    1) restart_all_de ;;
    2)
      labels="$(choose_labels)" || { pause; return; }
      mapfile -t label_array <<<"$labels"
      confirm "Restart: ${label_array[*]}?" || { echo "Cancelled."; pause; return; }
      since="$(utc_now)"
      local label
      for label in "${label_array[@]}"; do systemctl --user restart "$(unit_of_label "$label")" 2>&1; done
      verify_labels "$since" "${label_array[@]}"
      ;;
    *) return ;;
  esac
  pause
}

# =============================================================================
# 5. Start / Stop
# =============================================================================

de_sync_units() {
  # Idempotent: always copy again + daemon-reload so Start never runs a stale unit if de/deploy/*.service was edited after the last install.
  local unit
  for unit in "$RUNNER_TEMPLATE" "$PUBLISHER_TEMPLATE"; do
    install -D -m 0644 "$UNIT_SRC_DIR/$unit" "$UNIT_DEST_DIR/$unit"
  done
  systemctl --user daemon-reload
}

de_start() {
  local label since labels_array
  refresh_lists || return 1
  if [[ -n "$(legacy_active_units)" ]]; then
    echo
    echo "OLD-version processes (not in the current list) are running: $(legacy_active_units | tr '\n' ' ')"
    echo "Stop them first ('Stop DE' or systemctl): the old and the new version write to the same db and use the same channel names."
    return 1
  fi
  echo
  echo "WARNING: redis.candles.process_on_startup=true in de_config.yaml."
  echo "Every process re-scans all of its work at once: runners rewrite the module results from the candles;"
  echo "the publisher may publish AT ONCE every signal that is still valid (including channels that OE is listening to). Signals already published are not published again."
  echo
  confirm "Start $(all_units | wc -l) DE process(es) (runners first, publisher after; they also start at login)?" || { echo "Cancelled."; return 0; }
  since="$(utc_now)"
  de_sync_units
  mapfile -t labels_array < <(all_labels)
  for label in "${labels_array[@]}"; do
    [[ "$label" == publisher.* ]] && continue
    systemctl --user enable --now "$(unit_of_label "$label")" 2>&1
  done
  sleep 5   # so the runners can write their first module results
  for label in "${labels_array[@]}"; do
    [[ "$label" == publisher.* ]] && systemctl --user enable --now "$(unit_of_label "$label")" 2>&1
  done
  verify_labels "$since" "${labels_array[@]}"
}

de_stop() {
  local unit
  refresh_lists || return 1
  echo "Stopping DE: stops and DISABLES auto-start (it will not come back at login). While it is off OE receives NO new signals; signals that are waiting may expire."
  confirm "Stop all of DE?" || { echo "Cancelled."; return 0; }
  while IFS= read -r unit; do   # reverse of the start order: publisher first, runners after
    systemctl --user disable --now "$unit" 2>&1
  done < <(all_units | tac)
  echo "DE is stopped."
}

mode_onoff() {
  local choice
  echo "  1. Start DE"
  echo "  2. Stop DE            (OE receives no new signals while it is off)"
  echo "  0. Back"
  read -r -p "Choose: " choice || return
  case "$choice" in
    1) de_start ;;
    2) de_stop ;;
    *) return ;;
  esac
  pause
}

# =============================================================================
# 6. Advanced
# =============================================================================

mode_advanced() {
  local choice labels label
  refresh_lists || { pause; return; }
  echo "  1. Run ONE DE process by hand (outside systemd, for debugging)"
  echo "  2. View the systemd journal (DE; start-up errors, tracebacks)"
  echo "  0. Back"
  read -r -p "Choose: " choice || return
  case "$choice" in
    1)
      labels="$(choose_labels)" || { pause; return; }
      if [[ "$(wc -l <<<"$labels")" -gt 1 ]]; then
        echo "Only ONE process can run: enter exactly one label (e.g. ${MODULES[0]}.${SOURCES[0]} or publisher.${SOURCES[0]})."
        pause; return
      fi
      label="$labels"
      if unit_active "$(unit_of_label "$label")"; then
        echo "(!) $label is running under systemd. A second copy by hand would DUPLICATE its writes into the same db (runner) or its publishing (publisher)."
        confirm "Run it anyway?" || { echo "Cancelled."; pause; return; }
      fi
      if [[ "$label" == publisher.* ]]; then
        run_task "Publisher by hand (${label#publisher.})" "$PY_CMD -m de.src.main --publisher --lane ${label#publisher.}"
      else
        run_task "Runner by hand ($label)" "$PY_CMD -m de.src.main --runner --lane $label"
      fi
      ;;
    2) run_task "systemd journal (DE)" "journalctl --user -u 'de-runner@*' -u 'de-publisher@*' -n 200 -f" ;;
    *) return ;;
  esac
  pause
}

# =============================================================================
# Main menu
# =============================================================================

main_menu() {
  local choice
  while true; do
    clear 2>/dev/null || printf "\033c"
    refresh_lists || echo "(!) Fix de_config.yaml, then use item 3 (Load config)."
    cat <<MENU
============================================================
$APP_TITLE — Decision Engine ($APP_DIR)
Status: $(status_line)
============================================================

VIEW (changes nothing)
  1. Status          processes, config version, errors, latest signals, who listens to the channels
  2. View logs       errors in the last 2 hours, or follow live

CHANGE (asks for confirmation, states the consequences)
  3. Load config     validate, show what changes, load, confirm the processes switched to it
  4. Restart         all of DE (right order, waits for a quiet moment, checks afterwards) or one process
  5. Start / Stop    DE

ADVANCED
  6. Run one process by hand, view the journal

  0. Exit

MENU
    if ! read -r -p "Choose: " choice; then
      exit 0
    fi
    case "$choice" in
      1) mode_status ;;
      2) mode_logs ;;
      3) mode_load_config ;;
      4) mode_restart ;;
      5) mode_onoff ;;
      6) mode_advanced ;;
      0) exit 0 ;;
    esac
  done
}

if [[ ! -x "$PY_CMD" ]]; then
  echo "Python virtualenv not found or not executable: $APP_DIR/$PY_CMD"
  echo "Create/install the virtualenv before running this launcher."
  exit 1
fi

# The menu needs a terminal. Started without one (e.g. a double-click in the file manager): open a terminal window that holds the menu.
if [[ "${DE_LAUNCH_MODE:-auto}" != "current" && ( ! -t 0 || ! -t 1 ) ]]; then
  if launch_terminal "$APP_TITLE" "./run_de.sh"; then
    exit 0
  fi
  echo "The launcher needs a terminal: open a terminal and run: cd $APP_DIR && ./run_de.sh"
  exit 1
fi

main_menu
