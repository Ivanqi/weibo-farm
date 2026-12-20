"""看辟谣详情页能不能抽出「断言 + 判定 + 依据」。

首页已经确认 piyao.org.cn 的链接形如
    https://www.piyao.org.cn/YYYYMMDD/{32位hash}/c.html
「今日辟谣（2026·11·06）」这种日报一条里含多条辟谣，
「10月辟谣榜」一条里含几十条 —— 这是最省请求的入口。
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

BASE = (E.base.piyao + '/')

PAGES = {
    "今日辟谣": "20261106/c85c827678c846ba99cc41fbf0e90914/c.html",
    "10月辟谣榜": "20261106/f441aa7a279a4e5b8ee9b5aae09ee5d0/c.html",
    "智慧教室": "20261106/dd8841976a664c04b9b9095bbdb94d98/c.html",
}


def get(url: str) -> str:
    r = requests.get(url, headers={"User-Agent": UA}, timeout=20)
    r.encoding = r.apparent_encoding or "utf-8"
    return r.text


def text_of(html: str) -> str:
    """粗暴去标签，只要能看正文结构。"""
    h = re.sub(r"<script.*?</script>", "", html, flags=re.S | re.I)
    h = re.sub(r"<style.*?</style>", "", h, flags=re.S | re.I)
    # 段落之间留空行，方便看块
    h = re.sub(r"</(p|div|h[1-6]|li|tr)>", "\n", h, flags=re.I)
    h = re.sub(r"<br\s*/?>", "\n", h, flags=re.I)
    h = re.sub(r"<[^>]+>", "", h)
    h = h.replace("&nbsp;", " ").replace("&amp;", "&")
    h = re.sub(r"[ \t]+", " ", h)
    h = re.sub(r"\n{3,}", "\n\n", h)
    return h.strip()


def show(name: str, path: str) -> None:
    url = BASE + path
    print(f"\n{'=' * 70}\n{name}\n{url}")
    try:
        html = get(url)
    except Exception as e:  # noqa: BLE001
        print("  ERR", type(e).__name__, e)
        return
    print(f"  len={len(html)}")
    body = text_of(html)
    # 只打正文区（去掉导航头尾）
    i = body.find("今日辟谣")
    if i < 0:
        i = body.find("辟谣榜")
    if i < 0:
        i = 0
    print(body[i:i + 3000])
    time.sleep(1.5)


if __name__ == "__main__":
    for k, v in PAGES.items():
        show(k, v)
