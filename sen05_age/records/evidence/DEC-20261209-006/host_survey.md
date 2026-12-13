# AGE host survey: OE (Windows) and DE host og18 (Linux)

Both blocks are read only. They change nothing, start or stop nothing, and touch no trading process, service,
configuration or connection. They print facts and key names only, never setting values. The Owner runs each block
on its host as the user account whose Claude Code sessions AGE is to govern, then pastes the whole output to MA-AGE.

Purpose: the facts for the per-host deployment decision:
- the prerequisites of the kit;
- whether Claude Code is used there;
- the state of the user settings;
- any earlier AGE;
- any automation that could start Claude Code (AGE must never act on a trading process);
- the workspace folders that sessions use.

## OE (Windows): paste into PowerShell

```powershell
& {
$ErrorActionPreference = 'Continue'
"== identity"; $os = Get-CimInstance Win32_OperatingSystem; "host $env:COMPUTERNAME  user $env:USERNAME  $($os.Caption) $($os.BuildNumber)"
"== prerequisites"
if (Get-Command py -ErrorAction SilentlyContinue) { "py -3: " + (& py -3 --version 2>&1) } else { "py: MISSING" }
foreach ($p in 'C:\Program Files\Git\usr\bin\timeout.exe', 'C:\Program Files\Git\bin\bash.exe') { "$p : $(Test-Path $p)" }
"== Claude Code"
$c = Get-Command claude -ErrorAction SilentlyContinue; "claude on PATH: $(if ($c) { $c.Source } else { 'none' })"
Get-ChildItem "$env:USERPROFILE\.vscode\extensions", "$env:USERPROFILE\.vscode-server\extensions" -Directory -Filter 'anthropic.claude-code-*' -ErrorAction SilentlyContinue | ForEach-Object { $_.Name }
"running claude processes: $(@(Get-Process claude -ErrorAction SilentlyContinue).Count)"
"== user settings (key names only)"
$f = "$env:USERPROFILE\.claude\settings.json"
if (Test-Path $f) {
  (Get-FileHash $f).Hash
  try {
    $d = Get-Content $f -Raw | ConvertFrom-Json
    "keys: " + (($d.PSObject.Properties.Name | Sort-Object) -join ', ')
    "disableAllHooks: $([bool]$d.disableAllHooks)"
    if ($d.hooks) { foreach ($ev in $d.hooks.PSObject.Properties) { $cmds = @($ev.Value | ForEach-Object { $_.hooks } | ForEach-Object { $_.command }); "hooks $($ev.Name): $($cmds.Count) (AGE: $(@($cmds | Where-Object { $_ -match 'sen05_age' }).Count))" } }
  } catch { "NOT VALID JSON: $($_.Exception.Message)" }
} else { "absent" }
"== earlier AGE"
foreach ($p in "$env:LOCALAPPDATA\sen05_age", "$env:USERPROFILE\sen05_age_audit") { if (Test-Path $p) { "present: $p" } }; "(end)"
"== automation that could start Claude (names only)"
"scheduled tasks: " + ((Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { ($_.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -match 'claude' } | ForEach-Object { $_.TaskName }) -join ', ')
"services: " + ((Get-CimInstance Win32_Service | Where-Object { $_.PathName -match 'claude' } | ForEach-Object { $_.Name }) -join ', ')
"== Claude workspaces used by this user (folder names)"
Get-ChildItem "$env:USERPROFILE\.claude\projects" -Directory -ErrorAction SilentlyContinue | Select-Object -First 20 | ForEach-Object { $_.Name }
}
```

## DE host og18 (Linux): paste into a terminal

```bash
bash <<'SURVEY'
# AGE host survey (Linux), read only: prints facts, changes nothing, prints no setting values.
echo "== identity"; echo "host $(hostname)  user $(id -un)  $(. /etc/os-release && echo "$PRETTY_NAME")"
echo "== prerequisites"; echo "python3: $(python3 --version 2>&1)"; for c in timeout sha256sum bash; do printf '%s: %s\n' "$c" "$(command -v $c || echo MISSING)"; done
echo "== Claude Code"; echo "claude on PATH: $(command -v claude || echo none)"; ls -d ~/.vscode-server/extensions/anthropic.claude-code-* 2>/dev/null | sed 's|.*/||' || true
echo "running claude processes: $(pgrep -x claude | wc -l)"
echo "== user settings (key names only)"; f=~/.claude/settings.json
if [ -f "$f" ]; then sha256sum "$f" | cut -d' ' -f1; python3 -I - "$f" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except ValueError as e:
    print("NOT VALID JSON:", e); sys.exit()
print("keys:", sorted(d)); print("disableAllHooks:", d.get("disableAllHooks", False))
for ev, groups in (d.get("hooks") or {}).items():
    cmds = [h.get("command", "") for g in groups or [] for h in g.get("hooks") or []]
    print(f"hooks {ev}: {len(cmds)} (AGE: {sum('sen05_age' in c for c in cmds)}, legacy age_redis: {sum('age_redis' in c for c in cmds)})")
PY
else echo "absent"; fi
echo "== earlier AGE"; for d in ~/.local/share/sen05_age ~/.local/state/sen05_age ~/sen05_age_audit; do [ -e "$d" ] && echo "present: $d"; done; echo "(end)"
echo "== automation that could start Claude (names only)"
echo "crontab lines mentioning claude: $(crontab -l 2>/dev/null | grep -ci claude)"
echo "user units mentioning claude: $(grep -lis claude ~/.config/systemd/user/*.service 2>/dev/null | sed 's|.*/||' | tr '\n' ' ')"
echo "system units mentioning claude: $(grep -lis claude /etc/systemd/system/*.service 2>/dev/null | sed 's|.*/||' | tr '\n' ' ')"
echo "== Claude workspaces used by this user (folder names)"; ls ~/.claude/projects 2>/dev/null | grep -v -e "^-tmp-" -e "--cache-" | head -20
SURVEY
```

The Linux block was run on OG8 on 2026-12-09 as a test. It printed only facts and key names. The PowerShell block
could not be run on OG8 (no PowerShell there). It uses only cmdlets of Windows PowerShell 5.1, and every read is
wrapped so that a missing item prints "none", "absent" or "MISSING" instead of failing.
