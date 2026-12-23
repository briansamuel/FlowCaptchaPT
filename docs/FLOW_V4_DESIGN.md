# Flow API V4 — phân tích model / ratio / resolution / captcha

Nguồn: bundle Flow `m=wO1vlb` (build 20260929.10), registry V3 hiện tại, và đo thực tế
2026-09-30 → 10-01 trên instance 8900 (profile 02). Mục đích: chốt registry, quy tắc
suy luận và cơ chế captcha cho V4.

---

## 1. Model ảnh

### 1.1 Enum trong bundle (39 giá trị) và phần đã dùng được

| Nhóm | Key | Trạng thái |
|---|---|---|
| Nano Banana | `HARBOR_SEAL` (NB 2 Lite), `NARWHAL` (NB 2), `GEM_PIX_2` (NB Pro) | **đã đo, chạy OK cả tier free** |
| Upsample | `GEM_PIX_2_UPSAMPLE_2K`, `GEM_PIX_2_UPSAMPLE_4K` | dùng qua `/images/upscale` + `targetResolution` |
| Biến thể | `GEM_PIX`, `GEM_PIX_2_BOTTLE`, `GEM_PIX_2_GEOGENIE`, `*_VERTEX` (4), `GEM_PIX_PRO_VERTEX` | enum-only, Vertex/enterprise |
| Beluga | `BELUGA`, `BELUGA_THINKING_LOW/MED/HIGH` | enum-only, mới, chưa thử |
| Imagen | `IMAGEN_2*`, `IMAGEN_3*`, `IMAGEN_3_1`, `IMAGEN_3_5(_FAST)` | enum-only, legacy |
| Khác | `R2I`, `INSTRUCT_ECHOS_FINETUNED` | enum-only |

UI chỉ coi 11 key là "Nano Banana family" (`vpb` list): GEM_PIX_2, 4 bản VERTEX, NARWHAL,
HARBOR_SEAL, 4 bản BELUGA. V4 registry nên có trường `status: verified | enum_only` và
chỉ expose `verified` mặc định.

### 1.2 Tỉ lệ và kích thước đầu ra (đo thực tế)

| `imageAspectRatio` | Kích thước | Đo trên |
|---|---|---|
| `IMAGE_ASPECT_RATIO_LANDSCAPE` (16:9) | 1376×768 | GEM_PIX_2, NARWHAL, HARBOR_SEAL |
| `IMAGE_ASPECT_RATIO_PORTRAIT` (9:16) | 768×1376 | GEM_PIX_2, NARWHAL |
| `IMAGE_ASPECT_RATIO_SQUARE` (1:1) | 1024×1024 | GEM_PIX_2, HARBOR_SEAL |
| `IMAGE_ASPECT_RATIO_LANDSCAPE_FOUR_THREE` (4:3) | 1200×896 | HARBOR_SEAL |
| `IMAGE_ASPECT_RATIO_PORTRAIT_THREE_FOUR` (3:4) | 896×1200 | HARBOR_SEAL |

Kích thước không phụ thuộc model (3 model cho cùng 1376×768). Độ phân giải gốc = "1K"
theo cách UI gọi; nâng cấp qua upsample `2K` / `4K` (UI picker: 1K → không làm gì,
2K → `rs:1`, 4K → `rs:2`).

Thời gian trung bình: GEM_PIX_2 ≈ 25 s, NARWHAL ≈ 27 s, HARBOR_SEAL ≈ 11 s.
Tier free (`PAYGATE_TIER_NOT_PAID`, `G1_FREEMIUM`) vẫn tạo được GEM_PIX_2 (có watermark).

---

## 2. Model video

### 2.1 Key không nằm trong bundle

Bundle không chứa chuỗi `veo_*` / `abra_*`; UI nhận catalog từ server theo user.
Vì vậy V4 **không thể tự khám phá** model, phải giữ registry tay + probe. Các key đã
thấy trong capture thật (UI của tài khoản tier 2 / Ultra):

```
abra_t2v_{4s,6s,8s,10s}   abra_r2v_10s   abra_edit
veo_3_1_t2v[_fast|_quality|_lite][_portrait][_ultra][_low_priority][_{4s,8s}]
veo_3_1_i2v_s[_fast|_quality|_lite][_portrait][_ultra][_low_priority][_fl]
veo_3_1_r2v[_fast|_lite][_landscape|_portrait][_ultra][_low_priority]
veo_3_1_upsampler_{1080p,4k}
```

Ngữ pháp key (dùng để parse thay vì liệt kê):

```
<family>_<mode>[_s][_tier][_orient][_ultra][_low_priority][_fl][_<N>s]
family = abra | veo_3_1        mode = t2v | i2v | r2v | edit | upsampler
tier   = fast | quality | lite orient = portrait | landscape
```

- `_fl` → first+last frame (chỉ i2v).
- `_<N>s` → độ dài; Google **chấp nhận** `veo_3_1_t2v_fast_4s` (đo 09-30, trả `length: "4s"`),
  dù registry V3 không có key này. abra: 4/6/8/10 s. Veo fast: 4 s, 8 s. Veo quality: 8 s.
- `_ultra` là tên thật phía Google của bản `fast`; tên không `_ultra` trả 403 → V3 đã alias.
- `_low_priority` → cần gói Ultra, tier 2 trả 403/404. `i2v_s_lite`, `i2v_s_lite_fl` → tier 2 trả 404.

### 2.2 Tỉ lệ

Chỉ hai giá trị: `VIDEO_ASPECT_RATIO_LANDSCAPE`, `VIDEO_ASPECT_RATIO_PORTRAIT`.
Với Veo, hướng đã nằm trong key (`_portrait`); abra dùng chung key cho cả hai. V4: suy
aspect từ key nếu có, từ chối khi client gửi aspect mâu thuẫn với key.

### 2.3 Độ phân giải

| Enum | Ở đâu |
|---|---|
| `VIDEO_RESOLUTION_720P` | mặc định khi generate (UI map 1 → "720p") |
| `VIDEO_RESOLUTION_1080P` | `upsampler_1080p` (0 credit) |
| `VIDEO_RESOLUTION_4K` | `upsampler_4k` (50 credit) |

UI mở upgrade dialog `PINHOLE_UPGRADE_ORIGIN = VIDEO_RESOLUTION_1080P/4K` khi user chọn
độ phân giải cao hơn tier cho phép → 1080p/4K là quyền theo tier, không phải tham số
generate. V4 giữ hai bước: generate (720p) → upsample.

Endpoint theo mode (không đổi so với V3): `batchAsyncGenerateVideoText / StartImage /
StartAndEndImage / ReferenceImages / EditVideo / UpsampleVideo`. Trạng thái:
`SCHEDULED → ACTIVE → SUCCESSFUL | FAILED`, poll 10 s, fast 4 s xong sau ≈ 40 s.

---

## 3. Tier tài khoản

`PAYGATE_TIER_{UNSPECIFIED, ZERO, ONE, TIER1P5, TWO, GEMNOVA, NOT_PAID,
UNSUBSCRIBED_WITH_CREDITS, EXEMPT}`; `SERVICE_TIER_{ENTRY, INTERMEDIATE, ADVANCED}`.
`/credits` trả `userPaygateTier`, `sku`, `serviceTier`, `credits`, `refreshTime`.

V3 hardcode `userPaygateTier: PAYGATE_TIER_TWO` trong clientContext cho mọi tài khoản.
V4: gọi `/credits` khi đăng ký session, cache tier, đưa đúng tier vào clientContext và
dùng tier để lọc `/models` (ẩn `_low_priority`, `_lite i2v` với tier < Ultra).

---

## 4. Mã lỗi (69 giá trị) → lớp xử lý V4

| Lớp | Mã | `retryable` |
|---|---|---|
| captcha / abuse | 49 UNUSUAL_ACTIVITY, 50 …_TOO_MUCH_TRAFFIC, 61 REPUTATIONAL | 50: cooldown theo (account, profile); 49: không |
| throttle | 3 USER_REQUESTS_THROTTLED, 4 HIGH_TRAFFIC, 5 MODEL_DISABLED_DUE_TO_TRAFFIC, 28 MODEL_OVERLOADED, 51 CONCURRENT_LIMIT_REACHED, 9 GENERATION_ALREADY_IN_PROGRESS | có, backoff |
| quota | 2, 32, 34 (upgradeable), 48 WORKSPACE, 70/71 VERTEX | không, báo credit |
| access | 11 MODEL_ACCESS_DENIED, 45 REGION, 46 USER_MINOR, 65/66/67/74 enterprise | không |
| safety | 1, 8, 12–25, 33, 41, 43, 47, 68, 73 | không, trả lý do |
| input | 7 NON_ENGLISH, 26 FORMAT, 31 TOO_LARGE, 44 TOO_SMALL, 55 DURATION | không, 400 |
| infra | 27 TIMED_OUT, 35, 42, 54, 58, 72 | có, 1–2 lần |

UI chỉ hiển thị thông báo, không retry tự động với bất kỳ mã nào ở trên.

---

## 5. Captcha cho V4

Sự thật đã đo (xem memory `flow-429-*`):

- Token = `execute(sitekey, {action})` bản gốc, action theo thao tác:
  `IMAGE_GENERATION`, `VIDEO_GENERATION`, `UPLOAD_IMAGE`, `AUDIO_GENERATION`
  (UI mint cả cho upload; REST upload của mình đang không gửi token và vẫn chạy).
- Token gắn với **trình duyệt mint** (header), không gắn với tài khoản gọi API.
- 429/50 chấm theo **hai chiều**: tài khoản Bearer **và** profile mint. Cùng tài khoản
  cùng phút: profile 02 → 6/6 OK, profile 06 → 429 sau 70 key. Hồi sau ≈ 2 h im lặng.
- Retry 70 key trên profile đã dính = 420 mint / 15 phút, làm profile chết cho mọi client.

Thiết kế:

```
KeyBroker
  minters: {minter_id: {cdp_port, headers, rate_limiter(≤4/min), queue(maxsize 2, ttl 90s)}}
  take(action, minter_id) -> Key{token, minter_id, headers, minted_at}

Generate(account, req):
  key = broker.take(action, minter=pick_healthy())
  r = google(req, key)                     # header đi cùng key
  if r != 429/50: return r
  probe: tối đa 3 key cùng minter, delay 5 s; mỗi lần 429 < 2 s → dừng sớm
  switch: 1 key ở minter khác (nếu có)
    200 → mark minter cũ cooldown 30 min
    429 → mark account cooldown (30 min → x2 → max 2 h), trả 429 + Retry-After
```

- Không pool, không premint quá 2; mint sát lúc gửi.
- `key_retry_count` mặc định 0; trần 3.
- `/v4/captcha/health` trả trạng thái từng minter (429 gần nhất, mint/phút, cooldown).

---

## 6. Hình dạng API V4 (đề xuất)

| Endpoint | Ghi chú |
|---|---|
| `POST /v4/sessions` | `accessToken`, `cookies?`, `projectId` → trả `tier`, `credits`, `sessionId` |
| `GET /v4/models?type=image\|video` | lọc theo tier của session; kèm `verified`, `credits`, `lengths`, `aspects` |
| `POST /v4/images` | `model`, `aspect` (enum 5), `prompt`, `refs[]`, `count ≤ 4`, `seed` → media[] + dimensions |
| `POST /v4/images/{id}/upscale` | `resolution: 2K\|4K` |
| `POST /v4/videos` | `model` (key đầy đủ), `inputs{start,end,refs,video}`, `length?`, `aspect?` → suy từ key, 400 nếu mâu thuẫn |
| `GET /v4/videos/{id}` | status; hỗ trợ `?wait=60` long-poll hoặc webhook |
| `POST /v4/videos/{id}/upscale` | `resolution: 1080P\|4K` |
| `GET /v4/media/{id}/url` | cần `cookies` trong session (signed-url); Bearer đơn thuần không đủ |
| `GET /v4/captcha/health` | trạng thái minter |

Envelope lỗi: `{code, googleError, retryable, retryAfterS, scope: account|profile|model}`.
Idempotency-Key trên POST tạo media để client retry an toàn.

Transport: REST Bearer (labs.google) là chính; batchexecute (cookie Google, sống lâu hơn,
không cần labs.google) là phương án dự phòng đã chứng minh chạy được cho ảnh
(`generate_image_api.py`), chưa có cho video.

---

## 7. Việc còn phải đo trước khi code

1. Độ dài Veo: thử `_6s`, `_10s`, `quality_4s` → lập bảng `lengths` theo model.
2. Độ phân giải video generate thật sự (720p?) — đọc `dimensions` từ `/videos/status`.
3. BELUGA*, IMAGEN_3_5: có gọi được qua REST không, tier nào.
4. `UPLOAD_IMAGE` có bắt buộc token không (hiện chạy được không token; có thể là lý do
   tài khoản bị chấm điểm thấp).
5. Video qua batchexecute (RPC id chưa biết).

---

## 8. Kết quả đo bổ sung 2026-10-01 (tài khoản 50 credit, tier 2, project 7bcc98c7, instance 8900)

### Model ảnh enum-only → tất cả 404 `Requested entity was not found`

`BELUGA`, `BELUGA_THINKING_LOW`, `IMAGEN_3_5`, `IMAGEN_3_5_FAST`, `IMAGEN_3_1`, `GEM_PIX`
(control `GEM_PIX_2` cùng đường, cùng phút → 200). Kết luận: chỉ 3 key Nano Banana dùng
được qua REST; registry V4 giữ 3 key này, phần còn lại đánh `enum_only`, không expose.

### Độ dài video theo key

| Key gửi | Kết quả | `length` trả về | Credit trừ |
|---|---|---|---|
| `abra_t2v_8s` | 200, xong 30 s | 8s | 12 |
| `veo_3_1_t2v_fast_4s` | 200, xong 30 s | 4s | 10 |
| `veo_3_1_t2v_fast_6s` | 200, xong ≤ 60 s | 6s | ≈5 (*) |
| `veo_3_1_t2v_fast_8s` | **404** (2 lần) | — | 0 |
| `veo_3_1_t2v_fast_10s` | **404** | — | 0 |
| `veo_3_1_t2v_lite` | 200, xong 40 s | 8s | 10 |
| `veo_3_1_t2v_fast` → alias `veo_3_1_t2v_fast_ultra` (V3) | **403 MODEL_ACCESS_DENIED** | — | 0 |

(*) suy từ chênh lệch `remainingCredits`, cần đo lại riêng.

Hệ quả cho V4:
- Veo fast có **4 s và 6 s**, không có 8/10 s. Lite cố định 8 s. abra 4/6/8/10 s.
- Bảng alias `_fast → _fast_ultra` của V3 **sai với tài khoản này**: `_ultra` bị 403 trong khi
  `_fast_4s` / `_fast_6s` chạy. V4 dùng dạng `<key>_<N>s` làm tên chuẩn, bỏ alias `_ultra`
  (giữ như fallback thử lần hai nếu `_<N>s` trả 404).
- Giá credit không khớp registry V3 (fast 4 s ghi 20, đo 10; hôm trước tài khoản khác trừ 20).
  V4 không hardcode credit: ghi `remainingCredits` trước/sau và báo về client.
- `/videos/status` không trả `dimensions` → độ phân giải thật vẫn chưa đo được bằng Bearer;
  cần cookie tài khoản (signed-url / `DTaVef`) để đọc metadata media.

### URL video với Bearer (đo 2026-10-01)

`video:batchCheckAsyncVideoGenerationStatus` dạng `media` trả đủ metadata nhưng **không có
URL**: `video.generatedVideo{seed,prompt,model,aspectRatio,isLooped}`, `video.dimensions.length`,
`mediaMetadata.requestData.videoGenerationRequestData.videoModelControlInput.videoResolution`
(= `VIDEO_RESOLUTION_720P` cho cả Veo fast/lite và abra), `mediaBlobSize` (4 s ≈ 2.9 MB,
6 s ≈ 4.9 MB, 8 s ≈ 5.7 MB). Dạng `operations`, `GET /media/{id}`, `:download`,
`flowMedia:*` list/get, `flow-content.google/video/{id}` không chữ ký → 400/404/403.

UI đọc `fifeUrl` từ media object của batchexecute (`DTaVef`, cookie Google) hoặc
`labs.google/fx/api/trpc/media.getMediaUrlRedirect` (cookie labs.google). V4 bắt buộc
session có cookie để trả URL video; không có cookie → trả `mediaId` + hướng dẫn.
Ảnh thì REST trả `fifeUrl` ngay trong response generate, không cần cookie.

Ghi chú: `POST /projects/{id}:getProject` với Bearer trả 200 nhưng `projectId` khác (`b401336f…`,
`projectInfo: {}`) — có vẻ là project mặc định của tài khoản, không phải project yêu cầu.

### Nhận diện tài khoản từ Bearer (đo 2026-10-01)

`GET https://www.googleapis.com/oauth2/v3/tokeninfo?access_token=<ya29>` (hoặc `/oauth2/v3/userinfo`
với header Bearer) trả `email`, `sub`, `scope`, `expires_in`. Scope của token labs.google:
`email profile openid https://www.googleapis.com/auth/aisandbox`. V4 dùng bước này khi
`POST /v4/sessions` để: ghi `email` vào session, gắn cookie đúng tài khoản, báo `expires_in`.
Ví dụ: token của project 7bcc98c7 thuộc một tài khoản khác, không trùng 6 profile Chrome
trên máy → không có cookie cục bộ → không lấy được URL video (chỉ còn mediaId).

Project id "ảo": Google chấp nhận generate với projectId không thuộc tài khoản? Chưa rõ —
`:getProject` trả project khác, UI của mọi profile khác → `/404?reason=project`. Cần kiểm tra
bằng tài khoản chủ.
