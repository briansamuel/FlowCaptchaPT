# Flow API — Tham chiếu V2 & V3 (request / response)

> Nguồn: [backend/app/api/flow.py](../backend/app/api/flow.py) (V1/V2) ·
> [backend/app/api/flow_v3.py](../backend/app/api/flow_v3.py) (V3) · app version `1.3.1`
> Base URL: `http://<server>:<port>` — ví dụ `http://127.0.0.1:8900`

---

## 0. Bản đồ hai bộ API

| | **V2** | **V3** |
|---|---|---|
| Prefix | `/api/flow/...` | `/api/flow/v3/...` |
| Router | `flow.py` | `flow_v3.py` |
| Mint reCAPTCHA | `_mint_recaptcha()` — thử PristineMinter, fallback captcha service cũ | `pristine.py` bắt buộc, lỗi thì 503 |
| Chọn mode video | Suy từ **input** (có `startImage` → i2v, có `referenceVideos` → edit…) | Suy từ **`videoModelKey`** trong registry, ép được bằng `mode` |
| Validate trước khi gọi Google | Ít (prompt, số video) | Đầy đủ — sai input trả 400 ngay, không tốn credit |
| Alias tên model sai | Không | Có (`MODEL_ALIASES`) |
| Poll status | body `operations[]` | body `mediaIds[]`, tự dò đúng project |
| Response | gọn | thêm `requestId`, `projectId`, `mode`, `endpoint`, `estimatedCredits`, `elapsedMs` |

> ### Bẫy đặt tên
> `POST /api/flow/images/generate-v3` **KHÔNG phải** API V3. Nó nằm trong router V2, chỉ là
> biến thể thứ ba của endpoint tạo ảnh V2. API V3 thật luôn có `/v3/` **ngay sau** `/api/flow`:
> `POST /api/flow/v3/images/generate`.

---

## 1. Xác thực (chung cho cả V2 và V3)

Mọi endpoint nhận credential **trong body JSON**, không dùng header:

```json
{
  "accessToken": "ya29....",
  "cookies": "SID=...; __Secure-1PSID=...; ...",
  "projectId": "b86eccdc-d34e-43ee-9baa-18064dcd93d0"
}
```

| Field | Bắt buộc | Ghi chú |
|---|---|---|
| `accessToken` | Có (trừ khi đã đăng ký session) | Lấy từ `GET https://labs.google/fx/api/auth/session` |
| `projectId` | Có | UUID project Flow. Đặt `"auto"` để xoay vòng session đã đăng ký |
| `cookies` | Không | Gửi kèm thì server tự lưu session → tự refresh token khi 401, và lấy được `fifeUrl` |

**Quy tắc chọn session** (`_pick_session`):

1. `projectId` cụ thể + đã có trong store → dùng token đã lưu (bỏ qua `accessToken` client gửi nếu store có token).
2. `projectId` cụ thể + có `accessToken` → dùng nguyên cặp đó.
3. `projectId = "auto"` / rỗng → round-robin qua các session đã đăng ký.
4. Không có gì → `401 CREDENTIALS_MISSING`.

**Ngoại lệ:**
- `POST /api/flow/v3/credits` gọi Google bằng `Authorization: Bearer`. Dạng `?key=<token>` trả 401 `API keys are not supported by this API`.
- `POST /api/flow/v3/media/signed-url` xác thực bằng **cookie** của tab Flow, không phải Bearer.

---

## 2. Session management (dùng chung, prefix `/api/flow`)

| Method | Path | Body / Param | Response |
|---|---|---|---|
| POST | `/api/flow/sessions/register` | `{projectId, accessToken, cookies}` | `{"success": true, "projectId": "..."}` |
| GET | `/api/flow/sessions/list` | — | `{"sessions": [{"projectId", "hasToken", "hasCookies"}]}` |
| GET | `/api/flow/sessions/stats` | — | `{"sessions": [{"projectId","hasToken","hasCookies","lastUsed","useCount"}], "total": 3}` |
| GET | `/api/flow/sessions/next` | — | `{"projectId": "..."}` · 404 nếu chưa có session |
| POST | `/api/flow/sessions/refresh/{projectId}` | — | `{"success": true, "accessToken": "ya29..."}` · 400 nếu thiếu cookies |
| DELETE | `/api/flow/sessions/{projectId}` | — | `{"success": true}` |

Đăng ký session trước rồi gọi mọi endpoint với `projectId: "auto"` là cách chạy nhiều tài khoản.

```
GET /api/health
→ {"status":"ok","version":"1.3.1","uptime":"2h15m30s","uptime_seconds":8130}
```

---

# PHẦN A — API V2 (`/api/flow`)

## A1. `POST /api/flow/images/generate` — Tạo ảnh (V1 payload)

### Request

| Field | Kiểu | Mặc định | Ghi chú |
|---|---|---|---|
| `accessToken` | string | `""` | |
| `projectId` | string | `"auto"` | |
| `cookies` | string | `""` | Gửi kèm + `projectId` cụ thể → tự đăng ký session |
| `promptText` | string | **bắt buộc** | |
| `aspectRatio` | string | `IMAGE_ASPECT_RATIO_SQUARE` | `_SQUARE` / `_LANDSCAPE` / `_PORTRAIT` |
| `imageModel` | string | `GEM_PIX_2` | `GEM_PIX_2` / `NARWHAL` / `HARBOR_SEAL` |
| `seed` | int? | random theo ms | |
| `referenceImages` | array? | — | `[{base64, mimeType, fileName}]` → chuyển sang I2I |
| `referenceImageBase64` | string? | — | Dạng 1 ảnh, tương thích ngược |
| `referenceImageMimeType` | string | `image/jpeg` | |
| `referenceImageFileName` | string? | — | |

```json
POST /api/flow/images/generate
{
  "accessToken": "ya29.xxx",
  "projectId": "b86eccdc-d34e-43ee-9baa-18064dcd93d0",
  "promptText": "A cute cat wearing a tiny hat",
  "aspectRatio": "IMAGE_ASPECT_RATIO_SQUARE",
  "imageModel": "GEM_PIX_2"
}
```

### Response `200`

```json
{
  "success": true,
  "batchId": "5fdd6a9a-219d-4841-890f-a9694943f3f9",
  "media": [
    {
      "mediaName": "projects/.../media/abc123",
      "mediaId": "abc123",
      "fifeUrl": "https://flow-content.google/image/abc123...",
      "seed": 482913,
      "prompt": "A cute cat wearing a tiny hat",
      "aspectRatio": "IMAGE_ASPECT_RATIO_SQUARE",
      "dimensions": {"width": 1024, "height": 1024}
    }
  ],
  "remainingCredits": 20040
}
```

Google endpoint: `projects/{projectId}/flowMedia:batchGenerateImages` · reCAPTCHA action `IMAGE_GENERATION`.

---

## A2. `POST /api/flow/images/generate-v2` — Tạo ảnh (payload web UI)

Request/response **giống hệt A1**. Khác biệt duy nhất nằm ở model mặc định.

> ### `imageModel` bị ghi đè
> Code: `image_model = req.imageModel if req.imageModel and req.imageModel != "GEM_PIX_2" else "NARWHAL"`
>
> Nghĩa là gửi `imageModel: "GEM_PIX_2"` vào endpoint này sẽ **âm thầm chạy NARWHAL**.
> Muốn dùng GEM_PIX_2 (Nano Banana Pro) thì gọi A1, A3 hoặc B5 (V3).

---

## A3. `POST /api/flow/images/generate-v3` — Tạo ảnh (cơ chế V3, vẫn trong router V2)

Request/response giống A1. Mặc định `NARWHAL`, có đầy đủ context + cookies.
Đây **không** phải API V3 — xem "Bẫy đặt tên" ở mục 0.

---

## A4. `POST /api/flow/images/upscale` — Upscale ảnh 2K/4K

### Request

| Field | Kiểu | Mặc định |
|---|---|---|
| `accessToken` | string | **bắt buộc** |
| `projectId` | string | **bắt buộc** |
| `mediaId` | string | **bắt buộc** — lấy từ `media[].mediaId` của bước tạo ảnh |
| `targetResolution` | string | `UPSAMPLE_IMAGE_RESOLUTION_4K` — hoặc `..._2K`. Truyền `RESOLUTION_4K` cũng được, server tự thêm tiền tố `UPSAMPLE_IMAGE_` |

### Response `200`

```json
{
  "success": true,
  "batchId": null,
  "media": [{
    "mediaName": null,
    "mediaId": "abc123",
    "fifeUrl": null,
    "encodedImage": "<base64 JPEG>",
    "targetResolution": "UPSAMPLE_IMAGE_RESOLUTION_4K",
    "seed": null, "prompt": null, "aspectRatio": null, "dimensions": null
  }],
  "remainingCredits": 19990,
  "encodedImage": "<base64 JPEG>"
}
```

Kết quả là **base64 JPEG**, không phải URL. Timeout 300s.

**Retry:** tối đa 3 lần, cách nhau 8s, chỉ retry khi 403 UNUSUAL_ACTIVITY hoặc 503 — mỗi lần mint captcha mới.
429 (`TOO_MUCH_TRAFFIC`) **không retry**, fail ngay để khỏi spam Google.

---

## A5. `POST /api/flow/videos/generate` — Tạo video (1 endpoint, 5 mode)

`POST /api/flow/videos/generate-v2` là **alias y hệt** của endpoint này.

### Mode được suy ra từ input

| Mode | Điều kiện | Google endpoint |
|---|---|---|
| **T2V** | không có ảnh/video nào | `video:batchAsyncGenerateVideoText` |
| **I2V** | `startImageBase64` hoặc `startImageUrl` | `...VideoStartImage` |
| **I2V-FL** | start + `endImageBase64` hoặc `endImageUrl` | `...VideoStartAndEndImage` |
| **R2V** | `referenceImages[]` | `...VideoReferenceImages` |
| **R2V + motion** | `referenceVideos[]` với model **không phải** `abra_edit` | `...VideoReferenceImages` (video vào `referenceVideo`) |
| **Edit** | `referenceVideos[]` với `videoModelKey: "abra_edit"` | `...VideoEditVideo` |

### Request

| Field | Kiểu | Mặc định | Ghi chú |
|---|---|---|---|
| `accessToken` / `projectId` / `cookies` | string | `""` / `"auto"` / `""` | |
| `promptText` | string | **bắt buộc**, không được rỗng | |
| `videoModelKey` | string | `veo_3_1_t2v_fast_4s` | Xem mục 4 |
| `aspectRatio` | string | `VIDEO_ASPECT_RATIO_LANDSCAPE` | hoặc `..._PORTRAIT` |
| `seed` | int? | random | |
| `startImageBase64` / `startImageUrl` | string? | — | I2V. Có `Url` thì server tự tải về |
| `startImageMimeType` | string | `image/jpeg` | |
| `startImageAspectRatio` | string | `IMAGE_ASPECT_RATIO_LANDSCAPE` | |
| `endImageBase64` / `endImageUrl` | string? | — | I2V-FL |
| `endImageMimeType` / `endImageAspectRatio` | string | như trên | |
| `referenceImages` | array? | — | mỗi phần tử: `{base64, url, mimeType, aspectRatio}` |
| `referenceVideos` | array? | — | mỗi phần tử: `{base64, url, mimeType}` — **tối đa 1** |
| `referenceAudio` | string? | — | mediaId audio |
| `startFrameIndex` | int | `0` | chỉ dùng khi có `referenceVideos` |
| `endFrameIndex` | int | `240` | 240 = 4s @ 60fps |

Ảnh/video đầu vào được server upload lên Google trước (song song), client không cần gọi upload riêng.

```json
POST /api/flow/videos/generate
{
  "accessToken": "ya29.xxx",
  "projectId": "b86eccdc-...",
  "promptText": "A golden sunset over the ocean, waves crashing",
  "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
  "videoModelKey": "veo_3_1_t2v_fast_4s"
}
```

### Response `200` (mọi mode)

```json
{
  "success": true,
  "batchId": "5fdd6a9a-219d-4841-890f-a9694943f3f9",
  "operations": [
    {
      "operationName": "d24dc391-fe47-4226-9f8f-1e5c6bddc11d",
      "mediaId": "d24dc391-fe47-4226-9f8f-1e5c6bddc11d",
      "workflowId": "5161971e-1277-4b81-b13d-9a09d1dee7dc",
      "sceneId": "",
      "status": "MEDIA_GENERATION_STATUS_SCHEDULED",
      "model": "veo_3_1_t2v_fast_4s",
      "seed": 482913,
      "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
      "length": "4s"
    }
  ],
  "remainingCredits": 20040
}
```

`operationName` == `mediaId` — dùng chính nó để poll ở A10.

### Payload gửi Google (tham khảo khi debug)

```json
{
  "clientContext": {"recaptchaContext": {"token": "...", "applicationType": "RECAPTCHA_APPLICATION_TYPE_WEB"},
                    "projectId": "...", "tool": "PINHOLE",
                    "sessionId": ";1758...", "userPaygateTier": "PAYGATE_TIER_TWO"},
  "mediaGenerationContext": {"batchId": "...", "audioFailurePreference": "BLOCK_SILENCED_VIDEOS"},
  "useV2ModelConfig": true,
  "requests": [{
    "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
    "metadata": {},
    "seed": 482913,
    "textInput": {"structuredPrompt": {"parts": [{"text": "..."}]}},
    "videoModelKey": "veo_3_1_t2v_fast_4s"
  }]
}
```

`useV2ModelConfig` **không** được gửi ở mode Edit.

---

## A6. `POST /api/flow/videos/generate-v1` — Payload legacy

Cùng request model như A5, nhưng dựng payload kiểu cũ (`textInput.prompt`, `:uploadUserImage`).
Giữ lại cho client cũ. **Client mới dùng A5.**

---

## A7. `POST /api/flow/videos/edit` — Edit video 1 request

Khác A5 ở chỗ nhận thẳng `videoUrl` hoặc `videoMediaId`, không cần base64 video.

| Field | Kiểu | Mặc định |
|---|---|---|
| `accessToken` / `projectId` | string | `""` / `"auto"` |
| `promptText` | string | **bắt buộc** |
| `videoModelKey` | string | `abra_edit` |
| `aspectRatio` | string | `VIDEO_ASPECT_RATIO_LANDSCAPE` |
| `videoMediaId` | string | `""` — id đã upload trước |
| `videoUrl` | string? | — server tự tải + upload |
| `videoMimeType` | string | `video/mp4` |
| `startFrameIndex` / `endFrameIndex` | int | `0` / `240` |
| `referenceImages` | array? | — (1–3 ảnh style) |
| `referenceAudio` | string? | — |
| `seed` | int? | random |

Cần **một trong hai**: `videoUrl` hoặc `videoMediaId`, thiếu cả hai → `400 MISSING_VIDEO`.

```json
POST /api/flow/videos/edit
{
  "accessToken": "ya29.xxx", "projectId": "b86eccdc-...",
  "promptText": "Add rain and dramatic lightning",
  "videoModelKey": "abra_edit",
  "videoUrl": "https://example.com/input.mp4",
  "startFrameIndex": 0, "endFrameIndex": 240
}
```

Response: **giống hệt A5** (`success`, `batchId`, `operations[]`, `remainingCredits`).

---

## A8. `POST /api/flow/videos/upload` — Upload video lấy mediaId

| Field | Kiểu | Mặc định |
|---|---|---|
| `accessToken` / `projectId` | string | `""` / `"auto"` |
| `videoBase64` | string | `""` |
| `url` | string? | — |
| `mimeType` | string | `video/mp4` |
| `fileName` | string? | — |

Thiếu cả `videoBase64` lẫn `url` → `400 MISSING_VIDEO_DATA`.

```json
{
  "success": true,
  "mediaServerId": "d24dc391-fe47-4226-9f8f-1e5c6bddc11d",
  "workflowServerId": "5161971e-...",
  "videoWidth": 1080,
  "videoHeight": 1920
}
```

Lấy `mediaServerId` đưa vào `videoMediaId` của A7.

---

## A9. `POST /api/flow/videos/upscale` — Upscale video 1080p/4K

| Field | Kiểu | Mặc định |
|---|---|---|
| `accessToken` / `projectId` | string | **bắt buộc** |
| `videoMediaId` | string | **bắt buộc** |
| `resolution` | string | `VIDEO_RESOLUTION_1080P` — hoặc `VIDEO_RESOLUTION_4K` |
| `aspectRatio` | string | `VIDEO_ASPECT_RATIO_LANDSCAPE` |
| `videoModelKey` | string | `veo_3_1_upsampler_1080p` — hoặc `veo_3_1_upsampler_4k` |
| `seed` | int? | random |

Response giống A5. `operationName` trả về có dạng `<mediaId>_upsampled`, poll bằng A10.

---

## A10. `POST /api/flow/videos/status` — Poll trạng thái

Dùng cho cả video generate, edit và upscale. **Không tốn credit, không cần reCAPTCHA.**

### Request

| Field | Kiểu | Mặc định |
|---|---|---|
| `accessToken` | string | **bắt buộc** |
| `projectId` | string | `""` — nên truyền, thiếu thì rơi vào nhánh fallback yếu hơn |
| `cookies` | string | `""` — tự lấy từ store nếu đã đăng ký session |
| `operations` | array | **bắt buộc** — `[{operationName, sceneId}]` |

```json
POST /api/flow/videos/status
{
  "accessToken": "ya29.xxx",
  "projectId": "b86eccdc-...",
  "operations": [{"operationName": "d24dc391-...", "sceneId": ""}]
}
```

### Cách server xử lý

1. Có `projectId` → gọi Google bằng format `{"media": [{"name": <operationName>, "projectId": ...}]}`.
2. Gặp `SUCCESSFUL` + có `cookies` → gọi `labs.google/.../media.getMediaUrlRedirect` để lấy `fifeUrl`.
3. Không có `projectId` hoặc bước 1 lỗi → fallback format `{"operations": [...]}` (schema cũ).

### Response — đang chạy

```json
{
  "success": true,
  "completed": false,
  "operations": [{
    "status": "MEDIA_GENERATION_STATUS_ACTIVE",
    "operationName": "d24dc391-...",
    "sceneId": "",
    "mediaGenerationId": ""
  }],
  "remainingCredits": 20040
}
```

### Response — xong

```json
{
  "success": true,
  "completed": true,
  "operations": [{
    "status": "MEDIA_GENERATION_STATUS_SUCCESSFUL",
    "operationName": "d24dc391-...",
    "sceneId": "",
    "mediaGenerationId": "",
    "video": {
      "fifeUrl": "https://flow-content.google/video/d24dc391-...&Signature=xxx",
      "servingBaseUri": null,
      "mediaId": "d24dc391-...",
      "seed": 482913,
      "prompt": "A golden sunset over the ocean",
      "model": "veo_3_1_t2v_fast_4s",
      "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT"
    }
  }],
  "remainingCredits": 20040
}
```

`fifeUrl` **chỉ có khi truyền `cookies`** (hoặc đã đăng ký session kèm cookies). Link có hạn dùng.

### Response — Google từ chối poll

```json
{
  "success": true, "completed": true,
  "operations": [{
    "status": "MEDIA_GENERATION_STATUS_FAILED",
    "operationName": "d24dc391-...",
    "error": {"code": 400, "message": "POLL_INVALID_ARGUMENT"},
    "failureReasons": ["Google rejected poll request. Operation may have expired or is invalid."]
  }],
  "remainingCredits": null
}
```

### Giá trị `status`

| Status | Ý nghĩa | `completed` |
|---|---|---|
| `MEDIA_GENERATION_STATUS_PENDING` | Đã nhận, chờ | false |
| `MEDIA_GENERATION_STATUS_SCHEDULED` | Đã xếp hàng | true (xem cảnh báo) |
| `MEDIA_GENERATION_STATUS_ACTIVE` | Đang render | false |
| `MEDIA_GENERATION_STATUS_SUCCESSFUL` | Xong | true |
| `MEDIA_GENERATION_STATUS_FAILED` | Thất bại | true |
| `MEDIA_GENERATION_STATUS_FILTERED` | Bị lọc nội dung | true |

> `completed` chỉ kiểm tra status **không thuộc** `{PENDING, ACTIVE}`. `SCHEDULED` rơi vào
> `completed: true`. Client nên tự kiểm tra `status == SUCCESSFUL` thay vì tin `completed`.

**Nhịp poll:** 10–20s/lần. T2V ~20–40s, I2V ~30–60s, R2V ~40–90s, Edit ~3–5 phút, Upscale ~2–4 phút.

---

# PHẦN B — API V3 (`/api/flow/v3`)

## B1. `GET /api/flow/v3/models` — Registry model

Không cần xác thực.

```json
{
  "success": true,
  "imageModels": [
    {"key": "HARBOR_SEAL", "label": "Nano Banana 2 Lite"},
    {"key": "BELUGA", "label": "Nano Banana 2"},
    {"key": "GEM_PIX_2", "label": "Nano Banana Pro"}
  ],
  "videoModels": [
    {"key": "abra_t2v_4s", "label": "Omni 1.1 Flash · Text-to-Video · 4s",
     "mode": "t2v", "credits": 7, "multiMode": true,
     "endpoint": "video:batchAsyncGenerateVideoText"}
  ],
  "modes": {
    "t2v": "Text-to-Video — chi can promptText",
    "i2v": "Image-to-Video — can startImage*",
    "fl": "First+Last frame — can startImage* va endImage*",
    "r2v": "Reference-to-Video — can referenceImages[]",
    "edit": "Edit video (V2V) — can videoMediaId hoac videoUrl",
    "upsample": "Upsample video — dung /videos/upscale"
  }
}
```

29 model video, 3 model ảnh. Đây là nguồn dữ liệu nên dùng để đổ dropdown trên UI.

---

## B2. `GET /api/flow/v3/captcha/status` — Minter đã sẵn sàng chưa

```json
{"success": true, "ready": true, "cdpPort": 19384, "elapsedMs": 312}
```

Lỗi: `{"success": false, "ready": false, "error": "...", "cdpPort": 19384, "elapsedMs": 4210}`

---

## B3. `POST /api/flow/v3/captcha/token?action=IMAGE_GENERATION` — Mint thử (debug)

`action` là **query param**, mặc định `IMAGE_GENERATION`. Giá trị còn lại: `VIDEO_GENERATION`.

```json
{"success": true, "action": "IMAGE_GENERATION",
 "tokenLength": 1104, "tokenHead": "03AFcWeA4x...", "elapsedMs": 287}
```

---

## B4. `POST /api/flow/v3/credits` — Số credit còn lại

Request: `{accessToken, cookies, projectId}` (đều optional nếu đã đăng ký session).

```json
{
  "success": true,
  "elapsedMs": 412,
  "credits": 14030,
  "tier": "PAYGATE_TIER_TWO",
  "sku": "G1_TIER2"
}
```

Các field ngoài `success`/`elapsedMs` được trả nguyên văn từ Google, có thể thay đổi.
Lỗi → HTTP nguyên trạng của Google kèm `{"error": "CREDITS_FAILED", "statusCode": ..., "body": "..."}`.

---

## B5. `POST /api/flow/v3/images/generate` — Tạo ảnh

### Request

| Field | Kiểu | Mặc định | Ghi chú |
|---|---|---|---|
| `accessToken` / `cookies` / `projectId` | string | `""` / `""` / `"auto"` | |
| `promptText` | string | **bắt buộc** | rỗng → `400 INVALID_PROMPT` |
| `imageModel` | string | `GEM_PIX_2` | ngoài registry → `400 UNKNOWN_IMAGE_MODEL`. **Không bị ghi đè** như A2 |
| `aspectRatio` | string | `IMAGE_ASPECT_RATIO_LANDSCAPE` | khác V2 (V2 mặc định `_SQUARE`) |
| `seed` | int? | random | ảnh thứ i dùng `seed + i` |
| `count` | int | `1` | số ảnh trong một batch |
| `referenceImages` | array? | — | `{base64, mimeType, fileName}` → mode `i2i` |

```bash
curl -X POST http://127.0.0.1:8900/api/flow/v3/images/generate \
  -H 'Content-Type: application/json' -d '{
    "accessToken": "ya29...", "cookies": "SID=...", "projectId": "b86eccdc-...",
    "promptText": "a lone fisherman boat on a misty river at dawn",
    "imageModel": "GEM_PIX_2",
    "aspectRatio": "IMAGE_ASPECT_RATIO_LANDSCAPE",
    "count": 2
  }'
```

### Response `200`

```json
{
  "success": true,
  "requestId": "0b1c2d3e-...",
  "projectId": "b86eccdc-...",
  "batchId": "5fdd6a9a-...",
  "model": "GEM_PIX_2",
  "mode": "t2i",
  "media": [{
    "mediaName": "projects/.../media/abc123",
    "mediaId": "abc123",
    "fifeUrl": "https://flow-content.google/image/...",
    "seed": 482913,
    "prompt": "a lone fisherman boat...",
    "aspectRatio": "IMAGE_ASPECT_RATIO_LANDSCAPE",
    "dimensions": {"width": 1376, "height": 768}
  }],
  "remainingCredits": 14025,
  "elapsedMs": 26700
}
```

`mode` = `"i2i"` khi có `referenceImages`, ngược lại `"t2i"`.

---

## B6. `POST /api/flow/v3/images/upscale` — Upscale ảnh

| Field | Kiểu | Mặc định |
|---|---|---|
| `accessToken` / `cookies` / `projectId` | string | `""` / `""` / `"auto"` |
| `mediaId` | string | **bắt buộc** |
| `targetResolution` | string | `UPSAMPLE_IMAGE_RESOLUTION_4K` — hoặc `..._2K` |

Server tự tìm đúng project đã tạo ra `mediaId` (nhớ trong bảng media → project).

### Response `200`

```json
{
  "success": true,
  "projectId": "b86eccdc-...",
  "mediaId": "abc123",
  "targetResolution": "UPSAMPLE_IMAGE_RESOLUTION_4K",
  "hasImage": true,
  "imageBase64Length": 8912344,
  "encodedImage": "<base64 JPEG>",
  "remainingCredits": 14025,
  "elapsedMs": 21000
}
```

Đo thực tế: 2K ~13.9s (3.1 MB) · 4K ~21.0s (8.4 MB).

---

## B7. `POST /api/flow/v3/videos/generate` — Tạo video

Mode được suy ra từ `videoModelKey`; với model `abra_*` (`multiMode`) thì suy tiếp từ input.
Ép bằng `mode` nếu muốn.

### Request

| Field | Kiểu | Mặc định | Ghi chú |
|---|---|---|---|
| `accessToken` / `cookies` / `projectId` | string | `""` / `""` / `"auto"` | |
| `promptText` | string | **bắt buộc** (trừ mode `edit`) | |
| `videoModelKey` | string | `veo_3_1_t2v_fast` | tự alias sang `..._ultra` |
| `mode` | string? | tự suy | `t2v` / `i2v` / `fl` / `r2v` / `edit` |
| `aspectRatio` | string? | tự suy từ model | model `*_portrait` → `VIDEO_ASPECT_RATIO_PORTRAIT` |
| `seed` | int? | random | |
| `startImageBase64` / `startImageUrl` | string? | — | i2v, fl |
| `startImageMimeType` | string | `image/jpeg` | |
| `startImageAspectRatio` | string | `IMAGE_ASPECT_RATIO_LANDSCAPE` | |
| `endImageBase64` / `endImageUrl` | string? | — | fl |
| `endImageMimeType` / `endImageAspectRatio` | string | như trên | |
| `referenceImages` | array? | — | r2v / edit — `{base64, url, mimeType, aspectRatio}` |
| `referenceVideos` | array? | — | edit — `{base64, url, mimeType}` |
| `referenceAudio` | string? | — | mediaId audio |
| `videoMediaId` | string | `""` | edit — id video đã upload |
| `videoUrl` | string? | — | edit — server tự tải + upload |
| `startFrameIndex` / `endFrameIndex` | int | `0` / `240` | edit |

### Suy mode cho model `abra_*` (multiMode)

| Input | Mode |
|---|---|
| chỉ `promptText` | `t2v` |
| + `startImage*` | `i2v` |
| + `startImage*` và `endImage*` | `fl` |
| + `referenceImages[]` | `r2v` |
| + `videoMediaId` / `videoUrl` / `referenceVideos[]` | `edit` |

Đây là đường rẻ nhất cho i2v/fl/r2v: `abra_t2v_4s` = 7 credits thay vì 100.

```bash
curl -X POST http://127.0.0.1:8900/api/flow/v3/videos/generate \
  -H 'Content-Type: application/json' -d '{
    "accessToken": "ya29...", "projectId": "b86eccdc-...",
    "promptText": "drone over pine forest at sunrise",
    "videoModelKey": "abra_t2v_4s"
  }'
```

### Response `200`

```json
{
  "success": true,
  "requestId": "0b1c2d3e-...",
  "projectId": "b86eccdc-...",
  "batchId": "5fdd6a9a-...",
  "model": "veo_3_1_t2v_fast_ultra",
  "requestedModel": "veo_3_1_t2v_fast",
  "aliasApplied": true,
  "mode": "t2v",
  "aspectRatio": "VIDEO_ASPECT_RATIO_LANDSCAPE",
  "endpoint": "video:batchAsyncGenerateVideoText",
  "estimatedCredits": 20,
  "operations": [{
    "operationName": "53329930-...",
    "mediaId": "53329930-...",
    "workflowId": "5161971e-...",
    "sceneId": "",
    "status": "MEDIA_GENERATION_STATUS_SCHEDULED",
    "model": "veo_3_1_t2v_fast_ultra",
    "seed": 482913,
    "aspectRatio": "VIDEO_ASPECT_RATIO_LANDSCAPE",
    "length": "8s"
  }],
  "remainingCredits": 14005,
  "elapsedMs": 4200
}
```

**Lưu `projectId` trong response** — cần cho bước poll nếu dùng `projectId: "auto"`.

### Response lỗi khi tài khoản không có quyền model (403 / 404)

```json
{
  "detail": {
    "success": false,
    "error": "MODEL_NOT_AVAILABLE",
    "message": "Tai khoan khong dung duoc model 'veo_3_1_i2v_s_lite' (Google tra 404).",
    "hint": "Quyen model khac nhau theo tung tai khoan VA tung mode.",
    "mode": "i2v",
    "requestedModel": "veo_3_1_i2v_s_lite",
    "alternatives": ["veo_3_1_i2v_s_fast_ultra", "veo_3_1_i2v_s", "veo_3_1_i2v_s_portrait"],
    "googleError": {"...": "..."}
  }
}
```

404 ở đây nói về **quyền dùng model**, không phải lỗi ảnh đầu vào.

> **Bẫy:** gọi `/videos/generate` liên tiếp quá nhanh cũng dính chặn chống lạm dụng, và nó
> hiện ra dưới dạng **403 → `MODEL_NOT_AVAILABLE`** y hệt lỗi thiếu quyền. Nếu model vừa chạy
> được mà đột nhiên 403, hãy giãn nhịp gọi trước khi kết luận tài khoản mất quyền.

---

## B8. `POST /api/flow/v3/videos/upscale` — Upsample video

| Field | Kiểu | Mặc định |
|---|---|---|
| `accessToken` / `cookies` / `projectId` | string | `""` / `""` / `"auto"` |
| `videoMediaId` | string | **bắt buộc** |
| `videoModelKey` | string | `veo_3_1_upsampler_1080p` — hoặc `veo_3_1_upsampler_4k` |
| `aspectRatio` | string | `VIDEO_ASPECT_RATIO_LANDSCAPE` |
| `seed` | int? | random |

`resolution` tự suy: key kết thúc `_4k` → `VIDEO_RESOLUTION_4K`, còn lại `VIDEO_RESOLUTION_1080P`.
Model không phải upsample → `400 NOT_UPSAMPLE_MODEL`.

```json
{
  "success": true,
  "projectId": "b86eccdc-...",
  "batchId": "5fdd6a9a-...",
  "model": "veo_3_1_upsampler_1080p",
  "resolution": "VIDEO_RESOLUTION_1080P",
  "estimatedCredits": 0,
  "operations": [{"operationName": "53329930-..._upsampled", "mediaId": "53329930-..._upsampled",
                  "status": "MEDIA_GENERATION_STATUS_SCHEDULED", "...": "..."}],
  "remainingCredits": 14005,
  "elapsedMs": 3100
}
```

---

## B9. `POST /api/flow/v3/videos/status` — Poll trạng thái

Không cần reCAPTCHA, không tốn credit.

### Request

| Field | Kiểu | Mặc định |
|---|---|---|
| `accessToken` / `cookies` / `projectId` | string | `""` / `""` / `"auto"` |
| `mediaIds` | string[]? | — |
| `operations` | array? | — `[{operationName, sceneId}]`, tương thích client V2 |

Cần ít nhất một trong hai, nếu không → `400 MISSING_MEDIA_IDS`.

```json
POST /api/flow/v3/videos/status
{"accessToken": "ya29.xxx", "projectId": "b86eccdc-...", "mediaIds": ["53329930-..."]}
```

Với `projectId: "auto"`, server thử lần lượt các session đã đăng ký cho tới khi tìm được
project **thật sự** chứa media — tránh báo FAILED giả do hỏi nhầm project.

### Response `200`

```json
{
  "success": true,
  "projectId": "b86eccdc-...",
  "media": [{
    "mediaId": "53329930-...",
    "projectId": "b86eccdc-...",
    "workflowId": "5161971e-...",
    "status": "MEDIA_GENERATION_STATUS_SUCCESSFUL",
    "done": true,
    "successful": true,
    "notFound": false,
    "fifeUrl": "https://flow-content.google/video/...&Signature=...",
    "servingBaseUri": null,
    "model": "abra_t2v_4s",
    "seed": 482913,
    "aspectRatio": "VIDEO_ASPECT_RATIO_LANDSCAPE",
    "dimensions": {"width": 1280, "height": 720, "length": "4s"}
  }],
  "allDone": true,
  "triedProjects": null,
  "raw": {"...": "toàn bộ response gốc của Google"},
  "elapsedMs": 800
}
```

| Field | Ý nghĩa |
|---|---|
| `done` | status thuộc `{SUCCESSFUL, FAILED, BLOCKED}` **và** không `notFound` |
| `successful` | `status == MEDIA_GENERATION_STATUS_SUCCESSFUL` |
| `notFound` | media không nằm trong project đã hỏi — **không phải thất bại**, cứ poll tiếp |
| `allDone` | mọi phần tử `media[]` đều `done` |
| `triedProjects` | chỉ có khi thử nhiều project: `[{"projectId": "...", "found": 1}]` |
| `raw` | response gốc Google, hữu ích khi debug — response khá nặng |

Khi `notFound`, status trả về là `MEDIA_GENERATION_STATUS_NOT_FOUND` kèm `hint` bảo truyền đúng
`projectId` lấy từ response của B7. Khi `FAILED`, có thêm field `error` là message của Google.

`fifeUrl` cần cookies — server lấy từ `cookies` trong request hoặc từ session đã đăng ký.

---

## B10. `POST /api/flow/v3/media/signed-url` — Link tải media

Xác thực bằng **cookie**, không dùng Bearer.

| Field | Kiểu | Mặc định |
|---|---|---|
| `cookies` | string | `""` — bỏ trống thì lấy cookie đầu tiên trong store |
| `mediaId` | string | **bắt buộc** |

```json
{
  "success": true,
  "mediaId": "53329930-...",
  "statusCode": 302,
  "signedUrl": "https://flow-content.google/video/...?Expires=...&Signature=...",
  "body": null,
  "elapsedMs": 640
}
```

Không có cookie nào → `400 MISSING_COOKIE`. Thất bại → `success: false`, `signedUrl: null`, `body` chứa 500 ký tự đầu của response.

---

## B11. `GET /api/flow/v3/media/{mediaId}` — Kiểm tra mediaId

Query param: `accessToken`, `projectId` (mặc định `"auto"`).

> Google hiện trả **400** cho endpoint này, format id chưa xác định được. Dùng B10 thay thế.

---

# PHẦN C — Model, lỗi, ví dụ

## 4. Registry model

### Ảnh (`imageModel`)

| Key | Tên |
|---|---|
| `HARBOR_SEAL` | Nano Banana 2 Lite |
| `BELUGA` | Nano Banana 2 (tên UI Flow gửi từ 2026-10-06, UI có lúc ghi 2.1) |
| `GEM_PIX_2` | Nano Banana Pro |

> `NARWHAL` (tên cũ của Nano Banana 2) không còn trong catalog của Flow: gửi `NARWHAL` thì V3 tự đổi sang `BELUGA`
> (`IMAGE_MODEL_ALIASES`), response có `"model": "BELUGA"` và `"aliasApplied": true`. GET /models chỉ liệt kê tên thật.

### Video (`videoModelKey`) — mode và credit theo registry V3

| Key | Mode | Credits | Ghi chú |
|---|---|---|---|
| `abra_t2v_4s` | t2v | 7 | multiMode — chạy được mọi mode |
| `abra_t2v_6s` | t2v | 10 | multiMode |
| `abra_t2v_8s` | t2v | 12 | multiMode |
| `abra_t2v_10s` | t2v | 15 | multiMode |
| `abra_edit` | edit | 20 | multiMode |
| `abra_i2v_{4,6,8,10}s_360p` | i2v | 4 / 5 / 6 / 7 | Omni 360p, chỉ ảnh đầu — chưa test qua REST |
| `omni_flash_i2v_{4,6,8,10}s_first_last_360p` | fl | 4 / 5 / 6 / 7 | Omni 360p, ảnh đầu + cuối — chưa test qua REST |
| `veo_3_1_t2v_lite` | t2v | 10 | |
| `veo_3_1_i2v_s_lite` | i2v | 10 | tài khoản tier 2 trả 404 |
| `veo_3_1_i2v_s_lite_fl` | fl | 10 | tier 2 trả 404 |
| `veo_3_1_r2v_lite_landscape` | r2v | 10 | alias → `veo_3_1_r2v_lite` |
| `veo_3_1_r2v_lite` | r2v | 10 | |
| `veo_3_1_*_low_priority*` | các mode | 0 | **cần gói Ultra** — tier 2 trả 403/404 |
| `veo_3_1_t2v_fast_ultra` | t2v | 20 | |
| `veo_3_1_t2v_fast_portrait_ultra` | t2v | 20 | 9:16 |
| `veo_3_1_i2v_s_fast_ultra` | i2v | 20 | |
| `veo_3_1_i2v_s_fast_portrait_ultra` | i2v | 20 | 9:16 |
| `veo_3_1_i2v_s_fast_ultra_fl` | fl | 20 | |
| `veo_3_1_i2v_s_fast_portrait_ultra_fl` | fl | 20 | 9:16 |
| `veo_3_1_r2v_fast_landscape_ultra` | r2v | 20 | |
| `veo_3_1_r2v_fast_portrait_ultra` | r2v | 20 | 9:16 |
| `veo_3_1_t2v` / `_portrait` | t2v | 100 | |
| `veo_3_1_i2v_s` / `_portrait` | i2v | 100 | |
| `veo_3_1_i2v_s_fl` / `_portrait_fl` | fl | 100 | |
| `veo_3_1_upsampler_1080p` | upsample | 0 | dùng ở `/videos/upscale` |
| `veo_3_1_upsampler_4k` | upsample | 50 | |

### Tên model Veo 3.1 Fast phải có hậu tố `_ultra`

Tên trong danh mục công khai trả 403. V3 tự sửa qua `MODEL_ALIASES`; **V2 thì không** — gọi V2
phải tự truyền tên đúng.

| Tên trong danh mục (403) | Tên thật (200) |
|---|---|
| `veo_3_1_t2v_fast` | `veo_3_1_t2v_fast_ultra` |
| `veo_3_1_t2v_fast_portrait` | `veo_3_1_t2v_fast_portrait_ultra` |
| `veo_3_1_i2v_s_fast` | `veo_3_1_i2v_s_fast_ultra` |
| `veo_3_1_i2v_s_fast_portrait` | `veo_3_1_i2v_s_fast_portrait_ultra` |
| `veo_3_1_i2v_s_fast_fl` | `veo_3_1_i2v_s_fast_ultra_fl` |
| `veo_3_1_i2v_s_fast_portrait_fl` | `veo_3_1_i2v_s_fast_portrait_ultra_fl` |
| `veo_3_1_r2v_fast_landscape` | `veo_3_1_r2v_fast_landscape_ultra` |
| `veo_3_1_r2v_fast_portrait` | `veo_3_1_r2v_fast_portrait_ultra` |
| `veo_3_1_r2v_lite_landscape` | `veo_3_1_r2v_lite` |

Ở biến thể FL, `_fl` luôn nằm cuối: `..._fast_ultra_fl`, không phải `..._fast_fl_ultra`.

### Aspect ratio

| Ảnh | Video |
|---|---|
| `IMAGE_ASPECT_RATIO_SQUARE` (1:1) | `VIDEO_ASPECT_RATIO_LANDSCAPE` (16:9) |
| `IMAGE_ASPECT_RATIO_LANDSCAPE` (16:9) | `VIDEO_ASPECT_RATIO_PORTRAIT` (9:16) |
| `IMAGE_ASPECT_RATIO_PORTRAIT` (9:16) | |

---

## 5. Mã lỗi

### Định dạng lỗi (cả V2 và V3)

FastAPI bọc trong `detail`:

```json
{
  "detail": {
    "success": false,
    "error": "PUBLIC_ERROR_QUOTA_EXCEEDED",
    "message": "Hết credit, vui lòng nạp thêm",
    "statusCode": 403
  }
}
```

### Lỗi validate của server

| `error` | HTTP | Version | Khi nào |
|---|---|---|---|
| `CREDENTIALS_MISSING` | 401 | V2 + V3 | Không có `accessToken` và cũng chưa đăng ký session |
| `INVALID_PROMPT` | 400 | V2 + V3 | `promptText` rỗng |
| `TOO_MANY_VIDEOS` | 400 | V2 | Gửi hơn 1 phần tử trong `referenceVideos` |
| `MISSING_VIDEO_DATA` | 400 | V2 | `/videos/upload` thiếu cả `videoBase64` lẫn `url` |
| `MISSING_IMAGE_DATA` | 400 | V2 | `referenceImages[]` thiếu cả `base64` lẫn `url` |
| `MISSING_VIDEO` | 400 | V2 | `/videos/edit` thiếu cả `videoUrl` lẫn `videoMediaId` |
| `INVALID_VIDEO_BASE64` | 400 | V2 + V3 | base64 video không decode được |
| `VIDEO_TOO_SMALL` | 400 | V2 | Video dưới 1000 bytes sau khi decode |
| `VIDEO_UPLOAD_NO_ID` | 500 | V2 + V3 | Upload video xong nhưng Google không trả mediaId |
| `UPLOAD_IMAGE_NO_ID` | 500 | V3 | Upload ảnh xong nhưng Google không trả mediaId |
| `UNKNOWN_IMAGE_MODEL` | 400 | V3 | `imageModel` ngoài registry |
| `UNKNOWN_VIDEO_MODEL` | 400 | V3 | chỉ còn ở `/videos/upscale`. Từ 2026-10-07 `/videos/generate` gửi thẳng key ngoài registry cho Google (`"registeredModel": false`) |
| `UNKNOWN_MODE` | 400 | V3 | `mode` không thuộc t2v/i2v/fl/r2v/edit/upsample |
| `WRONG_ENDPOINT` | 400 | V3 | Dùng model upsample ở `/videos/generate` |
| `NOT_UPSAMPLE_MODEL` | 400 | V3 | Dùng model thường ở `/videos/upscale` |
| `MISSING_START_IMAGE` | 400 | V3 | Model i2v nhưng thiếu `startImage*` |
| `MISSING_FRAMES` | 400 | V3 | Model fl nhưng thiếu start hoặc end |
| `MISSING_REFERENCE_IMAGES` | 400 | V3 | Model r2v nhưng thiếu `referenceImages[]` |
| `MISSING_SOURCE_VIDEO` | 400 | V3 | Mode edit nhưng thiếu video nguồn |
| `MISSING_MEDIA_IDS` | 400 | V3 | `/videos/status` không có `mediaIds` lẫn `operations` |
| `MISSING_COOKIE` | 400 | V3 | `/media/signed-url` không có cookie |
| `MODEL_NOT_AVAILABLE` | 403/404 | V3 | Tài khoản không có quyền dùng model (kèm `alternatives`) |
| `CREDITS_FAILED` | theo Google | V3 | `/credits` lỗi |
| `GET_MEDIA_FAILED` | theo Google | V3 | `GET /media/{id}` lỗi |
| `FLOW_NOT_LOGGED_IN` | 503 | V3 | Chrome CDP chưa đăng nhập Flow |
| `RECAPTCHA_MINT_FAILED` | 503 | V3 | Không có Chrome/CDP |

> `MODEL_NOT_SUPPORTED` từng có trong tài liệu cũ đã **bị bỏ**. Hiện gửi `referenceVideos` với
> model không phải `abra_edit` không còn lỗi — server chuyển sang mode R2V-motion.

### Lỗi Google (đi qua nguyên `reason`, kèm message tiếng Việt)

| `error` | HTTP | `message` |
|---|---|---|
| `PUBLIC_ERROR_UNUSUAL_ACTIVITY` | 403 | Hoạt động bất thường, đang thử lại... |
| `PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC` | 429 hoặc 403 | Quá nhiều request, vui lòng chờ 20s — **không retry**, server trả nguyên HTTP của Google |
| `PUBLIC_ERROR_QUOTA_EXCEEDED` | 403 | Hết credit, vui lòng nạp thêm |
| `PUBLIC_ERROR_RATE_LIMIT_EXCEEDED` | 403 | Vượt quá giới hạn tốc độ |
| `PUBLIC_ERROR_PROMINENT_PEOPLE` / `_UPLOAD` / `_FILTER_FAILED` | 400 | Nội dung chứa người nổi tiếng |
| `PUBLIC_ERROR_MINOR_UPLOAD` / `PUBLIC_ERROR_CHILD_SAFETY` | 400 | Vi phạm chính sách bảo vệ trẻ em |
| `PUBLIC_ERROR_SEXUAL` / `_NSFW_FILTER_TRIGGERED` / `SEXUALLY_EXPLICIT` | 400 | Vi phạm chính sách nội dung người lớn |
| `PUBLIC_ERROR_UNSAFE` / `_UNSAFE_GENERATION` / `_SAFETY_FILTER_TRIGGERED` | 400 | Nội dung không an toàn |
| `PUBLIC_ERROR_VIOLENCE` / `_DANGEROUS` / `_HATE_SPEECH` / `_DECEPTIVE` | 400 | Vi phạm chính sách nội dung |
| `PUBLIC_ERROR_IP_INPUT_IMAGE` / `_IMAGE_OUTPUT_IP_FILTER` | 400 | Vi phạm bản quyền (IP) |
| `PUBLIC_ERROR_AUDIO_FILTERED` | 400 | Audio bị lọc |
| `PUBLIC_ERROR_IMAGE_GENERATION_FAILED` / `_VIDEO_GENERATION_FAILED` | 500 | Tạo ảnh/video thất bại |

Retry của `_flow_request`: 3 lần, cách 10s, **chỉ khi HTTP 503** hoặc lỗi kết nối.
401 được xử lý riêng — tự refresh token một lần nếu project có cookies.
Lỗi kết nối cạn retry → `502 Lỗi kết nối tới Google API`.

---

## 6. Ví dụ đầy đủ

### 6.1 Python — V2, tạo video rồi poll

```python
import requests, time

SERVER  = "http://127.0.0.1:8900"
TOKEN   = "ya29.xxx"
PROJECT = "b86eccdc-d34e-43ee-9baa-18064dcd93d0"
COOKIES = "SID=...; __Secure-1PSID=..."

r = requests.post(f"{SERVER}/api/flow/videos/generate", json={
    "accessToken": TOKEN, "projectId": PROJECT, "cookies": COOKIES,
    "promptText": "A cat playing piano in a jazz bar",
    "aspectRatio": "VIDEO_ASPECT_RATIO_LANDSCAPE",
    "videoModelKey": "veo_3_1_t2v_fast_ultra",
}).json()
op = r["operations"][0]["operationName"]

while True:
    s = requests.post(f"{SERVER}/api/flow/videos/status", json={
        "accessToken": TOKEN, "projectId": PROJECT, "cookies": COOKIES,
        "operations": [{"operationName": op, "sceneId": ""}],
    }).json()["operations"][0]
    print(s["status"])
    if s["status"] == "MEDIA_GENERATION_STATUS_SUCCESSFUL":
        print(s["video"]["fifeUrl"]); break
    if s["status"] in ("MEDIA_GENERATION_STATUS_FAILED",
                       "MEDIA_GENERATION_STATUS_FILTERED"):
        print("Failed:", s.get("failureReasons")); break
    time.sleep(15)
```

### 6.2 Python — V3, tạo video rồi poll rồi lấy link

```python
import requests, time

SERVER  = "http://127.0.0.1:8900/api/flow/v3"
AUTH    = {"accessToken": "ya29.xxx", "cookies": "SID=...", "projectId": "auto"}

gen = requests.post(f"{SERVER}/videos/generate", json={
    **AUTH,
    "promptText": "drone over pine forest at sunrise",
    "videoModelKey": "abra_t2v_4s",        # 7 credits, chạy mọi mode
}).json()

media_id   = gen["operations"][0]["mediaId"]
project_id = gen["projectId"]              # dùng đúng project này khi poll

while True:
    st = requests.post(f"{SERVER}/videos/status", json={
        **AUTH, "projectId": project_id, "mediaIds": [media_id],
    }).json()["media"][0]
    print(st["status"])
    if st["successful"]:
        url = st["fifeUrl"] or requests.post(
            f"{SERVER}/media/signed-url",
            json={"cookies": AUTH["cookies"], "mediaId": media_id},
        ).json()["signedUrl"]
        print(url); break
    if st["done"]:
        print("Failed:", st.get("error")); break
    time.sleep(10)
```

### 6.3 V3 — i2v giá rẻ bằng model Omni

```bash
curl -X POST http://127.0.0.1:8900/api/flow/v3/videos/generate \
  -H 'Content-Type: application/json' -d '{
    "accessToken": "ya29...", "projectId": "b86eccdc-...",
    "promptText": "camera slowly pushes in, wind moves the leaves",
    "videoModelKey": "abra_t2v_4s",
    "startImageUrl": "https://example.com/frame.jpg"
  }'
# -> mode "i2v" tự suy ra, 7 credits thay vì 100
```

### 6.4 JavaScript (fetch) — V3 tạo ảnh

```js
const res = await fetch("http://127.0.0.1:8900/api/flow/v3/images/generate", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    accessToken: "ya29.xxx",
    projectId: "auto",
    promptText: "a lone fisherman boat on a misty river at dawn",
    imageModel: "GEM_PIX_2",
    aspectRatio: "IMAGE_ASPECT_RATIO_LANDSCAPE",
    count: 2,
  }),
});
const data = await res.json();
if (!res.ok) throw new Error(data.detail?.message ?? "request failed");
data.media.forEach((m) => console.log(m.fifeUrl, m.dimensions));
```

---

## 7. Yêu cầu vận hành

Cả V2 và V3 đều cần **một Chrome/Edge đang chạy với `--remote-debugging-port` và đã đăng nhập
Google Flow** để mint được reCAPTCHA. Port CDP lấy từ `FC_BASE_CDP_PORT`.

- Token **phải** mint trên `flow.google.com`. Mint trên `labs.google` bị API từ chối.
- Chưa đăng nhập thì `flow.google.com` đá về `/about` và không nạp reCAPTCHA → không mint được.
- **Không cần** đăng nhập đúng tài khoản: token reCAPTCHA không ràng buộc theo account.
  Một browser đã đăng nhập mint được token phục vụ nhiều tài khoản khác nhau.
- Lần mint đầu mỗi phiên browser reload tab Flow ~3–5s để cài hook; sau đó ~0.3s/lần.
  Kiểm tra bằng `GET /api/flow/v3/captcha/status`.

---

## 8. Tài liệu liên quan

- [FLOW_API_V3.md](FLOW_API_V3.md) — vì sao V3 ra đời, kết quả test 22/22, ghi chú quyền model theo tier
- [FLOW_BATCHEXECUTE_MECHANISM.md](FLOW_BATCHEXECUTE_MECHANISM.md) — cơ chế batchexecute và điểm chặn reCAPTCHA
- [API_CLIENT_GUIDE.md](API_CLIENT_GUIDE.md) — bản rút gọn cho client V2 (một số mã lỗi đã cũ)
- [VIDEO_GENERATION.md](VIDEO_GENERATION.md) · [IMAGE_GENERATION.md](IMAGE_GENERATION.md)
