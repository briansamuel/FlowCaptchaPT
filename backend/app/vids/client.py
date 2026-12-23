"""
Client cho Google Vids genai (Omni Flash).

Luong:
1. GET docs.google.com/videos/create (hoac /videos/d/<docId>/edit) -> lay "docs-est"
   (dung lam header X-Server-Token) va "docs-ci" (id doc). Cache trong RAM theo tai khoan.
2. POST appsgenaiserver-pa.clients6.google.com/v1/genai/generate voi body json+protobuf.
   Response dong bo (~30s), chua link video contribution-rt.usercontent.google.com + quota.

Auth: cookie Google + header SAPISIDHASH/SAPISID1PHASH/SAPISID3PHASH (origin docs.google.com).
Khong can reCAPTCHA / accessToken.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import random
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import urlparse

import aiohttp

logger = logging.getLogger(__name__)

DOCS_ORIGIN = "https://docs.google.com"
GENAI_URL = ("https://appsgenaiserver-pa.clients6.google.com/v1/genai/generate"
             "?key=AIzaSyA-njTXslyyMKk1VOogRfVP59F6fNGeNW8")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36")

UPLOAD_URL = f"{DOCS_ORIGIN}/upload/temporaryblob/videos?authuser=0"

FEATURE_T2V = 374
FEATURE_R2V = 376
MAX_REFERENCE_IMAGES = 3
REFERENCE_LABEL = "Hình ảnh{}"   # giong UI Vids tieng Viet
MODEL_OMNI = 12
DOC_CTX_TTL_S = 30 * 60
GENERATE_TIMEOUT_S = 300

# body[4][15][4]: (aspect, resolution) -> ma
ASPECT_RES_CODES: Dict[Tuple[str, str], int] = {
    ("16:9", "720p"): 1,
    ("9:16", "720p"): 2,
    ("16:9", "1080p"): 5,
    ("9:16", "1080p"): 6,
}
ASPECT_ALIASES = {
    "16:9": "16:9", "landscape": "16:9", "VIDEO_ASPECT_RATIO_LANDSCAPE": "16:9",
    "9:16": "9:16", "portrait": "9:16", "VIDEO_ASPECT_RATIO_PORTRAIT": "9:16",
}
MIN_DURATION_S, MAX_DURATION_S = 3, 10

# Body T2V bat duoc tu Vids; build_t2v_body chi thay cac truong da biet y nghia.
_T2V_TEMPLATE = json.loads("""
[374, null,
 [9, null, null, null, "goog_0", null, "0", null,
  null,
  null, null, [24, 0], null, "en", null, null, null, null, null, 1,
  null, null, null, null, null, null, null, null, null, null, null, null, null, null, null, null, null, null, null, null, 0],
 [null, null, null, [[[null, null, ""]]]],
 [null, null, null, null, null, null, null, null, null, null, null, null, null, null, null,
  [0, 12, null, 0, 1, null, null, null, 3]],
 [1, null, [[null, "1", 1189]]],
 1]
""")


class VidsError(Exception):
    def __init__(self, code: str, message: str, status: int = 502, raw: Any = None):
        super().__init__(message)
        self.code, self.message, self.status, self.raw = code, message, status, raw


# ---------------------------------------------------------------------------
# Cookies
# ---------------------------------------------------------------------------

@dataclass
class GoogleCookies:
    """Cookie Google theo domain. domain rong = gui cho moi host (input dang chuoi header)."""
    items: List[Tuple[str, str, str]] = field(default_factory=list)  # (domain, name, value)

    @classmethod
    def parse(cls, raw: Union[str, List[dict], Dict[str, Any]]) -> "GoogleCookies":
        """Nhan chuoi Cookie header, list cookie export tu extension, hoac {"cookies": [...]}."""
        if isinstance(raw, dict):
            raw = raw.get("cookies") or []
        items: List[Tuple[str, str, str]] = []
        if isinstance(raw, str):
            for part in raw.split(";"):
                name, sep, value = part.strip().partition("=")
                if sep and name:
                    items.append(("", name.strip(), value.strip()))
        else:
            for c in raw:
                if c.get("name") and c.get("value") is not None:
                    items.append(((c.get("domain") or "").lstrip("."), c["name"], str(c["value"])))
        return cls(items)

    @staticmethod
    def _match(domain: str, host: str) -> bool:
        return not domain or host == domain or host.endswith("." + domain)

    def get(self, name: str) -> Optional[str]:
        for _, n, v in self.items:
            if n == name:
                return v
        return None

    def header_for(self, url: str) -> str:
        host = urlparse(url).hostname or ""
        seen, parts = set(), []
        for d, n, v in self.items:
            if n not in seen and self._match(d, host):
                seen.add(n)
                parts.append(f"{n}={v}")
        return "; ".join(parts)

    @property
    def account_key(self) -> str:
        """Khoa cache theo tai khoan (hash SAPISID, khong luu cookie tho)."""
        return hashlib.sha1((self.get("SAPISID") or "").encode()).hexdigest()


def sapisidhash_header(cookies: GoogleCookies, origin: str = DOCS_ORIGIN,
                       ts: Optional[int] = None) -> str:
    ts = int(time.time()) if ts is None else ts
    parts = []
    for prefix, cookie_name in (("SAPISIDHASH", "SAPISID"),
                                ("SAPISID1PHASH", "__Secure-1PAPISID"),
                                ("SAPISID3PHASH", "__Secure-3PAPISID")):
        val = cookies.get(cookie_name)
        if not val:
            continue
        digest = hashlib.sha1(f"{ts} {val} {origin}".encode()).hexdigest()
        parts.append(f"{prefix} {ts}_{digest}")
    if not parts:
        raise VidsError("MISSING_SAPISID", "Cookie thieu SAPISID / __Secure-1PAPISID / __Secure-3PAPISID", 400)
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Doc context (docs-est)
# ---------------------------------------------------------------------------

@dataclass
class DocContext:
    doc_id: str
    server_token: str
    fetched_at: float


_doc_ctx_cache: Dict[Tuple[str, str], DocContext] = {}

_RE_EST = re.compile(r'"docs-est"\s*:\s*"((?:[^"\\]|\\.)+)"')
_RE_CI = re.compile(r'"docs-ci"\s*:\s*"((?:[^"\\]|\\.)+)"')


def _js_unescape(s: str) -> str:
    try:
        return json.loads(f'"{s}"')
    except ValueError:
        return s


def parse_doc_page(html: str) -> Tuple[Optional[str], Optional[str]]:
    """-> (docs-ci, docs-est) tu HTML editor Vids."""
    ci, est = _RE_CI.search(html), _RE_EST.search(html)
    return (_js_unescape(ci.group(1)) if ci else None,
            _js_unescape(est.group(1)) if est else None)


async def get_doc_context(session: aiohttp.ClientSession, cookies: GoogleCookies,
                          doc_id: Optional[str] = None, proxy: Optional[str] = None,
                          force: bool = False) -> DocContext:
    key = (cookies.account_key, doc_id or "")
    cached = _doc_ctx_cache.get(key)
    if cached and not force and time.time() - cached.fetched_at < DOC_CTX_TTL_S:
        return cached

    url = f"{DOCS_ORIGIN}/videos/d/{doc_id}/edit" if doc_id else f"{DOCS_ORIGIN}/videos/create"
    headers = {"User-Agent": UA, "Cookie": cookies.header_for(url),
               "Accept": "text/html,application/xhtml+xml"}
    async with session.get(url, headers=headers, proxy=proxy,
                           timeout=aiohttp.ClientTimeout(total=60)) as resp:
        html = await resp.text()
        final_url = str(resp.url)
        status = resp.status
    if "accounts.google.com" in final_url:
        raise VidsError("SESSION_EXPIRED",
                        "Cookie Google da dang xuat / het han (Vids chuyen toi trang dang nhap) - lay cookie moi",
                        401)
    if status != 200:
        raise VidsError("DOC_FETCH_FAILED", f"Khong mo duoc Vids editor (HTTP {status}, {final_url[:120]})", 502)
    ci, est = parse_doc_page(html)
    if not est:
        raise VidsError("DOC_TOKEN_NOT_FOUND", "Khong tim thay docs-est trong trang Vids", 502)
    ctx = DocContext(doc_id=doc_id or ci or "", server_token=est, fetched_at=time.time())
    _doc_ctx_cache[key] = ctx
    # Doc moi tao -> cache them theo id that de lan sau truyen docId cung trung cache.
    if not doc_id and ctx.doc_id:
        _doc_ctx_cache[(cookies.account_key, ctx.doc_id)] = ctx
        _doc_ctx_cache[(cookies.account_key, "")] = ctx
    logger.info("[vids] doc context doc=%s (%s)", ctx.doc_id, "edit" if doc_id else "create")
    return ctx


# ---------------------------------------------------------------------------
# Body / response
# ---------------------------------------------------------------------------

def normalize_aspect(aspect: str) -> str:
    a = ASPECT_ALIASES.get(aspect) or ASPECT_ALIASES.get(aspect.lower())
    if not a:
        raise VidsError("INVALID_ASPECT_RATIO", f"aspectRatio khong hop le: {aspect} (16:9 | 9:16)", 400)
    return a


def aspect_res_code(aspect: str, resolution: str) -> int:
    code = ASPECT_RES_CODES.get((normalize_aspect(aspect), resolution.lower()))
    if code is None:
        raise VidsError("INVALID_RESOLUTION", f"resolution khong hop le: {resolution} (720p | 1080p)", 400)
    return code


@dataclass
class ReferenceBlob:
    """Anh tham chieu da upload. uuid do client tu sinh, phai trung giua body[2][25] va prompt."""
    token: str
    uuid: str = field(default_factory=lambda: str(uuid.uuid4()).upper())
    label: str = ""


def _reference_decl(ref: ReferenceBlob) -> list:
    return [None] * 7 + [[ref.uuid, [None] * 11 + [
        [None] * 8 + [[None, None, None, ref.token, 1]] + [None] * 4 + [ref.label]]]]


def _reference_mention(ref: ReferenceBlob) -> list:
    return [None] * 7 + [[None, [None, None, ref.label], [None] * 7 + [[ref.uuid]]]]


def build_generate_body(prompt: str, aspect: str = "16:9", resolution: str = "720p",
                        duration_s: int = 8, doc_id: Optional[str] = None,
                        request_id: Optional[str] = None,
                        references: Optional[List[ReferenceBlob]] = None) -> list:
    """T2V (374) neu khong co anh, R2V (376) neu co references."""
    if not prompt.strip():
        raise VidsError("EMPTY_PROMPT", "promptText rong", 400)
    if not MIN_DURATION_S <= duration_s <= MAX_DURATION_S:
        raise VidsError("INVALID_DURATION",
                        f"durationSeconds phai trong {MIN_DURATION_S}-{MAX_DURATION_S}", 400)
    references = references or []
    if len(references) > MAX_REFERENCE_IMAGES:
        raise VidsError("TOO_MANY_REFERENCES", f"Toi da {MAX_REFERENCE_IMAGES} anh tham chieu", 400)
    body = copy.deepcopy(_T2V_TEMPLATE)
    body[0] = FEATURE_R2V if references else FEATURE_T2V
    body[2][4] = request_id or f"goog_{random.randint(10**9, 2**31 - 1)}"
    if doc_id:
        body[2][8] = [None, None, None, [[[None, None, None, None, None, None, None,
                      [None, None, [[doc_id, "application/vnd.google-apps.flix", None, None, 1]]]]]]]
    if references:
        for i, ref in enumerate(references, 1):
            ref.label = ref.label or REFERENCE_LABEL.format(i)
        body[2][25] = [[_reference_decl(r) for r in references]]
        # Moi anh 1 doan nhac ten, sau do la doan text (Vids chen dau cach o dau).
        body[3][3] = [[_reference_mention(r) for r in references] + [[None, None, " " + prompt]]]
    else:
        body[3][3][0][0][2] = prompt
    opts = body[4][15]
    opts[1] = MODEL_OMNI
    opts[4] = aspect_res_code(aspect, resolution)
    opts[8] = duration_s
    return body


# ---------------------------------------------------------------------------
# Upload anh tham chieu (R2V)
# ---------------------------------------------------------------------------

def _image_kind(data: bytes) -> Optional[str]:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    return None


async def ensure_png_or_jpeg(data: bytes) -> bytes:
    """Vids chi nhan PNG/JPEG; dinh dang khac (webp, gif, ...) -> doi sang JPEG bang ffmpeg."""
    if _image_kind(data):
        return data
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise VidsError("UNSUPPORTED_IMAGE_FORMAT", "Anh khong phai PNG/JPEG va may chu khong co ffmpeg", 400)
    proc = await asyncio.create_subprocess_exec(
        ffmpeg, "-loglevel", "error", "-i", "pipe:0", "-frames:v", "1", "-f", "image2",
        "-c:v", "mjpeg", "-q:v", "2", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate(data)
    if proc.returncode != 0 or _image_kind(out) != "jpeg":
        raise VidsError("IMAGE_CONVERT_FAILED",
                        f"ffmpeg khong doi duoc anh: {err.decode(errors='ignore')[:300]}", 400)
    return out


async def upload_image(session: aiohttp.ClientSession, cookies: GoogleCookies, data: bytes,
                       proxy: Optional[str] = None) -> str:
    """Upload resumable 2 buoc len temporaryblob -> blob token ("AVL_0q..."). Chi can cookie."""
    data = await ensure_png_or_jpeg(data)
    base = {"User-Agent": UA, "Origin": DOCS_ORIGIN, "Cookie": cookies.header_for(UPLOAD_URL)}
    timeout = aiohttp.ClientTimeout(total=120)
    async with session.post(UPLOAD_URL, data=b"", proxy=proxy, timeout=timeout, headers={
        **base,
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Content-Length": str(len(data)),
        "X-Goog-Upload-File-Name": "temporary_blob",
        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
    }) as r1:
        up_url = r1.headers.get("X-Goog-Upload-URL")
        if r1.status != 200 or not up_url:
            text = await r1.text()
            raise VidsError("UPLOAD_START_FAILED", f"Upload start HTTP {r1.status}: {text[:300]}",
                            401 if r1.status in (401, 403) else 502)
    async with session.put(up_url, data=data, proxy=proxy, timeout=timeout, headers={
        **base,
        "X-Goog-Upload-Command": "upload, finalize",
        "X-Goog-Upload-Offset": "0",
        "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
    }) as r2:
        status, text = r2.status, await r2.text()
    if status != 200:
        raise VidsError("UPLOAD_FAILED", f"Upload anh HTTP {status}: {text[:300]}", 502)
    try:
        token = _load_json(text)[0]
    except (ValueError, IndexError, KeyError, TypeError):
        token = None
    if not isinstance(token, str) or not token:
        raise VidsError("UPLOAD_NO_TOKEN", f"Upload khong tra blob token: {text[:300]}", 502)
    logger.info("[vids] upload anh %dKB -> %s...", len(data) // 1024, token[:12])
    return token


def _walk(node: Any):
    if isinstance(node, list):
        yield node
        for x in node:
            yield from _walk(x)


def _is_num_str(x: Any) -> bool:
    return isinstance(x, str) and x.isdigit()


def parse_generate_response(data: Any) -> dict:
    """Tim link video + quota bang cach duyet de quy (khong bam chi so co dinh)."""
    videos = []
    quota = None
    for lst in _walk(data):
        for i, x in enumerate(lst):
            if (isinstance(x, str) and x.startswith("https://contribution-rt.usercontent.google.com/")
                    and all(v["url"] != x for v in videos)):  # response lap lai cung 1 link o 2 cho
                width = lst[i + 1] if i + 1 < len(lst) else None
                height = lst[i + 2] if i + 2 < len(lst) else None
                dur = lst[i + 3] if i + 3 < len(lst) else None
                videos.append({
                    "url": x,
                    "width": width if isinstance(width, int) else None,
                    "height": height if isinstance(height, int) else None,
                    "durationSeconds": int(dur[0]) if isinstance(dur, list) and dur and _is_num_str(dur[0]) else None,
                    "mediaKey": lst[0] if isinstance(lst[0], str) else None,
                })
        if (quota is None and len(lst) >= 7 and _is_num_str(lst[0]) and lst[1] is None
                and _is_num_str(lst[2]) and isinstance(lst[6], list) and lst[6] and _is_num_str(lst[6][0])):
            quota = {"limit": int(lst[0]), "remaining": int(lst[2]), "resetAt": int(lst[6][0])}
    return {"videos": videos, "quota": quota}


# ---------------------------------------------------------------------------
# Generate
# ---------------------------------------------------------------------------

def _genai_headers(cookies: GoogleCookies, server_token: str) -> dict:
    return {
        "Authorization": sapisidhash_header(cookies),
        "X-Server-Token": server_token,
        "X-Goog-AuthUser": "0",
        "Content-Type": "application/json+protobuf",
        "Origin": DOCS_ORIGIN,
        "Referer": DOCS_ORIGIN + "/",
        "User-Agent": UA,
        "Cookie": cookies.header_for(GENAI_URL),
    }


def _load_json(text: str) -> Any:
    if text.startswith(")]}'"):
        text = text.split("\n", 1)[1] if "\n" in text else text[4:]
    return json.loads(text)


async def generate(cookies: GoogleCookies, prompt: str, aspect: str = "16:9",
                   resolution: str = "720p", duration_s: int = 8,
                   doc_id: Optional[str] = None, proxy: Optional[str] = None,
                   images: Optional[List[bytes]] = None) -> dict:
    """Tao video Omni Flash: T2V, hoac R2V neu co images (toi da 3 anh).
    Tra ve {videos, quota, docId, requestId, mode, raw}."""
    sapisidhash_header(cookies)  # fail som neu thieu cookie
    images = images or []
    if len(images) > MAX_REFERENCE_IMAGES:
        raise VidsError("TOO_MANY_REFERENCES", f"Toi da {MAX_REFERENCE_IMAGES} anh tham chieu", 400)
    async with aiohttp.ClientSession() as session:
        tokens = await asyncio.gather(*(upload_image(session, cookies, img, proxy) for img in images))
        references = [ReferenceBlob(token=t) for t in tokens]
        for attempt in (1, 2):
            ctx = await get_doc_context(session, cookies, doc_id, proxy, force=attempt > 1)
            body = build_generate_body(prompt, aspect, resolution, duration_s, ctx.doc_id or None,
                                       references=references)
            async with session.post(GENAI_URL, data=json.dumps(body, separators=(",", ":")),
                                    headers=_genai_headers(cookies, ctx.server_token), proxy=proxy,
                                    timeout=aiohttp.ClientTimeout(total=GENERATE_TIMEOUT_S)) as resp:
                status, text = resp.status, await resp.text()
            if status in (401, 403) and attempt == 1:
                logger.warning("[vids] genai HTTP %s -> lay lai docs-est va thu lai", status)
                doc_id = ctx.doc_id or doc_id  # mo lai dung doc cu, khong tao doc moi
                continue
            break
    if status != 200:
        raise VidsError(f"VIDS_HTTP_{status}", f"Vids genai tra HTTP {status}: {text[:500]}",
                        status if status in (400, 401, 403, 429) else 502, text[:2000])
    try:
        data = _load_json(text)
    except ValueError:
        raise VidsError("BAD_RESPONSE", f"Response khong phai JSON: {text[:300]}", 502, text[:2000])
    parsed = parse_generate_response(data)
    if not parsed["videos"]:
        raise VidsError("NO_VIDEO_IN_RESPONSE", "Response khong co link video (co the bi loc noi dung)",
                        502, data)
    return {**parsed, "docId": ctx.doc_id, "requestId": body[2][4],
            "mode": "r2v" if references else "t2v", "raw": data}
