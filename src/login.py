"""账号接管：扫码登录 / Cookie 导入 / 登录态校验。

三条路径，按可靠性排序：

  A. Cookie 导入（最可靠）
     手机微博 App 或浏览器登录 m.weibo.cn，复制整条 Cookie 字符串。
     需要的关键字段：SUB、SUBP、XSRF-TOKEN、_T_WM（有就带上）。

  B. 扫码登录（自动）
     login.sina.com.cn 的 qrcode 接口：拿 qrid + 二维码图 → 手机微博扫 →
     轮询 retcode → 访问 alt 换票 → 落到 m.weibo.cn 拿登录态。

  C. 手动浏览器登录 + 导出
     用 --cookie-from-file 指向一个 Netscape cookies.txt（浏览器插件导出）。
"""
from __future__ import annotations
from src.endpoints import E

import base64
import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import urlencode

import requests

from .antiban import AccountStore
from .client import WeiboClient
from .session import M_WEIBO, PASSPORT, Session
from src import safe

log = logging.getLogger("wf.login")

SINA_SSO = (E.base.login_sina)
QR_API = (E.base.passport + '/sso/v2')   # 实测可用端点（sso/qrcode/image 返回空）
UA_PC = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

REQUIRED_COOKIES = ("SUB",)


# ------------------------------------------------------------------ 解析
def parse_cookie_string(raw: str) -> dict[str, str]:
    """把 'a=1; b=2' 或浏览器复制的多行文本解析成 dict。"""
    out: dict[str, str] = {}
    raw = (raw or "").strip()
    if not raw:
        return out
    # 去掉可能的 "Cookie:" 前缀与换行
    raw = re.sub(r"^\s*cookie\s*:\s*", "", raw, flags=re.I)
    for part in re.split(r"[;\n]+", raw):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip().strip('"')
        if k:
            out[k] = v
    return out


def parse_netscape_cookies(path: Path) -> dict[str, str]:
    """解析浏览器导出的 Netscape cookies.txt。"""
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        f = line.split("\t")
        if len(f) >= 7 and ("weibo" in f[0] or f[0].startswith(".")):
            out[f[5]] = f[6]
    return out


# ------------------------------------------------------------------ 扫码
class QRLogin:
    """新浪通行证扫码登录。"""

    def __init__(self, proxy: str | None = None):
        self.s = requests.Session()
        self.s.headers.update({
            "User-Agent": UA_PC,
            "Accept": "application/json, text/plain, */*",
            "Referer": (E.base.w + '/'),
        })
        if proxy:
            self.s.proxies = {"http": proxy, "https": proxy}
        self.qrid: str = ""

    def fetch_qr(self) -> tuple[str, bytes]:
        """返回 (qrid, png_bytes)。

        实测：login.sina.com.cn/sso/qrcode/image 返回空 body，
        真正的端点是 passport.weibo.com/sso/v2/qrcode/image，
        且 data.image 是一个图片 URL（v2.qr.weibo.cn），需要再拉一次。
        """
        ts = int(time.time() * 1000)
        url = f"{QR_API}/qrcode/image?entry=miniblog&size=250&_={ts}"
        r = self.s.get(url, timeout=20)
        j = r.json()
        data = j.get("data") or {}
        qrid = data.get("qrid")
        img = data.get("image") or ""
        if not qrid or not img:
            raise RuntimeError(f"取二维码失败: {r.text[:200]}")
        self.qrid = qrid

        if img.startswith("//"):
            img = "https:" + img
        if img.startswith("http"):
            rg = self.s.get(img, timeout=20)
            if rg.status_code != 200 or not rg.content:
                raise RuntimeError(f"下载二维码图片失败: HTTP {rg.status_code}")
            png = rg.content
        else:
            png = base64.b64decode(img.split(",", 1)[-1])
        return qrid, png

    def poll(self, qrid: str | None = None) -> tuple[str, dict]:
        """返回 (state, payload)。state ∈ waiting/scanned/ok/expired"""
        qrid = qrid or self.qrid
        ts = int(time.time() * 1000)
        url = f"{QR_API}/qrcode/check?entry=miniblog&qrid={qrid}&_={ts}"
        j = self.s.get(url, timeout=20).json()
        rc = str(j.get("retcode", ""))
        # 实测语义：50114001 未使用 / 50114002 待确认 / 20000000 成功
        if rc == "20000000":
            return "ok", j
        if rc in ("50114002", "50114004"):
            return "scanned", j
        if rc == "50114001":
            return "waiting", j
        if rc in ("50114003", "50114000"):
            return "expired", j
        msg = str(j.get("msg", ""))
        if "扫描" in msg:
            return "scanned", j
        if "超时" in msg or "失效" in msg or "过期" in msg:
            return "expired", j
        return "waiting", j

    def complete(self, payload: dict) -> Session:
        """用 alt/url 换票，最终落到 m.weibo.cn 的登录态。"""
        data = payload.get("data") or {}
        alt = data.get("alt") or data.get("url")
        if not alt:
            raise RuntimeError(f"扫码结果缺少跳转地址: {payload}")
        # 跟随跳转链，让 weibo.com 下发 SUB/SUBP
        r = self.s.get(alt, timeout=25, allow_redirects=True)
        log.info("换票跳转链: %s",
                 " → ".join(f"{h.status_code} {h.url}" for h in r.history[-3:])
                 + f" → {r.url}")
        cookies = requests.utils.dict_from_cookiejar(self.s.cookies)
        if not cookies.get("SUB"):
            # 有时需要再访问一次主站才会下发
            self.s.get((E.base.w + '/'), timeout=20)
            cookies = requests.utils.dict_from_cookiejar(self.s.cookies)
        if not cookies.get("SUB"):
            raise RuntimeError("换票成功但没拿到 SUB，扫码可能未真正确认")
        if CFG_SINGLETON is None:
            raise RuntimeError("配置未注入：先调用 login.set_cfg(cfg)")
        # 票据先落盘，后面无论哪一步失败都不丢
        _backup_cookies(CFG_SINGLETON, cookies, "qr")
        return self._wrap(cookies)

    def _wrap(self, cookies: dict) -> Session:
        if CFG_SINGLETON is None:
            raise RuntimeError("配置未注入：先调用 login.set_cfg(cfg)")
        sess = Session(CFG_SINGLETON, {"uid": "", "cookies": cookies, "fingerprint": {}})
        sess.ensure_m_weibo()
        return sess


CFG_SINGLETON = None  # 由 cli 注入


def set_cfg(cfg) -> None:
    global CFG_SINGLETON
    CFG_SINGLETON = cfg


# ------------------------------------------------------------------ 接管
def _backup_cookies(cfg, cookies: dict, tag: str = "") -> Path:
    """票据备份：失败排查和手动重放都要靠它，绝不让换来的 Cookie 随进程蒸发。"""
    p = cfg.path("data/last_cookies.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"ts": int(time.time()), "tag": tag, "cookies": cookies},
                            ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        p.chmod(0o600)
    except Exception as e:
        safe.skip(__file__, e)
        pass
    return p


def import_cookie(cfg, store: AccountStore, uid: str = "", cookies: dict | None = None,
                  nickname: str = "", tier_hint: str | None = None) -> dict:
    """把一份 Cookie 落到账号池，并立刻做登录态自检。"""
    cookies = dict(cookies or {})
    if not cookies.get("SUB"):
        raise RuntimeError("Cookie 里没有 SUB，等于没登录")
    bk = _backup_cookies(cfg, cookies, "import")

    sess = Session(cfg, {"uid": uid or "", "cookies": cookies, "fingerprint": {}})
    sess.ensure_m_weibo()
    cli = WeiboClient(sess)
    ok, msg = cli.health_check()
    if not ok:
        raise RuntimeError(f"Cookie 无效: {msg}（票据已备份到 {bk}）")

    real_uid = cli.uid
    name = nickname
    if not name:
        m = re.search(r"ok:\s*(.+?)\s*\(uid=", msg)
        name = (m.group(1) if m else "") or real_uid

    st = store.add(real_uid, cookies=sess.dump_cookies(), fingerprint=sess.fp,
                   nickname=name)
    # 账号年龄未知 → 保守按新号处理（配额最低），跑两天看表现再提级
    if tier_hint:
        st.tier = tier_hint
    store.save()
    log.info("账号 %s 接管成功：%s", real_uid, st.nickname)
    return {"uid": st.uid, "nickname": st.nickname, "tier": st.tier,
            "health": st.health, "fingerprint": sess.fp}


def verify_all(cfg, store: AccountStore) -> list[dict]:
    """批量校验账号池登录态。"""
    out = []
    for st in store.accounts.values():
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        sess.ensure_m_weibo()
        ok, msg = WeiboClient(sess).health_check()
        if ok:
            st.cookies = sess.dump_cookies()
            st.archived = False
        else:
            log.warning("[%s] 校验失败: %s", st.uid, msg)
        out.append({"uid": st.uid, "nickname": st.nickname, "ok": ok, "msg": msg})
    store.save()
    return out


def wait_qr(cfg, proxy: str | None = None, timeout: int = 200) -> dict:
    """完整扫码流程，返回 cookies。二维码 PNG 存到 data/qr_login.png。"""
    q = QRLogin(proxy)
    qrid, png = q.fetch_qr()
    p = cfg.path("data/qr_login.png")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(png)
    log.info("二维码已保存: %s （用手机微博扫，%d 秒内有效）", p, timeout)

    deadline = time.time() + timeout
    state = "waiting"
    while time.time() < deadline:
        time.sleep(2.5)
        state, payload = q.poll(qrid)
        if state == "ok":
            sess = q.complete(payload)
            return sess.dump_cookies()
        if state == "expired":
            raise RuntimeError("二维码已过期，请重跑")
        if state == "scanned":
            log.info("已扫码，等待手机端确认…")
    raise RuntimeError(f"扫码超时（最后状态: {state}）")
