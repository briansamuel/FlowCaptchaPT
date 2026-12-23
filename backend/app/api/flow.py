"""Flow API endpoints - Image/Video generation via Google Labs Flow."""
from __future__ import annotations
import asyncio
import base64
import hashlib
import ipaddress
import json
import logging
import random
import re
import socket
import time
import uuid
from typing import Optional, List, Dict


import aiohttp
from aiohttp.abc import AbstractResolver
from aiohttp.resolver import DefaultResolver
from yarl import URL
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..captcha.account_guard import get_account_guard
from ..captcha.proxy import configure_proxy, get_proxy_manager
from ..captcha.service import get_captcha_service
from ..config import settings
from ..captcha.queue import job_queue, JobStatus

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/flow", tags=["flow"])

FLOW_API_BASE = "https://aisandbox-pa.googleapis.com/v1"
SESSION_REFRESH_URL = "https://labs.google/fx/api/auth/session"


# ---------------------------------------------------------------------------
# Token store: projectId -> {accessToken, cookies, expiresAt}
# ---------------------------------------------------------------------------

class TokenSession:
    def __init__(self, access_token: str, cookies: str, expires_at: float = 0):
        self.access_token = access_token
        self.cookies = cookies
        self.expires_at = expires_at
        self.last_used: float = 0
        self.use_count: int = 0

_token_store: Dict[str, TokenSession] = {}


class SessionRotator:
    """Round-robin session selector with least-recently-used fallback."""

    def __init__(self):
        self._index: int = 0

    def next(self) -> Optional[str]:
        """Pick next session using round-robin + LRU.
        Returns projectId or None if no sessions available.
        """
        if not _token_store:
            return None

        sessions = list(_token_store.items())
        # Filter only sessions with valid tokens
        valid = [(pid, s) for pid, s in sessions if s.access_token]
        if not valid:
            return None

        # Sort by last_used time (ascending) to pick least recently used
        valid.sort(key=lambda x: x[1].last_used)

        # Pick the least recently used session
        chosen_pid, chosen_session = valid[0]
        chosen_session.last_used = time.time()
        chosen_session.use_count += 1
        logger.debug(f"SessionRotator: picked {chosen_pid[:8]}... (used {chosen_session.use_count}x)")
        return chosen_pid


_session_rotator = SessionRotator()


async def _refresh_access_token(project_id: str) -> Optional[str]:
    session_data = _token_store.get(project_id)
    if not session_data or not session_data.cookies:
        return None

    tag = f"[{project_id[:8]}]"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                SESSION_REFRESH_URL,
                headers={
                    "Cookie": session_data.cookies,
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                },
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    logger.warning(f"{tag} Token refresh failed: HTTP {resp.status}")
                    return None
                data = await resp.json()
                new_token = data.get("access_token")
                if not new_token:
                    logger.warning(f"{tag} Token refresh: no access_token in response")
                    return None
                expires_str = data.get("expires", "")
                session_data.access_token = new_token
                logger.info(f"{tag} Token refreshed OK, expires={expires_str}")
                return new_token
    except Exception as e:
        logger.error(f"{tag} Token refresh error: {e}")
        return None


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class ImageReference(BaseModel):
    base64: str = ""
    url: Optional[str] = None              # base64 HOAC url (https, <= 10 MB, file anh)
    mimeType: str = "image/jpeg"
    fileName: Optional[str] = None


class ImageGenerateRequest(BaseModel):
    accessToken: str = ""
    projectId: str = "auto"
    promptText: str
    aspectRatio: str = "IMAGE_ASPECT_RATIO_SQUARE"
    imageModel: str = "GEM_PIX_2"
    seed: Optional[int] = None
    cookies: str = ""
    # Single image (backward compatible)
    referenceImageBase64: Optional[str] = None
    referenceImageMimeType: str = "image/jpeg"
    referenceImageFileName: Optional[str] = None
    # Multiple images
    referenceImages: Optional[List[ImageReference]] = None


class ImageUpscaleRequest(BaseModel):
    accessToken: str
    projectId: str
    mediaId: str
    targetResolution: str = "UPSAMPLE_IMAGE_RESOLUTION_4K"


class ReferenceImage(BaseModel):
    base64: str = ""
    url: Optional[str] = None
    mimeType: str = "image/jpeg"
    aspectRatio: str = "IMAGE_ASPECT_RATIO_LANDSCAPE"


class ReferenceVideo(BaseModel):
    base64: str = ""
    url: Optional[str] = None
    mimeType: str = "video/mp4"


OMNI_MODELS = {"abra_edit"}


class VideoGenerateRequest(BaseModel):
    accessToken: str = ""
    projectId: str = "auto"
    promptText: str
    aspectRatio: str = "VIDEO_ASPECT_RATIO_LANDSCAPE"
    videoModelKey: str = "veo_3_1_t2v_fast_4s"
    seed: Optional[int] = None
    # I2V: start frame
    startImageBase64: Optional[str] = None
    startImageUrl: Optional[str] = None
    startImageMimeType: str = "image/jpeg"
    startImageAspectRatio: str = "IMAGE_ASPECT_RATIO_LANDSCAPE"
    # I2V-FL: end frame
    endImageBase64: Optional[str] = None
    endImageUrl: Optional[str] = None
    endImageMimeType: str = "image/jpeg"
    endImageAspectRatio: str = "IMAGE_ASPECT_RATIO_LANDSCAPE"
    # R2V / Edit: separate fields for images, videos, audio
    referenceImages: Optional[List[ReferenceImage]] = None
    referenceVideos: Optional[List[ReferenceVideo]] = None
    referenceAudio: Optional[str] = None
    # Edit Video: frame range (only used when referenceVideos present)
    startFrameIndex: int = 0
    endFrameIndex: int = 240
    cookies: str = ""


class VideoEditRequest(BaseModel):
    accessToken: str = ""
    projectId: str = "auto"
    promptText: str
    aspectRatio: str = "VIDEO_ASPECT_RATIO_LANDSCAPE"
    videoModelKey: str = "abra_edit"
    seed: Optional[int] = None
    # Source video: mediaId (pre-uploaded) OR url (server downloads+uploads)
    videoMediaId: str = ""
    videoUrl: Optional[str] = None
    videoMimeType: str = "video/mp4"
    startFrameIndex: int = 0
    endFrameIndex: int = 240
    # Reference images (optional, 1-3)
    referenceImages: Optional[List[ReferenceImage]] = None
    referenceAudio: Optional[str] = None


class VideoUploadRequest(BaseModel):
    accessToken: str = ""
    projectId: str = "auto"
    videoBase64: str = ""
    url: Optional[str] = None
    mimeType: str = "video/mp4"
    fileName: Optional[str] = None


class VideoUpscaleRequest(BaseModel):
    accessToken: str
    projectId: str
    videoMediaId: str
    resolution: str = "VIDEO_RESOLUTION_1080P"
    aspectRatio: str = "VIDEO_ASPECT_RATIO_LANDSCAPE"
    videoModelKey: str = "veo_3_1_upsampler_1080p"
    seed: Optional[int] = None


class VideoStatusOperation(BaseModel):
    operationName: str
    sceneId: str = ""


class VideoStatusRequest(BaseModel):
    accessToken: str
    projectId: str = ""
    cookies: str = ""
    operations: List[VideoStatusOperation]


class SessionRegisterRequest(BaseModel):
    projectId: str
    accessToken: str
    cookies: str


# ---------------------------------------------------------------------------
# Session management endpoints
# ---------------------------------------------------------------------------

@router.post("/sessions/register")
async def register_session(req: SessionRegisterRequest):
    """Register session cookies for auto token refresh."""
    _token_store[req.projectId] = TokenSession(
        access_token=req.accessToken,
        cookies=req.cookies,
    )
    logger.info(f"[{req.projectId[:8]}] Session registered")
    return {"success": True, "projectId": req.projectId}


@router.get("/sessions/list")
async def list_sessions():
    """List registered sessions (no secrets)."""
    return {
        "sessions": [
            {"projectId": pid, "hasToken": bool(s.access_token), "hasCookies": bool(s.cookies)}
            for pid, s in _token_store.items()
        ]
    }


@router.delete("/sessions/{project_id}")
async def delete_session(project_id: str):
    """Remove a registered session."""
    if project_id in _token_store:
        del _token_store[project_id]
    return {"success": True}


@router.post("/sessions/refresh/{project_id}")
async def manual_refresh(project_id: str):
    """Manually trigger token refresh for a project."""
    new_token = await _refresh_access_token(project_id)
    if not new_token:
        raise HTTPException(400, "Token refresh failed - check cookies")
    return {"success": True, "accessToken": new_token}


@router.get("/sessions/next")
async def next_session():
    """Get next session in round-robin rotation (for external clients)."""
    picked = _session_rotator.next()
    if not picked:
        raise HTTPException(404, "No sessions available")
    return {"projectId": picked}


@router.get("/sessions/stats")
async def session_stats():
    """Get usage stats for all sessions."""
    stats = []
    for pid, s in _token_store.items():
        stats.append({
            "projectId": pid,
            "hasToken": bool(s.access_token),
            "hasCookies": bool(s.cookies),
            "lastUsed": s.last_used,
            "useCount": s.use_count,
        })
    stats.sort(key=lambda x: x["lastUsed"], reverse=True)
    return {"sessions": stats, "total": len(stats)}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

CAPTCHA_MINT_TIMEOUT = 45
CAPTCHA_QUEUE_TIMEOUT = 60


async def _timed_mint(minter, action: str, use_pool: bool = True) -> str:
    """Lay token: tu pool mint san neu bat (FC_MINT_POOL_SIZE), khong thi mint ngay. Log thoi gian cho.

    use_pool=False cho upscale: upsampleImage tu choi token lay tu pool ("reCAPTCHA evaluation
    failed", 429) 5/5 lan, ke ca token moi 1.1s tuoi; token mint ngay thi luon qua (do 2026-09-26).
    """
    from ..captcha.local_pool import get_local_pool
    t0 = time.time()
    pool = get_local_pool() if use_pool else None
    if pool:
        token, src, age_ms = await pool.get(action)
        note = f"pool, token tuoi {age_ms}ms" if src == "pool" else "pool rong -> mint ngay"
    else:
        token, note = await minter.mint(action), "khong pool"
    logger.info(f"Mint {action}: cho {int((time.time() - t0) * 1000)}ms ({note})")
    return token


async def _mint_recaptcha(action: str, use_pool: bool = True) -> str:
    """Mint reCAPTCHA token.

    Uu tien PristineMinter: Flow dau doc grecaptcha.enterprise.execute de ep
    action="extension_hijack_detected", nen token tu captcha service cu luon bi
    Google tra PUBLIC_ERROR_UNUSUAL_ACTIVITY. Xem app/captcha/pristine.py.
    Neu pristine that bai (khong co Chrome/CDP) thi rot ve service cu.

    FC_MINT_SERVICE_URL co gia tri -> lay token tu mint service dung chung
    (app/mint_service), instance nay khong can browser rieng.
    """
    from ..captcha import remote
    if remote.enabled():
        try:
            return await remote.mint_remote(action)
        except Exception as e:
            logger.error(f"Mint service that bai: {e}")
            raise HTTPException(503, f"reCAPTCHA failed: {e}")

    from ..captcha.pristine import RendererHungError, get_pristine_minter
    minter = get_pristine_minter()

    hung = False
    try:
        token = await _timed_mint(minter, action, use_pool)
        await _capture_browser_headers(minter)
        return token
    except Exception as e:
        hung = isinstance(e, RendererHungError)
        logger.warning(f"Pristine mint lan 1 that bai ({e!r}) - "
                       f"{'khoi dong lai' if hung else 'thu bat'} Chrome roi mint lai")

    # Nguyen nhan pho bien nhat: Chrome chua chay tren CDP port do. Nho captcha
    # service bat Chrome len roi mint lai bang pristine. Chrome treo renderer van
    # nghe CDP nen ensure_chrome() coi la song -> phai kill roi bat lai.
    try:
        mgr = get_captcha_service()
        services = getattr(mgr, "_services", None) or []
        if services:
            from ..captcha.service import _executor
            loop = asyncio.get_running_loop()
            await minter.close()
            start = services[0].restart_chrome if hung else services[0].ensure_chrome
            port = await loop.run_in_executor(_executor, start)
            logger.info(f"Da {'khoi dong lai' if hung else 'bat'} Chrome tren CDP port {port}, "
                        f"mint lai bang pristine")
            minter.cdp_port = port
            token = await minter.mint(action)
            await _capture_browser_headers(minter)
            return token
    except Exception as e:
        logger.error(f"Pristine mint lan 2 that bai: {e!r}")

    # Duong cu mint bang grecaptcha.enterprise.execute da bi Flow dau doc
    # (action bi ep thanh "extension_hijack_detected") -> Google gan nhu chac chan
    # tra 403 PUBLIC_ERROR_UNUSUAL_ACTIVITY. Chi dung nhu phuong an cuoi.
    logger.error(
        "CANH BAO: roi ve captcha service cu. Token nay gan nhu chac chan bi tu choi "
        "(PUBLIC_ERROR_UNUSUAL_ACTIVITY). Kiem tra Chrome tren CDP port va dang nhap Flow."
    )
    service = get_captcha_service()
    try:
        result = await asyncio.wait_for(service.get_token(action), timeout=CAPTCHA_MINT_TIMEOUT)
    except asyncio.TimeoutError:
        raise HTTPException(503, f"reCAPTCHA mint timeout ({CAPTCHA_MINT_TIMEOUT}s)")

    if result.token:
        return result.token

    if result.error and "Cooldown" in result.error:
        job = job_queue.submit(action, None, None)
        asyncio.ensure_future(job_queue.run_worker(job, service))
        deadline = time.time() + CAPTCHA_QUEUE_TIMEOUT
        while time.time() < deadline:
            j = job_queue.get(job.id)
            if j and j.status == JobStatus.COMPLETED:
                return j.token
            if j and j.status in (JobStatus.FAILED, JobStatus.TIMEOUT):
                raise HTTPException(503, f"reCAPTCHA failed: {j.error}")
            await asyncio.sleep(1)
        raise HTTPException(503, "Timeout waiting for reCAPTCHA token")

    raise HTTPException(503, f"reCAPTCHA failed: {result.error}")


def _client_context(
    project_id: str,
    recaptcha_token: str,
    paygate_tier: Optional[str] = "PAYGATE_TIER_TWO",
) -> dict:
    ctx: dict = {
        "recaptchaContext": {
            "token": recaptcha_token,
            "applicationType": "RECAPTCHA_APPLICATION_TYPE_WEB",
        },
        "projectId": project_id,
        "tool": "PINHOLE",
        "sessionId": f";{int(time.time() * 1000)}",
    }
    if paygate_tier:
        ctx["userPaygateTier"] = paygate_tier
    return ctx


def _pick_session(project_id: str, access_token: str) -> tuple[str, str]:
    """Pick session with round-robin rotation.
    If projectId is "auto" or empty, rotate through available sessions.
    Returns (resolved_project_id, resolved_access_token).
    """
    # Token client gui luon dung nguyen van, khong thay bang token da luu cua project
    # (token luu tu lan gui cookies truoc co the da het han -> Google 401).
    if project_id and project_id != "auto":
        if access_token:
            return project_id, access_token
        # Chi dinh project ma khong kem token: khong xoay vong sang project cua nguoi khac.
        raise HTTPException(401, detail={
            "success": False,
            "error": "CREDENTIALS_MISSING",
            "message": "Thiếu accessToken cho projectId đã chỉ định.",
            "statusCode": 401,
        })

    picked_pid = _session_rotator.next()
    if picked_pid:
        stored = _token_store[picked_pid]
        logger.info(f"Auto-rotate: picked session {picked_pid[:8]}...")
        return picked_pid, stored.access_token

    if access_token:
        return project_id, access_token

    raise HTTPException(401, detail={
        "success": False,
        "error": "CREDENTIALS_MISSING",
        "message": "Không có session nào. Truyền accessToken + projectId hoặc đăng ký session trước.",
        "statusCode": 401,
    })


# UA + Client Hints cua trinh duyet da mint token (None -> dung ban hardcode duoi).
# Token sinh tu Chrome X ma request tu xung Chrome Y la mot diem lech co the bi soi.
_browser_headers: Optional[dict] = None


def _client_hint_headers(info: dict) -> dict:
    """{ua, brands, mobile, platform} (tu PristineMinter.user_agent) -> header HTTP."""
    # Headless de lo "HeadlessChrome" trong UA/brand -> doi ve Chrome thuong.
    h = {"User-Agent": info["ua"].replace("HeadlessChrome", "Chrome")}
    if info.get("brands"):
        h["sec-ch-ua"] = ", ".join(
            '"%s";v="%s"' % ("Google Chrome" if b["brand"] == "HeadlessChrome" else b["brand"], b["version"])
            for b in info["brands"]
        )
        h["sec-ch-ua-mobile"] = "?1" if info.get("mobile") else "?0"
    if info.get("platform"):
        h["sec-ch-ua-platform"] = '"%s"' % info["platform"]
    return h


async def _capture_browser_headers(minter) -> None:
    """Lay header that cua trinh duyet mint token. Loi khong duoc lam hong lan mint."""
    global _browser_headers
    try:
        info = await minter.user_agent()        # cache trong minter, chi goi CDP lan dau
        new = _client_hint_headers(info)
    except Exception as e:
        logger.warning(f"Khong lay duoc UA trinh duyet, dung UA hardcode: {e}")
        return
    if new != _browser_headers:
        _browser_headers = new
        logger.info(f"Header goi Google theo trinh duyet: UA={new['User-Agent']} | "
                    f"sec-ch-ua={new.get('sec-ch-ua')}")


def _headers(access_token: str, cookies: str = "") -> dict:
    h = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "text/plain;charset=UTF-8",
        "Origin": "https://flow.google.com",
        "Referer": "https://flow.google.com/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
        "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "cross-site",
    }
    if _browser_headers:
        h.update(_browser_headers)
    if cookies:
        h["Cookie"] = cookies
    return h


IMAGE_DOWNLOAD_MAX_BYTES = 10 * 1024 * 1024
VIDEO_DOWNLOAD_MAX_BYTES = 200 * 1024 * 1024
DOWNLOAD_MAX_REDIRECTS = 3
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def _download_error(code: str, message: str) -> HTTPException:
    return HTTPException(400, detail={
        "success": False, "error": code, "message": message, "statusCode": 400,
    })


def _is_public_ip(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _check_download_url(url: str) -> None:
    """Chi nhan https + host cong khai. IP literal phai check o day vi aiohttp bo qua resolver."""
    try:
        u = URL(url)
    except ValueError:
        raise _download_error("INVALID_URL", "URL không hợp lệ.")
    if u.scheme != "https":
        raise _download_error("URL_NOT_HTTPS", "Chỉ chấp nhận URL https://.")
    host = (u.raw_host or "").strip("[]").rstrip(".").lower()
    if not host:
        raise _download_error("INVALID_URL", "URL không có host.")
    if u.user or u.password:
        raise _download_error("INVALID_URL", "URL không được chứa user/password.")
    if host == "localhost" or host.endswith(".localhost"):
        raise _download_error("URL_BLOCKED", "Không cho phép tải từ địa chỉ nội bộ.")
    # Cung heuristic voi aiohttp.helpers.is_ip_address: host kieu nay di thang toi OS, bo qua resolver.
    # OS hieu ca "2130706433", "127.1" la 127.0.0.1 -> chi nhan IP viet chuan va cong khai.
    if ":" in host or host.replace(".", "").isdigit():
        if not _is_public_ip(host):
            raise _download_error("URL_BLOCKED", "Không cho phép tải từ địa chỉ nội bộ.")


class _PublicOnlyResolver(AbstractResolver):
    """Loc IP noi bo ngay luc resolve -> ket noi dung IP da kiem tra (chan DNS rebinding)."""

    def __init__(self):
        self._inner = DefaultResolver()

    async def resolve(self, host, port=0, family=socket.AF_INET):
        addrs = await self._inner.resolve(host, port, family)
        public = [a for a in addrs if _is_public_ip(a["host"])]
        if not public:
            raise OSError(f"{host} chỉ trỏ tới địa chỉ nội bộ")
        return public

    async def close(self):
        await self._inner.close()


def _sniff_image_mime(data: bytes) -> Optional[str]:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis", b"heic", b"heix", b"mif1", b"msf1"):
        return "image/avif" if data[8:12] in (b"avif", b"avis") else "image/heic"
    return None


async def _safe_fetch(url: str, max_bytes: int, timeout_s: int, image_only: bool) -> bytes:
    """GET an toan: https, IP cong khai, tu theo redirect (kiem tra tung buoc), gioi han dung luong.

    ssl=False giu nguyen vi images.plenxai.com tung het han cert (commit 54a55e5).
    """
    connector = aiohttp.TCPConnector(ssl=False, resolver=_PublicOnlyResolver())
    timeout = aiohttp.ClientTimeout(total=timeout_s)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        for _ in range(DOWNLOAD_MAX_REDIRECTS + 1):
            _check_download_url(url)
            try:
                async with session.get(url, allow_redirects=False) as resp:
                    if resp.status in _REDIRECT_STATUSES:
                        loc = resp.headers.get("Location")
                        if not loc:
                            raise _download_error("DOWNLOAD_FAILED", f"Redirect HTTP {resp.status} không có Location.")
                        url = str(resp.url.join(URL(loc)))
                        continue
                    if resp.status != 200:
                        raise _download_error("DOWNLOAD_FAILED", f"Không thể download từ URL: HTTP {resp.status}")
                    if image_only:
                        ctype = resp.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                        if ctype and not ctype.startswith("image/") and ctype not in (
                                "application/octet-stream", "binary/octet-stream"):
                            raise _download_error("NOT_AN_IMAGE", f"URL không trả về ảnh (Content-Type: {ctype}).")
                    too_big = _download_error(
                        "DOWNLOAD_TOO_LARGE", f"File vượt quá giới hạn {max_bytes // (1024 * 1024)} MB.")
                    if resp.content_length is not None and resp.content_length > max_bytes:
                        raise too_big
                    buf = bytearray()
                    async for chunk in resp.content.iter_chunked(64 * 1024):
                        buf.extend(chunk)
                        if len(buf) > max_bytes:
                            raise too_big
                    data = bytes(buf)
            except aiohttp.ClientError as e:
                raise _download_error("DOWNLOAD_FAILED", f"Không thể download từ URL: {e}")
            except asyncio.TimeoutError:
                raise _download_error("DOWNLOAD_FAILED", f"Download quá {timeout_s}s.")
            if image_only and not _sniff_image_mime(data):
                raise _download_error("NOT_AN_IMAGE", "Nội dung tải về không phải file ảnh hợp lệ.")
            logger.info(f"Downloaded {len(data)//1024}KB from {url[:80]}")
            return data
    raise _download_error("TOO_MANY_REDIRECTS", f"URL redirect quá {DOWNLOAD_MAX_REDIRECTS} lần.")


async def _download_image_url(url: str, timeout_s: int = 60, min_size: int = 0) -> bytes:
    """Tai anh tu URL client gui (referenceImages / start-end frame): toi da 10 MB, chi file anh."""
    data = await _safe_fetch(url, IMAGE_DOWNLOAD_MAX_BYTES, timeout_s, image_only=True)
    if min_size and len(data) < min_size:
        raise _download_error("DOWNLOAD_TOO_SMALL", f"File download quá nhỏ ({len(data)} bytes). Kiểm tra URL.")
    return data


async def _download_url(url: str, timeout_s: int = 120, min_size: int = 0) -> bytes:
    """Tai video tu URL client gui (referenceVideos / videoUrl). Cung luat mang voi anh, gioi han 200 MB."""
    data = await _safe_fetch(url, VIDEO_DOWNLOAD_MAX_BYTES, timeout_s, image_only=False)
    if min_size and len(data) < min_size:
        raise _download_error("DOWNLOAD_TOO_SMALL", f"File download quá nhỏ ({len(data)} bytes). Kiểm tra URL.")
    return data


FLOW_MAX_RETRIES = 3
FLOW_RETRY_DELAY = 10
UPLOAD_RETRY_DELAY = 3

ERROR_MESSAGES_VI = {
    # Policy / Content filters
    "PUBLIC_ERROR_PROMINENT_PEOPLE_UPLOAD": "Ảnh chứa người nổi tiếng - Google không cho phép upload",
    "PUBLIC_ERROR_PROMINENT_PEOPLE": "Video chứa người nổi tiếng - không được phép sử dụng",
    "PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED": "Nội dung chứa người nổi tiếng - không cho phép tạo",
    "PUBLIC_ERROR_SEXUAL": "Vi phạm chính sách nội dung người lớn",
    "PUBLIC_ERROR_UNSAFE": "Nội dung không an toàn - vi phạm chính sách",
    "PUBLIC_ERROR_UNSAFE_GENERATION": "Nội dung không an toàn - vi phạm chính sách",
    "PUBLIC_ERROR_VIOLENCE": "Nội dung chứa bạo lực",
    "PUBLIC_ERROR_IP_INPUT_IMAGE": "Ảnh vi phạm bản quyền sở hữu trí tuệ (IP)",
    "PUBLIC_ERROR_IMAGE_OUTPUT_IP_FILTER": "Ảnh đầu ra vi phạm bản quyền sở hữu trí tuệ (IP)",
    "PUBLIC_ERROR_MINOR_UPLOAD": "Ảnh chứa trẻ vị thành niên - không cho phép upload",
    "PUBLIC_ERROR_CHILD_SAFETY": "Vi phạm chính sách bảo vệ trẻ em",
    "PUBLIC_ERROR_DECEPTIVE": "Nội dung lừa đảo hoặc gây hiểu lầm",
    "PUBLIC_ERROR_HATE_SPEECH": "Nội dung chứa ngôn từ thù địch",
    "PUBLIC_ERROR_DANGEROUS": "Nội dung nguy hiểm hoặc có hại",
    "PUBLIC_ERROR_AUDIO_FILTERED": "Audio bị lọc do vi phạm chính sách",
    "PUBLIC_ERROR_NSFW_FILTER_TRIGGERED": "Vi phạm chính sách nội dung người lớn",
    "PUBLIC_ERROR_SAFETY_FILTER_TRIGGERED": "Nội dung bị chặn bởi bộ lọc an toàn",
    "SEXUALLY_EXPLICIT": "Vi phạm chính sách nội dung người lớn",
    # Generation errors
    "PUBLIC_ERROR_IMAGE_GENERATION_FAILED": "Tạo ảnh thất bại",
    "PUBLIC_ERROR_VIDEO_GENERATION_FAILED": "Tạo video thất bại",
    # Quota / Auth / Rate
    "PUBLIC_ERROR_UNUSUAL_ACTIVITY": "Hoạt động bất thường, đang thử lại...",
    "PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC": "Quá nhiều request, vui lòng chờ 20s",
    "PUBLIC_ERROR_RATE_LIMIT_EXCEEDED": "Vượt quá giới hạn tốc độ, vui lòng thử lại sau",
    "PUBLIC_ERROR_QUOTA_EXCEEDED": "Hết credit, vui lòng nạp thêm",
}


def _google_error_fields(text: str) -> tuple[str, str]:
    """(status, message) trong body loi Google, vd ("INTERNAL", "Internal error encountered.")."""
    try:
        err = json.loads(text).get("error") or {}
        return str(err.get("status") or ""), str(err.get("message") or "")[:300]
    except (json.JSONDecodeError, AttributeError):
        return "", text[:300].strip()


def _parse_flow_error(text: str, status_code: int) -> tuple[str, str, bool]:
    """Parse Flow API error. Returns (reason, vi_message, is_retryable)."""
    reason = ""
    try:
        data = json.loads(text)
        details = data.get("error", {}).get("details", [])
        for d in details:
            if d.get("reason"):
                reason = d["reason"]
                break
    except (json.JSONDecodeError, KeyError):
        pass

    is_retryable = status_code == 503
    vi_msg = ERROR_MESSAGES_VI.get(reason)
    if not vi_msg:
        lower = text.lower()
        if "content moderation" in lower or "sexually_explicit" in lower:
            vi_msg = "Nội dung không vượt qua kiểm duyệt"
        elif status_code == 401:
            vi_msg = "Token xác thực hết hạn hoặc không hợp lệ"
        elif status_code == 403:
            if "unusual" in lower or "activity" in lower:
                vi_msg = "IP bị đánh dấu hoạt động bất thường (captcha score thấp)"
            else:
                vi_msg = "Không có quyền truy cập"
        elif status_code == 400:
            if "invalid value" in lower and "aspect_ratio" in lower:
                vi_msg = "aspectRatio không hợp lệ. Dùng VIDEO_ASPECT_RATIO_LANDSCAPE hoặc VIDEO_ASPECT_RATIO_PORTRAIT"
            elif "unknown name" in lower:
                vi_msg = f"Payload chứa field không hợp lệ: {text[:200]}"
            else:
                vi_msg = f"Request không hợp lệ: {text[:200]}"
        elif "upload" in lower:
            vi_msg = "Lỗi upload media"
        elif "video" in lower:
            vi_msg = "Lỗi tạo video"
        elif "image" in lower:
            vi_msg = "Lỗi tạo ảnh"
        else:
            vi_msg = f"Lỗi tạo nội dung ({status_code})"

    return reason, vi_msg, is_retryable


import os as _os

# Bat lai log payload khi can debug: FC_LOG_PAYLOAD=1 (van che token/anh)
_LOG_PAYLOAD = _os.getenv("FC_LOG_PAYLOAD", "").strip() in ("1", "true", "yes")

# Field khong bao gio duoc ghi ra log
_SECRET_KEYS = {"token", "imagebytes", "videobytes", "encodedimage", "base64",
                "authorization", "cookie", "cookies", "accesstoken", "access_token"}


def _redact_payload(obj, _depth: int = 0):
    """Thay noi dung nhay cam bang mo ta ngan gon, giu nguyen cau truc."""
    if _depth > 8:
        return "<...>"
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k.lower() in _SECRET_KEYS and isinstance(v, str):
                out[k] = f"<{k}: {len(v)} chars>"
            else:
                out[k] = _redact_payload(v, _depth + 1)
        return out
    if isinstance(obj, list):
        if len(obj) > 5:
            return [_redact_payload(x, _depth + 1) for x in obj[:5]] + [f"<+{len(obj) - 5} items>"]
        return [_redact_payload(x, _depth + 1) for x in obj]
    if isinstance(obj, str) and len(obj) > 200:
        return f"<str {len(obj)} chars>"
    return obj


def _summarize_payload(body) -> str:
    """Mot dong tom tat cai gi dang duoc gui, khong lo du lieu."""
    if not isinstance(body, dict):
        return "no-body"
    bits = []
    reqs = body.get("requests")
    if isinstance(reqs, list) and reqs:
        bits.append(f"requests={len(reqs)}")
        r0 = reqs[0] if isinstance(reqs[0], dict) else {}
        for key in ("imageModelName", "videoModelKey", "imageAspectRatio", "aspectRatio",
                    "resolution", "seed"):
            if r0.get(key) is not None:
                bits.append(f"{key}={r0[key]}")
        if r0.get("imageInputs"):
            bits.append(f"imageInputs={len(r0['imageInputs'])}")
        if r0.get("referenceImages"):
            bits.append(f"refImages={len(r0['referenceImages'])}")
        for key in ("startImage", "endImage", "videoInput"):
            if r0.get(key):
                bits.append(key)
    if body.get("media"):
        bits.append(f"media={len(body['media'])}")
    if body.get("mediaId"):
        bits.append("mediaId=" + str(body["mediaId"])[:8])
    if body.get("targetResolution"):
        bits.append(str(body["targetResolution"]))
    ctx = body.get("clientContext") or {}
    if ctx.get("recaptchaContext", {}).get("token"):
        bits.append("rcap=ok")
    return " ".join(bits) or "(payload trong)"


# ---------------------------------------------------------------------------
# Fallback qua proxy: goi Google bang IP that truoc; bi tu choi thi goi lai qua
# proxy cung IP voi Chrome da mint token (app/captcha/proxy.py).
# ---------------------------------------------------------------------------

# Loi goi lai qua proxy khi dang di IP that. TOO_MUCH_TRAFFIC van fail fast (khong goi lai) —
# nhung do 2026-11-28 cho thay IP CO anh huong: gan proxy rieng cho instance (proxy_api_first)
# lam 429 tu 71-100% xuong 0% tren 4 instance trong cung khung gio.
_PROXY_FALLBACK_REASONS = {"PUBLIC_ERROR_UNUSUAL_ACTIVITY"}
_TOO_MUCH_TRAFFIC = "PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC"
_proxy_sticky_until = 0.0


def _fallback_proxy_url() -> Optional[str]:
    """URL proxy HTTP cho aiohttp. None = khong cau hinh proxy / relay chua chay / proxy socks tinh."""
    mgr = configure_proxy(settings.proxy, settings.proxy_api_url,
                          settings.proxy_type, settings.proxy_relay_port)
    return mgr.aiohttp_proxy() if mgr else None


def _initial_proxy_url() -> Optional[str]:
    """Proxy cho lan goi Google DAU TIEN: co proxy + proxy_api_first -> luon qua proxy; kieu cu
    chi trong cua so sticky sau mot lan proxy cuu thanh cong; None = IP that."""
    if settings.proxy_api_first or time.time() < _proxy_sticky_until:
        return _fallback_proxy_url()
    return None


def _recaptcha_contexts(obj):
    """Moi recaptchaContext co token trong body (clientContext va requests[].clientContext)."""
    if isinstance(obj, dict):
        ctx = obj.get("recaptchaContext")
        if isinstance(ctx, dict) and "token" in ctx:
            yield ctx
        for v in obj.values():
            if isinstance(v, (dict, list)):
                yield from _recaptcha_contexts(v)
    elif isinstance(obj, list):
        for v in obj:
            if isinstance(v, (dict, list)):
                yield from _recaptcha_contexts(v)


async def _prepare_proxy_retry(url: str, body: Optional[dict], tag: str, why: str) -> Optional[str]:
    """Chuan bi goi lai qua proxy. Token cu Google da dung -> mint token moi. None = khong fallback duoc."""
    proxy_url = _fallback_proxy_url()
    if not proxy_url:
        return None
    ctxs = list(_recaptcha_contexts(body)) if body else []
    if ctxs:
        token = await _mint_recaptcha("VIDEO_GENERATION" if "/video:" in url else "IMAGE_GENERATION")
        for ctx in ctxs:
            ctx["token"] = token
    logger.warning(f"{tag} {why} bang IP that -> goi lai qua proxy {_safe_proxy(proxy_url)}"
                   f"{' voi token moi' if ctxs else ''}")
    return proxy_url


def _safe_proxy(url: Optional[str]) -> str:
    """URL proxy de ghi log: bo user:pass (http://user:pass@h:p -> http://***@h:p)."""
    return re.sub(r"//[^/@]+@", "//***@", url or "")


async def _flow_request(
    method: str,
    url: str,
    access_token: str,
    body: dict = None,
    timeout_s: int = 120,
    project_id: str = "",
) -> dict:
    global _proxy_sticky_until
    tag = f"[{project_id[:8]}]" if project_id else ""
    current_token = access_token
    token_refreshed = False
    endpoint_short = url.split("?")[0].split("/")[-1]

    # Log outgoing payload summary (model name, num imageInputs)
    if body and "batchGenerateImages" in url:
        try:
            req_item = body.get("requests", [{}])[0]
            model = req_item.get("imageModelName", "?")
            inputs_count = len(req_item.get("imageInputs", []))
            aspect = req_item.get("imageAspectRatio", "?")
            logger.info(f"{tag} → batchGenerateImages payload: model={model} inputs={inputs_count} aspect={aspect}")
        except Exception:
            pass

    # Extract recaptcha token preview for correlation (first 30 chars)
    rcap_preview = ""
    session_id = ""
    batch_id = ""
    if body:
        try:
            ctx = body.get("clientContext") or (body.get("requests", [{}])[0].get("clientContext") if body.get("requests") else {})
            rcap = ctx.get("recaptchaContext", {}).get("token", "")
            rcap_preview = f"len={len(rcap)}" if rcap else "<no-token>"
            session_id = ctx.get("sessionId", "")
            batch_id = body.get("mediaGenerationContext", {}).get("batchId", "")
        except Exception:
            pass

    # Ngat mach theo tai khoan: chi tinh lenh co reCAPTCHA (tao / upscale), khong tinh poll / upload.
    # (upload co the kem captcha khi bi 429 THROTTLED, xem _upload_with_captcha_retry — van khong tinh.)
    has_rcap = (bool(body) and not endpoint_short.startswith("upload")
                and next(_recaptcha_contexts(body), None) is not None)
    guard = get_account_guard()
    if has_rcap:
        guard.check(project_id)        # lop chan du phong; handler da chan truoc khi mint

    cookies = _token_store[project_id].cookies if project_id and project_id in _token_store else ""
    req_headers = _headers(current_token, cookies)

    # Log tom tat, KHONG in payload tho: payload chua recaptcha token, Bearer token,
    # cookie va imageBytes base64 (co the hang MB) -> vua lo bi mat vua phinh log.
    # Dat FC_LOG_PAYLOAD=1 de bat lai khi can debug (payload van duoc che bot).
    logger.info(f"{tag} → {method} {endpoint_short} | {_summarize_payload(body)}")
    if _LOG_PAYLOAD:
        try:
            logger.info("Payload (redacted):\n%s"
                        % json.dumps(_redact_payload(body), ensure_ascii=False, indent=2))
        except Exception:
            logger.info("Payload: <khong serialize duoc>")

    # Co proxy: di thang qua proxy ngay tu dau (proxy_api_first) — token mint qua proxy ma goi
    # API bang IP that thi Google tra 403 UNUSUAL_ACTIVITY. Kieu cu (proxy_api_first=False):
    # chi trong cua so sticky sau mot lan proxy cuu thanh cong.
    proxy_url = _initial_proxy_url()
    proxy_tried = proxy_url is not None
    rescued = False

    async with aiohttp.ClientSession() as session:
        attempt = 0
        while attempt < FLOW_MAX_RETRIES:
            attempt += 1
            if proxy_url:                       # proxy co the vua xoay sang IP moi
                proxy_url = _fallback_proxy_url() or proxy_url
            req_start = time.time()
            try:
                async with session.request(
                    method,
                    url,
                    headers=req_headers,
                    json=body,
                    proxy=proxy_url,
                    timeout=aiohttp.ClientTimeout(total=timeout_s),
                ) as resp:
                    elapsed_ms = int((time.time() - req_start) * 1000)
                    # Capture key Google response headers
                    google_headers = {
                        k: v for k, v in resp.headers.items()
                        if k.lower().startswith(("x-google", "x-goog", "x-debug", "alt-svc", "server", "via"))
                    }
                    if resp.status == 200:
                        logger.info(
                            f"{tag} ✅ {endpoint_short} {resp.status} {elapsed_ms}ms | "
                            f"sid={session_id} batch={batch_id[:8]} rcap={rcap_preview}"
                            f"{' | via proxy' if proxy_url else ''}"
                        )
                        if has_rcap:
                            guard.record(project_id, None)
                        if rescued and settings.proxy_sticky_s > 0:
                            _proxy_sticky_until = time.time() + settings.proxy_sticky_s
                            logger.info(f"{tag} Proxy cuu thanh cong -> {settings.proxy_sticky_s}s toi "
                                        f"goi Google thang qua proxy")
                        return await resp.json()
                    text = await resp.text()
                    reason, vi_msg, is_retryable = _parse_flow_error(text, resp.status)
                    if resp.status == 404 and body:
                        _forget_uploads(body)     # media da nho co the da bi xoa tren Flow -> lan sau upload lai
                    if has_rcap and resp.status in (403, 429):
                        guard.record(project_id, reason)
                    pid_info = f" project={project_id}" if project_id else ""
                    logger.error(
                        f"{tag} ❌ {endpoint_short} {resp.status} [{reason}] {elapsed_ms}ms |{pid_info}"
                        f"{' via proxy' if proxy_url else ''} "
                        f"sid={session_id} batch={batch_id[:8]} rcap={rcap_preview} | "
                        f"google_headers={google_headers} | "
                        f"body_preview={text[:400]}"
                    )

                    if resp.status == 401 and not token_refreshed and project_id:
                        logger.info(f"{tag} Token expired, attempting auto-refresh...")
                        new_token = await _refresh_access_token(project_id)
                        if new_token:
                            current_token = new_token
                            token_refreshed = True
                            logger.info(f"{tag} Token refreshed, retrying request...")
                            continue
                        logger.warning(f"{tag} Token refresh failed, no cookies registered")

                    proxy_reasons = _PROXY_FALLBACK_REASONS | ({_TOO_MUCH_TRAFFIC} if settings.proxy_on_traffic else set())
                    if reason in proxy_reasons and not proxy_tried:
                        proxy_tried = True
                        fallback = await _prepare_proxy_retry(url, body, tag, reason)
                        if fallback:
                            proxy_url, rescued = fallback, True
                            attempt -= 1        # lan goi lai qua proxy khong tinh vao so lan retry
                            continue

                    if reason == "PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC":
                        logger.warning(f"{tag} Flow API rate-limited [{reason}]: {vi_msg} (no retry, no delay — fail fast)")
                        # Mint browser's cache/site data is what Flow rate-limits on;
                        # ask the shared mint service to clear it (min-gap throttled).
                        from ..captcha import remote
                        if remote.enabled():
                            asyncio.ensure_future(remote.request_clear())
                        raise HTTPException(resp.status, detail={
                            "success": False,
                            "error": reason,
                            "message": vi_msg,
                            "statusCode": resp.status,
                        })
                    if is_retryable and attempt < FLOW_MAX_RETRIES:
                        logger.warning(
                            f"{tag} Flow API {resp.status} [{reason}] (lần {attempt}/{FLOW_MAX_RETRIES}): {vi_msg}. "
                            f"Thử lại sau {FLOW_RETRY_DELAY}s..."
                        )
                        await asyncio.sleep(FLOW_RETRY_DELAY)
                        continue
                    # uploadImage / uploadUserImage hay 500 INTERNAL thoang qua (goi lai vai giay la qua).
                    # Upload khong ton credit, khong dung recaptcha -> goi lai an toan. Lenh generate thi
                    # KHONG: token recaptcha dung 1 lan + co the bi tru credit 2 lan.
                    if resp.status == 500 and "upload" in endpoint_short.lower() and attempt < FLOW_MAX_RETRIES:
                        logger.warning(f"{tag} {endpoint_short} 500 (lần {attempt}/{FLOW_MAX_RETRIES}), "
                                       f"thử lại sau {UPLOAD_RETRY_DELAY}s...")
                        await asyncio.sleep(UPLOAD_RETRY_DELAY)
                        continue
                    g_status, g_message = _google_error_fields(text)
                    raise HTTPException(resp.status, detail={
                        "success": False,
                        "error": reason or g_status or f"GOOGLE_HTTP_{resp.status}",
                        "message": (f"{vi_msg} — bước {endpoint_short}: Google trả HTTP {resp.status}"
                                    f"{' ' + g_status if g_status else ''}"
                                    f"{': ' + g_message if g_message else ''}"
                                    f"{f' (đã thử {attempt} lần)' if attempt > 1 else ''}"),
                        "statusCode": resp.status,
                        "step": endpoint_short,
                        "googleStatus": g_status,
                        "googleMessage": g_message,
                        "attempts": attempt,
                    })
            except (asyncio.TimeoutError, aiohttp.ClientError) as e:
                if isinstance(e, aiohttp.ClientProxyConnectionError):
                    # Proxy chet truoc han -> xin IP moi; lan retry duoi se dung IP moi.
                    mgr = get_proxy_manager()
                    if mgr:
                        mgr.request_rotate(f"aiohttp khong ket noi duoc proxy: {e}")
                elif isinstance(e, aiohttp.ClientConnectorError) and not proxy_tried:
                    # Chua gui duoc gi toi Google (loi ket noi, khong phai timeout) -> an toan de goi lai.
                    proxy_tried = True
                    fallback = await _prepare_proxy_retry(url, body, tag, "Khong ket noi duoc Google")
                    if fallback:
                        proxy_url, rescued = fallback, True
                        attempt -= 1
                        continue
                if attempt < FLOW_MAX_RETRIES:
                    logger.warning(f"{tag} Flow API connection error (lần {attempt}/{FLOW_MAX_RETRIES}): {e}. Thử lại...")
                    await asyncio.sleep(FLOW_RETRY_DELAY)
                    continue
                logger.error(f"{tag} Flow API connection error: {e}")
                kind = "quá thời gian" if isinstance(e, asyncio.TimeoutError) else "lỗi kết nối"
                raise HTTPException(502, detail={
                    "success": False,
                    "error": "GOOGLE_TIMEOUT" if isinstance(e, asyncio.TimeoutError) else "GOOGLE_CONNECTION_ERROR",
                    "message": (f"Không gọi được Google ở bước {endpoint_short} ({kind}"
                                f"{f' sau {timeout_s}s' if isinstance(e, asyncio.TimeoutError) else ''}: "
                                f"{type(e).__name__} {e}, đã thử {attempt} lần)"),
                    "statusCode": 502,
                    "step": endpoint_short,
                    "attempts": attempt,
                })


_KEY_LOOKAHEAD = 2


def _is_too_much_traffic(e: HTTPException) -> bool:
    return isinstance(e.detail, dict) and e.detail.get("error") == _TOO_MUCH_TRAFFIC


async def _flow_request_keys(
    method: str,
    url: str,
    access_token: str,
    body: dict,
    *,
    project_id: str,
    mint_fn,
    action: str = "VIDEO_GENERATION",
) -> dict:
    """_flow_request voi nhieu reCAPTCHA key (FC_KEY_RETRY_COUNT).

    Key 1 la token da nam trong body. Bi 429 TOO_MUCH_TRAFFIC -> doi
    FC_KEY_RETRY_DELAY_S giay, thay key ke tiep vao body, goi lai; het key thi
    bao loi. Loi khac van raise ngay nhu cu.
    """
    n = settings.key_retry_count
    if n <= 1:
        return await _flow_request(method, url, access_token, body, project_id=project_id)

    tag = f"[{project_id[:8]}]" if project_id else ""
    delay = settings.key_retry_delay_s
    # token hoac Exception (mint hong -> dung). Chi mint truoc toi da _KEY_LOOKAHEAD key:
    # token song ~120s, N lon (vd 70 key x 5s) ma mint het tu dau thi key sau het han.
    keys: asyncio.Queue = asyncio.Queue(maxsize=_KEY_LOOKAHEAD)

    async def _premint():
        for _ in range(n - 1):
            try:
                await keys.put(await mint_fn(action))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                await keys.put(e)
                return

    async def _next_key():
        if producer:
            await asyncio.sleep(delay)
            return await keys.get()
        try:
            _, key = await asyncio.gather(asyncio.sleep(delay), mint_fn(action))
            return key
        except Exception as e:
            return e

    def _exhausted(last: HTTPException, tried: int, why: str) -> HTTPException:
        logger.error(f"{tag} {why} sau {tried}/{n} key -> bao loi")
        return HTTPException(last.status_code, detail={
            **last.detail,
            "message": f"{last.detail.get('message', '')} ({why}, đã thử {tried}/{n} key)",
            "keysTried": tried,
            "keysTotal": n,
        })

    producer = asyncio.create_task(_premint()) if settings.key_retry_premint else None
    try:
        for i in range(1, n + 1):
            try:
                result = await _flow_request(method, url, access_token, body, project_id=project_id)
                if i > 1:
                    logger.info(f"{tag} Key {i}/{n} qua 429 thanh cong")
                return result
            except HTTPException as e:
                if not _is_too_much_traffic(e):
                    raise
                if i == n:
                    raise _exhausted(e, i, "Hết key, key nào cũng bị 429")
                logger.warning(f"{tag} Key {i}/{n} bi 429 TOO_MUCH_TRAFFIC -> doi {delay}s, thu key {i + 1}/{n}")
                key = await _next_key()
                if isinstance(key, Exception):
                    raise _exhausted(e, i, f"Mint key {i + 1} lỗi: {key}")
                for ctx in _recaptcha_contexts(body):
                    ctx["token"] = key
    finally:
        if producer:
            producer.cancel()


# ---------------------------------------------------------------------------
# Upload helpers (no reCAPTCHA required)
# ---------------------------------------------------------------------------

_MIME_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp",
             "image/bmp": "bmp", "image/avif": "avif", "image/heic": "heic"}


class _PreparedImage:
    def __init__(self, b64: str, mime: str, size: int):
        self.b64, self.mime, self.size = b64, mime, size

    def describe(self) -> str:
        return f"{self.mime}, {self.size / 1024:.0f} KB"


def _prepare_upload_image(image_b64: str, declared_mime: str = "image/jpeg") -> _PreparedImage:
    """Chuan hoa anh truoc khi upload len Google.

    - Nhan base64 thuan hoac data URI, bo khoang trang/xuong dong, chap ca base64 url-safe va thieu padding.
    - Giai ma that de bat base64 hong ngay o day (400 ro rang) thay vi de Google tra 400/500 mo ho.
    - mimeType lay theo noi dung file: client hay de mac dinh image/jpeg cho file PNG/WebP.
    """
    raw = (image_b64 or "").strip()
    if raw.startswith("data:"):
        raw = raw.split(",", 1)[-1]
    raw = "".join(raw.split())
    if not raw:
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_IMAGE_DATA",
            "message": "Ảnh trống: cần base64 hoặc url.", "statusCode": 400,
        })
    try:
        raw = raw.replace("-", "+").replace("_", "/")
        data = base64.b64decode(raw + "=" * (-len(raw) % 4), validate=True)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, detail={
            "success": False, "error": "INVALID_IMAGE_BASE64",
            "message": f"Base64 ảnh không hợp lệ ({e}). Gửi base64 thuần hoặc data:image/...;base64,...",
            "statusCode": 400,
        })
    mime = _sniff_image_mime(data)
    if not mime:
        raise HTTPException(400, detail={
            "success": False, "error": "NOT_AN_IMAGE",
            "message": (f"Dữ liệu ({len(data)} bytes, bắt đầu bằng {data[:8].hex()}) không phải ảnh "
                        f"JPEG/PNG/WebP/GIF/BMP/AVIF/HEIC."),
            "statusCode": 400,
        })
    if declared_mime and declared_mime != mime:
        logger.info(f"Upload anh: client bao {declared_mime} nhung noi dung la {mime} -> dung {mime}")
    return _PreparedImage(base64.b64encode(data).decode(), mime, len(data))


def _upload_error(e: HTTPException, step: str, img: _PreparedImage) -> HTTPException:
    """Gan them thong tin anh vao loi Google tra ve khi upload."""
    detail = dict(e.detail) if isinstance(e.detail, dict) else {
        "success": False, "error": "UPLOAD_FAILED", "message": str(e.detail), "statusCode": e.status_code}
    detail["message"] = f"Upload ảnh thất bại ({img.describe()}): {detail.get('message', '')}"
    detail["image"] = {"mimeType": img.mime, "sizeBytes": img.size}
    detail.setdefault("step", step)
    return HTTPException(e.status_code, detail=detail)


# Nho mediaId cua anh da upload. Do 2026-12-16: 14186 lan upload/ngay nhung chi ~7400 anh khac nhau, va
# upload nhieu thi tai khoan bi 429 PUBLIC_ERROR_USER_REQUESTS_THROTTLED. Khoa gom ca access token: media chi
# dung duoc trong dung tai khoan da upload (tai khoan khac -> 404). Nam trong bo nho tien trinh.
_UPLOAD_CACHE_MAX = 5000
_upload_cache: Dict[tuple, tuple] = {}             # (sha token, project, sha anh) -> (het han, mediaId)
_upload_inflight: Dict[tuple, asyncio.Task] = {}   # cung anh dang upload -> cho chung, khong gui 2 lan
_UPLOAD_THROTTLED = "PUBLIC_ERROR_USER_REQUESTS_THROTTLED"
_UPLOAD_CAPTCHA_SKIP_S = 600
_upload_captcha_skip: Dict[str, float] = {}        # project ma captcha khong go duoc 429 -> tam khong mint


def _forget_uploads(body) -> None:
    """Xoa khoi cache moi anh da upload co mediaId nam trong body (Google vua bao 404)."""
    if not _upload_cache:
        return
    found, stack = set(), [body]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, str) and len(node) < 200:
            found.add(node)
    for key in [k for k, (_, mid) in _upload_cache.items() if mid in found]:
        _upload_cache.pop(key, None)


async def _upload_with_captcha_retry(access_token: str, project_id: str, body: dict, mint_fn) -> dict:
    """uploadImage; bi 429 THROTTLED thi thu lai 1 lan kem reCAPTCHA UPLOAD_IMAGE nhu web Flow.

    Web luon gui token nay khi upload, REST thi khong bat buoc. Captcha khong giup -> 10 phut toi
    khong mint cho project do nua (token mint ra keo diem 429 cua profile Chrome).
    """
    url = f"{FLOW_API_BASE}/flow/uploadImage"
    tag = f"[{project_id[:8]}]"
    try:
        return await _flow_request("POST", url, access_token, body, project_id=project_id)
    except HTTPException as e:
        if (not isinstance(e.detail, dict) or e.detail.get("error") != _UPLOAD_THROTTLED
                or _upload_captcha_skip.get(project_id, 0) > time.time()):
            raise
        # dat truoc khi mint: nhieu anh cung bi 429 mot luc thi chi 1 anh mint
        _upload_captcha_skip[project_id] = time.time() + _UPLOAD_CAPTCHA_SKIP_S
        try:
            key = await (mint_fn or _mint_recaptcha)("UPLOAD_IMAGE")   # V1/V2 khong truyen mint_fn
        except Exception as me:
            logger.warning(f"{tag} Upload 429, mint UPLOAD_IMAGE loi: {me}")
            raise e
        ctx = {**body["clientContext"], "recaptchaContext": {
            "token": key, "applicationType": "RECAPTCHA_APPLICATION_TYPE_WEB"}}
        try:
            result = await _flow_request("POST", url, access_token, {**body, "clientContext": ctx},
                                         project_id=project_id)
        except HTTPException:
            logger.warning(f"{tag} Upload 429: captcha UPLOAD_IMAGE KHONG go duoc")
            raise
        _upload_captcha_skip.pop(project_id, None)
        logger.info(f"{tag} Upload 429: captcha UPLOAD_IMAGE go duoc")
        return result


async def _upload_reference_image(
    access_token: str,
    project_id: str,
    image_b64: str,
    mime_type: str = "image/jpeg",
    file_name: Optional[str] = None,
    mint_fn=None,
) -> str:
    """Upload anh, tra mediaId. Anh da upload (cung token + project) -> tra mediaId cu."""
    img = _prepare_upload_image(image_b64, mime_type)
    ttl = settings.upload_cache_ttl_s
    if ttl <= 0:
        return await _do_upload_reference_image(access_token, project_id, img, file_name, mint_fn)
    key = (hashlib.sha256(access_token.encode()).hexdigest(), project_id,
           hashlib.sha256(img.b64.encode()).hexdigest())
    hit = _upload_cache.get(key)
    if hit and hit[0] > time.time():
        logger.info(f"[{project_id[:8]}] Dung lai anh da upload: {hit[1]} ({img.describe()})")
        return hit[1]
    task = _upload_inflight.get(key)
    if task is None:
        task = asyncio.create_task(
            _do_upload_reference_image(access_token, project_id, img, file_name, mint_fn))
        _upload_inflight[key] = task

        def _done(t: asyncio.Task):
            _upload_inflight.pop(key, None)
            if t.cancelled() or t.exception():
                return
            _upload_cache.pop(key, None)
            _upload_cache[key] = (time.time() + ttl, t.result())
            while len(_upload_cache) > _UPLOAD_CACHE_MAX:
                _upload_cache.pop(next(iter(_upload_cache)))
        task.add_done_callback(_done)
    # shield: mot client ngat ket noi khong duoc huy upload cua client khac dang cho chung
    return await asyncio.shield(task)


async def _do_upload_reference_image(
    access_token: str, project_id: str, img: _PreparedImage, file_name: Optional[str], mint_fn,
) -> str:
    if not file_name:
        file_name = f"upload_{uuid.uuid4().hex[:12]}.{_MIME_EXT.get(img.mime, 'jpg')}"
    body = {
        "clientContext": {
            "projectId": project_id,
            "tool": "PINHOLE",
            "sessionId": f";{int(time.time() * 1000)}",
        },
        "fileName": file_name,
        "imageBytes": img.b64,
        "isHidden": False,
        "isUserUploaded": True,
        "mimeType": img.mime,
    }
    try:
        result = await _upload_with_captcha_retry(access_token, project_id, body, mint_fn)
    except HTTPException as e:
        raise _upload_error(e, "uploadImage", img)
    media_id = result.get("media", {}).get("name")
    if not media_id:
        raise HTTPException(502, detail={
            "success": False, "error": "UPLOAD_NO_MEDIA_ID",
            "message": (f"Google nhận ảnh ({img.describe()}) nhưng không trả mediaId. "
                        f"Response có các key: {list(result)[:10]}"),
            "statusCode": 502, "step": "uploadImage",
        })
    logger.info(f"Uploaded reference image: {media_id} ({img.describe()})")
    return media_id


async def _upload_image_ref(access_token: str, project_id: str, ref: ImageReference, mint_fn=None) -> str:
    """Upload 1 referenceImages[] cua endpoint tao anh: nhan base64 (thuan / data URI) hoac url."""
    if ref.url:
        image_b64 = base64.b64encode(await _download_image_url(ref.url)).decode()
    elif ref.base64:
        image_b64 = ref.base64
    else:
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_IMAGE_DATA",
            "message": "referenceImages cần có base64 hoặc url.",
            "statusCode": 400,
        })
    return await _upload_reference_image(access_token, project_id, image_b64, ref.mimeType, ref.fileName,
                                         mint_fn=mint_fn)


async def _upload_user_image(
    access_token: str,
    image_b64: str,
    aspect_ratio: str = "IMAGE_ASPECT_RATIO_LANDSCAPE",
    mime_type: str = "image/jpeg",
) -> str:
    img = _prepare_upload_image(image_b64, mime_type)
    body = {
        "clientContext": {
            "sessionId": f";{int(time.time() * 1000)}",
            "tool": "ASSET_MANAGER",
        },
        "imageInput": {
            "aspectRatio": aspect_ratio,
            "isUserUploaded": True,
            "mimeType": img.mime,
            "rawImageBytes": img.b64,
        },
    }
    try:
        result = await _flow_request(
            "POST", f"{FLOW_API_BASE}:uploadUserImage", access_token, body,
        )
    except HTTPException as e:
        raise _upload_error(e, "uploadUserImage", img)
    media_id = result.get("mediaGenerationId", {}).get("mediaGenerationId")
    if not media_id:
        raise HTTPException(502, detail={
            "success": False, "error": "UPLOAD_NO_MEDIA_ID",
            "message": (f"Google nhận ảnh ({img.describe()}) nhưng không trả mediaGenerationId. "
                        f"Response có các key: {list(result)[:10]}"),
            "statusCode": 502, "step": "uploadUserImage",
        })
    logger.info(f"Uploaded user image: {media_id} ({img.describe()})")
    return media_id


UPLOAD_VIDEO_BASE = "https://aisandbox-pa.sandbox.googleapis.com/upload/v1/flow/upload/video"


async def _upload_video(
    access_token: str,
    project_id: str,
    video_bytes: bytes,
    mime_type: str = "video/mp4",
) -> dict:
    """Upload video via Google resumable upload.

    Step 1: POST initiate → get resumable sessionUrl
    Step 2: POST binary with upload,finalize → get mediaServerId
    Returns {mediaServerId, workflowServerId, videoWidth, videoHeight}
    """
    tag = f"[{project_id[:8]}]"

    common_headers = {
        "Authorization": f"Bearer {access_token}",
        "Origin": "https://labs.google",
        "Referer": "https://labs.google/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
    }

    async with aiohttp.ClientSession() as session:
        # Step 1: Initiate resumable upload
        init_url = f"{UPLOAD_VIDEO_BASE}/{project_id}?upload_protocol=resumable"
        init_headers = {
            **common_headers,
            "Content-Type": "application/json",
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Type": mime_type,
            "X-Goog-Upload-Header-Content-Length": str(len(video_bytes)),
        }
        async with session.post(
            init_url,
            headers=init_headers,
            json={},
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            if resp.status not in (200, 308):
                text = await resp.text()
                logger.error(f"{tag} Upload video init failed: {resp.status} {text[:300]}")
                raise HTTPException(resp.status, f"Upload video init failed: {resp.status}")
            session_url = resp.headers.get("X-Goog-Upload-URL") or resp.headers.get("Location")
            if not session_url:
                # Fallback: check JSON body
                try:
                    data = await resp.json()
                    session_url = data.get("sessionUrl")
                except Exception:
                    pass
            if not session_url:
                raise HTTPException(500, "Upload video init: no session URL in response")
            logger.info(f"{tag} Upload video session started, size={len(video_bytes)}")

        # Step 2: Upload binary to sessionUrl (POST with Google upload headers)
        upload_headers = {
            **common_headers,
            "Content-Type": mime_type,
            "X-Goog-Upload-Command": "upload, finalize",
            "X-Goog-Upload-Offset": "0",
        }
        async with session.post(
            session_url,
            headers=upload_headers,
            data=video_bytes,
            timeout=aiohttp.ClientTimeout(total=300),
        ) as resp:
            if resp.status != 200:
                text = await resp.text()
                logger.error(f"{tag} Upload video failed: {resp.status} {text[:300]}")
                raise HTTPException(resp.status, f"Upload video failed: {resp.status}")
            upload_data = await resp.json()
            media_id = (
                upload_data.get("mediaId")
                or upload_data.get("mediaServerId")
                or upload_data.get("media", {}).get("name")
            )
            if not media_id:
                logger.error(f"{tag} Upload video: no mediaId in response: {str(upload_data)[:300]}")
                raise HTTPException(500, detail={
                    "success": False, "error": "VIDEO_UPLOAD_NO_ID",
                    "message": "Upload video thành công nhưng không nhận được mediaId từ Google.",
                    "statusCode": 500,
                })
            upload_data["mediaId"] = media_id
            logger.info(
                f"{tag} Video uploaded: mediaId={media_id} "
                f"w={upload_data.get('videoWidth')} h={upload_data.get('videoHeight')}"
            )
            return upload_data


# ---------------------------------------------------------------------------
# Image endpoints
# ---------------------------------------------------------------------------

@router.post("/images/generate")
async def generate_image(req: ImageGenerateRequest):
    """Generate image (T2I). Include referenceImages or referenceImageBase64 for I2I."""
    if req.cookies and req.projectId and req.projectId != "auto":
        _token_store[req.projectId] = TokenSession(req.accessToken, req.cookies)
    project_id, token = _pick_session(req.projectId, req.accessToken)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint
    image_inputs: list = []
    upload_tasks: list = []

    if req.referenceImages:
        for ref in req.referenceImages:
            upload_tasks.append(_upload_image_ref(token, project_id, ref))
    elif req.referenceImageBase64:
        upload_tasks.append(
            _upload_reference_image(
                token, project_id,
                req.referenceImageBase64, req.referenceImageMimeType,
                req.referenceImageFileName,
            )
        )

    if upload_tasks:
        ref_ids = await asyncio.gather(*upload_tasks)
        for ref_id in ref_ids:
            image_inputs.append({
                "name": ref_id,
                "imageInputType": "IMAGE_INPUT_TYPE_REFERENCE",
            })

    recaptcha = await _mint_recaptcha("IMAGE_GENERATION")
    ctx = _client_context(project_id, recaptcha)
    seed = req.seed if req.seed is not None else int(time.time() * 1000) % 1000000
    batch_id = str(uuid.uuid4())

    body = {
        "clientContext": ctx,
        "mediaGenerationContext": {"batchId": batch_id},
        "useNewMedia": True,
        "requests": [{
            "clientContext": ctx,
            "imageModelName": req.imageModel,
            "imageAspectRatio": req.aspectRatio,
            "structuredPrompt": {"parts": [{"text": req.promptText}]},
            "seed": seed,
            "imageInputs": image_inputs,
        }],
    }

    result = await _flow_request_keys(
        "POST",
        f"{FLOW_API_BASE}/projects/{project_id}/flowMedia:batchGenerateImages",
        token,
        body,
        project_id=project_id,
        mint_fn=_mint_recaptcha,
        action="IMAGE_GENERATION",
    )

    media_out = []
    for m in result.get("media", []):
        gen = m.get("image", {}).get("generatedImage", {})
        media_out.append({
            "mediaName": m.get("name"),
            "mediaId": gen.get("mediaId"),
            "fifeUrl": gen.get("fifeUrl"),
            "seed": gen.get("seed"),
            "prompt": gen.get("prompt"),
            "aspectRatio": gen.get("aspectRatio"),
            "dimensions": m.get("image", {}).get("dimensions"),
        })

    return {
        "success": True,
        "batchId": batch_id,
        "media": media_out,
        "remainingCredits": result.get("remainingCredits"),
    }


UPSCALE_MAX_RETRIES = 3
UPSCALE_RETRY_DELAY = 8


@router.post("/images/generate-v2")
async def generate_image_v2(req: ImageGenerateRequest):
    """Generate image V2 — matches current web UI payload.

    Default imageModel changed to NARWHAL (vs GEM_PIX_2 in V1).
    Same payload structure as V1 (already matches).
    """
    if req.cookies and req.projectId and req.projectId != "auto":
        _token_store[req.projectId] = TokenSession(req.accessToken, req.cookies)
    project_id, token = _pick_session(req.projectId, req.accessToken)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint
    image_inputs: list = []
    upload_tasks: list = []

    if req.referenceImages:
        for ref in req.referenceImages:
            upload_tasks.append(_upload_image_ref(token, project_id, ref))
    elif req.referenceImageBase64:
        upload_tasks.append(
            _upload_reference_image(
                token, project_id,
                req.referenceImageBase64, req.referenceImageMimeType,
                req.referenceImageFileName,
            )
        )

    if upload_tasks:
        ref_ids = await asyncio.gather(*upload_tasks)
        for ref_id in ref_ids:
            image_inputs.append({
                "imageInputType": "IMAGE_INPUT_TYPE_REFERENCE",
                "name": ref_id,
            })

    recaptcha = await _mint_recaptcha("IMAGE_GENERATION")
    ctx = _client_context(project_id, recaptcha)
    seed = req.seed if req.seed is not None else int(time.time() * 1000) % 1000000
    batch_id = str(uuid.uuid4())

    # V2 default model: NARWHAL (web UI default). Allow override via req.imageModel.
    image_model = req.imageModel if req.imageModel and req.imageModel != "GEM_PIX_2" else "NARWHAL"

    body = {
        "clientContext": ctx,
        "mediaGenerationContext": {"batchId": batch_id},
        "requests": [{
            "clientContext": ctx,
            "imageAspectRatio": req.aspectRatio,
            "imageInputs": image_inputs,
            "imageModelName": image_model,
            "seed": seed,
            "structuredPrompt": {"parts": [{"text": req.promptText}]},
        }],
        "useNewMedia": True,
    }

    result = await _flow_request_keys(
        "POST",
        f"{FLOW_API_BASE}/projects/{project_id}/flowMedia:batchGenerateImages",
        token,
        body,
        project_id=project_id,
        mint_fn=_mint_recaptcha,
        action="IMAGE_GENERATION",
    )

    media_out = []
    for m in result.get("media", []):
        gen = m.get("image", {}).get("generatedImage", {})
        media_out.append({
            "mediaName": m.get("name"),
            "mediaId": gen.get("mediaId"),
            "fifeUrl": gen.get("fifeUrl"),
            "seed": gen.get("seed"),
            "prompt": gen.get("prompt"),
            "aspectRatio": gen.get("aspectRatio"),
            "dimensions": m.get("image", {}).get("dimensions"),
        })

    return {
        "success": True,
        "batchId": batch_id,
        "media": media_out,
        "remainingCredits": result.get("remainingCredits"),
    }


@router.post("/images/generate-v3")
async def generate_image_v3(req: ImageGenerateRequest):
    """Generate image V3 — V3 flow mechanism with full payload context, cookies, and NARWHAL default.

    Endpoint: /api/flow/images/generate-v3
    """
    if req.cookies and req.projectId and req.projectId != "auto":
        _token_store[req.projectId] = TokenSession(req.accessToken, req.cookies)
    project_id, token = _pick_session(req.projectId, req.accessToken)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint
    image_inputs: list = []
    upload_tasks: list = []

    if req.referenceImages:
        for ref in req.referenceImages:
            upload_tasks.append(_upload_image_ref(token, project_id, ref))
    elif req.referenceImageBase64:
        upload_tasks.append(
            _upload_reference_image(
                token, project_id,
                req.referenceImageBase64, req.referenceImageMimeType,
                req.referenceImageFileName,
            )
        )

    if upload_tasks:
        ref_ids = await asyncio.gather(*upload_tasks)
        for ref_id in ref_ids:
            image_inputs.append({
                "imageInputType": "IMAGE_INPUT_TYPE_REFERENCE",
                "name": ref_id,
            })

    recaptcha = await _mint_recaptcha("IMAGE_GENERATION")
    ctx = _client_context(project_id, recaptcha, paygate_tier="PAYGATE_TIER_TWO")
    seed = req.seed if req.seed is not None else int(time.time() * 1000) % 1000000
    batch_id = str(uuid.uuid4())

    image_model = req.imageModel if req.imageModel and req.imageModel != "GEM_PIX_2" else "NARWHAL"

    body = {
        "clientContext": ctx,
        "mediaGenerationContext": {"batchId": batch_id},
        "useNewMedia": True,
        "requests": [{
            "clientContext": ctx,
            "imageAspectRatio": req.aspectRatio,
            "imageInputs": image_inputs,
            "imageModelName": image_model,
            "seed": seed,
            "structuredPrompt": {"parts": [{"text": req.promptText}]},
        }],
    }

    result = await _flow_request_keys(
        "POST",
        f"{FLOW_API_BASE}/projects/{project_id}/flowMedia:batchGenerateImages",
        token,
        body,
        project_id=project_id,
        mint_fn=_mint_recaptcha,
        action="IMAGE_GENERATION",
    )

    media_out = []
    for m in result.get("media", []):
        gen = m.get("image", {}).get("generatedImage", {})
        media_out.append({
            "mediaName": m.get("name"),
            "mediaId": gen.get("mediaId"),
            "fifeUrl": gen.get("fifeUrl"),
            "seed": gen.get("seed"),
            "prompt": gen.get("prompt"),
            "aspectRatio": gen.get("aspectRatio"),
            "dimensions": m.get("image", {}).get("dimensions"),
        })

    return {
        "success": True,
        "batchId": batch_id,
        "media": media_out,
        "remainingCredits": result.get("remainingCredits"),
    }


@router.post("/images/upscale")
async def upscale_image(req: ImageUpscaleRequest):
    """Upscale image to 2K/4K. Returns base64 JPEG. Retries on UNUSUAL_ACTIVITY with fresh captcha."""
    project_id, token = _pick_session(req.projectId, req.accessToken)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint
    tag = f"[{project_id[:8]}]"

    resolution = req.targetResolution
    if resolution and not resolution.startswith("UPSAMPLE_IMAGE_"):
        resolution = f"UPSAMPLE_IMAGE_{resolution}"

    last_err: Optional[HTTPException] = None
    for attempt in range(1, UPSCALE_MAX_RETRIES + 1):
        recaptcha = await _mint_recaptcha("IMAGE_GENERATION", use_pool=False)  # upscale: khong dung pool
        ctx = _client_context(project_id, recaptcha, paygate_tier="PAYGATE_TIER_TWO")
        body = {
            "mediaId": req.mediaId,
            "targetResolution": resolution,
            "clientContext": ctx,
        }
        try:
            result = await _flow_request(
                "POST",
                f"{FLOW_API_BASE}/flow/upsampleImage",
                token,
                body,
                timeout_s=300,
                project_id=project_id,
            )
            if attempt > 1:
                logger.info(f"{tag} Upscale OK after {attempt} attempts")
            encoded = result.get("encodedImage", "")
            return {
                "success": True,
                "batchId": None,
                "media": [{
                    "mediaName": None,
                    "mediaId": req.mediaId,
                    "fifeUrl": None,
                    "encodedImage": encoded,
                    "targetResolution": req.targetResolution,
                    "seed": None,
                    "prompt": None,
                    "aspectRatio": None,
                    "dimensions": None,
                }],
                "remainingCredits": result.get("remainingCredits"),
                "encodedImage": encoded,
            }
        except HTTPException as e:
            last_err = e
            detail = str(e.detail) if e.detail else ""
            # Don't retry on rate-limit (429 TOO_MUCH_TRAFFIC) — that just spams Google
            is_rate_limited = e.status_code == 429 or "Quá nhiều request" in detail
            if is_rate_limited:
                logger.warning(f"{tag} Upscale rate-limited (429), failing fast (no retry to avoid spam)")
                raise
            # Retry only on score-based failures (UNUSUAL_ACTIVITY 403) or transient 503
            is_retryable = "bất thường" in detail or e.status_code == 503
            if is_retryable and attempt < UPSCALE_MAX_RETRIES:
                logger.warning(f"{tag} Upscale attempt {attempt}/{UPSCALE_MAX_RETRIES} failed: {detail}. Retry sau {UPSCALE_RETRY_DELAY}s với captcha mới...")
                await asyncio.sleep(UPSCALE_RETRY_DELAY)
                continue
            raise

    if last_err:
        raise last_err
    raise HTTPException(503, "Upscale failed after all retries")


# ---------------------------------------------------------------------------
# Video endpoints
# ---------------------------------------------------------------------------

@router.post("/videos/upload")
async def upload_video(req: VideoUploadRequest):
    """Upload a video file for use with Edit Video (abra_edit).

    Accepts base64-encoded video, uploads to Google via resumable upload.
    Returns mediaServerId to use as videoMediaId in /videos/edit.
    """
    project_id, token = _pick_session(req.projectId, req.accessToken)
    if req.url:
        video_bytes = await _download_url(req.url)
    elif req.videoBase64:
        video_bytes = base64.b64decode(req.videoBase64)
    else:
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_VIDEO_DATA",
            "message": "Cần có videoBase64 hoặc url.",
            "statusCode": 400,
        })
    result = await _upload_video(token, project_id, video_bytes, req.mimeType)
    media_id = result.get("mediaId") or result.get("mediaServerId")
    return {
        "success": True,
        "mediaServerId": media_id,
        "workflowServerId": result.get("workflowServerId"),
        "videoWidth": result.get("videoWidth"),
        "videoHeight": result.get("videoHeight"),
    }


@router.post("/videos/generate")
async def generate_video(req: VideoGenerateRequest):
    """Generate video (V2 payload — matches current web UI).

    Modes: T2V, I2V, I2V-FL, R2V, Edit Video.
    Uses structuredPrompt, mediaGenerationContext, useV2ModelConfig,
    and flow/uploadImage (UUID mediaId) for all image uploads.
    """
    project_id, token = _pick_session(req.projectId, req.accessToken)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint

    if req.cookies and project_id:
        _token_store[project_id] = TokenSession(access_token=token, cookies=req.cookies)

    has_images = bool(req.referenceImages)
    has_videos = bool(req.referenceVideos)
    has_refs = has_images or has_videos
    is_edit = has_videos and req.videoModelKey in OMNI_MODELS
    is_r2v_motion = has_videos and not is_edit

    if not req.promptText.strip():
        raise HTTPException(400, detail={
            "success": False, "error": "INVALID_PROMPT",
            "message": "promptText không được để trống", "statusCode": 400,
        })
    if has_videos and len(req.referenceVideos) > 1:
        raise HTTPException(400, detail={
            "success": False, "error": "TOO_MANY_VIDEOS",
            "message": "Chỉ hỗ trợ tối đa 1 video reference. Gửi 1 video trong referenceVideos.",
            "statusCode": 400,
        })

    # --- Upload references (UUID mediaId via flow/uploadImage) ---
    upload_tasks: list = []
    start_media_id: Optional[str] = None
    end_media_id: Optional[str] = None
    ref_image_media_ids: list = []
    video_media_id: Optional[str] = None

    if has_refs:
        async def _resolve_and_upload_image(ref):
            if ref.url:
                img_bytes = await _download_image_url(ref.url)
                img_b64 = base64.b64encode(img_bytes).decode()
            elif ref.base64:
                img_b64 = ref.base64
            else:
                raise HTTPException(400, detail={
                    "success": False, "error": "MISSING_IMAGE_DATA",
                    "message": "referenceImages cần có base64 hoặc url.",
                    "statusCode": 400,
                })
            return await _upload_reference_image(token, project_id, img_b64, ref.mimeType)

        img_upload_tasks = [
            _resolve_and_upload_image(ref)
            for ref in (req.referenceImages or [])
        ]
        vid_upload_tasks = []
        if has_videos:
            vid = req.referenceVideos[0]
            if vid.url:
                vid_bytes = await _download_url(vid.url)
            elif vid.base64:
                try:
                    vid_bytes = base64.b64decode(vid.base64)
                except Exception as e:
                    raise HTTPException(400, detail={
                        "success": False, "error": "INVALID_VIDEO_BASE64",
                        "message": f"Không thể decode base64 video: {e}",
                        "statusCode": 400,
                    })
            else:
                raise HTTPException(400, detail={
                    "success": False, "error": "MISSING_VIDEO_DATA",
                    "message": "referenceVideos cần có base64 hoặc url.",
                    "statusCode": 400,
                })
            if len(vid_bytes) < 1000:
                raise HTTPException(400, detail={
                    "success": False, "error": "VIDEO_TOO_SMALL",
                    "message": f"Video quá nhỏ ({len(vid_bytes)} bytes). Kiểm tra lại data.",
                    "statusCode": 400,
                })
            vid_upload_tasks.append(
                _upload_video(token, project_id, vid_bytes, vid.mimeType)
            )

        all_results = await asyncio.gather(*img_upload_tasks, *vid_upload_tasks)
        ref_image_media_ids = list(all_results[:len(img_upload_tasks)])
        if vid_upload_tasks:
            vid_result = all_results[len(img_upload_tasks)]
            video_media_id = vid_result.get("mediaId") or vid_result.get("mediaServerId")
            if not video_media_id:
                raise HTTPException(500, detail={
                    "success": False, "error": "VIDEO_UPLOAD_NO_ID",
                    "message": "Upload video thành công nhưng không nhận được mediaId từ Google.",
                    "statusCode": 500,
                })
    else:
        # I2V / I2V-FL: flow/uploadImage → UUID mediaId
        has_start = req.startImageBase64 or req.startImageUrl
        has_end = req.endImageBase64 or req.endImageUrl
        if has_start:
            async def _upload_start():
                if req.startImageUrl:
                    img_bytes = await _download_image_url(req.startImageUrl)
                    img_b64 = base64.b64encode(img_bytes).decode()
                else:
                    img_b64 = req.startImageBase64
                return await _upload_reference_image(
                    token, project_id, img_b64, req.startImageMimeType,
                )
            upload_tasks.append(_upload_start())
        if has_end:
            async def _upload_end():
                if req.endImageUrl:
                    img_bytes = await _download_image_url(req.endImageUrl)
                    img_b64 = base64.b64encode(img_bytes).decode()
                else:
                    img_b64 = req.endImageBase64
                return await _upload_reference_image(
                    token, project_id, img_b64, req.endImageMimeType,
                )
            upload_tasks.append(_upload_end())
        if upload_tasks:
            uploaded = await asyncio.gather(*upload_tasks)
            idx = 0
            if has_start:
                start_media_id = uploaded[idx]
                idx += 1
            if has_end:
                end_media_id = uploaded[idx]

    # --- Mint reCAPTCHA ---
    recaptcha = await _mint_recaptcha("VIDEO_GENERATION")
    ctx = _client_context(project_id, recaptcha, paygate_tier="PAYGATE_TIER_TWO")
    seed = req.seed if req.seed is not None else int(time.time() * 1000) % 1000000
    batch_id = str(uuid.uuid4())

    # --- Build request item (V2: structuredPrompt for all modes) ---
    req_item: dict = {
        "aspectRatio": req.aspectRatio,
        "metadata": {},
        "seed": seed,
        "textInput": {
            "structuredPrompt": {"parts": [{"text": req.promptText}]},
        },
        "videoModelKey": req.videoModelKey,
    }

    if is_edit:
        if ref_image_media_ids:
            req_item["referenceImages"] = [
                {"mediaId": mid, "imageUsageType": "IMAGE_USAGE_TYPE_ASSET"}
                for mid in ref_image_media_ids
            ]
        req_item["videoInput"] = {
            "mediaId": video_media_id,
            "startFrameIndex": req.startFrameIndex,
            "endFrameIndex": req.endFrameIndex,
        }
        if req.referenceAudio:
            req_item["referenceAudio"] = [{"mediaId": req.referenceAudio}]
        endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoEditVideo"
    elif is_r2v_motion or has_refs:
        all_media_ids = list(ref_image_media_ids)
        req_item["referenceImages"] = [
            {"mediaId": mid, "imageUsageType": "IMAGE_USAGE_TYPE_ASSET"}
            for mid in all_media_ids
        ]
        if video_media_id:
            req_item["referenceVideo"] = {"mediaId": video_media_id}
        if req.referenceAudio:
            req_item["referenceAudio"] = [{"mediaId": req.referenceAudio}]
        endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoReferenceImages"
    elif start_media_id and end_media_id:
        req_item["startImage"] = {"mediaId": start_media_id}
        req_item["endImage"] = {"mediaId": end_media_id}
        endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoStartAndEndImage"
    elif start_media_id:
        req_item["startImage"] = {"mediaId": start_media_id}
        endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoStartImage"
    else:
        endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoText"

    body = {
        "clientContext": ctx,
        "mediaGenerationContext": {
            "batchId": batch_id,
            "audioFailurePreference": "BLOCK_SILENCED_VIDEOS",
        },
        "requests": [req_item],
    }
    if not is_edit:
        body["useV2ModelConfig"] = True

    result = await _flow_request_keys("POST", endpoint, token, body, project_id=project_id,
                                      mint_fn=_mint_recaptcha)

    operations = _parse_video_response(result)

    return {
        "success": True,
        "batchId": batch_id,
        "operations": operations,
        "remainingCredits": result.get("remainingCredits"),
    }


@router.post("/videos/generate-v1")
async def generate_video_v1_legacy(req: VideoGenerateRequest):
    """Legacy V1 payload format (old prompt format, :uploadUserImage).

    Kept for backward compatibility. New clients should use /videos/generate.
    """
    project_id, token = _pick_session(req.projectId, req.accessToken)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint

    if req.cookies and project_id:
        _token_store[project_id] = TokenSession(access_token=token, cookies=req.cookies)

    has_images = bool(req.referenceImages)
    has_videos = bool(req.referenceVideos)
    has_refs = has_images or has_videos
    is_edit = has_videos

    if not req.promptText.strip():
        raise HTTPException(400, detail={
            "success": False, "error": "INVALID_PROMPT",
            "message": "promptText không được để trống", "statusCode": 400,
        })

    # --- Upload references (legacy: :uploadUserImage) ---
    upload_tasks: list = []
    start_media_id: Optional[str] = None
    end_media_id: Optional[str] = None
    ref_image_media_ids: list = []
    video_media_id: Optional[str] = None

    if has_refs:
        img_upload_tasks = [
            _upload_user_image(token, ref.base64, ref.aspectRatio, ref.mimeType)
            for ref in (req.referenceImages or [])
        ]
        vid_upload_tasks = []
        if has_videos:
            vid = req.referenceVideos[0]
            try:
                vid_bytes = base64.b64decode(vid.base64)
            except Exception as e:
                raise HTTPException(400, detail={
                    "success": False, "error": "INVALID_VIDEO_BASE64",
                    "message": f"Không thể decode base64 video: {e}",
                    "statusCode": 400,
                })
            vid_upload_tasks.append(
                _upload_video(token, project_id, vid_bytes, vid.mimeType)
            )

        all_results = await asyncio.gather(*img_upload_tasks, *vid_upload_tasks)
        ref_image_media_ids = list(all_results[:len(img_upload_tasks)])
        if vid_upload_tasks:
            vid_result = all_results[len(img_upload_tasks)]
            video_media_id = vid_result.get("mediaId") or vid_result.get("mediaServerId")
            if not video_media_id:
                raise HTTPException(500, detail={
                    "success": False, "error": "VIDEO_UPLOAD_NO_ID",
                    "message": "Upload video thành công nhưng không nhận được mediaId từ Google.",
                    "statusCode": 500,
                })
    else:
        has_start = req.startImageBase64 or req.startImageUrl
        has_end = req.endImageBase64 or req.endImageUrl
        if has_start:
            async def _upload_start_v1():
                if req.startImageUrl:
                    img_bytes = await _download_image_url(req.startImageUrl)
                    img_b64 = base64.b64encode(img_bytes).decode()
                else:
                    img_b64 = req.startImageBase64
                return await _upload_user_image(
                    token, img_b64,
                    req.startImageAspectRatio, req.startImageMimeType,
                )
            upload_tasks.append(_upload_start_v1())
        if has_end:
            async def _upload_end_v1():
                if req.endImageUrl:
                    img_bytes = await _download_image_url(req.endImageUrl)
                    img_b64 = base64.b64encode(img_bytes).decode()
                else:
                    img_b64 = req.endImageBase64
                return await _upload_user_image(
                    token, img_b64,
                    req.endImageAspectRatio, req.endImageMimeType,
                )
            upload_tasks.append(_upload_end_v1())
        if upload_tasks:
            uploaded = await asyncio.gather(*upload_tasks)
            idx = 0
            if has_start:
                start_media_id = uploaded[idx]
                idx += 1
            if has_end:
                end_media_id = uploaded[idx]

    recaptcha = await _mint_recaptcha("VIDEO_GENERATION")
    ctx = _client_context(project_id, recaptcha, paygate_tier="PAYGATE_TIER_TWO")
    seed = req.seed if req.seed is not None else int(time.time() * 1000) % 1000000
    batch_id = str(uuid.uuid4())

    if is_edit:
        req_item: dict = {
            "aspectRatio": req.aspectRatio,
            "metadata": {},
            "referenceImages": [
                {"mediaId": mid, "imageUsageType": "IMAGE_USAGE_TYPE_ASSET"}
                for mid in ref_image_media_ids
            ],
            "seed": seed,
            "textInput": {
                "structuredPrompt": {"parts": [{"text": req.promptText}]},
            },
            "videoInput": {
                "mediaId": video_media_id,
                "startFrameIndex": req.startFrameIndex,
                "endFrameIndex": req.endFrameIndex,
            },
            "videoModelKey": req.videoModelKey,
        }
        if req.referenceAudio:
            req_item["referenceAudio"] = [{"mediaId": req.referenceAudio}]
        endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoEditVideo"
        body = {
            "clientContext": ctx,
            "mediaGenerationContext": {
                "batchId": batch_id,
                "audioFailurePreference": "BLOCK_SILENCED_VIDEOS",
            },
            "requests": [req_item],
        }
    elif has_refs:
        req_item = {
            "aspectRatio": req.aspectRatio,
            "seed": seed,
            "textInput": {
                "structuredPrompt": {"parts": [{"text": req.promptText}]},
            },
            "videoModelKey": req.videoModelKey,
            "metadata": {},
            "referenceImages": [
                {"mediaId": mid, "imageUsageType": "IMAGE_USAGE_TYPE_ASSET"}
                for mid in ref_image_media_ids
            ],
        }
        if req.referenceAudio:
            req_item["referenceAudio"] = [{"mediaId": req.referenceAudio}]
        endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoReferenceImages"
        body = {
            "mediaGenerationContext": {"batchId": batch_id},
            "clientContext": ctx,
            "requests": [req_item],
            "useV2ModelConfig": True,
        }
    else:
        req_item = {
            "aspectRatio": req.aspectRatio,
            "seed": seed,
            "textInput": {"prompt": req.promptText},
            "videoModelKey": req.videoModelKey,
            "metadata": {},
        }
        if start_media_id and end_media_id:
            endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoStartAndEndImage"
            req_item["startImage"] = {"mediaId": start_media_id}
            req_item["endImage"] = {"mediaId": end_media_id}
        elif start_media_id:
            endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoStartImage"
            req_item["startImage"] = {"mediaId": start_media_id}
        else:
            endpoint = f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoText"
        body = {
            "clientContext": ctx,
            "requests": [req_item],
        }

    result = await _flow_request_keys("POST", endpoint, token, body, project_id=project_id,
                                      mint_fn=_mint_recaptcha)

    operations = _parse_video_response(result)

    return {
        "success": True,
        "batchId": batch_id,
        "operations": operations,
        "remainingCredits": result.get("remainingCredits"),
    }


def _parse_video_response(result: dict) -> list:
    """Parse video generate response.

    Supports both old schema (operations[]) and new schema (media[] + workflows[]).
    New schema (current): each media item has name=mediaId, workflowId, mediaMetadata.mediaStatus.
    """
    operations = []
    # New schema: media[]
    for m in result.get("media", []):
        media_id = m.get("name")
        workflow_id = m.get("workflowId")
        meta = m.get("mediaMetadata", {})
        status = meta.get("mediaStatus", {}).get("mediaGenerationStatus", "")
        video_data = m.get("video", {}).get("generatedVideo", {})
        operations.append({
            "operationName": media_id,  # used for status polling
            "mediaId": media_id,
            "workflowId": workflow_id,
            "sceneId": "",
            "status": status,
            "model": video_data.get("model"),
            "seed": video_data.get("seed"),
            "aspectRatio": video_data.get("aspectRatio"),
            "length": m.get("video", {}).get("dimensions", {}).get("length"),
        })
    # Old schema fallback: operations[]
    if not operations:
        for op in result.get("operations", []):
            operations.append({
                "operationName": op.get("operation", {}).get("name"),
                "sceneId": op.get("sceneId"),
            })
    return operations


@router.post("/videos/generate-v2")
async def generate_video_v2(req: VideoGenerateRequest):
    """Alias for /videos/generate (kept for backward compatibility)."""
    return await generate_video(req)


@router.post("/videos/edit")
async def edit_video(req: VideoEditRequest):
    """Edit Video endpoint — accepts videoUrl OR videoMediaId.

    When videoUrl is provided, server downloads the video, uploads to Google,
    then calls Edit Video. Client only needs one request.
    """
    project_id, token = _pick_session(req.projectId, req.accessToken)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint

    # Resolve video mediaId: download+upload if URL, or use pre-uploaded ID
    if req.videoUrl:
        vid_bytes = await _download_url(req.videoUrl)
        upload_result = await _upload_video(token, project_id, vid_bytes, req.videoMimeType)
        video_media_id = upload_result.get("mediaId") or upload_result.get("mediaServerId")
        if not video_media_id:
            raise HTTPException(500, detail={
                "success": False, "error": "VIDEO_UPLOAD_NO_ID",
                "message": "Upload video thành công nhưng không nhận được mediaId.",
                "statusCode": 500,
            })
    elif req.videoMediaId:
        video_media_id = req.videoMediaId
    else:
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_VIDEO",
            "message": "Cần có videoUrl hoặc videoMediaId.",
            "statusCode": 400,
        })

    ref_media_ids: list = []
    if req.referenceImages:
        async def _resolve_and_upload_edit_image(ref):
            if ref.url:
                img_bytes = await _download_image_url(ref.url)
                img_b64 = base64.b64encode(img_bytes).decode()
            elif ref.base64:
                img_b64 = ref.base64
            else:
                raise HTTPException(400, detail={
                    "success": False, "error": "MISSING_IMAGE_DATA",
                    "message": "referenceImages cần có base64 hoặc url.",
                    "statusCode": 400,
                })
            return await _upload_user_image(token, img_b64, ref.aspectRatio, ref.mimeType)

        upload_tasks = [
            _resolve_and_upload_edit_image(ref)
            for ref in req.referenceImages
        ]
        ref_media_ids = list(await asyncio.gather(*upload_tasks))

    recaptcha = await _mint_recaptcha("VIDEO_GENERATION")
    ctx = _client_context(project_id, recaptcha, paygate_tier="PAYGATE_TIER_TWO")
    seed = req.seed if req.seed is not None else int(time.time() * 1000) % 1000000
    batch_id = str(uuid.uuid4())

    req_item: dict = {
        "aspectRatio": req.aspectRatio,
        "metadata": {},
        "seed": seed,
        "textInput": {
            "structuredPrompt": {"parts": [{"text": req.promptText}]},
        },
        "videoInput": {
            "mediaId": video_media_id,
            "startFrameIndex": req.startFrameIndex,
            "endFrameIndex": req.endFrameIndex,
        },
        "videoModelKey": req.videoModelKey,
    }
    if ref_media_ids:
        req_item["referenceImages"] = [
            {"mediaId": mid, "imageUsageType": "IMAGE_USAGE_TYPE_ASSET"}
            for mid in ref_media_ids
        ]
    if req.referenceAudio:
        req_item["referenceAudio"] = [{"mediaId": req.referenceAudio}]

    body = {
        "clientContext": ctx,
        "mediaGenerationContext": {
            "batchId": batch_id,
            "audioFailurePreference": "BLOCK_SILENCED_VIDEOS",
        },
        "requests": [req_item],
    }

    result = await _flow_request_keys(
        "POST",
        f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoEditVideo",
        token, body, project_id=project_id, mint_fn=_mint_recaptcha,
    )
    operations = _parse_video_response(result)
    return {
        "success": True,
        "batchId": batch_id,
        "operations": operations,
        "remainingCredits": result.get("remainingCredits"),
    }


_ALREADY_IN_PROGRESS = "PUBLIC_ERROR_GENERATION_ALREADY_IN_PROGRESS"


def _existing_upsample_ops(exc: HTTPException, video_media_id: str) -> Optional[list]:
    """Google 409 ALREADY_EXISTS / PUBLIC_ERROR_GENERATION_ALREADY_IN_PROGRESS o buoc upsample
    nghia la video nay DA co mot upscale dang chay (ID dau ra co dinh: <mediaId>_upsampled).
    Thay vi bao loi, tra operation co san de client poll /videos/status. None = loi khac.
    """
    detail = exc.detail if isinstance(exc.detail, dict) else {}
    if exc.status_code != 409 or detail.get("error") != _ALREADY_IN_PROGRESS:
        return None
    mid = f"{video_media_id}_upsampled"
    return [{
        "operationName": mid, "mediaId": mid, "workflowId": None, "sceneId": "",
        "status": "MEDIA_GENERATION_STATUS_PENDING",
        "model": None, "seed": None, "aspectRatio": None, "length": None,
    }]


@router.post("/videos/upscale")
async def upscale_video(req: VideoUpscaleRequest):
    """Upscale video to 1080p/4K. Returns operation for polling."""
    project_id, token = _pick_session(req.projectId, req.accessToken)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint
    recaptcha = await _mint_recaptcha("VIDEO_GENERATION", use_pool=False)  # upscale: khong dung pool
    ctx = _client_context(project_id, recaptcha, paygate_tier="PAYGATE_TIER_TWO")
    seed = req.seed if req.seed is not None else int(time.time() * 1000) % 1000000
    batch_id = str(uuid.uuid4())

    body = {
        "mediaGenerationContext": {"batchId": batch_id, "audioFailurePreference": "BLOCK_SILENCED_VIDEOS"},
        "clientContext": ctx,
        "requests": [{
            "resolution": req.resolution,
            "aspectRatio": req.aspectRatio,
            "seed": seed,
            "videoModelKey": req.videoModelKey,
            "metadata": {"workflowId": str(uuid.uuid4())},
            "videoInput": {"mediaId": req.videoMediaId},
        }],
        "useV2ModelConfig": True,
    }

    already = False
    try:
        result = await _flow_request(
            "POST",
            f"{FLOW_API_BASE}/video:batchAsyncGenerateVideoUpsampleVideo",
            token,
            body,
            project_id=project_id,
        )
        # Schema moi tra media[] (name = mediaId). Dung chung parser voi /videos/generate
        # de operationName khong bi null -> client poll duoc bang /videos/status.
        operations = _parse_video_response(result)
    except HTTPException as e:
        operations = _existing_upsample_ops(e, req.videoMediaId)
        if operations is None:
            raise
        already, result = True, {}
        logger.warning(f"[{project_id[:8]}] upscale {req.videoMediaId[:8]}: Google bao da co upscale "
                       f"dang chay -> tra {operations[0]['mediaId']} de client poll")

    return {
        "success": True,
        "batchId": batch_id,
        "operations": operations,
        "alreadyInProgress": already,
        "remainingCredits": result.get("remainingCredits"),
    }


FLOW_WEB = "https://flow.google.com"
_FLOW_WEB_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36")
_FLOW_WIZ_TTL_S = 600
_flow_wiz_cache: Dict[str, tuple] = {}   # sha256(cookies) -> (het han, at, f.sid, bl)
# Cookie vua bi 401 / khong dang nhap flow.google.com: bo qua Iyc41d mot luc, khong goi Google
# bang cookie cua khach moi lan poll (khach co the poll moi ~2s).
_FLOW_FAIL_TTL_S = 300
_flow_fail_until: Dict[str, float] = {}  # sha256(cookies) -> het han
_FLOW_VIDEO_URL_RE = re.compile(r'https://flow-content\.google/video/[^"\s]+')


def _cookie_key(cookies: str) -> str:
    return hashlib.sha256(cookies.encode()).hexdigest()


async def _flow_wiz(session: aiohttp.ClientSession, cookies: str, source_path: str) -> Optional[tuple]:
    """(at, f.sid, bl) bóc từ WIZ_global_data của trang flow.google.com — cần cho batchexecute.

    Không có SNlM0e = cookie không đăng nhập flow.google.com -> None.
    """
    key = _cookie_key(cookies)
    hit = _flow_wiz_cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1:]
    async with session.get(
        FLOW_WEB + source_path,
        headers={"Cookie": cookies, "User-Agent": _FLOW_WEB_UA, "Accept": "text/html"},
        timeout=aiohttp.ClientTimeout(total=20),
    ) as resp:
        html = await resp.text()
    m = re.search(r"WIZ_global_data\s*=\s*(\{.*?\});", html, re.S)
    wiz = json.loads(m.group(1)) if m else {}
    if not wiz.get("SNlM0e"):
        logger.info("flow.google.com: cookie không đăng nhập (không có SNlM0e)")
        return None
    vals = (wiz["SNlM0e"], wiz.get("FdrFJe", ""), wiz.get("cfb2h", ""))
    _flow_wiz_cache[key] = (time.time() + _FLOW_WIZ_TTL_S, *vals)
    return vals


async def _flow_batch_get_media_url(media_name: str, cookies: str, project_id: str = "") -> Optional[str]:
    """Signed video URL qua flow.google.com batchexecute Iyc41d (FlowService.BatchGetMedia).

    Chỉ cần cookie Google (SID/PSID...), không cần Bearer hay session-token labs.google.
    Response chứa https://flow-content.google/video/<id>?Expires=...&Signature=... (~6h, tải không cần cookie).
    """
    key = _cookie_key(cookies)
    if _flow_fail_until.get(key, 0) > time.time():
        return None
    source_path = f"/project/{project_id}" if project_id else "/"
    async with aiohttp.ClientSession() as session:
        wiz = await _flow_wiz(session, cookies, source_path)
        if not wiz:
            _flow_fail_until[key] = time.time() + _FLOW_FAIL_TTL_S
            return None
        at, fsid, bl = wiz
        params = {"rpcids": "Iyc41d", "source-path": source_path, "bl": bl, "f.sid": fsid,
                  "hl": "vi", "_reqid": str(random.randint(100000, 999999)), "rt": "c"}
        data = {"f.req": json.dumps([[["Iyc41d", json.dumps([[media_name]]), None, "generic"]]]),
                "at": at}
        async with session.post(
            f"{FLOW_WEB}/_/AiSandboxAngularFrontend/data/batchexecute", params=params, data=data,
            headers={"Cookie": cookies, "User-Agent": _FLOW_WEB_UA, "Origin": FLOW_WEB,
                     "Referer": f"{FLOW_WEB}/", "X-Same-Domain": "1"},
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            status, text = resp.status, await resp.text()
    url = _parse_batch_get_media_url(text, media_name)
    logger.info(f"Iyc41d: {media_name[:8]}... → {status} {'url' if url else 'no url'}")
    if status != 200:
        # at het han / phien bi thu hoi -> lan sau boc lai trang; 401/403 -> tam dung cookie nay
        _flow_wiz_cache.pop(key, None)
        if status in (401, 403):
            _flow_fail_until[key] = time.time() + _FLOW_FAIL_TTL_S
    return url


def _parse_batch_get_media_url(text: str, media_name: str) -> Optional[str]:
    """Lấy URL video của media_name từ response batchexecute (rt=c) của Iyc41d."""
    for line in text.splitlines():
        if '"wrb.fr"' not in line:
            continue
        try:
            entries = json.loads(line)
        except ValueError:
            continue
        for e in entries:
            if e[:2] != ["wrb.fr", "Iyc41d"]:
                continue
            if not e[2]:
                return None
            # payload la JSON long (Google escape = & thanh = &) -> parse roi duyet chuoi
            urls: list = []
            stack = [json.loads(e[2])]
            while stack:
                node = stack.pop()
                if isinstance(node, list):
                    stack.extend(node)
                elif isinstance(node, str) and _FLOW_VIDEO_URL_RE.fullmatch(node):
                    urls.append(node)
            own = [u for u in urls if f"/video/{media_name}?" in u]
            return (own or urls or [None])[0]
    return None


async def _flow_batchexecute(rpc: str, payload, cookies: str,
                             source_path: str = "/") -> tuple[int, Optional[str]]:
    """Goi 1 RPC flow.google.com batchexecute bang cookie Google.

    Tra (http status, chuoi JSON ben trong entry wrb.fr) — None neu khong co.
    Entry "er" (vd 401 = phien hong) tra ve ma loi cua no.
    """
    key = _cookie_key(cookies)
    async with aiohttp.ClientSession() as session:
        wiz = await _flow_wiz(session, cookies, source_path)
        if not wiz:
            return 401, None
        at, fsid, bl = wiz
        params = {"rpcids": rpc, "source-path": source_path, "bl": bl, "f.sid": fsid,
                  "hl": "vi", "_reqid": str(random.randint(100000, 999999)), "rt": "c"}
        data = {"f.req": json.dumps([[[rpc, json.dumps(payload), None, "generic"]]]), "at": at}
        async with session.post(
            f"{FLOW_WEB}/_/AiSandboxAngularFrontend/data/batchexecute", params=params, data=data,
            headers={"Cookie": cookies, "User-Agent": _FLOW_WEB_UA, "Origin": FLOW_WEB,
                     "Referer": f"{FLOW_WEB}/", "X-Same-Domain": "1"},
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            status, text = resp.status, await resp.text()
    if status != 200:
        _flow_wiz_cache.pop(key, None)
        return status, None
    for line in text.splitlines():
        if '"wrb.fr"' not in line and '"er"' not in line:
            continue
        try:
            entries = json.loads(line)
        except ValueError:
            continue
        for e in entries:
            if e[:2] == ["wrb.fr", rpc]:
                return 200, e[2]
            if e and e[0] == "er" and len(e) > 5 and e[5]:
                _flow_wiz_cache.pop(key, None)
                return int(e[5]), None
    return 200, None


async def _get_media_url(media_name: str, cookies: str, project_id: str = "") -> Optional[str]:
    """Signed video URL: labs.google getMediaUrlRedirect (session-token, sống lâu) trước,
    không được thì flow.google.com Iyc41d (cookie Google SID — bản copy chỉ sống ~20 phút)."""
    url = await _labs_media_url_redirect(media_name, cookies)
    if url:
        return url
    try:
        return await _flow_batch_get_media_url(media_name, cookies, project_id)
    except Exception as e:
        logger.warning(f"Iyc41d error: {e}")
        return None


async def _labs_media_url_redirect(media_name: str, cookies: str) -> Optional[str]:
    """Get signed video URL via labs.google getMediaUrlRedirect (needs labs next-auth session cookie)."""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"https://labs.google/fx/api/trpc/media.getMediaUrlRedirect?name={media_name}",
                headers={
                    "Cookie": cookies,
                    "Referer": "https://labs.google/",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                },
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                logger.info(f"getMediaUrlRedirect: {media_name[:8]}... → {resp.status}")
                if resp.status in (301, 302, 307, 308):
                    return resp.headers.get("Location")
    except Exception as e:
        logger.warning(f"getMediaUrlRedirect error: {e}")
    return None


@router.post("/videos/status")
async def check_video_status(req: VideoStatusRequest):
    """Poll video generation / upscale status.

    Strategy:
    1. 'media' format (works for all accounts, has error details)
    2. On SUCCESSFUL + cookies → _get_media_url (flow.google.com Iyc41d, labs fallback) for fifeUrl
    3. Fallback: if no projectId, use 'operations' format directly
    """
    in_progress = {"MEDIA_GENERATION_STATUS_PENDING", "MEDIA_GENERATION_STATUS_ACTIVE"}
    poll_url = f"{FLOW_API_BASE}/video:batchCheckAsyncVideoGenerationStatus"

    # Auto-fill cookies from token store if not provided
    cookies = req.cookies
    if not cookies and req.projectId and req.projectId in _token_store:
        cookies = _token_store[req.projectId].cookies

    # --- Step 1: Poll with 'media' format (needs projectId) ---
    tag = f"[{req.projectId[:8]}]" if req.projectId else ""
    logger.info(f"{tag} 🔍 Poll: projectId={req.projectId[:8] if req.projectId else 'N/A'}, cookies={'yes' if cookies else 'no'}, ops={[o.operationName[:8] for o in req.operations]}")
    if req.projectId:
        media_items = [
            {"name": op.operationName, "projectId": req.projectId}
            for op in req.operations
        ]
        try:
            logger.info(f"{tag} Step1: trying media format...")
            media_result = await _flow_request(
                "POST", poll_url, req.accessToken, {"media": media_items},
            )
            logger.info(f"{tag} Step1: media format OK, keys={list(media_result.keys()) if media_result else 'None'}")
        except HTTPException as e:
            logger.warning(f"{tag} Step1: media format failed ({e.status_code}), falling through")
            media_result = None

        if media_result and media_result.get("media"):
            statuses = []
            successful_names = []
            for m in media_result.get("media", []):
                media_meta = m.get("mediaMetadata", {})
                media_status_obj = media_meta.get("mediaStatus", {})
                status = media_status_obj.get("mediaGenerationStatus", "")
                gen_video = m.get("video", {}).get("generatedVideo", {})
                name = m.get("name", "")
                info: dict = {
                    "status": status,
                    "operationName": name,
                    "sceneId": "",
                    "mediaGenerationId": "",
                }
                if gen_video:
                    info["video"] = {
                        "fifeUrl": None,
                        "servingBaseUri": None,
                        "mediaId": name,
                        "seed": gen_video.get("seed"),
                        "prompt": gen_video.get("prompt"),
                        "model": gen_video.get("model"),
                        "aspectRatio": gen_video.get("aspectRatio"),
                    }
                if media_status_obj.get("error") or media_status_obj.get("failureReasons"):
                    info["error"] = media_status_obj.get("error")
                    info["failureReasons"] = media_status_obj.get("failureReasons")
                    info["audioGenerationFailures"] = media_status_obj.get("audioGenerationFailures")
                if status == "MEDIA_GENERATION_STATUS_SUCCESSFUL":
                    successful_names.append(name)
                statuses.append(info)

            logger.info(f"{tag} Step1: parsed {len(statuses)} items, successful={successful_names[:3]}")

            # Step 2: On SUCCESSFUL → get fifeUrl via _get_media_url (cookies)
            if successful_names and cookies:
                for s in statuses:
                    if s["status"] == "MEDIA_GENERATION_STATUS_SUCCESSFUL" and s.get("video"):
                        url = await _get_media_url(s["operationName"], cookies, req.projectId)
                        if url:
                            s["video"]["fifeUrl"] = url
                            logger.info(f"{tag} Step2: fifeUrl OK for {s['operationName'][:8]}")
                        else:
                            logger.warning(f"{tag} Step2: fifeUrl failed for {s['operationName'][:8]}")

            completed = all(s["status"] not in in_progress for s in statuses)
            return {
                "success": True,
                "completed": completed,
                "operations": statuses,
                "remainingCredits": media_result.get("remainingCredits"),
            }

    # --- Fallback: 'operations' format (no projectId or media failed) ---
    logger.info(f"{tag} Fallback: using operations format (media step skipped/failed)")
    ops = [
        {"operation": {"name": op.operationName}, "sceneId": op.sceneId, "status": "MEDIA_GENERATION_STATUS_PENDING"}
        for op in req.operations
    ]
    try:
        result = await _flow_request(
            "POST", poll_url, req.accessToken, {"operations": ops},
        )
    except HTTPException as e:
        # Token het han / khong co quyen: KHONG phai video hong -> tra dung loi,
        # neu bao FAILED thi client bo video dang chay / da xong.
        if e.status_code in (401, 403):
            raise
        if not req.projectId:
            # Google khong con nhan format operations (400 INVALID_ARGUMENT tu 2026-10)
            raise HTTPException(400, detail={
                "success": False, "error": "PROJECT_ID_REQUIRED",
                "message": "Poll video cần projectId (format operations không còn được Google hỗ trợ).",
            })
        return {
            "success": True,
            "completed": True,
            "operations": [
                {
                    "status": "MEDIA_GENERATION_STATUS_FAILED",
                    "operationName": op.operationName,
                    "sceneId": op.sceneId,
                    "error": {"code": 400, "message": "POLL_INVALID_ARGUMENT"},
                    "failureReasons": ["Google rejected poll request. Operation may have expired or is invalid."],
                }
                for op in req.operations
            ],
            "remainingCredits": None,
        }

    statuses = []
    for op in result.get("operations", []):
        operation = op.get("operation", {})
        metadata = operation.get("metadata", {})
        video = metadata.get("video", {})
        op_name = operation.get("name", "")
        status = op.get("status", "")
        info: dict = {
            "status": status,
            "operationName": op_name,
            "sceneId": op.get("sceneId"),
            "mediaGenerationId": op.get("mediaGenerationId"),
        }
        if video:
            info["video"] = {
                "fifeUrl": video.get("fifeUrl"),
                "servingBaseUri": video.get("servingBaseUri"),
                "mediaId": op_name,
                "seed": video.get("seed"),
                "prompt": video.get("prompt"),
                "model": video.get("model"),
                "aspectRatio": video.get("aspectRatio"),
            }
        statuses.append(info)

    completed = all(s["status"] not in in_progress for s in statuses)
    return {
        "success": True,
        "completed": completed,
        "operations": statuses,
        "remainingCredits": result.get("remainingCredits"),
    }
