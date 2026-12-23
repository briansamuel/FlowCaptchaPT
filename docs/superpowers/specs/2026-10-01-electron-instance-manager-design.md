# FlowCaptcha Manager — App Electron quản lý instance (design)

Ngày: 2026-10-01 · Trạng thái: đã duyệt thiết kế trong chat, chờ duyệt spec

## 1. Mục tiêu

Thay chuỗi lệnh `.bat` / PowerShell trong `setup.md`, `start-all.bat`, `stop-all.bat` bằng một app
desktop Windows, cài được lên máy khác (máy trắng, chỉ cần có Chrome/Edge):

- Tạo / sửa / xoá instance; bật / tắt / restart; xem log; xem trạng thái.
- Mở Chrome của profile với đúng CDP port để đăng nhập Flow.
- Quản lý mint-service `:8950` và Cloudflare Tunnel.
- Release: NSIS installer **và** portable `.exe`, Windows x64.

Thành công khi: trên một máy Windows chưa có Python / source code, cài `Setup.exe`, tạo 1 instance,
Start → `GET /api/health` trả `status: ok`, Mở Chrome → đăng nhập → "Kiểm tra ready" trả `ready: true`.

**Ngoài phạm vi bản đầu:** điều khiển nhiều máy từ xa, auto-update, ký code, macOS/Linux, endpoint
legacy `/api/captcha/*` dùng playwright, tự restart khi crash.

## 2. Kiến trúc

```
Electron main process (Node)
 ├─ store        instances.json + settings.json (đọc/ghi, validate)
 ├─ procman      spawn / stop / theo dõi process con, log buffer + file log
 ├─ chrome       mở Chrome/Edge cho 1 profile với CDP port
 ├─ health       poll /api/health; gọi /captcha/status khi bấm nút
 ├─ mint         spawn mint-service, login từng slot
 ├─ tunnel       sinh cloudflared.yml, spawn cloudflared.exe
 └─ ipc          API cho renderer qua preload (contextIsolation, không nodeIntegration)
Renderer (React + Vite + Tailwind) — chỉ gọi window.api.*
Backend (PyInstaller onedir) — resources/backend/flowcaptcha-backend.exe
```

Một process Electron sở hữu mọi process con. Không có service nền riêng.

## 3. Backend đóng gói

### 3.1 Thay đổi trong `backend/` (tối thiểu, tương thích ngược)

- **Không sửa `app/`.** Đã kiểm tra 2026-10-01: `FC_BASE_DIR` / `FM_BASE_DIR` đã đổi được
  `settings.base_dir` / `mint_settings.base_dir` (pydantic-settings đọc field `base_dir` từ env).
  Frontend: PyInstaller onedir đặt module và `datas` cùng dưới `sys._MEIPASS` (`_internal/`), nên
  `_app_dir / "frontend"` trong `app/main.py` tự trỏ đúng `_internal/frontend` — kiểm tra bằng smoke test.
- Thêm `backend/run_backend.py` — entry cho PyInstaller:
  - `flowcaptcha-backend.exe instance --port N` → `uvicorn.run("app.main:app", host="0.0.0.0", port=N)`
  - `flowcaptcha-backend.exe mint --port 8950` → `uvicorn.run("app.mint_service.main:app", host="127.0.0.1", port=...)`
  - `flowcaptcha-backend.exe mint-login <slot>` → `app.mint_service.login.main()`
  - Import app bằng object (không bằng chuỗi) để PyInstaller thu được module.
- Thêm `backend/flowcaptcha-backend.spec` (PyInstaller, onedir, console=True để có stdout cho log):
  - `excludes=["playwright"]` — endpoint legacy sẽ lỗi ImportError trong bản đóng gói; đường V3 không ảnh hưởng.
  - `hiddenimports`: các module uvicorn (`uvicorn.loops.auto`, `uvicorn.protocols.http.auto`,
    `uvicorn.protocols.websockets.auto`, `uvicorn.lifespan.on`), `aiosqlite`, `sqlalchemy.dialects.sqlite`.
  - `datas`: `backend/frontend` → `frontend` (thư mục mà `app/main.py` dùng khi chạy từ source).
  - PyInstaller cài vào `backend/venv` (chỉ là công cụ build, không ảnh hưởng runtime).
- ffmpeg: không đóng gói; dùng nếu có trong PATH (hành vi hiện tại).

Chạy dev từ source (venv) vẫn hoạt động y như trước khi không đặt env mới.

### 3.2 Env truyền cho process

App đặt `cwd = dataDir` (để `.env` nếu có nằm trong dataDir) và env:

| Process  | Env                                                                                         |
|----------|---------------------------------------------------------------------------------------------|
| instance | `FC_BASE_DIR=dataDir`, `FC_PORT`, `FC_DB_PATH`, `FC_CHROME_PROFILE_DIR`, `FC_BASE_CDP_PORT`, `FC_BROWSER_PATH`, `FC_CLEAR_DATA_INTERVAL`, `FC_MINT_SERVICE_URL` (nếu bật dùng mint), + `extraEnv` |
| mint     | `FM_BASE_DIR=dataDir`, `FM_PORT`, `FM_PROFILES`, `FM_HEADLESS`, `FM_CLEAR_INTERVAL_MIN`, `FM_BROWSER_PATH`, `FM_BASE_CDP_PORT`, + `extraEnv` |

Env của hệ thống bắt đầu bằng `FC_`/`FM_` bị xoá trước khi gán, để không lẫn cấu hình máy.

## 4. Dữ liệu

### 4.1 Thư mục dữ liệu (`dataDir`)

- Lần chạy đầu: hộp thoại chọn thư mục, mặc định `%APPDATA%\FlowCaptchaManager\data`.
- Đổi được trong Settings (chỉ khi mọi process đã dừng).
- Trỏ vào `backend/` hiện có để dùng lại `chrome-profile-XX/`, `data/*.db`.

```
dataDir/
  data/flowcaptcha_XX.db
  chrome-profile-XX/
  mint-chrome-0N/
  logs/<instanceId>.log, mint.log, tunnel.log
  cloudflared.yml          (app sinh ra)
```

Cấu hình app (không nằm trong dataDir, để đổi dataDir không mất cấu hình):
`%APPDATA%\FlowCaptchaManager\config\settings.json` và `instances.json`.

### 4.2 `settings.json`

```json
{
  "dataDir": "D:\\FlowCaptchaData",
  "browserPath": "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  "cloudflaredPath": "C:\\Program Files (x86)\\cloudflared\\cloudflared.exe",
  "startAllOnLaunch": false,
  "mint": { "enabled": false, "port": 8950, "profiles": "mint-chrome-01:headed,mint-chrome-02:headless",
            "headless": false, "clearIntervalMin": 10, "baseCdpPort": 19950, "extraEnv": {} },
  "tunnel": { "enabled": false, "tunnelId": "", "credentialsFile": "", "protocol": "http2" }
}
```

`browserPath` rỗng → tự dò Chrome (`Program Files`, `Program Files (x86)`, `%LOCALAPPDATA%`), rồi Edge.
`cloudflaredPath` rỗng → dò `Program Files (x86)\cloudflared`, `Program Files\cloudflared`, PATH.

### 4.3 `instances.json`

```json
[{
  "id": "07",
  "name": "Captcha-07",
  "port": 8905,
  "cdpPort": 19884,
  "profileDir": "chrome-profile-07",
  "dbPath": "data/flowcaptcha_07.db",
  "hostname": "captcha07.autosdvn.top",
  "clearDataInterval": 1,
  "useMint": false,
  "autoStart": true,
  "extraEnv": { "FC_KEY_RETRY_COUNT": "50" }
}]
```

**Validate** (cả khi lưu và khi Start): `id` duy nhất, khớp `^[A-Za-z0-9_-]{1,32}$`; `port`, `cdpPort`
trong 1024–65535 và không trùng với bất kỳ `port`/`cdpPort` nào khác (kể cả mint port và dải CDP
mint `baseCdpPort..+số slot-1`); `profileDir`, `dbPath` duy nhất, là đường dẫn tương đối không chứa
`..`; `hostname` duy nhất nếu có; key `extraEnv` khớp `^(FC|FM)_[A-Z0-9_]+$` và không được ghi đè
các key do app quản lý ở mục 3.2.

**Gợi ý khi thêm mới:** `id` = số kế tiếp 2 chữ số; `port` = cổng trống nhỏ nhất ≥ 8899 chưa dùng;
`cdpPort` = max(cdpPort hiện có, 19184) + 100; `profileDir` = `chrome-profile-<id>`;
`dbPath` = `data/flowcaptcha_<id>.db`.

Không có chức năng nhập hàng loạt: danh sách bắt đầu rỗng, mỗi instance được thêm bằng nút "Thêm".

## 5. Vòng đời process

Trạng thái mỗi instance: `stopped` → `starting` → `running` → `stopping` → `stopped`; nhánh lỗi
`crashed`; thêm `external` (process đang chạy mà không phải con của phiên app hiện tại).

Process con (instance, mint, mint-login, tunnel) được spawn **`detached: true`** với stdout+stderr
ghi **thẳng vào file log** (fd mở chế độ append), không qua pipe. Lý do: libuv trên Windows gắn
process con không-detached vào job object kill-on-close → app thoát / crash là instance chết theo.
Detached + file log ⇒ instance sống độc lập với app, log không mất khi app đóng.

- **Start:** validate → kiểm tra port có ai nghe (`netstat -ano`, nhận diện dòng LISTEN qua địa chỉ
  remote `0.0.0.0:0` / `[::]:0` để không phụ thuộc ngôn ngữ Windows). Có → báo PID, đánh dấu
  `external`, không start. Không → spawn `flowcaptcha-backend.exe instance --port N`.
  `starting` → `running` khi `/api/health` trả 200 (poll 1s, quá 60s → giữ `starting` và cảnh báo).
  PID + tên file exe được ghi vào `config/pids.json`.
- **Stop:** `taskkill /PID <pid> /T /F`; chờ process exit tối đa 10s → `stopped`. Chrome do app mở
  bằng nút "Mở Chrome" không bị đụng (không phải con của backend).
- **Exit:** code 0 → `stopped`; code khác 0 hoặc không spawn được → `crashed`, giữ 20 dòng log cuối
  để hiển thị. Không tự restart.
- **Mở app:** (1) với mỗi bản ghi trong `pids.json`: PID còn sống **và** tên image (`tasklist`) khớp
  tên exe đã ghi → `external`; không khớp → xoá bản ghi (tránh kill nhầm PID bị tái sử dụng sau reboot).
  (2) instance/mint có port đang nghe → `external` với PID đang nghe port. Stop trên `external` =
  taskkill PID đó.
- **Health poll:** mỗi 5s, `GET /api/health` timeout 3s cho mọi instance `running`/`external`.
  3 lần fail liên tiếp → hiện cảnh báo "không phản hồi" (không đổi trạng thái).
- **Kiểm tra ready:** chỉ khi bấm nút → `GET /api/flow/v3/captcha/status` timeout 60s, hiện JSON tóm
  tắt (`ready`, `error`, `cdpPort`). Không poll định kỳ (endpoint giữ lock minter).
- **Start all / Stop all:** mint (nếu bật) → các instance `autoStart` (cách nhau 2s) → tunnel (nếu bật);
  Stop all theo thứ tự ngược lại.
- **Đóng cửa sổ:** ẩn xuống tray. Tray menu: Hiện, Start all, Stop all, Thoát.
  **Thoát:** nếu còn process chạy → hỏi "Dừng tất cả rồi thoát / Thoát nhưng để chạy / Huỷ".
  "Để chạy" = không kill; lần mở sau chúng hiện `external`. Bản **portable** không có lựa chọn
  "Để chạy" (bản portable chạy từ thư mục tạm bị xoá khi app thoát).
- Chỉ cho phép 1 bản app chạy (`requestSingleInstanceLock`).

### 5.1 Log

File `dataDir/logs/<key>.log` (`inst-<id>.log`, `mint.log`, `mint-login.log`, `tunnel.log`) là nguồn
duy nhất: process con ghi vào, app ghi thêm dòng `[manager HH:MM:SS] ...` (Start, thoát, code).
App tail file mỗi 500ms (giải mã UTF-8 an toàn khi ký tự bị cắt giữa 2 lần đọc), giữ 2000 dòng
trong bộ nhớ; lúc mở app nạp sẵn 200 dòng cuối. Xoay vòng **lúc Start**: file > 10MB → đổi tên thành
`.1` (giữ 1 bản cũ) — không xoay khi đang chạy vì process con đang giữ file. Renderer nhận dòng mới
qua IPC event, batch 100ms.

## 6. Chrome

Nút "Mở Chrome" của instance spawn (detached, không theo dõi) `browserPath` với:

```
--user-data-dir=<dataDir>\<profileDir> --remote-debugging-port=<cdpPort>
--no-first-run --no-default-browser-check --password-store=basic --disable-sync
--window-size=1280,900 --window-name="<profileDir> | :<port> | CDP <cdpPort>" <url>
```

`<url>` = `about:blank`; nút "Đăng nhập" dùng cùng lệnh với `https://flow.google.com/`
và nhắc "đăng nhập rồi vào một project bất kỳ". Trước khi mở: nếu `cdpPort` đã có process nghe →
báo "Chrome của profile này đang mở". Trạng thái Chrome (có/không nghe trên CDP port) hiển thị cột riêng,
cập nhật cùng health poll.

## 7. Mint-service

Panel riêng: Start/Stop/log, form cấu hình mục 4.2, trạng thái từ `GET /health` của mint.
"Đăng nhập slot N" chỉ bật khi mint đã dừng → spawn `flowcaptcha-backend.exe mint-login N` như một
process được quản lý (key `mint-login`, log `mint-login.log`); đóng cửa sổ Chrome → process thoát code 0
→ `stopped`. Không cho Start mint khi `mint-login` đang chạy (một profile chỉ mở được một lần).
Instance có `useMint: true` nhận `FC_MINT_SERVICE_URL=http://127.0.0.1:<mint.port>`.

## 8. Cloudflare Tunnel

- Form: tunnel ID, file credentials (chọn file), protocol.
- Sinh `dataDir/cloudflared.yml` mỗi lần Start tunnel, từ instance có `hostname`:

```yaml
tunnel: <tunnelId>
credentials-file: <credentialsFile>
protocol: http2
edge-ip-version: "4"
originRequest: { connectTimeout: 30s, tlsTimeout: 15s, tcpKeepAlive: 30s,
                 noHappyEyeballs: false, keepAliveConnections: 100, keepAliveTimeout: 90s }
ingress:
  - hostname: <hostname>
    service: http://localhost:<port>
  - service: http_status:404
```

  (ghi dạng YAML block thường, như `cloudflared.yml` hiện tại.)
- Spawn `cloudflaredPath tunnel --config <yml> run`, log như instance.
- Nút "Xem trước YAML" hiển thị nội dung sẽ ghi.

## 9. Giao diện

Sidebar: **Instances · Mint · Tunnel · Settings**.

- **Instances:** thanh trên: Start all, Stop all, Thêm. Bảng: trạng thái (chấm màu),
  tên, port, CDP, profile, hostname, Chrome (có/không), uptime, nút hành động (Start/Stop/Restart,
  Mở Chrome, Đăng nhập, Kiểm tra ready, Mở `/ui` trong trình duyệt mặc định, Log, Sửa, Xoá).
  Xoá chỉ xoá cấu hình, không xoá profile/DB (hỏi xác nhận).
- **Log drawer:** chọn process, tự cuộn, nút xoá màn hình, mở file log.
- **Settings:** dataDir, browserPath, cloudflaredPath, startAllOnLaunch, phiên bản app/backend.
- Ngôn ngữ giao diện: tiếng Việt.

## 10. Cấu trúc mã

```
desktop/
  package.json, electron-builder.yml, electron.vite.config.ts, vitest.config.ts, tsconfig.*.json,
  tailwind.config.cjs, build/icon.png (sinh bằng scripts/make-icon.mjs)
  src/main/        index.ts (window, tray, quit), ipc.ts, manager.ts (điều phối instance/mint/tunnel),
                   procman.ts, logs.ts, store.ts, validate.ts, allocate.ts, env.ts, detect.ts,
                   paths.ts, ports.ts, health.ts, chrome.ts, tunnelYaml.ts
  src/preload/     index.ts   (window.api typed)
  src/shared/      types.ts   (Instance, Settings, ProcState, IPC contract)
  src/renderer/    main.tsx, App.tsx, pages/*, components/*
  scripts/build-backend.ps1
  tests/           *.test.ts (vitest)
backend/run_backend.py, backend/flowcaptcha-backend.spec
```

Công cụ: electron-vite (build main/preload/renderer), TypeScript, React 18, Tailwind, vitest,
electron-builder. Node 20 (máy build hiện có v20.19.4).

## 11. Build release

1. `desktop/scripts/build-backend.ps1`: dùng `backend/venv` (Python 3.10), `pip install pyinstaller`
   nếu chưa có, chạy `pyinstaller backend/flowcaptcha-backend.spec --noconfirm`
   → `backend/dist/flowcaptcha-backend/`.
2. `npm run build` (electron-vite) → `npm run dist` (electron-builder):
   - `extraResources: [{ from: "../backend/dist/flowcaptcha-backend", to: "backend" }]`
   - `win.target: [nsis, portable]`, arch x64; NSIS `oneClick: false`, cho chọn thư mục cài.
   - `appId: top.autosdvn.flowcaptcha-manager`, `productName: FlowCaptcha Manager`.
   - Output: `desktop/release/FlowCaptcha Manager Setup <ver>.exe`, `FlowCaptcha Manager <ver> Portable.exe`.
3. `npm run release` = 1 + 2.

Đường dẫn backend lúc chạy: `process.resourcesPath/backend/flowcaptcha-backend.exe` khi đóng gói;
khi dev: `backend/dist/flowcaptcha-backend/flowcaptcha-backend.exe` nếu có, không thì
`backend/venv/Scripts/python.exe backend/run_backend.py`.

Bản không ký code → SmartScreen cảnh báo lần đầu ("More info → Run anyway").
`desktop/release/`, `desktop/node_modules/`, `desktop/out/`, `backend/dist/`, `backend/build/` vào `.gitignore`.

## 12. Kiểm thử

**Tự động (vitest):**
- `validate.ts`: trùng port/cdp/profile/db/hostname, đường dẫn có `..`, key extraEnv sai/ghi đè key quản lý.
- `allocate.ts`: gợi ý id/port/cdp/profile/db (danh sách rỗng → 01 / 8899 / 19284; có sẵn → kế tiếp, bỏ qua cổng đã dùng).
- `env.ts`: dựng env instance/mint, xoá `FC_*`/`FM_*` thừa của hệ thống, `useMint`.
- `tunnelYaml.ts`: YAML đúng thứ tự, chỉ instance có hostname, có rule 404 cuối.
- `ports.ts`: parse output `netstat -ano` → map port → PID.
- `store.ts`: mặc định, merge, file JSON hỏng → dùng mặc định + giữ bản `.broken`.
- `logs.ts`: tail file, dòng dở, CRLF, ký tự UTF-8 bị cắt, file bị cắt ngắn, xoay vòng.
- `procman.ts` (spawn `node` thật): log, stop, crash, exit 0, lệnh không tồn tại, `pids.json`, adopt.
- `manager.ts` (backend giả bằng script node có `/api/health`): vòng đời start → running → stop,
  port bận, backend thiếu, khoá sửa port khi đang chạy, tunnel YAML, mở Chrome.

`FC_BASE_DIR` / `FM_BASE_DIR` của backend: đã kiểm tra tay 2026-10-01, smoke test bước 1 kiểm lại trên bản exe.

**Smoke thủ công (ghi kết quả vào PR / báo cáo):**
1. `flowcaptcha-backend.exe instance --port 8999` với `FC_BASE_DIR` tạm → `/api/health` ok, `/ui` mở được, DB tạo trong thư mục tạm.
2. Bản dev Electron: thêm instance, Start → running, Log có dòng uvicorn, Stop → stopped, port được giải phóng.
3. Cài `Setup.exe` vào thư mục mới, lặp bước 2; chạy portable `.exe`, lặp bước 2.
4. Tunnel: "Xem trước YAML" khớp instance có hostname.
