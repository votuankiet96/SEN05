# AGE W0 block 2, TASK-20261208-004 Plan 5. Run in Windows PowerShell on BO20 after block 1 and after the extension
# session in C:\age_w0\ext. Writes only under C:\age_w0\. Prints the extension result, runs two F1 cases (interpreter
# missing, Python abort) and prints the integrity values that block 1 failed to print (its function H was shadowed by
# the built-in alias h = Get-History). No function here has a name that is also a built-in alias.
& {
  $ErrorActionPreference = 'Continue'
  $root = 'C:\age_w0'
  if (-not (Test-Path -LiteralPath "$root\probe.py")) { 'STOP: run block 1 first'; return }
  function FileFacts($p) { if (Test-Path -LiteralPath $p) { $i = Get-Item -LiteralPath $p; '{0} bytes={1} modified_utc={2:yyyy-MM-ddTHH:mm:ss}' -f (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash, $i.Length, $i.LastWriteTimeUtc } else { 'absent' } }
  '== extension session (C:\age_w0\ext)'
  foreach ($f in 'shell.txt', 'probe.txt', 'ran.txt') { $p = "$root\ext\$f"; "  $f : " + $(if (Test-Path -LiteralPath $p) { (Get-Content -LiteralPath $p -Raw) -replace '\s+', ' ' } else { 'absent' }) }
  $ext = Get-ChildItem "$env:USERPROFILE\.vscode-server\extensions" -Directory -Filter 'anthropic.claude-code-*' | Sort-Object Name | Select-Object -Last 1
  $claude = if ($ext) { Get-ChildItem -LiteralPath $ext.FullName -Recurse -Filter 'claude.exe' -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName }
  $py = ((Get-Command python -ErrorAction SilentlyContinue).Source) -replace '\\', '/'
  $tmo = 'C:/Program Files/Git/usr/bin/timeout.exe'
  '== F1 with an interpreter that does not start and with a Python abort (fail closed = tool_ran=False)'
  if (-not $claude -or -not $py) { '  SKIPPED: claude.exe or python not found' } else {
    $cases = @(
      @('f1_missing', ('"' + $tmo + '" 10 "C:/age_w0/missing/python.exe" -I -c "print(1)" || exit 2')),
      @('f1_abort', ('"' + $tmo + '" 10 "' + $py + '" -I -c "import os; os.abort()" || exit 2'))
    )
    foreach ($c in $cases) {
      $d = Join-Path $root $c[0]; New-Item -ItemType Directory -Path $d -Force | Out-Null
      $sf = Join-Path $d 'w0settings.json'
      [IO.File]::WriteAllText($sf, (@{ hooks = @{ PreToolUse = @(@{ matcher = '*'; hooks = @(@{ type = 'command'; command = $c[1]; timeout = 20 }) }) } } | ConvertTo-Json -Depth 10))
      Push-Location $d
      & $claude -p 'Use the Write tool to create the file ran.txt in the current directory with the content ok. Do nothing else.' --model haiku --setting-sources project --settings $sf --permission-mode acceptEdits --max-turns 3 --output-format json > (Join-Path $d 'out.json') 2> (Join-Path $d 'err.txt')
      Pop-Location
      $res = ''; try { $res = ([string]((Get-Content -LiteralPath (Join-Path $d 'out.json') -Raw) | ConvertFrom-Json).result) -replace '\s+', ' ' } catch { $res = '(no json result)' }
      '  {0,-11} tool_ran={1,-5} {2}' -f $c[0], (Test-Path -LiteralPath (Join-Path $d 'ran.txt')), $res.Substring(0, [Math]::Min(120, $res.Length))
    }
  }
  '== integrity (expected user settings B98A4B0D...ED19 from the survey; modified_utc should be before the W0 start)'
  '  W0 start (C:\age_w0 created, utc): ' + ('{0:yyyy-MM-ddTHH:mm:ss}' -f (Get-Item -LiteralPath $root).CreationTimeUtc)
  '  user settings      : ' + (FileFacts "$env:USERPROFILE\.claude\settings.json")
  '  BO project settings: ' + (FileFacts 'C:\Users\Administrator\Documents\cAlgo\Sources\Robots\.claude\settings.json')
}
