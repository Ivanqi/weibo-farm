"""账号画像 + 可疑度：判断「推靶子词的这几个号」是不是水军。

## 为什么需要

`mongo.sh seed` 能看出「谁先把靶子词带进来」，但说不出这几个号是不是可疑。
判断有组织传播，最硬的一条证据是**账号本身**：

    新号 + 零粉 + 高频发文 + 无简介  → 养号/水军
    老号 + 粉丝稳定 + 发文克制      → 真人

## 能拿到什么、拿不到什么

`m.weibo.cn/api/container/getIndex?type=uid` 返回：粉丝数、关注数、发博数、
认证状态、简介、性别。**`created_at` 这个接口给的是 None**（试过），
所以「注册时长」拿不到 —— 用「发博数 ÷ 粉丝数」这种比值替代：
粉丝 100 却发了 2000 条，比「注册 3 天」更能说明问题。

## 可疑度（0~5）

    +2.0  发博数 / max(粉丝,10) > 20   发得多、没人关注（养号特征）
    +1.5  粉丝 < 50
    +1.0  未认证 且 发博 > 3000 且 粉丝 < 500
    +0.5  简介为空
    -1.0  已认证（媒体/机构/大V）

≥2.5 判「可疑」，1.5~2.5 判「偏低」，其余「正常」。
这是一个**筛人**的分数，不是证据 —— 最终结论要人看这条号在说什么。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

CACHE_TTL = 7 * 86400


def _session():
    from src.antiban import AccountStore
    from src.config import load
    from src.session import Session

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    s = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                      "fingerprint": st.fingerprint})
    s.ensure_m_weibo()
    return s


def fetch(uid: str, sess=None, db: MongoStore | None = None) -> dict:
    """取账号画像（带 7 天缓存）。失败返回 {}。"""
    db = db or MongoStore(default_uri(), default_db())
    row = db.client["monitor"]["users"].find_one({"uid": str(uid)}) or {}
    if row and time.time() - (row.get("fetched_at") or 0) < CACHE_TTL:
        return row.get("profile") or {}

    sess = sess or _session()
    try:
        d = sess.get_json("https://m.weibo.cn/api/container/getIndex"
                          "?type=uid&value=%s" % uid) or {}
        ui = ((d.get("data") or {}).get("userInfo")) or {}
        if not ui:
            return {}
        prof = {
            "name": ui.get("screen_name") or "",
            "followers": int(ui.get("followers_count") or 0),
            "following": int(ui.get("follow_count") or 0),
            "posts": int(ui.get("statuses_count") or 0),
            "verified": bool(ui.get("verified")),
            "desc": (ui.get("description") or "")[:60],
        }
    except Exception:                                  # noqa: BLE001
        return {}
    db.client["monitor"]["users"].update_one(
        {"uid": str(uid)},
        {"$set": {"uid": str(uid), "profile": prof, "fetched_at": time.time()}},
        upsert=True)
    return prof


def suspicion(prof: dict) -> tuple[float, str, list[str]]:
    """返回 (分数, 档位, 理由列表)。"""
    if not prof:
        return 0.0, "未知", []
    why, score = [], 0.0
    f = max(1, prof.get("followers") or 0)
    posts = prof.get("posts") or 0
    ratio = posts / max(10, f)
    if ratio > 20:
        score += 2.0
        why.append("发博 %d / 粉丝 %d（%.0f 倍）" % (posts, f, ratio))
    if f < 50:
        score += 1.5
        why.append("粉丝 %d" % f)
    if not prof.get("verified") and posts > 3000 and f < 500:
        score += 1.0
        why.append("高频低影响（未认证）")
    if not (prof.get("desc") or "").strip():
        score += 0.5
        why.append("无简介")
    if prof.get("verified"):
        score -= 1.0
        why.append("已认证")
    level = ("可疑" if score >= 2.5 else "偏低" if score >= 1.5 else "正常")
    return round(score, 1), level, why
