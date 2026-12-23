# Smoke test exe backend: chay instance voi FC_BASE_DIR tam, kiem tra /api/health, /ui/, DB.
param(
  [string]$Exe = (Join-Path $PSScriptRoot "..\..\backend\dist\flowcaptcha-backend\flowcaptcha-backend.exe"),
  [int]$Port = 8999
)
$ErrorActionPreference = "Stop"
$tmp = Join-Path $env:TEMP "fcm-smoke-$Port"
if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
New-Item -ItemType Directory $tmp | Out-Null

$env:FC_BASE_DIR = $tmp
$env:FC_PORT = "$Port"
$env:FC_DB_PATH = "data/smoke.db"
$env:FC_CHROME_PROFILE_DIR = "chrome-profile-smoke"
$env:FC_BASE_CDP_PORT = "$($Port + 20000)"

$p = Start-Process -PassThru -WindowStyle Hidden -FilePath $Exe -ArgumentList "instance","--port","$Port" `
  -WorkingDirectory $tmp -RedirectStandardOutput "$tmp\out.log" -RedirectStandardError "$tmp\err.log"
try {
  $ok = $false
  for ($i = 0; $i -lt 60; $i++) {
    try {
      $h = Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
      if ($h.status -eq "ok") { $ok = $true; break }
    } catch { }
    if ($p.HasExited) { break }
    Start-Sleep -Milliseconds 1000
  }
  if (-not $ok) { Get-Content "$tmp\err.log" -Tail 40; throw "FAIL: /api/health khong tra ok" }
  Write-Host "health: ok (version $($h.version))"

  $ui = Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$Port/ui/" -TimeoutSec 5
  if ($ui.StatusCode -ne 200) { throw "FAIL: /ui/ tra $($ui.StatusCode)" }
  Write-Host "ui: 200"

  if (-not (Test-Path "$tmp\data\smoke.db")) { throw "FAIL: DB khong duoc tao trong FC_BASE_DIR" }
  Write-Host "db: $tmp\data\smoke.db"
  Write-Host "SMOKE OK"
} finally {
  if (-not $p.HasExited) { & taskkill /PID $p.Id /T /F | Out-Null }
}
