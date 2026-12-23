"""Ngat mach theo tai khoan (project) khach.

Do 2026-11-28 (inst 07/08/11): tai khoan da bi Google danh dau van ban lien tuc sau khi loi
(c08557fd 60/60 lan 403 trong 20 phut, trung vi 11 s sau moi lan 429). Moi lan nhu vay ton mot
lan mint reCAPTCHA va keo diem cua IP + profile Chrome xuong — ca IP proxy moi cung chay trong ~1 gio.

Co che: project bi `fails` lan 403 UNUSUAL_ACTIVITY / 429 TOO_MUCH_TRAFFIC trong `window_s` giay
-> chan `cooldown_s` giay ngay tai FlowCore (429 ACCOUNT_COOLDOWN + Retry-After, khong mint, khong goi
Google). Mot lan thanh cong xoa bo dem. Trang thai nam trong bo nho tien trinh (moi instance tu hoc).
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Callable, Dict, Optional

from fastapi import HTTPException

logger = logging.getLogger(__name__)

BLOCK_REASONS = {"PUBLIC_ERROR_UNUSUAL_ACTIVITY", "PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC"}
_MAX_KEYS = 20000


class AccountGuard:
    def __init__(self, fails: int = 3, window_s: int = 300, cooldown_s: int = 1800,
                 clock: Callable[[], float] = time.time):
        self.fails, self.window_s, self.cooldown_s, self._now = fails, window_s, cooldown_s, clock
        self._fail_ts: Dict[str, deque] = {}
        self._blocked: Dict[str, float] = {}
        self._lock = threading.Lock()
        self.blocked_requests = 0

    @property
    def enabled(self) -> bool:
        return self.cooldown_s > 0 and self.fails > 0

    @staticmethod
    def _key(project_id: Optional[str]) -> Optional[str]:
        return project_id if project_id and project_id != "auto" else None

    def record(self, project_id: Optional[str], reason: Optional[str]) -> None:
        """reason=None: lan goi thanh cong. reason trong BLOCK_REASONS: tinh mot lan loi."""
        key = self._key(project_id)
        if not key or not self.enabled:
            return
        now = self._now()
        with self._lock:
            if reason is None:
                self._fail_ts.pop(key, None)
                return
            if reason not in BLOCK_REASONS:
                return
            q = self._fail_ts.setdefault(key, deque())
            q.append(now)
            while q and q[0] < now - self.window_s:
                q.popleft()
            if len(q) >= self.fails:
                self._blocked[key] = now + self.cooldown_s
                self._fail_ts.pop(key, None)
                logger.warning("[guard] project %s: %d lan %s trong %ds -> tam chan %d phut",
                               key[:8], len(q), reason, self.window_s, self.cooldown_s // 60)
            if len(self._fail_ts) > _MAX_KEYS:            # chong phinh bo nho
                for k in list(self._fail_ts)[: len(self._fail_ts) - _MAX_KEYS]:
                    self._fail_ts.pop(k, None)

    def blocked_until(self, project_id: Optional[str]) -> Optional[float]:
        key = self._key(project_id)
        if not key:
            return None
        with self._lock:
            until = self._blocked.get(key)
            if until and until <= self._now():
                self._blocked.pop(key, None)
                return None
            return until

    def check(self, project_id: Optional[str]) -> None:
        """Dang bi chan -> raise 429 ACCOUNT_COOLDOWN (truoc khi mint / goi Google)."""
        if not self.enabled:
            return
        until = self.blocked_until(project_id)
        if not until:
            return
        self.blocked_requests += 1
        wait = max(1, int(until - self._now()))
        raise HTTPException(429, headers={"Retry-After": str(wait)}, detail={
            "success": False,
            "error": "ACCOUNT_COOLDOWN",
            "message": (f"Tai khoan/project nay bi Google tu choi lien tuc (403/429). FlowCore tam ngung nhan "
                        f"request cua no {wait // 60} phut {wait % 60} giay de tai khoan hoi phuc va khong keo "
                        f"cac tai khoan khac xuong. Dung tai khoan khac trong luc cho."),
            "retryAfterS": wait,
            "projectId": project_id,
        })

    def snapshot(self) -> dict:
        now = self._now()
        with self._lock:
            blocked = {k: int(v - now) for k, v in self._blocked.items() if v > now}
        return {"enabled": self.enabled, "fails": self.fails, "windowS": self.window_s,
                "cooldownS": self.cooldown_s, "blocked": blocked, "blockedRequests": self.blocked_requests}


_guard: Optional[AccountGuard] = None


def get_account_guard() -> AccountGuard:
    global _guard
    if _guard is None:
        from ..config import settings
        _guard = AccountGuard(settings.account_guard_fails, settings.account_guard_window_s,
                              settings.account_cooldown_s)
    return _guard
