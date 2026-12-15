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

COLL = "cardid_cards"


def _coll():
    """延迟 import：这个模块被卡渲染链路大量引用，别让 mongo 初始化进 import 期。"""
    from src.mongo_store import MongoStore, as_db, default_db, default_uri
    return as_db(MongoStore(default_uri(), default_db()))[COLL]

def uid_of(kind: str, subject: str) -> str:
    """卡片身份证：同一种卡 + 同一个对象 → 永远同一个 uid。"""
    key = "%s|%s" % ((kind or "").strip().lower(), (subject or "").strip())
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _path(uid: str) -> Path:
    return DIR / ("%s.json" % uid)


def save(uid: str, payload: dict) -> Path:
    data = dict(payload or {})
    data["uid"] = uid
    data["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

     # 1. 优先写入 MongoDB（按 uid 做 upsert）
    try:
        coll = _coll()
        mongo_data = dict(data)
        mongo_data.pop("_id", None)  # replace_one 时不能让 _id 与现有文档冲突
        coll.replace_one({"uid": uid}, mongo_data, upsert=True)
        return None  # 成功写入 MongoDB，不写文件
    except Exception:
        # 2. MongoDB 失败时回退到文件
        pass
    
    # 3. 回退：写本地文件
    DIR.mkdir(parents=True, exist_ok=True)
    p = _path(uid)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def load(uid: str) -> dict:
     # 1. 优先从 MongoDB 读取
    try:
        coll = _coll()
        doc = coll.find_one({"uid": uid})
        if doc:
            doc = dict(doc)
            doc.pop("_id", None)   # ObjectId 不能 JSON 序列化，和文件读取保持一致
            return doc
    except Exception:              # 连接失败/超时/集合不存在等，统一回退
        pass
    
    # 2. MongoDB 没有或出错 → 回退到本地文件
    p = _path(uid)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def all_cards() -> list[dict]:
    """获取所有卡片：MongoDB 优先，本地 JSON 文件作为补充（同名 uid 以 MongoDB 为准）。"""
    out: list[dict] = []
    seen: set[str] = set()

    # 1. 先从 MongoDB 取全部
    try:
        coll = _coll()
        for doc in coll.find({}):
            d = dict(doc)
            d.pop("_id", None)          # ObjectId 不能 JSON 序列化
            uid = d.get("uid")
            if not uid:
                continue
            seen.add(uid)
            out.append(d)
    except Exception:
        # MongoDB 不可用时直接跳过，后面全靠本地文件
        pass

    # 2. 本地文件补充 MongoDB 中不存在的 uid
    if DIR.exists():
        for p in sorted(DIR.glob("*.json")):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            d.setdefault("uid", p.stem)
            uid = d["uid"]
            if uid in seen:
                continue
            seen.add(uid)
            out.append(d)

    return out

def rows_of(cache: dict, u: str) -> tuple[dict, dict, dict]:
    """一个号的三份画像：`(资料卡 u:, 领域 p:/裸 uid, 明细 d:)`。

    缓存里同时住着三种键（见 `src/evidence/demog.py::key_prof` 的说明），任何
    「这个号补完了吗」的判断都必须同时看这三份，否则会把「已经问到了」当成「缺」。
    """
    c = cache or {}
    return (c.get("u:" + u) or {}, c.get("p:" + u) or c.get(u) or {}, c.get("d:" + u) or {})


def missing(uids, cache: dict, need: str = "profile") -> list[str]:
    """哪些号还缺**这张卡要用**的那份画像。

    ## 这里错过两次（2026-12-12，代价：失败队列永远 18 个 + 受众构成永远出不来）

    **第一次**：旧版只读 `p:`（领域画像）与 `d:`（明细），**从不读资料卡 `u:`**；
    12-11 demog 迁库时资料卡的键从 `p:` 改成了 `u:`。于是「资料卡问到了、领域也核了」
    的号，只要 detail 的 `ip` 是空串（明星蓝V 常态）就被判「缺」→ 每轮 fill 记一次失败
    → 隔天再问 → 队列永远非空，而接口一次都没真的失败过。

    **第二次**：改成「三份任一有内容就算补过」又走到另一个极端 —— 「受众构成」
    （`src/evidence/impact.py::audience`）要的是资料卡里的**性别与粉丝**，而领域画像是
    发帖领域、明细是生日/属地，两者都不含这两项。于是「有 `d:` 但没 `u:`」的号被判
    「已补齐」→ 补画像一条请求都不发 → 卡上永远印「12/22 个号有主页属性」，
    还叫用户再跑一次 fill（2026-12-12 用户就是这么被绕进去的）。

    **教训**：「补完了吗」没有唯一答案，取决于**下游要读哪份数据**。
    - `need="profile"`（默认，给卡用）：资料卡 `u:` 问到（`ok` 且有性别/粉丝/昵称）才算；
    - `need="any"`：任一份有内容就算（只求「别再重复问」时用）。

    `gone`（账号已注销）两种口径都算补过 —— 再问一百次也没有。
    """
    level = (need or "profile").lower()
    out = []
    for u in dict.fromkeys([str(x) for x in (uids or []) if x]):
        prof, dom, det = rows_of(cache, u)
        if prof.get("gone"):
            continue
        has_prof = bool(prof.get("ok")) and bool(
            prof.get("gender") or prof.get("fans") is not None or prof.get("name"))
        if level == "any":
            if has_prof or dom.get("top") or dom.get("domains") or det.get("ip") \
                    or det.get("reg_day") or det.get("birthday") or det.get("created_at"):
                continue
        elif has_prof:
            continue
        out.append(u)
    return out
