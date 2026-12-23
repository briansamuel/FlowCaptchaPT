"""Open a mint-service profile in a normal (headed) window to sign in to Flow.

Stop the mint service first (a profile can only be open once), then:
    venv\\Scripts\\python.exe -m app.mint_service.login 1
Sign in to Google Flow, open (or create) one project, then close the window.
"""
import subprocess
import sys

from ..captcha.proxy import configure_proxy
from .browser import browser_args, find_browser
from .config import mint_settings as cfg


def main() -> None:
    dirs = cfg.profile_dirs
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    if not 1 <= n <= len(dirs):
        sys.exit(f"slot must be 1..{len(dirs)} (FM_PROFILES={cfg.profiles})")
    path = find_browser(cfg.browser_path)
    if not path:
        sys.exit("Google Chrome not found — set FM_BROWSER_PATH")
    profile = dirs[n - 1]
    profile.mkdir(parents=True, exist_ok=True)
    # Dang nhap qua cung proxy voi luc mint, de phien khong doi IP bat thuong.
    # Relay chay trong process nay cho toi khi dong cua so (subprocess.run chan o duoi).
    proxy = configure_proxy(cfg.proxy, cfg.proxy_api_url, cfg.proxy_type, cfg.proxy_relay_port)
    if proxy:
        try:
            proxy.ensure_started()
        except Exception as e:
            sys.exit(f"Khong lay duoc proxy: {e}")
    args = [a for a in browser_args(profile, cfg.base_cdp_port + n - 1, headless=False, proxy=proxy)
            if a != "about:blank"] + ["https://flow.google.com/"]
    print(f"Profile: {profile}\nProxy: {proxy.describe() if proxy else 'none'}\n"
          "Dang nhap Google Flow, mo 1 project, roi dong cua so.")
    subprocess.run([path] + args)


if __name__ == "__main__":
    main()
