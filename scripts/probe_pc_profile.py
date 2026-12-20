#!/usr/bin/env python
"""用 PC 登录态（weibo.com 的 SUB）读「加入时间 / 生日 / 属地」这三项。

为什么单独一个脚本
------------------
m.weibo.cn 那套接口（`container/getIndex?type=uid`）只给 gender / followers_count /
statuses_count / verified，**不给** created_at（加入时间）、birthday、ip_location。
这三项只在 weibo.com 的 ajax 里有，而 weibo.com 的页面/接口在只有移动端 Cookie 时
一律 302 到 `passport.weibo.com/visitor/visitor`（HTTP 200 的壳）。

所以这里先用 `scripts/login_pc.py` 拿到 `.weibo.com` 的 SUB，再来问这几项。

用法
----
    "$PY" -u -m scripts.probe_pc_profile --check
    "$PY" -u -m scripts.probe_pc_profile 6573835617 1412484181
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.endpoints import E

COOKIE_FILE = ROOT / "data" / "pc_cookies.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")
INFO = (E.base.w + '/ajax/profile/info?uid=%s')
DETAIL = (E.base.w + '/ajax/profile/detail?uid=%s')
CONFIG = (E.base.w + '/ajax/config')  # 未用：它会 6102 判访客，改探 profile/info


def load() -> dict:
    """用**已有的移动端采集号 cookie**，把它挂到 .weibo.com 域上。

    2026-11-25 实测：不需要 PC 扫码。把 accounts.json 里那套
    SUB/SUBP/ALF/_T_WM 按 domain=.weibo.com 设进去，`weibo.com/ajax/profile/*`
    就直接回 JSON（ok=1）。扫码那条路折腾了三轮才发现是多余的。
    """
    import pathlib

    from src.antiban import AccountStore
    from src.config import load as load_cfg

    cfg = load_cfg()
    st = AccountStore(pathlib.Path(cfg["storage"]["accounts_file"]))
    for uid, a in st.accounts.items():
        ck = getattr(a, "cookies", None) or {}
        if ck.get("SUB"):
            return {"cookies": dict(ck), "uid": uid}
    raise SystemExit("accounts.json 里没有带 SUB 的账号，先登录一个")


def session(rec: dict) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Referer": (E.base.w + '/')})
    for k, v in (rec.get("cookies") or {}).items():
        s.cookies.set(k, v, domain=".weibo.com")
    return s


def check(s: requests.Session) -> bool:
    try:
        d = s.get(INFO % "1", timeout=15).json()
    except Exception as e:                             # noqa: BLE001
        print("  ✗ /ajax/config 失败：%s" % type(e).__name__)
        return False
    ok = bool(d.get("ok"))
    u = (d.get("data") or {}).get("user") or {}
    print("  %s weibo.com ok=%s（用 uid=1 的档案探测）" % ("✅" if ok else "✗", d.get("ok")))
    return ok


def one(s: requests.Session, uid: str) -> dict:
    out: dict = {"uid": uid}
    for name, url in (("info", INFO), ("detail", DETAIL)):
        try:
            r = s.get(url % uid, timeout=20)
            j = r.json() if r.text.strip().startswith("{") else {}
        except Exception as e:                         # noqa: BLE001
            out[name] = {"err": "%s: %s" % (type(e).__name__, e)}
            continue
        u = (((j.get("data") or {}).get("user") or {}) if name == "info"
             else (j.get("data") or {}))
        if not isinstance(u, dict):
            u = {}
        out[name] = {
            "ok": j.get("ok"),
            "status": r.status_code,
            "keys": sorted(u.keys())[:26],
            "screen_name": u.get("screen_name"),
            "created_at": u.get("created_at"),
            "birthday": u.get("birthday"),
            "ip_location": u.get("ip_location"),
            "followers": u.get("followers_count"),
            "statuses": u.get("statuses_count"),
            "gender": u.get("gender"),
            "company": u.get("company"),
            "school": (u.get("education") or {}).get("school") if isinstance(u.get("education"), dict) else None,
            "credit": ((u.get("sunshine_credit") or {}).get("level")
                       if isinstance(u.get("sunshine_credit"), dict) else None),
        }
    return out


def _age_months(s: str | None):
    """'2018-06-14 14:20:20' → 多少个月前（用于「新号」判据）。"""
    if not s:
        return None
    try:
        import datetime as _dt

        t = _dt.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")
        return (_dt.datetime.now() - t).days / 30.44
    except Exception:                                  # noqa: BLE001
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("uids", nargs="*", default=[])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    rec = load()
    s = session(rec)
    print("PC Cookie：%d 个（保存于 %s）"
          % (len(rec.get("cookies") or {}), rec.get("at")))
    if not check(s):
        print("  → 登录态无效，重跑 scripts.login_pc")
        return 1
    if a.check or not a.uids:
        return 0

    for uid in a.uids:
        d = one(s, uid)
        info = d.get("info") or {}
        det = d.get("detail") or {}
        cr = det.get("created_at") or info.get("created_at")
        age_m = _age_months(cr)
        print("")
        print("%s  %s" % (uid, info.get("screen_name") or det.get("screen_name") or "?"))
        print("  加入时间   %s%s" % (cr or "（无）",
                                    "（%.1f 个月前）" % age_m if age_m is not None else ""))
        print("  生日       %s" % (det.get("birthday") or "（无）"))
        print("  属地       %s" % (det.get("ip_location") or "（无）"))
        print("  性别 %s · 粉 %s · 帖 %s · 公司 %s · 学校 %s · %s"
              % (info.get("gender"), info.get("followers"), info.get("statuses"),
                 det.get("company") or "-", det.get("school") or "-", det.get("credit") or "-"))
        if a.verbose:
            print("  info.keys   %s" % info.get("keys"))
            print("  detail.keys %s" % det.get("keys"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
