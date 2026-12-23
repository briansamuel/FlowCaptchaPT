"""Proxy cho trinh duyet + fallback cho loi goi Google API.

Nguon proxy, uu tien theo thu tu (<P> = FC_ cho instance, FM_ cho mint service):
  1. Proxy tinh      <P>PROXY=http://1.2.3.4:8080   (hoac socks5://..., hoac 1.2.3.4:8080)
  2. API proxy xoay  <P>PROXY_API_URL=https://proxyxoay.shop/api/get.php?key=...&nhamang=random&tinhthanh=0&whitelist=
                     <P>PROXY_TYPE=http | socks5    (chon truong proxyhttp / proxysocks5)
  Ca hai trong -> khong dung proxy (nhu truoc).

Co che: moi process co MOT ProxyManager = mot upstream + mot relay TCP tren
127.0.0.1:<local_port>. Chrome luon duoc bat voi --proxy-server tro vao relay va
KHONG bao gio doi; relay chuyen tiep tung ket noi toi upstream hien tai. Proxy sap
het han (API bao "die sau Ns") hoac ket noi upstream loi -> lay upstream moi, dong
cac ket noi dang mo de Chrome ket noi lai qua IP moi. Khong restart Chrome, khong
mat phien dang nhap. Instance chet -> relay chet -> Chrome mat mang (khong lo IP that).

--proxy-server cua Chrome KHONG nhan user:pass. Proxy HTTP co user:pass van dung duoc: Chrome
noi vao relay (khong mat khau), relay chen "Proxy-Authorization: Basic ..." vao request dau
tien cua moi ket noi (CONNECT) truoc khi chuyen len upstream; aiohttp dung URL http://user:pass@.
SOCKS co user:pass thi chua ho tro. proxyxoay tra "ip:port::" (user/pass rong) = proxy whitelist IP.
Khong bao gio log mat khau proxy.
Khong bao gio log PROXY_API_URL: trong URL co key.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

# Khong co "https": relay chi chuyen tiep TCP, proxy TLS se lech chung chi (127.0.0.1).
_SCHEMES = ("http", "socks4", "socks5")
_API_FIELDS = {"http": "proxyhttp", "socks5": "proxysocks5"}
_CREDS_ERR = ("proxy SOCKS co user:pass chua ho tro (chi proxy HTTP co user:pass), "
              "dung proxy xac thuc bang IP whitelist")

ROTATE_MARGIN_S = 60      # doi proxy truoc khi het han bao lau
MIN_FETCH_GAP_S = 15      # khoang cach toi thieu giua 2 lan goi API proxy
MAX_COOLDOWN_WAIT_S = 120  # luc khoi dong: API dang cooldown thi cho toi da bay nhieu
_BUF = 64 * 1024


class ProxyCooldown(RuntimeError):
    """API proxy bao phai cho moi doi duoc (proxyxoay: status 101 "Con 53s moi co the doi proxy")."""

    def __init__(self, wait_s: int, msg: str):
        super().__init__(msg)
        self.wait_s = wait_s


@dataclass
class ProxyInfo:
    server: str                          # "http://1.2.3.4:8080" - upstream cho relay
    source: str                          # "static" | "api"
    expires_at: Optional[float] = None   # epoch s, chi co khi API bao "die sau Ns"
    http_server: Optional[str] = None    # bien the HTTP cung IP (cho aiohttp), neu co — CO THE chua user:pass
    exit_ip: Optional[str] = None        # IP thoat API bao ve
    auth: Optional[str] = None           # "user:pass" (chi proxy http) — relay chen Proxy-Authorization

    @property
    def scheme(self) -> str:
        return self.server.split("://", 1)[0]

    @property
    def host_port(self) -> tuple[str, int]:
        host, port = self.server.split("://", 1)[1].rsplit(":", 1)
        return host, int(port)

    @property
    def ttl_s(self) -> Optional[int]:
        return None if self.expires_at is None else max(0, int(self.expires_at - time.time()))

    @property
    def auth_header(self) -> Optional[bytes]:
        if not self.auth:
            return None
        return b"Proxy-Authorization: Basic " + base64.b64encode(self.auth.encode()) + b"\r\n"

    def describe(self) -> str:
        parts = [self.source]
        if self.auth:
            parts.append(f"user {self.auth.split(':', 1)[0]}")   # khong in mat khau
        if self.exit_ip:
            parts.append(f"ip {self.exit_ip}")
        if self.expires_at is not None:
            parts.append(f"het han sau {self.ttl_s}s")
        return f"{self.server} ({', '.join(parts)})"


def parse_proxy_auth(raw: str, default_scheme: str = "http") -> tuple[str, Optional[str]]:
    """-> ("scheme://host:port", "user:pass" | None).

    Nhan: '1.2.3.4:8080' | 'socks5://1.2.3.4:1080' | '1.2.3.4:8080::' (proxyxoay) |
          '1.2.3.4:8080:user:pass' | 'http://user:pass@1.2.3.4:8080' | 'user:pass@1.2.3.4:8080'.
    """
    raw = raw.strip()
    scheme = default_scheme.lower()
    if "://" in raw:
        scheme, raw = raw.split("://", 1)
        scheme = scheme.lower()
    if scheme not in _SCHEMES:
        raise ValueError(f"scheme proxy khong ho tro: {scheme!r} (dung {', '.join(_SCHEMES)})")
    auth = None
    if "@" in raw:
        creds, raw = raw.rsplit("@", 1)
        auth = urllib.parse.unquote(creds) if creds else None
    parts = raw.split(":")
    if len(parts) < 2 or not parts[0] or not parts[1].isdigit() or not 0 < int(parts[1]) < 65536:
        raise ValueError(f"proxy khong hop le: {raw!r} (can host:port)")
    if any(parts[2:]):                   # "ip:port:user:pass"
        if auth or len(parts) != 4 or not parts[2]:
            raise ValueError(f"proxy khong hop le: {raw!r} (dung host:port:user:pass)")
        auth = f"{parts[2]}:{parts[3]}"
    if auth and scheme != "http":
        raise ValueError(_CREDS_ERR)
    return f"{scheme}://{parts[0]}:{parts[1]}", auth


def parse_proxy(raw: str, default_scheme: str = "http") -> str:
    """'scheme://host:port' (bo user:pass neu co)."""
    return parse_proxy_auth(raw, default_scheme)[0]


def _with_auth(server: str, auth: Optional[str]) -> str:
    """URL cho aiohttp: http://user:pass@host:port (user/pass da url-encode)."""
    if not auth:
        return server
    user, _, pw = auth.partition(":")
    scheme, rest = server.split("://", 1)
    return f"{scheme}://{urllib.parse.quote(user, safe='')}:{urllib.parse.quote(pw, safe='')}@{rest}"


def fetch_from_api(api_url: str, proxy_type: str = "http", timeout_s: float = 15) -> ProxyInfo:
    """Goi API proxy xoay (dinh dang proxyxoay.shop), tra ProxyInfo."""
    proxy_type = proxy_type.lower()
    field = _API_FIELDS.get(proxy_type)
    if not field:
        raise ValueError(f"PROXY_TYPE phai la http hoac socks5, nhan {proxy_type!r}")
    req = urllib.request.Request(api_url, headers={"User-Agent": "FlowCaptchaPT"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        body = resp.read().decode("utf-8", "replace")
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        raise RuntimeError(f"API proxy tra ve khong phai JSON: {body[:200]}")
    msg = str(data.get("message", ""))
    m = re.search(r"(\d+)\s*s\b", msg)   # "proxy nay se die sau 1777s" / "Con 53s moi co the doi proxy"
    if str(data.get("status")) != "100" or not data.get(field):
        err = f"API proxy tu choi (status={data.get('status')}): {msg or body[:200]}"
        if str(data.get("status")) == "101" and m:
            raise ProxyCooldown(int(m.group(1)), err)
        raise RuntimeError(err)
    return ProxyInfo(
        server=parse_proxy(data[field], default_scheme=proxy_type),
        source="api",
        expires_at=time.time() + int(m.group(1)) if m else None,
        http_server=parse_proxy(data["proxyhttp"], "http") if data.get("proxyhttp") else None,
        exit_ip=data.get("ip") or None,
    )


def resolve_proxy(static: str = "", api_url: str = "", proxy_type: str = "http") -> Optional[ProxyInfo]:
    """None = khong cau hinh proxy. Loi -> raise."""
    if static.strip():
        server, auth = parse_proxy_auth(static, proxy_type)
        return ProxyInfo(server=server, source="static", auth=auth,
                         http_server=_with_auth(server, auth) if server.startswith("http://") else None)
    if api_url.strip():
        return fetch_from_api(api_url.strip(), proxy_type)
    return None


class ProxyManager:
    """Mot upstream proxy cho ca process + relay TCP cuc bo cho Chrome (xem docstring module)."""

    def __init__(self, static: str, api_url: str, proxy_type: str, local_port: int,
                 health_interval_s: int = 60, health_fails: int = 3, health_slow_s: float = 15.0):
        self._static, self._api_url, self._type = static, api_url, proxy_type
        self.local_port = local_port
        self._current: Optional[ProxyInfo] = None
        self._start_lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._rotate_evt: Optional[asyncio.Event] = None
        self._conns: set = set()
        self._last_fetch = 0.0
        self.rotations = 0
        # Suc khoe proxy: endpoint proxy xoay luon nhan ket noi nhung IP thoat phia sau co the
        # hong (2026-11-28: ~50% ket noi loi) -> relay khong tu biet. Tai thu dinh ky de phat hien.
        self.health_interval_s, self.health_fails, self.health_slow_s = health_interval_s, health_fails, health_slow_s
        self.health_state = {"lastOk": None, "lastMs": None, "lastError": None, "lastAt": None,
                             "consecutiveFails": 0, "healthRotations": 0}

    # -- API cho code khac (thread-safe) -------------------------------------

    @property
    def current(self) -> Optional[ProxyInfo]:
        return self._current

    @property
    def chrome_server(self) -> str:
        """Gia tri cho --proxy-server: relay cuc bo, cung scheme voi upstream."""
        scheme = self._current.scheme if self._current else self._type.lower()
        return f"{scheme}://127.0.0.1:{self.local_port}"

    def aiohttp_proxy(self) -> Optional[str]:
        """URL proxy HTTP cho aiohttp (khong ho tro socks) - cung IP voi Chrome."""
        cur = self._current
        return cur.http_server if cur else None

    def describe(self) -> str:
        cur = self._current
        return f"{self.chrome_server} -> {cur.describe() if cur else 'chua co upstream'}"

    def ensure_started(self) -> None:
        """Lay upstream dau tien + bat relay. Idempotent. Loi -> raise (khong bat Chrome)."""
        with self._start_lock:
            if self._loop is not None:
                return
            try:
                self._current = resolve_proxy(self._static, self._api_url, self._type)
            except ProxyCooldown as e:
                # Vua xoay truoc do (vd instance restart ngay sau 1 lan xoay) -> cho het cooldown.
                if e.wait_s > MAX_COOLDOWN_WAIT_S:
                    raise
                logger.warning("[proxy] API dang cooldown, cho %ds roi lay proxy", e.wait_s + 1)
                time.sleep(e.wait_s + 1)
                self._current = resolve_proxy(self._static, self._api_url, self._type)
            self._last_fetch = time.time()
            ready = threading.Event()
            err: list = []
            threading.Thread(target=self._run, args=(ready, err),
                             name="proxy-relay", daemon=True).start()
            if not ready.wait(10) or err:
                raise RuntimeError(f"khong mo duoc relay 127.0.0.1:{self.local_port}: "
                                   f"{err[0] if err else 'timeout'}")
            logger.info("[proxy] relay %s", self.describe())

    def request_rotate(self, reason: str) -> None:
        """Yeu cau doi upstream ngay (vd upstream khong ket noi duoc). Co gioi han tan suat."""
        if self._loop and self._rotate_evt and self._api_url.strip() and not self._static.strip():
            logger.warning("[proxy] yeu cau doi proxy: %s", reason)
            self._loop.call_soon_threadsafe(self._rotate_evt.set)

    # -- relay thread ----------------------------------------------------------

    def _run(self, ready: threading.Event, err: list) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(asyncio.start_server(self._handle, "127.0.0.1", self.local_port))
        except Exception as e:
            err.append(e)
            ready.set()
            return
        self._rotate_evt = asyncio.Event()
        self._loop = loop
        ready.set()
        loop.create_task(self._refresher())
        loop.create_task(self._health())
        loop.run_forever()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        cur = self._current
        try:
            up_reader, up_writer = await asyncio.wait_for(asyncio.open_connection(*cur.host_port), 10)
        except Exception as e:
            writer.close()
            self.request_rotate(f"khong ket noi duoc upstream {cur.server}: {e!r}")
            return
        self._conns.update((writer, up_writer))
        try:
            if cur.auth and cur.scheme == "http" and not await self._send_with_auth(reader, up_writer, cur):
                return
            await asyncio.gather(self._pipe(reader, up_writer), self._pipe(up_reader, writer))
        finally:
            self._conns.difference_update((writer, up_writer))

    @staticmethod
    async def _send_with_auth(reader: asyncio.StreamReader, up_writer: asyncio.StreamWriter,
                              cur: ProxyInfo) -> bool:
        """Doc khoi header request dau tien cua Chrome (CONNECT host:443 ...), chen
        Proxy-Authorization roi gui len upstream. False = client dong / header hong."""
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
        except Exception:
            up_writer.close()
            return False
        lines = head.split(b"\r\n")
        kept = [l for l in lines[1:] if not l.lower().startswith(b"proxy-authorization:")]
        up_writer.write(lines[0] + b"\r\n" + cur.auth_header + b"\r\n".join(kept))
        await up_writer.drain()
        return True

    @staticmethod
    async def _pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        try:
            while data := await src.read(_BUF):
                dst.write(data)
                await dst.drain()
        except Exception:
            pass
        finally:
            dst.close()

    async def _refresher(self) -> None:
        if self._static.strip() or not self._api_url.strip():
            return                              # proxy tinh: khong bao gio doi
        loop = asyncio.get_running_loop()
        while True:
            cur = self._current
            wait = None if cur.expires_at is None else max(0.0, cur.expires_at - ROTATE_MARGIN_S - time.time())
            try:
                await asyncio.wait_for(self._rotate_evt.wait(), wait)
            except asyncio.TimeoutError:
                pass
            self._rotate_evt.clear()
            gap = self._last_fetch + MIN_FETCH_GAP_S - time.time()
            if gap > 0:
                await asyncio.sleep(gap)
            self._last_fetch = time.time()
            try:
                new = await loop.run_in_executor(None, fetch_from_api, self._api_url, self._type)
            except ProxyCooldown as e:
                # Giu upstream cu, cho dung so giay API bao roi thu lai.
                logger.warning("[proxy] API cooldown, thu lai sau %ds", e.wait_s + 1)
                await asyncio.sleep(e.wait_s + 1)
                self._last_fetch = 0.0
                self._rotate_evt.set()
                continue
            except Exception as e:
                # Giu upstream cu (co the van song); vong sau thu lai sau MIN_FETCH_GAP_S.
                logger.error("[proxy] lay proxy moi that bai: %s", e)
                continue
            old, self._current = self._current, new
            self.rotations += 1
            for w in list(self._conns):         # ep Chrome ket noi lai qua IP moi
                w.close()
            logger.info("[proxy] doi proxy #%d: %s -> %s", self.rotations, old.server, new.describe())

    async def _health(self) -> None:
        """Tai thu HEALTH_URL qua upstream moi health_interval_s. Loi/cham lien tiep health_fails lan:
        proxy API xoay -> doi IP (request_rotate); proxy tinh -> chi canh bao (khong doi duoc)."""
        if self.health_interval_s <= 0:
            return
        loop = asyncio.get_running_loop()
        await asyncio.sleep(min(20, self.health_interval_s))
        warned = False
        while True:
            cur = self._current
            if cur is not None:
                ok, ms, err = await loop.run_in_executor(None, probe_proxy, cur)
                slow = ok and ms > self.health_slow_s * 1000
                st = self.health_state
                st.update(lastOk=ok and not slow, lastMs=ms, lastError=err or ("cham" if slow else None),
                          lastAt=time.time())
                if ok and not slow:
                    st["consecutiveFails"], warned = 0, False
                else:
                    st["consecutiveFails"] += 1
                    logger.warning("[proxy] kiem tra suc khoe that bai %d/%d (%s, %dms) qua %s",
                                   st["consecutiveFails"], self.health_fails, err or "cham", ms, cur.describe())
                    if st["consecutiveFails"] >= self.health_fails:
                        if self._api_url.strip() and not self._static.strip():
                            st["healthRotations"] += 1
                            st["consecutiveFails"] = 0
                            self.request_rotate(f"kiem tra suc khoe loi {self.health_fails} lan lien tiep")
                        elif not warned:
                            warned = True
                            logger.error("[proxy] proxy tinh %s khong on dinh — thay proxy trong cau hinh instance",
                                         cur.describe())
            await asyncio.sleep(self.health_interval_s)

    def health(self) -> dict:
        cur = self._current
        return {"relay": self.chrome_server, "upstream": cur.describe() if cur else None,
                "rotations": self.rotations, "healthIntervalS": self.health_interval_s, **self.health_state}


_manager: Optional[ProxyManager] = None
_manager_lock = threading.Lock()


HEALTH_URL = "https://www.gstatic.com/generate_204"


def probe_proxy(info: ProxyInfo, timeout_s: float = 20) -> tuple[bool, int, Optional[str]]:
    """Tai HEALTH_URL thang qua upstream (khong qua relay). -> (ok, ms, loi). Chi proxy HTTP."""
    proxy_url = info.http_server or (info.server if info.scheme == "http" else None)
    if not proxy_url:
        return True, 0, None                          # SOCKS: khong tu kiem duoc, coi nhu song
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    t0 = time.time()
    try:
        with opener.open(urllib.request.Request(HEALTH_URL, headers={"User-Agent": "FlowCaptchaPT"}),
                         timeout=timeout_s) as r:
            ok = r.status in (200, 204)
            return ok, int((time.time() - t0) * 1000), None if ok else f"HTTP {r.status}"
    except Exception as e:
        msg = str(e)
        if info.auth:
            msg = msg.replace(info.auth, "***")        # khong lo mat khau trong log
        return False, int((time.time() - t0) * 1000), msg[:160]


def configure_proxy(static: str, api_url: str, proxy_type: str, local_port: int,
                    **health) -> Optional[ProxyManager]:
    """ProxyManager dung chung cua process; None neu khong cau hinh proxy. Chua bat relay."""
    global _manager
    if not (static.strip() or api_url.strip()):
        return None
    with _manager_lock:
        if _manager is None:
            _manager = ProxyManager(static, api_url, proxy_type, local_port, **health)
        return _manager


def get_proxy_manager() -> Optional[ProxyManager]:
    return _manager


def proxy_args(manager: Optional[ProxyManager]) -> list[str]:
    return [f"--proxy-server={manager.chrome_server}"] if manager else []
