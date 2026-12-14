"""词条级证据卡：按热搜词出卡，覆盖娱乐 / 时政 / 民生 / 商业 / 科技 / 军事。

## 为什么需要它（第一性）

议题级判定卡（`scripts/evidence.py`）只有在「16 个性别议题」上出得来，因为
判定要基线、基线要连续采集，而采集只采那 16 个议题。想覆盖别的题材，
**加类型标签（`src/buckets.py` 的六类）没有用**——它是个账号集中度分类器，
对热搜词 90% 落不进桶（实测 1,272 个词里 1,140 个未归类）。

真正现成的覆盖面是热搜通道：`hot_watch` 每天采 1,272 个词 / 5,825 条帖子，
`hot_stream` 每个词每轮算一次打榜指标。词条级卡片**不需要议题基线**，
只要「这个词下面的账号结构长什么样」，所以可以立刻覆盖任何题材。

## 选词规则（只用已经采到的数字，不再猜）

1. `hot_signal.shill_hit`（≥3 个低粉号 5 分钟内同一标签栈、赞合计 ≤2）——直接选；
2. 没有打榜命中但 `low_fan ≥ 0.5` 且 `zero_like ≥ 0.8`（一个词下面一半是小号、
   八成帖子零赞）——可疑，选进来人工看；
3. 按 `shill_accounts` → `zero_like` → `low_fan` 排序，去重后取前 N 个词。

抓取走 `hot_probe.probe()`（实时页 + 综合页各一页），出卡走 `Card("buzz", ...)`，
文件名确定（`buzz-<词>.md`），同一天同一词内容没变就不重写。

```bash
"$PY" -u -m scripts.evidence_words --hours 24 --limit 3
"$PY" -u -m scripts.evidence_words --word 两京十五日 --pages 2 --no-write
```
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "card")   # 证据卡补料：单独车道

from src import signals as SG                        # noqa: E402
from src import cardcursors as CC                    # noqa: E402
from src import events as EV                         # noqa: E402
from src import times as T                           # noqa: E402
from src.evidence import pipeline as PL
from src.evidence import Card                        # noqa: E402
from src.evidence.sources import buzz as BZ          # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from scripts import hot_probe as HP                  # noqa: E402

LOW_FAN = 0.50
FRESH_H = float(os.environ.get("CARD_FRESH_H", "24"))   # 卡只谈「最近的帖」
MIN_FRESH = int(os.environ.get("CARD_MIN_FRESH", "5"))    # 近窗内少于这么多条就不出卡
ZERO_LIKE = 0.80

_WRITE_STORE: MongoStore | None = None


def _store() -> MongoStore:
    """写库用的 `MongoStore`（单例）。

    读用 `db`（pymongo `Database`），写用 `store` —— **这两个不是同一个对象**。
    2026-12-12 复盘：`db.add_posts(...)` 一直抛 `'Collection' object is not callable`
    （644 条，被 `except` 吞掉），于是「直搜拿到的帖落库」这条证据链一直是空的。
    """
    global _WRITE_STORE
    if _WRITE_STORE is None:
        _WRITE_STORE = MongoStore(default_uri(), default_db())
    return _WRITE_STORE

# 2026-11-26 加：领域配额。
# 起因：用户问「为什么没看到时政/经济/文化领域的水军卡」。
# 答案不是「没采」，是**候选排序把它们挤掉了**：老逻辑按
# `shill*2 + 小号数/10 + 零赞率 + 小号率` 排序，而时政/经济词天然是
# 官媒首发 + 媒体跟进（小号率 ~0、零赞 ~8%），永远排不过娱乐/商业词（小号 40~60%）。
# 更要紧的是入口过滤：`low_fan>=0.5 且 zero_like>=0.8` 是**两道都得过**，
# 时政词结构上就过不了 → 连候选池都进不来。
# 现在分两步：入口只保留 shill 或「任一比例偏高」；排序先按领域轮转（每域先出一个），
# 再按分数补满 —— 保证每个有信号的领域都能出卡，而不是「谁吵谁上榜」。
DOMAINS = ("时政", "经济", "金融", "文化", "历史", "民生", "商业", "科技", "军事", "娱乐")
# 这五个域「小号率天然低」，不能靠可疑度筛，只能靠配额保证出卡。
SOFT_DOMAINS = ("时政", "经济", "金融", "文化", "历史",
                # 2026-11-28 补：水军活跃的三个领域，动作词多、更容易被投放
                "电商带货", "影视控评", "游戏营销")
SOFT_MIN_POSTS = 8
# 算水军信号前先剔掉的帖类型（见 `_locate()` 注释）。
SKIP_KINDS = ("新闻", "广告")
# 簇级定位的回看窗口：比词条级长。理由见 `_locate()` 文档串（同一模板跨两三天反复出现，
# 24 小时窗口下簇长不到 8 帖，会整批落进「样本不足」）。
CLUSTER_HOURS = 72.0


def _domain(word: str) -> str:
    from src.buckets import bucket_of
    # min_len=2：热搜词本身很短（「陈吉宁被查」5 字），按帖的 6 字门槛会整类归不了。
    d = bucket_of(word, min_len=2)
    return d or "其他"


def _locate(db, word: str, hours: float, limit: int = 400,
            cluster_hours: float = CLUSTER_HOURS) -> dict:
    """词条级过闸 → 找出「形态落在哪一簇」。

    `skip_kinds=("新闻","广告")`：官媒发通稿、媒体逐字转，`dup_text` 在新闻簇里
    必然命中，那是分发不是水军（2026-11-30 影子运行 12 个词条里 4 个「过闸」全因此）。

    **两个窗口问的是两个问题**（2026-11-30 分家）：
    - 词条级用 `hours`（默认 24）：问「**今天**这个词像不像被组织的」；窗口短才不会被
      几天前的旧帖把低粉占比稀释掉。
    - 簇级用 `cluster_hours`（默认 72）：问「**这批号**在传什么」；同一模板往往跨两三天
      反复出现，窗口太短簇长不到 8 帖，会整批落进「样本不足」。
    实测同一个词（神舟二十三号返回全记录）：24h 判未过闸（低粉 0.00），72h 判过闸
    （低粉 0.96，簇 = 个人 32 帖 / 26 号）。既然两边答案不同，就不能共用一个窗口。

    返回 `{ok, why, sig, cluster}`；`cluster` 是「过闸且最大」的那一簇，没有就 None。
    拿不到帖子（词没被抓过）时返回 `ok=False, why="库里没有帖"` —— 与「未过闸」分开写。
    """
    from src import events as EV
    from src import signals as SG

    fields = {"mid": 1, "uid": 1, "text": 1, "likes": 1, "reposts": 1,
              "comments": 1, "when_ts": 1, "ts": 1, "followers": 1}

    def _fetch(nh: float) -> list[dict]:
        cut = time.time() - nh * 3600
        return list(db["hot_posts"].find({"word": word, "ts": {"$gte": cut}}, fields)
                    .sort("ts", -1).limit(limit))

    rows = _fetch(hours)
    if not rows:
        return {"ok": False, "why": "库里没有帖（这个词没被抓到过）", "sig": {}, "cluster": None}
    sig = SG.signals(rows, skip_kinds=SKIP_KINDS)
    ok, why = SG.gate(sig)
    best = None
    if ok:
        try:
            crows = rows if cluster_hours <= hours else _fetch(cluster_hours)
            for c in EV.cluster(crows):
                csig = SG.signals(c.get("rows") or [], skip_kinds=SKIP_KINDS)
                cok, cwhy = SG.gate(csig)
                cand = {"ok": cok, "why": cwhy, "n": len(c.get("rows") or []),
                        "n_uids": csig.get("n_uids") or 0, "kind": c.get("kind") or "",
                        "rep": (c.get("rep") or "")[:60],
                        "low_share": csig.get("low_share"), "hours": cluster_hours}
                if cok and (best is None or cand["n"] > best["n"]):
                    best = cand
        except Exception as e:                               # noqa: BLE001
            print("簇级定位失败（%s）：%s" % (word, e), flush=True)
    return {"ok": ok, "why": why, "sig": sig, "cluster": best}


def _pub_ts(r: dict) -> float:
    """这条帖是什么时候发的（不是什么时候被抓到的）。"""
    ts = r.get("when_ts")
    if ts:
        return float(ts)
    w = r.get("when") or ""
    if isinstance(w, (int, float)):        # probe 给的是 epoch 秒，不是字符串
        return float(w)
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(w).timestamp()
    except Exception:
        return 0.0


def _fresh_posts(posts: list, hours: float = FRESH_H) -> list:
    cut = time.time() - hours * 3600
    return [p for p in posts if _pub_ts(p) >= cut]


def _fresh_map(db, hours: float) -> dict:
    """词 → (近窗内新帖数, 最新一条的发布时间)。

    存在的理由（2026-12-01 事故）：候选按「我们什么时候抓到」计时（hot_signal.at / hot_posts.ts），
    于是一个 4 天前的热搜只要被重抓一次就重新变成「新鲜候选」；再 probe 一遍，
    搜索接口仍然会把同一批旧帖还回来，凑够二十来条就出了卡。看卡的人第一句问的是
    「这不是 3 天前的热搜吗」——根因是把观测时间当成了发生时间（R6）。
    """
    cut = time.time() - hours * 3600
    out: dict = {}
    for r in db["hot_posts"].find(
            {"ts": {"$gte": time.time() - 7 * 86400},
             "when_ts": {"$gte": cut}},
            {"word": 1, "when_ts": 1}):
        w = r.get("word") or ""
        if not w:
            continue
        n, latest = out.get(w, (0, 0.0))
        out[w] = (n + 1, max(latest, float(r.get("when_ts") or 0)))
    return out


# 2026-12-04：游戏代肝/卖号/陪玩/组队这类「商业服务词」不是舆论协同，
# 原神卡 138 帖里锚点其实是同一个号连发 7 条代肝广告（相似度 1.00）。
SERVICE_WORDS = {
    "代肝", "代练", "陪玩", "接单", "蹲蹲", "收号", "出号", "卖号", "账号", "开黑",
    "组队", "上分", "冲榜", "托管", "包出", "闪卡", "卡池", "抽卡", "养成",
}

CATEGORY_WORDS = {
    "控评", "领券", "好价", "百亿补贴", "补贴", "优惠", "促销", "券", "折扣", "免单", "上新",
    "预售", "开票", "票房", "收视", "收视率", "豆瓣", "豆瓣评分", "超话", "打榜", "冲榜",
    "热搜", "探店", "测评", "开箱", "带货", "直播间", "路演", "首映", "开播", "定档",
    "官宣", "代言", "联名", "加盟", "文旅", "文物", "非遗", "国潮", "种草", "拔草",
}
DD_MIN_POSTS = 8
# 2026-12-09：门槛 8 → 4。实测近 24h 有帖的词条只有 247 个（榜上却有 879 个），
# 且 `hot_posts` 按 mid+30 分钟桶去重 —— 一个词被重复抓到时只入库 1~2 条新帖，
# 于是 ≥8 帖的只剩 10 个词。放宽到 4 帖：24h 候选 10 → 26 个（12h 6 → 16）。
# 卡上会照印「样本 N 帖 / M 号」，薄样本不藏着。
DD_MIN_POSTS = 4
DD_PROBE = 40


def _data_driven(db, hours: float = 24.0, top: int = 3) -> list[dict]:
    """数据驱动的候选（2026-12-03；**2026-12-09 改判定口径**）。

    词表驱动只覆盖 watchwords 52 单元 + 哨点 70 词，而 `hot_posts` 里有量的词条
    上百个 —— 不靠词表才能看见「没人给它建过词」的议题（商业/影视/游戏）。

    **2026-12-09**：原来要求「六信号过闸」才进候选。那是水军判据的标准，buzz 卡要的
    是「值得看一眼的讨论」，两者不是一回事 —— 实测 41 个有量词条过闸 **0 个**（补抓
    回来的词都是一人一帖，六信号本来就不该触发）。现在：
      · 硬门槛 = 有量（n >= DD_MIN_POSTS）且不是品类词/意图词；
      · 过闸只**加分**（`gated` 字段照旧透出，卡上仍会印特征）；
      · 排序 = 帖数 + 账号数 + 是否在榜；不再用「帖/号比」当排序键（那只会挑出
        最不像水军的一组，和「值不值得看」无关）。
    """
    try:
        import collections
        from src import watchwords as WW
        from src import signals as SG
        hp = db["hot_posts"] if hasattr(db, "__getitem__") else db
        cut = time.time() - hours * 3600
        agg = collections.Counter()
        uids = collections.defaultdict(set)
        for r in hp.find({"ts": {"$gte": cut}}, {"word": 1, "uid": 1}):
            w = r.get("word") or ""
            if not w:
                continue
            agg[w] += 1
            uids[w].add(r.get("uid"))
        cand = [{"word": w, "n": n, "n_uids": len(uids[w])}
                for w, n in agg.items()
                if n >= DD_MIN_POSTS and WW.role_of(w) != "filter"
                and w not in CATEGORY_WORDS]
        cand.sort(key=lambda x: (-x["n"], -x["n_uids"]))
        on_board: set[str] = set()
        try:
            items = db["hot_items"] if hasattr(db, "__getitem__") else db
            on_board = set(items.distinct("word", {"ts": {"$gte": cut}}))
        except Exception as e:                   # noqa: BLE001
            # 拿不到榜单只是少一个排序依据，不该让整条候选路径失败（R2）。
            import sys
            print("  在榜标记跳过：%s: %s" % (type(e).__name__, e), file=sys.stderr)
        out = []
        for w in cand[:DD_PROBE]:
            rows = list(hp.find({"word": w["word"], "ts": {"$gte": cut}}).limit(400))
            sig = SG.signals(rows)
            ok, why = SG.gate(sig)
            w.update(gated=bool(ok), gate_why=why, domain=_domain(w["word"]),
                     on_board=bool(w["word"] in on_board))
            out.append(w)
        out.sort(key=lambda x: -(2.0 * (1 if x["gated"] else 0)
                                 + min(x["n"], 50) / 50.0
                                 + min(x["n_uids"], 30) / 30.0
                                 + (0.5 if x["on_board"] else 0)))
        return [{"kind": "hot", "word": w["word"], "n_posts": w["n"],
                 "n_uids": w["n_uids"], "domain": w["domain"],
                 "gate_why": w["gate_why"], "gated": w["gated"],
                 "on_board": w["on_board"], "data_driven": True} for w in out[:top]]
    except Exception as e:                       # noqa: BLE001
        import sys
        print("  数据驱动候选跳过：%s: %s" % (type(e).__name__, e), file=sys.stderr)
        return []


def candidates(db, hours: float = 24.0, limit: int = 3) -> list[dict]:
    """从 hot_signal 里挑「值得看一眼」的词（按领域轮转，不按吵架热度）。"""
    since = time.time() - hours * 3600
    rows = list(db["hot_signal"].find(
        {"at": {"$gte": since}},
        {"_id": 0, "meta": 1, "shill_hit": 1, "shill_accounts": 1, "low_fan": 1,
         "zero_like": 1, "n_posts": 1, "at": 1},
    ))
    best: dict[str, dict] = {}
    for r in rows:
        word = (r.get("meta") or {}).get("word") or ""
        if not word:
            continue
        shill = bool(r.get("shill_hit"))
        low_fan = r.get("low_fan") or 0
        zero_like = r.get("zero_like") or 0
        # 入口放宽：老口径要求两个比例同时超线，等于把「一大V多、零赞少」的
        # 时政/经济词整类挡在门外；改成「任一超线」即可入池，再由排序决定谁出卡。
        shady = low_fan >= LOW_FAN or zero_like >= ZERO_LIKE
        # 五个「难被看见」的域：结构上就不会有小号铺量（官媒首发 + 媒体跟进），
        # 但它们恰恰是最需要出一张「未发现协同」的负结论卡的地方 —— 没有卡，
        # 用户就只能看到娱乐/商业，会以为监控没覆盖这些领域。
        soft = _domain(word) in SOFT_DOMAINS and (r.get("n_posts") or 0) >= SOFT_MIN_POSTS
        if not (shill or shady or soft):
            continue
        score = (2 if shill else 0) + (r.get("shill_accounts") or 0) / 10 \
            + zero_like + low_fan
        cur = best.get(word)
        if not cur or score > cur["score"]:
            best[word] = {
                "word": word, "score": score, "shill": shill,
                "accounts": r.get("shill_accounts") or 0,
                "low_fan": low_fan,
                "zero_like": zero_like,
                "n_posts": r.get("n_posts") or 0,
                "at": r.get("at"),
            }
    # 只留下「近窗内确实有新帖」的词：一个 4 天前的热搜不该在今天出卡。
    _fresh = _fresh_map(db, FRESH_H)
    _kept, _stale = [], []
    for it in best.values():
        n_fresh, latest = _fresh.get(it["word"], (0, 0.0))
        it["fresh"] = n_fresh
        it["latest"] = latest
        (_kept if n_fresh >= MIN_FRESH else _stale).append(it)
    if _stale:
        print("  跳过 %d 个「近 %.0f 小时没有新帖」的词：%s" % (
            len(_stale), FRESH_H,
            " / ".join("%s(%d)" % (x["word"], x["fresh"]) for x in _stale[:4])))
    pool = sorted(_kept, key=lambda x: -x["score"])

    # 三域（电商带货 / 影视控评 / 游戏营销）的帖是「按动作词搜索」灌进来的，不走热搜榜，
    # 所以永远进不了 hot_signal。但三个域的「可分析单元」不是同一个东西（2026-11-29 实测）：
    #   影视控评 / 游戏营销 → 话题本身是**事件**（曝柳岩取关厉娜 12 帖、蓝色星原旅谣公测 20 帖）
    #   电商带货           → 话题是**渠道号**（好价情报站 17 帖），没有标的，只能按关键词当台账
    # 所以这里：影视/游戏按话题词单元，电商按关键词单元。
    try:
        from src import scamdomains as _SD
        # 事件型单元（影视/游戏的话题）在 12~24 小时里只剩 2~3 帖，
        # 拿不到「一批」；所以三域统一用至少 72 小时窗口衡量，
        # 与「热搜词条按小时看」是两种节奏，不能共用一个窗口。
        _cut = time.time() - max(hours, 72.0) * 3600
        _TOPIC = __import__("re").compile(r"#([^#]{2,24})#")
        _dom_rows = list(db["hot_posts"].find(
            {"dom": {"$in": list(_SD.PLAYBOOK)}, "ts": {"$gte": _cut}},
            {"word": 1, "text": 1, "uid": 1, "when_ts": 1, "dom": 1}).limit(4000))
        _acc: dict[tuple, list] = {}
        for _r in _dom_rows:
            _d = _r.get("dom") or ""
            _unit = (_r.get("word") or "") if _d == "电商带货" else ""
            if not _unit:
                _m = _TOPIC.search(_r.get("text") or "")
                _unit = _m.group(1) if _m else ""
            if not _unit or len(_unit) < 4:
                continue
            _acc.setdefault((_d, _unit), []).append(_r)
        for (_d, _unit), _rows in _acc.items():
            if len(_rows) < 8 or _unit in best:
                continue
            _b: dict[int, set] = {}
            for _r in _rows:
                _tt = _r.get("when_ts") or 0
                if isinstance(_tt, (int, float)) and _tt:
                    _b.setdefault(int(_tt // 60), set()).add(str(_r.get("uid")))
            _peak = max([len(v) for v in _b.values()] or [0])
            best[_unit] = {"word": _unit, "score": float(_peak) + len(_rows) / 100.0,
                           "shill": False, "accounts": 0, "low_fan": 0,
                           "zero_like": 0, "n_posts": len(_rows), "at": _cut,
                           "src": "domain", "dom": _d}
    except Exception as _e:                                  # noqa: BLE001
        print("三域候选补充失败（不影响热搜候选）：%s" % _e, flush=True)
    pool = sorted(best.values(), key=lambda x: -x["score"])
    # ── 「词条级过闸 → 簇级定位」（2026-11-30 接）──────────────────────────
    # 只按词条判有个死结：一个词底下同时躺着通稿、玩家晒卡、代练广告、控评，
    # 三个比例在混合桶里会被稀释（「好价」卡、留学生卡都是这么翻车的）。
    # 反过来只用簇判也不行 —— 簇太薄，30 个簇里 23 个卡在「样本不足 <8」。
    # 所以分工：**词条级回答「这个词有没有形态」，簇级回答「形态落在哪一簇」**。
    # 只有词条级过闸的词才值得花这段时间聚类。
    _loc: dict[str, dict] = {}
    for c in list(pool):
        if len(_loc) >= max(limit * 3, 9) or c.get("src") == "domain":
            break
        if c["word"] in _loc:
            continue
        try:
            _loc[c["word"]] = _locate(db, c["word"], hours)
        except Exception as e:                               # noqa: BLE001
            _loc[c["word"]] = {"ok": False, "why": "定位失败 %s" % e, "sig": {}, "cluster": None}
    for c in pool:
        L = _loc.get(c["word"])
        if not L:
            continue
        c["gate_ok"], c["gate_why"] = L["ok"], L["why"]
        c["cluster"] = L.get("cluster")
        c["sig"] = L.get("sig") or {}
        if L.get("cluster") and L["cluster"].get("ok"):
            c["score"] += 3.0                                # 有具体那一簇，排前面
        elif L["ok"]:
            c["score"] += 1.0                                # 只有词条级形态，次之
    # 2026-12-09：**冷却要发生在「取前 N 个」之前**。
    # 原来的顺序是先按分数取 limit 个、再剔冷却词 —— 于是冷却期内的词占掉名额，
    # 一轮直接剩 0 个候选（当天 8 张卡的真相：每轮都只拿到唯品会两个 + 谷爱凌，
    # 全在冷却期，剔完就空）。先剔除再排队，第 4、5 名才有机会被轮到。
    _cool_h = float(os.environ.get("BUZZ_COOLDOWN_H", "3"))
    _cool_cut = time.time() - _cool_h * 3600
    if _cool_h > 0 and db is not None:
        _before = len(pool)
        pool = [c for c in pool
                if _last_card_mtime(c.get("word") or "") <= _cool_cut]
        if len(pool) != _before:
            print("  冷却（%.0fh）剔除 %d 个，池内剩 %d 个"
                  % (_cool_h, _before - len(pool), len(pool)))
    pool = sorted(pool, key=lambda x: -x["score"])
    # 领域轮转：同一领域内按分数排队，一轮取一个，直到满 limit。
    # 这样「时政/经济」不会因为小号率低而被娱乐词挤掉，也避免一个领域占满全部名额。
    by_dom: dict[str, list[dict]] = {}
    for c in pool:
        c["domain"] = _domain(c["word"])
        by_dom.setdefault(c["domain"], []).append(c)
    order = [d for d in DOMAINS if d in by_dom] + \
            [d for d in by_dom if d not in DOMAINS]
    out: list[dict] = []
    while len(out) < limit:
        progressed = False
        for d in order:
            lst = by_dom.get(d) or []
            if lst:
                out.append(lst.pop(0))
                progressed = True
                if len(out) >= limit:
                    break
        if not progressed:
            break
    # 三域的候选分数量级只有「同分钟号数」（2~6），永远拼不过热搜的 shill/zero 分，
    # 轮转里排到最后一个域。保底给它一个名额，否则「影视/游戏/电商被覆盖了」
    # 这件事在卡上永远看不见。优先给「事件单元」（影视/游戏的话题），
    # 电商的关键词只是渠道，排最后。
    _dms = [c for c in best.values() if c.get("src") == "domain"]
    _evt = [c for c in _dms if c.get("dom") in ("影视控评", "游戏营销")]
    _want = _evt or _dms
    if out and _want and not any(c.get("dom") in ("影视控评", "游戏营销") for c in out):
        _want.sort(key=lambda x: (-x["score"], -x["n_posts"]))
        out[-1] = _want[0]
    # 2026-12-03：词表驱动覆盖不到的「够格 + 过闸」词条，按需补进来
    if os.environ.get("BUZZ_DATA_DRIVEN", "1") == "1":
        _seen = {c.get("word") for c in out}
        _top = int(os.environ.get("BUZZ_DD_TOP", "13"))     # 2026-12-03：3 → 13
        for _d in _data_driven(db, hours, top=max(1, _top)):
            if _d["word"] not in _seen:
                out.append(_d)
                _seen.add(_d["word"])
    # 2026-12-03：统一过滤（只管数据驱动那条路时，词表/哨点来源会漏进来：
    # 「代言」「民国」「文物」这类品类词、以及只有 1~4 帖的词条）。
    from src import watchwords as _WW
    _keep, _drop = [], []
    for _c in out:
        _w = _c.get("word") or ""
        if _WW.role_of(_w) == "filter" or _w in CATEGORY_WORDS:
            _drop.append("%s(品类词)" % _w)
            continue
        _n = _c.get("n_posts")
        # 2026-12-09：统一按帖数门槛（DD_MIN_POSTS 已从 8 降到 4，见常量注释）。
        if isinstance(_n, int) and _n < DD_MIN_POSTS:
            _drop.append("%s(%d帖)" % (_w, _n))
            continue
        _keep.append(_c)
    if _drop:
        print("  候选统一过滤：剔除 %d 个 —— %s" % (len(_drop), " / ".join(_drop[:6])))
    # 2026-12-09：**冷却期**。电商券词（唯品会优惠券/超话）天然高频，
    # 靠「自上一张卡以来 ≥3 条新帖」放行，会让同一批词每轮重出同一批卡
    # —— 当天 8 张卡其实是 3 个词反复覆盖。冷却期内直接不候选。
    _cool = float(os.environ.get("BUZZ_COOLDOWN_H", "3"))
    if _cool > 0 and db is not None:
        _cut = time.time() - _cool * 3600
        # 用「卡文件 mtime」而不是游标：游标键可能是事件键（e:<hash>），
        # 同一个词的两次出卡并不落在同一个键上（2026-12-09 因此漏掉冷却）。
        _cooled = [c for c in _keep if _last_card_mtime(c.get("word") or "") > _cut]
        if _cooled:
            print("  冷却期内跳过 %d 个：%s" % (len(_cooled), " / ".join(c["word"] for c in _cooled[:5])))
            _cooled_set = {c["word"] for c in _cooled}
            _keep = [c for c in _keep if c["word"] not in _cooled_set]
        # 池子见底就自动放宽（2026-12-09：一轮只剩 2 个候选时，卡数会掉到个位）
        if len(_keep) < 5 and os.environ.get("BUZZ_DATA_DRIVEN", "1") == "1":
            _has = {c["word"] for c in _keep}
            _widen = _data_driven(db, hours * 2.0, top=max(8, _top * 2))
            _add = []
            for _e in _widen:
                _w = _e["word"]
                if _w in _has or _WW.role_of(_w) == "filter" or _w in CATEGORY_WORDS:
                    continue
                if int(_e.get("n_posts") or 0) < DD_MIN_POSTS:
                    continue
                if _last_card_mtime(_w) > _cut:
                    continue
                _add.append(_e)
                _has.add(_w)
            if _add:
                print("  池子见底（%d 个）→ 放宽窗口到 %g 小时，又补 %d 个：%s"
                      % (len(_keep), hours * 2, len(_add), " / ".join(x["word"] for x in _add[:5])))
                _keep = _keep + _add
    return _keep


def _last_card_mtime(word: str) -> float:
    """这个词最近一次出 buzz 卡的时间（卡文件 mtime；没有则 0）。"""
    if not word:
        return 0.0
    import glob
    pat = str(ROOT / "article" / "evidence" / "*" / "buzz" / ("buzz-%s.md" % word))
    ts = []
    for f in glob.glob(pat):
        try:
            ts.append(os.path.getmtime(f))
        except OSError as e:                      # noqa: BLE001
            from src import safe as _sf
            _sf.skip(__file__, e)                 # R21：文件被删/占用要计数
            continue
    return max(ts) if ts else 0.0


def one_word(word: str, pages: int, write: bool, db=None, demand: bool = True,
             reg: bool = False, reg_budget: int = 0, reg_cache=None,
             layers: int = 0, demog: int = 0, force: bool = False,
             seed_comments: int = 0) -> dict:
    # 品类词/意图词不是「一件事」：一张卡里会混进互不相关的主体（见 --force 说明）。
    # 定时链路已在 candidates() 过滤，这里拦**手工 --word**。
    if word in CATEGORY_WORDS and not force:
        return {"word": word, "skipped": "品类词/意图词不是一件事（要出卡加 --force）"}
    d = HP.probe(word, pages=pages)
    # 出卡口径改由游标决定（2026-12-01）：墙钟阈值分不清「采样稀疏」与「事件已结束」，
    # 而游标问的是「自上一张卡以来有没有新东西」。见 src/cardcursors.py。
    _all = d.get("posts") or []
    # 2026-12-09：直搜不限时间 —— 搜「唯品会优惠券」会把 12-04 的老帖当热门捞回来，
    # 于是卡上出现四天前的锚点，读者第一句就是「怎么 12-04 的数据也出来了」。
    # 卡只对「近窗口」负责：窗口外的帖留在 d["posts_all"] 里备查，不进判定与时间线。
    _win_h = float(os.environ.get("BUZZ_WINDOW_H", "72"))
    if _win_h > 0 and _all:
        _cut_ts = time.time() - _win_h * 3600
        _fresh = [x for x in _all if float(x.get("when_ts") or 0) >= _cut_ts]
        if _fresh and len(_fresh) < len(_all):
            print("  %s：窗口 %gh 内 %d 条，另有 %d 条更早（只备查，不进卡）"
                  % (word, _win_h, len(_fresh), len(_all) - len(_fresh)))
        d["posts_all"] = _all
        d["n_old"] = len(_all) - len(_fresh)
        _all = _fresh if _fresh else _all
        d["posts"] = _all
    # 落库：直搜拿到的帖进 monitor.posts（topic=「搜·<词>」），可复核/可复用。
    # 原来 probe 完全不写库，一张卡写完就没了证据链。
    if db is not None and _all:
        try:
            _rows = [{"mid": x.get("mid"), "uid": x.get("uid"), "name": x.get("name"),
                      "text": x.get("text"), "when": x.get("when"),
                      "when_ts": x.get("when_ts"), "likes": x.get("likes"),
                      "reposts": x.get("reposts"), "comments": x.get("comments"),
                      "followers": x.get("followers"), "src": "probe"} for x in _all]
            # `db` 是 `MongoStore(...).db`（一个 pymongo Database），**没有 add_posts**；
            # 那是 MongoStore 的方法。2026-12-12 复盘：这里一直抛
            # `'Collection' object is not callable`（644 条），被 except 吞掉 →
            # 「直搜拿到的帖进库」这条证据链其实是空的。收口成一个写入口。
            _store().add_posts(_rows, topic="搜·" + word, keywords=[word])
        except Exception as e:                  # noqa: BLE001
            from src import safe as _sf
            _sf.skip(__file__, e)

    # 事件，不是词条（TDT 的做法，2026-12-01）：一个词条是一段时间里的一堆事
    # （「泥面人今日上映」= 11-27 上映 + 11-30 抽奖长尾）。水位线按**主导事件**记，
    # 这样同一个词换了一件事时会重新出卡，而同一件事的第二条转发不会。
    _ek, _ev = "w:" + word, None
    try:
        _cls = EV.cluster(_all)
        if _cls:
            _top = _cls[0]
            if (_top.get("n") or 0) >= max(3, int(0.5 * len(_all))):
                _ev = _top
                _ek = "e:" + str(abs(hash(str(_top.get("rep"))[:80])))[:12]
    except Exception as e:                      # noqa: BLE001
        from src import safe

        safe.skip(__file__, e)

    _ok, _why, _cinfo = CC.decide(db, _ek, _all) if db is not None else (True, "", {})
    d["cursor"] = _cinfo
    d["event_key"] = _ek
    d["event"] = _ev
    if not _ok:
        print("  %-18s 跳过：%s" % (word, _why))
        return {"word": word, "n": 0, "skipped": "cursor", "why": _why}
    cli = None          # 三条抓取线共用同一个 client（评论抓取失败时后面两条要能自己建）
    # 浅模式也要算意愿指数：不为结论，只为把台账喂到 8 张以上，
    # 否则 `iscale.pct()` 永远只能说「样本不足」，百分位那一行等于没有。
    dem = {}
    if demand:
        try:
            from src.config import load as _load
            from src.evidence import demand as DM
            from src.evidence import actors as AC
            cli = HP._client(_load())
            dem = DM.demand(cli, d["posts"], pages=1, top=2,
                            is_commerce=lambda p: any(w in (p.get("text") or "")
                                                     for w in AC.COMMERCE))
        except Exception as e:                      # noqa: BLE001
            print("  评论抓取失败：%s: %s" % (type(e).__name__, e))
    # 转发链：不定时抓，「转发者画像」那一整段在卡上永远是 0 号（2026-11-26 用户指出）。
    # 一次词条卡只抓 2 条帖各 1 页，代价约 2~4 个请求，可与上面的评论抓取同轮做。
    spread = {}
    if layers:
        try:
            from src.config import load as _load
            from src.evidence import audience as AU
            cli = cli or HP._client(_load())
            spread = AU.collect(cli, d["posts"], pages=1, top=layers)
        except Exception as e:                      # noqa: BLE001
            print("  转发链抓取失败：%s: %s" % (type(e).__name__, e))
        # 转发者的「平时发什么（领域）」（2026-12-15）：出卡只读缓存，不在这里按需补，
        # 领域列就会永远停在「没核到（0 / N）」—— 用户在「调整消费税」卡上直接问了。
        # 与 `evidence_buzz._topup_domains` 同一口径：最多 12 个号，缺了才翻主页。
        try:
            from src.evidence import domains as _DMS
            from src import domain_profile as _DP
            _uj = [str(x.get("uid")) for x in ((spread or {}).get("items") or []) if x.get("uid")]
            _c2 = _DMS.load()
            _mj = [u for u in dict.fromkeys(_uj) if not _DMS.one(_c2, u)]
            if _mj:
                from src.config import load as _load2
                _cli2 = cli or HP._client(_load2())
                _gj2 = getattr(getattr(_cli2, "s", None), "get_json", None) or _cli2.get_json
                _rr = _DP.verify(_gj2, _mj[:12], cache=_c2, cap=12)
                print("  转发者领域：核到 %d / %d（缺 %d）"
                      % (_rr.get("n") or 0, len(_uj), len(_mj)))
        except Exception as e:                      # noqa: BLE001
            print("  转发者领域补料失败：%s: %s" % (type(e).__name__, e))
    # 画像：转发者 + 评论者的性别/生日/属地（主页 detail，必须带 Referer: weibo.com）
    dg = {}
    if demog:
        try:
            from src.config import load as _load
            from src.evidence import demog as DG
            cli = cli or HP._client(_load())
            cache = DG.load_cache()
            uids = [x.get("uid") for x in ((dem or {}).get("commenters") or [])]
            uids += [x.get("uid") for x in ((spread or {}).get("items") or [])]
            uids = [u for u in uids if u]
            got = DG.harvest(cli.s.get_json, uids, cap=demog, cache=cache)
            det = DG.harvest_details(cli.s.get_json, [g["uid"] for g in got if g.get("ok")],
                                     cap=demog, cache=cache)
            dg = DG.summarize(got, det)
            DG.save_cache(cache)
        except Exception as e:                      # noqa: BLE001
            print("  画像抓取失败：%s: %s" % (type(e).__name__, e))

    # 批次注册（同注册日的号成群）：名额共享，每轮由上层传剩余预算
    rg = None
    if reg and reg_budget > 0 and db is not None:
        try:
            from src.evidence import regday as RG
            # groups() 要的是 [{uid,name,fans}]，不是 uid 字符串列表（踩过：AttributeError: 'str' object has no attribute 'get'）
            accts = [{"uid": p["uid"], "name": p.get("name") or "",
                      "fans": p.get("followers")} for p in d["posts"] if p.get("uid")]
            cache = reg_cache if reg_cache is not None else {}
            # 第二个参数必须是「能发 GET 的函数」，不是 WeiboClient 本身
            # （传 client 会 TypeError，被 harvest 吞掉，卡片显示「核了 0/x」）
            _cli = HP._client(_load())
            _gj = getattr(getattr(_cli, "s", None), "get_json", None) or _cli.get_json
            RG.harvest([a["uid"] for a in accts], _gj, cache=cache, budget=reg_budget)
            rg = {"groups": RG.groups(accts, cache),
                  "checked": len([a for a in accts if (cache.get(a["uid"]) or {}).get("reg_day")])}
        except Exception as e:                      # noqa: BLE001
            print("  注册日核验失败：%s: %s" % (type(e).__name__, e))
    # 受众样本：给最热的几条锚点帖各抓 1 页评论并入库（幂等，走 comment_probe 的唯一实现）。
    # 没有这一步，情绪段的分母永远只有发帖正文（卖方/媒体层），而受众在评论区。
    if db is not None and seed_comments > 0:
        try:
            from scripts import comment_probe as CPB
            _c2 = cli or HP._client(_load())
            _cand = [x for x in (d.get("anchor_posts") or d.get("posts") or []) if x.get("mid")]
            _cand.sort(key=lambda x: -int(x.get("comments") or 0))
            _got = 0
            for _p in _cand[:max(1, seed_comments)]:
                _r = CPB.probe_one(db, _c2, {"mid": _p["mid"], "words": [word]}, pages=1, prof=0)
                _got += int((_r or {}).get("n") or 0)
            print("  评论种子：%d 帖 → %d 条评论入库" % (min(len(_cand), seed_comments), _got))
        except Exception as e:                      # noqa: BLE001
            print("  评论种子失败：%s: %s" % (type(e).__name__, e))
    # 影响段要词条名（2026-12-09）：probe 的 d 里没有 word，显式补上，
    # 否则 build 里的影响段会静默跳过（首张卡就是这么没出现的）。
    if isinstance(d, dict):
        d.setdefault("word", word)
        # 「这件事被切成了几条热搜」：必须在这里算，因为只有这一层知道词条名与 db。
        try:
            from src.evidence import split_family as _SF
            d["split"] = _SF.split_count(db, word)
        except Exception as e:                      # noqa: BLE001
            print("  切分统计失败：%s: %s" % (type(e).__name__, e))
    c = BZ.build(d, db=db, dem=dem, reg=rg, spread=spread, demog=dg)
    gram = c.get("name_gram") or ""
    if c["shill"].get("hit") and gram:
        verdict, scale = "粉丝团控评／打投形态", "%d 号 · %s 分钟同栈" % (len(c["group"]), c.get("span_min", "-"))
    elif c["shill"].get("hit"):
        verdict, scale = "商业投放迹象", "%d 号 · %s 分钟同栈" % (len(c["group"]), c.get("span_min", "-"))
    else:
        verdict, scale = "未发现协同", "0 号"
    # 唯一出口（R23）：与手跑 `evidence_buzz` 走同一份默认值。
    c["sig"] = SG.signals(_rows) if "_rows" in dir() else SG.signals(d.get("posts") or [])
    c["sample_line"] = T.span_line(_all)
    if _ev:
        c["event_line"] = "主事件：%d 帖 / %d 号 · %s → %s · 「%s…」" % (
            _ev.get("n") or 0, _ev.get("n_uids") or 0,
            T.fmt(_ev.get("t0") or 0), T.fmt(_ev.get("t1") or 0),
            str(_ev.get("rep") or "").replace("\n", " ")[:40])
    _line_cursor = CC.line(_cinfo)
    if _line_cursor:
        c["cursor_line"] = _line_cursor
    # 卡片日期钉在今天：正文里的时间全是证据帖的，若让卡片自己推断日期，
    # 一条关于 3 天前事件的词条会落到 3 天前的目录（2026-12-04 实测）。
    import datetime as _dt
    _at = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8)))
    card = PL.build("buzz", word, c, verdict, scale, contrast=True, at=_at)
    if db is not None:
        CC.set_(db, _ek, _all, path=str(getattr(card, "path", "") or ""),
                day=str(getattr(card, "day", "") or ""))
    info = {"word": word, "n": c["n"], "shill": bool(c["shill"].get("hit")),
            "accounts": len(c["group"]), "verdict": verdict, "scale": scale,
            "small": c["small_share"], "bigv": c["bigv_share"],
            "zero": c["zero_share"], "dup": len(c["dup_groups"]), "path": None,
            "reg_groups": len(((rg or {}).get("groups") or [])),
            "reg_checked": (rg or {}).get("checked", 0)}
    # 意愿指数 → 台账（浅模式也记，样本才攒得起来）
    try:
        from src.evidence import demand as DM
        from src.evidence import iscale as IS
        pool = (dem.get("content") or {}) if (dem.get("content") or {}).get("n")             else (dem.get("commerce") or {})
        ix = DM.index(pool) if pool else {}
        if ix.get("score") is not None:
            IS.record(word, ix["score"], ix["transact"], ix["desire"], pool.get("n") or 0)
            pct, nn = IS.pct(ix["score"])
            c["index"], c["index_pct"], c["index_n"] = ix, pct, nn
            info.setdefault("index", ix["score"])
    except Exception as e:                          # noqa: BLE001
        print("  指数台账写入失败：%s: %s" % (type(e).__name__, e))

    if write:
        mids = [str(x) for g in (c.get("dup_groups") or [])
                for x in (g if isinstance(g, (list, tuple)) else (g.get("mids") or []))][:200]
        p = card.write(db, mids, extra=word)
        info["path"] = p
        info["unchanged"] = card.unchanged
        # 台账（2026-12-15）：buzz 卡的「转发者画像」只印聚合数、不印 uid，卡尾快照
        # 又只有发帖人 —— 只有出卡的这里知道转发者是谁。不记进台账，`mongo.sh fill --path`
        # 就永远补不到转发者，脸上的领域列永远是「没核到（0 / 19 个号，缓存里没有）」。
        try:
            from src.evidence import cardid as _CID
            _ru = [str(x.get("uid")) for x in ((spread or {}).get("items") or []) if x.get("uid")]
            _cu = [str(x.get("uid")) for x in ((dem or {}).get("commenters") or []) if x.get("uid")]
            _su = [str(x.get("uid")) for x in (d.get("posts") or []) if x.get("uid")]
            _cid = _CID.uid_of("buzz", word)
            _CID.save(_cid, {
                "kind": "buzz", "subject": word, "path": str(p),
                "uids": list(dict.fromkeys(_ru + _cu + _su)),
                "reposters": _ru,
                "filled_at": False,
                "rebuild": ["bash", "mongo.sh", "fill", "--path", str(p), "--rebuild"],
            })
        except Exception as e:                      # noqa: BLE001
            print("  台账写入失败：%s: %s" % (type(e).__name__, e))
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description="词条级证据卡（按热搜词出卡）")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--word", action="append", default=[])
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--reg", action="store_true", help="核验账号注册日（同注册日成群）")
    ap.add_argument("--reg-budget", type=int, default=0, help="本轮最多核几个号")
    ap.add_argument("--force", action="store_true",
                    help="强制为品类词/意图词（代言、好价、控评…）出卡：这类词不是一件事，"
                         "卡里会混进互不相关的主体（2026-12-04 代言卡同时出现麦特影业与"
                         "周深云南白药），默认拒绝。")
    # 转发链与画像：不定时抓，卡片上「转发者画像 / 互动者画像」永远是 0 号。
    # 每条词 2 条帖 × 1 页转发 ≈ 2~4 个请求，画像 <= 12 个号（命中缓存就不发请求）。
    ap.add_argument("--layers", type=int, default=0, help="抓几条帖的转发链（0=不抓）")
    ap.add_argument("--demog", type=int, default=0, help="核几个号的性别/年龄/属地（0=不抓）")
    # 2026-12-11：3 → 6。情绪段门槛 50 条可判文本，实测 3 帖只够 17~38 条，
    # 永远判「样本不足」；6 帖约 60~90 条，才够出比例（多 3 个请求/张卡）。
    ap.add_argument("--seed-comments", type=int, default=6, dest="seed_comments",
                    help="给最热的几条锚点帖各抓 1 页评论入库（情绪段的分母；0=不抓）")
    args = ap.parse_args()
    # 交互式出卡：先给自己补 20 个令牌（见 src/ratelimit.py::burst 的注释）。
    # 后台（cards_watch 传 WF_DAEMON=1）一律不补，否则每次批量都会抢走别的车道。
    if os.environ.get("WF_DAEMON") != "1":
        from src import ratelimit as _RL
        _RL.burst("card", int(os.environ.get("WF_CARD_BURST", "20")), why="interactive")


    db = MongoStore(default_uri(), default_db()).db
    words = args.word or [c["word"] for c in candidates(db, args.hours, args.limit)]
    if not words:
        print("最近 %.0f 小时没有值得出卡的词（打榜未命中、低粉/零赞也不够）" % args.hours)
        return 0

    print("候选 %d 个词：%s" % (len(words), " / ".join(words)))
    made = 0
    used = 0
    reg_cache = {} if args.reg else None
    # 预算按词数均分：3 个词 × 40 个号，第一个词就把预算吃光、后面两个词一个号都核不了
    # （2026-11-25 实测：跑三个词时只有第一个拿到注册日）
    per_word = max(1, args.reg_budget // max(1, len(words))) if args.reg else 0
    if args.reg:
        print("注册日预算 %d 个号 → 每词 %d 个" % (args.reg_budget, per_word))
    for w in words:
        try:
            left = per_word if args.reg else 0
            info = one_word(w, args.pages, not args.no_write, db,
                            reg=args.reg, reg_budget=left, reg_cache=reg_cache,
                            layers=args.layers, demog=args.demog, force=args.force,
                            seed_comments=args.seed_comments)
            if args.reg and reg_cache is not None:
                used = len(reg_cache)
        except Exception as e:                        # noqa: BLE001
            print("  %s 失败 %s: %s" % (w, type(e).__name__, e))
            continue
        tail = ""
        if info.get("path"):
            tail = " → %s%s" % (Path(info["path"]).name, "（未变）" if info.get("unchanged") else "")
        if info.get("skipped"):          # 新鲜度闸门挡掉的词：不是失败，不计数
            continue
        print("  %-18s 帖%3d · 小号%.0f%% · 大V%.0f%% · 零赞%.0f%% · 打榜%s(%d号) · 同稿%d%s" % (
            info["word"], info["n"], info["small"] * 100, info["bigv"] * 100,
            info["zero"] * 100, "命中" if info["shill"] else "未命中",
            info["accounts"], info["dup"], tail))
        made += 1
    print("完成 %d 张" % made)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
