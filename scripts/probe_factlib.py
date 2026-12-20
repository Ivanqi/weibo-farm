"""探测辟谣站点的结构，看能抓到什么。

要抓的是「断言 + 判定 + 依据」三件套，不是文章正文。
判断标准：能不能从中抽出**一条可做 pattern 匹配的断言**。

三个站：
- piyao.org.cn   中国互联网联合辟谣平台（官方，最权威）
- fact.qq.com    腾讯较真
- kepuchina.cn   科普中国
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

SITES = {
    "piyao": (E.base.piyao + '/'),
    "qq": (E.base.fact_qq + '/'),
    "kepu": (E.base.kepuchina + '/'),
}


def get(url: str, timeout: int = 15) -> tuple[str, int]:
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
        r.encoding = r.apparent_encoding or "utf-8"
        return r.text, r.status_code
    except Exception as e:  # noqa: BLE001
        return f"__ERR__ {type(e).__name__}: {e}", 0


def _title(html: str) -> str:
    m = re.search(r"<title[^>]*>(.{0,80}?)</title>", html, re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else "?"


def probe(name: str, url: str) -> None:
    print(f"\n{'=' * 70}\n{name}  {url}")
    html, code = get(url)
    if html.startswith("__ERR__"):
        print(" ", code, html)
        return
    print(f"  status={code} len={len(html)} title={_title(html)}")

    links = re.findall(r'href="([^"]+)"[^>]*>\s*([^<]{4,60})<', html)
    inner = [(u, re.sub(r"\s+", " ", t).strip()) for u, t in links
             if not u.startswith(("#", "javascript:", "mailto:"))
             and len(re.sub(r"\s+", "", t)) >= 6]
    print(f"  带文字的链接 {len(inner)} 个，前 20：")
    for u, t in inner[:20]:
        print(f"    {t[:36]:<36} {u[:72]}")

    # 找列表页 / 搜索入口
    for kw in ("list", "search", "index", "piyao", "category", "column"):
        hits = [u for u, _ in inner if kw in u.lower()]
        if hits:
            print(f"  [{kw}] {len(hits)} 个：{hits[:4]}")


if __name__ == "__main__":
    for k, u in SITES.items():
        probe(k, u)
        time.sleep(1.5)
