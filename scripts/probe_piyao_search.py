"""找 piyao.org.cn 的站内搜索 —— 抓历史列表页没有翻页（只有 26 条），

那「把事实库从 8 条扩到几千条」就只能靠**查询**而不是**批量下载**：
来一条断言，拿它的关键词去站里搜，搜到了就是有辟谣记录。

新华网 CMS 的通用搜索接口是 so.news.cn，先试这个，再试站内路径。
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

KW = "地震 房屋倒塌"

CANDIDATES = [
    ("so.news.cn", (E.base.so_news + '/getNews?keyword={kw}&curPage=1&sortField=0&searchFields=1&lang=cn')),
    ("so.news.cn-piyao", (E.base.so_news + '/getNews?keyword={kw}&curPage=1&sortField=0&searchFields=1&lang=cn&siteCode=piyao')),
    ("站内 search htm", (E.base.piyao + '/search/index.htm?keyword={kw}')),
    ("站内 search html", (E.base.piyao + '/search/index.html?keyword={kw}')),
    ("站内 sos", (E.base.piyao + '/sousuo/index.htm?keyword={kw}')),
]


def probe(name: str, tpl: str) -> None:
    url = tpl.format(kw=quote(KW))
    print(f"\n{'=' * 70}\n{name}\n{url}")
    try:
        r = requests.get(url, headers={"User-Agent": UA,
                                       "Referer": (E.base.piyao + '/')},
                         timeout=20)
    except Exception as e:  # noqa: BLE001
        print("  ERR", type(e).__name__, e)
        return
    print(f"  status={r.status_code} len={len(r.text)} "
          f"ctype={r.headers.get('content-type', '?')[:40]}")
    body = r.text
    if "json" in (r.headers.get("content-type") or ""):
        try:
            js = r.json()
        except Exception:  # noqa: BLE001
            print("  json 解析失败：", body[:300])
            return
        print("  顶层键：", list(js)[:10] if isinstance(js, dict) else type(js))
        print("  ", json.dumps(js, ensure_ascii=False)[:600])
        return
    # html：看有没有结果列表
    hits = re.findall(r"(\d{8})/([0-9a-f]{32})/c\.html", body)
    print(f"  详情链接 {len(hits)} 条")
    m = re.search(r"<title[^>]*>(.{0,80}?)</title>", body, re.S)
    print(f"  title={re.sub(r'\\s+', ' ', m.group(1)).strip() if m else '?'}")
    if not hits:
        print("  ", re.sub(r"<[^>]+>", " ", body)[:400])


if __name__ == "__main__":
    for n, t in CANDIDATES:
        probe(n, t)
        time.sleep(1.2)
