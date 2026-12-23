"""FlowCaptchaPT - Captcha Token Service."""
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .config import settings
from .version import APP_VERSION

_start_time = time.time()
from .database import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
from .logsetup import add_file_handler
add_file_handler(settings.log_file)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing database...")
    await init_db()
    logger.info(f"DB: {settings.database_url}")
    logger.info(f"Chrome profile: {settings.chrome_profile_path}")
    logger.info(f"Headless: {settings.headless}")
    logger.info(f"Max concurrent: {settings.max_concurrent}")

    # Relay proxy bat ngay luc khoi dong: Chrome con song tu lan chay truoc dang tro vao
    # relay, relay chua chay thi Chrome mat mang. Loi chi log - Chrome moi se khong duoc bat.
    from .captcha.proxy import configure_proxy
    proxy_mgr = configure_proxy(settings.proxy, settings.proxy_api_url,
                                settings.proxy_type, settings.proxy_relay_port,
                                health_interval_s=settings.proxy_health_interval_s,
                                health_fails=settings.proxy_health_fails,
                                health_slow_s=settings.proxy_health_slow_s)
    if proxy_mgr:
        import asyncio
        try:
            await asyncio.get_running_loop().run_in_executor(None, proxy_mgr.ensure_started)
        except Exception as e:
            logger.error(f"Proxy: khong khoi dong duoc relay: {e}")
    else:
        logger.info("Proxy: none")

    # Start clear data scheduler.
    # Duong V3 mint token bang PristineMinter, khong qua profile_manager, nen lay
    # CDP port tu minter — lay tu profile_manager se ra sai port va clear nham browser.
    from .captcha.clear_data import start_clear_data_scheduler, stop_clear_data_scheduler

    def _clear_info():
        from .captcha.pristine import get_pristine_minter
        return {
            "profile_dirs": [str(settings.chrome_profile_path)],
            "cdp_ports": [get_pristine_minter().cdp_port],
        }

    start_clear_data_scheduler(settings.clear_data_interval, _clear_info)
    logger.info(
        f"Clear data scheduler: every {settings.clear_data_interval} min "
        f"(profile={settings.chrome_profile_path.name})"
    )

    # Pool token mint san: bat ngay de nap truoc request dau tien.
    from .captcha import remote as _remote
    from .captcha.local_pool import get_local_pool, stop_local_pool
    if settings.mint_pool_size > 0 and _remote.enabled():
        logger.warning("Mint pool: bo qua vi dang dung mint service (FC_MINT_SERVICE_URL)")
    elif get_local_pool() is None:
        logger.info("Mint pool: tat (moi request tu mint)")

    yield

    await stop_local_pool()
    stop_clear_data_scheduler()
    from .captcha import remote
    await remote.close()
    from .captcha.service import get_captcha_service
    svc = get_captcha_service()
    await svc.close()
    logger.info("Shutdown complete")


app = FastAPI(
    title="FlowCaptchaPT",
    description="reCAPTCHA Enterprise Token Service + Google Labs Flow API Proxy",
    version=APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routes
from .api.captcha import router as captcha_router
from .api.keys import router as keys_router
from .api.settings_api import router as settings_router
from .api.dashboard import router as dashboard_router
from .api.logs import router as logs_router
from .api.flow import router as flow_router
from .api.flow_v3 import router as flow_v3_router
from .api.vids import router as vids_router
from .api.flow_v3_tasks import router as flow_v3_tasks_router

app.include_router(captcha_router)
app.include_router(keys_router)
app.include_router(settings_router)
app.include_router(dashboard_router)
app.include_router(logs_router)
app.include_router(flow_router)
app.include_router(flow_v3_router)
app.include_router(vids_router)
app.include_router(flow_v3_tasks_router)


@app.get("/api/health")
async def health():
    uptime_s = int(time.time() - _start_time)
    hours, remainder = divmod(uptime_s, 3600)
    minutes, secs = divmod(remainder, 60)
    return {
        "status": "ok",
        "version": APP_VERSION,
        "uptime": f"{hours}h{minutes}m{secs}s",
        "uptime_seconds": uptime_s,
    }


# Serve frontend static files at /ui/
# Check both Docker layout (/app/frontend) and local dev layout (../../frontend)
_app_dir = Path(__file__).resolve().parent.parent
frontend_dir = _app_dir / "frontend"
if not frontend_dir.exists():
    frontend_dir = _app_dir.parent / "frontend"
if frontend_dir.exists():
    app.mount("/ui", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")
