"""电商域的商品主键：从长文里把「商品卡」抠出来。

为什么需要它（2026-11-29 实测）：电商带货的关键词（好价 / 百亿补贴 / 领券）只是
**采集入口**，不是分析单元 —— 一个词下 500 条帖、450 个号，各说各的商品，
没有共同主体，所以卡片永远给不出「谁在推哪个东西」。

搜索结果里的正文把链接统一剥成「网页链接」占位符，直接从 `hot_posts.text`
里抓不到任何 URL；但 `statuses/extend?id=<mid>` 返回的长文里，商品卡是实体：

    http://apps.weibo.com/linkcard/2017845002:shop_sc_weibo_110029721752720004018579

`shop_sc_weibo_<数字>` 就是商品卡的 id，同一商品被多个号推时这个 id 相同 ——
于是「同一个商品被几个号在同一分钟发」变成可算的东西。

代价：每帖一次请求。所以只对电商域的帖做，并且有预算上限（见 `scripts/shop_scan.py`）。
"""

from __future__ import annotations
from src.endpoints import E

import html
import re

EXTEND_URL = (E.base.m + '/statuses/extend?id=%s')

# 商品卡：linkcard/<something>:shop_sc_weibo_<id>；也兼容没有前缀的 shop_sc_weibo_<id>
RE_SHOP = re.compile(r"shop_sc_weibo_(\d{6,})")
# 店铺/商品页：item.taobao / detail.tmall / mobile.yangkeduo / item.jd
RE_ITEM = re.compile(
    r"(?:item\.taobao\.com|detail\.tmall\.com|mobile\.yangkeduo\.com|item\.jd\.com"
    r"|u\.jd\.com|xiaohongshu\.com/goods)[^\s\"'<>]{0,80}")

RE_TAG = re.compile(r"<[^>]+>")


def plain(text: str) -> str:
    return html.unescape(RE_TAG.sub("", text or ""))


def shop_of(long_text: str) -> str:
    """从长文里取商品卡 id（取不到返回空串）。"""
    m = RE_SHOP.search(long_text or "")
    return m.group(1) if m else ""


def item_of(long_text: str) -> str:
    """取商品页 URL（有就顺手记下，便于人工复核）。"""
    m = RE_ITEM.search(long_text or "")
    return m.group(0) if m else ""


def fetch(get_json, mid: str) -> dict:
    """抓一条长文，返回 {shop, item, chars}。任何异常都退化成空结果。"""
    try:
        d = get_json(EXTEND_URL % mid) or {}
    except Exception:                                        # noqa: BLE001
        return {"shop": "", "item": "", "chars": 0}
    data = d.get("data") if isinstance(d.get("data"), dict) else {}
    txt = data.get("longTextContent") or ""
    if not txt:
        return {"shop": "", "item": "", "chars": 0}
    # 注意：商品卡 id 在 <a href="..."> 里面 —— 先 plain() 会把 href 一起剥掉，
    # 于是永远取不到（这一版的第一次跑就是这么空手的）。所以原始长文先抠一遍。
    shop = shop_of(txt) or shop_of(plain(txt))
    item = item_of(txt) or item_of(plain(txt))
    return {"shop": shop, "item": item, "chars": len(plain(txt))}
