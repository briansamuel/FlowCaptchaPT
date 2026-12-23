"""Mint service configuration (env prefix FM_)."""
from pathlib import Path

from pydantic_settings import BaseSettings


class MintSettings(BaseSettings):
    base_dir: Path = Path(__file__).resolve().parent.parent.parent

    # Bind localhost only: the 10 API instances run on the same machine.
    host: str = "127.0.0.1"
    port: int = 8950
    # Optional shared secret, sent by clients as header X-Mint-Key.
    api_key: str = ""

    # One browser per profile dir (comma separated, relative to backend/).
    # These dirs are NOT touched by the instances' clear_data scheduler — they
    # must stay logged in to Flow (python -m app.mint_service.login <n>).
    # A ":headed" / ":headless" suffix overrides FM_HEADLESS for that profile,
    # e.g. "mint-chrome-01:headed,mint-chrome-02:headless".
    profiles: str = "mint-chrome-01,mint-chrome-02"
    base_cdp_port: int = 19950  # profile i -> base_cdp_port + i
    headless: bool = False
    # Actions whose tokens Flow only accepts from a headed browser (measured:
    # headless tokens pass batchGenerateImages but get UNUSUAL_ACTIVITY on
    # video). Minted only on headed slots when at least one exists.
    headed_actions: str = "VIDEO_GENERATION"
    # Empty -> Google Chrome (standard install paths).
    browser_path: str = ""
    # Optional fixed Flow project page to mint on; empty -> first project found.
    project_url: str = ""
    # Proxy for every mint browser (app/captcha/proxy.py). FM_PROXY set -> static
    # proxy; else FM_PROXY_API_URL -> rotating API (proxyxoay format), rotated
    # before expiry without restarting the browsers. Both empty -> none.
    # All slots share ONE upstream (one key would otherwise rotate each other).
    # IP-whitelist proxies only: Chrome --proxy-server takes no user:pass.
    proxy: str = ""
    proxy_api_url: str = ""
    proxy_type: str = "http"        # http | socks5
    proxy_local_port: int = 0       # relay port; 0 -> base_cdp_port + 10000

    @property
    def proxy_relay_port(self) -> int:
        return self.proxy_local_port or self.base_cdp_port + 10000

    # Token pool
    pool_size: int = 4              # ready tokens kept per action
    token_ttl_s: int = 90           # reCAPTCHA token lives ~120s; hand out fresher
    prefill_actions: str = "IMAGE_GENERATION,VIDEO_GENERATION"
    idle_stop_s: int = 600          # stop refilling an action after N s without requests
    live_mint_timeout_s: int = 60

    # Browsing-data clear (login kept). Flow returns
    # PUBLIC_ERROR_UNUSUAL_ACTIVITY_TOO_MUCH_TRAFFIC after many generations from
    # one browser; clearing cache/site data resets it. Tune at runtime with
    # PUT /settings {"clearIntervalMin": N} or trigger with POST /clear.
    clear_interval_min: float = 10     # 0 = periodic clear off
    clear_min_gap_s: float = 60        # floor between clears (on-demand storms)

    class Config:
        env_file = ".env"
        env_prefix = "FM_"
        extra = "ignore"

    @property
    def profile_specs(self) -> list[tuple[Path, bool]]:
        """[(profile_dir, headless)] honouring the :headed/:headless suffix."""
        out = []
        for raw in self.profiles.split(","):
            raw = raw.strip()
            if not raw:
                continue
            name, _, mode = raw.partition(":")
            headless = {"headed": False, "headless": True}.get(mode.strip().lower(), self.headless)
            out.append((self.base_dir / name.strip(), headless))
        return out

    @property
    def profile_dirs(self) -> list[Path]:
        return [p for p, _ in self.profile_specs]

    @property
    def headed_action_set(self) -> set[str]:
        return {a.strip() for a in self.headed_actions.split(",") if a.strip()}

    @property
    def prefill_action_list(self) -> list[str]:
        return [a.strip() for a in self.prefill_actions.split(",") if a.strip()]


mint_settings = MintSettings()
