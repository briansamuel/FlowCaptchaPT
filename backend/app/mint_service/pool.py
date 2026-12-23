"""Pre-minted reCAPTCHA token pool.

Keeps ``pool_size`` fresh tokens per action so /mint answers instantly; one
background worker per browser slot mints replacements. Tokens are single-use
and expire (~2 min), so they are handed out FIFO and dropped after ``ttl_s``.
An action nobody asked for in ``idle_stop_s`` is no longer refilled (avoids
minting non-stop for nothing); the next request re-activates it.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional, Protocol

logger = logging.getLogger(__name__)


class Slot(Protocol):
    index: int
    available: bool

    async def mint(self, action: str) -> str: ...


@dataclass
class _ActionPool:
    tokens: deque = field(default_factory=deque)   # (token, minted_at)
    in_flight: int = 0
    last_demand: float = 0.0
    served_pool: int = 0
    served_live: int = 0
    expired: int = 0


class TokenPool:
    def __init__(self, slots: list, *, pool_size: int, ttl_s: float,
                 idle_stop_s: float, prefill_actions: list[str],
                 live_timeout_s: float = 60, headed_actions: set[str] | None = None):
        self.slots = slots
        # actions only a headed browser may mint (when one is configured)
        self.headed_actions = set(headed_actions or ())
        self.pool_size = pool_size
        self.ttl_s = ttl_s
        self.idle_stop_s = idle_stop_s
        self.live_timeout_s = live_timeout_s
        self._pools: dict[str, _ActionPool] = {}
        self._changed = asyncio.Event()
        self._workers: list[asyncio.Task] = []
        self._rr = 0
        now = time.time()
        for a in prefill_actions:
            self._pool(a).last_demand = now  # prefill at startup

    def _pool(self, action: str) -> _ActionPool:
        p = self._pools.get(action)
        if p is None:
            p = self._pools[action] = _ActionPool()
        return p

    def _purge(self, p: _ActionPool) -> None:
        cutoff = time.time() - self.ttl_s
        while p.tokens and p.tokens[0][1] < cutoff:
            p.tokens.popleft()
            p.expired += 1

    def _has_headed(self) -> bool:
        return any(not getattr(s, "headless", False) for s in self.slots)

    def _serves(self, slot, action: str) -> bool:
        """Headed-only actions stay off headless slots while a headed one exists."""
        if action in self.headed_actions and getattr(slot, "headless", False):
            return not self._has_headed()
        return True

    def _most_needed(self, slot=None) -> Optional[str]:
        """Active action with the largest deficit (counting in-flight mints)."""
        now = time.time()
        best, best_deficit = None, 0
        for action, p in self._pools.items():
            if now - p.last_demand > self.idle_stop_s:
                continue
            if slot is not None and not self._serves(slot, action):
                continue
            self._purge(p)
            deficit = self.pool_size - len(p.tokens) - p.in_flight
            if deficit > best_deficit:
                best, best_deficit = action, deficit
        return best

    def _next_expiry_in(self) -> float:
        oldest = [p.tokens[0][1] for p in self._pools.values() if p.tokens]
        if not oldest:
            return 5.0
        return max(0.5, min(oldest) + self.ttl_s - time.time())

    # -- workers --------------------------------------------------------------

    def start(self) -> None:
        for slot in self.slots:
            self._workers.append(asyncio.create_task(self._worker(slot)))

    async def stop(self) -> None:
        for t in self._workers:
            t.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers = []

    async def _worker(self, slot) -> None:
        while True:
            try:
                if not slot.available:
                    await asyncio.sleep(1)
                    continue
                action = self._most_needed(slot)
                if action is None:
                    self._changed.clear()
                    try:
                        await asyncio.wait_for(self._changed.wait(), timeout=self._next_expiry_in())
                    except asyncio.TimeoutError:
                        pass
                    continue
                p = self._pool(action)
                p.in_flight += 1
                try:
                    token = await slot.mint(action)
                    p.tokens.append((token, time.time()))
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # slot sets its own backoff
                    logger.warning("[mint] slot %d refill %s failed: %s", slot.index, action, e)
                finally:
                    p.in_flight -= 1
            except asyncio.CancelledError:
                return

    # -- API --------------------------------------------------------------------

    async def get(self, action: str) -> tuple[str, str, int]:
        """Return (token, source, age_ms). Pool first, else live mint."""
        p = self._pool(action)
        p.last_demand = time.time()
        self._purge(p)
        if p.tokens:
            token, ts = p.tokens.popleft()
            p.served_pool += 1
            self._changed.set()  # wake a worker to refill
            return token, "pool", int((time.time() - ts) * 1000)
        self._changed.set()
        token = await asyncio.wait_for(self._live_mint(action), timeout=self.live_timeout_s)
        p.served_live += 1
        return token, "live", 0

    async def _live_mint(self, action: str) -> str:
        if not self.slots:
            raise RuntimeError("no browser slot configured")
        slots = [s for s in self.slots if s.available and self._serves(s, action)]
        if not slots:
            # Every browser is in backoff (logged out / crashed). Re-raise the
            # last known reason instead of re-minting and growing the backoff.
            worst = max(self.slots, key=lambda s: s.backoff_until)
            raise RuntimeError(
                f"all {len(self.slots)} browser(s) unavailable for {action} "
                f"(retry in {max(0, int(worst.backoff_until - time.time()))}s): "
                f"{getattr(worst, 'last_error', None) or 'unknown'}"
            )
        last: Optional[Exception] = None
        for i in range(len(slots)):
            slot = slots[(self._rr + i) % len(slots)]
            try:
                token = await slot.mint(action)
                self._rr = (self._rr + i + 1) % len(slots)
                return token
            except Exception as e:
                last = e
        raise last  # type: ignore[misc]

    def info(self) -> dict:
        now = time.time()
        out = {}
        for action, p in self._pools.items():
            self._purge(p)
            out[action] = {
                "ready": len(p.tokens), "inFlight": p.in_flight,
                "active": now - p.last_demand <= self.idle_stop_s,
                "servedPool": p.served_pool, "servedLive": p.served_live,
                "expired": p.expired,
                "oldestAgeMs": int((now - p.tokens[0][1]) * 1000) if p.tokens else None,
            }
        return out
