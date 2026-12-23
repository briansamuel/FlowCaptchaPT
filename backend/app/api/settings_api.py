"""Runtime settings endpoints."""
from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional

from ..captcha.service import get_captcha_service
from ..config import settings

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsResponse(BaseModel):
    headless: bool
    max_concurrent: int
    cooldown: int
    cooldown_fail: int
    wait_delay: int
    profile_strategy: str = "single"
    rotation_profile_count: int = 1
    key_retry_count: int = 0
    key_retry_delay_s: float = 5
    key_retry_premint: bool = True


class UpdateSettings(BaseModel):
    headless: Optional[bool] = None
    max_concurrent: Optional[int] = None
    cooldown: Optional[int] = None
    cooldown_fail: Optional[int] = None
    wait_delay: Optional[int] = None
    key_retry_count: Optional[int] = None
    key_retry_delay_s: Optional[float] = None
    key_retry_premint: Optional[bool] = None


def _build_response(svc) -> SettingsResponse:
    return SettingsResponse(
        headless=svc.headless,
        max_concurrent=settings.max_concurrent,
        cooldown=svc.cooldown,
        cooldown_fail=svc.cooldown_fail,
        wait_delay=svc.wait_delay,
        profile_strategy=settings.profile_strategy,
        rotation_profile_count=settings.rotation_profile_count,
        key_retry_count=settings.key_retry_count,
        key_retry_delay_s=settings.key_retry_delay_s,
        key_retry_premint=settings.key_retry_premint,
    )


@router.get("", response_model=SettingsResponse)
async def get_settings():
    svc = get_captcha_service()
    return _build_response(svc)


@router.put("", response_model=SettingsResponse)
async def update_settings(req: UpdateSettings):
    svc = get_captcha_service()

    if req.headless is not None:
        svc.headless = req.headless
    if req.max_concurrent is not None:
        settings.max_concurrent = max(1, min(req.max_concurrent, 64))
        svc.set_concurrency(settings.max_concurrent)
    if req.cooldown is not None:
        svc.cooldown = max(0, min(req.cooldown, 300))
    if req.cooldown_fail is not None:
        svc.cooldown_fail = max(0, min(req.cooldown_fail, 600))
    if req.wait_delay is not None:
        svc.wait_delay = max(0, min(req.wait_delay, 60))
    if req.key_retry_count is not None:
        settings.key_retry_count = max(0, min(req.key_retry_count, 200))
    if req.key_retry_delay_s is not None:
        settings.key_retry_delay_s = max(0.0, min(req.key_retry_delay_s, 60.0))
    if req.key_retry_premint is not None:
        settings.key_retry_premint = req.key_retry_premint

    return _build_response(svc)


@router.get("/profile-info")
async def get_profile_info():
    """Get current profile strategy info."""
    svc = get_captcha_service()
    return svc.profile_info


@router.post("/clear-data")
async def trigger_clear_data():
    """Manually trigger clear browsing data."""
    from ..captcha.clear_data import clear_all_data
    from ..captcha.profile_manager import get_profile_manager

    pm = get_profile_manager()
    profile_dirs = []
    cdp_ports = []
    for svc in pm._services:
        profile_dirs.append(svc.profile_dir)
        port = svc._cdp_port or getattr(svc, '_cdp_port_override', None)
        if port:
            cdp_ports.append(port)

    if not profile_dirs:
        return {"status": "error", "message": "No profiles found"}

    try:
        await clear_all_data(profile_dirs, cdp_ports)
        return {"status": "ok", "message": f"Browsing data cleared for {len(profile_dirs)} profile(s)"}
    except Exception as e:
        return {"status": "error", "message": str(e)}
