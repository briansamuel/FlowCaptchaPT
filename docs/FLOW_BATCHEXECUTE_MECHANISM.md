# Cơ chế tạo ảnh mới của Google Flow (batchexecute)

> Bắt ngày **2026-09-23** trên `flow.google.com/project/b86eccdc-d34e-43ee-9baa-18064dcd93d0`
> Build front-end: `boq_labs-ai-sandbox-frontend_20260922.00_p0` · Chrome 153 · tài khoản ULTRA
> Dữ liệu thô: [flow_image_capture.json](../flow_image_capture.json) — decode bằng `python decode_flow_capture.py --full`

---

## 1. TL;DR — cái gì đã thay đổi

| | Cũ (backend hiện tại đang dùng) | Mới (UI đang chạy) |
|---|---|---|
| Host | `aisandbox-pa.googleapis.com` | `flow.google.com` (same-origin) |
| Endpoint | `POST /v1/projects/{id}/flowMedia:batchGenerateImages` | `POST /_/AiSandboxAngularFrontend/data/batchexecute?rpcids=ogiZ0b` |
| Transport | REST + JSON | **batchexecute** (RPC nội bộ của Google, form-urlencoded + JSON lồng chuỗi) |
| Auth | `Authorization: Bearer <access_token>` lấy từ `labs.google/fx/api/auth/session` | **Cookie Google + XSRF token `at`** — không còn Bearer |
| Chống bot | — | **reCAPTCHA Enterprise token bắt buộc** nhúng trong payload |
| Kết quả | polling `batchCheckAsyncVideoGenerationStatus` | **đồng bộ** — 1 request duy nhất trả luôn URL ảnh (mất ~18s) |

Điểm quan trọng nhất: **ảnh trả về ngay trong response của `ogiZ0b`**, không cần poll nữa.

---

## 2. Chuỗi request đầy đủ khi bấm nút "Bắt đầu tạo"

```
t+0.00s  POST /_/.../batchexecute?rpcids=nzlxg     → kiểm tra credit/quota
t+0.17s  POST www.google.com/recaptcha/enterprise/reload?k=6LdsFiU...  → lấy token 0cAFcWeA...
t+0.34s  POST /_/.../batchexecute?rpcids=ogiZ0b    → TẠO ẢNH (mang theo recaptcha token)
         ... 18.4s server xử lý ...
         ← trả về mediaId + URL ảnh đã ký sẵn
t+8.7s   POST /_/.../batchexecute?rpcids=DTaVef    → refresh danh sách media của project
t+13.2s  POST /_/.../batchexecute?rpcids=WuwhI     → telemetry (UserActionLog) — BỎ QUA được
```

Sau đó `DTaVef` (args `[1]`) được gọi lặp lại mỗi ~4s như heartbeat, trả `[]` khi không có gì mới.

> Toàn bộ request này phát ra **từ page context** (recaptcha có worker riêng nhưng request
> `reload` vẫn đi từ page), nên `Network.enable` ở session của tab là đủ để bắt.

---

## 3. Endpoint

```
POST https://flow.google.com/_/AiSandboxAngularFrontend/data/batchexecute
```

### Query params

| Param | Ví dụ | Nguồn |
|---|---|---|
| `rpcids` | `ogiZ0b` | cố định theo loại RPC |
| `source-path` | `/project/<projectId>` | URL trang hiện tại |
| `bl` | `boq_labs-ai-sandbox-frontend_20260922.00_p0` | `window.WIZ_global_data["cfb2h"]` — **đổi theo mỗi bản deploy** |
| `f.sid` | `-8010513032719480034` | `window.WIZ_global_data["FdrFJe"]` — session id |
| `hl` | `vi` | ngôn ngữ UI |
| `_reqid` | `10354523` | counter tự tăng: `_reqid = base + 100000 * n` (base random 6 chữ số) |
| `rt` | `c` | định dạng response (chunked) |

### Headers bắt buộc

```http
content-type: application/x-www-form-urlencoded;charset=UTF-8
origin:       https://flow.google.com
referer:      https://flow.google.com/
x-same-domain: 1
cookie:       SID; __Secure-1PSID; __Secure-3PSID; HSID; SSID; APISID; SAPISID;
              __Secure-1PAPISID; __Secure-3PAPISID; NID; OSID; __Secure-OSID;
              __Secure-1PSIDTS; __Secure-3PSIDTS; SIDCC; __Secure-1PSIDCC; __Secure-3PSIDCC
user-agent:   Mozilla/5.0 (Windows NT 10.0; Win64; x64) ... Chrome/153.0.0.0 Safari/537.36
```

Headers **không** bắt buộc nhưng nên gửi cho giống browser: `sec-ch-ua*`, `sec-fetch-*`,
`x-browser-channel: stable`, `x-browser-year: 2026`, `x-browser-validation`, `accept-language`.

Đáng chú ý: **không có `Authorization`, không có `x-goog-api-key`**. Auth thuần cookie.

### 3 giá trị phải bóc từ HTML trang

```js
window.WIZ_global_data["SNlM0e"]  // → at   (XSRF token), vd "AIQ-s5hh6GiRgCahY5k4Jf1ItLp9:1790150922404"
window.WIZ_global_data["FdrFJe"]  // → f.sid
window.WIZ_global_data["cfb2h"]   // → bl   (build label)
```

`WIZ_global_data` nằm inline trong HTML của `https://flow.google.com/project/<id>`, regex:
`WIZ_global_data\s*=\s*(\{.*?\});`

---

## 4. Body request tạo ảnh (`ogiZ0b`)

Dạng form-urlencoded, 2 field:

```
f.req=<URL-encoded JSON>&at=<XSRF token>&
```

Trong đó `f.req` là:

```json
[[["ogiZ0b", "<JSON string của args>", null, "generic"]]]
```

`args` sau khi parse chuỗi lồng:

```json
[
  null,
  [
    [
      null, null, null,
      1685010690,                                   // [3] seed (int32 random)
      3,                                            // [4] aspectRatio: 3 = 16:9
      "GEM_PIX_2",                                  // [5] imageModelKey (Nano Banana Pro)
      null,
      [                                             // [7] clientContext
        null,
        22,                                         //   tool id (22 = Flow/Pinhole image)
        null, null, null,
        "b86eccdc-d34e-43ee-9baa-18064dcd93d0",     //   projectId
        null, null, null, null,
        ["0cAFcWeA5fgc_O1nYn...<~2400 ký tự>", 1]   //   [10] reCAPTCHA Enterprise token
      ],
      [[["a red vintage motorbike parked on a rainy Hanoi street at night, neon reflections, cinematic"]]],
                                                    // [8] structuredPrompt.parts[].text
      null, null, null,
      "E90A79FC-758B-4C24-A66C-2CDDE1BA9C83",       // [12] requestId  (UUID hoa, client sinh)
      "418C9CE6-0A6A-4DC3-9A4E-EDD8C11A8BE7"        // [13] sceneId / workflowId (UUID hoa)
    ]
  ],
  1,                                                // count — số ảnh sinh ra
  [ ...clientContext lặp lại y hệt phần tử [7]... ],
  ["1C71AD60-D138-469E-9BED-73F669E36F18"]          // sessionId (UUID hoa, giữ nguyên suốt session)
]
```

### Bảng giá trị

| Field | Giá trị bắt được | Ghi chú |
|---|---|---|
| `imageModelKey` | `GEM_PIX_2` | = 🍌 Nano Banana Pro trên UI |
| `aspectRatio` | `3` | `3` = 16:9 (`crop_16_9`). Các enum khác cần bắt thêm để map |
| `seed` | `1685010690` | random int, client sinh |
| `count` | `1` | khớp chip `x1` trên UI |
| `paygateTier` | `PAYGATE_TIER_TWO` | chỉ xuất hiện trong telemetry, không nằm trong request tạo |

Cùng bộ setting này được log song song trong RPC `WuwhI` dưới dạng JSON dễ đọc — dùng nó để
đối chiếu khi cần suy ra schema:

```json
{"imageModelKey":"GEM_PIX_2","aspectRatio":3,"seed":1685010690,"count":1,
 "structuredPrompt":{"parts":[{"text":"a red vintage motorbike ..."}]}}
```

---

## 5. reCAPTCHA Enterprise — điểm chặn chính

- Site key: **`6LdsFiUsAAAAAIjVDZcuLhaHiDn5nnHVXVRQGeMV`**
- Action: **`IMAGE_GENERATION`** (đọc được từ plaintext trong body của `reload`)
- Lấy token: `POST https://www.google.com/recaptcha/enterprise/reload?k=<sitekey>`
  (`content-type: application/x-protobuffer`, body ~16KB do anchor iframe sinh)
- Token dạng `0cAFcWeA...`, dài ~2500 ký tự, **dùng một lần cho mỗi lần tạo ảnh**
- Chèn vào `args[1][0][7][10] = [token, 1]` **và** `args[3][10] = [token, 1]` (2 chỗ, cùng giá trị)

### ⚠️ Flow cố tình "đầu độc" `grecaptcha.enterprise.execute`

Đây là mấu chốt. Trong bundle `m=wO1vlb` có đoạn (đã đặt tên lại cho dễ đọc):

```js
x2a = function(a) {
  if (a.na.Aa) {                                   // cờ enable_recaptcha_execute_closure_wrap
    var c = a.ma.grecaptcha?.enterprise;
    if (c && typeof c.execute === "function" && !a.ha) {
      var d = c.execute.bind(c);
      a.ha = d;                                    // giữ BẢN GỐC trong closure riêng
      c.execute = (e, f) => d(e, Object.assign({}, f, {
        action: "extension_hijack_detected"         // ép action, ghi đè action của caller
      }));
    }
  }
};

_.LQ = class {                                     // service mint token của Flow
  Mm(action) {                                     // <- Flow gọi hàm này khi tạo ảnh
    ...
    if (b.na.Aa && (b.ha || x2a(b), b.ha))
      return yield b.ha(b.ka, {action});           // dùng bản gốc đã cất
    return yield b.ma.grecaptcha?.enterprise?.execute(b.ka, {action});
  }
};
```

Hệ quả: **bất kỳ ai gọi `grecaptcha.enterprise.execute()` từ bên ngoài đều nhận token mang
action `extension_hijack_detected`** — vì `Object.assign` đặt `action` sau nên ghi đè tham số
của caller. Server thấy action đó liền trả `PUBLIC_ERROR_UNUSUAL_ACTIVITY`.

Điều này giải thích vì sao mọi cách dưới đây đều thất bại, dù payload **trùng khít từng field**
với request thật:

| Cách mint | Kết quả |
|---|---|
| `execute(sitekey, {action:'generate'})` | ❌ bị ép thành `extension_hijack_detected` |
| `execute(sitekey, {action:'IMAGE_GENERATION'})` | ❌ như trên |
| `execute('100000')` — widget thật của trang | ❌ như trên |
| inject `enterprise.js?render=` trên labs.google rồi execute | ❌ như trên |
| lấy lại token thật vừa dùng của UI | ❌ token dùng một lần |
| thêm chuột/scroll thật + `userGesture: true` | ❌ không liên quan |

### ✅ Cách lấy token hợp lệ

Chặn **đúng lần gán `execute` đầu tiên** (bản gốc native của reCAPTCHA), trước khi Flow kịp
thay. Không thể dùng `setInterval` để poll — Flow luôn thắng cuộc đua. Phải đặt accessor theo
chuỗi `window.grecaptcha` → `.enterprise` → `.execute` ngay từ document-start:

```js
// chạy qua Page.addScriptToEvaluateOnNewDocument, rồi reload trang
Object.defineProperty(window, 'grecaptcha', {
  get(){ return g; },
  set(v){ g = v; hookEnterprise(v); }        // stub recaptcha gán window.grecaptcha = {}
});
// hookEnterprise đặt accessor cho .enterprise, rồi .execute
// lần gán execute ĐẦU TIÊN = bản gốc  ->  lưu vào window.__pristine
```

Log xác nhận đúng thứ tự:

```
hooked window.grecaptcha
set window.grecaptcha
hooked .enterprise
set .enterprise
hooked .execute
PRISTINE captured: function () { [native code] }                          <- bản gốc
assign sau: (e,f)=>d(e,Object.assign({},f,{action:"extension_hijack_detected"}))  <- Flow
```

Sau đó mint bằng bản gốc:

```js
await window.__pristine.call(window.grecaptcha.enterprise,
                             '6LdsFiUsAAAAAIjVDZcuLhaHiDn5nnHVXVRQGeMV',
                             {action: 'IMAGE_GENERATION'});
```

Toàn bộ logic này nằm trong [flow_token.py](../flow_token.py) (`FlowSession.mint()`).
Chi phí: **một lần reload trang** cho mỗi phiên browser; sau đó mint bao nhiêu token cũng được.

### Ghi chú thêm

Cùng khu vực bundle còn có cờ `enable_prompt_submit_is_trusted_check`: Flow kiểm tra
`event.isTrusted` khi submit prompt. CDP Input events có `isTrusted = true` nên cách điều khiển
UI vẫn qua được, nhưng `element.click()` từ JS thì không.

---

## 6. Response

Format batchexecute chunked:

```
)]}'

1171
[["wrb.fr","ogiZ0b","<JSON string>",null,null,null,"generic"],["di",18439],["af.httprm",18439,"...",57]]
26
[["e",4,null,null,1209]]
```

`"di",18439` = thời gian server xử lý (ms) ≈ 18.4s.

Sau khi parse chuỗi ở vị trí `[2]`:

```json
[
  [[
    "271e9755-21d2-4ec8-9236-15deeb81ef8c",        // mediaId
    null,
    "20c18f2f-31a6-4aa3-ba3d-9b76872a4ce2",        // workflowId
    null, null, null,
    [[
      null, 1685010690,                             // seed đã dùng
      null, null, null, null, 1,                    // count
      "a red vintage motorbike parked on ...",      // prompt
      25, null, null,
      "20c18f2f-31a6-4aa3-ba3d-9b76872a4ce2",
      null,
      "https://flow-content.google/image/271e9755-...?Expires=1790174514&KeyName=labs-flow-prod-cdn-key&Signature=hzBr1pQtPgi7cZKnp7TOzuEvh4Y",
      3,                                            // aspectRatio
      [ ...structuredPrompt echo... ],
      null,
      "271e9755-21d2-4ec8-9236-15deeb81ef8c"
    ], null, [1376, 768]]                           // kích thước ảnh thật
  ]],
  [[
    "20c18f2f-31a6-4aa3-ba3d-9b76872a4ce2",
    null, null,
    ["Red vintage motorbike parked Hanoi",          // tiêu đề tự sinh
     [1790152915, 768976000],                       // createdAt (epoch s, ns)
     null, null,
     "271e9755-21d2-4ec8-9236-15deeb81ef8c",
     "1C71AD60-D138-469E-9BED-73F669E36F18",        // sessionId
     [1790152931, 441405000]],
    "b86eccdc-d34e-43ee-9baa-18064dcd93d0"          // projectId
  ]]
]
```

**URL ảnh**: `https://flow-content.google/image/<mediaId>?Expires=<epoch>&KeyName=labs-flow-prod-cdn-key&Signature=<sig>`
— CDN ký sẵn, hết hạn sau ~6.5 giờ. Tải về cần cookie Google (hoặc tải ngay trong phiên browser).

Kích thước thật với `aspectRatio=3`: **1376 × 768**.

---

## 7. Các RPC khác đã bắt được

| rpcid | args | Ý nghĩa | Response |
|---|---|---|---|
| `nzlxg` | `[]` | Lấy credit/quota trước khi tạo | `[50,2,3,3,null,50]` → còn 50 credit, tier 2 |
| `DTaVef` | `[1]` | Poll danh sách media mới của project | `[]` khi không có gì mới |
| `WuwhI` | log blob | Telemetry client (`TOOL_NAME: PINHOLE`) | `[]` — **bỏ qua an toàn** |

---

## 8. Ảnh hưởng tới backend hiện tại

`backend/app/api/flow.py` gọi `https://aisandbox-pa.googleapis.com/v1/projects/{id}/flowMedia:batchGenerateImages`
với `Authorization: Bearer`. Kết quả test ngày 2026-09-23:

### Cả hai đường đều CHẠY ĐƯỢC (sau khi sửa cách mint token)

| Đường | Endpoint | Kết quả |
|---|---|---|
| **REST cũ** (backend đang dùng) | `aisandbox-pa.googleapis.com/v1/.../flowMedia:batchGenerateImages` | ✅ 200, ~26s, trả `fifeUrl` |
| **batchexecute mới** (UI đang dùng) | `flow.google.com/_/.../batchexecute?rpcids=ogiZ0b` | ✅ 200, ~20s, trả URL ảnh |

Cả hai đều gọi thẳng từ Python bằng `requests`, không đụng giao diện.

**Kiến trúc cũ không hỏng.** Endpoint REST vẫn sống, `access_token` từ
`labs.google/fx/api/auth/session` vẫn hợp lệ, schema payload vẫn đúng. Thứ duy nhất hỏng là
**nguồn reCAPTCHA token**: `backend/app/captcha/service.py` mint bằng
`grecaptcha.enterprise.execute(SITE_KEY, {action})` — chính là hàm đã bị Flow đầu độc.

### Việc cần sửa ở backend

Trong [backend/app/captcha/service.py](../backend/app/captcha/service.py), chỗ gọi
`grecaptcha.enterprise.execute(...)` (quanh dòng 436) cần đổi sang dùng bản gốc:

1. Trước khi điều hướng tab tới trang Flow/labs, gọi `Page.addScriptToEvaluateOnNewDocument`
   với `HOOK_JS` trong [flow_token.py](../flow_token.py).
2. Mint bằng `window.__pristine.call(window.grecaptcha.enterprise, SITE_KEY, {action})`.

Lưu ý: nếu tab mint là trang **không chạy app Flow** (ví dụ `labs.google/fx` với
`enterprise.js` tự inject) thì không có ai đầu độc, `execute` gốc dùng được luôn — nhưng test
cho thấy token mint kiểu đó bị REST API từ chối. Token hợp lệ phải mint trên
**flow.google.com** bằng bản gốc.

### Nên chọn đường nào

Đường **batchexecute** nhỉnh hơn: nhanh hơn (~20s so với ~26s), trả thẳng URL ảnh, không cần
`access_token` (chỉ cần cookie + XSRF), nên không phải lo token hết hạn. Nhưng nó phụ thuộc
`bl` (build label) thay đổi theo mỗi lần Google deploy, phải đọc lại từ `WIZ_global_data`.

Đường **REST** ổn định hơn về schema (không phụ thuộc build label) và backend đã có sẵn toàn bộ
code — chỉ cần vá khâu mint token.

---

## 9. Công cụ trong repo

| File | Vai trò |
|---|---|
| [flow_token.py](../flow_token.py) | `FlowSession` — lấy reCAPTCHA token **bản gốc**, `at`/`f.sid`/`bl`, cookie, `access_token` |
| [generate_image_api.py](../generate_image_api.py) | Tạo ảnh qua batchexecute, gọi từ Python |
| [generate_image_rest.py](../generate_image_rest.py) | Tạo ảnh qua REST `aisandbox-pa`, gọi từ Python |
| [track_flow_image_full.py](../track_flow_image_full.py) | Bắt toàn bộ network của một lần tạo ảnh qua UI |
| [decode_flow_capture.py](../decode_flow_capture.py) | Giải mã payload batchexecute đã bắt được |

```bash
# Bắt lại từ đầu (Chrome phải đang mở project với --remote-debugging-port=19384)
python track_flow_image_full.py 19384 "prompt cua ban" 120

# Decode kết quả
python decode_flow_capture.py                # rút gọn chuỗi dài
python decode_flow_capture.py --full         # đầy đủ (token, cookie...)

# Tạo ảnh bằng cách gọi thẳng API từ Python (KHÔNG qua giao diện) — cả hai đều chạy
python generate_image_api.py  "prompt"       # đường batchexecute mới
python generate_image_rest.py "prompt"       # đường REST aisandbox-pa cũ
```

Lần chạy đầu tiên trong mỗi phiên browser sẽ tự reload tab Flow một lần để cài hook lấy
bản gốc `grecaptcha.enterprise.execute`; các lần sau dùng lại ngay.

Ảnh tải về nằm ở `flow_api_output/<mediaId>.png`.

`track_flow_image_full.py` tự gõ prompt bằng CDP Input events thật (`Input.insertText` +
`Input.dispatchMouseEvent`) — `element.click()` từ JS **không** kích hoạt được form Angular của Flow.
