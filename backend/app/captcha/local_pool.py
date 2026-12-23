"""Pool token reCAPTCHA mint san ngay trong instance, bang Chrome cua chinh instance.

Dung lai TokenPool cua mint service (app/mint_service/pool.py): worker mint truoc
FC_MINT_POOL_SIZE token moi action, request lay token co san thay vi doi mint.
Token song ~120s nen bo sau FC_MINT_POOL_TTL_S va mint bu; action khong ai dung
trong FC_MINT_POOL_IDLE_S thi ngung nap.

LUU Y luu luong: pool N token, TTL T giay -> khi dang hoat dong se mint N token moi
T giay du co dung hay khong (vd 15 token / 90s = 10 lan mint/phut MOI action), tren
MOT profile. Profile bi mint qua nhieu se dinh PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC.

FC_MINT_POOL_SIZE=0 (mac dinh) -> tat, moi request tu mint nhu truoc.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

from ..config import settings
from ..mint_service.pool import TokenPool
from .pristine import get_pristine_minter

logger = logging.getLogger(__name__)


class _MinterSlot:
    """PristineMinter cua instance duoi dang 'slot' cua TokenPool (co backoff khi loi)."""

    index = 1

    def __init__(self, headless: bool):
        self.headless = headless
        self.backoff_until = 0.0
        self.last_error: Optional[str] = None
        self._fails = 0

    @property
    def available(self) -> bool:
        return time.time() >= self.backoff_until

    async def mint(self, action: str) -> str:
        try:
            token = await get_pristine_minter().mint(action)
        except Exception as e:
            # Khong de worker mint lien tuc vao mot browser dang hong.
            self._fails += 1
            self.last_error = str(e)
            self.backoff_until = time.time() + min(60, 5 * 2 ** (self._fails - 1))
            raise
        self._fails, self.last_error = 0, None
        return token


_pool: Optional[TokenPool] = None


def get_local_pool() -> Optional[TokenPool]:
    """TokenPool cua instance, None neu tat. Goi lan dau trong event loop (worker la asyncio task)."""
    global _pool
    if settings.mint_pool_size <= 0:
        return None
    if _pool is None:
        actions = [a.strip() for a in settings.mint_pool_actions.split(",") if a.strip()]
        _pool = TokenPool([_MinterSlot(settings.headless)], pool_size=settings.mint_pool_size,
                          ttl_s=settings.mint_pool_ttl_s, idle_stop_s=settings.mint_pool_idle_s,
                          prefill_actions=actions)
        _pool.start()
        logger.info(f"Mint pool: {settings.mint_pool_size} token/action, ttl={settings.mint_pool_ttl_s}s, "
                    f"idle={settings.mint_pool_idle_s}s, prefill={actions}")
    return _pool


async def stop_local_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.stop()
        _pool = None
