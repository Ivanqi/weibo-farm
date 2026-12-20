"""证据卡与账号核验的独立进程（第 8 个常驻）。

为什么搬出来：这两件事每个对象要 40~80 个请求（转发链、评论、主页、注册日），
塞在 monitor 主循环里会把一轮拖长、还要和采集抢令牌（实测 monitor 排队占一轮 60~80%）。
搬出来之后 monitor 只负责采集 + 判定，出卡与核验按自己的节奏慢慢补。

用法：
    python -u -m scripts.cards_watch --loop --every 900 --vet-every 3600
    python -u -m scripts.cards_watch --once

做三件事：
    1. 议题卡（`scripts.evidence --alarms --days 1`）：当日报警格，纯读库，不发请求；
    2. 热度卡（`scripts.evidence_heat --hours 2 --write --limit 3`）：近 2 小时的舆情报警；
    3. 同稿核验（`scripts.vet_dups --hours 24 --write`）：每 `--vet-every` 秒一次，要发请求。
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from src import safe

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CST = timezone(timedelta(hours=8))
STOP_FILE = os.path.join(ROOT, "data", ".cards_stop")
ALL_CARDS_LIMIT = int(os.environ.get("CARDS_ALL_LIMIT", "40"))
CARDS_MADE = {"n": 0}   # 本轮出卡数（心跳用）


def _log(msg: str) -> None:
    print(f"[{datetime.now(CST):%H:%M:%S}] {msg}", flush=True)


def _run(args: list[str], timeout: float = 900.0) -> int:
    """跑一个子命令，输出原样转发（带前缀，方便与主日志区分）。"""
    env = dict(os.environ)
    env.setdefault("WF_LANE", "card")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    t0 = time.time()
    try:
        # WF_DAEMON=1：告诉子进程「你是后台」，别去 RL.burst 抢令牌（2026-12-02）
        env = {**(env or os.environ), "WF_DAEMON": "1"}
        p = subprocess.run([sys.executable, "-u", "-m", *args], cwd=ROOT, env=env,
                           timeout=timeout, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        _log(f"{args[0]} 超时（{timeout:.0f}s），放弃这一轮")
        return 1
    text = p.stdout or ""
    # 出卡脚本都会打印 "→ 路径.md"，用它数卡（不解析口径，只数产物）
    # 2026-11-26：不能数 "→ data" —— 证据目录搬到 article/ 之后，输出行变成
    # 「→ D:\...\article\evidence\...」，这个子串再也匹配不上，
    # 于是心跳连续 11 轮报「零产出」，而日志里其实每轮都在出卡（R1：身份只由被观察对象决定）。
    for ln in text.splitlines():
        if "→" in ln and "evidence" in ln:
            CARDS_MADE["n"] = CARDS_MADE.get("n", 0) + 1
    for line in text.strip().splitlines()[-6:]:
        print(f"    {line}", flush=True)
    if p.returncode not in (0, 1):
        err = (p.stderr or "").strip().splitlines()
        _log(f"{args[0]} 失败 rc={p.returncode}：{err[-1] if err else ''}")
    else:
        _log(f"{args[0]} 完成 · {time.time() - t0:.0f}s")
    return p.returncode


def drain_queue(max_n: int = 12) -> None:
    """把 monitor 登记的报警补成卡。

    monitor 只负责「登记」（纯写库），出卡搬到这个进程；两件事必须分开，
    否则 monitor 一出卡就又是一轮 40~80 个请求的老问题。队列里的
    `due_at` 是「下一个出卡窗口起点」，到点才补，避免窗口外刷屏。
    """
    try:
        from src.config import load
        from src.evidence import Card
        from src.evidence import schedule as ES
        from src.mongo_store import MongoStore, as_db, default_db, default_uri
        from src import evidence as EV
        from src.evidence import pipeline as PL
    except Exception as e:  # noqa: BLE001
        _log(f"补队列：import 失败 {type(e).__name__}: {e}")
        return
    store = MongoStore(default_uri(), default_db())
    db = as_db(store)
    if not ES.in_window(time.time()):
        return          # 窗口外不出卡，留给下一个窗口
    q = db["evidence_queue"]
    now = time.time()
    rows = list(q.find({"due_at": {"$lte": now}}).limit(max_n))
    if not rows:
        return
    made = 0
    for r in rows:
        done = False
        try:
            card = EV.build(store, day=r.get("day"), topic=r.get("topic"),
                            module=r.get("module", "spam"))
            if card.get("ok"):
                module = r.get("module", "spam")
                bt = card.get("batch") or {}
                n_bt = len(bt.get("batch_uids") or [])
                if n_bt:
                    span = bt.get("span_h")
                    scale = "%d 号 · %s" % (
                        n_bt, ("%g 小时" % span) if span else "跨度未知")
                else:
                    scale = "%d 帖 / %d 号" % (card.get("n_posts") or 0,
                                               card.get("n_uids") or 0)
                PL.raw("subject", "%s（%s）" % (r.get("topic"), module),
                       EV.render(card), card.get("verdict") or "",
                       scale).write(db)
                made += 1
                CARDS_MADE["n"] = CARDS_MADE.get("n", 0) + 1
            done = True
        except Exception as e:  # noqa: BLE001
            _log(f"  补卡失败 {r.get('topic')}/{r.get('module')}: {type(e).__name__}: {e}")
        if done:
            q.delete_one({"_id": r["_id"]})
    _log(f"  队列补卡 {made}/{len(rows)} 张")


def harvest_profiles(cap: int = int(os.environ.get("CARDS_PROF_CAP", "12"))) -> int:
    """给今天报警议题里的「证据号」补属性（性别/生日/属地/注册日），落 demog 缓存。

    为什么放在这个进程：卡每 20 分钟重出一次，现抓会把配额烧在同一议题上；
    这里每小时最多核 6 个号，攒几天后 subject 卡的「批次号画像」才有肉。
    只核「证据号」（连号段 + 跨帖号 + 同稿组），不核背景样帖。
    """
    try:
        from src.config import load as _load
        from src.evidence import demog as DG
        from src.mongo_store import MongoStore, as_db, default_db, default_uri
        from scripts import hot_probe as HP
        import datetime as _dt
    except Exception as e:                             # noqa: BLE001
        _log(f"画像补料：import 失败 {type(e).__name__}: {e}")
        return 0
    day = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).strftime("%Y%m%d")
    db = as_db(MongoStore(default_uri(), default_db()))
    uids: list[str] = []
    try:
        coll = db.client["spam"][day] if hasattr(db, "client") else db[day]
        rows = list(coll.find({}))
    except Exception as e:                             # noqa: BLE001
        _log(f"画像补料：读 {day} 失败 {type(e).__name__}: {e}")
        return 0
    for r in rows:
        d = r.get("detail") or {}
        if isinstance(d, str):
            continue
        b = d.get("batch") or {}
        uids += [str(x) for x in (b.get("batch_uids") or [])]
        for g in (b.get("dup_groups") or []):
            uids += [str(x) for x in (g.get("uids") or [])]
        for c0 in ((d.get("coordination") or {}).get("cross") or []):
            if c0.get("uid"):
                uids.append(str(c0["uid"]))
    # 2026-12-01：两个改动
    # ①补上「转发者」——`buzz` 卡的 §2.6/§2.75 印的正是这批号，之前名单里从来没有它们；
    # ②按议题轮转取号。原来 `uids` 是按 spam 行顺序拼的，cap=6 全被当天最早的议题
    #   吃掉（芯片卡实测「已核验 0 / 8 个号」），后来的议题永远核不到。
    try:
        _edges = db.client["monitor"]["diffusion_edges"].find(
            {}, {"uid": 1}).sort("at", -1).limit(400)
        uids += [str(e["uid"]) for e in _edges if e.get("uid")]
    except Exception as e:                             # noqa: BLE001
        _log(f"画像补料：读转发边失败 {type(e).__name__}: {e}")
    _by_topic: dict[str, list[str]] = {}
    for r in rows:
        d0 = r.get("detail") or {}
        if isinstance(d0, str):
            continue
        b0 = d0.get("batch") or {}
        _ks = [str(x) for x in (b0.get("batch_uids") or [])]
        for g in (b0.get("dup_groups") or []):
            _ks += [str(x) for x in (g.get("uids") or [])]
        _by_topic.setdefault(str(r.get("topic") or ""), []).extend(_ks)
    _round: list[str] = []
    while True:
        _added = False
        for _t, _us in _by_topic.items():
            if _us:
                _round.append(_us.pop(0))
                _added = True
        if not _added:
            break
    uids = list(dict.fromkeys(_round + uids))
    if not uids:
        return 0
    cache = DG.load_cache()
    # 「在缓存里」不等于「画像有内容」：只有 `p:uid`（领域）没有 `uid`（性别/粉丝）的号，
    # 原来会被当成已补过 → 卡上「性别 未知 10」（2026-12-02 塞尔达卡）。
    todo = [u for u in uids
            if (u not in cache) or not (cache[u].get("gender") or cache[u].get("fans"))][:cap]
    if not todo:
        return 0
    try:
        cli = HP._client(_load())
        got = DG.harvest(cli.s.get_json, todo, cap=cap, cache=cache, throttle=0.8)
        det = DG.harvest_details(cli.s.get_json, [g["uid"] for g in got if g.get("ok")],
                                 cap=cap, cache=cache)
        DG.save_cache(cache)
        _log(f"画像补料 · {len(got)} 个号 · 详情 {len(det)}")
        return len(got)
    except Exception as e:                             # noqa: BLE001
        _log(f"画像补料失败 {type(e).__name__}: {e}")
        return 0


def harvest_domains(cap: int = 20) -> int:
    """给证据号补「平时发什么领域」——每天最多 6 个号。

    为什么单独一个函数：领域画像要翻这个号最近 10 条博文（1 个请求/号），
    和「粉丝/性别/属地」那次核验不是同一件事，混在一起会把 cap 吃光。
    缓存键 `p:<uid>`，和 `src/evidence/domains.py` 读的是同一份 `data/vet/demog.json`。
    """
    try:
        from src.config import load as _load
        from src.mongo_store import MongoStore, as_db, default_db, default_uri
        from src import domain_profile as DP      # 不是 src.evidence.*（那会 ImportError，补料静默 0 个号）
        from scripts import hot_probe as HP
        import datetime as _dt
    except Exception as e:                             # noqa: BLE001
        _log(f"领域补料：import 失败 {type(e).__name__}: {e}")
        return 0
    day = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).strftime("%Y%m%d")
    db = as_db(MongoStore(default_uri(), default_db()))
    try:
        rows = list(db.client["spam"][day].find({}) if hasattr(db, "client")
                    else db[day].find({}))
    except Exception as e:                             # noqa: BLE001
        _log(f"领域补料：读 {day} 失败 {type(e).__name__}: {e}")
        return 0
    uids: list[str] = []
    for r in rows:
        d = r.get("detail") or {}
        if isinstance(d, str):
            continue
        b = d.get("batch") or {}
        uids += [str(x) for x in (b.get("batch_uids") or [])]
        for c0 in ((d.get("coordination") or {}).get("cross") or []):
            if c0.get("uid"):
                uids.append(str(c0["uid"]))
    # 2026-11-30：名单扩到「当天 buzz 卡的转发者 + 互动者」。
    # 起因：`buzz-好价.md` 的 §2.6/§2.75 印着「没核到（0 / 6 个号，缓存里没有）」——
    # 领域画像要单独翻每个号最近 10 条博文（1 请求/号），而这里原来只补当天
    # spam 批次的号，buzz 卡那两段从没进过名单。缓存实测 7,636 个号里只有 21 个有领域。
    try:
        words = [str(c.get("subject") or "") for c in
                 db.client["monitor"]["evidence_cards"].find(
                     {"day": day, "kind": {"$regex": "^buzz"}}, {"subject": 1})]
        words = [w for w in dict.fromkeys(words) if w]
        mids: list[str] = []
        for w in words[:5]:
            rows = list(db.client["monitor"]["hot_posts"].find(
                {"word": w}, {"uid": 1, "mid": 1}).sort("ts", -1).limit(150))
            uids += [str(r["uid"]) for r in rows if r.get("uid")]
            mids += [str(r["mid"]) for r in rows if r.get("mid")]
        if mids:
            for c1 in db.client["monitor"]["comments"].find(
                    {"mid": {"$in": mids[:400]}}, {"uid": 1}).limit(600):
                if c1.get("uid"):
                    uids.append(str(c1["uid"]))
        if words:
            _log("领域补料名单：%d 个 buzz 词 · %d 条评论" % (len(words), len(mids)))
    except Exception as e:                             # noqa: BLE001
        _log("领域补料名单（buzz）失败 %s: %s" % (type(e).__name__, e))

    try:
        _edges = db.client["monitor"]["diffusion_edges"].find(
            {}, {"uid": 1}).sort("at", -1).limit(400)
        uids += [str(e["uid"]) for e in _edges if e.get("uid")]
    except Exception as e:                             # noqa: BLE001
        _log("领域补料名单（转发边）失败 %s: %s" % (type(e).__name__, e))
    uids = list(dict.fromkeys(uids))
    # 缓存的读写都挂在 demog 上（`DG.load_cache/save_cache`）：
    # `domain_profile` 只提供 `verify()` 这一个写入动作，自己没有 load/save。
    from src.evidence import demog as DG0
    cache = DG0.load_cache()
    todo = [u for u in uids if ("p:" + u) not in cache][:cap]
    if not todo:
        return 0
    try:
        cli = HP._client(_load())
        n = DP.verify(cli.s.get_json, todo, cap=cap, cache=cache, throttle=1.0)
        _log(f"领域补料 · {n} 个号（缓存 {sum(1 for k in cache if k.startswith('p:'))}）")
        return n
    except Exception as e:                             # noqa: BLE001
        _log(f"领域补料失败 {type(e).__name__}: {e}")
        return 0


def prune_cache() -> int:
    """每天裁一次 demog 缓存（零请求）：缓存只增不减会长到 20MB，每次出卡都全量读。

    判据是条目自己的 `at`（核验时间），超过 `DEMOG_KEEP_DAYS`（默认 120 天）就丢。
    """
    try:
        from src.evidence import demog as DG
    except Exception as e:                             # noqa: BLE001
        _log(f"缓存裁剪：import 失败 {type(e).__name__}: {e}")
        return 0
    try:
        c = DG.load_cache()
        before = len(c)
        n = DG.prune(c)
        if n:
            DG.save_cache(c)
        _log(f"缓存裁剪 · {before} → {len(c)} 条（丢 {n}）")
        return n
    except Exception as e:                             # noqa: BLE001
        _log(f"缓存裁剪失败 {type(e).__name__}: {e}")
        return 0


def round_once(vet: bool, words: bool = False, claims: bool = False,
               young: bool = False, outcome: bool = False,
               uids: bool = False, mature: bool = False,
               domains: bool = False, scav: bool = False,
               dcard: bool = False, heat: bool = False,
               units: bool = False) -> None:
    # 0. 交互式出卡让路：`touch data/.cards_pause` 期间本进程整轮跳过。
    #    为什么需要：card 车道只有 0.136 qps（≈7 秒/令牌），后台每轮要 40~80 个令牌，
    #    人手动重出一张卡时会被它抽干桶 —— 实测一张 20 条帖的 buzz 卡等了 16 分钟
    #    （其中大部分时间在排队）。让路比提权重安全：后台晚 10 分钟没人看得出来。
    _pause = Path(str(ROOT)) / "data" / ".cards_pause"
    if _pause.exists():
        _log("检测到 data/.cards_pause —— 本轮让路（rm 掉该文件即可恢复）")
        return
    # 0.1 先补 monitor 夜里登记的报警（纯读库 + 写文件）
    drain_queue()
    # 0.2 补队列里刚写出的报警 spam 卡：出卡后立即发博文，不等轮末
    if os.environ.get("SPAM_PUBLISH_CARDS", "1") != "0":
        _run(["scripts.spam_publish", "--day", datetime.now(CST).strftime("%Y%m%d"),
              "--live"], timeout=1200.0)
    # 0.5 词条级判定扫描：零网络请求，只写 spam 判定行（不出卡，卡由第 1 步统一出）
    if units:
        _run(["scripts.unit_scan", "--limit", os.environ.get("CARDS_UNITS", "30"),
              "--hours", "24", "--no-card"], timeout=1800.0)
    # 1. 议题卡：纯读库，几乎不耗时
    # 2026-12-01：不再加 --alarms —— 每个被监测单元每天出一张卡（结论可为「未发现」），
    # 卡数从「报警的 5 个议题」变成「有判定行的全部单元」。--latest 只是防雪崩。
    _run(["scripts.evidence", "--days", "1", "--latest", "%d" % ALL_CARDS_LIMIT,
                              "--prof", os.environ.get("CARDS_PROF_EACH", "4")])
    # 1.1 第 1 步刚写的报警 spam 卡：出卡后立即发博文（同一轮内；与 0.2 的防重
    #     由 topic+锚点指纹负责，重复调用只会跳过已发项）
    if os.environ.get("SPAM_PUBLISH_CARDS", "1") != "0":
        _run(["scripts.spam_publish", "--day", datetime.now(CST).strftime("%Y%m%d"),
              "--live"], timeout=1200.0)
    # 2. 热度卡：舆情报警的 30 分钟桶，带归因（也是读库）
    if heat:
        _run(["scripts.evidence_heat", "--hours", "2", "--write", "--limit", "3"])
    # 3. 同稿核验：要发请求，单独控制频率
    if vet:
        _run(["scripts.vet_dups", "--hours", "24", "--write"], timeout=1200.0)
        # 3.5 证据号画像补料：每小时最多 6 个号，攒起来给 subject 卡的「批次号画像」用
        harvest_profiles(int(os.environ.get("CARDS_PROF_CAP", "12")))
        # 3.6 领域画像：每天最多 6 个号（翻最近 10 条博文分域），回答「这批号平时在哪个领域活动」
        if domains:
            harvest_domains(20)
            prune_cache()
    # 4. 词条卡（热搜词级别的外部证据）——2026-11-26 接进来。
    #    此前 `evidence_words` 没有任何常驻在调（只有 docs 和测试引用它），
    #    所以「时政/经济/金融/文化/历史」的卡从来没被生产过：候选池修好了也没人跑。
    #    代价：一个词 40~80 个请求，card 车道 0.048 qps → 单轮 25~50 分钟，
    #    期间本进程被占住（drain_queue 会推迟），所以默认 6 小时一次、每次只做 2 个词。
    if False:      # 词条卡已独立成 scripts/words_watch.py 常驻（2026-11-26）
        _run(["scripts.evidence_words", "--hours", "12", "--limit", "2",
              "--reg", "--reg-budget", "12"], timeout=3000.0)


    if uids:
        # 跨词条同文号：以 uid 为主键（议题只是它的一个维度）。
        # 纯读库聚合，零请求 —— 与「按议题判水军」是两条独立的线，
        # 因为 93.9% 的号只出现在 1 个议题里，单议题窗口结构上看不见这批号。
        # `--vet 30`：顺带核 30 个号的粉丝/属地（1~2 请求/号，走 demog 缓存增量补，
        # 池子约 450 个 → 每 6 小时 30 个，4 天走完一遍）。
        # 2026-11-26 复盘：这张卡**不出卡**了（用户判定为「名单」而非「案卷」）。
        # 原因见 docs/water_army.md：底层水军号一年一换，任何「找同一批号复现」的判据
        # 都注定空手 —— 它抓到的是买粉大V 与媒体分发网。uid 时间线保留为**工具**
        # （`bash mongo.sh uids` / `mongo.sh uidtime`），只用来查个案、不再自动写卡。
        _run(["scripts.spam_uids", "--days", "7", "--no-media", "--vet", "30"],
             timeout=1800.0)

    if outcome:
        # 回填「这条帖后来怎样」：出卡 ≥24h 的卡抓一次现值，算增量与是否上热榜。
        # 没有它，卡上的定性永远没有兑现率（这正是抽象度线踩过的坑）。
        _run(["scripts.backfill_outcomes", "--min-age-h", "24", "--limit", "12",
              "--write"], timeout=900.0)

    if young:
        # 趁转发还少时抓全链（20~400 转 = 1~20 页，一次能翻到底）。
        # 等它涨到几万转，接口只给最近几十条，「谁先转的」就永远答不出。
        # 代价：每条 1~20 页 ≈ 10~180 秒，所以默认 30 分钟一次、每次 2 条。
        # 2026-11-26 收紧：≤12h/≥20 转 的候选在库里只有 8 条，且大多已过起量期。
        # 改成 ≤3h/≥5 转、每 10 分钟一轮 —— 这时候链短（1~5 页），一次能翻到底，
        # 覆盖率天然接近 100%，「首发」才配写回「首发」（否则永远只是「可及最早」）。
        _run(["scripts.young_chain", "--write", "3", "--limit", "12",
              "--max-age-h", "3", "--min-reposts", "5", "--max-reposts", "400"],
             timeout=900.0)

    if claims and os.environ.get("CLAIM_WATCH_CARDS", "1") != "0":
        # claim 卡（`scripts.claim_watch`）：2026-12-15 起 claim 的用法定在这里——
        # 专门做三种材料：软水军线索（跨号同稿长文）、说法扩散、早期谣言线索。
        # 只读库、不发请求，写卡走 card 车道。停：CLAIM_WATCH_CARDS=0（不用删命令）。
        day = datetime.now(CST).strftime("%Y%m%d")
        _run(["scripts.claim_watch", "--day", day, "--write", "--limit", "4"],
             timeout=900.0)

    if claims and os.environ.get("CLAIM_EVENT_CARDS") == "1":
        # 事件说法卡（`scripts.event_claim_card`）：单位是**事件**，不是「一条帖被转了多少次」。
        # 2026-12-08 起接管说法线：≥5 帖的说法簇里 99.2% 是单源（整簇 = 一条原帖的转发），
        # 那是传播、buzz 已在测；只有事件内才同时存在 3~27 种不同说法（中位 9）。
        #
        # **2026-12-08 晚起默认停用**（用户：「停止 claim 卡，让出额度，等我思考好这个
        # claim 的用法」）。这一步本身零请求、只花 card 车道 ~28 秒，停它省不下多少额度；
        # 停的原因是**方向未定**，继续出卡只会制造读者不看的文件。
        # 恢复方式：CLAIM_EVENT_CARDS=1 重载 cards，或手工
        #   bash mongo.sh eclaim --auto 3 --write
        _run(["scripts.event_claim_card", "--auto", "3", "--days", "3", "--write"],
             timeout=900.0)

    if claims and os.environ.get("CLAIM_CLUSTER_CARDS") == "1":
        # 旧的说法簇卡（claim_card）：**默认不再出卡**，命令保留可手动跑：
        #   bash mongo.sh claim <词条>            （或 python -m scripts.claim_card --word X）
        # 为什么停：99.2% 的说法簇是单源（一条原帖被转 N 次），它描述的是传播，
        # 与 buzz 重复；真要比较「几点说法对不对得上」，单位得换成事件（见上）。
        # 需要临时恢复：CLAIM_CLUSTER_CARDS=1 重载 cards。
        _run(["scripts.claim_card", "--days", "1", "--min-uids", "8",
              "--seeds", "1", "--pages", "6", "--demog", "8", "--comments", "2",
              "--write"], timeout=2400.0)


    if scav:
        # 按「券词/福利词/评分词」搜一轮：这三个域的投放不为曝光，热搜层采不到，
        # 只能按动作词搜（一次 6 个词 × 2 页 ≈ 20 秒，走 card 车道）。
        _run(["scripts.scavenge_domains", "--pages", "2", "--per-domain", "4"],
             timeout=900.0)

    if dcard:
        # 领域打法卡（电商带货/影视控评/游戏营销）：数据全在库里（hot_posts + posts），
        # **零额外请求**，所以可以每天白拿几张。挑的是「1 分钟内 ≥3 个号」的词条，
        # 不是帖数最多的（帖多的往往是自然讨论）。
        _run(["scripts.domain_card", "--auto", "1", "--days", "3", "--write"],
             timeout=600.0)

    if mature:
        # 热搜抽象帖的「成熟度」回填：判形态时它们 p90 只有 4 个赞，0 赞不能说明没价值
        # （发布龄中位 0.7 小时），要等 12~24 小时再看真实互动。
        # 走 card 车道：other 车道 0.024 qps（40 秒/请求），60 条要 40 分钟，实测被饿死。
        _run(["scripts.mature_hot", "--min-age-h", "12", "--limit", "40"],
             timeout=1200.0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--every", type=float, default=900, help="出卡间隔秒")
    ap.add_argument("--vet-every", type=float, default=3600, help="同稿核验间隔秒（0=不做）")
    ap.add_argument("--words-every", type=float, default=0,
                    help="已废弃：词条卡搬到 scripts/words_watch.py（这里保留参数只为旧脚本不报错）")
    ap.add_argument("--young-every", type=float, default=600,
                    help="年轻链间隔秒（0=不抓）；趁转发少时抓全")
    ap.add_argument("--outcome-every", type=float, default=21600,
                    help="每几秒回填一次卡片结果（默认 6 小时）")
    ap.add_argument("--claims-every", type=float, default=7200,
                    help="说法卡间隔秒（0=不做）；单卡 10~15 分钟，别调太小")
    ap.add_argument("--heat-every", type=float, default=0,
                    help="热度卡间隔秒（0=不做）；A 步骤后默认关，需要时手工 bash mongo.sh trend")
    ap.add_argument("--uids-every", type=float, default=0,
                    help="跨词条同文号卡的间隔秒（0=不做）；纯读库，很便宜")
    ap.add_argument("--mature-every", type=float, default=21600,
                    help="热搜抽象帖成熟度回填间隔秒（0=不做）；默认 6 小时 40 条")
    ap.add_argument("--domcard-every", type=float, default=0,
                    help="领域打法卡间隔秒（每轮 1 张，零请求，0=不做）")
    ap.add_argument("--units-every", type=float, default=21600,
                    help="词条级判定扫描间隔秒（0=不做）：只写判定行，不出卡")
    ap.add_argument("--scavenge-every", type=float, default=21600,
                    help="按券词/福利词搜一轮的间隔秒（0=不做）；6 个词约 20 秒")
    ap.add_argument("--domains-every", type=float, default=86400,
                    help="领域画像补料间隔秒（0=不做）；每天 6 个号，1 请求/号")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()

    last_heat = 0.0
    last_vet = 0.0
    last_words = 0.0
    last_claims = 0.0
    last_young = 0.0
    last_outcome = 0.0
    last_uids = 0.0
    last_mature = 0.0
    last_domains = 0.0
    last_scav = 0.0
    last_dcard = 0.0
    last_units = 0.0
    while True:
        if os.path.exists(STOP_FILE):
            _log("看到 data/.cards_stop → 退出")
            try:
                os.remove(STOP_FILE)
            except OSError as _e:                 # noqa: BLE001
                # 删不掉就意味着下一轮又看到停止文件，会连环退出却不生效
                print("  ⚠ 删除 %s 失败（%s），下一轮还会看到它" % (STOP_FILE, _e))
                safe.skip("cards_watch.stop_file", _e)
            return 0
        now = time.time()
        # 一次只跑一件「重活」：这五件每一件都要几十个请求（说法卡 60~90、
        # 年轻链最多 900 秒、回填 12 张卡、同文号 30 个主页），串在同一轮里
        # 会把 card 车道塞满（实测出现过桶里长期 39/40 的积压），
        # 后面轮次排队、超时的子任务还被 timeout 掐断 → 产出一张卡都记不上。
        # 所以按优先级只放一件过去，其余保持「未跑」状态（last_* 不动），下一轮再来。
        # "us" = 词条级判定扫描（scripts/unit_scan --no-card）：零网络请求，
        # 只写 spam 判定行。2026-12-05 事故：它一直没接定时，昨天 372 行判定
        # 是手工跑的，今天只有 monitor 那 6 个对象 → spam 卡从 30 张掉到 8 张。
        PRIORITY = ("cl", "yg", "oc", "mt", "ud", "us", "dc", "vet")
        due = {
            "vet": a.vet_every > 0 and (now - last_vet) >= a.vet_every,
            "words": False,          # 已废弃：词条卡搬到 scripts/words_watch.py
            "cl": a.claims_every > 0 and (now - last_claims) >= a.claims_every,
            "yg": a.young_every > 0 and (now - last_young) >= a.young_every,
            "oc": a.outcome_every > 0 and (now - last_outcome) >= a.outcome_every,
            "ud": a.uids_every > 0 and (now - last_uids) >= a.uids_every,
            "mt": a.mature_every > 0 and (now - last_mature) >= a.mature_every,
            "sc": a.scavenge_every > 0 and (now - last_scav) >= a.scavenge_every,
            "dm": a.domains_every > 0 and (now - last_domains) >= a.domains_every,
            "dc": a.domcard_every > 0 and (now - last_dcard) >= a.domcard_every,
            "us": a.units_every > 0 and (now - last_units) >= a.units_every,
        }
        # 领域打法卡是零请求的（只读库，~10 秒），不该和「说法卡/补料」抢那一个名额：
        # 它在 PRIORITY 里排第 6，实测一晚上都被 cl/yg 压着永远轮不到。先把它捞出来。
        _dc_keep = bool(due.get("dc"))
        todorun = [k for k in PRIORITY if due.get(k)]
        for k in todorun[1:]:
            due[k] = False
        vet, words, cl, yg, oc, ud, mt = (due["vet"], due["words"], due["cl"],
                                          due["yg"], due["oc"], due["ud"], due["mt"])
        dm = bool(due.get("dm"))
        sc = bool(due.get("sc"))
        dc = bool(due.get("dc")) or _dc_keep
        us = bool(due.get("us")) and not any((cl, yg, oc, mt, ud))
        heat_due = a.heat_every > 0 and (now - last_heat) >= a.heat_every
        if heat_due:
            last_heat = now
        if vet:
            last_vet = now
        if cl:
            last_claims = now
        if yg:
            last_young = now
        if oc:
            last_outcome = now
        if ud:
            last_uids = now
        if mt:
            last_mature = now
        if dm:
            last_domains = now
        if sc:
            last_scav = now
        if dc:
            last_dcard = now
        if us:
            last_units = now
        t0 = time.time()
        round_once(vet, words, cl, yg, oc, ud, mt, dm, sc, dc,
                   heat=heat_due, units=us)
        try:
            from src import heartbeat as HB
            HB.beat("cards", items_out=int(CARDS_MADE.get("n", 0)),
                    took_s=time.time() - t0,
                    extra={"vet": bool(vet), "words": bool(words),
                           "claims": bool(cl), "outcome": bool(oc), "uids": bool(ud),
                           "mature": bool(mt), "dcard": bool(dc)})
        except Exception as e:
            safe.skip(__file__, e)
            pass
        _log(f"本轮完成 · {time.time() - t0:.0f}s"
             + ("（含核验）" if vet else "") + ("（含词条卡）" if words else "")
             + ("（含说法卡）" if cl else "") + ("（含年轻链）" if yg else "")
             + ("（含回填）" if oc else "") + ("（含同文号）" if ud else "")
             + ("（含成熟度）" if mt else "") + ("（含券词搜）" if sc else ""))
        if not a.loop:
            return 0
        time.sleep(max(60.0, a.every - (time.time() - t0)))


if __name__ == "__main__":
    sys.exit(main())
