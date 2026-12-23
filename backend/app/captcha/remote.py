"""Client for the shared mint service (app/mint_service).

Set FC_MINT_SERVICE_URL (e.g. http://127.0.0.1:8950) and the instance mints
through it instead of driving its own browser.
"""
from __future__ import annotations

import logging

import aiohttp

from ..config import settings
from .pristine import NotLoggedInError

logger = logging.getLogger(__name__)

_session: aiohttp.ClientSession | None = None


def enabled() -> bool:
    return bool(settings.mint_service_url)


async def _get_session() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=75))
    return _session


async def mint_remote(action: str) -> str:
    """Token from the mint service. Raises NotLoggedInError / RuntimeError."""
    url = settings.mint_service_url.rstrip("/") + "/mint"
    headers = {"X-Mint-Key": settings.mint_service_key} if settings.mint_service_key else {}
    session = await _get_session()
    try:
        async with session.get(url, params={"action": action}, headers=headers) as resp:
            try:
                data = await resp.json(content_type=None)
            except Exception:
                data = {"detail": {"error": "BAD_RESPONSE", "message": (await resp.text())[:200]}}
    except Exception as e:
        raise RuntimeError(f"mint service {url} unreachable: {type(e).__name__}: {e}") from e
    if not isinstance(data, dict):
        data = {"detail": {"error": "BAD_RESPONSE", "message": str(data)[:200]}}
    if resp.status == 200 and data.get("token"):
        logger.info("[mint-remote] %s token source=%s age=%sms elapsed=%sms",
                    action, data.get("source"), data.get("ageMs"), data.get("elapsedMs"))
        return data["token"]
    detail = data.get("detail", data) if isinstance(data, dict) else {}
    err = detail.get("error") if isinstance(detail, dict) else None
    msg = detail.get("message") if isinstance(detail, dict) else str(detail)
    if err == "FLOW_NOT_LOGGED_IN":
        raise NotLoggedInError(f"mint service: {msg}")
    raise RuntimeError(f"mint service HTTP {resp.status} {err}: {msg}")


async def request_clear(reason: str = "too_much_traffic") -> None:
    """Ask the mint service to clear its browsers' cache/site data (fire-and-forget).

    Called on PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC. The service
    enforces a min gap between clears, so a burst of 429s costs one clear.
    """
    url = settings.mint_service_url.rstrip("/") + "/clear"
    headers = {"X-Mint-Key": settings.mint_service_key} if settings.mint_service_key else {}
    try:
        session = await _get_session()
        async with session.post(url, params={"reason": reason}, headers=headers) as resp:
            data = await resp.json(content_type=None)
        logger.info("[mint-remote] clear requested (%s): %s", reason, str(data)[:160])
    except Exception as e:
        logger.warning("[mint-remote] clear request failed: %s", e)


async def service_status() -> dict:
    url = settings.mint_service_url.rstrip("/") + "/status"
    headers = {"X-Mint-Key": settings.mint_service_key} if settings.mint_service_key else {}
    session = await _get_session()
    async with session.get(url, headers=headers) as resp:
        return await resp.json(content_type=None)


async def close() -> None:
    if _session is not None and not _session.closed:
        await _session.close()
