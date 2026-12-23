"""
Google Vids API - tao video Omni Flash qua docs.google.com/videos.

T2V: chi promptText. R2V: them referenceImages (toi da 3 anh, base64 hoac url).

Khong can reCAPTCHA / accessToken: chi can cookie Google (co SAPISID, __Secure-1PAPISID,
__Secure-3PAPISID). Generate tra ket qua dong bo (~30s), khong can poll.

Prefix: /api/vids
"""
from __future__ import annotations

import base64
import logging
import time
from typing import Any, Dict, List, Optional, Union
from urllib.parse import urlparse

import aiohttp
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..captcha.proxy import get_proxy_manager
from .flow import ReferenceImage, _download_image_url
from ..vids.client import (
    ASPECT_RES_CODES,
    MAX_DURATION_S,
    MAX_REFERENCE_IMAGES,
    MIN_DURATION_S,
    UA,
    GoogleCookies,
    VidsError,
    generate,
    normalize_aspect,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/vids", tags=["vids"])

CookiesInput = Union[str, List[Dict[str, Any]], Dict[str, Any]]


class VidsGenerateRequest(BaseModel):
    cookies: CookiesInput                  # chuoi Cookie header | list cookie export | {"cookies": [...]}
    promptText: str
    aspectRatio: str = "16:9"              # 16:9 | 9:16 | VIDEO_ASPECT_RATIO_LANDSCAPE | ..._PORTRAIT
    resolution: str = "720p"               # 720p | 1080p
    durationSeconds: int = 8               # 3-10, moi giay ton 1 quota
    docId: Optional[str] = None            # bo trong -> tao 1 doc Vids moi (duoc cache theo tai khoan)
    referenceImages: Optional[List[ReferenceImage]] = None  # co anh -> R2V (base64 hoac url, toi da 3)
    useProxy: bool = False


class VidsDownloadRequest(BaseModel):
    cookies: CookiesInput
    url: str
    useProxy: bool = False


def _raise(e: VidsError):
    raise HTTPException(e.status, detail={"success": False, "error": e.code, "message": e.message,
                                          "statusCode": e.status})


async def _image_bytes(ref: ReferenceImage) -> bytes:
    if ref.url:
        return await _download_image_url(ref.url, min_size=100)
    b64 = ref.base64.split(",", 1)[1] if ref.base64.startswith("data:") else ref.base64
    try:
        data = base64.b64decode(b64, validate=False)
    except ValueError:
        data = b""
    if not data:
        _raise(VidsError("INVALID_REFERENCE_IMAGE", "referenceImages can base64 hoac url hop le", 400))
    return data


def _proxy(use: bool) -> Optional[str]:
    mgr = get_proxy_manager() if use else None
    return mgr.aiohttp_proxy() if mgr else None


@router.get("/models")
async def list_models():
    return {
        "success": True,
        "models": [{
            "key": "omni_flash",
            "label": "Omni Flash (Vids)",
            "modes": ["t2v", "r2v"],
            "maxReferenceImages": MAX_REFERENCE_IMAGES,
            "aspectRatios": sorted({a for a, _ in ASPECT_RES_CODES}),
            "resolutions": sorted({r for _, r in ASPECT_RES_CODES}),
            "durationSeconds": {"min": MIN_DURATION_S, "max": MAX_DURATION_S},
            "quotaPerSecond": 1,
        }],
    }


@router.post("/videos/generate")
async def generate_video(req: VidsGenerateRequest):
    t0 = time.time()
    refs = req.referenceImages or []
    if len(refs) > MAX_REFERENCE_IMAGES:
        _raise(VidsError("TOO_MANY_REFERENCES", f"Toi da {MAX_REFERENCE_IMAGES} anh tham chieu", 400))
    images = [await _image_bytes(r) for r in refs]
    try:
        cookies = GoogleCookies.parse(req.cookies)
        result = await generate(cookies, req.promptText, req.aspectRatio, req.resolution,
                                req.durationSeconds, req.docId, _proxy(req.useProxy), images)
    except VidsError as e:
        logger.warning("[vids] generate loi %s: %s", e.code, e.message[:200])
        _raise(e)
    except aiohttp.ClientError as e:
        _raise(VidsError("NETWORK_ERROR", f"Loi mang khi goi Vids: {e}", 502))
    video = result["videos"][0]
    return {
        "success": True,
        "requestId": result["requestId"],
        "model": "omni_flash",
        "mode": result["mode"],
        "aspectRatio": normalize_aspect(req.aspectRatio),
        "resolution": req.resolution.lower(),
        "videoUrl": video["url"],
        "width": video["width"],
        "height": video["height"],
        "durationSeconds": video["durationSeconds"] or req.durationSeconds,
        "videos": result["videos"],
        "quota": result["quota"],
        "docId": result["docId"],
        "elapsedMs": int((time.time() - t0) * 1000),
    }


@router.post("/media/download")
async def download_media(req: VidsDownloadRequest):
    """Link contribution-rt.usercontent.google.com can cookie Google -> server tai ho va stream ve."""
    parsed = urlparse(req.url)
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".google.com"):
        _raise(VidsError("INVALID_URL", "Chi ho tro link *.google.com", 400))
    cookies = GoogleCookies.parse(req.cookies)
    session = aiohttp.ClientSession()
    try:
        resp = await session.get(req.url, headers={"User-Agent": UA, "Cookie": cookies.header_for(req.url)},
                                 proxy=_proxy(req.useProxy), timeout=aiohttp.ClientTimeout(total=300))
    except aiohttp.ClientError as e:
        await session.close()
        _raise(VidsError("DOWNLOAD_FAILED", f"Loi mang: {e}", 502))
    if resp.status != 200:
        status = resp.status
        resp.release()
        await session.close()
        _raise(VidsError("DOWNLOAD_FAILED", f"Tai video that bai: HTTP {status}", 502))

    async def body():
        try:
            async for chunk in resp.content.iter_chunked(256 * 1024):
                yield chunk
        finally:
            resp.release()
            await session.close()

    headers = {"Content-Disposition": 'attachment; filename="video.mp4"'}
    if resp.content_length:
        headers["Content-Length"] = str(resp.content_length)
    return StreamingResponse(body(), media_type=resp.content_type or "video/mp4", headers=headers)
