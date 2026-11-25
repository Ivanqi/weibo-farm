"""扫 PC 站（weibo.com）登录态——为了拿「年龄 / IP 属地 / 加入时间」。

## 为什么需要第二套登录态

`m.weibo.cn` 的 JSON 接口只给 29 个字段，里面**没有** `created_at`（加入时间）、
`birthday`（生日）、`ip_location`（IP 属地）。这三样只出现在 weibo.com 的个人页与
它的 ajax 接口 `weibo.com/ajax/profile/info?uid=<uid>` 里，而那个域用的是另一套
Cookie（`SUB` / `SUBP` / `SSOLoginState`，域是 `.weibo.com`）。

`m.weibo.cn/profile/<uid>` 与 `weibo.com/u/<uid>` 在只有移动端 Cookie 时都会 302 到
`passport.weibo.com/visitor/visitor`（HTTP 200 的壳），所以必须另扫一次。

## 流程（新浪通用扫码登录）

1. `login.sina.com.cn/sso/qrcode/image?entry=miniblog&size=180` → `{qrid, image(base64 PNG)}`
2. 轮询 `login.sina.com.cn/sso/qrcode/check?entry=miniblog&qrid=...`
   - `50114001` 未扫；`50114002` 已扫待确认；`20000000` 成功，返回 `alt`
3. `passport.weibo.com/sso/login?entry=miniblog&source=miniblog&url=...&alt=<alt>`
   跟随跳转，收集 `.weibo.com` 域的 Cookie

产物：`data/pc_cookies.json`（cookie 字典 + 保存时刻 + 登录 uid）。

```bash
"$PY" -m scripts.login_pc --timeout 480        # 出二维码并等待扫码
"$PY" -m scripts.login_pc --check              # 只验现有 PC 登录态
"$PY" -m scripts.login_pc --probe <uid>        # 用现登录态试读一个号的属性
```
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests                                     # noqa: E402

QR_IMG = "https://login.sina.com.cn/sso/qrcode/image?entry=miniblog&size=180&callback=cb"
QR_CHK = "https://login.sina.com.cn/sso/qrcode/check?entry=miniblog&qrid=%s&callback=cb"
SSO = ("https://passport.weibo.com/sso/login?entry=miniblog&source=miniblog"
       "&url=https%%3A%%2F%%2Fweibo.com&alt=%s")
PROFILE = "https://weibo.com/ajax/profile/info?uid=%s"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
COOKIE_FILE = ROOT / "data" / "pc_cookies.json"
QR_FILE = ROOT / "data" / "qr_pc.png"


def _jsonp(txt: str) -> dict:
    """新浪这些接口返回 `cb({...})`，剥掉外层。"""
    t = (txt or "").strip()
    i, j = t.find("("), t.rfind(")")
    if i >= 0 and j > i:
        t = t[i + 1:j]
    try:
        return json.loads(t)
    except Exception:                              # noqa: BLE001
        return {}


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Referer": "https://weibo.com/"})
    return s


def wait_qr(timeout: float = 480.0, poll: float = 2.0) -> dict:
    s = _session()
    r = s.get(QR_IMG, timeout=20)
    d = _jsonp(r.text).get("data") or {}
    qrid, img = d.get("qrid"), d.get("image")
    if not qrid or not img:
        raise RuntimeError("拿不到二维码：%s" % r.text[:120])
    QR_FILE.parent.mkdir(parents=True, exist_ok=True)
    # `image` 实测是**图片 URL**（v2.qr.weibo.cn/inf/gen?...），不是 base64。
    # 早期版本按 base64 解，落了个 173 字节的坏文件（2026-11-24 踩到）。
    if img.startswith("http"):
        blob = s.get(img, timeout=20).content
    else:
        blob = base64.b64decode(img.split(",")[-1])
    QR_FILE.write_bytes(blob)
    print("二维码: %s" % QR_FILE)
    print("请用微博 App 扫描（微信扫不了）…")

    # 二维码有寿命（实测约 4~5 分钟），过期后 check 会返回过期码。
    # 这里按 QR_TTL 自动换一张新的，不必让用户重新喊一遍（2026-11-25 踩到）。
    t0, state, qr_at = time.time(), "", time.time()
    QR_TTL = float(os.environ.get("QR_TTL", "90"))
    while time.time() - t0 < timeout:
        # 到期就换码：重新取 qrid/图片，继续同一轮等待
        if time.time() - qr_at > QR_TTL:
            try:
                r2 = s.get(QR_IMG, timeout=20)
                d2 = _jsonp(r2.text).get("data") or {}
                if d2.get("qrid") and d2.get("image"):
                    qrid, img2 = d2["qrid"], d2["image"]
                    blob2 = (s.get(img2, timeout=20).content if img2.startswith("http")
                             else base64.b64decode(img2.split(",")[-1]))
                    QR_FILE.write_bytes(blob2)
                    qr_at = time.time()
                    print("  二维码已过期，换了一张新的（%s）" % QR_FILE)
            except Exception as e:                 # noqa: BLE001
                print("  换码失败 %s" % type(e).__name__)
        time.sleep(poll)
        try:
            c = _jsonp(s.get(QR_CHK % qrid, timeout=20).text)
        except Exception as e:                     # noqa: BLE001
            print("  轮询失败 %s" % type(e).__name__)
            continue
        code = str(c.get("retcode") or (c.get("data") or {}).get("retcode") or "")
        if code and code != state:
            state = code
            print("  状态 %s（%s）" % (code, {"50114001": "未扫",
                                            "50114002": "已扫，待确认",
                                            "50114003": "过期",
                                            "20000000": "成功"}.get(code, "其它")))
            if code in ("50114003", "50114004"):
                qr_at = 0            # 立刻换码
        if code == "20000000":
            alt = (c.get("data") or {}).get("alt") or ""
            if not alt:
                raise RuntimeError("扫码成功但没拿到 alt")
            return _finish(s, alt)
    raise RuntimeError("等待扫码超时（%.0f 秒）" % timeout)


SINA_SSO = ("https://login.sina.com.cn/sso/login.php?entry=weibo&source=weibo"
            "&retcode=20000000&alt=%s&callback=cb")
# weibo.com 自己的会话要用 alt 再换一次（type=3）。踩过：只拿 sina 的 SUB 时，
# weibo.com 的 ajax 会回 retcode=6102「访客」，profile/info 全是 未登录。
V2_LOGIN = ("https://passport.weibo.com/sso/v2/login?entry=sso&source=login&type=3"
            "&alt=%s&url=https%%3A%%2F%%2Fweibo.com")


def _is_json(r: requests.Response) -> bool:
    return (r.text or "").lstrip().startswith("{")


def _finish(s: requests.Session, alt: str) -> dict:
    """用 alt 换 Cookie（两步都要走）。

    真教训（2026-11-24/25 各一次）：
    1. 二维码来自 login.sina.com.cn，换票入口也要在 sina；拿
       passport.weibo.com/sso/login 是 404。
    2. 只走 sina 那步会拿到 SUB/tgc，但 weibo.com 的 ajax 仍判「访客」
       （retcode=6102）。必须再用 alt 走一次 passport 的 sso/v2/login?type=3，
       weibo.com 才认。
    成功判据不看 cookie 名，看 `weibo.com/ajax/profile/info` 是否回 JSON。
    """
    got: dict[str, dict] = {}

    def _get(name: str, url: str) -> requests.Response | None:
        try:
            r = s.get(url, timeout=20, allow_redirects=True)
        except Exception as e:                     # noqa: BLE001
            got[name] = {"err": type(e).__name__}
            return None
        got[name] = {"status": r.status_code,
                     "json": _is_json(r),
                     "n": len({c.name: c.value for c in s.cookies if c.value}),
                     "url": (r.url or "")[:70]}
        return r

    # ① weibo.com 会话（type=3）
    _get("v2login", V2_LOGIN % alt)
    # ② sina 换票 + 跟着跳转
    r2 = _get("sina", SINA_SSO % alt)
    if r2 is not None:
        j = _jsonp(r2.text)
        jump = str(((j.get("data") or {}).get("url") or ""))
        if jump.startswith("http") and not _is_json(r2):
            pass
        if jump.startswith("http"):
            _get("sina_jump", jump)
    # ③ 兜底
    _get("signin", "https://weibo.com/sso/signin?alt=%s" % alt)

    ck = {c.name: c.value for c in s.cookies if c.value}
    uid = _whoami(s)
    ok = False
    try:
        r = s.get("https://weibo.com/ajax/profile/info?uid=%s" % (uid or "1"), timeout=20)
        ok = _is_json(r)
        got["verify"] = {"status": r.status_code, "json": ok,
                         "head": (r.text or "")[:80]}
    except Exception as e:                         # noqa: BLE001
        got["verify"] = {"err": type(e).__name__}
    if not ok:
        print("  ✗ weibo.com 仍判访客。每步结果：")
        for k, v in got.items():
            print("    %-10s %s" % (k, json.dumps(v, ensure_ascii=False)[:180]))
        print("  当前 cookie：%s" % (",".join(sorted(ck))[:160] or "（空）"))
        if "SUB" not in ck:
            raise RuntimeError("登录后没拿到 SUB")
        print("  （SUB 有了，但 weibo.com 侧未生效——先把 cookie 存下来，后续可重试）")

    rec = {"cookies": ck, "at": time.time(), "uid": uid, "weibo_ok": ok}
    COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
    COOKIE_FILE.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    print("已保存 %s（uid=%s，%d 个 cookie，weibo.com=%s）"
          % (COOKIE_FILE.name, uid, len(ck), "✅" if ok else "✗"))
    return rec


def _whoami(s: requests.Session) -> str | None:
    try:
        d = s.get("https://weibo.com/ajax/setting/getUserInfo", timeout=15).json()
        return str(((d.get("data") or {}).get("user") or {}).get("id") or "") or None
    except Exception:                              # noqa: BLE001
        return None


def load_cookies() -> dict:
    try:
        return json.loads(COOKIE_FILE.read_text(encoding="utf-8"))
    except Exception:                              # noqa: BLE001
        return {}


def session_from_file() -> requests.Session | None:
    rec = load_cookies()
    if not rec.get("cookies"):
        return None
    s = _session()
    s.cookies.update({k: v for k, v in rec["cookies"].items() if v})
    return s


def check() -> int:
    s = session_from_file()
    if not s:
        print("还没有 PC 登录态：先跑 `--timeout 480` 扫码")
        return 2
    rec = load_cookies()
    age = (time.time() - float(rec.get("at") or 0)) / 86400
    r = s.get("https://weibo.com/ajax/setting/getUserInfo", timeout=15)
    ok = r.status_code == 200 and '"ok":1' in r.text.replace(" ", "")
    print("PC 登录态：%s · uid=%s · 已存 %.1f 天" % ("有效" if ok else "可能失效",
                                                rec.get("uid"), age))
    return 0 if ok else 1


def probe(uid: str) -> int:
    s = session_from_file()
    if not s:
        print("没有 PC 登录态")
        return 2
    r = s.get(PROFILE % uid, timeout=20)
    try:
        d = r.json()
    except Exception:                              # noqa: BLE001
        print("HTTP %s 非 JSON：%s" % (r.status_code, r.text[:120]))
        return 1
    u = ((d.get("data") or {}).get("user")) or {}
    keys = ["screen_name", "gender", "followers_count", "statuses_count",
            "created_at", "birthday", "ip_location", "location", "verified",
            "verified_reason", "description"]
    print("HTTP %s ok=%s" % (r.status_code, d.get("ok")))
    for k in keys:
        if k in u:
            print("  %-16s %s" % (k, u.get(k)))
    if not u:
        print("  （没有 user 字段，可能是登录态不对）")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PC 站（weibo.com）扫码登录")
    ap.add_argument("--timeout", type=float, default=0, help="扫码等待秒数（>0 才会出二维码）")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--probe", default="")
    a = ap.parse_args(argv)
    if a.check:
        return check()
    if a.probe:
        return probe(a.probe)
    if a.timeout <= 0:
        ap.print_help()
        return 0
    wait_qr(a.timeout)
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
