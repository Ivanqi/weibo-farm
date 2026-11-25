"""诊断：为什么 103 个页面只解析出 10 条。

打印每页的标签命中情况 + 正文开头，看日报格式到底长什么样。
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import factlib as F


def main() -> None:
    urls = F.list_urls()
    print(f"共 {len(urls)} 个详情链接\n")
    for u in urls[:6]:
        day = re.search(r"/(\d{8})/", u).group(1)
        try:
            html = F._get(u)
        except Exception as e:  # noqa: BLE001
            print(f"{u}  ERR {type(e).__name__}")
            continue
        body = F._clean(html)
        marks = list(F.RE_SECTION.finditer(body))
        title = re.search(r"<title[^>]*>(.{0,60}?)</title>", html, re.S)
        print(f"\n{'=' * 70}\n{u}\n  title={re.sub(r'\s+', ' ', title.group(1)).strip() if title else '?'}")
        print(f"  正文 {len(body)} 字，标签命中 {len(marks)}")
        for m in marks[:5]:
            print(f"    [{m.group(1)}] {m.group(2)[:60]}")
        # 看正文里有没有「辟 谣」这个形态（含空格）
        raw_hits = re.findall(r"辟[ \t\u3000]*谣", body)
        print(f"  「辟谣」各种写法出现 {len(raw_hits)} 次；"
              f"带空格的 {len(re.findall(r'辟[ \t\u3000]+谣', body))} 次")
        # 有点标签的页面才打正文
        if len(marks) >= 2:
            print(f"  正文样例：{body[:300]!r}")
        time.sleep(0.8)


if __name__ == "__main__":
    main()
