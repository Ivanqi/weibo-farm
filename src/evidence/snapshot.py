"""卡片样本快照（2026-12-10）。

**为什么需要它**：卡是渲染完就丢数据的快照。于是 `bash mongo.sh fill` 补完画像，
卡上的「受众构成 / 转发者画像」不会变 —— 除非重建；而重建会**重抓样本**，
新样本的人又不在缓存里（实测 `属性号 0`，四段被整段跳过）。

快照把「这张卡当时看到的样本」随卡存下来（隐藏注释，md 渲染不显示），
之后 fill 补完缓存 → `card_fill --render-only` 从快照重算，**不重抓**。

纪律：
- 只存渲染需要的字段（不是整条微博），单卡控制在 ~200KB 内；
- 快照缺失时**明确报错**，不静默降级成「重抓一遍」（R2/R18）。
"""

from __future__ import annotations

import json
import re
from typing import Any

MARK = "<!-- snap:"
RE_SNAP = re.compile(r"<!--\s*snap:(.*?)\s*-->\s*$", re.S | re.M)

# 渲染真正用到的字段（多了会撑爆卡，少了重渲染会缺数据）
KEEP = ("mid", "uid", "name", "followers", "likes", "reposts", "comments",
        "when", "when_ts", "text", "tags", "pic_num")

MAX_TEXT = 600
MAX_ROWS = 400


def _trim(row: dict) -> dict:
    out: dict[str, Any] = {}
    for k in KEEP:
        if k in row and row[k] is not None:
            v = row[k]
            if k == "text":
                v = str(v)[:MAX_TEXT]
            out[k] = v
    return out


def dump(rows: list[dict], extra: dict | None = None) -> str:
    """把样本压成一行隐藏注释（JSON 单行，避免 markdown 解析）。"""
    snap = {"v": 1, "rows": [_trim(r) for r in (rows or [])[:MAX_ROWS]]}
    if extra:
        snap.update({k: v for k, v in extra.items() if k not in ("rows", "v")})
    return "%s%s -->" % (MARK, json.dumps(snap, ensure_ascii=False, separators=(",", ":")))


def load(md: str) -> dict | None:
    m = RE_SNAP.search(md or "")
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:                     # noqa: BLE001
        return None


def strip(md: str) -> str:
    """去掉快照行（重写卡时用）。"""
    return RE_SNAP.sub("", md or "").rstrip() + "\n"
