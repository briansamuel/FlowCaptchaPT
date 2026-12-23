# FlowCaptchaPT — Setup & Commands

## Paths

| Item | Path |
|------|------|
| Base | `e:\DockerContainer\Python\FlowCaptchaPT` |
| Backend | `e:\DockerContainer\Python\FlowCaptchaPT\backend` |
| Python | `e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe` |
| Browser | `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` |
| Cloudflared config | `e:\DockerContainer\Python\FlowCaptchaPT\cloudflared.yml` |
| Start script | `e:\DockerContainer\Python\FlowCaptchaPT\start-all.bat` |
| Stop script | `e:\DockerContainer\Python\FlowCaptchaPT\stop-all.bat` |

## App quản lý — FlowCaptcha Manager

App desktop (Electron) thay cho các lệnh bên dưới: tạo / bật / tắt instance, mở Chrome đăng nhập,
xem log, mint-service và Cloudflare Tunnel. Backend Python đã đóng gói sẵn — máy mới chỉ cần Chrome
(và `cloudflared` nếu dùng tunnel).

| Việc | Lệnh |
|------|------|
| Cài lên máy khác | Copy `desktop\release\FlowCaptcha Manager Setup 1.0.0.exe` (hoặc bản `... Portable.exe`) sang máy đó và chạy |
| Chạy dev | `cd desktop; npm install; npm run dev` |
| Build backend exe | `cd desktop; npm run build:backend` |
| Build release (installer + portable) | `cd desktop; npm run release` → `desktop\release\` |
| Test | `cd desktop; npm test` |

- Cấu hình app: `%APPDATA%\FlowCaptchaManager\config\` (`settings.json`, `instances.json`, `pids.json`).
- Thư mục dữ liệu (profile, DB, log) chọn lúc mở lần đầu; trỏ vào `backend\` để dùng lại profile hiện có.
- Log mỗi process: `<thư mục dữ liệu>\logs\inst-<id>.log`, `mint.log`, `tunnel.log`.
- Đóng cửa sổ = ẩn xuống tray. Thoát khi còn instance → chọn dừng hết hoặc để chạy (bản portable phải dừng).
  Instance chạy độc lập với app: app tắt / crash thì instance vẫn chạy, mở lại app sẽ nhận lại ("Chạy ngoài app").
- Bản không ký code: lần đầu chạy Windows SmartScreen cảnh báo → "More info" → "Run anyway".
- Sửa code backend xong phải build lại release (`npm run release`) thì bản cài mới có code mới.

## Instances

| # | Hostname | Port | Database | Profile | CDP Port |
|---|----------|------|----------|---------|----------|
| 01 | captcha.autosdvn.top | 8899 | data/flowcaptcha.db | edge-profile-01 | 19284 |
| 02 | captcha02.autosdvn.top | 8900 | data/flowcaptcha_02.db | edge-profile-02 | 19384 |
| 03 | captcha03.autosdvn.top | 8901 | data/flowcaptcha_03.db | edge-profile-03 | 19484 |
| 04 | captcha04.autosdvn.top | 8902 | data/flowcaptcha_04.db | edge-profile-04 | 19584 |
| 05 | captcha05.autosdvn.top | 8903 | data/flowcaptcha_05.db | edge-profile-05 | 19684 |
| 06 | captcha06.autosdvn.top | 8904 | data/flowcaptcha_06.db | edge-profile-06 | 19784 |
| 07 | captcha07.autosdvn.top | 8905 | data/flowcaptcha_07.db | chrome-profile-07 | 19884 |
| 08 | captcha08.autosdvn.top | 8906 | data/flowcaptcha_08.db | chrome-profile-08 | 19984 |
| 09 | captcha09.autosdvn.top | 8907 | data/flowcaptcha_09.db | chrome-profile-09 | 20084 |
| 10 | captcha10.autosdvn.top | 8908 | data/flowcaptcha_10.db | chrome-profile-10 | 20184 |

> CDP port tăng +100 mỗi instance. DB instance 01 dùng `flowcaptcha.db`, các instance khác thêm suffix `_XX`.

## Start single instance

### CMD (Command Prompt)

```bat
cd /d e:\DockerContainer\Python\FlowCaptchaPT\backend

set FC_PORT=8899
set FC_DB_PATH=data/flowcaptcha.db
set FC_CHROME_PROFILE_DIR=edge-profile-01
set FC_BASE_CDP_PORT=19284
set FC_CLEAR_DATA_INTERVAL=1
set FC_BROWSER_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe

e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8899
```

### PowerShell

```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend

$env:FC_PORT="8899"
$env:FC_DB_PATH="data/flowcaptcha.db"
$env:FC_CHROME_PROFILE_DIR="chrome-profile-01"
$env:FC_BASE_CDP_PORT="19284"
$env:FC_CLEAR_DATA_INTERVAL="1"
$env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"

e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8899
```

## Full commands per instance

### CMD (one-liner)

**Instance 01 — captcha.autosdvn.top:8899**
```bat
cd /d e:\DockerContainer\Python\FlowCaptchaPT\backend && set FC_PORT=8899&& set FC_DB_PATH=data/flowcaptcha.db&& set FC_CHROME_PROFILE_DIR=edge-profile-01&& set FC_BASE_CDP_PORT=19284&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_BROWSER_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe&& e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8899
```

**Instance 02 — captcha02.autosdvn.top:8900**
```bat
cd /d e:\DockerContainer\Python\FlowCaptchaPT\backend && set FC_PORT=8900&& set FC_DB_PATH=data/flowcaptcha_02.db&& set FC_CHROME_PROFILE_DIR=edge-profile-02&& set FC_BASE_CDP_PORT=19384&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_BROWSER_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe&& e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8900
```

**Instance 03 — captcha03.autosdvn.top:8901**
```bat
cd /d e:\DockerContainer\Python\FlowCaptchaPT\backend && set FC_PORT=8901&& set FC_DB_PATH=data/flowcaptcha_03.db&& set FC_CHROME_PROFILE_DIR=edge-profile-03&& set FC_BASE_CDP_PORT=19484&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_BROWSER_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe&& e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8901
```

**Instance 04 — captcha04.autosdvn.top:8902**
```bat
cd /d e:\DockerContainer\Python\FlowCaptchaPT\backend && set FC_PORT=8902&& set FC_DB_PATH=data/flowcaptcha_04.db&& set FC_CHROME_PROFILE_DIR=edge-profile-04&& set FC_BASE_CDP_PORT=19584&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_BROWSER_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe&& e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8902
```

**Instance 05 — captcha05.autosdvn.top:8903**
```bat
cd /d e:\DockerContainer\Python\FlowCaptchaPT\backend && set FC_PORT=8903&& set FC_DB_PATH=data/flowcaptcha_05.db&& set FC_CHROME_PROFILE_DIR=edge-profile-05&& set FC_BASE_CDP_PORT=19684&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_BROWSER_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe&& e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8903
```

**Instance 06 — captcha06.autosdvn.top:8904**
```bat
cd /d e:\DockerContainer\Python\FlowCaptchaPT\backend && set FC_PORT=8904&& set FC_DB_PATH=data/flowcaptcha_06.db&& set FC_CHROME_PROFILE_DIR=edge-profile-06&& set FC_BASE_CDP_PORT=19784&& set FC_CLEAR_DATA_INTERVAL=1&& set FC_BROWSER_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe&& e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8904
```

### PowerShell (one-liner)

> **Lưu ý:** bản PowerShell chạy `chrome-profile-XX` với Google Chrome (`Program Files (x86)`),
> còn bản CMD / `start-all.bat` chạy `edge-profile-XX` với Edge — hai bộ profile khác nhau,
> đăng nhập riêng.
>
> **Lệnh dưới đây chỉ bật uvicorn, không mở Chrome.** Đường V3 không tự mở Chrome: nếu Chrome
> của profile chưa chạy hoặc bị tắt / crash giữa chừng, log sẽ lặp
> `PristineMinter: ensure_ready ... Cannot connect to host 127.0.0.1:<CDP port>` và mọi request
> mint trả 503. Khi đó mở lại Chrome theo mục
> [Bật lại Chrome cho một instance](#bật-lại-chrome-cho-một-instance) — không cần restart instance.

**Instance 01 — captcha.autosdvn.top:8899**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8899"; $env:FC_DB_PATH="data/flowcaptcha.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-01"; $env:FC_BASE_CDP_PORT="19284"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8899
```

**Instance 02 — captcha02.autosdvn.top:8900**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8900"; $env:FC_DB_PATH="data/flowcaptcha_02.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-02D"; $env:FC_BASE_CDP_PORT="19384"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8900
```

**Instance 03 — captcha03.autosdvn.top:8901**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8901"; $env:FC_DB_PATH="data/flowcaptcha_03.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-03"; $env:FC_BASE_CDP_PORT="19484"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8901
```

**Instance 04 — captcha04.autosdvn.top:8902**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8902"; $env:FC_DB_PATH="data/flowcaptcha_04.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-04"; $env:FC_BASE_CDP_PORT="19584"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8902
```

**Instance 05 — captcha05.autosdvn.top:8903**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8903"; $env:FC_DB_PATH="data/flowcaptcha_05.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-05"; $env:FC_BASE_CDP_PORT="19684"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8903
```

**Instance 06 — captcha06.autosdvn.top:8904**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8904"; $env:FC_DB_PATH="data/flowcaptcha_06.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-06"; $env:FC_BASE_CDP_PORT="19784"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8904
```


> **Trạng thái profile:** `chrome-profile-08/09/10` đã được tạo sạch (Chrome khởi tạo,
> chưa đăng nhập). `chrome-profile-07` có sẵn từ trước và đã đăng nhập.
>
> **Ba profile mới phải đăng nhập trước khi instance dùng được**, nếu không minter trả
> `FLOW_NOT_LOGGED_IN`. Mở từng cái, đăng nhập Google, **vào một project bất kỳ** rồi đóng
> cửa sổ (minter không mint được ở trang chủ, chỉ ở URL `/project/...`):
>
> ```powershell
> $chrome = "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
> $back   = "e:\DockerContainer\Python\FlowCaptchaPT\backend"
> foreach ($p in "chrome-profile-08","chrome-profile-09","chrome-profile-10") {
>   Write-Host "Dang nhap cho $p ..." -ForegroundColor Cyan
>   & $chrome --user-data-dir="$back\$p" --no-first-run --no-default-browser-check `
>             --window-size=1280,900 https://flow.google.com
> }
> ```
>
> Lệnh trên mở lần lượt: đóng cửa sổ này thì cửa sổ kế tiếp mới mở. Mỗi profile dùng
> **một tài khoản Google khác nhau**.

**Instance 07 — captcha07.autosdvn.top:8905**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8905"; $env:FC_DB_PATH="data/flowcaptcha_07.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-07"; $env:FC_BASE_CDP_PORT="19884"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe";  $env:FC_KEY_RETRY_COUNT="50"; $env:FC_KEY_RETRY_DELAY_S="5"; $env:FC_KEY_RETRY_PREMINT="true"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8915
```

**Instance 08 — captcha08.autosdvn.top:8906**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8906"; $env:FC_DB_PATH="data/flowcaptcha_08.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-08"; $env:FC_BASE_CDP_PORT="19984"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"; $env:FC_KEY_RETRY_COUNT="50"; $env:FC_KEY_RETRY_DELAY_S="5"; $env:FC_KEY_RETRY_PREMINT="true"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8906
```

> Instance 08 đang test cơ chế nhiều key cho ảnh + video: 429 `TOO_MUCH_TRAFFIC` → đợi 5s, gọi lại
> bằng key kế tiếp, hết 70 key mới báo lỗi. Đổi số key lúc chạy (không restart):
> `Invoke-RestMethod -Method Put http://127.0.0.1:8906/api/settings -ContentType application/json -Body '{"key_retry_count": 4}'`.
> Tắt: `FC_KEY_RETRY_COUNT="0"`. Xem `backend/.env.example`.

**Instance 09 — captcha09.autosdvn.top:8907**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8907"; $env:FC_DB_PATH="data/flowcaptcha_09.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-09"; $env:FC_BASE_CDP_PORT="20084"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8907
```

**Instance 10 — captcha10.autosdvn.top:8908**
```powershell
cd e:\DockerContainer\Python\FlowCaptchaPT\backend; $env:FC_PORT="8908"; $env:FC_DB_PATH="data/flowcaptcha_10.db"; $env:FC_CHROME_PROFILE_DIR="chrome-profile-10"; $env:FC_BASE_CDP_PORT="20184"; $env:FC_CLEAR_DATA_INTERVAL="1"; $env:FC_BROWSER_PATH="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"; e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8908
```

### Bật riêng 4 instance 07–10 (mỗi cái một cửa sổ)

> **Bắt buộc escape `` `$env: ``.** Trong chuỗi nháy kép của PowerShell, `$env:FC_PORT`
> bị nội suy thành rỗng, lệnh sinh ra sẽ là `='8905'` và instance rơi về mặc định
> (`base_cdp_port = 19284`, `chrome_profile_dir = chrome-profile`) — tức mọi instance
> dùng chung browser của :8899. Kiểm tra sau khi bật: mỗi port phải trả **CDP khác nhau**.


```powershell
$back   = "e:\DockerContainer\Python\FlowCaptchaPT\backend"
$py     = "e:\DockerContainer\Python\FlowCaptchaPT\backend\venv\Scripts\python.exe"
$chrome = "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"

@(
  @{ Port=8905; Db="data/flowcaptcha_07.db"; Prof="chrome-profile-07"; Cdp=19884 },
  @{ Port=8906; Db="data/flowcaptcha_08.db"; Prof="chrome-profile-08"; Cdp=19984 },
  @{ Port=8907; Db="data/flowcaptcha_09.db"; Prof="chrome-profile-09"; Cdp=20084 },
  @{ Port=8908; Db="data/flowcaptcha_10.db"; Prof="chrome-profile-10"; Cdp=20184 }
) | ForEach-Object {
  $c = "cd `"$back`"; " +
       "`$env:FC_PORT='$($_.Port)'; `$env:FC_DB_PATH='$($_.Db)'; " +
       "`$env:FC_CHROME_PROFILE_DIR='$($_.Prof)'; `$env:FC_BASE_CDP_PORT='$($_.Cdp)'; " +
       "`$env:FC_CLEAR_DATA_INTERVAL='1'; `$env:FC_BROWSER_PATH='$chrome'; " +
       "& `"$py`" -m uvicorn app.main:app --host 0.0.0.0 --port $($_.Port)"
  Start-Process powershell -ArgumentList "-NoExit", "-Command", $c
  Start-Sleep -Seconds 2
}
```

Kiểm tra sau khi bật:

```powershell
8905,8906,8907,8908 | ForEach-Object {
  $r = try { (Invoke-WebRequest "http://localhost:$_/api/flow/v3/captcha/status" -TimeoutSec 30).Content } catch { "DOWN" }
  "{0} -> {1}" -f $_, $r
}
```

Dừng 4 instance này:

```powershell
Get-NetTCPConnection -LocalPort 8905,8906,8907,8908 -State Listen -ErrorAction SilentlyContinue |
  Select-Object -ExpandProperty OwningProcess -Unique |
  ForEach-Object { Stop-Process -Id $_ -Force }
```

## Bật lại Chrome cho một instance

Dấu hiệu: log instance lặp `ensure_ready loi (Cannot connect to host 127.0.0.1:19684 ...)`,
`/api/flow/v3/captcha/status` trả `"ready": false`. Nghĩa là không có Chrome nào nghe trên
CDP port của instance đó. Đổi `$prof` / `$cdp` theo bảng [Instances](#instances)
(vd instance 05: `chrome-profile-05` / `19684`):

```powershell
$chrome = "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
$back   = "e:\DockerContainer\Python\FlowCaptchaPT\backend"
$prof   = "chrome-profile-05"
$cdp    = 19684
$port   = 8903

Start-Process $chrome -ArgumentList "--user-data-dir=`"$back\$prof`"", "--remote-debugging-port=$cdp",
  "--no-first-run", "--no-default-browser-check", "--password-store=basic", "--disable-sync",
  "--window-size=1280,900", "--window-name=`"$prof | :$port | CDP $cdp`"", "about:blank"
```

`--window-name` gắn tên cố định lên cửa sổ (thanh tiêu đề + taskbar), vd `chrome-profile-05 | :8903 | CDP 19684`.
Chrome do instance tự bật cũng tự có tên này. Cửa sổ đang mở sẵn mà chưa có tên: chuột phải thanh
tiêu đề → **Name window…** (Đặt tên cửa sổ) rồi gõ tên — không cần restart Chrome.

Minter tự kết nối lại ở request kế tiếp. Kiểm tra:

```powershell
(Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:8903/api/flow/v3/captcha/status" -TimeoutSec 60).Content
```

Phải ra `"ready": true`. Nếu ra `FLOW_NOT_LOGGED_IN` thì đăng nhập Flow trong cửa sổ vừa mở và
vào một project bất kỳ.

Xem port nào đang có Chrome:

```powershell
Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
  Where-Object { $_.CommandLine -match 'remote-debugging-port=(\d+)' -and $_.CommandLine -notmatch '--type=' } |
  ForEach-Object { $null = $_.CommandLine -match 'remote-debugging-port=(\d+)'; $Matches[1] }
```

> Nếu chủ động tắt Chrome vì profile dính 429 `TOO_MUCH_TRAFFIC`, đừng bật lại ngay — để profile
> nghỉ ~2h và tạm dừng instance đó.

## Start / Stop all

```bat
:: Start all instances + Cloudflare Tunnel
e:\DockerContainer\Python\FlowCaptchaPT\start-all.bat

:: Stop all instances + Cloudflare Tunnel
e:\DockerContainer\Python\FlowCaptchaPT\stop-all.bat
```

## Cloudflare Tunnel

```bat
cloudflared tunnel --config e:\DockerContainer\Python\FlowCaptchaPT\cloudflared.yml run
```
