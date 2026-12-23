"""Application configuration."""
from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Admin
    admin_token: str = "flowcaptcha-admin-2024"

    # Paths
    base_dir: Path = Path(__file__).resolve().parent.parent
    db_path: str = "data/flowcaptcha.db"
    chrome_profile_dir: str = "chrome-profile"

    # Profile strategy: "single" | "rotation" | "ephemeral"
    # "single": dung dung FC_CHROME_PROFILE_DIR. "rotation" tao chrome-profile-0..N ngay canh no ->
    # cac instance chung thu muc data (app desktop) dung chung profile va tranh nhau Chrome.
    profile_strategy: str = "single"
    rotation_profile_count: int = 3

    # Captcha defaults
    max_concurrent: int = 32
    max_tab_pool: int = 8
    default_cooldown: int = 0
    default_cooldown_fail: int = 120
    default_wait_delay: int = 10
    headless: bool = False

    # Shared mint service (app/mint_service). Set -> V2/V3 mint through it and
    # this instance needs no browser. Empty -> local PristineMinter as before.
    mint_service_url: str = ""
    mint_service_key: str = ""

    # Proxy cho Chrome/Edge cua instance, ap dung luc bat trinh duyet (app/captcha/proxy.py).
    # proxy co gia tri -> dung proxy tinh; khong thi proxy_api_url -> lay tu API xoay.
    # Ca hai trong -> khong proxy. Chi ho tro proxy whitelist IP (khong user:pass).
    proxy: str = ""
    proxy_api_url: str = ""
    proxy_type: str = "http"  # http | socks5
    # Cong relay cuc bo Chrome tro vao. 0 -> base_cdp_port + 10000 (co dinh, de Chrome
    # con song sau khi instance restart van noi lai dung relay).
    proxy_local_port: int = 0
    # Goi Google API: thu IP that truoc, loi (UNUSUAL_ACTIVITY / khong ket noi) -> goi lai
    # qua proxy. Cuu thanh cong thi di thang qua proxy trong N giay tiep theo, khoi ton
    # them 1 lan goi hong + 1 token moi lan. 0 = luc nao cung thu IP that truoc.
    proxy_sticky_s: int = 600
    # Co proxy thi goi Google QUA PROXY NGAY TU LAN DAU (cung IP voi Chrome da mint token).
    # Do 2026-11-28: token mint qua proxy + goi API bang IP that -> 403 UNUSUAL_ACTIVITY hang loat
    # (26/26 tren inst 11 truoc khi duoc cuu). False = kieu cu: IP that truoc, loi moi qua proxy.
    proxy_api_first: bool = True
    # Ngat mach theo tai khoan (app/captcha/account_guard.py): project bi N lan 403 UNUSUAL_ACTIVITY /
    # 429 TOO_MUCH_TRAFFIC trong cua so -> chan tai FlowCore (429 ACCOUNT_COOLDOWN). 0 = tat.
    account_cooldown_s: int = 1800
    account_guard_fails: int = 3
    account_guard_window_s: int = 300
    # Nho mediaId cua anh da upload (cung token + project + noi dung anh) de khong upload lai. 0 = tat.
    upload_cache_ttl_s: int = 21600
    # Kiem tra suc khoe proxy (app/captcha/proxy.py): moi N giay tai thu mot URL qua proxy; loi lien
    # tiep `proxy_health_fails` lan (hoac cham hon `proxy_health_slow_s`) -> proxy API xoay tu doi IP. 0 = tat.
    proxy_health_interval_s: int = 60
    proxy_health_fails: int = 3
    proxy_health_slow_s: float = 15.0
    # Test gia thuyet chan theo IP: 429 TOO_MUCH_TRAFFIC cung goi lai qua proxy (mac dinh
    # chi 403 UNUSUAL_ACTIVITY). Bat bang FC_PROXY_ON_TRAFFIC=1 khi can doi chung.
    proxy_on_traffic: bool = False

    @property
    def proxy_relay_port(self) -> int:
        return self.proxy_local_port or self.base_cdp_port + 10000

    # Pool token mint san bang Chrome cua instance (app/captcha/local_pool.py).
    # 0 = tat: moi request doi mint. Bo qua khi dung mint service (mint_service_url).
    mint_pool_size: int = 0
    mint_pool_ttl_s: int = 90        # token reCAPTCHA song ~120s
    mint_pool_idle_s: int = 600      # action khong ai dung N giay -> ngung nap
    mint_pool_actions: str = "IMAGE_GENERATION,VIDEO_GENERATION"

    # Nhieu key cho 1 request tao anh/video (api/flow.py _flow_request_keys): bi 429
    # TOO_MUCH_TRAFFIC thi doi N giay roi goi lai bang key ke tiep, het key moi bao loi.
    # 0/1 = tat (fail fast nhu cu). premint=True: mint truoc toi da 2 key chay nen ngay khi
    # gui lan dau, dung key nao mint bu key do (thanh cong thi huy); False: chi mint key ke
    # tiep trong luc doi.
    key_retry_count: int = 0
    key_retry_delay_s: float = 5
    key_retry_premint: bool = True

    # Clear browsing data interval (minutes, 0 = disabled)
    clear_data_interval: int = 5

    # Auto close tabs after token extraction (true = close tab after each extraction)
    auto_close_tabs: bool = False

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    # Ghi log ra file xoay vong (app/logsetup.py). Rong = chi stdout.
    log_file: str = ""

    # Base CDP port for Chrome DevTools Protocol (each rotation profile uses base + i)
    base_cdp_port: int = 19284

    class Config:
        env_file = ".env"
        env_prefix = "FC_"

    @property
    def database_url(self) -> str:
        db = self.base_dir / self.db_path
        db.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite+aiosqlite:///{db}"

    @property
    def chrome_profile_path(self) -> Path:
        p = self.base_dir / self.chrome_profile_dir
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
