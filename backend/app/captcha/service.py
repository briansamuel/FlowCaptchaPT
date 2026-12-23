"""
Captcha Service - Real Chrome + Raw CDP token extraction.
Tab pool: multiple warm tabs for parallel token minting.
Pure async — no per-request threads. Only ensure_chrome() runs in executor.
"""
from __future__ import annotations
import sys
import os
import asyncio
import json
import logging
import subprocess
import time as _time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

from ..config import settings as _settings

MAX_TAB_POOL = _settings.max_tab_pool

# Only for blocking ensure_chrome() — 2 workers is enough
_executor = ThreadPoolExecutor(max_workers=2)

SITE_KEY = "6LdsFiUsAAAAAIjVDZcuLhaHiDn5nnHVXVRQGeMV"
TARGET_URL = "https://labs.google/fx"
RECAPTCHA_SCRIPT_URL = f"https://www.google.com/recaptcha/enterprise.js?render={SITE_KEY}"


class ProfileInUseError(RuntimeError):
    """Chrome thoat code 0 ngay khi launch: profile dang bi chrome.exe khac giu
    (Chrome chuyen lenh sang process do roi thoat, cong CDP moi khong bao gio mo)."""


def _norm_path(p: str) -> str:
    return os.path.normcase(os.path.abspath(p.strip().strip('"').rstrip("\\/")))


def _profile_owner_pids(procs, profile_dir: str, include_children: bool = False) -> list:
    """PID cac process trinh duyet chinh (khong co --type=) dang dung --user-data-dir=profile_dir.

    include_children: lay ca process con (renderer, gpu...) - chung song them vai giay sau khi
    main bi kill va van giu file khoa profile.
    procs: [(pid, command_line)] - command_line co the None (process elevated, khong doc duoc).
    """
    import re
    want = _norm_path(profile_dir)
    pids = []
    for pid, cmd in procs:
        if not cmd or (not include_children and "--type=" in cmd):
            continue
        m = re.search(r'--user-data-dir=(?:"([^"]+)"|(\S+))', cmd)
        if m and _norm_path(m.group(1) or m.group(2)) == want:
            pids.append(pid)
    return pids


def _list_processes(exe_name: str) -> list:
    """[(pid, command_line)] cua moi process ten exe_name."""
    if sys.platform == "win32":
        ps = (f"Get-CimInstance Win32_Process -Filter \"Name='{exe_name}'\" | "
              "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress")
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                             capture_output=True, text=True, timeout=20,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
        if not out:
            return []
        rows = json.loads(out)
        if isinstance(rows, dict):
            rows = [rows]
        return [(r["ProcessId"], r.get("CommandLine")) for r in rows]
    out = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True, timeout=10).stdout
    procs = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if exe_name in cmd:
            procs.append((int(pid), cmd))
    return procs


@dataclass
class CaptchaResult:
    token: Optional[str] = None
    error: Optional[str] = None
    action: Optional[str] = None


class CaptchaService:
    """Non-headless Chrome + raw CDP. Tab pool for parallel minting."""

    def __init__(self, profile_dir: str, headless: bool = False):
        self.profile_dir = profile_dir
        self.headless = headless
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._cooldown_until: float = 0
        self.cooldown: int = 10
        self.cooldown_fail: int = 120
        self.wait_delay: int = 15
        self._chrome_proc: Optional[subprocess.Popen] = None
        self._cdp_port: Optional[int] = None
        self._cdp_port_override: Optional[int] = None  # For multi-profile port assignment
        self.proxy = None  # ProxyManager cua process neu co cau hinh proxy (app/captcha/proxy.py)
        self._proxy_check_key: str = ""            # cache cua proxy_mismatch()
        self._proxy_check_result: Optional[str] = None
        # Tab pool: slot_index -> tab_id
        self._warm_tabs: dict = {}
        self._tab_queue: Optional[asyncio.Queue] = None
        self._pool_size: int = MAX_TAB_POOL
        # Lock to prevent multiple Chrome launches
        self._chrome_lock = __import__('threading').Lock()

    def set_concurrency(self, max_concurrent: int):
        self._pool_size = min(max_concurrent, MAX_TAB_POOL)
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._warm_tabs = {}
        self._tab_queue = asyncio.Queue()
        for i in range(self._pool_size):
            self._tab_queue.put_nowait(i)
        logger.info(f"Tab pool: {self._pool_size} slots, max_concurrent={max_concurrent}")

    @staticmethod
    def _find_system_chrome() -> Optional[str]:
        override = os.environ.get("FC_BROWSER_PATH", "").strip()
        if override and os.path.isfile(override):
            return override
        candidates = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/microsoft-edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ]
        for path in candidates:
            if os.path.isfile(path):
                return path
        return None

    def _cleanup_locks(self):
        profile = Path(self.profile_dir)
        for fname in ["SingletonLock", "SingletonSocket", "SingletonCookie"]:
            f = profile / fname
            try:
                f.unlink(missing_ok=True)
            except OSError:
                try:
                    os.remove(str(f))
                except OSError:
                    pass

    def _is_chrome_alive(self) -> bool:
        port = self._cdp_port or self._cdp_port_override or 19284
        import socket
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(1)
            s.connect(("127.0.0.1", port))
            s.close()
            self._cdp_port = port
            return True
        except Exception:
            return False

    def proxy_mismatch(self) -> Optional[str]:
        """Chrome dang giu profile nay co --proxy-server khac cau hinh proxy cua instance?

        Chrome mo tu ngoai (nut Chrome cua app desktop, mo tay, hoac con song tu luc chua
        bat / doi proxy) ma backend gan vao se mint token bang IP sai. Tra mo ta neu lech,
        None neu khop hoac khong kiem tra duoc. Cache theo noi dung DevToolsActivePort (doi
        moi lan Chrome khoi dong) nen moi phien Chrome chi liet ke process mot lan.
        """
        import re
        from .proxy import configure_proxy
        mgr = configure_proxy(_settings.proxy, _settings.proxy_api_url,
                              _settings.proxy_type, _settings.proxy_relay_port)
        expected = set()
        if mgr:
            expected.add(mgr.chrome_server)                  # relay cua backend
            cur = mgr.current
            if cur and cur.source == "static" and not cur.auth:
                expected.add(cur.server)                     # app desktop mo Chrome thang toi proxy tinh
                # (proxy co user:pass: Chrome bat buoc qua relay — noi thang se hoi mat khau)
        try:
            session = (Path(self.profile_dir) / "DevToolsActivePort").read_text(encoding="utf-8").strip()
        except OSError:
            session = ""
        key = f"{session}|{','.join(sorted(expected))}"
        if session and key == self._proxy_check_key:
            return self._proxy_check_result

        exe = os.path.basename(self._find_system_chrome() or "chrome.exe")
        try:
            procs = _list_processes(exe)
        except Exception as e:
            logger.warning(f"Khong kiem tra duoc proxy cua Chrome ({exe}): {e!r}")
            return None
        mains = _profile_owner_pids(procs, self.profile_dir)
        if not mains:
            return None                                      # khong thay Chrome cua profile -> khong ket luan
        cmd = dict(procs).get(mains[0]) or ""
        m = re.search(r'--proxy-server=(?:"([^"]+)"|(\S+))', cmd)
        actual = (m.group(1) or m.group(2)) if m else None
        if not expected:
            why = None if actual is None else (
                f"Chrome (pid={mains[0]}) dang dung --proxy-server={actual} nhung instance khong cau hinh proxy")
        elif actual in expected:
            why = None
        else:
            why = (f"Chrome (pid={mains[0]}) dang chay "
                   f"{'KHONG co proxy' if actual is None else f'voi --proxy-server={actual}'}"
                   f", instance can {mgr.chrome_server}")
        self._proxy_check_key, self._proxy_check_result = key, why
        return why

    def restart_chrome(self) -> int:
        """Kill Chrome cua service roi bat lai. Returns CDP port. Thread-safe.

        ensure_chrome() chi kiem tra cong CDP con nghe -> Chrome treo renderer
        (van nghe CDP nhung tab khong chay JS) bi coi la "song" va khong bao gio
        duoc bat lai.
        """
        with self._chrome_lock:
            self._kill_stale_chrome()
            # Kill launcher xong cong CDP co the con nghe them mot nhip (main Chrome khac PID launcher,
            # process con chua thoat) -> ensure_chrome coi la song va khong bat lai. Kill het process
            # cua profile va doi chung thoat han.
            self._kill_profile_owners()
            self._warm_tabs = {}
        return self.ensure_chrome()

    def ensure_chrome(self) -> int:
        """Launch Chrome if not running. Returns CDP port. Thread-safe."""
        with self._chrome_lock:
            # Relay proxy phai chay ca khi Chrome con song tu lan truoc (no tro vao relay).
            # Loi thi dung lai, khong bat Chrome bang IP that.
            from .proxy import configure_proxy, proxy_args
            self.proxy = configure_proxy(_settings.proxy, _settings.proxy_api_url,
                                         _settings.proxy_type, _settings.proxy_relay_port)
            if self.proxy:
                try:
                    self.proxy.ensure_started()
                except Exception as e:
                    raise RuntimeError(f"Khong lay duoc proxy, khong bat Chrome: {e}") from e

            if self._is_chrome_alive():
                why = self.proxy_mismatch()
                if not why:
                    return self._cdp_port
                logger.warning(f"{why} -> kill va bat lai Chrome voi proxy dung")

            chrome_path = self._find_system_chrome()
            if not chrome_path:
                raise RuntimeError("Chrome not found. Install Google Chrome.")

            cdp_port = self._cdp_port_override or 19284
            for attempt in (1, 2):
                self._kill_stale_chrome()
                # Kill theo cong bo sot Chrome giu profile ma khong nghe cong CDP
                # (Chrome cu dang tat do, cua so mo tay de dang nhap...).
                self._kill_profile_owners(chrome_path)
                _time.sleep(2)
                self._cleanup_locks()
                self._warm_tabs = {}

                port_file = Path(self.profile_dir) / "DevToolsActivePort"
                if port_file.exists():
                    try:
                        port_file.unlink()
                    except Exception:
                        pass

                try:
                    return self._launch_chrome(chrome_path, cdp_port)
                except ProfileInUseError as e:
                    if attempt == 2:
                        raise
                    logger.warning(f"{e} - kill process giu profile roi launch lai")

    def _kill_profile_owners(self, chrome_path: str = ""):
        """Kill Chrome cua backend dang giu self.profile_dir (ke ca khi khong con nghe cong CDP)
        cung process con / process con mo coi cua no.

        Cua so Chrome nguoi dung mo tay tren profile nay (khong co --remote-debugging-port cua
        instance, vd. cua so dang nhap) thi KHONG kill - bao ProfileInUseError de nguoi dung dong no.
        """
        exe = os.path.basename(chrome_path or self._find_system_chrome() or "chrome.exe")
        own_flag = f"--remote-debugging-port={self._cdp_port_override or self._cdp_port or 19284}"

        def owners():
            return _profile_owner_pids(_list_processes(exe), self.profile_dir, include_children=True)

        try:
            procs = _list_processes(exe)
        except Exception as e:
            logger.warning(f"Khong liet ke duoc process {exe}: {e!r}")
            return
        cmds = dict(procs)
        mains = _profile_owner_pids(procs, self.profile_dir)
        foreign = [p for p in mains if own_flag not in (cmds.get(p) or "")]
        if foreign:
            raise ProfileInUseError(
                f"Profile {self.profile_dir} dang mo trong cua so Chrome khac (pid={foreign}, khong co "
                f"{own_flag}) - vd. cua so dang nhap. Khong kill; dong cua so do de backend bat Chrome")
        pids = _profile_owner_pids(procs, self.profile_dir, include_children=True)
        if not pids:
            return
        for pid in pids:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=10)
            else:
                subprocess.run(["kill", "-9", str(pid)], capture_output=True, timeout=5)
        logger.info(f"Killed {len(pids)} process {exe} dang giu profile {self.profile_dir} (pids={pids})")
        # Doi chung thoat han, neu khong Chrome moi gap file khoa -> thoat code 0/21
        deadline = _time.time() + 10
        while _time.time() < deadline:
            _time.sleep(0.5)
            try:
                if not owners():
                    return
            except Exception:
                return
        logger.warning(f"Van con process giu profile {self.profile_dir} sau 10s")

    def _launch_chrome(self, chrome_path: str, cdp_port: int) -> int:
        """Popen Chrome va doi cong CDP. Goi trong _chrome_lock."""
        from .proxy import proxy_args
        args = [
            chrome_path,
            *proxy_args(self.proxy),
            f"--user-data-dir={self.profile_dir}",
            f"--remote-debugging-port={cdp_port}",
            "--no-first-run",
            "--no-default-browser-check",
            "--password-store=basic",
            "--disable-sync",
            "--disable-translate",
            "--disable-default-apps",
            "--disable-crash-reporter",
            "--disable-breakpad",
            "--disable-background-networking",
            "--disable-client-side-phishing-detection",
            "--disable-focus-stealing-fix",
            "--no-focus-on-navigate",
            "--window-size=1280,900",
            "--edge-skip-first-run-oobe",
            # Ten cua so co dinh -> nhin taskbar biet ngay cua so nao la profile / instance nao
            f"--window-name={Path(self.profile_dir).name} | :{_settings.port} | CDP {cdp_port}",
            "about:blank",
        ]

        if sys.platform != "win32":
            args += ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]

        if self.headless:
            args.append("--headless=new")

        logger.info(f"Launching Chrome: headless={self.headless} port={cdp_port} path={chrome_path} "
                    f"proxy={self.proxy.describe() if self.proxy else 'none'}")
        logger.debug(f"Chrome args: {' '.join(args[1:])}")

        log_path = Path(self.profile_dir).parent / "chrome-stderr.log"
        chrome_log = open(log_path, "w", encoding="utf-8", errors="replace")

        popen_kw = {
            "stdout": subprocess.DEVNULL,
            "stderr": chrome_log,
        }
        if sys.platform == "win32":
            popen_kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

        self._chrome_proc = subprocess.Popen(args, **popen_kw)
        self._chrome_log_fp = chrome_log

        import socket
        launcher_pid = self._chrome_proc.pid
        handed_off = False
        deadline = _time.time() + 15
        while _time.time() < deadline:
            if self._chrome_proc is not None and self._chrome_proc.poll() is not None:
                exit_code = self._chrome_proc.returncode
                self._chrome_proc = None
                if exit_code == 0:
                    # Backend chay admin -> Chrome tu relaunch khong-elevated (--do-not-de-elevate)
                    # roi launcher thoat 0; Chrome moi van mo cong CDP -> tiep tuc doi cong.
                    handed_off = True
                    logger.info(f"Chrome launcher (pid={launcher_pid}) thoat code 0 "
                                f"(de-elevate/chuyen giao) - doi cong CDP {cdp_port}")
                else:
                    try:
                        chrome_log.close()
                        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                            stderr_tail = f.read()[-3000:]
                    except Exception:
                        stderr_tail = ""
                    logger.error(f"Chrome exited with code {exit_code}")
                    if stderr_tail.strip():
                        logger.error(f"Chrome stderr: {stderr_tail}")
                    raise RuntimeError(f"Chrome crashed (exit code {exit_code})")
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(1)
                s.connect(("127.0.0.1", cdp_port))
                s.close()
                self._cdp_port = cdp_port
                logger.info(f"Chrome started on port {cdp_port} (launcher pid={launcher_pid})")
                return cdp_port
            except Exception:
                pass
            _time.sleep(0.5)

        if handed_off:
            try:
                owners = _profile_owner_pids(_list_processes(os.path.basename(chrome_path)), self.profile_dir)
            except Exception:
                owners = "?"
            raise ProfileInUseError(
                f"Chrome launcher thoat code 0 nhung cong CDP {cdp_port} khong mo sau 15s: profile "
                f"{self.profile_dir} co the dang bi process khac giu (pid={owners})")
        self._chrome_proc.kill()
        self._chrome_proc = None
        raise RuntimeError(f"Chrome failed to start (port {cdp_port} timeout)")

    def _kill_stale_chrome(self):
        """Kill Chrome process owned by this service (by PID if available, else by port)."""
        import subprocess as sp
        # If we have a known process, kill it directly
        if self._chrome_proc and self._chrome_proc.poll() is None:
            try:
                self._chrome_proc.kill()
                self._chrome_proc.wait(timeout=5)
                logger.info(f"Killed own Chrome process (pid={self._chrome_proc.pid})")
            except Exception:
                pass
            self._chrome_proc = None
            _time.sleep(1)
            return

        # Fallback: kill by port (only if no other instances running)
        port = self._cdp_port_override or self._cdp_port or 19284
        try:
            if sys.platform == "win32":
                # Find PID listening on our specific port
                result = sp.run(
                    ["netstat", "-ano"],
                    capture_output=True, text=True, timeout=10,
                )
                for line in result.stdout.splitlines():
                    if f":{port}" in line and "LISTENING" in line:
                        parts = line.split()
                        pid = parts[-1]
                        sp.run(["taskkill", "/PID", pid, "/F"], capture_output=True, timeout=5)
                        logger.info(f"Killed Chrome on port {port} (pid={pid})")
                        _time.sleep(1)
                        break
            else:
                # Linux: kill process using our port
                result = sp.run(
                    ["fuser", f"{port}/tcp"],
                    capture_output=True, text=True, timeout=5,
                )
                if result.stdout.strip():
                    pids = result.stdout.strip().split()
                    for pid in pids:
                        sp.run(["kill", "-9", pid], capture_output=True, timeout=5)
                    logger.info(f"Killed Chrome on port {port} (pids={pids})")
                    _time.sleep(1)
        except Exception:
            # Last resort for first launch: kill all chrome
            try:
                if sys.platform == "win32":
                    sp.run(["taskkill", "/IM", "chrome.exe", "/F"], capture_output=True, timeout=10)
                    sp.run(["taskkill", "/IM", "msedge.exe", "/F"], capture_output=True, timeout=10)
                else:
                    sp.run(["pkill", "-9", "-f", "chrome|msedge"], capture_output=True, timeout=5)
                _time.sleep(2)
            except Exception:
                pass

    async def _setup_warm_tab(self, cdp, slot: int = 0):
        """Create a new tab on labs.google/fx and wait for reCAPTCHA to load naturally."""
        old_tab = self._warm_tabs.get(slot)
        if old_tab:
            try:
                await cdp.close_tab(old_tab)
                logger.debug(f"Closed zombie tab in slot {slot}: {old_tab[:12]}")
            except Exception:
                pass

        target_id = await cdp.create_tab(TARGET_URL, background=True)
        page = await cdp.attach_to_target(target_id)
        self._warm_tabs[slot] = target_id

        # Wait for page load — handle context destruction during SPA navigation
        for _ in range(40):
            try:
                state = await page.evaluate("document.readyState")
                if state in ("complete", "interactive"):
                    break
            except Exception:
                # Context destroyed (page navigating) — re-attach and retry
                await asyncio.sleep(1)
                try:
                    page = await cdp.attach_to_target(target_id)
                except Exception:
                    pass
            await asyncio.sleep(0.5)

        # Let page fully settle (SPA hydration, Next.js client-side routing)
        await asyncio.sleep(2)

        # Single evaluate: check if reCAPTCHA loaded, inject if not, then wait
        bootstrap_js = f"""
            (async () => {{
                // Check if already loaded by the page
                if (typeof grecaptcha !== 'undefined' && grecaptcha.enterprise
                    && typeof grecaptcha.enterprise.execute === 'function') {{
                    return 'ready';
                }}
                // Inject script if not present
                const existing = document.querySelector('script[src*="recaptcha/enterprise"]');
                if (!existing) {{
                    const s = document.createElement('script');
                    s.src = '{RECAPTCHA_SCRIPT_URL}';
                    document.head.appendChild(s);
                }}
                // Wait for it to become ready
                for (let i = 0; i < 40; i++) {{
                    if (typeof grecaptcha !== 'undefined' && grecaptcha.enterprise
                        && typeof grecaptcha.enterprise.execute === 'function') {{
                        return 'ready';
                    }}
                    await new Promise(r => setTimeout(r, 500));
                }}
                return 'timeout';
            }})()
        """
        # Retry bootstrap if context gets destroyed (SPA re-render)
        for bootstrap_attempt in range(3):
            try:
                result = await page.evaluate(bootstrap_js, timeout=25)
                if result == 'ready':
                    break
                if result == 'timeout':
                    raise RuntimeError("grecaptcha not ready after 20s")
            except RuntimeError:
                raise
            except Exception as e:
                if bootstrap_attempt < 2:
                    logger.debug(f"Bootstrap attempt {bootstrap_attempt+1} failed: {e}, retrying...")
                    await asyncio.sleep(2)
                    try:
                        page = await cdp.attach_to_target(target_id)
                    except Exception:
                        pass
                else:
                    raise RuntimeError(f"Bootstrap failed after 3 attempts: {e}")

        logger.debug(f"Tab slot {slot} ready (tab={target_id[:12]})")
        return page

    async def _extract_via_cdp(self, action: str, wait_delay: int = 0, slot: int = 0) -> CaptchaResult:
        """Runs on main event loop. Each slot is independent.
        
        Optimized for reCAPTCHA score:
        - Uses CDP Input domain for trusted events (isTrusted=true)
        - Minimizes Runtime.evaluate calls (only 1 for token mint)
        - Longer observation window for reCAPTCHA to collect signals
        """
        from .cdp_client import RawCDPClient

        result = CaptchaResult(action=action)
        cdp = None

        try:
            loop = asyncio.get_running_loop()
            port = await loop.run_in_executor(_executor, self.ensure_chrome)

            cdp = RawCDPClient(port)
            await cdp.connect()

            # Try to reuse warm tab
            page = None
            tab_reused = False
            tab_id = self._warm_tabs.get(slot)
            if tab_id:
                try:
                    page = await cdp.attach_to_target(tab_id)
                    # Single evaluate to check both URL and grecaptcha readiness
                    check = await page.evaluate(
                        "(() => {"
                        "  const url = window.location.href;"
                        "  const ready = typeof grecaptcha !== 'undefined' && grecaptcha.enterprise"
                        "    && typeof grecaptcha.enterprise.execute === 'function';"
                        "  return JSON.stringify({url, ready});"
                        "})()"
                    )
                    check_data = json.loads(check) if isinstance(check, str) else {}
                    if check_data.get("ready") and "labs.google" in str(check_data.get("url", "")):
                        logger.debug(f"Reusing warm tab slot {slot}")
                        tab_reused = True
                    else:
                        page = None
                except Exception:
                    # Dong tab hong truoc khi quen no — truoc day chi gan None nen
                    # moi lan tab treo lai ro mot tab labs.google/fx.
                    try:
                        await cdp.close_tab(tab_id)
                    except Exception:
                        pass
                    page = None
                    self._warm_tabs[slot] = None

            if page is None:
                page = await self._setup_warm_tab(cdp, slot)

            # Simple wait before mint
            effective_delay = min(wait_delay, 5) if tab_reused else min(wait_delay, 10)
            if effective_delay > 0:
                logger.info(f"Slot {slot}: waiting {effective_delay}s before mint (reused={tab_reused})")
                await asyncio.sleep(effective_delay)

            logger.info(f"Slot {slot}: minting {action} token...")

            # --- Token mint: single evaluate call with JS-level timeout ---
            token_script = f"""
                (async () => {{
                    let ready = typeof grecaptcha !== 'undefined' && grecaptcha.enterprise
                        && typeof grecaptcha.enterprise.execute === 'function';
                    if (!ready) {{
                        const existing = document.querySelector('script[src*="recaptcha/enterprise"]');
                        if (!existing) {{
                            const s = document.createElement('script');
                            s.src = '{RECAPTCHA_SCRIPT_URL}';
                            document.head.appendChild(s);
                        }}
                        for (let i = 0; i < 20; i++) {{
                            await new Promise(r => setTimeout(r, 250));
                            if (typeof grecaptcha !== 'undefined' && grecaptcha.enterprise
                                && typeof grecaptcha.enterprise.execute === 'function') {{
                                ready = true;
                                break;
                            }}
                        }}
                    }}
                    if (!ready) {{
                        return JSON.stringify({{ success: false, error: 'grecaptcha not available' }});
                    }}
                    try {{
                        const token = await Promise.race([
                            grecaptcha.enterprise.execute(
                                '{SITE_KEY}', {{ action: '{action}' }}
                            ),
                            new Promise((_, reject) =>
                                setTimeout(() => reject(new Error('grecaptcha.execute timeout 20s')), 20000)
                            )
                        ]);
                        if (!token) return JSON.stringify({{ success: false, error: 'empty token' }});
                        return JSON.stringify({{ success: true, token: token }});
                    }} catch (e) {{
                        return JSON.stringify({{ success: false, error: e.message }});
                    }}
                }})()
            """

            # Retry up to 3 times
            max_attempts = 3
            for attempt in range(max_attempts):
                try:
                    t0 = _time.time()
                    raw = await page.evaluate(token_script, timeout=30)
                    logger.info(f"Slot {slot} attempt {attempt+1}: evaluate done in {_time.time()-t0:.1f}s")
                except Exception as eval_err:
                    logger.warning(f"Slot {slot} attempt {attempt+1}: evaluate STUCK/failed after {_time.time()-t0:.1f}s: {eval_err}")
                    if attempt < max_attempts - 1:
                        logger.warning(f"Slot {slot} attempt {attempt+1}: recreating tab...")
                        # Close failed tab before creating new one
                        old_tab = self._warm_tabs.get(slot)
                        if old_tab and cdp:
                            try:
                                await cdp.close_tab(old_tab)
                            except Exception:
                                pass
                        self._warm_tabs[slot] = None
                        page = await self._setup_warm_tab(cdp, slot)
                        continue
                    result.error = str(eval_err)
                    self._warm_tabs[slot] = None
                    return result

                token_result = json.loads(raw) if isinstance(raw, str) else raw

                if token_result.get("success") and token_result.get("token"):
                    result.token = token_result["token"]
                    logger.info(f"Got {action} token (slot {slot}, attempt {attempt+1})")

                    # Always close tab after successful extraction
                    close_tab_id = self._warm_tabs.get(slot)
                    if close_tab_id and cdp:
                        try:
                            await cdp.close_tab(close_tab_id)
                        except Exception:
                            pass
                    self._warm_tabs[slot] = None
                    return result

                error = token_result.get("error", "empty token")
                if attempt < max_attempts - 1:
                    logger.warning(f"Slot {slot} attempt {attempt+1}: {error} — recreating tab")
                    # Close failed tab before creating new one
                    old_tab = self._warm_tabs.get(slot)
                    if old_tab and cdp:
                        try:
                            await cdp.close_tab(old_tab)
                        except Exception:
                            pass
                    self._warm_tabs[slot] = None
                    page = await self._setup_warm_tab(cdp, slot)
                    continue

                result.error = error
                logger.error(f"Token failed slot {slot} after {max_attempts} attempts: {error}")
                self._warm_tabs[slot] = None

            return result

        except Exception as e:
            logger.error(f"CDP extraction failed slot {slot}: {e}")
            result.error = str(e)
            # Close any leftover tab on error
            tab_to_close = self._warm_tabs.get(slot)
            if tab_to_close and cdp:
                try:
                    await cdp.close_tab(tab_to_close)
                except Exception:
                    pass
            self._warm_tabs[slot] = None
            return result
        finally:
            if cdp:
                try:
                    await cdp.close()
                except Exception:
                    pass

    async def get_token(self, action: str) -> CaptchaResult:
        now = _time.time()
        if now < self._cooldown_until:
            wait = self._cooldown_until - now
            return CaptchaResult(action=action, error=f"Cooldown active, retry in {int(wait)}s")

        queue = self._tab_queue
        if not queue:
            queue = asyncio.Queue()
            queue.put_nowait(0)
            self._tab_queue = queue

        try:
            slot = await asyncio.wait_for(queue.get(), timeout=90)
        except asyncio.TimeoutError:
            return CaptchaResult(action=action, error="Timeout: all tab slots busy")

        try:
            now = _time.time()
            if now < self._cooldown_until:
                wait = self._cooldown_until - now
                return CaptchaResult(action=action, error=f"Cooldown active, retry in {int(wait)}s")

            result = await self._extract_via_cdp(action, self.wait_delay, slot)
            if result.token:
                self._cooldown_until = _time.time() + self.cooldown
            else:
                self._cooldown_until = _time.time() + self.cooldown_fail
            return result
        finally:
            queue.put_nowait(slot)

    async def open_for_login(self) -> str:
        old_headless = self.headless
        self.headless = False
        try:
            loop = asyncio.get_running_loop()
            port = await loop.run_in_executor(_executor, self.ensure_chrome)
            return f"Chrome running on CDP port {port}. Login to Google."
        finally:
            self.headless = old_headless

    def kill_chrome(self):
        if self._chrome_proc:
            try:
                self._chrome_proc.terminate()
                self._chrome_proc.wait(timeout=5)
            except Exception:
                try:
                    self._chrome_proc.kill()
                except Exception:
                    pass
            self._chrome_proc = None
            self._cdp_port = None
            self._warm_tabs = {}
            logger.info("Chrome killed")

    async def close(self):
        self.kill_chrome()
        _executor.shutdown(wait=False)


_instance: Optional[CaptchaService] = None


def get_captcha_service() -> "ProfileManager":
    """Get the ProfileManager (replaces direct CaptchaService access).
    Returns ProfileManager which has the same get_token()/open_for_login() interface.
    """
    from .profile_manager import get_profile_manager
    return get_profile_manager()


def get_raw_captcha_service() -> CaptchaService:
    """Get a raw single CaptchaService (for backward compat / cookie import)."""
    global _instance
    if _instance is None:
        from ..config import settings
        _instance = CaptchaService(
            profile_dir=str(settings.chrome_profile_path),
            headless=settings.headless,
        )
        _instance.set_concurrency(settings.max_concurrent)
        _instance.cooldown = settings.default_cooldown
        _instance.cooldown_fail = settings.default_cooldown_fail
        _instance.wait_delay = settings.default_wait_delay
    return _instance
