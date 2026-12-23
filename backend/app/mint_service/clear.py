"""Login-preserving browsing-data clear for a mint browser.

Flow starts answering PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC after many
generations from one browser; clearing the profile's cache/site data resets
that. The instances' clear_data.py clicks "Delete data" with every box ticked,
which also wipes cookies and logs the profile out — useless here.

What this clears (via CDP, browser keeps running, login cookies untouched):
- HTTP cache (Network.clearBrowserCache)
- site storage of Flow + reCAPTCHA origins: localStorage, IndexedDB, Cache
  Storage, service workers, shader cache (Storage.clearDataForOrigin)
- reCAPTCHA's own tracking cookie ``_GRECAPTCHA`` (google.com / recaptcha.net)
- then the minter tab is closed so the next mint starts a fresh document
"""
from __future__ import annotations

import asyncio
import logging
import time

from ..captcha.cdp_client import RawCDPClient

logger = logging.getLogger(__name__)

# Everything Storage.clearDataForOrigin knows about, except "cookies".
_STORAGE_TYPES = ("appcache,cache_storage,file_systems,indexeddb,local_storage,"
                  "shader_cache,websql,service_workers,interest_groups,shared_storage,"
                  "storage_buckets")
_ORIGINS = (
    "https://flow.google.com", "https://labs.google", "https://www.google.com",
    "https://recaptcha.net", "https://www.recaptcha.net", "https://www.gstatic.com",
)
_RECAPTCHA_COOKIES = {"_GRECAPTCHA"}


async def clear_browser_data(port: int) -> dict:
    """Clear cache/site data/_GRECAPTCHA on the browser at ``port``. Keeps login."""
    t0 = time.time()
    cdp = RawCDPClient(port)
    await cdp.connect()
    tab = None
    out = {"origins": 0, "cookiesDeleted": 0}
    try:
        tab = await cdp.create_tab("about:blank", background=True)
        page = await cdp.attach_to_target(tab)
        await page.send("Network.enable")
        await page.send("Network.clearBrowserCache")
        for origin in _ORIGINS:
            try:
                await page.send("Storage.clearDataForOrigin",
                                {"origin": origin, "storageTypes": _STORAGE_TYPES})
                out["origins"] += 1
            except Exception as e:  # unknown type on older Chrome -> retry minimal set
                try:
                    await page.send("Storage.clearDataForOrigin",
                                    {"origin": origin,
                                     "storageTypes": "cache_storage,indexeddb,local_storage,service_workers"})
                    out["origins"] += 1
                except Exception as e2:
                    logger.warning("[clear] %s: %s / %s", origin, e, e2)
        ck = await cdp.send("Storage.getCookies")
        for c in ck["result"]["cookies"]:
            if c["name"] in _RECAPTCHA_COOKIES:
                await page.send("Network.deleteCookies",
                                {"name": c["name"], "domain": c["domain"], "path": c.get("path", "/")})
                out["cookiesDeleted"] += 1
    finally:
        if tab:
            try:
                await cdp.close_tab(tab)
            except Exception:
                pass
        await cdp.close()
    out["elapsedMs"] = int((time.time() - t0) * 1000)
    return out


class ClearScheduler:
    """Periodic + on-demand clear across slots, one slot at a time."""

    def __init__(self, slots: list, *, interval_min: float, min_gap_s: float):
        self.slots = slots
        self.interval_min = interval_min      # 0 = periodic clear off
        self.min_gap_s = min_gap_s            # floor between two clears (on-demand storms)
        self.last_clear_at: float = 0.0
        self.count = 0
        self.last_result: dict | None = None
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            try:
                if self.interval_min <= 0:
                    await asyncio.sleep(5)
                    continue
                due = self.last_clear_at + self.interval_min * 60
                now = time.time()
                if now < due:
                    await asyncio.sleep(min(5.0, due - now))
                    continue
                await self.clear_all(reason="scheduled")
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.warning("[clear] scheduler error: %s", e)
                await asyncio.sleep(5)

    async def clear_all(self, *, reason: str, force: bool = False) -> dict:
        """Clear every slot sequentially so at least one browser keeps minting."""
        async with self._lock:
            since = time.time() - self.last_clear_at
            if not force and since < self.min_gap_s:
                return {"skipped": True, "reason": f"cleared {int(since)}s ago (min gap {int(self.min_gap_s)}s)"}
            results = []
            for slot in self.slots:
                try:
                    await slot.ensure_browser()
                    r = await asyncio.wait_for(clear_browser_data(slot.port), timeout=30)
                    await slot.minter.reset()  # fresh tab + fresh reCAPTCHA client
                    results.append({"slot": slot.index, **r})
                    logger.info("[clear] slot %d (%s): %s", slot.index, reason, r)
                except Exception as e:
                    results.append({"slot": slot.index, "error": str(e)})
                    logger.warning("[clear] slot %d (%s) failed: %s", slot.index, reason, e)
            self.last_clear_at = time.time()
            self.count += 1
            self.last_result = {"reason": reason, "at": int(self.last_clear_at), "slots": results}
            return self.last_result

    def info(self) -> dict:
        return {
            "intervalMin": self.interval_min, "minGapS": self.min_gap_s, "count": self.count,
            "lastClearAgoS": int(time.time() - self.last_clear_at) if self.last_clear_at else None,
            "nextInS": (max(0, int(self.last_clear_at + self.interval_min * 60 - time.time()))
                        if self.interval_min > 0 else None),
            "last": self.last_result,
        }
