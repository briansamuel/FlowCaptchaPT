# Flow API V3

> Bản V3 xây ngày 2026-09-23. Đã test 22/22 case pass trên tài khoản `PAYGATE_TIER_TWO`.
> Prefix: `/api/flow/v3` · Code: [backend/app/api/flow_v3.py](../backend/app/api/flow_v3.py)

---

## 1. V3 khác V1/V2 chỗ nào

### 1.1 reCAPTCHA token — nguyên nhân V1/V2 hỏng

Flow cố tình **đầu độc** `grecaptcha.enterprise.execute` trên trang của nó:

```js
var d = c.execute.bind(c);        // cất bản gốc vào closure riêng
c.execute = (e, f) => d(e, Object.assign({}, f, {
  action: "extension_hijack_detected"   // ép action, ghi đè action của caller
}));
```

`backend/app/captcha/service.py` mint bằng đúng hàm đã bị đầu độc, nên mọi token đều mang
action `extension_hijack_detected` → Google trả `PUBLIC_ERROR_UNUSUAL_ACTIVITY`.

V3 dùng [backend/app/captcha/pristine.py](../backend/app/captcha/pristine.py): đặt accessor theo
chuỗi `window.grecaptcha` → `.enterprise` → `.execute` ngay từ document-start
(`Page.addScriptToEvaluateOnNewDocument`), bắt đúng **lần gán đầu tiên** = bản gốc native.
Chi tiết cơ chế: [FLOW_BATCHEXECUTE_MECHANISM.md](FLOW_BATCHEXECUTE_MECHANISM.md#5-recaptcha-enterprise--điểm-chặn-chính).

Token **phải mint trên flow.google.com**. Mint trên labs.google (cách cũ) bị API từ chối.

### 1.1b V1/V2 cũng đã được vá

`_mint_recaptcha()` trong [backend/app/api/flow.py](../backend/app/api/flow.py) nay thử
PristineMinter trước, chỉ rơi về captcha service cũ nếu không có Chrome/CDP. Nhờ đó **toàn bộ
endpoint V1/V2 dùng chung hàm này đều sống lại**, không cần client đổi gì:

| Endpoint | Trước vá | Sau vá |
|---|---|---|
| `POST /api/flow/images/generate` (V1) | 403 UNUSUAL_ACTIVITY | 200 OK · 11.4s |
| `POST /api/flow/images/generate-v2` | 403 UNUSUAL_ACTIVITY | 200 OK · 10.6s |
| `POST /api/flow/images/generate-v3` (cũ) | 403 UNUSUAL_ACTIVITY | 200 OK · 11.2s |
| `POST /api/flow/images/upscale` | 403 UNUSUAL_ACTIVITY | 200 OK · 16.4s |

**Phần video của V1/V2 thực ra đã đúng sẵn** (đã kiểm chứng bằng test thật):

| Endpoint | Trạng thái |
|---|---|
| `POST /api/flow/videos/generate` | OK — đã dùng `structuredPrompt` + `useV2ModelConfig` |
| `POST /api/flow/videos/status` | OK — đã dùng `media` format + `getMediaUrlRedirect` lấy `fifeUrl` |
| `POST /api/flow/videos/upscale` | Đã vá — trước trả `operationName: null` vì parse theo schema `operations[]` cũ; nay dùng chung `_parse_video_response()` nên trả `<mediaId>_upsampled` + status |
| `POST /api/flow/videos/generate-v1` | Giữ nguyên payload legacy (`textInput.prompt`) — cố ý, cho client cũ |

Nói cách khác: sau khi vá token + vá parser upscale, **V1/V2 dùng được cho cả ảnh lẫn video**.
V3 vẫn đáng dùng cho client mới nhờ registry model, tự chọn endpoint theo `videoModelKey`,
và validate input trước khi bắn request (tránh tốn credit vì payload sai).

### 1.1c Mint service dùng chung (`backend/app/mint_service/`)

Thay vì mỗi instance API tự chạy một browser để mint, một **mint service** duy nhất giữ
1–2 Google Chrome đã đăng nhập Flow và cấp token cho cả 10 instance:

```
Instance API ×10 ──GET /mint?action=IMAGE_GENERATION──▶ Mint service :8950 (127.0.0.1)
                                                          ├─ Token pool: 4 token sẵn / action, TTL 90s
                                                          ├─ Chrome #1 (mint-chrome-01) ── PristineMinter
                                                          └─ Chrome #2 (mint-chrome-02) ── PristineMinter
```

- Instance bật bằng `FC_MINT_SERVICE_URL=http://127.0.0.1:8950` (đã có sẵn trong `start-all.bat`).
  Để trống → instance mint bằng PristineMinter riêng như trước.
- Pool mint bù ở nền, nên request thường nhận token trong **~2 ms**; hết pool thì mint trực tiếp
  (~200–400 ms trên tab đã ấm). Action nào 10 phút không có request thì ngừng mint bù.
- Profile `mint-chrome-*` nằm ngoài vùng `clear_data` của các instance nên **không bị đăng xuất**
  mỗi phút như `edge-profile-*`.
- Đăng nhập một lần cho mỗi profile (khi service đang tắt):
  `venv\Scripts\python.exe -m app.mint_service.login 1` (rồi `2`), mở ít nhất 1 project, đóng cửa sổ.

| Endpoint (mint service) | Mô tả |
|---|---|
| `GET /mint?action=IMAGE_GENERATION` | Token từ pool, hoặc mint trực tiếp. Header `X-Mint-Key` nếu đặt `FM_API_KEY` |
| `GET /status` | Trạng thái từng Chrome (`ready` / `not_logged_in` / `error`), pool, lịch clear |
| `GET /health` | `ok` khi có ít nhất 1 Chrome sẵn sàng |
| `POST /clear[?force=true]` | Clear cache/site data ngay trên mọi Chrome (giữ đăng nhập) |
| `PUT /settings` | Chỉnh lúc chạy: `{"clearIntervalMin": 10, "clearMinGapS": 60, "poolSize": 4}` |

Biến môi trường (prefix `FM_`): `FM_PROFILES` (mặc định `mint-chrome-01,mint-chrome-02`),
`FM_HEADLESS` (mặc định `false`), `FM_BROWSER_PATH`, `FM_POOL_SIZE` (4), `FM_TOKEN_TTL_S` (90),
`FM_PREFILL_ACTIONS`, `FM_IDLE_STOP_S` (600), `FM_API_KEY`, `FM_BASE_CDP_PORT` (19950),
`FM_CLEAR_INTERVAL_MIN` (10, `0` = tắt clear định kỳ), `FM_CLEAR_MIN_GAP_S` (60),
`FM_HEADED_ACTIONS` (`VIDEO_GENERATION`).

**Clear cache chống `TOO_MUCH_TRAFFIC`.** Tạo nhiều ảnh liên tục từ một browser, Flow trả
`PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC` (429); clear dữ liệu duyệt web của profile là
hết. `clear_data.py` của instance bấm "Delete data" với mọi ô tick → xoá cả cookie → đăng xuất,
không dùng được cho mint profile. Mint service có clear riêng (`app/mint_service/clear.py`)
**giữ đăng nhập**: xoá HTTP cache, localStorage/IndexedDB/Cache Storage/service worker của các
origin Flow + reCAPTCHA, cookie `_GRECAPTCHA`, rồi đóng tab mint để lần sau mở tab mới (client
reCAPTCHA mới). Mất ~0,3 s + ~2–8 s mở lại tab; chạy lần lượt từng Chrome nên luôn còn một cái mint.
Kích hoạt theo 3 cách: định kỳ (`FM_CLEAR_INTERVAL_MIN`, chỉnh trong `start-all.bat` qua
`MINT_CLEAR_INTERVAL_MIN`), thủ công (`POST /clear`), và **tự động khi instance gặp 429** —
`_flow_request` gọi `remote.request_clear()`; `FM_CLEAR_MIN_GAP_S` chặn clear dồn dập khi nhiều
request cùng lỗi.

**Headed hay headless — đã đo (2026-09-25, Chrome 153, request thật qua V3):**

| Endpoint | Token từ Chrome headless | Token từ Chrome headed |
|---|---|---|
| `batchGenerateImages` (14 ảnh, 4 song song, 91 s) | 14/14 OK, 0 `TOO_MUCH_TRAFFIC` | OK |
| `batchAsyncGenerateVideoText` (t2v) | 403 `PUBLIC_ERROR_UNUSUAL_ACTIVITY` | OK, xong sau 26 s |
| `batchAsyncGenerateVideoStartImage` (i2v) | (không thử — cùng ngưỡng) | OK, xong sau 39 s |

Video có ngưỡng điểm reCAPTCHA cao hơn ảnh. Vì vậy mint service **route theo action**:
`FM_HEADED_ACTIONS` (mặc định `VIDEO_GENERATION`) chỉ mint trên Chrome headed khi có ít nhất
một cái; ảnh mint trên bất kỳ Chrome nào. Cấu hình từng profile bằng hậu tố:

```
FM_PROFILES=mint-chrome-01:headed,mint-chrome-02:headless   # mặc định trong start-all.bat
```

Cả hai headed = an toàn nhất; cả hai headless = chỉ dùng được cho ảnh (service log cảnh báo).
`GET /status` có `headedActions` và `headless` của từng slot để kiểm tra.

### 1.2 Payload video sửa lại cho đúng UI hiện tại

| Chỗ | V1/V2 | V3 |
|---|---|---|
| t2v / i2v | `textInput: {prompt: "..."}` | `textInput: {structuredPrompt: {parts: [{text}]}}` |
| t2v / fl / r2v | thiếu | thêm `useV2ModelConfig: true` |
| upsample video | thiếu | thêm `resolution: VIDEO_RESOLUTION_1080P\|4K` |
| poll status | `{operations: [{operation: {name}}]}` → **400** | `{media: [{name: mediaId, projectId}]}` |

### 1.3 Tự động chọn endpoint

Client chỉ truyền `videoModelKey`; V3 suy ra mode (t2v/i2v/fl/r2v/edit) và gọi đúng endpoint,
đồng thời validate input trước khi bắn request lên Google (tránh tốn credit vì payload sai).

---

## 2. Endpoint

### Meta

| Method | Path | Ghi chú |
|---|---|---|
| GET | `/api/flow/v3/models` | Registry 3 model ảnh + 29 model video, kèm mode & credit |
| GET | `/api/flow/v3/captcha/status` | Minter đã bắt được bản gốc chưa |
| POST | `/api/flow/v3/captcha/token?action=IMAGE_GENERATION` | Mint thử 1 token (debug) |
| POST | `/api/flow/v3/credits` | Số credit còn lại |

### Ảnh

| Method | Path |
|---|---|
| POST | `/api/flow/v3/images/generate` |
| POST | `/api/flow/v3/images/upscale` |

### Video

| Method | Path |
|---|---|
| POST | `/api/flow/v3/videos/generate` |
| POST | `/api/flow/v3/videos/upscale` |
| POST | `/api/flow/v3/videos/status` |

### Media

| Method | Path | Ghi chú |
|---|---|---|
| POST | `/api/flow/v3/media/signed-url` | Signed GCS URL — xác thực bằng **cookie**, không phải Bearer |
| GET | `/api/flow/v3/media/{mediaId}` | ⚠️ Google trả 400, format id chưa xác định — dùng `signed-url` thay thế |

---

### Task bất đồng bộ (`api/flow_v3_tasks.py`, 2026-09-29)

Cloudflare Tunnel trước instance cắt mọi request không có response header sau **100 s** (HTTP 524).
Một lệnh tạo video có thể lâu hơn nhiều (upload, mint reCAPTCHA, vòng đổi key của `_flow_request_keys`
khi Google trả 429 `TOO_MUCH_TRAFFIC`: `FC_KEY_RETRY_COUNT × FC_KEY_RETRY_DELAY_S`). Task chạy **chính
handler gốc** trong nền — mint/đổi key vẫn ở FlowCore như cũ — và trả `taskId` ngay; client poll bằng
các request ngắn.

| Method | Path | Ghi chú |
|---|---|---|
| POST | `/api/flow/v3/tasks/{operation}` | `operation`: `videos/generate`, `videos/upscale`, `images/generate`, `images/upscale`; body = body của route gốc → `202 {"success": true, "taskId", "status": "processing", "operation"}`. Body sai kiểu → 422 ngay (không tạo task). |
| GET | `/api/flow/v3/tasks/{taskId}` | `200 {"status": "processing", "elapsedMs"}` hoặc `200 {"status": "done", "statusCode", "result", "elapsedMs"}` — `statusCode`/`result` = đúng HTTP status và body route gốc trả (lỗi: `{"detail": {...}}`). Không có → `404 TASK_NOT_FOUND`. |

- Task chỉ nằm trong bộ nhớ tiến trình: poll **đúng instance** đã tạo task; FlowCore khởi động lại → 404.
- Kết quả giữ 2 giờ sau khi xong; task chạy quá 30 phút bị hủy (`statusCode` 504 `TASK_TIMEOUT`).
- `taskId` = uuid4 ngẫu nhiên. Gateway PlenXFlow (chế độ `X-PlenX-Async`) tạo task rồi poll mỗi ~5 s;
  instance chưa có API này (404 ở `tasks/…`) thì gateway gọi route đồng bộ như trước.

## 3. Xác thực

Mọi endpoint (trừ `media/signed-url`) nhận trong body:

```json
{
  "accessToken": "ya29....",
  "cookies": "SID=...; __Secure-1PSID=...; ...",
  "projectId": "b86eccdc-d34e-43ee-9baa-18064dcd93d0"
}
```

- `accessToken` lấy từ `https://labs.google/fx/api/auth/session`
- `projectId: "auto"` sẽ dùng session đã đăng ký trước đó (round-robin + LRU)
- `media/signed-url` chỉ cần `cookies`

**Endpoint credits dùng `Authorization: Bearer <access_token>`.** Dạng `?key=<access_token>`
trả 401 `API keys are not supported by this API` — không dùng được.

---

## 4. Model

### Ảnh (`imageModel`)

| Key | Tên |
|---|---|
| `HARBOR_SEAL` | Nano Banana 2 Lite |
| `BELUGA` | Nano Banana 2 (tên UI Flow gửi từ 2026-10-06, UI có lúc ghi 2.1) |
| `GEM_PIX_2` | Nano Banana Pro |

> `NARWHAL` (tên cũ của Nano Banana 2) không còn trong catalog của Flow: gửi `NARWHAL` thì V3 tự đổi sang `BELUGA`
> (`IMAGE_MODEL_ALIASES`), response có `"model": "BELUGA"` và `"aliasApplied": true`. GET /models chỉ liệt kê tên thật.

### Video (`videoModelKey`)

| Mode | Key | Credit |
|---|---|---|
| t2v | `abra_t2v_4s` / `_6s` / `_8s` / `_10s` | 7 / 10 / 12 / 15 |
| edit | `abra_edit` | — |
| i2v | `abra_i2v_4s_360p` / `_6s_360p` / `_8s_360p` / `_10s_360p` | 4 / 5 / 6 / 7 — **chưa test qua REST** |
| fl | `omni_flash_i2v_4s_first_last_360p` … `_10s_first_last_360p` | 4 / 5 / 6 / 7 — **chưa test qua REST** |
| t2v | `veo_3_1_t2v_lite` | 10 |
| i2v | `veo_3_1_i2v_s_lite` | 10 |
| fl | `veo_3_1_i2v_s_lite_fl` | 10 |
| r2v | `veo_3_1_r2v_lite_landscape` | 10 |
| t2v/i2v/fl/r2v | `veo_3_1_*_low_priority*` | 0 |
| t2v | `veo_3_1_t2v_fast` / `_fast_portrait` | 20 |
| i2v | `veo_3_1_i2v_s_fast` / `_fast_portrait` | 20 |
| fl | `veo_3_1_i2v_s_fast_fl` / `_fast_portrait_fl` | 20 |
| r2v | `veo_3_1_r2v_fast_landscape` / `_fast_portrait` | 20 |
| t2v | `veo_3_1_t2v` / `_portrait` | 100 |
| i2v | `veo_3_1_i2v_s` / `_portrait` | 100 |
| fl | `veo_3_1_i2v_s_fl` / `_portrait_fl` | 100 |
| upsample | `veo_3_1_upsampler_1080p` / `_4k` | 0 / 50 |
| t2v / i2v / fl | **clip 4s / 6s** — `veo_3_1_t2v_fast_4s` / `_6s`, `veo_3_1_i2v_s_fast_4s` / `_6s` (+ `_fl`) | 20 (như 8s) |
| t2v / i2v / fl | `veo_3_1_t2v_lite_4s` / `_6s`, `veo_3_1_i2v_s_lite_4s` / `_6s` (+ `_fl`) | 10 |
| t2v / i2v / fl | `veo_3_1_t2v_lite_4s_low_priority` / `_6s_…`, `veo_3_1_i2v_s_lite_4s[_fl]_low_priority` / `_6s…` | 0 |
| t2v / i2v / fl | `veo_3_1_t2v_quality_4s` / `_6s`, `veo_3_1_i2v_s_quality_4s` / `_6s` (+ `_fl`) | 100 |

> Key 4s / 6s lấy từ catalog UI Flow (HTrJv, 2026-10-06): **không** có hậu tố `_ultra` hay `_portrait`, một key nhận cả
> 16:9 và 9:16 qua `aspectRatio`. R2V không có bản 4s / 6s (chỉ Omni `abra_t2v_*` có). Credit theo catalog TeSt 02 (tier 3):
> Fast 10, Lite 5, Quality 100 — registry ghi bằng bản 8s cùng dòng. Thêm 2026-10-07, **chưa test qua REST**.

`aspectRatio` bỏ trống sẽ tự suy từ model (`*_portrait` → `VIDEO_ASPECT_RATIO_PORTRAIT`).

> Tài khoản test **không** dùng được các model `*_low_priority*` — Google trả
> `403 PUBLIC_ERROR_MODEL_ACCESS_DENIED`. Tuỳ tier tài khoản.

---

## 5. Ví dụ

### Tạo ảnh

```bash
curl -X POST http://127.0.0.1:8900/api/flow/v3/images/generate \
  -H 'Content-Type: application/json' -d '{
    "accessToken": "ya29...", "cookies": "SID=...", "projectId": "b86eccdc-...",
    "promptText": "a lone fisherman boat on a misty river at dawn",
    "imageModel": "GEM_PIX_2",
    "aspectRatio": "IMAGE_ASPECT_RATIO_LANDSCAPE"
  }'
```

```json
{
  "success": true,
  "mode": "t2i",
  "media": [{"mediaId": "...", "fifeUrl": "https://flow-content.google/image/...",
             "dimensions": {"width": 1376, "height": 768}}],
  "elapsedMs": 26700
}
```

Thêm `referenceImages: [{base64, mimeType}]` để chuyển sang i2i, `count: 1..4` để tạo nhiều ảnh.

`referenceMediaIds: ["<mediaId>", ...]` (2026-10-10) — dùng ảnh **đã có trên Flow** làm tham chiếu, không upload lại.
Dùng chung được với `referenceImages` (gộp cả hai vào `imageInputs`). Giá trị là `mediaId` mà `/images/generate`
trả về (`media[].mediaId`) hoặc `mediaId` của ảnh upload — với ảnh tạo ra, `mediaName` và `mediaId` là **cùng một UUID**
(test thật 2026-10-10 trên sd6: i2i bằng ID đó → OK; ID không tồn tại → Google 400 `INVALID_ARGUMENT`, không tạo ảnh).
Media phải thuộc project được gọi: với `projectId: "auto"`, V3 tự chọn project đã tạo ra `referenceMediaIds[0]` (như upscale).

### Tạo video + theo dõi

```bash
# 1. submit
curl -X POST .../videos/generate -d '{..., "promptText":"drone over pine forest",
                                       "videoModelKey":"abra_t2v_4s"}'
# → {"operations":[{"operationName":"53329930-...","mediaId":"53329930-..."}], "mode":"t2v"}

# 2. poll (khong ton credit, khong can recaptcha)
curl -X POST .../videos/status -d '{..., "mediaIds":["53329930-..."]}'
# → {"media":[{"status":"MEDIA_GENERATION_STATUS_SUCCESSFUL","done":true,"successful":true}]}

# 3. lay link tai
curl -X POST .../media/signed-url -d '{"cookies":"SID=...","mediaId":"53329930-..."}'
# → {"signedUrl":"https://flow-content.google/video/...?Expires=...&Signature=..."}
```

`referenceMediaIds: ["<mediaId>", ...]` (2026-10-10) — r2v/edit bằng ảnh **đã có trên Flow**, không upload lại.
Gộp chung với `referenceImages[]` (ảnh upload đứng trước, rồi tới `referenceMediaIds`) thành `requests[].referenceImages`.
Chỉ gửi `referenceMediaIds` cũng đủ để Omni (`abra_*`) tự suy ra mode r2v. Giống ảnh: với `projectId: "auto"`,
V3 chọn project đã tạo ra `referenceMediaIds[0]`. Response có `referenceImageIds` (danh sách mediaId thực gửi đi).

```bash
curl -X POST .../videos/generate -d '{..., "promptText":"the cabin, slow orbit shot",
                                       "videoModelKey":"veo_3_1_r2v_lite",
                                       "referenceMediaIds":["3fad3673-6518-47db-b72b-877d3fd9d203"]}'
```

`startImageMediaId` / `endImageMediaId` (2026-10-16) — i2v/fl bằng ảnh **đã có trên Flow**, không upload lại.
Thay cho `startImageBase64`/`startImageUrl` (và `endImage*`); có mediaId thì bỏ qua base64/url của frame đó.
Trộn được: ví dụ start bằng mediaId, end bằng url. Omni (`abra_*`) tự suy mode i2v/fl từ các trường này.
Response có `startImageId` / `endImageId` (mediaId thực gửi đi).

Chọn project khi `projectId: "auto"`: V3 lấy project đã tạo ra media đầu tiên theo thứ tự
`videoMediaId` → `startImageMediaId` → `endImageMediaId` → `referenceMediaIds[0]`. Trước 2026-10-16,
edit chỉ bằng `videoMediaId` có thể xoay sang project khác → Google báo "Media not found".

```bash
curl -X POST .../videos/generate -d '{..., "promptText":"camera slowly pushes in",
                                       "videoModelKey":"abra_t2v_4s",
                                       "startImageMediaId":"3fad3673-6518-47db-b72b-877d3fd9d203"}'
```

### Edit (V2V) với video gửi kèm (`referenceVideos` / `videoUrl`)

Video vừa upload lên Flow ở trạng thái PENDING khoảng 40 giây (đo 2026-10-10: upload xong lúc 8 s, sẵn sàng lúc 48 s).
Gửi edit lúc video còn PENDING thì Google nhận job rồi trả FAILED (code 13), không kèm lý do. Từ 2026-10-10,
V3 upload xong sẽ poll trạng thái video nguồn (3 s một lần, tối đa 120 s) và chỉ gửi edit khi video đã SUCCESSFUL.
Vì vậy request sẽ lâu hơn khoảng 40 s. Response có `sourceVideoMediaId` và `sourceVideoWaitMs`.

- Video nguồn FAILED/BLOCKED → HTTP 400 `VIDEO_UPLOAD_FAILED`, không gửi edit.
- Quá 120 s vẫn chưa sẵn sàng → HTTP 504 `VIDEO_UPLOAD_NOT_READY`, trả kèm `videoMediaId`. Gửi lại bằng
  `videoMediaId` này sau ít phút, không cần upload lại.
- Client tự truyền `videoMediaId` (video Flow tạo ra hoặc đã upload trước): giữ như cũ, không poll.

### Paygate tier (`clientContext.userPaygateTier`)

Từ 2026-10-10 V3 không còn hardcode `PAYGATE_TIER_TWO`. Thứ tự ưu tiên:

1. `paygateTier` trong payload: `pro` / `ultra` / `PAYGATE_TIER_ONE` / `PAYGATE_TIER_TWO` (`auto` hoặc bỏ trống = tự đọc).
2. `GET /v1/credits` của Google (field `tier`) — đọc lại ở **mọi** request, không cache; gọi song song với
   mint reCAPTCHA nên không thêm độ trễ.
3. Đọc thất bại → `PAYGATE_TIER_TWO` như cũ.

Áp dụng cho `/images/generate`, `/images/upscale`, `/videos/generate`, `/videos/upscale`; response có `paygateTier`.
Enum (bundle UI Flow 2026-10-09): `1 = PAYGATE_TIER_ONE` (Pro), `2 = PAYGATE_TIER_TWO` (Ultra).
UI Flow bản batchexecute không gửi trường này — server tự lấy tier của tài khoản.

### Upscale

```bash
# anh: tra base64 JPEG
curl -X POST .../images/upscale -d '{..., "mediaId":"...",
                                     "targetResolution":"UPSAMPLE_IMAGE_RESOLUTION_4K"}'

# video: tra operation moi, poll bang /videos/status
curl -X POST .../videos/upscale -d '{..., "videoMediaId":"...",
                                     "videoModelKey":"veo_3_1_upsampler_1080p"}'
```

---

## 6. Mã lỗi validate (HTTP 400, trả trước khi gọi Google)

| `error` | Khi nào |
|---|---|
| `UNKNOWN_IMAGE_MODEL` | `imageModel` không có trong registry |
| ~~`UNKNOWN_VIDEO_MODEL`~~ | Bỏ ở `/videos/generate` từ 2026-10-07: key ngoài registry được gửi thẳng cho Google, mode suy từ input (như Omni) hoặc ép bằng `mode`; response có `"registeredModel": false`, `estimatedCredits: null`. `/videos/upscale` vẫn chỉ nhận key upsample trong registry |
| `MISSING_START_IMAGE` | model i2v nhưng thiếu `startImage*` (Base64/Url/MediaId) |
| `MISSING_FRAMES` | model fl nhưng thiếu start hoặc end |
| `MISSING_REFERENCE_IMAGES` | model r2v nhưng thiếu cả `referenceImages[]` lẫn `referenceMediaIds[]` |
| `INVALID_PAYGATE_TIER` | `paygateTier` không phải `auto`/`pro`/`ultra`/`PAYGATE_TIER_*` |
| `MISSING_SOURCE_VIDEO` | mode edit nhưng thiếu video nguồn |
| `WRONG_ENDPOINT` | dùng model upsample ở `/videos/generate` |
| `MISSING_MEDIA_IDS` | `/videos/status` không có mediaIds |
| `INVALID_PROMPT` | prompt rỗng |
| `RECAPTCHA_MINT_FAILED` (503) | không có Chrome/CDP hoặc chưa đăng nhập Flow |

---

## 7. Yêu cầu vận hành

V3 cần **một Chrome/Edge đang chạy với `--remote-debugging-port` và đã đăng nhập Flow**, đúng
như kiến trúc hiện tại. Port CDP lấy từ `FC_BASE_CDP_PORT`.

### Browser mint có bắt buộc đăng nhập không? — Có

Đã test bằng profile trắng (chưa đăng nhập):

```
[CÓ GIAO DIỆN] profile trống  -> flow.google.com chuyển về /about -> không có reCAPTCHA -> KHÔNG mint được
[HEADLESS]     profile trống  -> y hệt
```

`flow.google.com` chỉ nạp reCAPTCHA khi đã đăng nhập; chưa đăng nhập nó đá về trang giới thiệu
`/about`.

### Nhưng KHÔNG cần đăng nhập đúng tài khoản — mint chéo account chạy được

Đã kiểm chứng: browser mint đăng nhập `dinhvanvu.sd35`, còn request gọi API bằng
`access_token` + `projectId` của `dinhvanvu.sd36` → **200 OK**, tạo ảnh/video bình thường.

Nghĩa là token reCAPTCHA **không ràng buộc theo tài khoản Google**. Nó chỉ cần:
- đúng origin `flow.google.com`
- *một* phiên đã đăng nhập bất kỳ (để trang chịu nạp reCAPTCHA)
- action `IMAGE_GENERATION` / `VIDEO_GENERATION` và mint bằng bản gốc

Hệ quả vận hành: **một browser đã đăng nhập có thể mint token phục vụ nhiều tài khoản khác nhau**
— không cần mỗi account một profile browser riêng chỉ để mint.

Headless chưa kết luận được: lần test headless thất bại vì cùng lý do chưa đăng nhập, chứ không
phải vì headless. Muốn biết chắc thì chạy headless trên một profile **đã** đăng nhập.

Lần mint đầu tiên mỗi phiên browser sẽ reload tab Flow một lần (~3-5s) để cài hook; sau đó
mint chỉ mất ~0.3s. `GET /api/flow/v3/captcha/status` để kiểm tra.

Theo `start-all.bat`, instance :8900 dùng `edge-profile-02` + `FC_BASE_CDP_PORT=19384`.

---

## 8. Kết quả test (2026-09-23, 22/22 pass)

| Nhóm | Case | Kết quả |
|---|---|---|
| Meta | models (3 ảnh / 29 video), captcha.status, captcha.token, credits | PASS |
| Ảnh | GEM_PIX_2 26.7s · NARWHAL 27.6s · HARBOR_SEAL 10.3s · portrait 10.9s | PASS |
| Upscale ảnh | 2K 13.9s (3.1 MB) · 4K 21.0s (8.4 MB) | PASS |
| Validate | 8 case lỗi đều trả đúng mã 400 | PASS |
| Video | t2v `abra_t2v_4s` → SUCCESSFUL, tải về 2.2 MB | PASS |
| Upscale video | 1080p submit OK | PASS |
| Tier | `veo_3_1_t2v_lite_low_priority` → 403 ACCESS_DENIED (đúng kỳ vọng) | PASS |

Ảnh/video kết quả nằm ở `v3_test_output/`.

### Omni (`abra_*`) dùng CHUNG một key cho mọi chế độ

Danh sách key chỉ có `abra_t2v_4s/6s/8s/10s` + `abra_edit`, nhưng UI cho thấy Omni 1.1 Flash
hỗ trợ cả Image→Video, First+Last và Reference→Video. Đã kiểm chứng: cùng key `abra_t2v_4s`
gửi tới endpoint khác nhau đều chạy.

V3 **tự suy mode từ input** khi dùng key `abra_*`:

| Input client gửi | Mode V3 chọn |
|---|---|
| chỉ `promptText` | t2v |
| + `startImage*` (Base64/Url/MediaId) | i2v |
| + `startImage*` và `endImage*` | fl |
| + `referenceImages[]` / `referenceMediaIds[]` | r2v |
| + `videoMediaId` / `videoUrl` / `referenceVideos[]` | edit |

Có thể ép bằng tham số `mode` (`t2v`/`i2v`/`fl`/`r2v`/`edit`) nếu muốn.

**Đây là đường rẻ nhất cho i2v/fl/r2v: 7 credits thay vì 100.**

### Quyền model khác nhau theo từng tài khoản VÀ từng mode

Trên tài khoản test (`PAYGATE_TIER_TWO`, 14k credits):

| Mode | Model chạy được | Model bị chặn / không tồn tại |
|---|---|---|
| t2v | `abra_t2v_*` (7-15cr), `veo_3_1_t2v_lite` (10cr), `veo_3_1_t2v_fast_ultra` (20cr), `veo_3_1_t2v` (100cr) | `*_low_priority` (403) |
| i2v | `abra_t2v_*`, `veo_3_1_i2v_s_fast_ultra`, `veo_3_1_i2v_s` | `veo_3_1_i2v_s_lite` (404) |
| fl | `abra_t2v_*`, `veo_3_1_i2v_s_fast_ultra_fl`, `veo_3_1_i2v_s_fl` | `..._lite_fl` (404) |
| r2v | `abra_t2v_*`, `veo_3_1_r2v_lite` (10cr), `veo_3_1_r2v_fast_landscape_ultra` | `veo_3_1_r2v_lite_landscape` (404) |

Lưu ý: cùng một họ model có thể dùng được ở mode này nhưng không ở mode khác —
`veo_3_1_t2v_lite` chạy (200) trong khi `veo_3_1_i2v_s_lite` trả 404.

### ⚠️ Veo 3.1 Fast — tên key trong danh mục công khai là SAI, phải có `_ultra`

Đây là cái bẫy lớn nhất. Tên trong danh mục trả 403, tên thật có thêm hậu tố `_ultra`:

| Mode | Tên trong danh mục → 403 | Tên THẬT → 200 OK |
|---|---|---|
| t2v 16:9 | `veo_3_1_t2v_fast` | `veo_3_1_t2v_fast_ultra` |
| t2v 9:16 | `veo_3_1_t2v_fast_portrait` | `veo_3_1_t2v_fast_portrait_ultra` |
| i2v 16:9 | `veo_3_1_i2v_s_fast` | `veo_3_1_i2v_s_fast_ultra` |
| i2v 9:16 | `veo_3_1_i2v_s_fast_portrait` | `veo_3_1_i2v_s_fast_portrait_ultra` |
| fl 16:9 | `veo_3_1_i2v_s_fast_fl` | `veo_3_1_i2v_s_fast_ultra_fl` |
| fl 9:16 | `veo_3_1_i2v_s_fast_portrait_fl` | `veo_3_1_i2v_s_fast_portrait_ultra_fl` |
| r2v 16:9 | `veo_3_1_r2v_fast_landscape` | `veo_3_1_r2v_fast_landscape_ultra` |
| r2v 9:16 | `veo_3_1_r2v_fast_portrait` | `veo_3_1_r2v_fast_portrait_ultra` |

Chú ý vị trí hậu tố ở biến thể FL: **`..._fast_ultra_fl`**, không phải `..._fast_fl_ultra`.
Tức `_fl` luôn nằm cuối cùng, `_ultra` chèn vào trước nó.

Ngoài ra `veo_3_1_r2v_lite` (không phải `veo_3_1_r2v_lite_landscape`) cũng chạy được —
đây là đường r2v giá 10 credits.

Key đã thử nhưng **không tồn tại**: `veo_3_1_i2v_fast_landscape_ultra`, `veo_3_1_r2v_fast_4s`,
`veo_3_1_r2v_fast` (đều 404).

**Cập nhật 2026-10-09 — hậu tố `_ultra` phụ thuộc hạng tài khoản, V3 KHÔNG tự đổi key nữa.**
Bảng trên đo trên tài khoản Ultra (`PAYGATE_TIER_TWO`). Tài khoản Pro (`PAYGATE_TIER_ONE`, sd6) thì ngược
lại: `veo_3_1_r2v_fast_portrait` (không `_ultra`) → 200 OK, bản `_ultra` bị từ chối. Trước đây V3 có bảng
`MODEL_ALIASES` tự thêm `_ultra` nên làm hỏng request của tài khoản Pro → đã bỏ. `/videos/generate` gửi
**nguyên** `videoModelKey` client gửi lên; client tự chọn key đúng hạng tài khoản. Cả hai bộ key (có và không
`_ultra`) đều có trong registry. Response không còn `requestedModel` / `aliasApplied`.

Tài khoản Pro: Veo 3.1 Lite First + Last dùng `veo_3_1_interpolation_lite` (test 2026-10-09: SUCCESSFUL, 10 credits);
`veo_3_1_i2v_s_lite` / `veo_3_1_i2v_s_lite_fl` trả 404 trên cả Pro lẫn Ultra.

### Omni 1.1 Flash (`abra_*`) — chạy được TOÀN BỘ, mọi key, mọi mode

| Key | Credits | t2v | i2v | fl | r2v | edit |
|---|---|---|---|---|---|---|
| `abra_t2v_4s` | 7 | ✅ | ✅ | ✅ | ✅ | ✅ |
| `abra_t2v_6s` | 10 | ✅ | — | ✅ | — | — |
| `abra_t2v_8s` | 12 | ✅ | — | — | ✅ | — |
| `abra_t2v_10s` | 15 | ✅ | ✅ | — | — | — |
| `abra_edit` | **20** | — | — | — | — | ✅ |

Các ô `—` không phải không chạy được, chỉ là chưa test riêng — cơ chế multiMode đã được
xác nhận trên cả 4 key thời lượng (4s/6s/8s/10s), không riêng 4s.

> `abra_edit` trước đây chưa rõ giá. Suy từ chênh lệch credits trong lần test đầy đủ
> (101 credits cho 8 video, trong đó 7 video Omni t2v/i2v/fl/r2v đã chiếm 81) → **20 credits**.

### Veo 3.1 Lite [Lower Priority] (0 credits) — KHÔNG dùng được

Đã test đủ 4 key trên cả hai tài khoản, đều bị từ chối:

| Key | sd35 | sd36 |
|---|---|---|
| `veo_3_1_t2v_lite_low_priority` | 403 | 403 |
| `veo_3_1_i2v_s_lite_low_priority` | — | 404 |
| `veo_3_1_i2v_s_lite_low_priority_fl` | — | 404 |
| `veo_3_1_r2v_lite_low_priority_landscape` | — | 404 |

UI ghi chú nhóm này là **"0 credits · Ultra $199 · hàng đợi chậm hơn"**, tức yêu cầu gói Ultra.
Cả hai tài khoản test đều là `PAYGATE_TIER_TWO` / `sku: G1_TIER2` /
`serviceTier: SERVICE_TIER_ADVANCED` — chưa đủ hạng.

Muốn video miễn phí/rẻ trên hạng hiện tại thì dùng `abra_t2v_4s` (7 credits, chạy mọi mode).

Khi gặp 403/404 ở `/videos/generate`, V3 trả lỗi rõ ràng kèm danh sách model thay thế:

```json
{
  "error": "MODEL_NOT_AVAILABLE",
  "message": "Tai khoan khong dung duoc model 'veo_3_1_i2v_s_lite' (Google tra 404).",
  "mode": "i2v",
  "alternatives": ["veo_3_1_i2v_s_fast", "veo_3_1_i2v_s", "veo_3_1_i2v_s_portrait", ...]
}
```

> **404 ở đây KHÔNG phải lỗi ảnh đầu vào.** Ảnh upload lên vẫn 200 OK và mediaId hợp lệ —
> 404 nói về quyền dùng model. Đã mất khá nhiều thời gian đi nhầm hướng payload upload
> trước khi xác định được điều này.

### Test video đầy đủ (tài khoản sd36, 14k credits)

| Chế độ | Kết quả |
|---|---|
| t2v (`abra_t2v_4s`) | PASS — SUCCESSFUL, 4s |
| edit / V2V (`abra_edit`) | PASS — SCHEDULED |
| upsample 1080p | PASS — trả `<mediaId>_upsampled` |
| `/videos/status` | PASS — poll tới SUCCESSFUL |
| V2 `/videos/generate` t2v | PASS |
| **i2v** | PASS — `abra_t2v_*`, `veo_3_1_i2v_s_fast_ultra`, `veo_3_1_i2v_s` |
| **fl** | PASS — `abra_t2v_*`, `veo_3_1_i2v_s_fast_ultra_fl`, `veo_3_1_i2v_s_fl` |
| **r2v** | PASS — `abra_t2v_*`, `veo_3_1_r2v_lite`, `veo_3_1_r2v_fast_landscape_ultra` |

Tất cả 6 chế độ video đều chạy được. Lưu ý chọn model theo bảng quyền ở trên.

### Verify alias đầu-cuối (4/4 PASS)

Gửi **tên cũ** qua V3, để alias tự sửa, rồi poll tới khi xong:

| Client gửi | V3 gọi Google bằng | Kết quả |
|---|---|---|
| `veo_3_1_i2v_s_fast` | `veo_3_1_i2v_s_fast_ultra` | SUCCESSFUL · 8s |
| `veo_3_1_i2v_s_fast_fl` | `veo_3_1_i2v_s_fast_ultra_fl` | SUCCESSFUL · 8s |
| `veo_3_1_r2v_fast_landscape` | `veo_3_1_r2v_fast_landscape_ultra` | SUCCESSFUL · 8s |
| `veo_3_1_r2v_lite_landscape` | `veo_3_1_r2v_lite` | SUCCESSFUL · 8s |

### Giá credits thực tế thấp hơn danh mục

Số credits quan sát được không khớp bảng giá công khai:

| Lần đo | Số video | Credits dùng | Trung bình |
|---|---|---|---|
| 2× Veo Fast t2v | 2 | 20 | 10/video (danh mục ghi 20) |
| 4× Veo Fast/Lite (i2v+fl+r2v) | 4 | 35 | ~8.75/video |
| 8× Omni các mode | 8 | 101 | ~12.6/video |

Chưa rõ vì sao — có thể trừ theo thời lượng thực tế, hoặc trừ dần khi job hoàn tất.
**Đừng dựa vào con số trong danh mục để tính chi phí**; đọc `credits` trước/sau qua
`POST /api/flow/v3/credits` nếu cần số chính xác.

### Ghi chú upload ảnh cho video

V3 upload ảnh video (start/end frame, reference) bằng **chung payload đầy đủ của V1**
(`_upload_reference_image`):

```json
{
  "clientContext": { "projectId": "...", "tool": "PINHOLE", "sessionId": ";<ms>" },
  "fileName": "upload_xxxx.jpg", "imageBytes": "...", "mimeType": "image/jpeg",
  "isHidden": false, "isUserUploaded": true
}
```

Test 2026-09-29 (gọi thẳng `flow/uploadImage`):

| Payload | Kết quả |
|---|---|
| Tối giản `{clientContext, imageBytes}` (bản V3 cũ) | **400 INVALID_ARGUMENT** |
| Tối giản + `mimeType` | 200 |
| Tối giản + `fileName` / `isUserUploaded` (không `mimeType`) | 400 |
| Đầy đủ như V1 | 200 — I2V `abra_t2v_4s` SUCCESSFUL, frame đầu khớp ảnh |

→ `mimeType` là trường bắt buộc. Nhận định cũ "payload đầy đủ khiến endpoint video trả 404"
là **sai**: 404 ở `/videos/generate` là do quyền model (xem trên), không do payload upload.

`startImageBase64` / `endImageBase64` / `referenceImages[].base64` nhận cả base64 thuần lẫn
data URI (`data:image/jpeg;base64,...`) — V3 tự bỏ tiền tố. V1 thì **không**, phải gửi base64 thuần.

### Chưa kiểm chứng

- `GET /media/{mediaId}` trả 400 — format id chưa xác định. Dùng `/media/signed-url` thay thế.
- Headless mint (test trước đó hỏng vì lý do chưa đăng nhập, không phải vì headless).
