"""Shared reCAPTCHA mint service for all FlowCaptchaPT API instances.

1-2 logged-in browsers (PristineMinter) + a pre-minted token pool, so the 10
API instances need no browser of their own and requests don't wait for a mint.

Run:   venv\\Scripts\\python.exe -m uvicorn app.mint_service.main:app --host 127.0.0.1 --port 8950
Login: venv\\Scripts\\python.exe -m app.mint_service.login 1   (service stopped)

Instances use it with FC_MINT_SERVICE_URL=http://127.0.0.1:8950
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Body, FastAPI, Header, HTTPException, Query

from ..captcha.pristine import NotLoggedInError
from ..captcha.proxy import configure_proxy
from .browser import BrowserSlot
from .clear import ClearScheduler
from .config import mint_settings as cfg
from .pool import TokenPool

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

_ACTION_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_slots: list[BrowserSlot] = []
_pool: Optional[TokenPool] = None
_clear: Optional[ClearScheduler] = None
_started = time.time()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _pool, _clear
    proxy = configure_proxy(cfg.proxy, cfg.proxy_api_url, cfg.proxy_type, cfg.proxy_relay_port)
    for i, (d, headless) in enumerate(cfg.profile_specs, start=1):
        _slots.append(BrowserSlot(i, d, cfg.base_cdp_port + i - 1, headless=headless,
                                  browser_path=cfg.browser_path, project_url=cfg.project_url,
                                  proxy=proxy))
    _pool = TokenPool(_slots, pool_size=cfg.pool_size, ttl_s=cfg.token_ttl_s,
                      idle_stop_s=cfg.idle_stop_s, prefill_actions=cfg.prefill_action_list,
                      live_timeout_s=cfg.live_mint_timeout_s, headed_actions=cfg.headed_action_set)
    logger.info("[mint] %d slot(s) %s, pool=%d/action, ttl=%ss, prefill=%s, headed-only=%s",
                len(_slots), [("headless" if s.headless else "headed") for s in _slots],
                cfg.pool_size, cfg.token_ttl_s, cfg.prefill_action_list, sorted(cfg.headed_action_set))
    if cfg.headed_action_set and all(s.headless for s in _slots):
        logger.warning("[mint] every browser is headless but %s need a headed one - "
                       "those tokens will likely get PUBLIC_ERROR_UNUSUAL_ACTIVITY", sorted(cfg.headed_action_set))
    _pool.start()
    _clear = ClearScheduler(_slots, interval_min=cfg.clear_interval_min, min_gap_s=cfg.clear_min_gap_s)
    _clear.last_clear_at = time.time()  # first periodic clear one interval after start
    _clear.start()
    logger.info("[mint] clear: every %s min (0=off), min gap %ss", cfg.clear_interval_min, cfg.clear_min_gap_s)
    yield
    await _clear.stop()
    await _pool.stop()
    for s in _slots:
        await s.stop()


app = FastAPI(title="FlowCaptchaPT Mint Service", lifespan=lifespan)


def _check_key(key: Optional[str]) -> None:
    if cfg.api_key and key != cfg.api_key:
        raise HTTPException(401, detail={"success": False, "error": "UNAUTHORIZED"})


@app.get("/mint")
async def mint(action: str = Query("IMAGE_GENERATION"),
               x_mint_key: Optional[str] = Header(None)):
    _check_key(x_mint_key)
    if not _ACTION_RE.match(action):
        raise HTTPException(400, detail={"success": False, "error": "BAD_ACTION", "message": action})
    t0 = time.time()
    try:
        token, source, age_ms = await _pool.get(action)
    except NotLoggedInError as e:
        raise HTTPException(503, detail={"success": False, "error": "FLOW_NOT_LOGGED_IN",
                                         "message": str(e)})
    except asyncio.TimeoutError:  # py3.10: not the builtin TimeoutError
        raise HTTPException(503, detail={"success": False, "error": "MINT_TIMEOUT",
                                         "message": f"live mint > {cfg.live_mint_timeout_s}s"})
    except Exception as e:
        raise HTTPException(503, detail={"success": False, "error": "RECAPTCHA_MINT_FAILED",
                                         "message": f"{type(e).__name__}: {e}"})
    return {"success": True, "token": token, "action": action, "source": source,
            "ageMs": age_ms, "elapsedMs": int((time.time() - t0) * 1000)}


@app.get("/status")
async def status(x_mint_key: Optional[str] = Header(None)):
    _check_key(x_mint_key)
    return {"success": True, "uptimeS": int(time.time() - _started),
            "headless": cfg.headless, "headedActions": sorted(cfg.headed_action_set),
            "poolSize": cfg.pool_size, "ttlS": cfg.token_ttl_s,
            "slots": [s.info() for s in _slots], "pools": _pool.info() if _pool else {},
            "clear": _clear.info() if _clear else {}}


@app.post("/clear")
async def clear_now(force: bool = Query(False), reason: str = Query("manual"),
                    x_mint_key: Optional[str] = Header(None)):
    """Clear cache/site data on every mint browser now (login kept).

    Instances call this on PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC; the
    min-gap floor stops a burst of failing requests from clearing in a loop.
    """
    _check_key(x_mint_key)
    return {"success": True, **(await _clear.clear_all(reason=reason[:40], force=force))}


@app.put("/settings")
async def update_settings(body: dict = Body(...), x_mint_key: Optional[str] = Header(None)):
    """Runtime tuning: {"clearIntervalMin": 10, "clearMinGapS": 60, "poolSize": 4}."""
    _check_key(x_mint_key)
    if "clearIntervalMin" in body:
        _clear.interval_min = max(0.0, min(float(body["clearIntervalMin"]), 24 * 60))
    if "clearMinGapS" in body:
        _clear.min_gap_s = max(0.0, min(float(body["clearMinGapS"]), 3600))
    if "poolSize" in body:
        _pool.pool_size = max(0, min(int(body["poolSize"]), 20))
    return {"success": True, "clear": _clear.info(), "poolSize": _pool.pool_size}


@app.get("/health")
async def health():
    ok = any(s.state == "ready" for s in _slots)
    return {"status": "ok" if ok else "degraded"}
