#!/usr/bin/env bash

# DE launcher for Ubuntu/Linux. It does a few things and nothing else:
#   1 Start DE   2 Stop DE   3 Restart DE (always the whole of DE)   4 Open Chart & Audit   5 Stop Chart & Audit
# Everything else you want to know about DE (is it healthy, are the signals right, what happened) is on the Audit page and the Chart page, which item 4 opens in the browser.
# DE is 5 systemd user processes (de-runner@<module>, de-publisher). The process list is derived from de/src/de_config.yaml (one runner per name under strategies: and trends:,
# and one publisher) and is re-read every time an item is chosen, so you can edit the config and use it straight away.
# Start, Stop and Restart keep their safety rules: Start warns about the catch-up scan and refuses while an OLD-version process runs; Stop says that OE gets no new signals; Restart goes in the
# right order (publisher stops first and starts last), waits for a quiet moment between two candle closes and checks afterwards that every process runs, on the right config version, with no errors.
# Restart also loads the current de_config.yaml: every process uploads it to Redis when it starts (a new version only if the content differs). To apply a config change WITHOUT stopping DE:
#   ./.venv/bin/python -m de.src.main --load-config
# The chart (python -m de.src.chart.chart_server) is NOT a DE process: item 4 starts it as a transient systemd unit "de-chart" (systemd-run: no unit file, gone at logout) and opens the
# browser. It only reads Redis and runs only while you want it; item 5 stops it. Its log is the journal (journalctl --user -u de-chart).
# Environment: DE_LAUNCH_MODE=current (do not open new terminal windows, run in the current terminal), DE_SAFE_WAIT=off (restart without waiting for a quiet moment),
# DE_VERIFY_WAIT=<seconds> (longest wait for the check after a change, default 40), DE_CHART_PORT=<port> (port of the chart, default 8518).
# Application logs go ONLY to files de/logs/de_run_*.log.

set -u
export PYTHONDONTWRITEBYTECODE=1

APP_TITLE="DE Launcher"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY_CMD="./.venv/bin/python"
UNIT_SRC_DIR="$APP_DIR/de/deploy"
UNIT_DEST_DIR="$HOME/.config/systemd/user"
RUNNER_TEMPLATE="de-runner@.service"
PUBLISHER_UNIT="de-publisher.service"
CONFIG_FILE="de/src/de_config.yaml"
CHART_UNIT_NAME="de-chart"
CHART_UNIT="${CHART_UNIT_NAME}.service"
CHART_HOST="127.0.0.1"
CHART_PORT="${DE_CHART_PORT:-8518}"
CHART_URL="http://${CHART_HOST}:${CHART_PORT}/"
BROWSER_PROFILE="$HOME/.cache/de-chart-chrome"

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

# =============================================================================
# The process list: derived from de_config.yaml, re-read every time an item is chosen
# =============================================================================

# Names (one per line) of the strategies and trend factors (sections strategies: and trends:): one runner per name.
de_modules() {
  "$PY_CMD" -c '
import yaml
cfg = yaml.safe_load(open("de/src/de_config.yaml", encoding="utf-8"))
for section in ("strategies", "trends"):
    for name in (cfg.get(section) or {}):
        print(str(name).strip().lower())
' 2>/dev/null | sed '/^$/d'
}

MODULES=()
refresh_lists() {
  mapfile -t MODULES < <(de_modules)
  if [[ ${#MODULES[@]} -eq 0 ]]; then
    echo "No strategy or trend found in the strategies: and trends: sections of $CONFIG_FILE." >&2
    return 1
  fi
  return 0
}

# Every process label in START ORDER: runners first (one per module), the publisher last. Runner label = <module>, publisher label = publisher.
all_labels() {
  local module
  for module in "${MODULES[@]}"; do echo "$module"; done
  echo "publisher"
}

unit_of_label() {
  local label="$1"
  if [[ "$label" == publisher ]]; then
    echo "$PUBLISHER_UNIT"
  else
    echo "de-runner@${label}.service"
  fi
}

all_units() {
  local label
  while IFS= read -r label; do unit_of_label "$label"; done < <(all_labels)
}

# Label -> application log file: runner de_run_runner_<module>.log, publisher de_run_publisher.log.
log_of_label() {
  if [[ "$1" == publisher ]]; then
    echo "$APP_DIR/de/logs/de_run_publisher.log"
  else
    echo "$APP_DIR/de/logs/de_run_runner_$1.log"
  fi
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

# The version of the config now on Redis (empty when there is none or Redis does not answer). Python in the venv, READ-ONLY; runs from the repo root so de.src.* can be imported.
config_version() {
  "$PY_CMD" - <<'PYEOF'
import sys

try:
    from de.src import configuration
    from de.src.redis_connector import make_client, read_config

    store = configuration.load_bootstrap()["store"]
    client = make_client(host=store["host"], port=store["port"], password=store["password"], db=store["db"], socket_timeout=4.0, connect_timeout=4.0)
    latest = read_config(client, key_prefix=store["key_prefix"])
    print("" if latest is None else latest[0])
except Exception:  # noqa: BLE001 -- the launcher only needs "unknown": it must never crash because of Redis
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

# =============================================================================
# The chart (read-only viewer; NOT a DE process): a transient systemd unit started with systemd-run, only while you want it
# =============================================================================

chart_active() {
  unit_active "$CHART_UNIT"
}

chart_up() {
  curl -fsS --max-time 2 "${CHART_URL}health" >/dev/null 2>&1
}

chart_start() {
  if chart_active; then
    echo "The chart is already running."
    return 0
  fi
  if ss -ltn 2>/dev/null | awk '{print $4}' | grep -q ":${CHART_PORT}\$"; then
    echo "Port $CHART_PORT is already used by another program (not the DE chart). Stop that program, or use another port: DE_CHART_PORT=<port> ./run_de.sh"
    return 1
  fi
  systemctl --user reset-failed "$CHART_UNIT" >/dev/null 2>&1
  if ! systemd-run --user --unit="$CHART_UNIT_NAME" --description="DE chart (read-only viewer)" --working-directory="$APP_DIR" \
      --setenv=PYTHONDONTWRITEBYTECODE=1 "$APP_DIR/.venv/bin/python" -m de.src.chart.chart_server --host "$CHART_HOST" --port "$CHART_PORT" >/dev/null 2>&1; then
    echo "Cannot start the chart (systemd-run failed). See: journalctl --user -u $CHART_UNIT_NAME"
    return 1
  fi
  local attempt
  for attempt in $(seq 1 40); do
    chart_up && { echo "The chart is running: $CHART_URL"; return 0; }
    sleep 0.25
  done
  echo "The chart was started but is not answering yet. See: journalctl --user -u $CHART_UNIT_NAME -n 30"
  return 1
}

chart_stop() {
  if chart_active; then
    systemctl --user stop "$CHART_UNIT" && echo "The chart is stopped."
  else
    echo "The chart is not running."
  fi
}

# Chrome with its own profile: without --user-data-dir, Chrome hands the URL to a Chrome that is already running on ANOTHER display and nothing appears here.
# --disable-gpu: the xrdp session has no GPU.
chart_open_browser() {
  local browser
  if ! has_desktop; then
    echo "No desktop session found, so no browser was opened. Open it by hand: $CHART_URL"
    return 0
  fi
  for browser in google-chrome-stable google-chrome chromium chromium-browser; do
    if command -v "$browser" >/dev/null 2>&1; then
      setsid nohup "$browser" --user-data-dir="$BROWSER_PROFILE" --no-first-run --no-default-browser-check --disable-gpu --new-window "$CHART_URL" >/dev/null 2>&1 &
      echo "Opened the chart in the browser: $CHART_URL"
      return 0
    fi
  done
  if command -v xdg-open >/dev/null 2>&1; then
    setsid nohup xdg-open "$CHART_URL" >/dev/null 2>&1 &
    echo "Opened the chart: $CHART_URL"
    return 0
  fi
  echo "No browser found (Chrome, Chromium, xdg-open). Open it by hand: $CHART_URL"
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
  local version config_part chart_part="chart stopped"
  version="$(config_version 2>/dev/null)" || version=""
  if [[ "$version" =~ ^[0-9]+$ ]]; then config_part="config v$version"; else config_part="config unknown (Redis unreadable)"; fi
  chart_active && chart_part="chart running"
  echo "$(de_status_word) | $config_part | $chart_part"
}

# =============================================================================
# The check after a change: every process running, rebuilt its work after time $1, on the right config version, no warnings/errors
# =============================================================================

verify_labels() {  # $1 = UTC time when the action started; the rest = the labels to check
  local since="$1" label unit expected waited=0 ready all restarts version warn problems=0
  shift
  local labels=("$@")
  expected="$(config_version 2>/dev/null)" || expected=""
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
    echo "RESULT: $problems PROBLEM(S) above. See the logs in de/logs/ (de_run_*.log) and the Audit page (item 4)."
  fi
}

# =============================================================================
# Restart ALL of DE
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
    [[ "$label" == publisher ]] && continue
    systemctl --user start "$(unit_of_label "$label")" 2>&1
  done
  echo "Runners started, waiting 5 seconds for the runners to write their first results..."
  sleep 5
  for label in "${labels_array[@]}"; do
    [[ "$label" == publisher ]] && systemctl --user start "$(unit_of_label "$label")" 2>&1
  done
  verify_labels "$since" "${labels_array[@]}"
}

# =============================================================================
# Start and Stop DE
# =============================================================================

de_sync_units() {
  # Idempotent: always copy again + daemon-reload so Start never runs a stale unit if de/deploy/*.service was edited after the last install.
  local unit
  for unit in "$RUNNER_TEMPLATE" "$PUBLISHER_UNIT"; do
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
    [[ "$label" == publisher ]] && continue
    systemctl --user enable --now "$(unit_of_label "$label")" 2>&1
  done
  sleep 5   # so the runners can write their first module results
  for label in "${labels_array[@]}"; do
    [[ "$label" == publisher ]] && systemctl --user enable --now "$(unit_of_label "$label")" 2>&1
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

# =============================================================================
# Menu
# =============================================================================

main_menu() {
  local choice
  while true; do
    clear 2>/dev/null || printf "\033c"
    refresh_lists || echo "(!) Fix de/src/de_config.yaml first."
    echo "============================================================"
    echo "$APP_TITLE — Decision Engine ($APP_DIR)"
    echo "Status: $(status_line)"
    echo "============================================================"
    echo
    echo "  1. Start DE"
    echo "  2. Stop DE              (OE receives no new signals while DE is off)"
    echo "  3. Restart DE           (use it after a code change)"
    echo "  4. Open Chart & Audit   (starts the viewer if needed, opens the browser)"
    chart_active && echo "  5. Stop Chart & Audit"
    echo
    echo "  0. Exit"
    echo
    if ! read -r -p "Choose: " choice; then
      exit 0
    fi
    case "$choice" in
      1) de_start; pause ;;
      2) de_stop; pause ;;
      3) restart_all_de; pause ;;
      4) chart_start && chart_open_browser; pause ;;
      5) chart_stop; pause ;;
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
