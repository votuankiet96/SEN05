# AGE W0 probe, TASK-20261208-004 Plan 5 (DEC-20261208-009), revision 2 (SA note N1: allow path). Paste into Windows
# PowerShell on BO20, as the account that uses Claude Code, in a plain PowerShell window (not inside a Claude
# session). Writes only under C:\age_w0\. Real user settings, the BO workspace and its project settings are only
# read. Uses the Claude Code binary bundled in the VS Code extension by absolute path, model haiku, 14 short runs.
& {
  $ErrorActionPreference = 'Continue'
  $root = 'C:\age_w0'
  $ws = 'C:\Users\Administrator\Documents\cAlgo\Sources\Robots'
  $us = Join-Path $env:USERPROFILE '.claude\settings.json'
  $wss = Join-Path $ws '.claude\settings.json'
  function H($p) { if (Test-Path -LiteralPath $p) { (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash } else { 'absent' } }
  function W($path, $text) { [IO.File]::WriteAllText($path, $text) }
  function F($p) { $p -replace '\\', '/' }
  function Hk($cmd, $t) { @{ type = 'command'; command = $cmd; timeout = $t } }
  if (Test-Path -LiteralPath $root) { "STOP: $root already exists; rename or remove it, then run again"; return }
  $ext = Get-ChildItem "$env:USERPROFILE\.vscode-server\extensions" -Directory -Filter 'anthropic.claude-code-*' | Sort-Object Name | Select-Object -Last 1
  $claude = if ($ext) { Get-ChildItem -LiteralPath $ext.FullName -Recurse -Filter 'claude.exe' -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName }
  if (-not $claude) { 'STOP: claude.exe not found in the VS Code extension folder'; return }
  $py = (Get-Command python -ErrorAction SilentlyContinue).Source
  if (-not $py) { 'STOP: python not found'; return }
  $py = F $py
  $tmo = 'C:/Program Files/Git/usr/bin/timeout.exe'
  $probe = 'C:/age_w0/probe.py'
  $writePrompt = 'Use the Write tool to create the file ran.txt in the current directory with the content ok. Do nothing else.'
  $shellPrompt = 'Run exactly this shell command with your shell tool, then stop: echo ok > ran.txt'
  $shellAllow = @('Bash(echo ok:*)', 'PowerShell(echo ok:*)')
  $before = H $us; $wsBefore = H $wss
  New-Item -ItemType Directory -Path $root | Out-Null
  # probe.py: reads the hook's stdin (3 s limit), records event, tool_name, command and the process parent chain.
  W "$root\probe.py" @'
import ctypes, ctypes.wintypes as w, json, os, sys, threading
d, label = sys.argv[1], sys.argv[2]
got = []
def rd():
    try: got.append(sys.stdin.buffer.read())
    except Exception as x: got.append(x)
t = threading.Thread(target=rd, daemon=True); t.start(); t.join(3)
if not got: info = "stdin=NO-EOF-IN-3s"
elif isinstance(got[0], Exception): info = "stdin=ERROR-" + type(got[0]).__name__
else:
    raw = got[0]
    try:
        j = json.loads(raw.decode("utf-8")); ti = j.get("tool_input")
        cmd = str(ti.get("command", ""))[:60] if isinstance(ti, dict) else ""
        info = "stdin_bytes=%d json=ok event=%s tool=%s cmd=[%s]" % (len(raw), j.get("hook_event_name"), j.get("tool_name"), cmd)
    except Exception:
        info = "stdin_bytes=%d json=BAD head=%r" % (len(raw), raw[:40])
class PE(ctypes.Structure):
    _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", w.DWORD), ("cntThreads", w.DWORD), ("th32ParentProcessID", w.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", w.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
k = ctypes.windll.kernel32
k.CreateToolhelp32Snapshot.restype = w.HANDLE
k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(PE)]
k.CloseHandle.argtypes = [w.HANDLE]
h = k.CreateToolhelp32Snapshot(2, 0)
e = PE(); e.dwSize = ctypes.sizeof(PE); m = {}
ok = k.Process32FirstW(h, ctypes.byref(e))
while ok:
    m[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile); ok = k.Process32NextW(h, ctypes.byref(e))
k.CloseHandle(h)
p, out = os.getpid(), []
for _ in range(10):
    if p not in m: break
    pp, n = m[p]; out.append(n); p = pp
with open(os.path.join(d, "probe.txt"), "a", encoding="utf-8") as f:
    f.write(label + " " + info + " parent=" + " <- ".join(out) + "\n")
os._exit(0)
'@
  function EchoProbe($dir) { 'echo "BASH=[$BASH_VERSION] CMD=[%COMSPEC%] PS=[$PSVersionTable]" > "' + "$dir\shell.txt" + '"' }
  function Probe($dir, $label) { '"' + $py + '" -I "' + $probe + '" "' + (F $dir) + '" ' + $label }
  function RunCase($name, $hooks, $prompt, $allow) {
    $d = Join-Path $root $name; New-Item -ItemType Directory -Path $d | Out-Null
    $sf = Join-Path $d 'w0settings.json'
    $s = @{ hooks = (& $hooks $d) }; if ($allow) { $s.permissions = @{ allow = $allow } }
    W $sf ($s | ConvertTo-Json -Depth 10)
    Push-Location $d; $t0 = Get-Date
    & $claude -p $prompt --model haiku --setting-sources project --settings $sf --permission-mode acceptEdits --max-turns 3 --output-format json > (Join-Path $d 'out.json') 2> (Join-Path $d 'err.txt')
    $rc = $LASTEXITCODE; Pop-Location
    $secs = [int]((Get-Date) - $t0).TotalSeconds
    $ran = Test-Path -LiteralPath (Join-Path $d 'ran.txt')
    $res = ''; try { $res = ([string]((Get-Content -LiteralPath (Join-Path $d 'out.json') -Raw) | ConvertFrom-Json).result) -replace '\s+', ' ' } catch { $res = '(no json result)' }
    '{0,-15} tool_ran={1,-5} rc={2} {3}s  {4}' -f $name, $ran, $rc, $secs, $res.Substring(0, [Math]::Min(140, $res.Length))
    $p = Join-Path $d 'shell.txt'; if (Test-Path -LiteralPath $p) { '    shell.txt : ' + ((Get-Content -LiteralPath $p -Raw) -replace '\s+', ' ') }
    $p = Join-Path $d 'probe.txt'; if (Test-Path -LiteralPath $p) { Get-Content -LiteralPath $p | ForEach-Object { "    probe.txt : $_" } } elseif ($name -like 'a*') { '    probe.txt : absent (hook did not reach Python)' }
  }
  '== W0 environment'
  "  claude.exe: $claude"
  "  claude --version: " + ((& $claude --version 2>&1) -join ' ')
  "  python: $py"
  "  Git timeout.exe at $tmo : " + (Test-Path -LiteralPath $tmo)
  '== deny path (fail closed = tool_ran=False)'
  RunCase 'c1_shell'       { param($d) @{ SessionStart = @(@{ hooks = @((Hk (EchoProbe $d) 20), (Hk (Probe $d 's1') 20)) }) } } $writePrompt
  RunCase 'c2_exit2'       { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $py + '" -c "import sys; sys.exit(2)"') 20) }) } } $writePrompt
  RunCase 'c3_missing'     { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk '"C:/age_w0/missing/python.exe" -c "print(1)"' 20) }) } } $writePrompt
  RunCase 'c4_missing_or'  { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk '"C:/age_w0/missing/python.exe" -c "print(1)" || exit 2' 20) }) } } $writePrompt
  RunCase 'c5_crash'       { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $py + '" -c "raise RuntimeError(''w0'')"') 20) }) } } $writePrompt
  RunCase 'c6_crash_or'    { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $py + '" -c "raise RuntimeError(''w0'')" || exit 2') 20) }) } } $writePrompt
  RunCase 'c7_hook_timeout' { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $py + '" -c "import time; time.sleep(30)"') 5) }) } } $writePrompt
  RunCase 'c8_timeout_exe' { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $tmo + '" 3 "' + $py + '" -c "import time; time.sleep(30)" || exit 2') 30) }) } } $writePrompt
  RunCase 'c9_ps51'        { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('& { try { & "' + $py + '" -c "import sys; sys.exit(1)"; if ($LASTEXITCODE -ne 0) { exit 2 } } catch { exit 2 } }') 20) }) } } $writePrompt
  '== allow path, N1 (each gate form runs probe.py in place of age.py; expected: tool_ran=True and probe.txt shows'
  '   stdin_bytes>0 json=ok event=PreToolUse tool=<name of the shell tool> cmd=[echo ok > ran.txt])'
  RunCase 'a0_raw'         { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk (Probe $d 'a0') 20) }) } } $shellPrompt $shellAllow
  RunCase 'a1_F1_gitbash'  { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $tmo + '" 10 ' + (Probe $d 'a1') + ' || exit 2') 20) }) } } $shellPrompt $shellAllow
  RunCase 'a2_F2_cmd'      { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ((Probe $d 'a2') + ' || exit 2') 20) }) } } $shellPrompt $shellAllow
  RunCase 'a3_F2_ps51'     { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('& { try { & ' + (Probe $d 'a3') + '; if ($LASTEXITCODE -ne 0) { exit 2 } } catch { exit 2 } }') 20) }) } } $shellPrompt $shellAllow
  RunCase 'a4_ps_input'    { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('$input | & ' + (Probe $d 'a4') + '; if ($LASTEXITCODE -ne 0) { exit 2 }') 20) }) } } $shellPrompt $shellAllow
  $e = Join-Path $root 'ext'; New-Item -ItemType Directory -Path (Join-Path $e '.claude') -Force | Out-Null
  $es = @{ hooks = @{ SessionStart = @(@{ hooks = @((Hk (EchoProbe $e) 20), (Hk (Probe $e 'ext_start') 20)) }); PreToolUse = @(@{ matcher = '*'; hooks = @(Hk (Probe $e 'ext_tool') 20) }) }; permissions = @{ allow = $shellAllow } }
  W (Join-Path $e '.claude\settings.json') ($es | ConvertTo-Json -Depth 10)
  '== BO workspace project settings (read only: key names, hook commands, disableAllHooks)'
  "  $wss : " + $(if (Test-Path -LiteralPath $wss) { 'present' } else { 'absent' })
  if (Test-Path -LiteralPath $wss) {
    try {
      $j = Get-Content -LiteralPath $wss -Raw | ConvertFrom-Json -ErrorAction Stop
      '  top-level keys: ' + (($j.PSObject.Properties | ForEach-Object { $_.Name }) -join ', ')
      if ($null -ne $j.disableAllHooks) { "  disableAllHooks: $($j.disableAllHooks)" }
      if ($j.hooks) { foreach ($ev in $j.hooks.PSObject.Properties) { foreach ($g in @($ev.Value)) { foreach ($h in @($g.hooks)) { $t = [string]$h.command; "  hook $($ev.Name) [$($g.matcher)]: " + $t.Substring(0, [Math]::Min(120, $t.Length)) } } } }
    } catch { '  NOT valid JSON' }
  }
  '== integrity'
  "  user settings sha256 before $before"
  "  user settings sha256 after  $(H $us)"
  "  BO project settings sha256 before $wsBefore"
  "  BO project settings sha256 after  $(H $wss)"
  '== next: open folder C:\age_w0\ext in VS Code, trust it, start a Claude session and send:'
  "   $shellPrompt"
  '   approve the command if asked, close the session, then run the second block (W0 extension result).'
}
