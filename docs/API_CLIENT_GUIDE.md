# FlowCaptchaPT API Client Guide (v1.3.1)

> Base URL: `http://<server>:<port>`

---

## Health Check

```
GET /api/health
```

```json
{"status": "ok", "version": "1.3.1", "uptime": "2h15m30s", "uptime_seconds": 8130}
```

---

## Video Generation

### Endpoint

```
POST /api/flow/videos/generate
```

Một endpoint duy nhất cho tất cả mode tạo video.

### Modes

| Mode | Điều kiện | Google Endpoint |
|------|-----------|-----------------|
| **T2V** (Text-to-Video) | Không có image/video reference | `batchAsyncGenerateVideoText` |
| **I2V** (Image-to-Video) | `startImageBase64` | `batchAsyncGenerateVideoStartImage` |
| **I2V-FL** (First-Last Frame) | `startImageBase64` + `endImageBase64` | `batchAsyncGenerateVideoStartAndEndImage` |
| **R2V** (Reference Images) | `referenceImages` (chỉ ảnh) | `batchAsyncGenerateVideoReferenceImages` |
| **Edit Video** | `referenceVideos` (1 video) ± `referenceImages` | `batchAsyncGenerateVideoEditVideo` |

### Models

| Model Key | Tên | Ghi chú |
|-----------|-----|---------|
| `veo_3_1_t2v_fast_4s` | Veo 3.1 Fast 4s | Default, T2V/I2V/R2V |
| `veo_3_1_generate` | Veo 3.1 | Chất lượng cao hơn |
| `abra_r2v_10s` | Omni Flash R2V 10s | R2V 10 giây |
| `abra_edit` | Omni Flash Edit | **Bắt buộc** khi có `referenceVideos` |

### Aspect Ratios

| Giá trị | Tỷ lệ |
|---------|--------|
| `VIDEO_ASPECT_RATIO_LANDSCAPE` | 16:9 (default) |
| `VIDEO_ASPECT_RATIO_PORTRAIT` | 9:16 |

---

### 1. T2V — Text to Video

```json
POST /api/flow/videos/generate
{
  "promptText": "A golden sunset over the ocean, waves crashing on sandy beach",
  "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
  "videoModelKey": "veo_3_1_t2v_fast_4s",
  "accessToken": "ya29.xxx",
  "projectId": "uuid-here"
}
```

### 2. I2V — Image to Video

```json
{
  "promptText": "Make this scene come alive with gentle wind",
  "aspectRatio": "VIDEO_ASPECT_RATIO_LANDSCAPE",
  "startImageBase64": "<base64_encoded_image>",
  "startImageMimeType": "image/jpeg",
  "accessToken": "ya29.xxx",
  "projectId": "uuid-here"
}
```

### 3. I2V-FL — First & Last Frame

```json
{
  "promptText": "Smooth cinematic transition between two scenes",
  "startImageBase64": "<base64_first_frame>",
  "endImageBase64": "<base64_last_frame>",
  "accessToken": "ya29.xxx",
  "projectId": "uuid-here"
}
```

### 4. R2V — Reference Images (ảnh tham chiếu)

```json
{
  "promptText": "A person dancing gracefully in a studio",
  "videoModelKey": "abra_r2v_10s",
  "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
  "referenceImages": [
    {
      "base64": "<base64_image_1>",
      "mimeType": "image/jpeg",
      "aspectRatio": "IMAGE_ASPECT_RATIO_PORTRAIT"
    },
    {
      "base64": "<base64_image_2>",
      "mimeType": "image/png",
      "aspectRatio": "IMAGE_ASPECT_RATIO_LANDSCAPE"
    }
  ],
  "referenceAudio": "zephyr",
  "accessToken": "ya29.xxx",
  "projectId": "uuid-here"
}
```

### 5. Edit Video — Chỉnh sửa video (Omni Flash)

**Bắt buộc `videoModelKey: "abra_edit"`** — model khác sẽ trả lỗi 400.

```json
{
  "promptText": "Transform the sunset into a snowy winter wonderland",
  "videoModelKey": "abra_edit",
  "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
  "referenceVideos": [
    {
      "base64": "<base64_encoded_video>",
      "mimeType": "video/mp4"
    }
  ],
  "referenceImages": [
    {
      "base64": "<base64_style_reference>",
      "mimeType": "image/jpeg",
      "aspectRatio": "IMAGE_ASPECT_RATIO_PORTRAIT"
    }
  ],
  "referenceAudio": "zephyr",
  "startFrameIndex": 0,
  "endFrameIndex": 240,
  "accessToken": "ya29.xxx",
  "projectId": "uuid-here"
}
```

**Lưu ý:**
- `referenceVideos`: tối đa **1 video**, base64 encoded
- `referenceImages`: optional, ảnh style tham chiếu (0-3)
- `startFrameIndex` / `endFrameIndex`: phạm vi frame cần edit (0 = từ đầu, 240 = toàn bộ 4s@60fps)
- Server tự upload video qua Google resumable upload, không cần gọi `/videos/upload` riêng

### Response (tất cả mode)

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
      "model": "abra_edit",
      "seed": 0,
      "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
      "length": "10s"
    }
  ],
  "remainingCredits": 20040
}
```

---

## Poll Video Status

```
POST /api/flow/videos/status
```

```json
{
  "accessToken": "ya29.xxx",
  "projectId": "uuid-here",
  "operations": [
    {
      "operationName": "d24dc391-fe47-4226-9f8f-1e5c6bddc11d",
      "sceneId": ""
    }
  ]
}
```

### Response — Đang xử lý

```json
{
  "success": true,
  "completed": false,
  "operations": [
    {
      "status": "MEDIA_GENERATION_STATUS_ACTIVE",
      "operationName": "d24dc391-...",
      "sceneId": "",
      "mediaGenerationId": null
    }
  ]
}
```

### Response — Hoàn thành

```json
{
  "success": true,
  "completed": true,
  "operations": [
    {
      "status": "MEDIA_GENERATION_STATUS_SUCCESSFUL",
      "operationName": "d24dc391-...",
      "video": {
        "fifeUrl": "https://flow-content.google/video/d24dc391-...&Signature=xxx",
        "mediaId": "d24dc391-...",
        "seed": 0,
        "prompt": "Transform the sunset...",
        "model": "abra_edit",
        "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT"
      }
    }
  ],
  "remainingCredits": 20040
}
```

**`fifeUrl`** là link download video (có hạn expire).

### Status Values

| Status | Ý nghĩa |
|--------|---------|
| `MEDIA_GENERATION_STATUS_SCHEDULED` | Đã nhận, đang xếp hàng |
| `MEDIA_GENERATION_STATUS_ACTIVE` | Đang render |
| `MEDIA_GENERATION_STATUS_SUCCESSFUL` | Hoàn thành |
| `MEDIA_GENERATION_STATUS_FAILED` | Thất bại |
| `MEDIA_GENERATION_STATUS_FILTERED` | Bị lọc nội dung |

**Polling strategy:** Poll mỗi 10-20s. T2V ~30s, Edit Video ~3-5 phút.

---

## Image Generation

```
POST /api/flow/images/generate
```

```json
{
  "promptText": "A cute cat wearing a tiny hat",
  "aspectRatio": "IMAGE_ASPECT_RATIO_SQUARE",
  "imageModel": "GEM_PIX_2",
  "accessToken": "ya29.xxx",
  "projectId": "uuid-here"
}
```

### Image Aspect Ratios

| Giá trị | Tỷ lệ |
|---------|--------|
| `IMAGE_ASPECT_RATIO_SQUARE` | 1:1 (default) |
| `IMAGE_ASPECT_RATIO_LANDSCAPE` | 16:9 |
| `IMAGE_ASPECT_RATIO_PORTRAIT` | 9:16 |

### Image với Reference (I2I)

```json
{
  "promptText": "Transform to watercolor painting style",
  "referenceImages": [
    {
      "base64": "<base64_image>",
      "mimeType": "image/jpeg"
    }
  ],
  "accessToken": "ya29.xxx",
  "projectId": "uuid-here"
}
```

---

## Video Upscale

```
POST /api/flow/videos/upscale
```

```json
{
  "videoMediaId": "d24dc391-...",
  "resolution": "VIDEO_RESOLUTION_1080P",
  "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
  "accessToken": "ya29.xxx",
  "projectId": "uuid-here"
}
```

---

## Error Codes

| Code | HTTP | Ý nghĩa |
|------|------|---------|
| `CREDENTIALS_MISSING` | 401 | Không có accessToken + không có session |
| `INVALID_PROMPT` | 400 | promptText trống |
| `MODEL_NOT_SUPPORTED` | 400 | referenceVideos với model không phải Omni |
| `TOO_MANY_VIDEOS` | 400 | Gửi > 1 video trong referenceVideos |
| `INVALID_VIDEO_BASE64` | 400 | base64 video không decode được |
| `VIDEO_TOO_SMALL` | 400 | Video < 1KB sau decode |
| `VIDEO_UPLOAD_NO_ID` | 500 | Google không trả mediaId sau upload |
| `PUBLIC_ERROR_UNUSUAL_ACTIVITY` | 403 | IP bị flag, captcha score thấp |
| `PUBLIC_ERROR_QUOTA_EXCEEDED` | 403 | Hết credit |

### Error Response Format

```json
{
  "detail": {
    "success": false,
    "error": "MODEL_NOT_SUPPORTED",
    "message": "referenceVideos chỉ hỗ trợ Omni models: abra_edit. Model hiện tại 'veo_3_1_t2v_fast_4s' không hỗ trợ edit video.",
    "statusCode": 400
  }
}
```

---

## Python Client Example

```python
import requests
import base64
import time

SERVER = "http://45.32.38.125:9339"
TOKEN = "ya29.xxx"
PROJECT = "uuid-here"

# --- T2V ---
resp = requests.post(f"{SERVER}/api/flow/videos/generate", json={
    "promptText": "A cat playing piano",
    "aspectRatio": "VIDEO_ASPECT_RATIO_LANDSCAPE",
    "accessToken": TOKEN,
    "projectId": PROJECT,
})
data = resp.json()
op_name = data["operations"][0]["operationName"]
print(f"Operation: {op_name}")

# --- Poll status ---
while True:
    status_resp = requests.post(f"{SERVER}/api/flow/videos/status", json={
        "accessToken": TOKEN,
        "projectId": PROJECT,
        "operations": [{"operationName": op_name, "sceneId": ""}],
    })
    result = status_resp.json()
    op = result["operations"][0]
    print(f"Status: {op['status']}")

    if op["status"] == "MEDIA_GENERATION_STATUS_SUCCESSFUL":
        print(f"Video URL: {op['video']['fifeUrl']}")
        break
    elif op["status"] in ("MEDIA_GENERATION_STATUS_FAILED", "MEDIA_GENERATION_STATUS_FILTERED"):
        print("Failed!")
        break

    time.sleep(15)


# --- Edit Video ---
with open("input_video.mp4", "rb") as f:
    video_b64 = base64.b64encode(f.read()).decode()

resp = requests.post(f"{SERVER}/api/flow/videos/generate", json={
    "promptText": "Add rain and dramatic lightning to the scene",
    "videoModelKey": "abra_edit",
    "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
    "referenceVideos": [{"base64": video_b64, "mimeType": "video/mp4"}],
    "accessToken": TOKEN,
    "projectId": PROJECT,
})
print(resp.json())
```

---

## Timing Benchmarks

| Mode | Thời gian trung bình |
|------|---------------------|
| T2V (4s fast) | 20-40s |
| I2V | 30-60s |
| R2V | 40-90s |
| Edit Video (abra_edit) | 3-5 phút |
| Upscale 1080p | 2-4 phút |

## Credits

| Action | Cost |
|--------|------|
| T2V 4s | ~10 credits |
| Edit Video 10s | ~40 credits |
| Image | ~5 credits |
