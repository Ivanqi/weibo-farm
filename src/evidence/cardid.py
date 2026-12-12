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


def rows_of(cache: dict, u: str) -> tuple[dict, dict, dict]:
    """一个号的三份画像：`(资料卡 u:, 领域 p:/裸 uid, 明细 d:)`。

    缓存里同时住着三种键（见 `src/evidence/demog.py::key_prof` 的说明），任何
    「这个号补完了吗」的判断都必须同时看这三份，否则会把「已经问到了」当成「缺」。
    """
    c = cache or {}
    return (c.get("u:" + u) or {}, c.get("p:" + u) or c.get(u) or {}, c.get("d:" + u) or {})


def missing(uids, cache: dict) -> list[str]:
    """哪些号在缓存里「一份画像都没有」。

    ## 这里错过一次（2026-12-12，代价：失败队列永远有 18 个号）

    旧版只读 `p:`（领域画像）与 `d:`（明细），**从不读资料卡 `u:`**；而 12-11
    demog 迁库时资料卡的键从 `p:` 改成了 `u:`（`p:` 让给领域画像，R4 键位说明）。
    结果：一个号资料卡问到了（有昵称/性别/粉丝）、领域也核了，只要 detail 的 `ip`
    是空串（明星蓝V 常态），就被判成「缺」→ 每轮 fill 把它记进失败队列 →
    隔天再问一遍 → 还是「缺」→ 队列永远非空，而接口一次都没真的失败过。

    教训与 R2 同源：**「补完了吗」要用「问到了什么」判，不能用别的字段代理。**
    `gone`（账号已注销，接口 `ok:0 这里还没有内容`）也算补过 —— 再问一百次也没有。
    """
    out = []
    for u in dict.fromkeys([str(x) for x in (uids or []) if x]):
        prof, dom, det = rows_of(cache, u)
        if prof.get("gone"):
            continue
        if (prof.get("name") or prof.get("gender") or prof.get("fans") is not None
                or dom.get("top") or dom.get("domains")
                or det.get("ip") or det.get("reg_day") or det.get("birthday")
                or det.get("created_at")):
            continue
        out.append(u)
    return out
