"""
Mint reCAPTCHA Enterprise token HOP LE cho Google Flow (dung cho API V3).

Van de: tren flow.google.com, app Angular cua Flow co tinh "dau doc"
grecaptcha.enterprise.execute ngay sau khi reCAPTCHA load xong:

    var d = c.execute.bind(c);            // cat BAN GOC vao closure rieng
    a.ha = d;
    c.execute = (e, f) => d(e, Object.assign({}, f, {
        action: "extension_hijack_detected"   // ep action, ghi de action cua caller
    }));

Nen moi token mint bang grecaptcha.enterprise.execute() tu ngoai deu mang action
"extension_hijack_detected" -> server tra PUBLIC_ERROR_UNUSUAL_ACTIVITY.

Cach giai: dat accessor theo chuoi window.grecaptcha -> .enterprise -> .execute
ngay tu document-start (Page.addScriptToEvaluateOnNewDocument), bat dung lan gan
DAU TIEN (ban goc native cua reCAPTCHA) truoc khi Flow kip thay.

Token PHAI duoc mint tren flow.google.com. Token mint tren labs.google (kieu cu,
inject enterprise.js vao trang trong) bi API tu choi.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Optional

from .cdp_client import RawCDPClient

logger = logging.getLogger(__name__)

SITE_KEY = "6LdsFiUsAAAAAIjVDZcuLhaHiDn5nnHVXVRQGeMV"
FLOW_ORIGIN = "https://flow.google.com"

HOOK_JS = r"""
(() => {
  if (window.__ttHooked) return;
  window.__ttHooked = true;
  window.__pristine = null;
  window.__log = [];

  const hookExec = (ent) => {
    if (!ent || ent.__execHooked) return;
    let cur = ent.execute;
    if (typeof cur === 'function' && !window.__pristine) {
      window.__pristine = cur;
      window.__log.push('pristine (co san luc hook)');
    }
    try {
      Object.defineProperty(ent, 'execute', {
        configurable: true, enumerable: true,
        get() { return cur; },
        set(v) {
          if (!window.__pristine && typeof v === 'function') {
            window.__pristine = v;
            window.__log.push('PRISTINE: ' + String(v).slice(0, 80));
          } else {
            window.__log.push('assign sau: ' + String(v).slice(0, 80));
          }
          cur = v;
        }
      });
      ent.__execHooked = true;
    } catch (e) { window.__log.push('hookExec err: ' + e); }
  };

  const hookG = (g) => {
    if (!g || g.__gHooked) return;
    let ent = g.enterprise;
    if (ent) hookExec(ent);
    try {
      Object.defineProperty(g, 'enterprise', {
        configurable: true, enumerable: true,
        get() { return ent; },
        set(v) { ent = v; hookExec(v); }
      });
      g.__gHooked = true;
    } catch (e) { window.__log.push('hookG err: ' + e); }
  };

  let g = window.grecaptcha;
  if (g) hookG(g);
  try {
    Object.defineProperty(window, 'grecaptcha', {
      configurable: true, enumerable: true,
      get() { return g; },
      set(v) { g = v; hookG(v); }
    });
  } catch (e) { window.__log.push('window hook err: ' + e); }
})();
"""

STATUS_JS = r"""
JSON.stringify({
  ready: typeof window.__pristine === 'function',
  url: location.href,
  poisoned: !!(window.grecaptcha && window.grecaptcha.enterprise &&
               String(window.grecaptcha.enterprise.execute).indexOf('extension_hijack_detected') >= 0)
})
"""

DISCOVER_JS = r"""
JSON.stringify(
  Array.from(document.querySelectorAll('a[href*="/project/"]'))
    .map(a => a.getAttribute('href'))
    .concat(document.body
      ? (document.body.innerHTML.match(/\/project\/[0-9a-f-]{36}/g) || [])
      : [])
    .slice(0, 5)
)
"""

# Tai khoan chua co project nao (vd tai khoan moi, project cu het han) -> trang chu chi co
# nut "Du an moi". Nut nay chi dung de nhan biet trang chu da render xong khi dang nhap.
NEW_PROJECT_BTN_JS = r"""
(() => {
  const txt = e => ((e.getAttribute('aria-label') || '') + ' ' + (e.innerText || '')).replace(/\s+/g, ' ').trim();
  // nut "Du an moi" la position:fixed -> offsetParent luon null, phai xet getClientRects
  const btns = Array.from(document.querySelectorAll('button, a, [role=button]')).filter(e => e.getClientRects().length > 0);
  const re = /new project|dự án mới|du an moi|nuevo proyecto|nouveau projet|neues projekt|novo projeto|新しいプロジェクト|新项目|새 프로젝트/i;
  return btns.find(e => re.test(txt(e))) || null;
})()
"""

HAS_NEW_PROJECT_JS = "!!(%s)" % NEW_PROJECT_BTN_JS.strip()

# Tao project bang RPC cua UI (AiSandbox.CreateProject, rpcid jHPbke — bat 2026-10-10 khi bam
# "Du an moi"). Bam nut bang JS / CDP mouse o tab nen KHONG tao duoc project nen goi thang RPC.
CREATE_PROJECT_JS = r"""
(async (title) => {
  const w = window.WIZ_global_data || {};
  if (!w.SNlM0e || !w.cfb2h) return JSON.stringify({ok: false, err: 'NO_WIZ'});
  const freq = JSON.stringify([[['jHPbke', JSON.stringify(['projects/*', [null, [title]], [null, 22]]), null, 'generic']]]);
  const qs = new URLSearchParams({rpcids: 'jHPbke', 'source-path': '/', bl: w.cfb2h, 'f.sid': String(w.FdrFJe),
                                  hl: 'en', _reqid: String(100000 + Math.floor(Math.random() * 900000)), rt: 'c'});
  const r = await fetch('/_/AiSandboxAngularFrontend/data/batchexecute?' + qs, {
    method: 'POST', credentials: 'include',
    headers: {'content-type': 'application/x-www-form-urlencoded;charset=UTF-8', 'x-same-domain': '1'},
    body: 'f.req=' + encodeURIComponent(freq) + '&at=' + encodeURIComponent(w.SNlM0e) + '&'});
  return JSON.stringify({ok: r.ok, status: r.status, text: (await r.text()).slice(0, 4000)});
})(%s)
"""

MINT_JS = """
(async () => {
  try {
    if (typeof window.__pristine !== 'function') return JSON.stringify({ok: false, err: 'NO_PRISTINE'});
    const t = await window.__pristine.call(window.grecaptcha.enterprise, '%s', {action: '%s'});
    return JSON.stringify({ok: true, token: t});
  } catch (e) { return JSON.stringify({ok: false, err: String(e)}); }
})()
"""

WIZ_JS = """
(() => {
  const w = window.WIZ_global_data || {};
  return JSON.stringify({at: w["SNlM0e"], sid: String(w["FdrFJe"]), bl: w["cfb2h"], url: location.href});
})()
"""


# UA + Client Hints THAT cua trinh duyet mint token. Request goi Google phai tu xung
# dung trinh duyet nay, khong phai mot ban Chrome hardcode khac phien ban.
UA_JS = """
(() => {
  const d = navigator.userAgentData;
  return JSON.stringify({ua: navigator.userAgent, brands: d ? d.brands : null,
                         mobile: d ? d.mobile : false, platform: d ? d.platform : null});
})()
"""


class NotLoggedInError(RuntimeError):
    """Profile tren CDP port nay chua dang nhap Flow -> khong the mint token."""


class RendererHungError(RuntimeError):
    """Chrome van tra loi CDP o muc browser nhung tab Flow khong chay noi JS.

    Moi lenh vao tab (Page.enable, Runtime.evaluate) deu timeout -> mo tab moi
    hay ket noi lai deu vo ich, chi khoi dong lai Chrome moi het.
    """


class ChromeProxyMismatchError(RendererHungError):
    """Chrome tren CDP port nay chay voi --proxy-server khac cau hinh proxy cua instance.

    Vd mo tu nut Chrome cua app desktop / mo tay / con song tu luc chua bat proxy. Mint tren
    do = token gan voi IP sai, nen xu ly nhu treo renderer: kill + bat lai Chrome qua proxy dung.
    """


class PristineMinter:
    """Giu mot tab flow.google.com da cai hook, mint token theo yeu cau.

    Dung chung mot tab cho moi lan mint (co lock) de tranh reload lien tuc.
    """

    def __init__(self, cdp_port: int, project_url: Optional[str] = None):
        self.cdp_port = cdp_port
        self.project_url = project_url or (FLOW_ORIGIN + "/")
        self._lock = asyncio.Lock()
        self._cdp: Optional[RawCDPClient] = None
        self._page = None
        self._target_id: Optional[str] = None
        self._ready_at: float = 0
        # Tab do chinh minter mo ra — phai tu dong lai, neu khong browser se
        # tich tu tab moi lan reconnect / tao tab moi.
        self._own_tabs: set[str] = set()
        # True = dong tab ngay sau moi lan mint (sach nhat, nhung moi mint phai
        # mo lai tab + cho reCAPTCHA ~4s thay vi dung lai tab san ~0.2s).
        self.close_after_mint: bool = False
        self._ua: Optional[dict] = None   # cache user_agent(), xoa khi ngat ket noi

    # -- ket noi ------------------------------------------------------------

    async def _connect(self):
        if self._cdp is not None:
            if self._cdp.alive:
                return
            # Browser da restart / dong -> ket noi cu chet cung. Khong vut di thi
            # moi request sau do deu fail "Cannot write to closing transport".
            logger.info("PristineMinter: CDP websocket da chet, ket noi lai port %s",
                        self.cdp_port)
            await self._disconnect()
        await self._check_proxy()
        cdp = RawCDPClient(self.cdp_port)
        await cdp.connect()
        self._cdp = cdp

    async def _check_proxy(self):
        """Truoc moi ket noi CDP moi: Chrome dang song phai dung proxy cua instance."""
        from .service import _executor, get_captcha_service
        services = getattr(get_captcha_service(), "_services", None) or []
        if not services:
            return
        why = await asyncio.get_running_loop().run_in_executor(_executor, services[0].proxy_mismatch)
        if why:
            raise ChromeProxyMismatchError(why)

    async def _close_own_tabs(self, keep: Optional[str] = None):
        """Dong moi tab do minter tu mo (tru `keep`).

        Chi dong tab CHINH MINH da mo — khong bao gio dong tab nguoi dung mo.
        """
        if self._cdp is None:
            return
        for tid in list(self._own_tabs):
            if tid == keep:
                continue
            try:
                await self._cdp.close_tab(tid)
                logger.debug("PristineMinter: da dong tab %s", tid)
            except Exception:
                pass
            self._own_tabs.discard(tid)

    async def _disconnect(self):
        if self._cdp is not None:
            try:
                await self._close_own_tabs()
            except Exception:
                pass
            try:
                await self._cdp.close()
            except Exception:
                pass
        self._cdp = None
        self._page = None
        self._target_id = None
        self._ready_at = 0
        self._ua = None        # browser co the duoc bat lai o phien ban khac

    async def _status(self) -> dict:
        raw = await self._page.evaluate(STATUS_JS, timeout=20)
        return json.loads(raw)

    @staticmethod
    async def _renderer_alive(pg, timeout_s: float = 10) -> bool:
        """Tab con chay duoc JS khong — renderer lanh tra loi "1" ngay lap tuc,
        ke ca khi reCAPTCHA chua nap xong."""
        try:
            await pg.evaluate("1", timeout=timeout_s)
            return True
        except asyncio.TimeoutError:
            return False
        except Exception:
            return True  # loi khac (context bi huy khi dang navigate...) = van song

    def _hung_error(self, url: str) -> RendererHungError:
        return RendererHungError(
            "Chrome tren CDP port %s con song nhung tab Flow khong phan hoi "
            "(renderer treo, %s) - can khoi dong lai Chrome" % (self.cdp_port, url)
        )

    # -- chuan bi tab -------------------------------------------------------

    @staticmethod
    def _is_logged_out(url: str) -> bool:
        """flow.google.com da chuyen ve trang gioi thieu / trang dang nhap.

        Khi chua dang nhap, Flow khong nap reCAPTCHA -> khong the mint duoc.
        Phat hien som de bao loi ngay thay vi cho het timeout.
        """
        u = url or ""
        return ("flow.google.com/about" in u
                or "accounts.google.com" in u
                or "signin-dice-web-intercept" in u
                or "ServiceLogin" in u
                or u.rstrip("/").endswith("flow.google.com/about"))

    @staticmethod
    def _is_project_url(url: str) -> bool:
        """Chi trang /project/<id> moi nap reCAPTCHA.

        Trang chu flow.google.com/ (da dang nhap) khong he nap script reCAPTCHA
        -> window.grecaptcha khong bao gio ton tai -> khong the bat ban goc.
        """
        return "/project/" in (url or "")

    async def _discover_project_url(self, timeout_s: int = 25) -> Optional[str]:
        """Mo trang chu Flow, lay link project dau tien.

        Can thiet vi get_pristine_minter() khong truyen project_url -> mac dinh
        la trang chu, ma trang chu thi khong co reCAPTCHA.
        """
        tab_id = await self._cdp.create_tab("about:blank", background=True)
        try:
            pg = await self._cdp.attach_to_target(tab_id)
            await pg.send("Page.enable")
            await pg.send("Page.navigate", {"url": FLOW_ORIGIN + "/"})
            deadline = time.time() + timeout_s
            empty_since: Optional[float] = None   # trang chu da hien nut "Du an moi" nhung chua co project
            while time.time() < deadline:
                await asyncio.sleep(1)
                try:
                    raw = await pg.evaluate(
                        "JSON.stringify({u: location.href, h: %s})" % DISCOVER_JS.strip(),
                        timeout=15)
                    st = json.loads(raw)
                    hrefs = json.loads(st["h"])
                except Exception:
                    continue
                # Chua dang nhap -> trang chu chuyen ve /about: bao ngay thay vi
                # doi het 25s (roi mint() thu lai them 25s nua).
                if self._is_logged_out(st.get("u", "")):
                    raise NotLoggedInError(
                        "Profile tren CDP port %s chua dang nhap Flow (bi chuyen ve %s)"
                        % (self.cdp_port, st.get("u"))
                    )
                for h in hrefs:
                    if "/project/" in h:
                        url = h if h.startswith("http") else FLOW_ORIGIN + h
                        logger.info("PristineMinter: tim thay project %s", url)
                        return url
                # Da dang nhap, trang chu hien nut "Du an moi" ma ~8s van khong co project nao
                # -> tai khoan chua co project: tu tao mot cai thay vi bao loi.
                try:
                    has_btn = await pg.evaluate(HAS_NEW_PROJECT_JS, timeout=10)
                except Exception:
                    has_btn = False
                if not has_btn:
                    empty_since = None
                    continue
                empty_since = empty_since or time.time()
                if time.time() - empty_since >= 8:
                    return await self._create_project(pg)
            # Moi lan evaluate deu timeout thi khong phai "khong co project" ma la
            # renderer treo -> bao dung loi de caller khoi dong lai Chrome.
            if not await self._renderer_alive(pg):
                raise self._hung_error(FLOW_ORIGIN + "/")
            logger.warning("PristineMinter: khong tim thay project nao tren trang chu")
            return None
        finally:
            try:
                await self._cdp.close_tab(tab_id)
            except Exception:
                pass

    async def _create_project(self, pg) -> Optional[str]:
        """Tao mot project moi cho tai khoan chua co project nao.

        Goi thang RPC CreateProject (jHPbke) tu trang chu, lay UUID project trong response.
        """
        logger.warning("PristineMinter: tai khoan tren CDP port %s chua co project nao — tu tao project moi",
                       self.cdp_port)
        try:
            raw = await pg.evaluate(CREATE_PROJECT_JS % json.dumps("FlowCaptcha minter"), timeout=30)
            res = json.loads(raw or "{}")
        except Exception as e:
            logger.warning("PristineMinter: tao project loi: %s", e)
            return None
        text = res.get("text") or ""
        m = re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text) if res.get("ok") else None
        if not m:
            logger.warning("PristineMinter: tao project that bai: %s", (res.get("err") or text)[:300])
            return None
        url = "%s/project/%s" % (FLOW_ORIGIN, m.group(0))
        logger.info("PristineMinter: da tao project %s", url)
        return url

    async def _attach_existing(self) -> bool:
        """Bam vao tab flow.google.com dang mo (neu co) va kiem tra hook."""
        res = await self._cdp.send("Target.getTargets")
        pages = [t for t in res["result"]["targetInfos"]
                 if t.get("type") == "page" and "flow.google.com" in t.get("url", "")
                 and "/api/" not in t.get("url", "")]
        # Loc bo tab dang o trang dang nhap / gioi thieu -> khong bao gio attach vao
        # chung (truoc day chi check all() nen 1 tab root lac cung lam thoat fast-fail
        # roi attach nham vao tab /about -> di duong cham 150s).
        usable = [t for t in pages if not self._is_logged_out(t.get("url", ""))]
        if pages and not usable:
            raise NotLoggedInError(
                "Profile tren CDP port %s chua dang nhap Flow (moi tab deu o %s)"
                % (self.cdp_port, pages[0].get("url"))
            )
        # CHI dung tab dang o trong mot project: flow.google.com/ (trang chu) KHONG
        # bao gio nap reCAPTCHA, nen cai hook + reload o do chac chan that bai —
        # truoc day van attach vao roi dot 30s cua _install_hook mot cach vo ich.
        pages = [t for t in usable if self._is_project_url(t.get("url", ""))]
        if not pages:
            return False
        # Nho project dang mo: neu phai tao tab moi thi vao thang day, khoi do tim
        # tren trang chu (do tim cung treo neu renderer treo).
        if not self._is_project_url(self.project_url):
            self.project_url = pages[0]["url"]
        self._target_id = pages[0]["targetId"]
        self._page = await self._cdp.attach_to_target(self._target_id)
        try:
            await self._page.send("Page.enable", timeout=10)
        except asyncio.TimeoutError:
            # Tab nay treo -> bo qua (khong reload/cai hook vao no), de
            # _create_tab mo tab moi. Neu tab moi cung treo thi do la Chrome treo.
            logger.warning("PristineMinter: tab %s khong phan hoi Page.enable, bo qua",
                           pages[0].get("url"))
            self._page = None
            self._target_id = None
            return False
        try:
            st = await self._status()
            return bool(st.get("ready"))
        except Exception:
            return False

    async def _install_hook(self, timeout_s: int = 30) -> bool:
        """Cai hook o document-start roi reload, doi bat duoc ban goc."""
        await self._page.send("Page.addScriptToEvaluateOnNewDocument", {"source": HOOK_JS})
        await self._page.send("Page.reload", {"ignoreCache": False})
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            await asyncio.sleep(1)
            try:
                st = await self._status()
            except Exception:
                continue
            if self._is_logged_out(st.get("url", "")):
                raise NotLoggedInError(
                    "Profile tren CDP port %s chua dang nhap Flow (bi chuyen ve %s)"
                    % (self.cdp_port, st.get("url"))
                )
            if st.get("ready"):
                logger.info("PristineMinter: da bat duoc ban goc execute (poisoned=%s)",
                            st.get("poisoned"))
                return True
        return False

    async def _create_tab(self, timeout_s: int = 30) -> bool:
        """Mo tab moi tren flow.google.com voi hook cai san tu document-start.

        LUON dong tab neu khong san sang -> tranh ro tab khi profile chua dang nhap.
        """
        # project_url mac dinh la trang chu (get_pristine_minter khong truyen vao),
        # ma trang chu khong nap reCAPTCHA -> phai tim mot project that truoc.
        target_url = self.project_url
        if not self._is_project_url(target_url):
            discovered = await self._discover_project_url()
            if not discovered:
                raise RuntimeError(
                    "Khong tim thay project nao tren tai khoan Flow cua CDP port %s "
                    "— hay tao it nhat mot project roi thu lai" % self.cdp_port
                )
            target_url = discovered
            self.project_url = discovered  # cache lai, lan sau khoi phai do tim

        # Dong het tab cu do minter mo truoc khi mo tab moi -> khong tich tu tab.
        await self._close_own_tabs()

        tab_id = await self._cdp.create_tab("about:blank", background=True)
        self._own_tabs.add(tab_id)
        self._target_id = tab_id
        ok = False
        try:
            self._page = await self._cdp.attach_to_target(tab_id)
            await self._page.send("Page.enable")
            await self._page.send("Page.addScriptToEvaluateOnNewDocument", {"source": HOOK_JS})
            await self._page.send("Page.navigate", {"url": target_url})
            deadline = time.time() + timeout_s
            while time.time() < deadline:
                await asyncio.sleep(1)
                try:
                    st = await self._status()
                except Exception:
                    continue
                if st.get("ready"):
                    logger.info("PristineMinter: tab moi da san sang (%s)", st.get("url"))
                    ok = True
                    return True
                # chua dang nhap -> bao loi ngay, khong cho het timeout
                if self._is_logged_out(st.get("url", "")):
                    raise NotLoggedInError(
                        "Profile tren CDP port %s chua dang nhap Flow (bi chuyen ve %s)"
                        % (self.cdp_port, st.get("url"))
                    )
            # Het gio: tab moi tinh ma khong chay noi "1" -> renderer treo, thu lai
            # tab khac van treo. Bao rieng de caller khoi dong lai Chrome.
            if not await self._renderer_alive(self._page):
                raise self._hung_error(target_url)
            return False
        finally:
            if not ok:
                self._page = None
                self._target_id = None
                self._own_tabs.discard(tab_id)
                try:
                    await self._cdp.close_tab(tab_id)
                except Exception:
                    pass

    async def _ensure_ready_once(self) -> bool:
        await self._connect()
        # tab da cache va con song?
        if self._page is not None:
            try:
                st = await self._status()
                if st.get("ready"):
                    return True
            except Exception:
                self._page = None
        if await self._attach_existing():
            self._ready_at = time.time()
            return True
        # co tab nhung chua co hook -> cai hook + reload
        if self._page is not None and await self._install_hook():
            self._ready_at = time.time()
            return True
        if await self._create_tab():
            self._ready_at = time.time()
            return True
        return False

    async def _ensure_ready_unlocked(self) -> bool:
        """Ban khong giu lock — chi goi khi caller da giu self._lock."""
        try:
            return await self._ensure_ready_once()
        except (NotLoggedInError, RendererHungError):
            raise
        except Exception as e:
            # Ket noi CDP hong giua chung (browser restart, tab bi dong...).
            # Vut ket noi roi thu lai mot lan thay vi de minter ket cung.
            # Chi thu lai khi dung la transport chet — neu khong se nhan doi
            # duong cham (30s hook + 30s tab) len gap doi mot cach vo ich.
            dead = self._cdp is None or not self._cdp.alive
            # %r: TimeoutError() co str rong -> %s chi in ra "()"
            logger.info("PristineMinter: ensure_ready loi (%r), transport_dead=%s", e, dead)
            await self._disconnect()
            if not dead:
                if isinstance(e, asyncio.TimeoutError):
                    # Websocket CDP con song nhung mot lenh CDP (attach / Page.enable /
                    # evaluate) khong bao gio tra loi = tab/renderer treo. Thu lai chi
                    # ton them ~40s moi lan; bao dung loi de caller khoi dong lai Chrome.
                    raise self._hung_error(self.project_url) from e
                raise
            return await self._ensure_ready_once()

    async def ensure_ready(self) -> bool:
        """Ban cong khai — CO lock.

        Truoc day ham nay khong giu lock nen /captcha/status chay song song voi
        mint() (dang giu lock) gay race tren self._page / self._cdp.
        """
        async with self._lock:
            return await self._ensure_ready_unlocked()

    # -- API cong khai ------------------------------------------------------

    async def mint(self, action: str = "IMAGE_GENERATION") -> str:
        async with self._lock:
            for attempt in range(2):
                try:
                    ready = await self._ensure_ready_unlocked()
                except (NotLoggedInError, RendererHungError):
                    # Thu lai cung vo ich -> bao loi ngay
                    await self._disconnect()
                    raise
                except Exception as e:
                    # Loi ha tang (CDP dut...) -> vut ket noi, thu lai lan cuoi
                    logger.warning("PristineMinter: ensure_ready that bai (%r)", e)
                    await self._disconnect()
                    if attempt == 0:
                        continue
                    raise
                if not ready:
                    await self._disconnect()
                    if attempt == 0:
                        continue
                    raise RuntimeError("Khong chuan bi duoc tab Flow de mint token")
                try:
                    raw = await self._page.evaluate(MINT_JS % (SITE_KEY, action), timeout=120)
                    r = json.loads(raw)
                except Exception as e:
                    logger.warning("PristineMinter: loi khi mint (%r), thu lai", e)
                    await self._disconnect()
                    continue
                if r.get("ok"):
                    if self.close_after_mint:
                        # Dong tab ngay sau khi co token
                        self._page = None
                        self._target_id = None
                        self._ready_at = 0
                        await self._close_own_tabs()
                    return r["token"]
                if r.get("err") == "NO_PRISTINE":
                    await self._disconnect()
                    continue
                raise RuntimeError("mint token that bai: %s" % r.get("err"))
            raise RuntimeError("mint token that bai sau 2 lan thu")

    async def wiz(self) -> dict:
        """at / f.sid / bl — chi can cho duong batchexecute."""
        async with self._lock:
            if not await self._ensure_ready_unlocked():
                raise RuntimeError("Khong chuan bi duoc tab Flow")
            return json.loads(await self._page.evaluate(WIZ_JS, timeout=20))

    async def user_agent(self) -> dict:
        """{ua, brands, mobile, platform} that cua trinh duyet. Cache den khi ngat ket noi."""
        if self._ua is None:
            async with self._lock:
                if not await self._ensure_ready_unlocked():
                    raise RuntimeError("Khong chuan bi duoc tab Flow")
                self._ua = json.loads(await self._page.evaluate(UA_JS, timeout=20))
        return self._ua

    async def cookies(self) -> dict:
        async with self._lock:
            if not await self._ensure_ready_unlocked():
                raise RuntimeError("Khong chuan bi duoc tab Flow")
            ck = await self._page.send("Network.getCookies",
                                       {"urls": [FLOW_ORIGIN, "https://labs.google"]})
            return {c["name"]: c["value"] for c in ck["result"]["cookies"]}

    async def reset(self):
        """Dong tab hien tai (co lock) — lan mint sau se mo tab moi, reCAPTCHA
        client moi. Dung sau khi clear cache/storage cua browser."""
        async with self._lock:
            await self._disconnect()

    async def close(self):
        await self._disconnect()


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_minter: Optional[PristineMinter] = None


def get_pristine_minter() -> PristineMinter:
    global _minter
    if _minter is None:
        from ..config import settings
        port = getattr(settings, "pristine_cdp_port", None) or settings.base_cdp_port
        _minter = PristineMinter(port)
        logger.info("PristineMinter khoi tao tren CDP port %s", port)
    return _minter


def configure_pristine_minter(cdp_port: int, project_url: Optional[str] = None):
    """Dat lai CDP port / project URL (dung khi test hoac doi profile)."""
    global _minter
    _minter = PristineMinter(cdp_port, project_url)
    logger.info("PristineMinter cau hinh lai: port=%s url=%s", cdp_port, project_url)
    return _minter
