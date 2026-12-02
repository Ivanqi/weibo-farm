"""卡片身份证：给每张证据卡一个稳定 uid，并把「这张卡还需要补谁」记在边上。

为什么要这个东西（2026-12-02 用户提）：一张 buzz 卡要跑 15 分钟，时间几乎全花在
「逐个号问主页」上（转发者领域、互动者领域、批次号画像）。卡出了但画像缺，读者只看到
「没核到（0 / 6）」。于是要能：卡先出 → 拿 uid → 事后单独跑一个脚本把画像补上 → 重建卡。

三条约束（踩过的）：
1. **uid 只由「被观察对象」决定**（R1）：`sha1(kind|subject)`，不含抓取时刻、不含参数，
   否则同一个词条今天一个 uid、明天一个，事后补料就对不上了。
2. **边上记录要能重建**：只存 uid 不够，得存「重建这张卡要跑什么命令」，否则补完料
   没人知道怎么重出（今天就是靠翻 bash history）。
3. **缺失=未知，不等于 0**（R7）：`missing()` 返回「缓存里没有」的号，调用方不许把它
   当成「没粉丝 / 没领域」。
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

DIR = Path("data/evidence/.cards")


def uid_of(kind: str, subject: str) -> str:
    """卡片身份证：同一种卡 + 同一个对象 → 永远同一个 uid。"""
    key = "%s|%s" % ((kind or "").strip().lower(), (subject or "").strip())
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _path(uid: str) -> Path:
    return DIR / ("%s.json" % uid)


def save(uid: str, payload: dict) -> Path:
    DIR.mkdir(parents=True, exist_ok=True)
    p = _path(uid)
    data = dict(payload or {})
    data["uid"] = uid
    data["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def load(uid: str) -> dict:
    p = _path(uid)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def all_cards() -> list[dict]:
    if not DIR.exists():
        return []
    out = []
    for p in sorted(DIR.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        d.setdefault("uid", p.stem)
        out.append(d)
    return out


def missing(uids, cache: dict) -> list[str]:
    """哪些号在缓存里「没有画像」。（空领域、ns=0 都算没有。）"""
    out = []
    for u in dict.fromkeys([str(x) for x in (uids or []) if x]):
        r = (cache or {}).get("p:" + u) or (cache or {}).get(u) or {}
        d = (cache or {}).get("d:" + u) or {}
        if not r and not d:
            out.append(u)
            continue
        # 「补过」的标准不是「有过一次请求」，而是**画像有内容**：
        # 领域/昵称/性别/粉丝/属地 任一有值才算补过。
        # 第一版只认领域 → 补完领域就再也补不上性别和粉丝（2026-12-02 卡上「性别 未知 10」）。
        if not (r.get("name") or r.get("gender") or r.get("fans") or d.get("ip")):
            out.append(u)
    return out
