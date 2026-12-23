# Dat cloudflared.exe vao desktop/vendor/ de electron-builder dong goi kem app (resources/cloudflared/).
# Uu tien ban da cai tren may build; khong co thi tai ban moi nhat tu GitHub release cua Cloudflare.
# Khong dung ErrorActionPreference=Stop: PS 5.1 bien stderr cua lenh native thanh loi dung.
$vendor = Join-Path $PSScriptRoot "..\vendor"
$dest   = Join-Path $vendor "cloudflared.exe"
New-Item -ItemType Directory -Force $vendor | Out-Null

$installed = @(
  "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe",
  "$env:ProgramFiles\cloudflared\cloudflared.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1

if ($installed) {
  Copy-Item $installed $dest -Force
  Write-Host "Copied $installed -> $dest"
} else {
  $url = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
  Write-Host "Downloading $url"
  try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing
  } catch {
    Write-Error "Tai cloudflared that bai: $_"; exit 1
  }
}

$ver = & $dest --version 2>&1
if ($LASTEXITCODE -ne 0) { Write-Error "cloudflared.exe khong chay duoc: $ver"; exit 1 }
Write-Host "OK: $ver"
