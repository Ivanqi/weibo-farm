"""事件 ID：把「一堆说法」压回「一件事」（2026-12-10）。

为什么需要它
------------
实体层的出现，是因为榜单把一件事切成了几百个词条：同一起案子在我们库里有
`遇害华人厨师每天工作11小时`、`纽约市长就华人厨师遇袭身亡表态`、
`纽约华人社区已为梁杰才募集300万元` 等 267 个词条。按词条统计，读者永远
看到「十几个不相干的热搜」；按**实体**统计又会把「梁杰财遇袭」和「梁杰财案
嫌犯保释」算成同一件事的两个侧面（它们确实相关，但不是同一条进展）。

所以需要中间那一层：**实体 + 动作 + 时间窗 = 一件事的一轮**。
键长这样：`e:<sha1(实体|动作|首日)[:12]>`。

三条设计约束（都不是我拍的，是踩出来的）
------------------------------------------
1. **不做滑窗聚类键**。`events._key` 是把整句归一化当键，`eventfamily` 是把标题
   n-gram 当键 —— 两者都要求「措辞相近」。而同一件事的不同进展措辞必然不同
   （「遇袭身亡」→「嫌犯被捕」→「社区募捐」），拿文本相似度做键会碎成 N 簇。
   这里只用两个**结构位**：实体、动作。
2. **动作用固定词表，不用模型**。全库没有「动作」的人工标签，训不出可靠分类器
   （同 `src/moral.py` 的处境）；词表的好处是每条判定都能说清「命中了哪个词」，
   可以人工复核，坏处是漏词 —— 漏了就落进 `其它`，看得见。
3. **时间窗是「轮次」不是「桶」**。固定切桶（比如按 72 小时整除）会在桶边界把
   同一件事劈成两半；滚动窗口又不能当键（键会随时间变）。所以：同一 (实体, 动作)
   在 `GAP_H` 小时内有过帖 → 续进那一轮；断了 `GAP_H` 小时 → 开新轮次。
   这与 `src/attribution.py` 把「同一门生意」按 seed 分轮次是同一个思路。

未覆盖的（写在这里，免得以后当成 bug）
--------------------------------------
- 同一个实体、同一个动作，但同时是两件独立的事（比如同一家公司两次召回），
  若两次间隔小于 `GAP_H` 会被并成一件事。要分开必须读商品名/型号，本模块不做。
- 实体来源目前是榜单标签剥出的主体（`src/subject_extract.py`），没有实体消歧
  （「梁杰财 / 梁杰才」是两个人）。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import time

COLL = "event_ids"
GAP_H = 72.0          # 同一（实体, 动作）在多少小时内算同一轮
MAX_ACTIONS = 3       # 一条帖最多挂几个动作（长文会同时提到身亡+判决+募捐）
OTHER = "其它"        # 一条动作都没命中的兜底（看得见地漏，而不是静默丢）

# 动作词表：**按事件严重度排序**（同一条帖命中多个时，先留前几个）。
# 每条都要能被人工复核，所以写成 (动作名, 正则) 的字面表，不做同义扩展。
ACTIONS: tuple[tuple[str, re.Pattern], ...] = (
    ("身亡", re.compile(r"身亡|死亡|遇害|去世|离世|丧生|不治|遗体|尸检|自杀|跳楼")),
    ("受伤", re.compile(r"受伤|重伤|轻伤|烫伤|烧伤|昏迷|送医|抢救|住院")),
    ("事故", re.compile(r"事故|起火|爆燃|爆炸|坠楼|坍塌|翻车|追尾|坠机|沉船|触电|溺水")),
    ("中毒", re.compile(r"中毒|有害|超标|检出|致癌|甲醛|重金属|农药残留")),
    ("被捕", re.compile(r"逮捕|被捕|刑拘|拘留|抓获|落网|缉拿|通缉|自首")),
    ("起诉", re.compile(r"起诉|公诉|指控|立案|诉讼|开庭|审理|受审|检方")),
    ("判决", re.compile(r"判刑|获刑|宣判|判决|量刑|无期|死刑|缓刑|定罪|认罪|保释")),
    ("处罚", re.compile(r"罚款|处罚|通报批评|约谈|停业|吊销|行政拘留|处分|问责")),
    ("募款", re.compile(r"募款|募捐|筹款|捐款|集资|众筹|募集")),
    ("召回", re.compile(r"召回|下架|停售|退款|退货|赔偿|赔付|整改")),
    ("涨价", re.compile(r"涨价|上调|提高价格|涨幅|提价")),
    ("降价", re.compile(r"降价|下调|跳水|暴跌|大跌|价格战|降幅")),
    ("上市", re.compile(r"上市|开售|首发|量产|发布新|上线|开播|定档")),
    ("辞职", re.compile(r"辞职|离职|免职|落马|被查|停职|换人|卸任|退休")),
    ("回应", re.compile(r"回应|通报|声明|辟谣|澄清|道歉|否认|解释|发声|致歉")),
    ("讨论", re.compile(r"热议|刷屏|吵翻|争议|讨论|质疑|反转|破防|泪目|出圈")),
)

_RE_TAG = re.compile(r"#([^#\n]{2,40})#")


# 「同一件事的侧面」：这些词一出现就说明前面才是主体（人的关系、案件的环节、
# 事件的产物）。不切掉的话，`梁杰财的妻子没在广东` 会自己变成一个「实体」，
# 267 个词条照旧是 267 件事 —— 这是 2026-12-10 实测踩出来的。
_EXT = re.compile(
    r"的|妻子|丈夫|老婆|老公|家人|家属|父母|母亲|父亲|儿子|女儿|姐姐|哥哥|弟弟|妹妹"
    r"|律师|同学|同事|朋友|邻居|嫌犯|嫌疑人|凶手|被告|原告|死者|遗体|葬礼|追悼"
    r"|募款|捐款|筹款|声援|支持|维权|起诉书|判决书|检方|警方|警方通报"
    r"|案|事件|事故|后续|最新|进展|内幕|细节|背后|原因|真相"
    r"|口碑|反转|塌房|翻车|火力|状态|表现|态度|回应"
)


def entity_norm(word: str) -> str:
    """把词条归一成「主体」。`梁杰财的妻子没在广东` → `梁杰财`。

    步骤：先按 `subject_extract` 切谓词/数字，再按关系词 `_EXT` 切侧面。
    两刀都是规则，可复核；切不出来就原样返回（不做猜测）。
    """
    s = str(word or "").strip()
    if not s:
        return ""
    from src import subject_extract as _S
    s = _S.subject_of(s) or s
    # 「A 对 B …」里 B 才是被说的对象：`好莱坞对梁杰财遇害集体冷漠` 的主体是梁杰财，
    # 不是好莱坞。2026-12-10 之前没切这一刀，这条词条自成一族，和另外 6 条同事件
    # 词条（`梁杰财的妻子没在广东` 等）对不上 —— 用户看到的「事件族错误」就是它。
    _m = re.search(r"对", s)
    if _m and _m.start() >= 1 and len(s) - _m.start() - 1 >= 2:
        s = s[_m.start() + 1:]
    m = _EXT.search(s)
    if m and m.start() >= 2:
        s = s[:m.start()]
    return s.strip(" 　·，,。:：!？")


def acts(text: str, limit: int = MAX_ACTIONS) -> list[str]:
    """抽出正文里出现的动作（按严重度取前 `limit` 个，去重保序）。"""
    t = text or ""
    out: list[str] = []
    for name, pat in ACTIONS:
        if pat.search(t):
            out.append(name)
            if len(out) >= limit:
                break
    return out


def _day(ts: float) -> str:
    """轮次首日（UTC，`YYYYMMDD`）。只有新开轮次时才用到，不参与续轮判断。"""
    return time.strftime("%Y%m%d", time.gmtime(float(ts)))


def key_of(entity: str, action: str, ts: float) -> str:
    """算一件事的键。同 (实体, 动作, 首日) 必得同一个键 —— 可复现，不含随机。"""
    raw = "%s|%s|%s" % ((entity or "").strip(), action, _day(ts))
    return "e:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _coll(db):
    """拿集合句柄。

    `MongoStore` **不能下标**（`db["monitor"]` 抛 TypeError）—— 这是本仓库踩过多次的坑；
    有 `.client` 就走 `.client["monitor"][COLL]`（与 `entity_stream.save` 一致），
    没有就当它已经是 pymongo 的 Database。
    """
    cl = getattr(db, "client", None)
    if cl is not None:
        return cl["monitor"][COLL]
    # 已经是 pymongo Database 且就是 monitor 库 → 直接取集合（别再套一层 ["monitor"]，
    # 那会拿到一个名为 monitor 的集合，永远 0 行且不报错）
    if getattr(db, "name", None) == "monitor":
        return db[COLL]
    from src.mongo_store import as_db
    return as_db(db)["monitor"][COLL]


def _ts(row: dict) -> float:
    """帖的时间：优先发布时间，缺了退回入库时间。只走 times 的统一入口（R37）。"""
    from src import times as T
    for fn in (T.pub_ts, T.seen_ts):
        try:
            v = fn(row)
            if v:
                return float(v)
        except Exception as e:  # noqa: BLE001
            from src.safe import skip
            skip(__file__, e)
    return time.time()


def assign(db, rows: list[dict], gap_h: float = GAP_H, write: bool = True) -> dict:
    """给一批帖挂 `event_id` / `event_act`，并把轮次写进 `monitor.event_ids`。

    `rows` 每项：`{entity, text, mid, uid, ts?}`。**原地**写入 `event_id`，
    调用方负责把它们落库。

    返回统计（R31：看过多少 · 归进多少 · 为什么没归）。
    """
    stat = {"n": 0, "no_entity": 0, "no_act": 0, "join": 0, "new": 0,
            "rounds": 0, "keys": {}}
    stat["n"] = len(rows or [])
    if not rows:
        return stat

    # 1) 逐条定 (实体, 动作)
    plan: list[tuple[dict, str, str, float]] = []
    for r in rows:
        ent = str(r.get("entity") or "").strip()
        if not ent:
            stat["no_entity"] += 1
            continue
        ts = _ts(r)
        aa = acts(r.get("text") or "")
        # 主作用只有一个：`event_id` 是单值字段，一条帖挂多个动作会让「同一段」
        # 在库里重复计数。命中多个时取**最严重的那个**（ACTIONS 已按严重度排序），
        # 其余记进 `event_acts` 供以后查询（2026-12-10）。
        if aa:
            r["event_acts"] = aa
            a = aa[0]
        else:
            stat["no_act"] += 1
            a = OTHER
        plan.append((r, ent, a, ts))
    if not plan:
        return stat

    # 2) 一次查出这些实体在窗口内的开放轮次（N 条帖 → 1 次查询）
    now = max(t for *_, t in plan)
    ents = sorted({e for _r, e, _a, _t in plan})
    open_map: dict[tuple[str, str], dict] = {}
    try:
        cur = _coll(db).find({"entity": {"$in": ents},
                              "last_at": {"$gte": now - gap_h * 3600}})
        for d in cur:
            open_map[(d.get("entity"), d.get("act"))] = d
    except Exception as e:  # noqa: BLE001
        from src.safe import skip
        skip(__file__, e)

    # 3) 分配：窗口内有开放轮次就续，否则新开
    rounds: dict[str, dict] = {}
    for r, ent, a, ts in plan:
        cur_d = open_map.get((ent, a))
        if cur_d:
            eid = cur_d["_id"]
            stat["join"] += 1
        else:
            eid = key_of(ent, a, ts)
            if eid in rounds:
                # 同一批里已经开过这一轮（同实体同动作同首日）—— 是本轮的后续帖，
                # 不是撞键。2026-12-10 第一版把它当成撞键，结果 3 条同事件的帖拿了 3 个 ID。
                stat["join"] += 1
            elif _exists(db, eid, ts - gap_h * 3600):
                # 同一天同一 (实体,动作) 已有关闭的旧轮次（窗口外）→ 加时间片区分
                eid = "e:" + hashlib.sha1(
                    ("%s|%s|%.0f" % (ent, a, ts)).encode("utf-8")).hexdigest()[:12]
                stat["new"] += 1
            else:
                stat["new"] += 1
        r["event_id"] = eid
        r["event_act"] = a
        rd = rounds.setdefault(eid, {"_id": eid, "entity": ent, "act": a,
                                     "first_at": ts, "last_at": ts,
                                     "n": 0, "uids": set(), "examples": []})
        rd["first_at"] = min(rd["first_at"], ts)
        rd["last_at"] = max(rd["last_at"], ts)
        rd["n"] += 1
        if r.get("uid"):
            rd["uids"].add(str(r.get("uid")))
        if len(rd["examples"]) < 3 and r.get("text"):
            rd["examples"].append(str(r.get("text"))[:80])
    stat["rounds"] = len(rounds)
    stat["keys"] = {k: v["n"] for k, v in rounds.items()}

    if not write:
        return stat

    # 4) 落库：$inc/$max/$min 增量更新，绝不覆盖已有轮次
    try:
        c = _coll(db)
        for eid, rd in rounds.items():
            c.update_one(
                {"_id": eid},
                {"$inc": {"n": rd["n"]},
                 "$min": {"first_at": rd["first_at"]},
                 "$max": {"last_at": rd["last_at"]},
                 "$set": {"entity": rd["entity"], "act": rd["act"],
                          # TTL 锚点：BSON 日期，`last_act_dt` 上建 TTL 索引（30 天）。
                          # 轮次是「一条持续的路」：每当有新帖续轮，锚点就往前推，
                          # 所以过期的是「30 天没再出现的轮次」，不是老事件本身。
                          "last_act_dt": dt.datetime.now(dt.timezone.utc)},
                 "$addToSet": {"uids": {"$each": sorted(rd["uids"])[:200]},
                               "examples": {"$each": rd["examples"]}}},
                upsert=True)
    except Exception as e:  # noqa: BLE001
        from src.safe import skip
        skip(__file__, e)
    return stat


def _exists(db, eid: str, since: float) -> bool:
    """该键是否已有一轮（且不是窗口外的老轮次）。异常时按「不存在」处理。"""
    try:
        d = _coll(db).find_one({"_id": eid}, {"first_at": 1})
        return bool(d) and float(d.get("first_at") or 0) >= since
    except Exception as e:  # noqa: BLE001
        from src.safe import skip
        skip(__file__, e)
        return False


def line(stat: dict) -> str:
    """一行自证，给脚本打印用（R31）。"""
    if not stat or not stat.get("n"):
        return "事件 ID：没有帖"
    return ("事件 ID：%d 条帖 · 有实体 %d · 续进已有轮次 %d · 新开轮次 %d · 共 %d 段"
            "（%d 条动作没命中词表，归「%s」）"
            % (stat["n"], stat["n"] - stat["no_entity"], stat["join"],
               stat["new"], stat["rounds"], stat["no_act"], OTHER))
