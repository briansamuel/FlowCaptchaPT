# FlowCaptcha API V3 — Tài liệu tham chiếu

> Cập nhật 2026-12-09 · backend **1.8.1**: upscale ảnh **8K** + 14 tỉ lệ ảnh (`"21:9"`…). 1.8.0: Mask Area (`/images/edit`, `/images/segments`) + Nano Banana 3 (`BELUGA_THINKING_MED`) với `thinkingLevel` và `imageResolution`.
> Base URL: `http://<host>:<port>` hoặc qua Cloudflare Tunnel `https://captchaXX.<domain>`.
> Mọi đường dẫn bên dưới có tiền tố `/api/flow/v3` (trừ `/api/health`).

## Mục lục

1. [Tổng quan](#1-tổng-quan)
2. [Xác thực và project](#2-xác-thực-và-project)
3. [Danh sách endpoint](#3-danh-sách-endpoint)
4. [Video](#4-video) — generate, status, upscale
5. [Ảnh](#5-ảnh) — generate, upscale, upload, segments, edit (Mask Area)
6. [Media](#6-media) — signed URL
7. [Task bất đồng bộ](#7-task-bất-đồng-bộ)
8. [Meta](#8-meta) — health, models, voices, credits, captcha
9. [Danh mục model](#9-danh-mục-model)
10. [Voice (referenceAudio)](#10-voice-referenceaudio)
11. [Mã lỗi](#11-mã-lỗi)
12. [Lưu ý vận hành](#12-lưu-ý-vận-hành)

---

## 1. Tổng quan

Luồng tạo video chuẩn:

```
POST /videos/generate   → trả operations[].mediaId ngay (job chạy nền ở Google)
POST /videos/status     → poll 10–15 s/lần đến khi done = true
POST /media/signed-url  → link tải video (cần cookie Google)
```

- Request/response đều là JSON (`Content-Type: application/json`).
- Backend tự mint reCAPTCHA cho mỗi lệnh tạo — client **không** gửi token reCAPTCHA.
- Gọi qua Cloudflare Tunnel: request không trả header sau **100 s** bị cắt (HTTP 524). Lệnh tạo có thể
  lâu hơn (upload, mint, chờ key khi Google 429) → dùng [task bất đồng bộ](#7-task-bất-đồng-bộ).
- Lỗi luôn có dạng `{"detail": {"success": false, "error": "<MÃ>", "message": "...", ...}}`.

---

## 2. Xác thực và project

Mọi endpoint tạo / poll nhận trong body:

| Trường | Kiểu | Mặc định | Mô tả |
|---|---|---|---|
| `accessToken` | string | `""` | Bearer `ya29...` của tài khoản Google Flow. Token sống ~1 giờ. |
| `projectId` | string | `"auto"` | UUID project Flow. `"auto"` = xoay vòng các session đã đăng ký trên instance. |
| `cookies` | string | `""` | Cookie Google (`SID=...; __Secure-1PSID=...`). Cần cho link tải video; gửi kèm `projectId` cụ thể thì instance lưu lại session. |
| `paygateTier` | string | tự đọc | `pro` / `ultra` / `PAYGATE_TIER_ONE` / `PAYGATE_TIER_TWO`. Bỏ trống → backend đọc `/v1/credits` mỗi request. |

Quy tắc chọn project:

- Gửi `projectId` cụ thể **phải** kèm `accessToken` (thiếu → `401 CREDENTIALS_MISSING`).
- Thao tác trên media đã có (status, upscale, edit, extend, dùng `*MediaId`) phải dùng **đúng project đã tạo ra
  media đó**. Response của mọi lệnh tạo đều có `projectId` — lưu lại và gửi kèm khi poll.
- Quyền model khác nhau **theo từng tài khoản**: Omni 1.2 được Google bật dần, tài khoản chưa bật → `404`.

---

## 3. Danh sách endpoint

| Method | Path | Mô tả | Tốn credit |
|---|---|---|---|
| GET | `/api/health` | Instance còn sống | – |
| GET | `/api/flow/v3/models` | Registry model ảnh + video, mode, credit | – |
| GET | `/api/flow/v3/voices` | 30 voice preset cho `referenceAudio` | – |
| POST | `/api/flow/v3/credits` | Số credit + tier của tài khoản | – |
| GET | `/api/flow/v3/captcha/status` | Minter reCAPTCHA sẵn sàng chưa | – |
| POST | `/api/flow/v3/captcha/token` | Mint thử 1 token (debug) | – |
| POST | `/api/flow/v3/videos/generate` | Tạo video: t2v, i2v, first+last, r2v, edit, extend | ✅ |
| POST | `/api/flow/v3/videos/status` | Trạng thái job video | – |
| POST | `/api/flow/v3/videos/upscale` | Upscale video 1080p / 4K | ✅ (4K) |
| POST | `/api/flow/v3/images/generate` | Tạo ảnh (t2i / i2i) | ✅ |
| POST | `/api/flow/v3/images/upscale` | Upscale ảnh 2K / 4K | ✅ |
| POST | `/api/flow/v3/images/upload` | Upload ảnh → `mediaId` | – |
| POST | `/api/flow/v3/images/segments` | Tìm phân đoạn (bbox + nhãn) của ảnh — cần cookie | – |
| POST | `/api/flow/v3/images/edit` | Sửa ảnh theo vùng (Mask Area) | ✅ |
| POST | `/api/flow/v3/media/signed-url` | Link tải video (cookie) | – |
| GET | `/api/flow/v3/media/{mediaId}` | Đọc metadata media | – |
| POST | `/api/flow/v3/tasks/{operation}` | Chạy một lệnh ở chế độ bất đồng bộ | theo lệnh |
| GET | `/api/flow/v3/tasks/{taskId}` | Kết quả task | – |

Upload video riêng lẻ hiện chỉ có ở API cũ `POST /api/flow/videos/upload`; ở V3, truyền `videoUrl` /
`referenceVideos` vào `/videos/generate` để backend tự upload. **Không có upload audio** (xem [§10](#10-voice-referenceaudio)).

---

## 4. Video

### 4.1 `POST /videos/generate`

Một endpoint cho mọi chế độ. Chế độ (`mode`) lấy theo thứ tự:

1. `mode` client gửi (`t2v` | `i2v` | `fl` | `r2v` | `edit` | `extend`);
2. mode của key trong registry (`GET /models`);
3. key ngoài registry: suy từ input — key chứa `_extend_` → `extend`;
   có video nguồn → `edit`; có ảnh tham chiếu → `r2v`; có ảnh đầu + cuối → `fl`; có ảnh đầu → `i2v`; còn lại `t2v`.

Key ngoài registry vẫn được gửi thẳng cho Google (response `registeredModel: false`, `estimatedCredits: null`).
Backend gửi **nguyên văn** `videoModelKey`, không tự đổi tên.

**Mỗi key chỉ một chế độ** — kể cả Omni 1.1 / 1.2: i2v, r2v, first+last, edit, extend đều có key riêng
([§9](#9-danh-mục-model)). Gửi key **t2v** của Omni (`abra_t2v_*`, `macaron_cookie_t2v_*`) kèm ảnh / video mà
không ghi `mode` → `400 MODEL_MODE_MISMATCH` ngay (không gọi Google, không tốn credit), `suggestedModel` là key đúng:

```json
{"detail": {"success": false, "error": "MODEL_MODE_MISMATCH",
  "message": "'abra_t2v_4s' chi tao Text-to-Video nhung request co input cua che do 'i2v'. Dung key 'abra_i2v_4s'.",
  "requestedModel": "abra_t2v_4s", "inputMode": "i2v", "suggestedModel": "abra_i2v_4s"}}
```

#### Trường request

| Trường | Kiểu | Mặc định | Dùng cho | Mô tả |
|---|---|---|---|---|
| `promptText` | string | **bắt buộc** | mọi mode | Rỗng chỉ được phép ở `edit`. |
| `videoModelKey` | string | `veo_3_1_t2v_fast` | mọi mode | Xem [§9](#9-danh-mục-model). |
| `mode` | string | suy ra | mọi mode | Ép chế độ. |
| `aspectRatio` | string | theo model | mọi mode | `VIDEO_ASPECT_RATIO_LANDSCAPE` (16:9) / `VIDEO_ASPECT_RATIO_PORTRAIT` (9:16). |
| `seed` | int | ngẫu nhiên | mọi mode | |
| `startImageBase64` / `startImageUrl` / `startImageMediaId` | string | – | i2v, fl | Ảnh đầu: base64 (hoặc data URI), URL https, hoặc mediaId đã có trên Flow. |
| `startImageMimeType` | string | `image/jpeg` | i2v, fl | |
| `endImageBase64` / `endImageUrl` / `endImageMediaId` | string | – | fl | Ảnh cuối. |
| `endImageMimeType` | string | `image/jpeg` | fl | |
| `referenceImages[]` | object[] | – | r2v, edit | `{base64 \| url, mimeType}` — ảnh tham chiếu (nhân vật, vật thể, phong cách). |
| `referenceMediaIds[]` | string[] | – | r2v, edit | Ảnh đã có trên Flow, dùng thẳng không upload. |
| `referenceAudio` | string | – | r2v, edit | Tên voice preset, vd `zephyr` ([§10](#10-voice-referenceaudio)). Bị bỏ qua ở mode khác. |
| `videoMediaId` | string | – | edit, extend | Video nguồn đã có trên Flow. |
| `videoUrl` | string | – | edit, extend | URL video nguồn (https, ≤ 200 MB) — backend tải, upload, chờ sẵn sàng. |
| `referenceVideos[]` | object[] | – | edit, extend | `{base64 \| url, mimeType}` — dùng phần tử đầu làm video nguồn. |
| `startFrameIndex` | int | `0` | edit, extend | Frame bắt đầu của đoạn nguồn (24 fps). |
| `endFrameIndex` | int | `240` (edit) / độ dài nguồn (extend) | edit, extend | Frame kết thúc. **Edit**: mặc định 240 = 10 s, nguồn ngắn hơn vẫn ra video 10 s. **Extend**: không gửi → backend đọc độ dài video nguồn (4 s → 96). |

URL ảnh: https, ≤ 10 MB, phải là file ảnh (JPEG/PNG/WebP/GIF/BMP/AVIF/HEIC — kiểm tra theo nội dung, không theo
`mimeType`). URL video: ≤ 200 MB, tối đa 3 lần redirect.

Các trường `startImageAspectRatio`, `endImageAspectRatio`, `referenceImages[].aspectRatio` được nhận (tương thích
API cũ) nhưng V3 **bỏ qua**. `referenceAudio` và `referenceImages` bị bỏ qua ở mode `extend`.

#### Input bắt buộc theo mode

| Mode | Cần | Thiếu → |
|---|---|---|
| `t2v` | `promptText` | `INVALID_PROMPT` |
| `i2v` | 1 trong `startImage*` | `MISSING_START_IMAGE` |
| `fl` | `startImage*` **và** `endImage*` | `MISSING_FRAMES` |
| `r2v` | `referenceImages[]` hoặc `referenceMediaIds[]` | `MISSING_REFERENCE_IMAGES` |
| `edit` | `videoMediaId` / `videoUrl` / `referenceVideos[]` | `MISSING_SOURCE_VIDEO` |
| `extend` | `videoMediaId` / `videoUrl` / `referenceVideos[]` | `MISSING_SOURCE_VIDEO` |

#### Response 200

```json
{
  "success": true,
  "requestId": "ab74e706-...",
  "projectId": "67977281-a94d-4651-ac38-15b2b5967acf",
  "batchId": "cd299006-...",
  "model": "macaron_cookie_t2v_4s",
  "registeredModel": true,
  "mode": "t2v",
  "aspectRatio": "VIDEO_ASPECT_RATIO_LANDSCAPE",
  "paygateTier": "PAYGATE_TIER_TWO",
  "referenceImageIds": [],
  "startImageId": null,
  "endImageId": null,
  "sourceVideoMediaId": null,
  "sourceVideoWaitMs": null,
  "sourceEndFrame": null,
  "endpoint": "video:batchAsyncGenerateVideoText",
  "estimatedCredits": 12,
  "operations": [
    {
      "operationName": "3d39f403-714d-4892-8321-8767b688ceb8",
      "mediaId": "3d39f403-714d-4892-8321-8767b688ceb8",
      "workflowId": "9de85fd5-...",
      "status": "MEDIA_GENERATION_STATUS_SCHEDULED",
      "model": "macaron_cookie_t2v_4s",
      "seed": 58570,
      "aspectRatio": "VIDEO_ASPECT_RATIO_LANDSCAPE",
      "length": "4s"
    }
  ],
  "remainingCredits": 24985,
  "elapsedMs": 7051
}
```

`operations[].mediaId` là id dùng cho `/videos/status`, `/videos/upscale`, `/media/signed-url`, và làm
`videoMediaId` cho edit / extend.

#### Ví dụ theo mode (Omni 1.2 Flash)

Các ví dụ đều kèm `"accessToken": "ya29...", "projectId": "<uuid>"` — lược bớt cho gọn.

**Text → Video**
```json
{"videoModelKey": "macaron_cookie_t2v_8s", "promptText": "a red fox running through snow, cinematic"}
```

**Image → Video** (ảnh đầu)
```json
{"videoModelKey": "macaron_cookie_i2v_6s", "promptText": "she smiles and turns her head",
 "startImageUrl": "https://example.com/portrait.jpg"}
```

**First + Last frame**
```json
{"videoModelKey": "macaron_cookie_i2v_fl_5s", "promptText": "camera flies from the woman to the cabin",
 "startImageMediaId": "1bc6b09d-...", "endImageMediaId": "fde63055-..."}
```

**Reference → Video** (+ voice)
```json
{"videoModelKey": "macaron_cookie_r2v_8s",
 "promptText": "She looks at the camera and says: \"Welcome to our channel.\"",
 "referenceImages": [{"url": "https://example.com/character.png", "mimeType": "image/png"}],
 "referenceAudio": "zephyr"}
```

**Edit (V2V)**
```json
{"videoModelKey": "macaron_cookie_edit", "promptText": "make it look like a watercolor painting",
 "videoMediaId": "50872116-...", "endFrameIndex": 72}
```

**Extend** — kết quả là **cả video** đã nối (nguồn + N giây)
```json
{"videoModelKey": "macaron_cookie_extend_4s", "promptText": "the fox stops and looks back",
 "videoMediaId": "2e62c345-..."}
```
→ response có `"mode": "extend"`, `"endpoint": "video:batchAsyncGenerateVideoExtendVideo"`,
`"sourceEndFrame": 96`. Video nguồn 4 s + extend 4 s → video 8 s.

`videoMediaId` cho edit / extend: video tạo trên Flow (từ `operations[].mediaId`) hoặc video upload.
Độ phân giải extend nên khớp nguồn: nguồn 360p dùng key `_360p` (giống UI Flow).

> ⚠️ **Omni 1.2 edit (`macaron_cookie_edit*`) chỉ nhận video tạo trên Flow.** Video upload — qua `videoUrl`,
> `referenceVideos[]` hay `videoMediaId` của một video upload — bị Google trả `400 INVALID_ARGUMENT` (2026-11-10,
> cả 360p/720p, mọi `endFrameIndex`). Cùng video upload đó vẫn **extend** được bằng Omni 1.2 và **edit** được bằng
> Omni 1.1 (`abra_edit` / `abra_edit_360p`).

### 4.2 `POST /videos/status`

Không cần reCAPTCHA, không tốn credit. Poll mỗi 10–15 s.

| Trường | Kiểu | Mô tả |
|---|---|---|
| `mediaIds[]` | string[] | Id từ `operations[].mediaId`. Gửi nhiều id cùng project trong một lần được. |
| `operations[]` | object[] | Dạng cũ `{operationName}` — tương đương `mediaIds`. |
| `accessToken`, `projectId`, `cookies` | | Như [§2](#2-xác-thực-và-project). `cookies` → backend tự lấy `fifeUrl` khi xong. |

```json
{
  "success": true,
  "projectId": "67977281-...",
  "allDone": true,
  "media": [
    {
      "mediaId": "174fdc49-...",
      "projectId": "67977281-...",
      "workflowId": "...",
      "status": "MEDIA_GENERATION_STATUS_SUCCESSFUL",
      "done": true,
      "successful": true,
      "notFound": false,
      "fifeUrl": null,
      "servingBaseUri": null,
      "model": "macaron_cookie_i2v_12s",
      "seed": 58570,
      "aspectRatio": "VIDEO_ASPECT_RATIO_LANDSCAPE",
      "dimensions": {"length": "12s"}
    }
  ],
  "triedProjects": null,
  "raw": {"media": ["... response gốc của Google ..."]},
  "elapsedMs": 1553
}
```

| `status` | `done` | Ý nghĩa |
|---|---|---|
| `MEDIA_GENERATION_STATUS_PENDING` / `_SCHEDULED` / `_ACTIVE` | false | Đang chạy |
| `MEDIA_GENERATION_STATUS_SUCCESSFUL` | true | Xong — lấy link qua `/media/signed-url` (hoặc `fifeUrl` nếu đã gửi cookies) |
| `MEDIA_GENERATION_STATUS_FAILED` | true | Lỗi — xem `error` |
| `MEDIA_GENERATION_STATUS_BLOCKED` | true | Bị bộ lọc nội dung chặn |
| `MEDIA_GENERATION_STATUS_NOT_FOUND` | **false** | Hỏi nhầm project — **không** phải lỗi; gửi đúng `projectId` đã tạo media (xem `hint`) |

Độ phân giải thật nằm trong `raw.media[].mediaMetadata.requestData.videoGenerationRequestData.videoModelControlInput.videoResolution`.

### 4.3 `POST /videos/upscale`

| Trường | Kiểu | Mặc định | Mô tả |
|---|---|---|---|
| `videoMediaId` | string | **bắt buộc** | Video cần upscale (đúng project đã tạo). |
| `videoModelKey` | string | `veo_3_1_upsampler_1080p` | `veo_3_1_upsampler_1080p` (0 credit) / `veo_3_1_upsampler_4k` (50 credit). |
| `aspectRatio` | string | `VIDEO_ASPECT_RATIO_LANDSCAPE` | |
| `seed` | int | ngẫu nhiên | |

Trả `operations[]` mới (id `<videoMediaId>_upsampled`) → poll bằng `/videos/status`. Gửi trùng khi video đang
được upscale → `200` với `"alreadyInProgress": true` và operation sẵn có (không tốn thêm credit).

---

## 5. Ảnh

### 5.1 `POST /images/generate`

| Trường | Kiểu | Mặc định | Mô tả |
|---|---|---|---|
| `promptText` | string | **bắt buộc** | |
| `imageModel` | string | `GEM_PIX_2` | `GEM_PIX_2` (Nano Banana Pro) · `BELUGA` (Nano Banana 2) · `HARBOR_SEAL` (Nano Banana 2 Lite) · `BELUGA_THINKING_MED` (Nano Banana 3). Tên cũ `NARWHAL` tự đổi sang `BELUGA`. |
| `aspectRatio` | string | `IMAGE_ASPECT_RATIO_LANDSCAPE` | 14 tỉ lệ, gửi dạng ngắn (`"21:9"`) hoặc tên enum: `8:1` `4:1` `21:9` `16:9` `3:2` `4:3` `5:4` `1:1` `4:5` `3:4` `2:3` `9:16` `1:4` `1:8`. Bảng tên enum + kích thước ở [§5.2](#52-post-imagesupscale). |
| `count` | int | `1` | Số ảnh (seed tăng dần). |
| `seed` | int | ngẫu nhiên | |
| `referenceImages[]` | object[] | – | `{base64 \| url, mimeType, fileName}` → i2i. |
| `referenceMediaIds[]` | string[] | – | Ảnh đã có trên Flow. |
| `thinkingLevel` | string | – | **Chỉ NB3** (`BELUGA_THINKING_MED`). `low` / `medium` / `high`. Bỏ trống = server mặc định (medium). |
| `imageResolution` | string | – | **Chỉ NB3**. `1k` (mặc định) / `2k` (native, vd 2720×1530 ở 16:9). Ảnh 2K upscale tiếp được lên 4K và **8K**. |

```json
{
  "success": true, "projectId": "...", "model": "GEM_PIX_2", "aliasApplied": false, "mode": "t2i",
  "media": [{"mediaName": "1bc6b09d-...", "mediaId": "1bc6b09d-...", "fifeUrl": "https://...",
             "seed": 123, "prompt": "...", "aspectRatio": "IMAGE_ASPECT_RATIO_LANDSCAPE", "dimensions": {...}}],
  "remainingCredits": 24900, "elapsedMs": 9000
}
// NB3 response thêm: "thinkingLevel": "medium", "imageResolution": "2k"
```

`media[].mediaName` dùng được ngay làm `startImageMediaId` / `endImageMediaId` / `referenceMediaIds` cho video
(cùng project) — **không qua upload**, nên vẫn chạy khi tài khoản bị chặn upload (429 `USER_REQUESTS_THROTTLED`).

### 5.2 `POST /images/upscale`

| Trường | Mặc định | Mô tả |
|---|---|---|
| `mediaId` | **bắt buộc** | Ảnh cần upscale. |
| `targetResolution` | `UPSAMPLE_IMAGE_RESOLUTION_4K` | `2K` / `4K` / `8K`. Nhận mọi dạng: `4K`, `2k`, `RESOLUTION_2K`, `UPSAMPLE_IMAGE_4K`, `UPSAMPLE_IMAGE_RESOLUTION_8K`. Giá trị khác → `400 INVALID_PARAM`. |
| `projectId` | `auto` | **Nên gửi projectId thật của tài khoản sở hữu ảnh.** `auto` chỉ an toàn khi cùng instance vừa tạo ra ảnh đó. |

Trả `encodedImage` (base64 JPEG).

- **8K** chỉ có với ảnh **2K native** (NB3 `imageResolution: "2k"`), giống menu *Tải xuống → 8K* của Flow.
  Backend gửi enum dạng **số `3`**: tên thật của giá trị này bị ẩn trong proto (JS ghi `UPSAMPLE_IMAGE_RESOLUTION_E`),
  gửi chuỗi `UPSAMPLE_IMAGE_RESOLUTION_8K` thì Google trả `400 Invalid value at 'target_resolution'`.
- Upscale từ ảnh 2K native: 4K = ×2 mỗi cạnh; 8K = ×4 nhưng cạnh dài tối đa **16384** (8:1, 1:8 bị chặn lại).
  4K ~11 MB / ~20 s; 8K ~30–34 MB / ~45–60 s.

Kích thước đo thật (2026-12-09, NB3 `imageResolution: "2k"`, 14/14 tỉ lệ thành công ở cả 3 mức):

| Tỉ lệ | `aspectRatio` (`IMAGE_ASPECT_RATIO_…`) | 2K native | Upscale 4K | Upscale 8K |
|---|---|---|---|---|
| 8:1 | `LANDSCAPE_EIGHT_ONE` | 5632×704 | 11264×1408 | 16384×2048 |
| 4:1 | `LANDSCAPE_FOUR_ONE` | 4096×1024 | 8192×2048 | 16384×4096 |
| 21:9 | `ULTRAWIDE` | 3061×1312 | 6122×2624 | 12244×5248 |
| 16:9 | `LANDSCAPE` | 2720×1530 | 5440×3060 | 10880×6120 |
| 3:2 | `LANDSCAPE_THREE_TWO` | 2496×1664 | 4992×3328 | 9984×6656 |
| 4:3 | `LANDSCAPE_FOUR_THREE` | 2336×1752 | 4672×3504 | 9344×7008 |
| 5:4 | `LANDSCAPE_FIVE_FOUR` | 2272×1817 | 4544×3634 | 9088×7268 |
| 1:1 | `SQUARE` | 2048×2048 | 4096×4096 | 8192×8192 |
| 4:5 | `PORTRAIT_FOUR_FIVE` | 1817×2272 | 3634×4544 | 7268×9088 |
| 3:4 | `PORTRAIT_THREE_FOUR` | 1752×2336 | 3504×4672 | 7008×9344 |
| 2:3 | `PORTRAIT_TWO_THREE` | 1664×2496 | 3328×4992 | 6656×9984 |
| 9:16 | `PORTRAIT` | 1530×2720 | 3060×5440 | 6120×10880 |
| 1:4 | `PORTRAIT_ONE_FOUR` | 1024×4096 | 2048×8192 | 4096×16384 |
| 1:8 | `PORTRAIT_ONE_EIGHT` | 704×5632 | 1408×11264 | 2048×16384 |
- `400 INVALID_ARGUMENT` (không có chi tiết) khi upscale = token không sở hữu project/ảnh — thường do tạo ảnh bằng `projectId: "auto"` (instance xoay vòng sang session đã lưu của tài khoản khác) rồi upscale bằng token của mình.

### 5.3 `POST /images/upload`

Không tốn credit. Body: `imageBase64` (base64 hoặc data URI) **hoặc** `imageUrl`, kèm
`mimeType` (mặc định `image/jpeg`). Trả `{"mediaId": "...", "projectId": "..."}` — dùng làm `*MediaId` cho video.

- `mediaId` chỉ dùng được trong **đúng tài khoản đã upload** (project khác của tài khoản đó vẫn được). Từ 2026-12-16
  Google trả 404 cho media của tài khoản khác → `MEDIA_NOT_FOUND`. Đừng upload bằng tài khoản này rồi tạo video bằng tài khoản kia.
- **Từ 1.9.0** instance nhớ ảnh đã upload 6 giờ (cùng `accessToken` + `projectId` + nội dung ảnh): gửi lại cùng ảnh, kể cả
  base64/URL trong `/videos/generate` và `/images/generate`, sẽ dùng lại `mediaId` cũ, không upload lại.

### 5.4 `POST /images/segments`

Giống nút **"Tìm phân đoạn"** trong trình sửa ảnh của Flow: trả danh sách vùng trong ảnh, mỗi vùng là một
bounding box kèm nhãn. Dùng kết quả làm `edits[].box` cho [`/images/edit`](#55-post-imagesedit).

Không tốn credit, không cần reCAPTCHA, nhưng **cần cookie Google của flow.google.com** (tài khoản sở hữu ảnh) —
gọi qua batchexecute `CsdYNb`, không có REST tương đương.

| Trường | Mặc định | Mô tả |
|---|---|---|
| `mediaId` | **bắt buộc** | Ảnh cần phân đoạn (`media[].mediaId` của `/images/generate`). |
| `cookies` | session đã lưu | Cookie Google (`SID`, `__Secure-1PSID`, ...). Bỏ trống = cookie của session project sở hữu ảnh. |
| `projectId` | `auto` | |

```json
{
  "success": true, "projectId": "...", "mediaId": "76f92379-...",
  "segments": [
    {"box": [550, 56, 915, 458], "label": "Golden retriever puppy", "category": 3},
    {"box": [486, 0, 1000, 980], "label": "Grass lawn", "category": 4},
    {"box": [207, 614, 490, 866], "label": "Wooden bench", "category": 2}
  ],
  "elapsedMs": 900
}
```

- `box` = `[ymin, xmin, ymax, xmax]`, **chuẩn hoá 0–1000** theo chiều cao / chiều rộng ảnh (gốc toạ độ góc trên trái).
- `category`: `3` chủ thể chính, `2` vật thể nhỏ, `4` nền / vùng lớn (suy từ dữ liệu, Google không công bố).
  Truyền nguyên giá trị này vào `edits[].priority` — UI Flow làm vậy.
- Lỗi cookie (hết hạn, không đăng nhập, không sở hữu ảnh) → `401 SEGMENTS_FAILED`.
- Cookie phải là bộ **đầy đủ, xuất mới** từ trình duyệt (có `__Secure-1PSID`, `__Secure-1PSIDTS`, `SIDCC`...). Bộ rút gọn chỉ `SID/HSID/SSID/SAPISID` hoặc `PSIDTS` cũ → flow.google.com coi là chưa đăng nhập → 401. Đo thực tế: 14 vùng trong ~4.6 s.
- Extension **LabsRefresh ≥ 3.10.0** có sẵn biến `[FLOW_COOKIE]` (lấy mới cookie flow.google.com mỗi lần gửi). Body endpoint ví dụ:
  `{"projectId": "auto", "mediaId": "...", "cookies": "[FLOW_COOKIE]"}`. Ngoài ra có `[FLOW_COOKIE_JSON]` / `[FLOW_COOKIE_JSON_STR]` (dạng `{url, cookies}`).

### 5.5 `POST /images/edit`

**Mask Area** của Flow: sửa một hoặc nhiều vùng của ảnh có sẵn, mỗi vùng một hành động riêng; phần còn lại giữ
nguyên. Kết quả là ảnh mới (mediaId mới), mặc định gắn vào cùng workflow với ảnh gốc (hiện trong lịch sử phiên bản
trên Flow).

| Trường | Kiểu | Mặc định | Mô tả |
|---|---|---|---|
| `mediaId` | string | **bắt buộc** | Ảnh gốc (`media[].mediaId`). Phải thuộc project được gọi. |
| `edits[]` | object[] | **bắt buộc** | Danh sách vùng cần sửa (xem bảng dưới). Nhiều vùng trong **một** request. |
| `imageModel` | string | model của ảnh gốc | Đọc từ ảnh gốc; không đọc được thì `BELUGA_THINKING_MED`. |
| `aspectRatio` | string | tỉ lệ ảnh gốc | |
| `count` | int | `1` | |
| `seed` | int | ngẫu nhiên | |
| `thinkingLevel` / `imageResolution` | string | – | Chỉ NB3, như `/images/generate`. |
| `sameWorkflow` | bool | `true` | `false` = ảnh kết quả không gắn vào workflow của ảnh gốc. |

`edits[]`:

| Trường | Mặc định | Mô tả |
|---|---|---|
| `box` | **bắt buộc** | `[ymin, xmin, ymax, xmax]`, 0–1000 (lấy từ `/images/segments` hoặc tự tính). |
| `label` | `""` | Nhãn vùng, vd `"Dog"`. Nên gửi — giúp model hiểu vùng. |
| `priority` | – | `category` của `/images/segments`. |
| `action` | `prompt` | `prompt` · `remove` (xoá vật thể) · `recolor` (đổi màu) · `removeBackground` (xoá nền) · `extract` (tách vật thể). |
| `prompt` | – | **Bắt buộc với `prompt`**: mô tả thay đổi, vd `"Thay bằng chú mèo"`. |
| `hexColor` | – | **Bắt buộc với `recolor`**: `#RRGGBB`. |

```json
{
  "mediaId": "76f92379-...",
  "edits": [
    {"box": [576, 474, 831, 706], "label": "Dog", "priority": 3, "prompt": "Thay bằng chú mèo"},
    {"box": [410, 323, 762, 492], "label": "Dog", "priority": 3, "prompt": "Thay bằng chú cừu"},
    {"box": [486, 0, 1000, 980], "label": "Grass lawn", "priority": 4, "action": "recolor", "hexColor": "#10B981"}
  ]
}
```

```json
{
  "success": true, "projectId": "...", "sourceMediaId": "76f92379-...", "workflowId": "0a609266-...",
  "model": "BELUGA_THINKING_MED", "mode": "segment_edit", "edits": ["prompt", "prompt", "recolor"],
  "media": [{"mediaName": "...", "mediaId": "...", "fifeUrl": "https://...", "seed": 123,
             "aspectRatio": "IMAGE_ASPECT_RATIO_LANDSCAPE", "dimensions": {...}}],
  "remainingCredits": null, "elapsedMs": 58000
}
```

`removeBackground` và `extract` trả **PNG RGBA** cùng kích thước ảnh gốc, vùng ngoài vật thể trong suốt (đo thực tế: ~75% pixel trong suốt, mỗi lượt ~26–32 s). Với ảnh một chủ thể, hai hành động cho kết quả gần như giống nhau. `prompt` / `remove` / `recolor` trả JPEG.

Validate trước khi gọi Google (không tốn credit): `box` sai (không đủ 4 số, ngoài 0–1000, min ≥ max), thiếu `prompt`
/ `hexColor`, `action` lạ → `400 INVALID_PARAM`. Ảnh gốc được đọc trước khi mint reCAPTCHA, nên `mediaId` sai project
báo lỗi ngay. Một lượt edit mất khoảng 1 phút (đo thực tế: 58 s, ảnh NB3 1K → kết quả 2720×1530).

---

## 6. Media

### 6.1 `POST /media/signed-url`

Link tải video. Xác thực bằng **cookie Google**, không phải Bearer.

```json
{"mediaId": "3d39f403-...", "projectId": "67977281-...", "cookies": "SID=...; __Secure-1PSID=...; ..."}
```

```json
{"success": true, "mediaId": "3d39f403-...", "statusCode": 200,
 "signedUrl": "https://flow-content.google/video/...?Expires=...&Signature=...", "source": "flow.google.com"}
```

Backend thử lần lượt:
1. `labs.google` tRPC `media.getMediaUrlRedirect` — cần cookie phiên labs (`__Secure-next-auth.session-token`);
2. nếu không có link: `flow.google.com` batchexecute `Iyc41d` — cần cookie Google (`SID`, `__Secure-1PSID`, …) và `projectId`.

Link có hạn — lấy lại khi hết hạn. Không gửi `cookies` → instance dùng cookie của một session đã lưu (nếu có);
vẫn không có → `400 MISSING_COOKIE`. Cả hai cách đều không ra link → **HTTP 200** với
`"success": false, "signedUrl": null` và `body` là 500 ký tự đầu response lỗi.

### 6.2 `GET /media/{mediaId}?accessToken=...&projectId=...`

Đọc metadata thô từ Google (`/v1/media/{id}`). Google trả 400 với một số dạng id — với video nên dùng `/videos/status`.
Lỗi → đúng HTTP status của Google với `error: GET_MEDIA_FAILED`.

---

## 7. Task bất đồng bộ

Dùng khi gọi qua Cloudflare Tunnel (giới hạn 100 s).

```
POST /api/flow/v3/tasks/videos/generate      body = y hệt body của /videos/generate
→ 202 {"success": true, "taskId": "5f0c...", "status": "processing", "operation": "videos/generate"}

GET  /api/flow/v3/tasks/5f0c...
→ 200 {"status": "processing", "elapsedMs": 4200}
→ 200 {"status": "done", "statusCode": 200, "result": { ...response của /videos/generate... }, "elapsedMs": 9100}
```

- `operation`: `videos/generate`, `videos/upscale`, `images/generate`, `images/upscale`.
- `statusCode` / `result` = đúng HTTP status và body route gốc (lỗi: `result.detail`).
- Body sai kiểu → `422` ngay, không tạo task. `operation` khác 4 lệnh trên → `404 UNKNOWN_TASK_OPERATION`.
- Instance giữ tối đa 5000 task (kể cả đang chạy) → vượt thì `503 TOO_MANY_TASKS`.
- Task chỉ nằm trong bộ nhớ instance: poll **đúng instance** đã tạo; instance khởi động lại → `404 TASK_NOT_FOUND`.
- Kết quả giữ 2 giờ; task chạy quá 30 phút bị hủy (`statusCode` 504 `TASK_TIMEOUT`). Task bị hủy giữa chừng →
  `statusCode` 503 `TASK_CANCELLED`; lỗi không lường trước → 500 `INTERNAL_ERROR`.

---

## 8. Meta

| Endpoint | Response chính |
|---|---|
| `GET /api/health` | `{"status": "ok", "version": "1.4.0", "uptime": "1h4m16s", "uptime_seconds": 3856}` |
| `GET /models` | `imageModels[]`, `videoModels[]` (`key, label, mode, credits, endpoint`), `modes{}` |
| `GET /voices` | `{"field": "referenceAudio", "modes": ["r2v","edit"], "voices": [{"name","description"}]}` |
| `POST /credits` | body `{accessToken}` → `{"credits": 24985, "userPaygateTier": "PAYGATE_TIER_TWO", "sku": "G1_TIER2", ...}`. Google lỗi → đúng HTTP đó, `error: CREDITS_FAILED` |
| `GET /captcha/status` | Mint tại chỗ: `{"ready": true, "cdpPort": 19422, "pool": {...}}`. Dùng mint service: `{"ready": true, "mintService": {"slots": [...]}}`. `ready: false` = Chrome / mint chưa sẵn sàng. Từ 1.6.0 có thêm `proxy` (relay, IP upstream, kết quả kiểm tra sức khoẻ proxy gần nhất) và `accountGuard.blocked` (project đang bị tạm chặn → số giây còn lại) |
| `POST /captcha/token?action=VIDEO_GENERATION` | `{"tokenLength", "tokenHead"}` — chỉ để debug |

---

## 9. Danh mục model

Credit dưới đây là giá **tier 2 (Ultra)** theo catalog Flow; `GET /models` trả giá registry.

### 9.1 Omni 1.2 Flash — `macaron_cookie_*` (112 key)

| Chế độ | Mẫu key | Thời lượng | Tier 1 (Pro) |
|---|---|---|---|
| Text → Video | `macaron_cookie_t2v_{N}s` | 3–15 s | chỉ 3–10 s |
| Image → Video | `macaron_cookie_i2v_{N}s` | 3–15 s | chỉ 3–10 s |
| First + Last | `macaron_cookie_i2v_fl_{N}s` | 3–10 s | ✅ |
| Reference → Video | `macaron_cookie_r2v_{N}s` | 3–15 s | chỉ 3–10 s |
| Extend | `macaron_cookie_extend_{N}s` | 3–10 s | ❌ |
| Edit (V2V) | `macaron_cookie_edit` | – | ✅ |

Mỗi key có bản `_360p` (thêm hậu tố, vd `macaron_cookie_t2v_4s_360p`). Mặc định 720p.

| Thời lượng | 720p | 360p |
|---|---|---|
| N = 3…10 s | 3 × N | N |
| 11 s | 36 | 12 |
| 12 s | 42 | 14 |
| 13 s | 48 | 16 |
| 14 s | 54 | 18 |
| 15 s | 60 | 20 |
| edit | 0 | 0 |

Đã kiểm chứng 2026-11-10 (tài khoản tier 2): t2v 3 s/4 s/11 s, i2v 3 s/12 s/15 s, first+last, r2v (2 ảnh),
r2v + voice, edit, extend 360p/720p — tất cả `SUCCESSFUL`. Kiểm lại trên instance 8900 (bản source mới):
t2v → extend (3 s → 6 s), r2v + `zephyr`, giọng sai → `404 VOICE_NOT_FOUND`, edit + `puck`, extend trên video upload
(3 s → 6 s) — đạt; edit trên video upload → `400 INVALID_ARGUMENT` (xem cảnh báo ở [§4.1](#41-post-videosgenerate)).

<details>
<summary>Danh sách đủ 112 key (bấm để mở)</summary>

Bản 360p = cùng key thêm hậu tố `_360p` (vd `macaron_cookie_t2v_3s_360p`). Tier 1 = Pro, tier 2 / 3 = Ultra.

| Key (720p) | Credit 720p | Credit `_360p` | Tier |
|---|---|---|---|
| `macaron_cookie_t2v_3s` | 9 | 3 | 1 / 2 / 3 |
| `macaron_cookie_t2v_4s` | 12 | 4 | 1 / 2 / 3 |
| `macaron_cookie_t2v_5s` | 15 | 5 | 1 / 2 / 3 |
| `macaron_cookie_t2v_6s` | 18 | 6 | 1 / 2 / 3 |
| `macaron_cookie_t2v_7s` | 21 | 7 | 1 / 2 / 3 |
| `macaron_cookie_t2v_8s` | 24 | 8 | 1 / 2 / 3 |
| `macaron_cookie_t2v_9s` | 27 | 9 | 1 / 2 / 3 |
| `macaron_cookie_t2v_10s` | 30 | 10 | 1 / 2 / 3 |
| `macaron_cookie_t2v_11s` | 36 | 12 | 2 / 3 |
| `macaron_cookie_t2v_12s` | 42 | 14 | 2 / 3 |
| `macaron_cookie_t2v_13s` | 48 | 16 | 2 / 3 |
| `macaron_cookie_t2v_14s` | 54 | 18 | 2 / 3 |
| `macaron_cookie_t2v_15s` | 60 | 20 | 2 / 3 |
| `macaron_cookie_i2v_3s` | 9 | 3 | 1 / 2 / 3 |
| `macaron_cookie_i2v_4s` | 12 | 4 | 1 / 2 / 3 |
| `macaron_cookie_i2v_5s` | 15 | 5 | 1 / 2 / 3 |
| `macaron_cookie_i2v_6s` | 18 | 6 | 1 / 2 / 3 |
| `macaron_cookie_i2v_7s` | 21 | 7 | 1 / 2 / 3 |
| `macaron_cookie_i2v_8s` | 24 | 8 | 1 / 2 / 3 |
| `macaron_cookie_i2v_9s` | 27 | 9 | 1 / 2 / 3 |
| `macaron_cookie_i2v_10s` | 30 | 10 | 1 / 2 / 3 |
| `macaron_cookie_i2v_11s` | 36 | 12 | 2 / 3 |
| `macaron_cookie_i2v_12s` | 42 | 14 | 2 / 3 |
| `macaron_cookie_i2v_13s` | 48 | 16 | 2 / 3 |
| `macaron_cookie_i2v_14s` | 54 | 18 | 2 / 3 |
| `macaron_cookie_i2v_15s` | 60 | 20 | 2 / 3 |
| `macaron_cookie_i2v_fl_3s` | 9 | 3 | 1 / 2 / 3 |
| `macaron_cookie_i2v_fl_4s` | 12 | 4 | 1 / 2 / 3 |
| `macaron_cookie_i2v_fl_5s` | 15 | 5 | 1 / 2 / 3 |
| `macaron_cookie_i2v_fl_6s` | 18 | 6 | 1 / 2 / 3 |
| `macaron_cookie_i2v_fl_7s` | 21 | 7 | 1 / 2 / 3 |
| `macaron_cookie_i2v_fl_8s` | 24 | 8 | 1 / 2 / 3 |
| `macaron_cookie_i2v_fl_9s` | 27 | 9 | 1 / 2 / 3 |
| `macaron_cookie_i2v_fl_10s` | 30 | 10 | 1 / 2 / 3 |
| `macaron_cookie_r2v_3s` | 9 | 3 | 1 / 2 / 3 |
| `macaron_cookie_r2v_4s` | 12 | 4 | 1 / 2 / 3 |
| `macaron_cookie_r2v_5s` | 15 | 5 | 1 / 2 / 3 |
| `macaron_cookie_r2v_6s` | 18 | 6 | 1 / 2 / 3 |
| `macaron_cookie_r2v_7s` | 21 | 7 | 1 / 2 / 3 |
| `macaron_cookie_r2v_8s` | 24 | 8 | 1 / 2 / 3 |
| `macaron_cookie_r2v_9s` | 27 | 9 | 1 / 2 / 3 |
| `macaron_cookie_r2v_10s` | 30 | 10 | 1 / 2 / 3 |
| `macaron_cookie_r2v_11s` | 36 | 12 | 2 / 3 |
| `macaron_cookie_r2v_12s` | 42 | 14 | 2 / 3 |
| `macaron_cookie_r2v_13s` | 48 | 16 | 2 / 3 |
| `macaron_cookie_r2v_14s` | 54 | 18 | 2 / 3 |
| `macaron_cookie_r2v_15s` | 60 | 20 | 2 / 3 |
| `macaron_cookie_extend_3s` | 9 | 3 | 2 / 3 |
| `macaron_cookie_extend_4s` | 12 | 4 | 2 / 3 |
| `macaron_cookie_extend_5s` | 15 | 5 | 2 / 3 |
| `macaron_cookie_extend_6s` | 18 | 6 | 2 / 3 |
| `macaron_cookie_extend_7s` | 21 | 7 | 2 / 3 |
| `macaron_cookie_extend_8s` | 24 | 8 | 2 / 3 |
| `macaron_cookie_extend_9s` | 27 | 9 | 2 / 3 |
| `macaron_cookie_extend_10s` | 30 | 10 | 2 / 3 |
| `macaron_cookie_edit` | 0 | 0 | 1 / 2 / 3 |

</details>

### 9.2 Omni 1.1 Flash

34 key, N ∈ {4, 6, 8, 10}, tất cả có trong registry. **Mỗi chế độ một key** — Google từ chối key t2v ở endpoint
i2v/r2v/fl, backend chặn trước bằng `MODEL_MODE_MISMATCH` ([§4.1](#41-post-videosgenerate)).

| Chế độ | Key 720p | Key 360p | Credit 720p (N = 4 · 6 · 8 · 10) | Credit 360p |
|---|---|---|---|---|
| Text → Video | `abra_t2v_{N}s` | `abra_t2v_{N}s_360p` | 7 · 10 · 12 · 15 | 4 · 5 · 6 · 7 |
| Image → Video | `abra_i2v_{N}s` | `abra_i2v_{N}s_360p` | 7 · 10 · 12 · 15 | 4 · 5 · 6 · 7 |
| First + Last | `omni_flash_i2v_{N}s_first_last` | `omni_flash_i2v_{N}s_first_last_360p` | 7 · 10 · 12 · 15 | 4 · 5 · 6 · 7 |
| Reference → Video | `abra_r2v_{N}s` | `abra_r2v_{N}s_360p` | 7 · 10 · 12 · 15 | 4 · 5 · 6 · 7 |
| Edit (V2V) | `abra_edit` | `abra_edit_360p` | 20 | 10 |

Credit theo catalog Flow, giống nhau ở cả 3 tier. Đã kiểm chứng `abra_r2v_10s` + ảnh tham chiếu → `200` (2026-11-06).

### 9.3 Veo 3.1

| Dòng | t2v | i2v | first+last | r2v |
|---|---|---|---|---|
| Fast (Ultra) | `veo_3_1_t2v_fast_ultra`, `_portrait_ultra` | `veo_3_1_i2v_s_fast_ultra`, `_portrait_ultra` | `veo_3_1_i2v_s_fast_ultra_fl`, `_portrait_ultra_fl` | `veo_3_1_r2v_fast_landscape_ultra`, `_portrait_ultra` |
| Fast (Pro) | `veo_3_1_t2v_fast`, `_portrait` | `veo_3_1_i2v_s_fast`, `_portrait` | `veo_3_1_i2v_s_fast_fl`, `_portrait_fl` | `veo_3_1_r2v_fast_landscape`, `_portrait` |
| Fast 4 s / 6 s | `veo_3_1_t2v_fast_4s` / `_6s` | `veo_3_1_i2v_s_fast_4s` / `_6s` | `..._4s_fl` / `..._6s_fl` | – |
| Lite | `veo_3_1_t2v_lite` (+ `_4s`, `_6s`) | `veo_3_1_i2v_s_lite` (+ `_4s`, `_6s`) | `veo_3_1_i2v_s_lite_fl`, `veo_3_1_interpolation_lite` | `veo_3_1_r2v_lite`, `veo_3_1_r2v_lite_landscape` |
| Lite [Low] (0 credit) | `veo_3_1_t2v_lite_low_priority` (+ `_4s_`, `_6s_`) | `veo_3_1_i2v_s_lite_low_priority` | `veo_3_1_i2v_s_lite_low_priority_fl` | `veo_3_1_r2v_lite_low_priority_landscape` |
| Quality | `veo_3_1_t2v`, `_portrait`, `_quality_4s`, `_quality_6s` | `veo_3_1_i2v_s`, `_portrait`, `_quality_4s`, `_quality_6s` | `veo_3_1_i2v_s_fl`, `_portrait_fl`, `..._4s_fl`, `..._6s_fl` | – |

Hậu tố `_ultra`: tài khoản Ultra (tier 2) **phải** dùng bản `_ultra`, tài khoản Pro (tier 1) **không** được dùng.
Backend không tự đổi — chọn key theo tier (`POST /credits` → `userPaygateTier`).

### 9.4 Upscale

| Key | Endpoint | Credit |
|---|---|---|
| `veo_3_1_upsampler_1080p` | `/videos/upscale` | 0 |
| `veo_3_1_upsampler_4k` | `/videos/upscale` | 50 |
| `UPSAMPLE_IMAGE_RESOLUTION_2K` / `_4K` | `/images/upscale` | theo Flow |

---

## 10. Voice (`referenceAudio`)

- Chỉ áp dụng mode **r2v** và **edit**; mode khác bỏ qua.
- Giá trị = **tên voice preset** (chữ thường), backend gửi `referenceAudio: [{"mediaId": "<tên>"}]`.
- Tên sai → Google `404` → backend trả `404 VOICE_NOT_FOUND`.
- Viết lời thoại trong `promptText`, vd `She says: "Hello, welcome to our channel."`.
- **Không có upload file audio.** UI Flow chỉ cho chọn ảnh/video (`.png .jpg .jpeg .webp .gif .heif .heic .mp4 .m4v .mov .3gp .avi`);
  endpoint audio của Google tồn tại nhưng không dùng được (đã thử WAV/MP3/M4A ngày 2026-11-10).
  Voice tùy chỉnh trên UI = preset + mô tả đặc điểm, lưu thành "giọng nói mới" — chưa hỗ trợ qua API.

| Voice | Mô tả | Voice | Mô tả |
|---|---|---|---|
| `achernar` | Female, soft, high pitch | `kore` | Female, firm, mid pitch |
| `achird` | Male, friendly, mid pitch | `laomedeia` | Female, upbeat, mid-high pitch |
| `algenib` | Male, gravelly, low pitch | `leda` | Female, youthful, mid-high pitch |
| `algieba` | Male, easy-going, mid-low pitch | `orus` | Male, firm, mid-low pitch |
| `alnilam` | Male, firm, mid-low pitch | `puck` | Male, upbeat, mid pitch |
| `aoede` | Female, breezy, mid pitch | `pulcherrima` | Ungendered, forward, mid-high pitch |
| `autonoe` | Female, bright, mid pitch | `rasalgethi` | Male, informative, mid pitch |
| `callirrhoe` | Female, easy-going, mid pitch | `sadachbia` | Male, lively, low pitch |
| `charon` | Male, informative, lower pitch | `sadaltager` | Male, knowledgeable, mid pitch |
| `despina` | Female, smooth, mid pitch | `schedar` | Male, even, mid-low pitch |
| `enceladus` | Male, breathy, lower pitch | `sulafat` | Female, warm, mid pitch |
| `erinome` | Female, clear, mid pitch | `umbriel` | Male, smooth, lower pitch |
| `fenrir` | Male, excitable, younger pitch | `vindemiatrix` | Female, gentle, mid pitch |
| `gacrux` | Female, mature, mid pitch | `zephyr` | Female, bright, mid-high pitch |
| `iapetus` | Male, clear, mid-low pitch | `zubenelgenubi` | Male, casual, mid-low pitch |

---

## 11. Mã lỗi

Dạng chung: `{"detail": {"success": false, "error": "<MÃ>", "message": "...", ...}}`.

### Validate (trả trước khi gọi Google, không tốn credit)

| HTTP | `error` | Khi nào |
|---|---|---|
| 400 | `INVALID_PROMPT` | `promptText` rỗng (video: trừ edit; ảnh: luôn) |
| 400 | `UNKNOWN_MODE` | `mode` không hợp lệ (`valid[]` liệt kê mode hợp lệ) |
| 400 | `UNKNOWN_IMAGE_MODEL` | `imageModel` không có trong registry |
| 400 | `UNKNOWN_VIDEO_MODEL` | `/videos/upscale`: `videoModelKey` không có trong registry |
| 400 | `WRONG_ENDPOINT` | key upsample gửi vào `/videos/generate` |
| 400 | `NOT_UPSAMPLE_MODEL` | key không phải upsample gửi vào `/videos/upscale` |
| 400 | `MISSING_START_IMAGE` / `MISSING_FRAMES` / `MISSING_REFERENCE_IMAGES` / `MISSING_SOURCE_VIDEO` | Thiếu input theo mode ([§4.1](#41-post-videosgenerate)) |
| 400 | `MISSING_MEDIA_IDS` | `/videos/status` không có id |
| 400 | `MISSING_IMAGE_DATA` | `/images/upload` thiếu ảnh |
| 400 | `MISSING_COOKIE` | `/media/signed-url` thiếu cookie |
| 400 | `INVALID_PAYGATE_TIER` | `paygateTier` sai |
| 400 | `MODEL_MODE_MISMATCH` | Key t2v của Omni gửi kèm ảnh / video mà không có `mode` — dùng `suggestedModel` |
| 400 | `INVALID_IMAGE_BASE64` / `INVALID_VIDEO_BASE64` | base64 ảnh / video không giải mã được |
| 400 | `NOT_AN_IMAGE` / `DOWNLOAD_TOO_LARGE` / `DOWNLOAD_FAILED` | Không phải ảnh / vượt 10 MB (ảnh), 200 MB (video) / không tải được URL |
| 401 | `CREDENTIALS_MISSING` | Có `projectId` mà thiếu `accessToken`, hoặc không có session |

### Upload media đầu vào

| HTTP | `error` | Khi nào |
|---|---|---|
| 400 | `VIDEO_UPLOAD_FAILED` | Google không xử lý được video nguồn vừa upload (FAILED / BLOCKED) |
| 504 | `VIDEO_UPLOAD_NOT_READY` | Video nguồn chưa sẵn sàng sau 120 s — gửi lại bằng `videoMediaId` trong lỗi, không cần upload lại |
| 500 | `VIDEO_UPLOAD_NO_ID` | Upload video xong nhưng Google không trả mediaId |
| 502 | `UPLOAD_NO_MEDIA_ID` | Upload ảnh xong nhưng Google không trả mediaId |
| theo Google | `UPLOAD_FAILED` | Upload ảnh lỗi; `detail.image` có `mimeType`, `sizeBytes` |

### Từ Google

| HTTP | `error` | Ý nghĩa / cách xử lý |
|---|---|---|
| 400 | `INVALID_ARGUMENT` | Payload Google không nhận — thường là key sai chế độ khi client tự ép `mode` (vd `mode: "i2v"` với key t2v) |
| 401 | `UNAUTHENTICATED` | `accessToken` hết hạn → lấy token mới |
| 403 | `PUBLIC_ERROR_UNUSUAL_ACTIVITY*` | reCAPTCHA bị từ chối — thử lại sau |
| 403 / 404 | `MODEL_NOT_AVAILABLE` | Tài khoản chưa được dùng model / mode này; `alternatives[]` gợi ý key cùng mode, `googleError` = lỗi gốc |
| 404 | `MEDIA_NOT_FOUND` | **Từ 1.9.0.** Ảnh/video đầu vào không thuộc tài khoản này (upload bằng tài khoản khác, hoặc đã xoá); `missingMediaIds[]` = các ID lỗi → upload lại bằng chính `accessToken` tạo video |
| 404 | `VOICE_NOT_FOUND` | Có `referenceAudio` mà Google 404 — thường là tên voice sai; bỏ `referenceAudio` vẫn 404 thì là do model |
| 409 | (upscale) | Đã có upscale đang chạy → backend tự trả `alreadyInProgress: true` |
| 429 | `PUBLIC_ERROR_USER_REQUESTS_THROTTLED` | Tài khoản bị giới hạn **upload** — chuyển cả job (upload + tạo) sang tài khoản khác, hoặc truyền `*MediaId` có sẵn của **chính tài khoản này** (vd ảnh tạo bằng `/images/generate`) |
| 429 | `PUBLIC_ERROR_USER_QUOTA_REACHED` | Tài khoản hết quota tạo — đổi tài khoản hoặc chờ quota hồi |
| 429 | `PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC` | Mặc định trả lỗi **ngay** ("chờ 20s") — client chờ 10–20 s rồi gửi lại. Instance bật `FC_KEY_RETRY_COUNT` > 1 thì tự mint key mới và gửi lại (cách `FC_KEY_RETRY_DELAY_S` giây) với lệnh tạo video / ảnh |
| 429 | `ACCOUNT_COOLDOWN` | **Từ 1.6.0.** Project bị Google từ chối liên tục (3 lần 403 `UNUSUAL_ACTIVITY` / 429 `TOO_MUCH_TRAFFIC` trong 5 phút) → FlowCore tạm ngừng nhận lệnh tạo / upscale của project đó **30 phút** (không mint, không gọi Google). Header `Retry-After` và `detail.retryAfterS` = số giây còn lại. **Đừng gửi lại sớm — dùng tài khoản khác**; poll status / upload vẫn chạy bình thường |
| 502 | `GOOGLE_TIMEOUT` / `GOOGLE_CONNECTION_ERROR` | Không gọi được Google (quá giờ / lỗi kết nối) sau khi đã thử lại — gửi lại sau |
| 503 | `RECAPTCHA_MINT_FAILED` / `FLOW_NOT_LOGGED_IN` / `CHROME_NOT_RUNNING` / `CHROME_RENDERER_HUNG` | Lỗi phía instance (Chrome mint) — báo quản trị |

`error` của lỗi Google = `reason` Google trả (vd `PUBLIC_ERROR_*`), không có thì là status (`INVALID_ARGUMENT`,
`NOT_FOUND`, …). Kèm theo: `statusCode`, `step` (bước lỗi, vd `video:batchAsyncGenerateVideoText`, `uploadImage`),
`googleStatus`, `googleMessage`, `attempts`.

### Meta / task

| HTTP | `error` | Khi nào |
|---|---|---|
| theo Google | `CREDITS_FAILED` | `/credits` lỗi |
| theo Google | `GET_MEDIA_FAILED` | `GET /media/{mediaId}` lỗi |
| 404 | `UNKNOWN_TASK_OPERATION` / `TASK_NOT_FOUND` | Xem [§7](#7-task-bất-đồng-bộ) |
| 503 | `TOO_MANY_TASKS` | Instance đang giữ 5000 task |

---

## 12. Lưu ý vận hành

- **Thời gian**: submit ~5–10 s; video 360p ngắn xong ~30 s, 720p 12–15 s ~55 s, extend ~30–50 s.
- **Credit** bị trừ khi Google nhận job (response có `remainingCredits`); lỗi validate và poll không tốn credit.
- **Project đúng**: luôn lưu `projectId` trả về và gửi kèm khi poll / edit / extend / upscale.
- **Rollout**: Omni 1.2 bật theo từng tài khoản. Kiểm tra nhanh: tạo một video `macaron_cookie_t2v_3s_360p` (3 credit) —
  `404 MODEL_NOT_AVAILABLE` nghĩa là tài khoản chưa có.
- **Upload bị chặn** (429 khi upload ảnh): t2v và mọi lệnh dùng `*MediaId` vẫn chạy.
- **Instance chạy bản nào**: `GET /api/health` → `version`. Từ **1.4.0** có đủ tính năng trong tài liệu này (Omni 1.2, extend, `/voices`, `MODEL_MODE_MISMATCH`). Bản `1.3.1` triển khai trước 2026-11-13 có thể đã có một phần — kiểm tra `GET /voices` (`404` = bản cũ).
- **Proxy**: mỗi instance có thể chạy sau proxy riêng (cấu hình trong FlowCaptcha Manager) — trong suốt với client.
