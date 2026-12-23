"""One logged-in browser (Chrome/Edge) + its PristineMinter."""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from ..captcha.pristine import NotLoggedInError, PristineMinter
from ..captcha.proxy import ProxyManager, proxy_args

logger = logging.getLogger(__name__)


_CHROME_CANDIDATES = [
    os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
    os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
    os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def find_browser(override: str = "") -> Optional[str]:
    """FM_BROWSER_PATH if set, else Google Chrome.

    Deliberately NOT FC_BROWSER_PATH (the instances' Edge): the mint service
    mints with Chrome.
    """
    if override and os.path.isfile(override):
        return override
    for p in _CHROME_CANDIDATES:
        if os.path.isfile(p):
            return p
    return None


def browser_args(profile_dir: Path, port: int, headless: bool,
                 proxy: Optional[ProxyManager] = None) -> list[str]:
    args = [
        *proxy_args(proxy),
        f"--user-data-dir={profile_dir}",
        f"--remote-debugging-port={port}",
        "--no-first-run",
        "--no-default-browser-check",
        "--password-store=basic",
        "--disable-sync",
        "--disable-translate",
        "--disable-default-apps",
        "--disable-crash-reporter",
        "--disable-breakpad",
        "--edge-skip-first-run-oobe",
        # headed window may sit behind others — keep reCAPTCHA timers running
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows",
        "--window-size=1280,900",
        f"--window-name={profile_dir.name} | mint | CDP {port}",
    ]
    if sys.platform != "win32":
        args += ["--no-sandbox", "--disable-dev-shm-usage"]
    if headless:
        args.append("--headless=new")
    return args + ["about:blank"]


def _port_open(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False


class BrowserSlot:
    """Owns one browser process on a fixed CDP port and mints through it."""

    def __init__(self, index: int, profile_dir: Path, port: int, *,
                 headless: bool, browser_path: str = "", project_url: str = "",
                 proxy: Optional[ProxyManager] = None):
        self.index = index
        self.profile_dir = profile_dir
        self.port = port
        self.headless = headless
        self.browser_path = browser_path
        self.proxy = proxy                       # shared by all slots of the service
        self.minter = PristineMinter(port, project_url or None)
        self._proc: Optional[subprocess.Popen] = None
        self._launch_lock = asyncio.Lock()
        # state for /status
        self.state = "stopped"          # stopped | ready | not_logged_in | error
        self.last_error: Optional[str] = None
        self.minted = 0
        self.failures = 0
        self.last_mint_ms: Optional[int] = None
        self.backoff_until = 0.0

    @property
    def available(self) -> bool:
        return time.time() >= self.backoff_until

    # -- process ------------------------------------------------------------

    def _launch_blocking(self) -> None:
        # Relay first, even for a reused browser (it points at the relay).
        # On failure do not launch on the real IP.
        if self.proxy:
            try:
                self.proxy.ensure_started()
            except Exception as e:
                raise RuntimeError(f"proxy unavailable, browser not launched: {e}") from e
        if _port_open(self.port):
            # Our own browser survived a service restart — just reuse it.
            logger.info("[mint] slot %d: reusing browser already on port %d", self.index, self.port)
            return
        path = find_browser(self.browser_path)
        if not path:
            raise RuntimeError("Google Chrome not found — set FM_BROWSER_PATH")
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        for f in ("SingletonLock", "SingletonSocket", "SingletonCookie", "DevToolsActivePort"):
            try:
                (self.profile_dir / f).unlink(missing_ok=True)
            except OSError:
                pass
        kw: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if sys.platform == "win32":
            kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        logger.info("[mint] slot %d: launching %s headless=%s port=%d profile=%s proxy=%s",
                    self.index, os.path.basename(path), self.headless, self.port, self.profile_dir,
                    self.proxy.describe() if self.proxy else "none")
        self._proc = subprocess.Popen(
            [path] + browser_args(self.profile_dir, self.port, self.headless, self.proxy), **kw)
        deadline = time.time() + 20
        while time.time() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(f"browser exited with code {self._proc.returncode}")
            if _port_open(self.port):
                return
            time.sleep(0.5)
        self._kill_blocking()
        raise RuntimeError(f"browser did not open CDP port {self.port}")

    def _kill_blocking(self) -> None:
        """Kill ONLY this slot's process tree — never other Chrome/Edge windows."""
        if self._proc and self._proc.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(self._proc.pid), "/T", "/F"],
                               capture_output=True)
            else:
                self._proc.kill()
        self._proc = None

    async def ensure_browser(self) -> None:
        async with self._launch_lock:
            if not _port_open(self.port):
                await self.minter.close()  # stale CDP websocket
                await asyncio.to_thread(self._launch_blocking)

    # -- mint ---------------------------------------------------------------

    async def mint(self, action: str) -> str:
        await self.ensure_browser()
        t0 = time.time()
        try:
            token = await self.minter.mint(action)
        except NotLoggedInError as e:
            self.state, self.last_error = "not_logged_in", str(e)
            self.failures += 1
            self.backoff_until = time.time() + 60
            raise
        except Exception as e:
            self.state, self.last_error = "error", str(e)
            self.failures += 1
            self.backoff_until = time.time() + min(60, 5 * self.failures)
            raise
        self.last_mint_ms = int((time.time() - t0) * 1000)
        self.minted += 1
        self.failures = 0
        self.state, self.last_error = "ready", None
        return token

    async def stop(self) -> None:
        await self.minter.close()
        await asyncio.to_thread(self._kill_blocking)
        self.state = "stopped"

    def info(self) -> dict:
        return {
            "index": self.index, "profile": self.profile_dir.name, "port": self.port,
            "headless": self.headless, "state": self.state, "minted": self.minted,
            "failures": self.failures, "lastMintMs": self.last_mint_ms,
            "backoffS": max(0, int(self.backoff_until - time.time())),
            "lastError": self.last_error,
            "proxy": self.proxy.current.server if self.proxy and self.proxy.current else None,
            "proxyIp": self.proxy.current.exit_ip if self.proxy and self.proxy.current else None,
            "proxyTtlS": self.proxy.current.ttl_s if self.proxy and self.proxy.current else None,
        }
