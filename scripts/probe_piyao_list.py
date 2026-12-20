"""找 piyao.org.cn 的列表页 —— 首页只有当天 20 条，要抓历史必须能翻页。

URL 形如 /YYYYMMDD/{32位hash}/c.html，hash 随机不可构造，
所以只能靠列表页把链接喂进来。
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

BASE = (E.base.piyao)

CANDIDATES = [
    "/jrpy/index.htm",
    "/jrpy/index_1.htm",
    "/jrpy/index_2.htm",
    "/bq/index.htm",
    "/bq/index_1.htm",
    "/sq/index.htm",
    "/wlpysl/index.html",
]

RE_DETAIL = re.compile(r"(?:href=\"|href=')([^\"']*?(\d{8})/([0-9a-f]{32})/c\.html)")


def get(path: str) -> tuple[str, int]:
    try:
        r = requests.get(BASE + path, headers={"User-Agent": UA}, timeout=20)
        r.encoding = r.apparent_encoding or "utf-8"
        return r.text, r.status_code
    except Exception as e:  # noqa: BLE001
        return f"__ERR__ {type(e).__name__}", 0


def probe(path: str) -> None:
    html, code = get(path)
    print(f"\n{path}  status={code} len={len(html)}")
    if code != 200:
        return
    m = re.search(r"<title[^>]*>(.{0,80}?)</title>", html, re.S)
    print(f"  title={re.sub(r'\\s+', ' ', m.group(1)).strip() if m else '?'}")

    hits = RE_DETAIL.findall(html)
    days = sorted({h[1] for h in hits})
    print(f"  详情链接 {len(hits)} 条，日期 {len(days)} 个：{days[:6]} ... {days[-3:] if len(days) > 6 else ''}")

    # 翻页入口
    pages = re.findall(r'href="([^"]*(?:index|page)[_-]?\d*\.htm[l]?)"[^>]*>\s*([^<]{0,20})', html)
    if pages:
        seen = set()
        uniq = []
        for u, t in pages:
            if u in seen:
                continue
            seen.add(u)
            uniq.append((u, re.sub(r"\s+", "", t)))
        print(f"  翻页候选 {len(uniq)}：{uniq[:8]}")


if __name__ == "__main__":
    for p in CANDIDATES:
        probe(p)
        time.sleep(1.2)
