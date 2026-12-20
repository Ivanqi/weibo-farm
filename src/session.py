"""请求层：会话 / 指纹头 / 重试 / 代理 / Cookie 持久化。

设计原则：
1. 一个账号 == 一个持久 Session == 一个固定设备指纹 == 一个固定出口 IP。
2. 任何一项漂移都可能触发"异地登录"，所以指纹与代理在账号创建时固化写盘。
3. 所有请求带随机抖动与真实 Referer 链，不做"裸接口直打"。
"""
from __future__ import annotations
from src.endpoints import E
from src import safe as _safe

import random
import threading
import time
import json
import logging
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from . import ratelimit as RL
from src import safe

log = logging.getLogger("wf.http")

M_WEIBO = (E.base.m)
WEIBO_COM = (E.base.w)
PASSPORT = (E.base.passport)


def ascii_url(u: str) -> str:
    """HTTP 头只能装 latin-1，含中文的 Referer 必须先 percent-encode，
    否则 urllib3 抛 UnicodeEncodeError: 'latin-1' codec can't encode。"""
    try:
        u.encode("latin-1")
        return u
    except UnicodeEncodeError:
        return quote(u, safe=":/?#[]@!$&'()*+,;=%~")


class WeiboError(Exception):
    """接口层错误，retcode/ok 非预期。"""

    def __init__(self, msg: str, code: Any = None, payload: Any = None):
        super().__init__(msg)
        self.code = code
        self.payload = payload


class Session:
    """绑定账号的 HTTP 会话。"""

    def __init__(self, cfg, account: dict):
        self.cfg = cfg
        self.account = account
        self.fp: dict = account.setdefault("fingerprint", {})
        if not self.fp.get("ua"):
            self._assign_fingerprint()

        self.s = requests.Session()
        self.s.headers.update(self._build_headers())
        self._load_cookies(account.get("cookies", {}))

        proxy = self.fp.get("proxy") or cfg.get("http.proxy")
        if proxy:
            self.s.proxies = {"http": proxy, "https": proxy}

        retry = Retry(
            total=cfg.get("http.max_retries", 3),
            backoff_factor=0.8,
            status_forcelist=(500, 502, 503, 504),
            allowed_methods=frozenset({"GET", "POST"}),
            raise_on_status=False,
        )
        ad = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=16)
        self.s.mount(E.schemes.https, ad)
        self.s.mount(E.schemes.http, ad)

        self.last_request_at = 0.0
        self.request_count = 0
        # 并发闸：_pace() / _next_at / request_count 都是共享状态
        self._pace_lock = threading.Lock()
        # 并发模式的总速率（req/s）。None = 走原来的「每请求间隔 0.8~2.6s」。
        # 设了值就走令牌桶：并发 N 个线程共享一个出口速率，
        # 请求均匀分布而不是各自 sleep。
        self.rate_limit_rps: float | None = None
        self._next_at = 0.0

    # ---------------- 指纹 ----------------
    def _assign_fingerprint(self) -> None:
        ab = self.cfg.get("antiban.fingerprint", {})
        self.fp.update({
            "ua": random.choice(ab.get("ua_pool") or ["Mozilla/5.0"]),
            "language": random.choice(ab.get("languages") or ["zh-CN,zh;q=0.9"]),
            "screen": random.choice(ab.get("screen_pool") or ["390x844x3"]),
            "proxy": self.cfg.get("http.proxy"),
            "assigned_at": int(time.time()),
        })
        log.info("为新账号分配设备指纹: %s", self.fp["ua"][:60])

    def _load_cookies(self, raw: dict) -> None:
        """按域装配 Cookie。

        Cookie 是按域生效的，塞成"无域"会让同一个名字重复出现在 Cookie 头里，
        微博的 csrf 校验会因此判非法。所以：
          · 登录凭证落在 .weibo.com（扫码来源域）
          · 同样的凭证复制一份到 .weibo.cn（H5 接口域）
          · XSRF-TOKEN **不复制** —— 它由服务端按域分别下发，
            .m.weibo.cn 那份才是写接口认的
        """
        from requests.cookies import create_cookie
        raw = {k: str(v) for k, v in (raw or {}).items() if v}
        if not raw:
            return
        self.s.cookies.clear()
        for k, v in raw.items():
            self.s.cookies.set_cookie(create_cookie(k, v, domain=".weibo.com", path="/"))
        for k in ("SUB", "SUBP", "SSOLoginState", "ALF", "SCF", "_T_WM",
                  "M_WEIBOCN_PARAMS", "WEIBOCN_FROM", "MLOGIN", "WBPSESS"):
            if raw.get(k):
                self.s.cookies.set_cookie(
                    create_cookie(k, raw[k], domain=".weibo.cn", path="/"))

    def _build_headers(self) -> dict[str, str]:
        base = dict(self.cfg.get("antiban.headers.base", {}) or {})
        out = {}
        for k, v in base.items():
            if isinstance(v, str) and "{fp.language}" in v:
                v = v.replace("{fp.language}", self.fp.get("language", "zh-CN,zh;q=0.9"))
            out[k] = v
        out["User-Agent"] = self.fp["ua"]
        out.pop("Accept-Encoding", None)  # 交给 requests 处理
        return out

    def xsrf_token(self) -> str:
        from urllib.parse import unquote
        return unquote(self.raw_cookie("XSRF-TOKEN") or "")

    # cookie 取值的域优先级：越具体的域越优先，H5 专用域排最前
    COOKIE_DOMAIN_PRIORITY = (".m.weibo.cn", "m.weibo.cn", ".weibo.cn", "weibo.cn",
                              ".weibo.com", "weibo.com", "")

    def raw_cookie(self, name: str) -> str:
        """按名取 cookie 值，按域优先级挑最合适的那个。

        扫码换来的 SUB 在 .weibo.com 域，而写接口在 .weibo.cn 域；
        更关键的是 XSRF-TOKEN 每个域一份，取值取错就是"请求非法"。
        """
        vals: dict[str, str] = {}
        for c in self.s.cookies:
            if c.name == name and c.value:
                vals.setdefault(c.domain or "", c.value)
        for d in self.COOKIE_DOMAIN_PRIORITY:
            if d in vals:
                return vals[d]
        return next(iter(vals.values()), "")

    def all_of(self, name: str) -> list[tuple[str, str]]:
        return [(c.domain, c.value) for c in self.s.cookies if c.name == name]

    def uid(self) -> str:
        return str(self.account.get("uid") or self.raw_cookie("_sina_uid") or "")

    def set_cookie(self, name: str, value: str,
                   domains: tuple[str, ...] = (".weibo.cn", ".weibo.com")) -> None:
        """补 cookie，但**不覆盖**已有域的同名项 —— 覆盖会毁掉服务端下发的配对关系。"""
        from requests.cookies import create_cookie
        have = {(c.name, c.domain) for c in self.s.cookies if c.value}
        for d in domains:
            if (name, d) in have or not value:
                continue
            self.s.cookies.set_cookie(create_cookie(name, value, domain=d, path="/"))

    # 扫码换票只会在 .weibo.com 落 SUB/SUBP/SSOLoginState；
    # m.weibo.cn 的写接口还要 _T_WM 与 XSRF-TOKEN（csrf_token 来源）。
    KEY_COOKIES = ("SUB", "SUBP", "SSOLoginState", "ALF", "SCF",
                   "_T_WM", "XSRF-TOKEN", "M_WEIBOCN_PARAMS", "WEIBOCN_FROM")

    def ensure_m_weibo(self) -> None:
        """访问一次 H5 首页，让服务端下发 _T_WM / XSRF-TOKEN，再做双域同步。

        不做这一步的话，只读接口还能用（SUB 就够），但 /comments/create
        会因为缺 csrf_token 被判 21332/100001。
        """
        try:
            self.request("GET", M_WEIBO + "/", referer=M_WEIBO + "/", allow_retry=True)
        except WeiboError as e:
            log.warning("m.weibo.cn 首页不可达: %s", e)
            _safe.skip('session.py:189', e)
        got = [n for n in self.KEY_COOKIES if self.raw_cookie(n)]
        for n in got:
            self.set_cookie(n, self.raw_cookie(n))
        # m 站有时还要再点一次才会发 _T_WM
        if not self.raw_cookie("_T_WM"):
            try:
                self.request("GET", f"{M_WEIBO}/profile/me", referer=M_WEIBO + "/",
                             allow_retry=False)
            except WeiboError as e:
                safe.skip(__file__, e)
                pass
            for n in self.KEY_COOKIES:
                v = self.raw_cookie(n)
                if v:
                    self.set_cookie(n, v)
        log.info("H5 端 Cookie 就绪: %s", ",".join(
            n for n in self.KEY_COOKIES if self.raw_cookie(n)))

    def is_logged_in(self) -> bool:
        return bool(self.raw_cookie("SUB"))

    # ---------------- 节奏控制 ----------------
    def _pace(self) -> None:
        """请求节流。两种模式，由 rate_limit_rps 决定。

        **串行模式**（rate_limit_rps is None）
            每两个请求之间隔 0.8~2.6s 随机。加锁，防并发时共享
            last_request_at 被同时读到而一起放行 —— 实测并发 8 时
            速率 4.34 req/s，串行只有 0.5 req/s，那 8 倍不是"变快了"，
            是这道闸被绕过了。

        **并发模式**（rate_limit_rps = R）
            令牌桶：所有线程共享一个出口，第 k 个请求排到
            t0 + k/R。这样并发 N 个线程的**总速率**仍受控，
            只是单个请求的等待被摊平，不再是每个都 sleep 1.7s。

        为什么必须分两种：加锁后的串行 pace 会让并发线程排队通过，
        并发就白做了。实测 8 线程 × 120 请求零失败，
        rate_limit_rps 设 3.0（实测 4.34 的 70%）是安全的。
        """
        with self._pace_lock:
            now = time.time()
            rps = self.rate_limit_rps
            if rps and rps > 0:
                if self._next_at < now:
                    self._next_at = now
                wait = self._next_at - now
                self._next_at += 1.0 / rps
            else:
                gap = random.uniform(0.8, 2.6)
                wait = max(0.0, gap - (now - self.last_request_at))
                self.last_request_at = now + wait
        if wait > 0:
            time.sleep(wait)

    # ---------------- 核心请求 ----------------
    def request(self, method: str, url: str, *, referer: str | None = None,
                data: dict | str | None = None, params: dict | None = None,
                extra_headers: dict | None = None, json_body: Any = None,
                files: dict | None = None,
                allow_retry: bool = True) -> requests.Response:
        self._pace()
        h = {}
        if referer:
            h["Referer"] = ascii_url(referer)
        if extra_headers:
            h.update({k: ascii_url(v) if isinstance(v, str) else v
                      for k, v in extra_headers.items()})

        body: Any = data
        if files is not None:
            body = data or None          # multipart：data 原样交给 requests 拼表单
        elif isinstance(data, dict) and not json_body:
            body = urlencode(data)

        attempt = 0
        max_r = self.cfg.get("http.max_retries", 3) if allow_retry else 1
        base = self.cfg.get("http.backoff_base", 4.0)
        jit = self.cfg.get("http.backoff_jitter", 2.5)

        while True:
            attempt += 1
            try:
                RL.take()                      # 跨进程总配额（车道见 WF_LANE）
                self.request_count += 1
                resp = self.s.request(
                    method, url, data=body, params=params, json=json_body,
                    headers=h, files=files,
                    timeout=self.cfg.get("http.timeout", 20),
                )
                if resp.status_code in (403, 418, 429) and attempt <= max_r:
                    RL.note_403()              # 该车道进入冷却，速率减半
                    wait = base * (2 ** (attempt - 1)) + random.uniform(5, 25)
                    log.warning("HTTP %s 限流，退避 %.1fs", resp.status_code, wait)
                    time.sleep(wait)
                    continue
                return resp
            except (requests.ConnectionError, requests.Timeout) as e:
                if attempt > max_r:
                    raise WeiboError(f"网络错误: {e}") from e
                wait = base * (2 ** (attempt - 1)) + random.uniform(0, jit)
                log.warning("请求失败(%s)，%.1fs 后重试 %d/%d", type(e).__name__, wait, attempt, max_r)
                time.sleep(wait)

    def get_json(self, url: str, **kw) -> dict:
        r = self.request("GET", url, **kw)
        try:
            return r.json()
        except ValueError:
            raise WeiboError(f"非 JSON 响应 HTTP {r.status_code}: {r.text[:200]}", r.status_code)

    def post_form(self, url: str, data: dict, **kw) -> dict:
        r = self.request("POST", url, data=data, **kw)
        try:
            return r.json()
        except ValueError:
            raise WeiboError(f"非 JSON 响应 HTTP {r.status_code}: {r.text[:200]}", r.status_code)

    # ---------------- 持久化 ----------------
    def dump_cookies(self) -> dict:
        return requests.utils.dict_from_cookiejar(self.s.cookies)
