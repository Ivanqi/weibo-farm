"""探测：@微博辟谣 的博文里，能不能拿到「被辟的原帖作者」。

种子池的质量取决于这个：如果能从辟谣帖里直接拿到造谣者的 uid，种子就是白捡的；
如果拿不到，就得反过来用「被辟的说法」当关键词去搜原帖，成本高一个数量级。

这个脚本只回答一个问题：辟谣帖里到底有什么。
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session

RE_AT = re.compile(r"@([\u4e00-\u9fa5A-Za-z0-9_\-]{1,20})")
RE_TOPIC = re.compile(r"#([^#\s]{2,40})#")
RE_QUOTED = re.compile(r"[“\"「《]([^”\"」》]{6,80})[”\"」》]")


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    print("=" * 70)
    print("1. 找 @微博辟谣 的 uid")
    print("=" * 70)
    uid = ""
    mbs = client.search("微博辟谣", 1)
    for mb in mbs[:12]:
        u = mb.get("user") or {}
        name = u.get("screen_name") or ""
        if "辟谣" in name:
            print(f"  {name}  uid={u.get('id')}  认证={u.get('verified_type')} "
                  f"粉丝={u.get('followers_count')}")
            if not uid and name.strip() in ("微博辟谣", "微博辟谣官方"):
                uid = str(u.get("id"))
    if not uid:
        for mb in mbs[:12]:
            u = mb.get("user") or {}
            if "辟谣" in (u.get("screen_name") or ""):
                uid = str(u.get("id"))
                break
    print(f"  → 选用 uid={uid or '(没找到)'}")
    time.sleep(1.5)

    print()
    print("=" * 70)
    print("2. 拉它的时间线，看每条里有什么")
    print("=" * 70)
    samples = []
    if uid:
        for page in (1, 2, 3):
            got = client.user_timeline(uid, page)
            if not got:
                break
            samples.extend(got)
            print(f"  page {page}: {len(got)} 条")
            time.sleep(1.5)
    else:
        # 退路：用话题流
        got = client.search("#微博辟谣#", 1)
        samples.extend(got)
        print(f"  话题流: {len(got)} 条")

    print(f"\n合计 {len(samples)} 条。逐条看结构：\n")
    stat = {"has_retweeted": 0, "has_at": 0, "has_topic": 0, "has_quote": 0,
            "has_long": 0, "has_pic": 0}
    for i, mb in enumerate(samples[:25], 1):
        raw = mb.get("text") or ""
        clean = re.sub(r"<[^>]+>", "", raw)
        rt = mb.get("retweeted_status")
        ats = RE_AT.findall(clean)
        topics = RE_TOPIC.findall(clean)
        quotes = RE_QUOTED.findall(clean)
        pics = mb.get("pics") or []
        is_long = bool(mb.get("isLongText") or mb.get("longText"))

        stat["has_retweeted"] += 1 if rt else 0
        stat["has_at"] += 1 if ats else 0
        stat["has_topic"] += 1 if topics else 0
        stat["has_quote"] += 1 if quotes else 0
        stat["has_long"] += 1 if is_long else 0
        stat["has_pic"] += 1 if pics else 0

        u = (rt or {}).get("user") or {}
        print(f"[{i:>2}] {(mb.get('created_at') or '')[:19]}")
        print(f"     正文 {clean[:70]}")
        if ats:
            print(f"     @提到：{'、'.join('@'+a for a in ats[:5])}")
        if topics:
            print(f"     #话题#：{'、'.join('#'+t+'#' for t in topics[:3])}")
        if quotes:
            print(f"     引号：{quotes[0][:40]}")
        if rt:
            print(f"     ★ 转发了 @{u.get('screen_name')}（uid={u.get('id')}）: "
                  f"{re.sub(r'<[^>]+>', '', rt.get('text') or '')[:50]}")
        if pics:
            print(f"     图 {len(pics)} 张")

    print()
    print("=" * 70)
    print("3. 统计")
    print("=" * 70)
    n = min(25, len(samples)) or 1
    for k, v in stat.items():
        print(f"  {k:<16} {v}/{n}  ({v/n:.0%})")

    out = cfg.path("data/probe_piyao.json")
    out.write_text(json.dumps(
        [{"mid": str(mb.get("id")), "when": mb.get("created_at"),
          "text": re.sub(r"<[^>]+>", "", mb.get("text") or "")[:400],
          "uid": ((mb.get("user") or {}).get("id")),
          "name": ((mb.get("user") or {}).get("screen_name")),
          "rt_uid": ((mb.get("retweeted_status") or {}).get("user") or {}).get("id"),
          "rt_name": ((mb.get("retweeted_status") or {}).get("user") or {}).get("screen_name"),
          } for mb in samples], ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
