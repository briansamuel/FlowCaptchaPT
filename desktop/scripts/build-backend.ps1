# Build backend Python thanh backend/dist/flowcaptcha-backend/ (PyInstaller onedir).
# Khong dung ErrorActionPreference=Stop: PS 5.1 bien stderr cua lenh native thanh loi dung.
$root    = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$backend = Join-Path $root "backend"
$py      = Join-Path $backend "venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Error "Khong thay $py - tao venv backend truoc"; exit 1 }

& $py -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
  & $py -m pip install "pyinstaller>=6,<7"
  if ($LASTEXITCODE -ne 0) { Write-Error "pip install pyinstaller that bai"; exit 1 }
}

Push-Location $backend
& $py -m PyInstaller flowcaptcha-backend.spec --noconfirm --clean
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { Write-Error "PyInstaller that bai (exit $code)"; exit 1 }

$exe = Join-Path $backend "dist\flowcaptcha-backend\flowcaptcha-backend.exe"
if (-not (Test-Path $exe)) { Write-Error "Khong thay $exe sau khi build"; exit 1 }
Write-Host "OK: $exe"
