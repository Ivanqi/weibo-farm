# -*- coding: utf-8 -*-
"""只读缓存版的领域画像：`src/domain_profile.py` 的零请求外壳。

为什么要这个：buzz / claim / spam 三张卡里的「转发者画像」「互动者画像」「批次号画像」
都靠现抓主页（`demog`）与领域（`domain_profile`）补料，而卡片生成时不应该再发几百个请求
（card 车道 0.136 qps，一次卡 5~10 分钟，够了）。所以这里只读 `data/.demog_cache.json`
里已经核过的 `p:<uid>` 条目，没核到的就老实写「没核到」——不编、不猜、不在出卡时抓。

写入侧仍然走 `src.domain_profile.verify()`（在 `cards_watch` 的补料任务里跑）。
"""
from __future__ import annotations

import json
from pathlib import Path

from src import domain_profile as DP

ROOT = Path(__file__).resolve().parents[2]
# `domain_profile.verify()` 把结果并进 `demog` 的同一份缓存（`data/vet/demog.json`），
# 键 `p:<uid>`；**不是** `data/.demog_cache.json`（那个文件从来没被创建过，第一次踩空）。
CACHE = ROOT / "data" / "vet" / "demog.json"


def load(cache: dict | None = None) -> dict:
    if cache is not None:
        return cache
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        return {}


# 领域 → 「这是个什么号」。用户要的不是「科技 3 个」，而是
# 「这批转发的是带货号、股评号还是饭圈号」—— 那才是「谁在团建」。
ACCT_OF = {
    "电商带货": "带货号", "商业": "带货/营销号", "金融": "股评/财经号",
    "娱乐": "饭圈/娱乐号", "科技": "数码/科技号", "时政": "时政号",
    "经济": "财经号", "民生": "民生号", "文化": "文化号", "历史": "历史号",
    "影视控评": "影视营销号", "游戏营销": "游戏推广号",
}


def acct_of(p: dict) -> str:
    """单个号的账号类型（按主领域映射）；没有画像返回空串。"""
    if not p:
        return ""
    top = p.get("top") or ""
    return ACCT_OF.get(top, top or "")


def one(cache: dict, uid: str) -> dict | None:
    """单个号的领域画像（只读缓存）；没有就 None。"""
    uid = str(uid or "")
    if not uid:
        return None
    p = cache.get("p:" + uid) or cache.get(uid)
    if not isinstance(p, dict) or not p.get("n"):
        return None
    return p


def combine(cache: dict, uids, cap: int = 60) -> dict:
    """把一批号的领域画像合成一张表：`{n, n_total, domains, top, back}`。

    `back` 是「命中的号里，主领域与本议题词无关的比例」——调用方决定要不要用它。
    """
    uids = [str(u) for u in uids if u][:cap]
    doms: dict[str, int] = {}
    top: dict[str, int] = {}
    n = 0
    for u in uids:
        p = one(cache, u)
        if not p:
            continue
        n += 1
        for k, v in (p.get("domains") or {}).items():
            doms[k] = doms.get(k, 0) + int(v)
        tk = p.get("top") or ""
        if tk:
            top[tk] = top.get(tk, 0) + 1
    return {"n": n, "n_total": len(uids), "domains": doms, "top": top}


def lines(p: dict, label: str = "这批号") -> list[str]:
    """渲染行。没核到就明写「没核到（0 / N）」，不印空表。"""
    if not p or not p.get("n"):
        return ["| 平时发什么（领域） | 没核到（0 / %d 个号，缓存里没有） |"
                % (p.get("n_total") if p else 0)]
    out = DP.lines(p, label)
    # DP.lines 的最后一行是「说明」，这里换成更精确的口径句
    out = [x for x in out if not x.startswith("| 说明 |")]
    out.append("| 口径 | 按「他最近发的 10 条博文」归领域（`src.buckets`），"
               "只读缓存、出卡时不发请求；点赞列表接口不公开，所以没有「他关注什么」 |")
    return out
