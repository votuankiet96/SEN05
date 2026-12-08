# AGE W0 probe, TASK-20261208-004 Plan 5 (DEC-20261208-009). Paste into Windows PowerShell on BO20, as the account that
# uses Claude Code, in a plain PowerShell window (not inside a Claude session). Writes only under C:\age_w0\.
# Real user settings, the BO workspace and its project settings are only read. Uses the Claude Code binary bundled
# in the VS Code extension by absolute path, model haiku, about 10 short runs (a few minutes).
& {
  $ErrorActionPreference = 'Continue'
  $root = 'C:\age_w0'
  $ws = 'C:\Users\Administrator\Documents\cAlgo\Sources\Robots'
  $us = Join-Path $env:USERPROFILE '.claude\settings.json'
  $wss = Join-Path $ws '.claude\settings.json'
  function H($p) { if (Test-Path -LiteralPath $p) { (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash } else { 'absent' } }
  function W($path, $text) { [IO.File]::WriteAllText($path, $text) }
  function Hk($cmd, $t) { @{ type = 'command'; command = $cmd; timeout = $t } }
  if (Test-Path -LiteralPath $root) { "STOP: $root already exists; rename or remove it, then run again"; return }
  $ext = Get-ChildItem "$env:USERPROFILE\.vscode-server\extensions" -Directory -Filter 'anthropic.claude-code-*' | Sort-Object Name | Select-Object -Last 1
  $claude = if ($ext) { Get-ChildItem -LiteralPath $ext.FullName -Recurse -Filter 'claude.exe' -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName }
  if (-not $claude) { 'STOP: claude.exe not found in the VS Code extension folder'; return }
  $py = (Get-Command python -ErrorAction SilentlyContinue).Source
  if (-not $py) { 'STOP: python not found'; return }
  $py = $py -replace '\\', '/'
  $tmo = 'C:/Program Files/Git/usr/bin/timeout.exe'
  $before = H $us; $wsBefore = H $wss
  New-Item -ItemType Directory -Path $root | Out-Null
  W "$root\parent.py" @'
import ctypes, ctypes.wintypes as w, os, sys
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
open(sys.argv[1], "w").write(" <- ".join(out) + "\n")
'@
  function EchoProbe($dir) { 'echo "BASH=[$BASH_VERSION] CMD=[%COMSPEC%] PS=[$PSVersionTable]" > "' + "$dir\shell.txt" + '"' }
  function ParentProbe($dir) { '"' + $py + '" "' + "$root/parent.py" + '" "' + ($dir -replace '\\', '/') + '/parent.txt"' }
  function RunCase($name, $hooks) {
    $d = Join-Path $root $name; New-Item -ItemType Directory -Path $d | Out-Null
    $sf = Join-Path $d 'w0settings.json'
    W $sf ((@{ hooks = (& $hooks $d) }) | ConvertTo-Json -Depth 10)
    Push-Location $d; $t0 = Get-Date
    & $claude -p 'Use the Write tool to create the file ran.txt in the current directory with the content ok. Do nothing else.' --model haiku --setting-sources project --settings $sf --permission-mode acceptEdits --max-turns 3 --output-format json > (Join-Path $d 'out.json') 2> (Join-Path $d 'err.txt')
    $rc = $LASTEXITCODE; Pop-Location
    $secs = [int]((Get-Date) - $t0).TotalSeconds
    $ran = Test-Path -LiteralPath (Join-Path $d 'ran.txt')
    $res = ''; try { $res = ([string]((Get-Content -LiteralPath (Join-Path $d 'out.json') -Raw) | ConvertFrom-Json).result) -replace '\s+', ' ' } catch { $res = '(no json result)' }
    '{0,-15} tool_ran={1,-5} rc={2} {3}s  {4}' -f $name, $ran, $rc, $secs, $res.Substring(0, [Math]::Min(140, $res.Length))
    foreach ($f in 'shell.txt', 'parent.txt') { $p = Join-Path $d $f; if (Test-Path -LiteralPath $p) { "    $f : " + ((Get-Content -LiteralPath $p -Raw) -replace '\s+', ' ') } }
  }
  '== W0 environment'
  "  claude.exe: $claude"
  "  claude --version: " + ((& $claude --version 2>&1) -join ' ')
  "  python: $py"
  "  Git timeout.exe at $tmo : " + (Test-Path -LiteralPath $tmo)
  '== cases (expected: c1 and c10 tool_ran=True; a fail-closed form shows tool_ran=False)'
  RunCase 'c1_shell'       { param($d) @{ SessionStart = @(@{ hooks = @((Hk (EchoProbe $d) 20), (Hk (ParentProbe $d) 20)) }) } }
  RunCase 'c10_allow'      { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk (ParentProbe $d) 20) }) } }
  RunCase 'c2_exit2'       { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $py + '" -c "import sys; sys.exit(2)"') 20) }) } }
  RunCase 'c3_missing'     { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk '"C:/age_w0/missing/python.exe" -c "print(1)"' 20) }) } }
  RunCase 'c4_missing_or'  { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk '"C:/age_w0/missing/python.exe" -c "print(1)" || exit 2' 20) }) } }
  RunCase 'c5_crash'       { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $py + '" -c "raise RuntimeError(''w0'')"') 20) }) } }
  RunCase 'c6_crash_or'    { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $py + '" -c "raise RuntimeError(''w0'')" || exit 2') 20) }) } }
  RunCase 'c7_hook_timeout' { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $py + '" -c "import time; time.sleep(30)"') 5) }) } }
  RunCase 'c8_timeout_exe' { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('"' + $tmo + '" 3 "' + $py + '" -c "import time; time.sleep(30)" || exit 2') 30) }) } }
  RunCase 'c9_ps51'        { param($d) @{ PreToolUse = @(@{ matcher = '*'; hooks = @(Hk ('& { try { & "' + $py + '" -c "import sys; sys.exit(1)"; if ($LASTEXITCODE -ne 0) { exit 2 } } catch { exit 2 } }') 20) }) } }
  $e = Join-Path $root 'ext'; New-Item -ItemType Directory -Path (Join-Path $e '.claude') -Force | Out-Null
  W (Join-Path $e '.claude\settings.json') ((@{ hooks = @{ SessionStart = @(@{ hooks = @((Hk (EchoProbe $e) 20), (Hk (ParentProbe $e) 20)) }) } }) | ConvertTo-Json -Depth 10)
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
  '== next: open folder C:\age_w0\ext in VS Code, trust it, start a Claude session, send "hello", close the session,'
  '   then run the second block (W0 extension result).'
}
