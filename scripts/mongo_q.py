#!/usr/bin/env python
"""查 MongoDB 里的采集数据。

monitor 已经改成抓完直接写库（`src/mongo_store.py`），`data/monitor` 不再生成。
`import` 那条路留着只为把 `data/_archive/monitor-*.tar.gz` 解出来的旧备份捞回来。

导完之后 `mongo` 好用，但每次都要手写 aggregate 也烦。这个脚本给几个常用视图：

    python -m scripts.mongo_q dbs                        # 有哪些库、集合、条数
    python -m scripts.mongo_q days presup 20261113        # 按原帖日期分组（这就是「按年月日看」）
    python -m scripts.mongo_q days monitor posts
    python -m scripts.mongo_q show presup 20261113        # 头几条，时间排好版
    python -m scripts.mongo_q recent whistle 女司机 5      # 最新 5 条
    python -m scripts.mongo_q find presup 20261113 '{"hit": true}'
    python -m scripts.mongo_q topics                      # 每个议题多少帖、时间跨度
    python -m scripts.mongo_q timeline monitor posts 女司机  # 某议题按天
"""
from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.endpoints import E

MON = ROOT / "data" / "monitor"
CST = timezone(timedelta(hours=8))
SKIP_DB = {"admin", "config", "local"}

def _resolve_uri(uri: str = "") -> str:
    """命令行没给就读 .env；都没有就报错。"""
    if uri:
        return uri
    from src.mongo_store import default_uri
    return default_uri()


# 每条文档都可能有这三种时间，展示时按这个顺序
TIME_FIELDS = ("when_iso", "fetched_iso", "at_iso")


def _client(uri: str):
    from pymongo import MongoClient
    return MongoClient(uri, serverSelectionTimeoutMS=5000)


def _fmt_ts(ts) -> str:
    try:
        ts = float(ts or 0)
    except (TypeError, ValueError):
        return ""
    if ts <= 0:
        return ""
    return datetime.fromtimestamp(ts, CST).strftime("%Y-%m-%d %H:%M:%S")


def cmd_hits(uri: str, db_name: str) -> int:
    """每条检测线每天存了多少、命中多少。

    结构是「库 = 线，集合 = 日，`module` 字段 = 哪条判据」。
    `whistle.20261114` 里躺着这一天狗哨线的四类记录：
    whistle（议题结论）/ presup（逐帖预设）/ irony（反讽）/ attitude（态度）。

    看这个比看 `dbs` 有用 —— 某天 `presup` 200 条、命中 0，
    一眼就是「跑了但没测出东西」，而不是「检测器没跑」。
    """
    c = _client(uri)
    mods = ("whistle", "presup", "irony", "attitude", "rumor", "early", "spam")
    lines = ("whistle", "rumor", "spam")
    names = set(c.list_database_names())
    print(f"{'线.日':<20}{'判据':<10}{'条数':>7}{'命中':>7}")
    print("-" * 46)
    for line in lines:
        if line not in names:
            continue
        for day in sorted(c[line].list_collection_names()):
            coll = c[line][day]
            tag = f"{line}.{day}"
            for m in mods:
                if m not in (line, "presup", "irony", "attitude", "early"):
                    continue
                n = coll.count_documents({"module": m})
                if not n:
                    continue
                h = coll.count_documents({"module": m, "hit": True})
                note = ""
                if m == "attitude":
                    # attitude 是**描述性**判据：它给出每条帖的实体和褒贬，
                    # 聚合后的「褒贬单向」由 whistle 那条算（neg_ratio）。
                    # 它自己的 hit 恒为 False，不标注的话看着像「没跑」。
                    note = "   ← 描述性：hit 恒 0，看 whistle 行的 neg_ratio"
                print(f"{tag:<20}{m:<10}{n:>7}{h:>7}{note}")
                tag = ""
            if tag == f"{line}.{day}":
                print(f"{tag:<20}{'（空）':<10}{0:>7}{0:>7}")
    print()
    print("命中=0 不是没跑，是那天确实没测出东西（看 detail.skip 里的原因）。")
    return 0

def _dw(s: str) -> int:
    """终端显示宽度：中文/全角算 2 列。

    `%-12s` 数的是**字符数**，中文标题按字符补空格就会比数据行短一半，
    表格永远是歪的 —— 这是这项目里反复出现的排版坑，统一走这里。
    """
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
               for ch in str(s))


def _pad(s, n: int, right: bool = False) -> str:
    pad = " " * max(0, n - _dw(s))
    return (pad + str(s)) if right else (str(s) + pad)


def _dash(v) -> str:
    """没有这个指标时打印 `-`，不要打印 0 —— 0 是「查过，一个人都没有」，
    缺失是「这一版还没采这个字段」，两件事在时间线上必须能分开。"""
    return "-" if v is None else str(v)


def _dist(d: dict, order: list[str] | None = None) -> str:
    """分布 dict → `normal 14 · star 2`，按数量降序。"""
    if not d:
        return "-"
    items = sorted(d.items(), key=lambda kv: (-kv[1], str(kv[0])))
    if order:
        rank = {k: i for i, k in enumerate(order)}
        items.sort(key=lambda kv: (rank.get(kv[0], 99), -kv[1]))
    return " · ".join("%s %d" % (k, v) for k, v in items)


def cmd_post(uri: str, db_name: str, args) -> int:
    """单条帖的热度时间线：转评赞怎么涨、多少人在转、转的是些什么人。

    数据源 `post_stats`（时序集合）—— 每次回访写一个点。
    回访节奏由 `monitor` 的 `REVISIT_N` 决定，间隔由 `watched(gap_s)` 决定。
    """
    db = _client(uri)[db_name]
    mid = str(args.mid)
    post = db["posts"].find_one({"mid": mid})
    if not post:
        print(f"库里没有这条帖：{mid}")
        print("先跑一轮把它抓进来，或者用 gather 手工加： bash mongo.sh watch %s" % mid)
        return 0
    print("帖 %s" % mid)
    print("  %s · %s" % (post.get("name") or "?", post.get("when_iso") or "?"))
    print("  " + (post.get("text") or "")[:120].replace(chr(10), " "))
    print()

    pts = list(db["post_stats"].find({"meta.mid": mid}, {"_id": 0}).sort("at", 1))
    if not pts:
        print("还没有热度点 —— 它还在关注列表里等着回访：")
        print("  bash 监控.sh once        # 跑一轮就有第一个点")
        return 0

    if len(pts) > args.n:
        pts = pts[-args.n:]
    cols = [("时间", 12), ("转发", 9), ("评论", 9), ("赞", 10),
            ("转发者", 8), ("页", 4), ("评论者", 8), ("重合", 6),
            ("同文簇", 7), ("涨转发", 8)]
    print("".join(_pad(t, w, right=True) for t, w in cols))
    print("-" * sum(w for _, w in cols))
    prev = None
    for p in pts:
        t = p.get("at")
        ts = t + timedelta(hours=8) if t else None
        hh = ts.strftime("%m-%d %H:%M") if ts else ""
        delta = ""
        if prev is not None:
            dr = (p.get("reposts") or 0) - (prev.get("reposts") or 0)
            if dr:
                delta = "+%d" % dr
        cells = [hh,
                 str(p.get("reposts") or 0),
                 str(p.get("comments") or 0),
                 str(p.get("likes") or 0),
                 _dash(p.get("n_reposters")),
                 _dash(p.get("repost_pages")),
                 _dash(p.get("n_commenters")),
                 _dash(p.get("n_both")),
                 _dash(p.get("dup_n")),
                 delta]
        print("".join(_pad(c, w, right=True) for c, (_, w) in zip(cells, cols)))
        prev = p

    print()
    print("转发者 / 评论者 是**不同账号数**（不是条数）：转发链和评论区各翻几页去重后数人头。")
    print("页 = 这次翻了几页转发链（一页 9 个）。**广度只在页数相同的两个点之间可比** ——")
    print("    1 页 → 2 页会让转发者数从 9 跳到 18，那不是扩散，是采样变深。")
    print("重合 = 既转发又评论的账号数，越高越像同一批人在两个动作里跟进，而不是自然扩散。")
    print("同文簇 = 这条帖所在议题里、与它文本几乎相同的帖数（复读/刷屏）。它会随搬运长大，")
    print("        而转评赞看不出来 —— 所以每个点都记一份。")

    if len(pts) >= 2:
        a, b = pts[0], pts[-1]
        ta = (a.get("at") or 0)
        tb = (b.get("at") or 0)
        # Mongo 存 UTC（naive），相减得到秒数，折算成小时
        hours = (tb - ta).total_seconds() / 3600.0 if ta and tb else 0.0
        print()
        print("热度（%d 个点 · 跨 %.1f 小时）" % (len(pts), hours))
        print("  这一段：转发 %+d · 评论 %+d · 赞 %+d" % (
            (b.get("reposts") or 0) - (a.get("reposts") or 0),
            (b.get("comments") or 0) - (a.get("comments") or 0),
            (b.get("likes") or 0) - (a.get("likes") or 0)))
        if hours > 0:
            print("  折合每小时：转发 %.1f · 评论 %.1f · 赞 %.1f" % (
                ((b.get("reposts") or 0) - (a.get("reposts") or 0)) / hours,
                ((b.get("comments") or 0) - (a.get("comments") or 0)) / hours,
                ((b.get("likes") or 0) - (a.get("likes") or 0)) / hours))
        # 广度变化：只有两个点都采到、且抽样页数相同才算。
        # 页数不同直接不打印 —— 打了就是一条假的「扩散」曲线。
        pa, pb = a.get("repost_pages"), b.get("repost_pages")
        if a.get("n_reposters") is not None and b.get("n_reposters") is not None:
            if pa is None or pb is None:
                # 旧点（加这个字段之前写的）没记抽样深度，比较是没根据的
                print("  广度：转发者 %d → %d（旧点没记抽样页数，不能确认可比）" % (
                    a["n_reposters"], b["n_reposters"]))
            elif pa != pb:
                print("  广度：转发者 %d → %d，但抽样页数不同（%d → %d 页），不比"
                      % (a["n_reposters"], b["n_reposters"], pa, pb))
            else:
                print("  广度：转发者 %d → %d（%+d）" % (
                    a["n_reposters"], b["n_reposters"],
                    b["n_reposters"] - a["n_reposters"]))

    # 账号属性只对**最近一个点**展开：这是「现在转它的是些什么人」。
    # 每个点都摊开会把屏幕刷满，而属性分布的形状通常比它的漂移更值得看。
    last = pts[-1]
    if last.get("uid_kinds") or last.get("fans") or last.get("genders"):
        n = last.get("n_reposters") or 0
        pg = last.get("repost_pages")
        print()
        print("账号属性（最后一点 · 转发者 n=%s%s）" % (
            n or "-", "，前 %d 页" % pg if pg else ""))
        print("  认证：" + _dist(last.get("uid_kinds"),
                                ["normal", "person", "org", "media", "gov", "star", "other"]))
        if last.get("fans"):
            print("  粉丝：" + _dist(last.get("fans"),
                                    ["0-99", "100-999", "1k-9.9k", "10k-99k",
                                     "100k+", "未知"]))
        if last.get("genders"):
            print("  性别：" + _dist(last.get("genders"), ["m", "f", "u"]))
    return 0


def cmd_watch(uri: str, db_name: str, args) -> int:
    """看 / 加关注帖。这些帖每轮会被回访，攒出热度时间线。

    队列顺序和 `MongoStore.watched()` 一致（热度降序、同热度最久没看的先），
    这样屏幕上第一行就是下一轮真正会去回访的帖。
    """
    db = _client(uri)[db_name]
    if args.mid:
        mid = str(args.mid)
        post = db["posts"].find_one({"mid": mid}, {"topic": 1, "reposts": 1,
                                                   "comments": 1, "likes": 1}) or {}
        if not post:
            print("库里没有这条帖：%s —— 先跑一轮把它抓进来" % mid)
            return 1
        heat = (int(post.get("reposts") or 0) + int(post.get("comments") or 0)
                + int(post.get("likes") or 0))
        # 和 MongoStore.watch 同一套写法：热度和议题每次更新，
        # why / last_at 只在插入时写（$set 与 $setOnInsert 不能碰同一个字段）。
        db["watched"].update_one(
            {"mid": mid},
            {"$set": {"topic": post.get("topic") or "", "heat": heat},
             "$setOnInsert": {"mid": mid, "why": "manual",
                              "added": time.time(), "last_at": 0.0}},
            upsert=True)
        print("已加入关注：%s（热度 %d）" % (mid, heat))
        return 0
    rows = list(db["watched"].find({}, {"_id": 0})
                .sort([("heat", -1), ("last_at", 1)]).limit(args.n))
    if not rows:
        print("关注列表是空的 —— 热帖和检测命中的帖会自动进来，也可以手工加：")
        print("  bash mongo.sh watch <mid>")
        return 0
    cols = [("mid", 19, False), ("议题", 10, False), ("热度", 9, True),
            ("原因", 8, False), ("轮次", 6, True)]
    print(" ".join(_pad(t, w, right=r) for t, w, r in cols) + "  上次回访")
    print("-" * 78)
    for r in rows:
        la = r.get("last_at") or 0
        hh = (datetime.fromtimestamp(la, CST).strftime("%m-%d %H:%M") if la else "从没")
        why = r.get("why") or "-"
        if r.get("hit") and why != "hit":
            why += "+命中"
        cells = [str(r.get("mid") or ""), r.get("topic") or "-",
                 str(r.get("heat") or 0), why, str(r.get("rounds") or 0)]
        print(" ".join(_pad(c, w, right=r_) for c, (_, w, r_) in zip(cells, cols))
              + "  " + hh)
    print()
    print("热度 = 转发+评论+赞，回访按它排 —— 0 转发的帖回访十遍也画不出曲线。")
    print("轮次 = 已经回访过几次；0 表示还没攒到第一个点。")
    return 0


def cmd_prune_likes(uri: str, db_name: str, args) -> int:
    """删掉点赞不足的**搜索帖**，让历史数据对齐现在的采集门槛。

    为什么需要这一步：门槛是后加的，之前抓进来的冷帖还在库里，检测的
    `跨帖窗口` 照样吃它们 —— 门槛只对新抓的帖生效，等于要等这些老帖
    一条条过期（`SEEN_LOOKBACK_H` 只是不重抓，不会删）。

    默认**不删转发链来的帖**（`src=repost`）：那批本来就没多少赞，
    采集门槛也没拦它们，删了等于把广度砍掉。
    """
    db = _client(uri)[db_name]
    q = {"likes": {"$lt": args.floor}}
    if not args.all_src:
        q["src"] = {"$ne": "repost"}
    n = db["posts"].count_documents(q)
    total = db["posts"].count_documents({})
    print("库 %s · 帖 %d 条 · 点赞 < %d 的 %d 条（%.0f%%）"
          % (db_name, total, args.floor, n, 100.0 * n / max(1, total)))
    print()
    print("%-12s%8s%8s" % ("议题", "冷帖", "总数"))
    print("-" * 30)
    for t in sorted(db["posts"].distinct("topic")):
        qt = dict(q, topic=t)
        print("%-12s%8d%8d" % (t or "(无)",
                               db["posts"].count_documents(qt),
                               db["posts"].count_documents({"topic": t})))
    print()
    if not n:
        print("没有要删的。")
        return 0
    if not args.yes:
        print("这是试算。确认要删就加 --yes：")
        print("  bash mongo.sh prune-likes %d --yes" % args.floor)
        return 0
    res = db["posts"].delete_many(q)
    print("已删 %d 条。检测窗口下一轮就只剩够热的帖。" % res.deleted_count)
    return 0


def _full_text_of(payload: dict) -> tuple[str, str]:
    """`statuses/show` 的返回 → (截断版, 全文)。

    长文在 `longText.longTextContent` 里（`isLongText=True` 时），
    短帖只有 `text`。两版都过 `plain_text` —— 库里不存 HTML。
    """
    from src.mongo_store import plain_text
    d = payload or {}
    short = plain_text(d.get("text"))
    long_txt = plain_text(((d.get("longText") or {}).get("longTextContent")) or "")
    return short, (long_txt or short)



_ENTITY_KINDS = (
    ("机构/媒体", ("报", "台", "网", "局", "委", "院", "校", "公司", "品牌", "官方",
                   "媒体", "警方", "医院", "银行", "集团", "法院", "平台")),
    ("动物", ("猫", "狗", "动物", "宠物")),
    ("群体/身份", ("人", "们", "男", "女", "妈", "爸", "姐", "妹", "哥", "弟", "孩",
                   "汉", "妇", "司机", "老师", "博主", "网友", "粉", "黑", "党", "圈",
                   "族", "者", "人士", "up主", "姐妹")),
    ("事件/套路", ("诈骗", "骗局", "套路", "事件", "事故", "案件", "判决", "新闻", "瓜")),
    ("概念/议题", ("主义", "议题", "权", "文化", "制度", "现象", "话术", "叙事", "框架")),
)


def _entity_kind(name: str) -> str:
    """实体类型（启发式）。

    只回答「这是什么东西」：群体/身份、机构媒体、动物、事件套路、概念议题。
    没有实体链接库可用，按后缀和关键词判 —— 判不出的一律「其他」。
    """
    n = str(name or "")
    for kind, keys in _ENTITY_KINDS:
        if any(k in n for k in keys):
            return kind
    return "其他"


def _presup_words(text: str, limit: int = 5) -> list[str]:
    """这条帖自己的预设词（名词）。

    `presup_clf.judge()` 只给「有/无预设」，不给「预设是什么」。要说明白就得
    现算一遍名词 —— 用和议题级 `presup_frame` 同一套分词，口径才不会分叉。
    """
    try:
        from scripts.presup_frame import nouns_of
        ws = list(nouns_of(text or ""))
    except Exception:                             # noqa: BLE001
        return []
    out: list[str] = []
    for w in ws:
        if w and w not in out:
            out.append(w)
    return out[:limit]


def _rumor_reason(verdict: str, score: float, cl: dict | None) -> list[str]:
    """「为什么是这个结论」—— 把判据的算术摊开。"""
    if verdict == "疑似谣言":
        L = ["分数 %.2f ≥ 0.60 → 疑似谣言" % score]
    elif verdict == "需核查":
        L = ["分数 %.2f 落在 0.40~0.60 → 需核查（说法可疑，证据还不够硬）" % score]
    elif verdict == "单一来源":
        L = ["分数 %.2f < 0.40 → 单一来源（只有一个人在说，还没扩散）" % score]
    elif verdict == "正常讨论":
        L = ["分数 0 → 没有跨账号复现的断言，判正常讨论"]
    else:
        L = ["结论：%s（分数 %.2f）" % (verdict, score)]
    if cl:
        spread = cl.get("spread") or 0
        hedge = cl.get("hedge") or 0
        mat = cl.get("material") or 0
        coh = cl.get("cohesion") or 0
        L.append("簇证据：这条断言出现在 %s 条帖 / 跨 %s 个号（%s）"
                 % (cl.get("posts"), spread,
                    "已扩散" if spread >= 2 else "只有一家在说"))
        L.append("  · 材料（图/视频/链接）：%s —— 无材料说明说法没有凭据"
                 % ("%s 条带" % mat if mat else "0 条"))
        L.append("  · 模糊限定（据说/听说/网传）：%s 处 —— 有的话来源不可核实" % hedge)
        L.append("  · 簇内文本相似度 %.2f —— 越高越像同一句话被复制转发" % coh)
    return L


def cmd_report(uri: str, db_name: str, args) -> int:
    """一条帖的完整档案：它自己 + 它所属的议题 + 判定依据。

    报告串四个集合，顺序就是数据流向：

        monitor.posts       这条帖是什么（正文/作者/互动）
        monitor.post_stats  它热得怎么样（转评赞时间线 + 转发者构成）
        whistle.<日>        它被判成什么（实体/褒贬/预设/反讽）
        monitor.obs         它所属议题怎么走（议题级时间线）

    `post_stats` 按 mid 分组、`obs` 按 topic 分组，两者**没有共享键** ——
    「帖 → 议题」这层只能靠 `posts.topic` 手工接上。
    """
    db = _client(uri)[db_name]
    mid = str(args.mid)
    post = db["posts"].find_one({"mid": mid}, {"_id": 0})
    if not post:
        print("posts 里没有这条帖：%s" % mid)
        print("（可能被采集门槛挡掉、被清理，或还没抓进来）")
        return 1
    topic = post.get("topic") or ""
    W = _client(uri)[getattr(args, "line", "") or "whistle"]
    days = sorted([d for d in W.list_collection_names() if d.isdigit()], reverse=True)

    print("=" * 88)
    print("① 帖 · monitor.posts")
    print("=" * 88)
    print("  mid     %s" % mid)
    print("  议题    %s · 来源 %s%s" % (topic, post.get("src") or "-",
                                       "（关键词：%s）" % post.get("kw") if post.get("kw") else ""))
    print("  作者    %s（uid %s）" % (post.get("name") or "-", post.get("uid") or "-"))
    print("  发布    %s" % (post.get("when_iso") or "-"))
    print("  互动    赞 %s · 转 %s · 评 %s" % (post.get("likes"), post.get("reposts"),
                                              post.get("comments")))
    if post.get("verified_type") is not None or post.get("followers") is not None:
        from src.mongo_store import fan_bucket, kind_of
        print("  作者属性 认证 %s · 粉丝 %s（%s）" % (
            kind_of(post.get("verified_type")), post.get("followers"),
            fan_bucket(post.get("followers"))))
    if post.get("text_truncated"):
        print("  ⚠ 正文是微博给的截断版：bash mongo.sh fulltext %s --save" % mid)
    print()
    print("  " + _plain_text(post.get("text") or "")[:args.width].replace(chr(10), " "))
    # 配图信息：图形态 + 截图里的字。微博上大量内容是别的平台的截图，
    # 正文只有几个字，真正的信息在图里 —— 复核时不该逼人去点图。
    if post.get("img_kind") or post.get("ocr_text"):
        print("  图    %s%s" % (post.get("img_kind") or "-",
                                "（置信度 %.2f）" % (post.get("img_sim") or 0)
                                if post.get("img_sim") else ""))
    if post.get("ocr_text"):
        print("  【截图文字 %d 字】%s" % (post.get("ocr_n") or 0,
                                    _plain_text(post["ocr_text"])[:args.width]
                                    .replace(chr(10), " ")))
    print()

    print("=" * 88)
    print("② 帖的时间线 · monitor.post_stats（热度 + 转发者构成）")
    print("=" * 88)
    pts = list(db["post_stats"].find({"meta.mid": mid}, {"_id": 0}).sort("at", 1))
    if not pts:
        print("  还没有热度点 —— 只有「关注列表」里的帖会被回访：")
        print("    bash mongo.sh watch %s     # 加入关注，下轮就有第一个点" % mid)
    else:
        cols = [("时间", 19, False), ("转发", 7, True), ("评论", 7, True), ("赞", 9, True),
                ("转发者", 6, True), ("评论者", 6, True), ("重合", 5, True),
                ("Δ转发", 7, True)]
        print("  " + " ".join(_pad(t, w, right=r) for t, w, r in cols))
        print("  " + "-" * 76)
        prev = None
        for o in pts:
            d_rep = "" if prev is None else "%+d" % ((o.get("reposts") or 0)
                                                    - (prev.get("reposts") or 0))
            cells = [_iso(o.get("at")), str(o.get("reposts") or 0),
                     str(o.get("comments") or 0), str(o.get("likes") or 0),
                     _dash(o.get("n_reposters")), _dash(o.get("n_commenters")),
                     _dash(o.get("n_both"))]
            print("  " + " ".join(_pad(c, w, right=r) for c, (_, w, r) in zip(cells, cols))
                  + "  " + d_rep)
            prev = o
        last = pts[-1]
        print()
        print("  最近一点的账号属性（转发链前 %s 页）:" % _dash(last.get("repost_pages")))
        if last.get("uid_kinds"):
            print("    认证：" + _dist(last.get("uid_kinds"),
                                      ["normal", "person", "org", "media", "gov",
                                       "star", "other"]))
        if last.get("fans"):
            print("    粉丝：" + _dist(last.get("fans"),
                                      ["0-99", "100-999", "1k-9.9k", "10k-99k",
                                       "100k+", "未知"]))
        if last.get("genders"):
            print("    性别：" + _dist(last.get("genders"), ["m", "f", "u"]))
    print()

    print("=" * 88)
    print("③ 判定 · whistle.<日> 逐帖行（先看实体，再看预设）")
    print("=" * 88)
    found = False
    for day in days[:args.days]:
        row = W[day].find_one({"mid": mid, "module": "attitude"}, sort=[("at", -1)])
        if not row:
            continue
        found = True
        det = row.get("detail") or {}
        if isinstance(det, str):
            try:
                det = json.loads(det)
            except Exception:                       # noqa: BLE001
                det = {}
        print("  [实体链接 + 褒贬] %s · %s" % (row.get("at_iso"), row.get("verdict")))
        items = det.get("items") or []
        if not items:
            print("    这条帖没抽出实体（没有对象，褒贬也就无从谈起）")
        for it in items:
            print("    %-22s %-4s 分 %-5s 类型 %-8s 指向 %s" % (
                it.get("e") or "-", it.get("p") or "-", it.get("s"),
                _entity_kind(it.get("e")), it.get("o") or "-"))
        print()

        prow = W[day].find_one({"mid": mid, "module": "presup"}, sort=[("at", -1)])
        if prow:
            print("  [预设] %s · %s · 分数 %s" % (
                prow.get("at_iso"), prow.get("verdict"), prow.get("score")))
            words = _presup_words(post.get("text") or "", args.presup_words)
            if words:
                print("    这条帖的预设词：" + "、".join(words))
                print("    → 它把「%s」当成不用再论证的前提。" % "、".join(words[:3]))
            else:
                print("    没抽出具体预设词（命中的是句式，不是名词）")
            print()

        irow = W[day].find_one({"mid": mid, "module": "irony"}, sort=[("at", -1)])
        if irow:
            print("  [反讽] %s · %s · 分数 %s" % (
                irow.get("at_iso"), irow.get("verdict"), irow.get("score")))

        # 复读簇：同一条说法被多少个号原样复制。
        # 抽象内容和谣言的共同特征往往不是「说了什么」，而是「被复制了多少遍」——
        # 一条帖单独看没事，发现它和另外 14 条一字不差，性质就变了。
        try:
            from src.abstract import dedup
            # `db` 是 Database 不是 MongoStore，没有 posts_of()；
            # 直接查集合（否则 `db.posts_of` 会被解析成「取 posts 集合再调用」→ TypeError）
            window = list(db["posts"].find({"topic": topic}, {"mid": 1, "text": 1})
                          .sort("fetched_at", -1)
                          .limit(getattr(args, "cluster_window", 400)))
            texts = [(w_.get("text") or "") for w_ in window]
            wmids = [w_.get("mid") for w_ in window]
            if mid in wmids:
                for group in dedup(texts):
                    if wmids.index(mid) in group:
                        if len(group) > 1:
                            others = [wmids[i] for i in group if wmids[i] != mid][:5]
                            print("  [复读簇] 这条帖与 %d 条帖文本几乎相同（同一条说法被复制），"
                                  "例如：%s" % (len(group) - 1, "、".join(others)))
                        else:
                            print("  [复读簇] 这条帖在该议题窗口里是唯一的说法（没有被复制）")
                        break
        except Exception as e:                  # noqa: BLE001
            print("  [复读簇] 计算失败 %s: %s" % (type(e).__name__, str(e)[:50]))
        break
    if not found:
        print("  这条帖没有逐帖判定记录 —— 逐帖判据只吃**本轮新抓的帖**，")
        print("  这条是历史帖（或本轮没被重抓）。它能参与的是 ④ 的议题级结论：")
        print("    bash mongo.sh judge %s      # 回放那个议题这一轮判过的原帖" % topic)
    print()

    print("=" * 88)
    print("④ 议题级 · __topic__%s（这个议题整体在骂谁）" % topic)
    print("=" * 88)
    trow = None
    for day in days[:args.days]:
        trow = W[day].find_one({"mid": "__topic__" + topic}, sort=[("at", -1)])
        if trow:
            break
    if not trow:
        print("  没有这个议题的结论行。")
    else:
        td = trow.get("detail") or {}
        if isinstance(td, str):
            try:
                td = json.loads(td)
            except Exception:                       # noqa: BLE001
                td = {}
        print("  %s · %s · %s/3 · 帖 %s（可判 %s）" % (
            trow.get("at_iso"), trow.get("verdict"), trow.get("score"),
            td.get("n"), td.get("n_ok")))
        print("  靶子集中 %s（门槛 0.40）· 褒贬单向 %s（门槛 0.55）· 预设集中 %s（门槛 0.60）"
              "· 抽象度 %s（参考，不计分）"
              % (_dash(td.get("target_share")), _dash(td.get("neg_ratio")),
                 _dash(td.get("presup_share")), _dash(td.get("abstract_ratio"))))
        for label, key in (("靶子", "targets"), ("共同假设（预设词）", "top_presup"),
                           ("贬得最狠的实体", "top_neg")):
            rows = td.get(key) or []
            if not rows:
                continue
            if key == "top_neg":
                txt = "、".join("%s（贬%s/褒%s）" % (a, b, c) for a, b, c in rows[:5])
            else:
                txt = "、".join("%s×%s" % (a, b) for a, b in rows[:5])
            print("  %s：%s" % (label, txt))
        if td.get("entities"):
            print("  实体表：")
            for e, neg, pos in td["entities"][:6]:
                print("    %-22s %-8s 贬%-3s 褒%-3s" % (e, _entity_kind(e), neg, pos))
    print()

    print("=" * 88)
    print("⑤ 谣言 · rumor.<日>（这个议题的说法为什么可疑）")
    print("=" * 88)
    R = _client(uri)[getattr(args, "rumor_line", "") or "rumor"]
    rdays = sorted([d for d in R.list_collection_names() if d.isdigit()], reverse=True)
    rrow = None
    for day in rdays[:args.days]:
        rrow = R[day].find_one({"mid": "__topic__" + topic}, sort=[("at", -1)])
        if rrow:
            break
    if not rrow:
        print("  没有这个议题的谣言判定。")
    else:
        rd = rrow.get("detail") or {}
        if isinstance(rd, str):
            try:
                rd = json.loads(rd)
            except Exception:                       # noqa: BLE001
                rd = {}
        print("  %s · %s · 分数 %s" % (rrow.get("at_iso"), rrow.get("verdict"),
                                      rrow.get("score")))
        cls = rd.get("clusters") or []
        top = cls[0] if cls else None
        if top:
            claim = str(top.get("claim") or "")
            print("  最热断言：%s" % claim[:args.width])
            if claim[:12] and claim[:12] in (post.get("text") or ""):
                print("  ↑ 这条帖就是那条断言的载体之一")
        for line in _rumor_reason(rrow.get("verdict") or "",
                                  float(rrow.get("score") or 0), top):
            print("  " + line)
    print()

    print("=" * 88)
    print("⑥ 议题时间线 · monitor.obs（%s 怎么走）" % topic)
    print("=" * 88)
    obs = list(db["obs"].find({"meta.topic": topic}, {"_id": 0})
               .sort("at", -1).limit(args.n))
    if not obs:
        print("  还没有 obs 点。")
    else:
        print("  %-19s %5s %5s  %-10s %5s  %-10s %s" % (
            "时间", "帖", "号", "狗哨", "分", "预设", "谣言"))
        print("  " + "-" * 84)
        for o in obs:
            print("  %-19s %5s %5s  %-10s %5s  %-10s %s" % (
                _iso(o.get("at")), o.get("n_posts"), o.get("n_uids"),
                (o.get("whistle") or {}).get("verdict") or "-",
                "%s/3" % (o.get("whistle") or {}).get("score", "-"),
                (o.get("presup") or {}).get("verdict") or "-",
                (o.get("rumor") or {}).get("verdict") or "-"))
        print()
        print("  帖/号 是那一轮窗口里的数量（会因清理/门槛下降，不代表议题降温）。")
    return 0


def cmd_abstract(uri: str, db_name: str, args) -> int:
    """抽象率视图：哪些议题在被玩梗、玩到什么程度。

    两个数字一起看：
        ？ 抽象率 = 超阈值帖数 / 可判帖数（阈值 0.20）—— 直观但随阈值跳
        均分     = 模型概率的平均 —— 稳定，议题之间比大小用它

    来源：`obs.abstract`（每轮一条）。样例来自 `whistle.<日>` 的 `module=abstract`。
    """
    db = _client(uri)[db_name]
    # 人工改判：把 mid 标成 override，之后的统计都用它，不用重训也不用重跑模型。
    # 模型 F1 只有 56%，人工纠正是必要的兜底 —— 而且纠一次永久有效。
    if getattr(args, "mark", ""):
        mid, _, val = args.mark.partition("=")
        mid = mid.strip()
        if val not in ("0", "1"):
            print("用法：--mark <mid>=0|1")
            return 2
        r = db["posts"].update_one({"mid": mid},
                                   {"$set": {"abstract_override": int(val)}})
        if not r.matched_count:
            print("找不到这条帖：%s" % mid)
            return 1
        print("已把 %s 改成 %s（%s）" % (mid, "抽象" if val == "1" else "非抽象",
                                        "人工改判，优先于模型"))
        return 0
    if getattr(args, "posts", False):
        # 单帖视图：直接用回填/检测时写进 posts 的分数，不重跑模型
        q = {"abstract_score": {"$exists": True}}
        if args.topic:
            q["topic"] = args.topic
        # `--lex`：候选池 —— 词表像、但点赞还没过门槛（多半是刚发出来几十分钟的新帖）。
        # 它们不是「可用素材」，是「过几小时可能变素材」的池子。
        if getattr(args, "lex", False):
            q["abstract_lex"] = True
            q["abstract_hit"] = {"$ne": True}
        elif getattr(args, "only_hit", False):
            q["abstract_hit"] = True
        elif not getattr(args, "all_scores", False):
            q["abstract_hit"] = True
        cur = db["posts"].find(q, {"mid": 1, "topic": 1, "text": 1, "abstract_score": 1,
                                   "abstract_hit": 1, "abstract_lex": 1,
                                   "abstract_kinds": 1, "likes": 1,
                                   "abstract_override": 1, "abstract_channel": 1,
                                   "ocr_score": 1}) \
            .sort("abstract_score", -1).limit(args.n)
        print("%-19s %-6s %6s %6s %6s %5s  %s" % (
            "mid", "议题", "正文分", "截图分", "通道", "赞", "正文"))
        print("-" * 104)
        k = 0
        for r in cur:
            k += 1
            # 人工改判优先于模型（`--mark <mid>=0|1`）
            ov = r.get("abstract_override")
            hit = ov if ov is not None else r.get("abstract_hit")
            print("%-19s %-6s %6.3f %6s %6s %5s  %s" % (
                r.get("mid"), (r.get("topic") or "")[:6], r.get("abstract_score") or 0,
                ("-" if r.get("ocr_score") is None else "%.2f" % r["ocr_score"]),
                (r.get("abstract_channel") or "-")[:4]
                + ("★" if hit else "") + ("L" if r.get("abstract_lex") and not hit else "")
                + ("✋" if ov is not None else ""),
                r.get("likes") if r.get("likes") is not None else "-",
                (r.get("text") or "")[:46].replace(chr(10), " ")))
        if not k:
            print("没有帖带 abstract_score —— 先跑：python -m scripts.backfill_abstract")
        else:
            print()
            from src import abstract as _A
            print("上面 %d 条按 abstract_score 降序。**榜单不是全库**，门槛是：" % k)
            print("  自评 ≥%d 字 · 点赞 ≥%d · 模型分 ≥ 长度分档阈值（<12字 0.60 / <30字 0.35 / 其余 0.20）"
                  % (_A.MIN_CHARS, _A.MIN_LIKES))
            print("  所以高分但不在榜上的帖，多半是转发链碎片（0 赞）或太短——"
                  "看全库用 --all-scores，看「像但太早」的用 --lex")
            print("看单帖全部信息：bash mongo.sh report <mid>")
        return 0

    rows = list(db["obs"].find({}, {"_id": 0}).sort("at", 1))
    if not rows:
        print("obs 里还没数据 —— 跑一轮就有了： bash 监控.sh once")
        return 0

    latest: dict = {}
    hist: dict = {}
    for o in rows:
        t = (o.get("meta") or {}).get("topic") or ""
        ab = o.get("abstract") or {}
        if not t or not ab:
            continue
        latest[t] = o
        hist.setdefault(t, []).append(o)

    if not latest:
        print("还没有抽象率数据（模型上线之前的 obs 点没有 abstract 字段）")
        return 0

    if args.topic:
        if args.topic not in hist:
            print("没有议题「%s」的抽象率数据" % args.topic)
            return 1
        pts = hist[args.topic][-args.n:]
        print("议题 %s · %d 个点（每点一轮）" % (args.topic, len(pts)))
        print("%-19s %5s %8s %8s  %s" % ("时间", "帖", "抽象率", "均分", "结论"))
        print("-" * 62)
        for o in pts:
            ab = o.get("abstract") or {}
            print("%-19s %5s %7d%% %8s  %s" % (
                _iso(o.get("at")), o.get("n_posts"),
                round(100 * (ab.get("score") or 0)),
                ("-" if ab.get("mean_score") is None else ab.get("mean_score")),
                "★" if ab.get("hit") else ""))
        # 最近一轮的高分样例（带 mid，可 judge / report 回放）
        W = _client(uri)[getattr(args, "line", "") or "whistle"]
        days = sorted([d for d in W.list_collection_names() if d.isdigit()], reverse=True)
        row = None
        for d in days:
            row = W[d].find_one({"module": "abstract", "topic": args.topic},
                                sort=[("at", -1)])
            if row:
                break
        det = (row or {}).get("detail") or {}
        if isinstance(det, str):
            try:
                det = json.loads(det)
            except Exception:                       # noqa: BLE001
                det = {}
        samples = det.get("samples") or []
        if samples:
            print()
            print("最近一轮模型分最高的 %d 条（阈值 %s）:" % (
                min(len(samples), args.n), det.get("model_thr")))
            for s in samples[:args.n]:
                print("  [%.2f] %s  %s" % (s.get("score") or 0, s.get("mid"),
                                           (s.get("text") or "")[:60]))
                print("         %s" % "、".join(s.get("kinds") or []))
        return 0

    # 老 obs 点没有 mean_score（模型/字段上线之前）—— 不能当 0 参与排序，
    # 否则「最不抽象」会被这些缺口占住，看起来像全女真的 0 分。
    def _key(kv):
        m = (kv[1].get("abstract") or {}).get("mean_score")
        return (0, -float(m)) if m is not None else (1, 0.0)

    items = sorted(latest.items(), key=_key)
    print("%-8s %5s %9s %8s  %s" % ("议题", "帖", "抽象率", "均分", "结论"))
    print("-" * 56)
    missing = 0
    for t, o in items:
        ab = o.get("abstract") or {}
        m = ab.get("mean_score")
        if m is None:
            missing += 1
        print("%-8s %5s %8s %8s  %s" % (
            t, o.get("n_posts"),
            "%d%%" % round(100 * (ab.get("score") or 0)),
            ("-" if m is None else m),
            ("★ " if ab.get("hit") else "  ") + (ab.get("verdict") or "-")))
    print()
    have = [(t, o) for t, o in items
            if (o.get("abstract") or {}).get("mean_score") is not None]
    if len(have) >= 2:
        hi, lo = have[0], have[-1]
        mh = (hi[1].get("abstract") or {})["mean_score"]
        ml = (lo[1].get("abstract") or {})["mean_score"]
        print("按均分排序：最抽象 %s（%.3f）· 最不抽象 %s（%.3f）· 跨度 %.3f"
              % (hi[0], mh, lo[0], ml, mh - ml))
    if missing:
        print("注：%d 个议题的 latest 点没有均分（mean_score 是后加的字段），"
              "跑一轮就有 —— bash 监控.sh once" % missing)
    print("★ = 超过议题级门槛（RATIO_THR 0.30）；单议题详情：bash mongo.sh abstract <议题>")
    return 0



def cmd_weird(uri: str, db_name: str, args) -> int:
    """单帖奇葩榜：从狗哨议题里挑出值得发的那几条。

    议题级比分（靶子/褒贬/预设）决定**从哪些议题挖**，
    这个榜决定**挖哪一条** —— 两者是不同层级，不该相乘。
    """
    from src.weird_rank import rank

    db = _client(uri)[db_name]
    topics = [args.topic] if args.topic else sorted(db["posts"].distinct("topic"))

    # 第一层（议题级）：只在「疑似狗哨」以上的议题里挖。
    # 靶子集中/褒贬单向/预设集中 决定**哪些议题值得挖**，单帖分决定**挖哪条** ——
    # 两层分工，不相乘。默认门槛 2/3（疑似以上），--min-whistle 0 可关掉。
    if args.min_whistle > 0:
        W = _client(uri)[getattr(args, "line", "") or "whistle"]
        days = sorted([c for c in W.list_collection_names() if c.isdigit()], reverse=True)
        keep_topics = {}
        for t in topics:
            for d in days:
                row = W[d].find_one({"module": "whistle", "topic": t}, sort=[("at", -1)])
                if row:
                    keep_topics[t] = float(row.get("score") or 0)
                    break
        # 没判过的议题（当天/跨天都没 whistle 行）**放行但标记**：
        # 直接丢掉会漏掉「刚采完还没检测」的议题，那批帖里往往有最新的梗。
        unjudged = {t for t in topics if t not in keep_topics}
        dropped = [t for t in topics if t in keep_topics
                   and keep_topics[t] < args.min_whistle]
        topics = [t for t in topics if t not in keep_topics
                  or keep_topics[t] >= args.min_whistle]
        if dropped:
            print("议题门槛 %.0f/3：跳过 %s（靶子/褒贬/预设都没过线，里面的「奇葩帖」多半是零散玩梗）"
                  % (args.min_whistle,
                     "、".join("%s(%s)" % (t, keep_topics.get(t, 0)) for t in dropped)))
        if unjudged:
            print("未检测过议题 %d 个（%s）—— 放行，榜单里标 [未检测]"
                  % (len(unjudged), "、".join(sorted(unjudged)[:6])))
        print()

    picked = []
    for t in topics:
        rows = list(db["posts"].find({"topic": t, "abstract_score": {"$exists": True}},
                                     {"_id": 0, "mid": 1, "text": 1, "likes": 1,
                                      "comments": 1, "dup_n": 1, "abstract_score": 1,
                                      "abstract_hit": 1, "img_kind": 1, "ocr_text": 1,
                                      "ocr_score": 1, "abstract_channel": 1,
                                      "pic_num": 1, "name": 1, "topic": 1}))
        got = rank(rows, top=args.n, min_likes=args.min_likes)
        for r in got:
            r["unjudged"] = t in unjudged
        picked.extend(got)
    picked.sort(key=lambda x: -x["score"])
    picked = picked[:args.n]
    if not picked:
        print("没有可排的帖（需要 abstract_score，先跑：python -m scripts.backfill_abstract）")
        return 0

    print("%-6s %-19s %5s %5s %5s  %s" % ("分数", "mid", "赞", "簇", "模型", "正文"))
    print("-" * 100)
    for r in picked:
        print("%-6.3f %-19s %5s %5s %5.2f  %s" % (
            r["score"], r["mid"], r["likes"] if r["likes"] is not None else "-",
            r["dup_n"] or "-", r["parts"]["模型"] / 0.35 if r["parts"]["模型"] else 0,
            ("[未检测] " if r.get("unjudged") else "")
            + r["text"][:52].replace(chr(10), " ")))
        print("       %s" % r["why"])
    print()
    print("分数构成：模型 0.35 · 明梗 0.15 · 传播 0.25 · 新鲜 0.15 · 完整 0.10 − 搬运号 0.10")
    print("看原文：bash mongo.sh report <mid>；换议题：bash mongo.sh weird 激女 -n 15")
    return 0


def cmd_seed(uri: str, db_name: str, args) -> int:
    """靶子词溯源：这个词是谁先抛出来的、之后怎么扩散的。

    「靶子集中 + 褒贬单向 + 预设集中」只能说明大家在骂同一批人，
    分不出「自发众怒」和「有人先抛靶子、一批号跟上」。
    溯源看三件事：
        首发时间 + 首发账号（谁先把这个词带进议题）
        扩散曲线（之后每小时多少条）—— 突发是组织，长尾是自发
        首发号的历史（粉丝/发文量）—— 零粉+高频=可疑
    """
    from collections import Counter

    db = _client(uri)[db_name]
    topic = args.topic
    posts = list(db["posts"].find({"topic": topic},
                                  {"_id": 0, "mid": 1, "text": 1, "name": 1, "uid": 1,
                                   "when": 1, "followers": 1, "likes": 1,
                                   "abstract_score": 1}))
    if not posts:
        print("议题「%s」没有数据" % topic)
        return 1
    row = None
    W = _client(uri)[getattr(args, "line", "") or "whistle"]
    for d in sorted([c for c in W.list_collection_names() if c.isdigit()], reverse=True):
        row = W[d].find_one({"module": "whistle", "topic": topic}, sort=[("at", -1)])
        if row:
            break
    det = (row or {}).get("detail") or {}
    if isinstance(det, str):
        try:
            import json as _j
            det = _j.loads(det)
        except Exception:                        # noqa: BLE001
            det = {}
    targets = [t for t, _ in (det.get("targets") or [])][:args.n]
    if not targets:
        print("该议题没有靶子词记录（需要 whistle 判定行）")
        return 1

    print("议题 %s · %d 条帖 · 靶子词溯源" % (topic, len(posts)))
    for t in targets:
        hits = [p0 for p0 in posts if t in (p0.get("text") or "")]
        if not hits:
            continue
        hits.sort(key=lambda x: str(x.get("when") or ""))
        first = hits[0]
        print()
        print("── 「%s」出现 %d 条（占 %.0f%%）" % (t, len(hits), 100 * len(hits) / len(posts)))
        print("   首发 %s · %s（粉丝 %s）" % (
            first.get("when") or "?", first.get("name") or "?",
            first.get("followers") if first.get("followers") is not None else "-"))
        print("   首发正文：%s" % (first.get("text") or "")[:70].replace(chr(10), " "))
        print("   最早 3 个发帖号（画像 + 可疑度）：")
        from src.user_profile import fetch as _ufetch, suspicion as _usus
        seen = set()
        for h in hits:
            uid = str(h.get("uid") or "")
            if uid in seen:
                continue
            seen.add(uid)
            prof = _ufetch(uid) if uid else {}
            sc, level, why = _usus(prof)
            print("     %s  %-14s 粉丝%-6s 赞%-5s  可疑度 %s（%s）" % (
                (h.get("when") or "?")[:16], (h.get("name") or "?")[:14],
                prof.get("followers", h.get("followers")) if prof or h.get("followers") is not None else "-",
                h.get("likes") if h.get("likes") is not None else "-", sc, level))
            if why:
                print("       · 依据：%s" % "、".join(why))
            print("       · 正文：%s" % (h.get("text") or "")[:40].replace(chr(10), " "))
            if len(seen) >= 3:
                break
        hours = Counter(str(h.get("when") or "")[:13] for h in hits)
        if len(hours) > 1:
            print("   扩散（按小时）：" + " · ".join("%s %d" % (k[-5:], v)
                                                 for k, v in sorted(hours.items())[:8]))
    return 0

def cmd_entity(uri: str, db_name: str, args) -> int:
    """按 mid 查实体/褒贬 —— 顺便说清「为什么不能从 obs 查」。

    `obs` 是**议题级时序**（`meta.topic`），里面根本没有 mid：一条帖对不到
    「它自己的 obs 点」，只能对到「它所属议题那一轮的 obs 点」。
    实体链接的落点在 `whistle.<日>` 的 attitude 逐帖行（`detail.items`）。

        第 1 段  posts.mid → posts.topic          （这条帖属于哪个议题）
        第 2 段  whistle.<日> 的 module=attitude 行 → detail.items（实体 + 褒贬）
        第 3 段  obs.meta.topic = 那个议题          （议题级指标，按 at 找同一轮）
    """
    db = _client(uri)[db_name]
    mid = str(args.mid)
    post = db["posts"].find_one({"mid": mid}, {"_id": 0})
    if not post:
        print("posts 里没有这条帖：%s" % mid)
        return 1
    topic = post.get("topic") or ""
    print("帖 %s · 议题 %s · 赞 %s · 来源 %s · %s" % (
        mid, topic, post.get("likes"), post.get("src"),
        (post.get("when_iso") or "")[:16]))
    print("  " + _plain_text(post.get("text") or "")[:100])
    print()

    # ---- 第 2 段：whistle.<日> 的 attitude 行（这里才有实体）
    wdb = _client(uri)[args.line or "whistle"]
    days = sorted([d for d in wdb.list_collection_names() if d.isdigit()], reverse=True)
    found = 0
    for day in days if not args.day else [args.day]:
        row = wdb[day].find_one({"mid": mid, "module": "attitude"}, sort=[("at", -1)])
        if not row:
            continue
        found += 1
        det = row.get("detail") or {}
        if isinstance(det, str):
            try:
                det = json.loads(det)
            except Exception:                     # noqa: BLE001
                det = {}
        print("实体明细（whistle.%s · %s · %s）" % (day, row.get("at_iso"), row.get("verdict")))
        items = det.get("items") or []
        if not items:
            print("  （这条帖的实体表是空的 —— 判据没抽出实体）")
        for it in items:
            print("  %-18s %-4s 分 %-5s 指向 %s" % (
                it.get("e") or "-", it.get("p") or "-", it.get("s"), it.get("o") or "-"))
        print()
        # ---- 第 3 段：同一议题的议题级行（聚合实体表）+ obs
        tr = wdb[day].find_one({"mid": "__topic__" + topic}, sort=[("at", -1)])
        if tr:
            td = tr.get("detail") or {}
            if isinstance(td, str):
                try:
                    td = json.loads(td)
                except Exception:                 # noqa: BLE001
                    td = {}
            print("议题级实体（__topic__%s · %s）：" % (topic, tr.get("at_iso")))
            for e, neg, pos in (td.get("entities") or [])[:8]:
                print("  %-18s 贬%-3s 褒%-3s" % (e, neg, pos))
            if td.get("neg_ratio") is not None:
                print("  褒贬单向 neg_ratio = %s" % td.get("neg_ratio"))
            print()
        break
    if not found:
        print("whistle 里没有这条帖的 attitude 行（可能还没跑过检测）")
        print()

    # ---- obs：只有议题级，没有 mid
    pts = list(db["obs"].find({"meta.topic": topic}, {"_id": 0}).sort("at", -1).limit(args.n or 5))
    print("obs（议题级时间线，最新 %d 点）—— 每点 = 一轮快照，**不是累计**；也**没有 mid 维度**"
          % len(pts))
    if not pts:
        print("  （这个议题还没有 obs 点）")
    else:
        print("  %-19s %5s %5s  %-10s %4s  %-10s %s" % (
            "时间", "帖", "号", "狗哨", "分", "预设", "谣言"))
        print("  " + "-" * 84)
    for o in pts:
        print("  %-19s %5s %5s  %-10s %4s  %-10s %s" % (
            _iso(o.get("at")), o.get("n_posts"), o.get("n_uids"),
            (o.get("whistle") or {}).get("verdict") or "-",
            "%s/3" % (o.get("whistle") or {}).get("score", "-"),
            (o.get("presup") or {}).get("verdict") or "-",
            (o.get("rumor") or {}).get("verdict") or "-"))
    if pts:
        print()
        print("  怎么读：")
        print("    帖/号 = 这一轮窗口里的帖数和作者数（窗口默认最近 400 条）。**会降**——"
              "清理空转发、门槛挡帖都会让它变小，不代表议题降温。")
        print("    keyword/repost 的构成决定数值：关键词帖一路在涨，转发链帖随清理和种子波动。")
        print("    每条判据后面跟的是**这一轮**的结论；在门槛附近来回跳（预设 有/无）是样本在变，不是检测器不稳。")
    print()
    print("说明：obs 的 metaField 只有 topic/round，**查不到单个 mid**。")
    print("      要按帖看实体 → whistle.<日> 的 module=attitude 行（detail.items）。")
    return 0


def cmd_fulltext(uri: str, db_name: str, args) -> int:
    """取一条帖的**完整正文**（微博搜索给的是截断版）。

    为什么不在采集时就取全量：那要每帖一次 `statuses/show`，一轮 600 条帖就是
    600 次请求（0.4 qps 下 25 分钟）。而真正需要全文的只有「复核某条结论」这几十条。

    `--save` 会把全文写回 posts（并清掉 `text_truncated`），后续视图就完整了。
    """
    from src.antiban import AccountStore
    from src.client import WeiboClient
    from src.config import load
    from src.mongo_store import plain_text
    from src.session import Session

    mid = str(args.mid)
    try:
        cfg = load()
        store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
        st = store.active()[0]
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        sess.ensure_m_weibo()
        c = WeiboClient(sess)
        d = c.s.get_json((E.base.m + '/api/statuses/show?id=%s') % mid) or {}
    except Exception as e:                        # noqa: BLE001
        print("取全文失败（需要联网 + 可用账号）：%s: %s" % (type(e).__name__, str(e)[:80]))
        return 2

    if not isinstance(d, dict) or not (d.get("idstr") or d.get("id")):
        print("接口没返回这条帖：%s" % mid)
        return 1
    short, full = _full_text_of(d)
    print("mid %s · isLongText=%s" % (mid, d.get("isLongText")))
    print("截断版 %d 字 · 全文 %d 字" % (len(short), len(full)))
    print("-" * 72)
    print(full)
    print("-" * 72)

    if args.save:
        db = _client(uri)[db_name]
        res = db["posts"].update_one({"mid": mid},
                                     {"$set": {"text": full, "text_full": True},
                                      "$unset": {"text_truncated": ""}})
        print("已写回 posts（%s）" % ("更新 1 条" if res.matched_count else "库里没有这条帖"))
    return 0


def cmd_mids(uri: str, db_name: str, args) -> int:
    """按 mid 批量取原帖 —— 跨库查询的落地实现。

    MongoDB **没有跨库 join**：`$lookup` 的 `from` 只能是同一个库里的集合。
    而 mid 存在 `whistle.<日>`（检测线）里，正文在 `monitor.posts`（采集库）里，
    所以「联表」只能分两步：先取 mid 列表，再去 monitor 库按 mid 查。

    这个命令把那两步封起来：

        bash mongo.sh mids 5365114071154748 5365166520926628     # 直接给 mid
        bash mongo.sh mids --from 女司机                          # 从最新结论的 hit_mids 取
        bash mongo.sh mids --from 女司机 --kind target             # 只看靶子命中
    """
    db = _client(uri)[db_name]
    mids = list(args.mids or [])
    src_desc = "命令行"

    if args.frm:
        wdb = _client(uri)[args.line or "whistle"]
        days = sorted([d for d in wdb.list_collection_names() if d.isdigit()], reverse=True)
        row = None
        for d in days:
            row = wdb[d].find_one({"mid": f"__topic__{args.frm}"}, sort=[("at", -1)])
            if row:
                break
        if not row:
            print("没找到议题「%s」的结论（mid = __topic__%s）" % (args.frm, args.frm))
            return 1
        det = row.get("detail") or {}
        if isinstance(det, str):
            try:
                det = json.loads(det)
            except Exception:                     # noqa: BLE001
                det = {}
        hm = det.get("hit_mids") or {}
        if args.kind in ("target", "presup"):
            mids = list(hm.get(args.kind) or [])
        else:
            mids = list(hm.get("target") or []) + list(hm.get("presup") or [])
        # 老记录没有 hit_mids 时退回证据里的 mid
        if not mids:
            ev = det.get("evidence") or {}
            mids = [e.get("mid") for k in ("target", "presup") for e in (ev.get(k) or [])
                    if e.get("mid")]
        mids = list(dict.fromkeys(mids))
        src_desc = "whistle.%s 的 __topic__%s · hit_mids.%s" % (
            days[0] if days else "?", args.frm, args.kind or "target+presup")

    if not mids:
        print("没有 mid 可查。用法：bash mongo.sh mids <mid...> 或 bash mongo.sh mids --from 议题")
        return 1
    if args.n and len(mids) > args.n:
        mids = mids[:args.n]

    posts = {p["mid"]: p for p in db["posts"].find({"mid": {"$in": mids}})}
    print("来源：%s" % src_desc)
    print("monitor.posts 命中 %d / %d 条" % (len(posts), len(mids)))
    print()
    cols = [("mid", 19, False), ("议题", 8, False), ("来源", 7, False),
            ("赞", 7, True), ("转", 5, True), ("评", 5, True), ("状态", 9, False)]
    print(" ".join(_pad(t, w, right=r) for t, w, r in cols) + "  正文")
    print("-" * 110)
    for mid in mids:
        p = posts.get(mid)
        if not p:
            print("%-19s  （posts 里没有：被采集门槛挡掉、被清理，或还没入库）" % mid)
            continue
        cells = [mid, p.get("topic") or "-", p.get("src") or "-",
                 str(p.get("likes") or 0), str(p.get("reposts") or 0),
                 str(p.get("comments") or 0), (p.get("when_iso") or "")[:10]]
        text = _plain_text(p.get("text") or "").replace(chr(10), " ")[:args.width]
        print(" ".join(_pad(c, w, right=r) for c, (_, w, r) in zip(cells, cols)) + "  " + text)
    print()
    print("说明：Mongo 不支持跨库 join，这里是「先取 mid，再按 mid 查 posts」两步。")
    print("      自己也写的话：db.whistle[日].find_one({'mid':'__topic__X'})['detail']['hit_mids']")
    print("                    → monitor.posts.find({'mid': {'$in': mids}})")
    return 0


def cmd_judge(uri: str, db_name: str, args) -> int:
    """回放一条议题结论：它当时到底判了哪些原帖。

    为什么需要这个视图：`detail.targets` 只给「靶子是谁、几次」，`evidence` 只给
    「命中靶子/预设的那十几条」。剩下那些「判了但没命中」的帖在库里没有任何痕迹 ——
    人只能对着一行「狗哨 3/3」点头，没法说它对不对。

    `detail.post_mids` 是判断时实际吃进去的帖（按传入顺序），这里按它把原帖逐条捞出来。
    老记录没有这个字段，退化成「只用证据帖 + 提示」。
    """
    db = _client(uri)[db_name]
    # 议题结论在 whistle.<日>，不在 monitor 库里（--line 可以换成 rumor/spam）
    wdb = _client(uri)[getattr(args, "line", "") or "whistle"]
    topic = args.topic
    want = f"__topic__{topic}"
    print(want)

    # 议题级结论行散在 whistle.<日> 里（一天一个集合），按日期倒着找
    days = sorted([d for d in wdb.list_collection_names() if d.isdigit()], reverse=True)
    if args.day:
        days = [args.day] if args.day in days else []
    row, day = None, ""
    for d in days:
        r = wdb[d].find_one({"mid": want}, sort=[("at", -1)])
        if r:
            row, day = r, d
            break
    if not row:
        print("没找到议题「%s」的结论。先跑一轮： bash 监控.sh once" % topic)
        print("（议题级行的 mid 是 `__topic__%s`，散在 whistle.<日期> 里）" % topic)
        return 1

    det = row.get("detail") or {}
    if isinstance(det, str):
        try:
            det = json.loads(det)
        except Exception:                       # noqa: BLE001
            det = {}
    ts = _iso(row.get("at"))
    print("【%s】%s · 分数 %s" % (row.get("verdict"), topic, row.get("score")))
    print("  %s · 集合 whistle.%s" % (ts, day))
    print("  帖 %s 条 · 可判 %s 条" % (det.get("n"), det.get("n_ok")))
    print("  靶子集中 %s · 褒贬单向 %s · 预设集中 %s · 抽象度 %s（参考）" % (
        _dash(det.get("target_share")), _dash(det.get("neg_ratio")),
        _dash(det.get("presup_share")), _dash(det.get("abstract_ratio"))))
    tg = "、".join("%s×%s" % (a, b) for a, b in (det.get("targets") or [])[:5]) or "（无）"
    ps = "、".join("%s×%s" % (a, b) for a, b in (det.get("top_presup") or [])[:5]) or "（无）"
    print("  盯着：" + tg)
    print("  共同假设：" + ps)
    if det.get("likes_floor"):
        print("  采集门槛：点赞≥%s（档掉 %s 条）" % (det["likes_floor"], det.get("n_below_floor")))
    print()

    mids = det.get("post_mids") or []
    hit_t = set((det.get("hit_mids") or {}).get("target") or [])
    hit_p = set((det.get("hit_mids") or {}).get("presup") or [])
    ev = det.get("evidence") or {}
    ents_of = {e.get("mid"): e.get("ents") for e in (ev.get("target") or []) if e.get("mid")}

    if not mids:
        print("⚠ 这条记录是旧格式（没有 post_mids），只能用证据帖回放：")
        mids = [e.get("mid") for e in (ev.get("target") or []) + (ev.get("presup") or [])
                if e.get("mid")]
        mids = list(dict.fromkeys(mids))
    if not mids:
        print("没有可回放的帖。")
        return 0

    # 显示用截断与消融用的全集必须分开：`-n 3` 只该影响屏幕上的行数，
    # 不该把消融的语料也砍成 3 条（踩过：分组消融全变成「样本不足」）。
    all_mids = list(mids)
    if args.n and len(mids) > args.n:
        mids = mids[:args.n]
    posts = {p["mid"]: p for p in db["posts"].find({"mid": {"$in": all_mids}})}
    print("原帖（显示 %d / 共 %d 条，按当时判断顺序）—— [靶子] / [预设] 表示这条帖参与了哪个判据"
          % (len(mids), len(all_mids)))
    print("-" * 96)
    for i, mid in enumerate(mids, 1):
        p = posts.get(mid)
        tags = []
        if mid in hit_t:
            tags.append("靶子" + ("：" + "、".join(ents_of.get(mid) or [])
                                  if ents_of.get(mid) else ""))
        if mid in hit_p:
            tags.append("预设")
        tag = ("  [" + " / ".join(tags) + "]") if tags else ""
        if not p:
            # posts 会被采集门槛/清理删掉，删了就只剩 mid —— 说清楚，别让人以为数据丢了
            print("%2d. %-19s  （posts 里已没有这条帖：被采集门槛挡掉或清理过）" % (i, mid))
            continue
        like = p.get("likes") or 0
        rep = p.get("reposts") or 0
        cm = p.get("comments") or 0
        # 正文里的 HTML 标签和实体在这里剥掉 —— 复核时看的是一句话，
        # 不是 `<a href=...>`。原样仍留在 posts 里。
        text = _plain_text(p.get("text") or "").replace(chr(10), " ")
        if not args.full_text:
            text = text[:args.width]
        cut = "  （正文被微博截断：bash mongo.sh fulltext %s）" % mid if p.get("text_truncated") else ""
        print("%2d. %-19s 赞%-7s转%-5s评%-5s %s%s%s" % (
            i, mid, like, rep, cm, text, tag, cut))
        # 截图帖的正文只有几个字，真正的信息在图里 —— 复核时要能看到
        if p.get("ocr_text"):
            print("    └ 截图文字：%s" % _plain_text(p["ocr_text"])[:args.width]
                  .replace(chr(10), " "))
        if args.full_text:
            print()
    if args.ablate:
        _ablate(db, topic, all_mids if args.ablate else mids, posts, args.ablate)

    print()
    print("说明：命中的帖由 `detail.hit_mids` 给出（完整）；带文字片段的 `detail.evidence` 有 30 条上限，")
    print("      所以有的帖只标 `[靶子]` 不显示实体。分母见上面的「帖 N 条 · 可判 M 条」。")
    return 0


def _ablate(db, topic: str, mids: list, posts: dict, k: int) -> None:
    """逐条移除法：把某条帖拿掉，重算三条判据，看结论对哪条敏感。

    这不是「敏感度分析」的花架子 —— 它是回答「这条帖该不该算数」的唯一硬办法：
    如果移除一条 0 赞的离题帖后靶子集中从 0.55 掉到 0.42（跌破 0.40 门槛），
    那这条结论就是被那条噪声撑起来的。

    代价要提前说清：每移除一条就要重跑一遍 `analyze()`（BIO 模型逐帖前向），
    265 条帖跑一次约 25 秒 —— 默认只消融前 5 条，别指望一次跑 200 条。
    """
    from src import whistle as W

    corpus = [{"mid": m, "text": (posts.get(m) or {}).get("text") or ""}
              for m in mids if m]
    corpus = [c for c in corpus if len(c["text"].strip()) >= 6]
    if not corpus:
        print()
        print("没有可用于消融的正文（posts 里查不到这些 mid）。")
        return

    print()
    print("消融：逐条移除后重算（每条一次完整 analyze，慢）")
    base = W.analyze(corpus, topic=topic, exclude=(topic,))
    print("  基线：靶子 %.3f · 褒贬 %.3f · 预设 %.3f → %s %d/3"
          % (base.target_share, base.neg_ratio, base.presup_share,
             base.verdict, base.score))
    cols = [("#", 4, True), ("mid", 19, False), ("Δ靶子", 8, True),
            ("Δ褒贬", 8, True), ("Δ预设", 8, True), ("分数", 8, True), ("结论", 12, False)]
    print("  " + " ".join(_pad(t, w, right=r) for t, w, r in cols))
    print("  " + "-" * 74)
    for i, item in enumerate(corpus[:max(1, k)]):
        sub = corpus[:i] + corpus[i + 1:]
        w = W.analyze(sub, topic=topic, exclude=(topic,))
        # 三条判据的 Δ（正 = 移除后变高，负 = 变低）；-1 表示那条判据测不了
        def d(a, b):
            return "-" if (a < 0 or b < 0) else "%+.3f" % (a - b)
        cells = [str(i + 1), item["mid"], d(w.target_share, base.target_share),
                 d(w.neg_ratio, base.neg_ratio), d(w.presup_share, base.presup_share),
                 "%d→%d" % (base.score, w.score), w.verdict]
        print("  " + " ".join(_pad(c, wd, right=r) for c, (_, wd, r) in zip(cells, cols)))
    print("  Δ = 移除这条帖后该判据的变化；分数从基线 → 移除后。"
          "只有 Δ 让判据跨过门槛，结论才会变。")
    print("  提示：265 条帖拿掉 1 条，占比 0.4% —— 逐条消融基本动不了结论，"
          "要看**分组**消融（下面）。")
    _ablate_groups(corpus, topic, mids, posts, base)


def _ablate_groups(corpus: list, topic: str, mids: list, posts: dict, base) -> None:
    """分组消融：按「这类帖该不该算数」整组拿掉，看结论站不站得住。

    逐条消融在几百条帖上几乎没有信号（1/265 变化 <1%）。真正会动摇结论的是**整类帖**：
    零赞的转发链帖、离题的蹭词帖、只有分母没有命中的帖。
    """
    from src import whistle as W

    target_mids = set(mids)          # 这里的 mids 已经在上一级被 evidence/缓存标过
    rows = []
    def run(name, keep):
        sub = [c for c in corpus if keep(c)]
        if len(sub) < 8:
            rows.append((name, len(sub), "-", "-", "-", "样本不足"))
            return
        w = W.analyze(sub, topic=topic, exclude=(topic,))
        def d(a, b):
            return "-" if (a < 0 or b < 0) else "%+.3f" % (a - b)
        rows.append((name, len(sub),
                     d(w.target_share, base.target_share),
                     d(w.neg_ratio, base.neg_ratio),
                     d(w.presup_share, base.presup_share),
                     "%d/3 %s" % (w.score, w.verdict)))

    print()
    print("分组消融（整类帖拿掉，看结论还站不站得住）")
    cols = [("组", 22, False), ("剩帖", 5, True), ("Δ靶子", 8, True),
            ("Δ褒贬", 8, True), ("Δ预设", 8, True), ("结论", 14, False)]
    print("  " + " ".join(_pad(t, w, right=r) for t, w, r in cols))
    print("  " + "-" * 72)
    print("  " + " ".join(_pad(c, w, right=r) for c, (_, w, r) in zip(
        ["基线（全部帖）", str(len(corpus)), "-", "-", "-",
         "%d/3 %s" % (base.score, base.verdict)], cols)))
    run("去掉零赞的帖", lambda c: _likes_of(posts, c["mid"]) > 0)
    run("只留点赞≥10", lambda c: _likes_of(posts, c["mid"]) >= 10)
    run("去掉转发链来的帖", lambda c: _src_of(posts, c["mid"]) != "repost")
    for name, n, dt, dn, dp, verdict in rows:
        print("  " + " ".join(_pad(c, w, right=r) for c, (_, w, r) in zip(
            [name, str(n), dt, dn, dp, verdict], cols)))


def _likes_of(posts: dict, mid: str) -> int:
    try:
        return int((posts.get(mid) or {}).get("likes") or 0)
    except (TypeError, ValueError):
        return 0


def _src_of(posts: dict, mid: str) -> str:
    return str((posts.get(mid) or {}).get("src") or "")


def _plain_text(s: str) -> str:
    """剥 HTML。**和写库时用的是同一个函数**（`mongo_store.plain_text`）——
    视图和库里的正文不一致，人就会被两套输出搞糊涂。"""
    from src.mongo_store import plain_text
    return plain_text(s)


def _iso(ts) -> str:
    """unix 秒 或 datetime → 本地时间串。

    时序集合（obs / post_stats）的 `at` 是 **datetime**（按 UTC 存），
    普通集合的 `at` 是 unix 秒。两种都要能吃，否则时间显示成 "?"。
    """
    if isinstance(ts, datetime):
        return (ts + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    try:
        return datetime.fromtimestamp(float(ts), CST).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return "?"


def cmd_series(uri: str, db_name: str, args) -> int:
    """某议题的指标时间线：账号广度、互动数、各判据分数怎么走。

    数据来自 `obs`（时序集合）—— 每轮检测写一条，不做去重。
    和 `{line}.{day}` 的区别：那边是「这一轮看到了什么」，这边是
    「一轮一轮看下来它在怎么变」。
    """
    db = _client(uri)[db_name]
    q = {"meta.topic": args.topic} if args.topic else {}
    rows = list(db["obs"].find(q, {"_id": 0}).sort("at", 1))
    if not rows:
        print("obs 里还没数据 —— 跑一轮就有了： bash 监控.sh once")
        return 0
    if len(rows) > args.n:
        rows = rows[-args.n:]
    # 不指定议题时一定要显示议题名 —— 不同议题的行混在一起，
    # 「帖 -43」会被看成「同一件事在萎缩」，实际是换了个议题。
    show_topic = not args.topic
    head = "{}{:<12}{:>5}{:>5}{:>7}{:>6}{:>8}{:>8}{:>6}  {}".format(
        "议题  " if show_topic else "", "时间", "帖", "号", "累计号",
        "人均", "转发", "评论", "抽象", "结论")
    print(head)
    print("-" * 102)
    for r in rows:
        t = r.get("at")
        # 时序集合强制按 UTC 存，读出来要折回 CST 才是本机时间
        ts = t + timedelta(hours=8) if t else None
        hh = ts.strftime("%m-%d %H:%M") if ts else ""
        rp = r.get("reposts") or {}
        cm = r.get("comments") or {}
        w = r.get("whistle") or {}
        ru = r.get("rumor") or {}
        sp = r.get("spam") or {}
        # 抽象率：obs.abstract.score（去重口径）。模型上线前的点是空的，打 "-"
        ab = (r.get("abstract") or {}).get("score")
        ab_txt = ("%d%%" % round(100 * ab)) if ab is not None else "-"
        line = "{}{:<12}{:>5}{:>5}{:>7}{:>6.2f}{:>8}{:>8}{:>6}  {} / {} / {}".format(
            (str((r.get("meta") or {}).get("topic") or "")[:4] + "  ") if show_topic else "",
            hh, r.get("n_posts") or 0, r.get("n_uids") or 0,
            r.get("n_uids_cum") or 0, r.get("posts_per_uid") or 0,
            rp.get("sum") or 0, cm.get("sum") or 0, ab_txt,
            w.get("verdict") or "-", ru.get("verdict") or "-", sp.get("verdict") or "-")
        print(line)
    if len(rows) >= 2 and not show_topic:
        a, b = rows[0], rows[-1]
        d_posts = (b.get("n_posts") or 0) - (a.get("n_posts") or 0)
        d_uid = (b.get("n_uids_cum") or 0) - (a.get("n_uids_cum") or 0)
        d_rep = ((b.get("reposts") or {}).get("sum") or 0) - ((a.get("reposts") or {}).get("sum") or 0)
        print()
        print("这一段（{} 轮）：帖 {:+d} · 账号 {:+d} · 转发 {:+d}".format(
            len(rows), d_posts, d_uid, d_rep))
        kinds = b.get("uid_kinds") or {}
        if kinds:
            top = "、".join("{} {}".format(k, v)
                           for k, v in sorted(kinds.items(), key=lambda x: -x[1])[:5])
            print("参与账号构成：" + top)
        fans = b.get("fans") or {}
        if fans:
            print("参与账号粉丝：", end="")
            print("、".join("{} {}".format(k, v)
                           for k, v in sorted(fans.items(), key=lambda x: -x[1])))
        # 采集门槛：`n_posts` 只包含过门槛的帖，门槛本身要一起报
        if b.get("search_likes_min"):
            print("采集门槛：搜索只收点赞≥%s 的帖（n_posts 已按此过滤）"
                  % b["search_likes_min"])
        ik = b.get("img_kinds") or {}
        if ik:
            tot = sum(ik.values())
            print("带图帖的形态：%s（共 %d 条带图，占窗口 %d%%）" % (
                "、".join("%s %d" % (k, v) for k, v in sorted(ik.items(), key=lambda x: -x[1])),
                tot, round(100 * tot / max(1, b.get("n_posts") or 1))))
        # 判据走势：单点数值说明不了「有人在推」，**变化率**才能
        pts = [r0 for r0 in rows if (r0.get("whistle") or {}).get("score") is not None]
        if len(pts) >= 3:
            def _seq(key):
                return [float(((r0.get("whistle") or {}).get(key)) or 0) for r0 in pts]

            def _line(name, seq):
                d = seq[-1] - seq[0]
                arrow = "↑" if d > 0.05 else ("↓" if d < -0.05 else "→")
                print("%-8s %s   %+.2f" % (
                    name, " → ".join("%.2f" % x for x in seq[-6:]), d))

            # whistle detail 里的三判据不在 obs 顶层，只在最近一轮的 detail 里。
            # 这里用 obs.whistle.score 的走势 + 最新 detail 的三判据做补充。
            for key, name, thr in (("target_share", "靶子集中", 0.40),
                                   ("neg_ratio", "褒贬单向", 0.55),
                                   ("presup_share", "预设集中", 0.60)):
                seq = [x for x in (float(((r0.get("whistle") or {}).get(key)) or 0)
                                   for r0 in pts) if x > 0]
                if len(seq) >= 2:
                    d = seq[-1] - seq[0]
                    arrow = "↑" if d > 0.05 else ("↓" if d < -0.05 else "→")
                    mark = "  ⚠ 在上升" if d > 0.10 else ""
                    print("%-8s %s %s %+.2f（门槛 %.2f）%s" % (
                        name, " → ".join("%.2f" % x for x in seq[-6:]), arrow, d, thr, mark))
        # 同文簇：该议题最近一轮回访点的中位数 —— 簇在长大说明被搬运，转评赞看不出来
        try:
            topic = (b.get("meta") or {}).get("topic") or ""
            if topic:
                midp = {p["mid"]: p.get("topic") for p in
                        db["posts"].find({"topic": topic}, {"mid": 1, "topic": 1})}
                dups = [d.get("dup_n") for d in
                        db["post_stats"].find({"dup_n": {"$exists": True}},
                                              {"meta": 1, "dup_n": 1}).sort("at", -1).limit(400)
                        if (d.get("meta") or {}).get("mid") in midp]
                dups = [x for x in dups if x]
                if dups:
                    dups.sort()
                    print("同文簇（该议题最近的 %d 个回访点）：中位 %d · 最大 %d"
                          % (len(dups), dups[len(dups) // 2], dups[-1]))
        except Exception:                         # noqa: BLE001
            pass
    return 0


def cmd_dbs(c, args) -> int:
    """每个库每个集合多少条、时间跨度。"""
    print(f"{'库':<12}{'集合':<14}{'条数':>7}  {'原帖时间跨度':<40}")
    print("-" * 78)
    for dbn in sorted(c.list_database_names()):
        if dbn in SKIP_DB:
            continue
        for cn in sorted(c[dbn].list_collection_names()):
            coll = c[dbn][cn]
            n = coll.estimated_document_count()
            lo = coll.find_one({"when_ts": {"$gt": 0}}, {"when_iso": 1}, sort=[("when_ts", 1)])
            hi = coll.find_one({"when_ts": {"$gt": 0}}, {"when_iso": 1}, sort=[("when_ts", -1)])
            span = ""
            if lo and hi:
                span = f"{lo.get('when_iso','')} → {hi.get('when_iso','')}"
            print(f"{dbn:<12}{cn:<14}{n:>7}  {span}")
    return 0


def cmd_days(c, args) -> int:
    """按**原帖**日期分组。集合名是检测批次日期，两者不是一回事 ——
    20261113 这个集合里的帖子可能发在 8 月。"""
    coll = c[args.db][args.coll]
    pipe = [
        {"$match": {"when_ts": {"$gt": 0}}},
        {"$group": {"_id": {"$substrBytes": ["$when_iso", 0, 10]}, "n": {"$sum": 1}}},
        {"$sort": {"_id": -1}},
    ]
    rows = list(coll.aggregate(pipe))
    tot = coll.estimated_document_count()
    has = coll.count_documents({"when_ts": {"$gt": 0}})
    print(f"{args.db}.{args.coll} · 共 {tot} 条 · 有原时间的 {has} 条 · {len(rows)} 天")
    print()
    print(f"{'日期':<14}{'条数':>6}  分布")
    print("-" * 60)
    peak = max((r["n"] for r in rows), default=1)
    for r in rows:
        bar = "█" * max(1, round(r["n"] / peak * 30))
        print(f"{r['_id'] or '(无)':<14}{r['n']:>6}  {bar}")
    return 0


def cmd_timeline(c, args) -> int:
    """某议题按天（原帖发布时间）。"""
    coll = c[args.db].get_collection(args.coll or "posts")
    q = {"when_ts": {"$gt": 0}}
    if args.topic:
        q["topic"] = args.topic
    rows = list(coll.aggregate([
        {"$match": q},
        {"$group": {"_id": {"$substrBytes": ["$when_iso", 0, 10]}, "n": {"$sum": 1}}},
        {"$sort": {"_id": 1}},
    ]))
    print(f"{args.db}.{args.coll or 'posts'} · {args.topic or '全部'} · {sum(r['n'] for r in rows)} 条")
    print()
    for r in rows:
        print(f"  {r['_id'] or '(无)':<12}{r['n']:>5}  " + "█" * max(1, r["n"]))
    return 0


def cmd_topics(c, args) -> int:
    """posts 表里每个议题多少条、时间跨度、最早最晚。"""
    coll = c[args.db].get_collection("posts")
    rows = list(coll.aggregate([
        {"$group": {
            "_id": "$topic",
            "n": {"$sum": 1},
            "lo": {"$min": "$when_ts"},
            "hi": {"$max": "$when_ts"},
            "with_time": {"$sum": {"$cond": [{"$gt": ["$when_ts", 0]}, 1, 0]}},
        }},
        {"$sort": {"n": -1}},
    ]))
    print(f"{'议题':<14}{'帖数':>6}{'有原时间':>9}  {'最早':<20}{'最晚':<20}")
    print("-" * 76)
    for r in rows:
        print(f"{r['_id'] or '(空)':<14}{r['n']:>6}{r['with_time']:>9}  "
              f"{_fmt_ts(r['lo']):<20}{_fmt_ts(r['hi']):<20}")
    return 0


def _show_docs(docs: list[dict], full: bool = False) -> None:
    for i, d in enumerate(docs, 1):
        d = {k: v for k, v in d.items() if k != "_id"}
        times = {k: d.get(k) for k in TIME_FIELDS if d.get(k)}
        head = d.get("mid") or d.get("topic") or d.get("claim") or ""
        print(f"[{i}] {head}")
        if times:
            # 用短名而不是切前 6 个字 —— 切出来是 'when_i' / 'fetche'，看的人得猜
            short = {"when_iso": "发布", "fetched_iso": "抓取", "at_iso": "检测"}
            print("    " + " · ".join(f"{short.get(k, k)} {v}" for k, v in times.items()))
        if "topic" in d:
            print(f"    topic={d.get('topic')}  module={d.get('module','')}  "
                  f"hit={d.get('hit','')}  score={d.get('score','')}")
        text = (d.get("text") or d.get("claim") or "").replace("\n", " ")
        if text:
            print(f"    文本: {text[:120]}{'…' if len(text) > 120 else ''}")
        if full:
            print("    " + json.dumps(d, ensure_ascii=False)[:800])
        print()


def cmd_show(c, args) -> int:
    coll = c[args.db][args.coll]
    q = json.loads(args.filter) if args.filter else {}
    docs = list(coll.find(q, {"_id": 0}).limit(args.limit))
    if not docs:
        print(f"{args.db}.{args.coll} 没有匹配 {args.filter or '{}'} 的文档")
        return 0
    print(f"{args.db}.{args.coll} · 匹配 {coll.count_documents(q)} 条 · 显示前 {len(docs)} 条\n")
    _show_docs(docs, full=args.full)
    return 0


def cmd_recent(c, args) -> int:
    """按抓取时间倒序 —— 「最近抓进来的是什么」。"""
    coll = c[args.db][args.coll]
    # 跨帖结果（whistle）没有单篇帖子的 fetched_at —— 它们是整批算出来的，
    # 只有检测时间。按 fetched_at 排会让这些全排到最底（都是 0）。
    has_fetched = coll.count_documents({"fetched_at": {"$gt": 0}})
    sort_key = "fetched_at" if has_fetched else "at"
    docs = list(coll.find({}, {"_id": 0}).sort(sort_key, -1).limit(args.limit))
    label = "最新抓取" if sort_key == "fetched_at" else "最新检测（这批没有抓取时间）"
    print(f"{args.db}.{args.coll} · {label} {len(docs)} 条{chr(10)}")
    _show_docs(docs, full=args.full)
    return 0



def cmd_evidence(c, args) -> int:
    """把一条跨帖结论的证据帖原文翻出来。

    为什么需要这个命令：`whistle` 的结论只有聚合数字（`靶子 [('女司机', 5)]`）。
    光有数字没法判断「这 5 条是不是同一件事的五个说法」——
    要复核一条警报，必须能看到那几条帖到底写了什么。
    """
    vc = c["monitor"]["verdicts"]
    q = {"module": args.module}
    if args.topic:
        q["$or"] = [{"topic": args.topic},
                    {"mid": "__topic__" + args.topic},
                    {"detail.topic": args.topic}]
    d = vc.find_one(q, sort=[("at", -1)])
    if not d:
        print(f"没有 module={args.module} {args.topic or ''} 的结论")
        return 1
    dd = d.get("detail") or {}
    topic = d.get("topic") or (d.get("mid") or "").replace("__topic__", "")
    print(f"【{d.get('verdict')}】{topic} · 分数 {d.get('score')} · {d.get('at_iso')}")
    if dd.get("headline"):
        print(f"  {dd['headline']}")
    print(f"  帖 {dd.get('n')} 条 · 可判 {dd.get('n_ok')} 条")
    print(f"  靶子集中 {dd.get('target_share')} · 褒贬单向 {dd.get('neg_ratio')} · "
          f"预设集中 {dd.get('presup_share')}")
    for label, key in (("盯着", "targets"), ("共同假设", "top_presup"),
                       ("贬得最狠", "top_neg")):
        vals = dd.get(key) or []
        if vals:
            print(f"  {label}：" + "、".join(
                (f"{v[0]}×{v[1]}" if isinstance(v, list) else str(v)) for v in vals))

    ev = dd.get("evidence") or {}
    evn = dd.get("evidence_n") or {}
    if not ev:
        print(chr(10) + "  （这条结论没存证据 mid —— 是改版前的旧数据，重跑一轮就有了）")
        return 0

    try:
        from src.presup_clf import plain as _plain
    except Exception:                                  # noqa: BLE001
        def _plain(x):
            return x or ""

    pc = c["monitor"]["posts"]
    for key, label in (("target", "靶子证据帖"), ("presup", "预设证据帖")):
        items = ev.get(key) or []
        if not items:
            continue
        total = evn.get(key, len(items))
        print(chr(10) + f"--- {label}（存 {len(items)} / 共 {total}）")
        for item in items[:args.n]:
            # 三种形状都要吃：
            #   {"mid","ents","text"}   改版后写的（自带正文快照）
            #   [mid, val]              改版前的（正文得回 posts 查）
            #   [mid, val] 里的 mid 也可能是空串 —— 那是 focus 传了纯文本的老 bug
            if isinstance(item, dict):
                mid, val = item.get("mid") or "", item.get("ents")
                snap = item.get("text") or ""
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                mid, val = item[0], item[1]
                snap = item[2] if len(item) > 2 else ""
            else:
                mid, val, snap = str(item), "", ""
            doc = pc.find_one({"mid": str(mid)}, {"_id": 0}) if mid else None
            if doc:
                txt = _plain(doc.get("text") or "").strip()
            else:
                txt = snap                       # 快照兜底
            txt = " ".join(txt.split())
            who = (doc or {}).get("name") or (doc or {}).get("uid") or ""
            when = (doc or {}).get("when_iso") or (doc or {}).get("when") or ""
            if not doc and not snap:
                print(f"  {mid or '(无 mid)'} · (库里没有这条帖)")
                continue
            # evidence 的值几种形状：实体列表（靶子）/ True（预设命中）/ 字符串。
            # 统一成一个串，别让布尔值走进 join。
            if isinstance(val, list):
                what = "、".join(str(x) for x in val)
            elif isinstance(val, bool):
                what = ""
            else:
                what = str(val or "")
            print(f"  [{when}] {who}  {txt[:110]}")
            if what:
                print(f"          -> {what}")
    return 0


def cmd_find(c, args) -> int:
    coll = c[args.db][args.coll]
    q = json.loads(args.filter)
    docs = list(coll.find(q, {"_id": 0}).limit(args.limit))
    print(f"{args.db}.{args.coll} · {q} · {coll.count_documents(q)} 条\n")
    _show_docs(docs, full=args.full)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--uri", default="",
                    help="留空读 .env 的 MONGO_URI")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--full", action="store_true", help="打印完整文档")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("dbs")
    p = sub.add_parser("post", help="单条帖的热度时间线")
    p.add_argument("mid")
    p.add_argument("-n", type=int, default=50)

    p = sub.add_parser("watch", help="关注列表：哪些帖在被回访")
    p.add_argument("mid", nargs="?", default="")
    p.add_argument("-n", type=int, default=30)

    p = sub.add_parser("series", help="某议题的指标时间线")
    p.add_argument("topic", nargs="?", default="")
    p.add_argument("-n", type=int, default=50)

    p = sub.add_parser("hits", help="各模块命中数 vs 明细条数")
    p.add_argument("--db", default="monitor")

    p = sub.add_parser("days")
    p.add_argument("db")
    p.add_argument("coll")

    p = sub.add_parser("timeline")
    p.add_argument("db")
    p.add_argument("coll", nargs="?", default="posts")
    p.add_argument("topic", nargs="?", default="")

    p = sub.add_parser("topics")
    p.add_argument("db", nargs="?", default="monitor")

    p = sub.add_parser("evidence")
    p.add_argument("module", nargs="?", default="whistle")
    p.add_argument("topic", nargs="?", default="")
    p.add_argument("-n", type=int, default=6)

    p = sub.add_parser("abstract", help="抽象率视图：哪些议题在被玩梗")
    p.add_argument("topic", nargs="?", default="", help="看单个议题的趋势+样例")
    p.add_argument("-n", type=int, default=10, help="点数 / 样例数")
    p.add_argument("--posts", action="store_true",
                   help="列单帖（按 abstract_score 排序），不是议题总览")
    p.add_argument("--line", default="whistle")
    p.add_argument("--only-hit", action="store_true", help="--posts 时只看过阈值的")
    p.add_argument("--lex", action="store_true",
                   help="--posts 时只看候选池（词表像但点赞没过门槛的新帖）")
    p.add_argument("--all-scores", action="store_true",
                   help="--posts 时不加内容门槛（模型分高的全列出来，含 0 赞碎片）")
    p.add_argument("--mark", default="", metavar="MID=0|1",
                   help="人工改判：0=不是抽象（误报），1=是抽象（漏报）")

    p = sub.add_parser("seed", help="靶子词溯源：谁先抛出、怎么扩散")
    p.add_argument("topic")
    p.add_argument("-n", type=int, default=3, help="看前几个靶子词")
    p.add_argument("--line", default="whistle")

    p = sub.add_parser("weird", help="单帖奇葩榜：挑能发微博的帖")
    p.add_argument("topic", nargs="?", default="")
    p.add_argument("-n", type=int, default=10)
    p.add_argument("--min-likes", type=int, default=0)
    p.add_argument("--min-whistle", type=float, default=2.0,
                   help="议题级门槛：只看 whistle 分数 >= 这个值的议题（0=不过滤）")
    p.add_argument("--line", default="whistle")

    p = sub.add_parser("report", help="一条帖的完整档案：帖 + 热度 + 判定 + 议题 + 谣言理由")
    p.add_argument("mid")
    p.add_argument("--line", default="whistle")
    p.add_argument("--only-hit", action="store_true", help="--posts 时只看过阈值的")
    p.add_argument("--all-scores", action="store_true",
                   help="--posts 时不加内容门槛（模型分高的全列出来，含 0 赞碎片）")
    p.add_argument("--mark", default="", metavar="MID=0|1",
                   help="人工改判：0=不是抽象（误报），1=是抽象（漏报）")
    p.add_argument("--rumor-line", default="rumor")
    p.add_argument("--days", type=int, default=7, help="往前找几天")
    p.add_argument("-n", type=int, default=5, help="obs 打几个点")
    p.add_argument("--width", type=int, default=120, help="正文截断宽度")
    p.add_argument("--presup-words", type=int, default=5, help="这条帖的预设词取几个")
    p.add_argument("--cluster-window", type=int, default=400,
                   help="算复读簇时看该议题最近多少条帖")

    p = sub.add_parser("entity", help="按 mid 查实体/褒贬（obs 没有 mid，实体在 whistle 明细里）")
    p.add_argument("mid")
    p.add_argument("--line", default="whistle")
    p.add_argument("--only-hit", action="store_true", help="--posts 时只看过阈值的")
    p.add_argument("--all-scores", action="store_true",
                   help="--posts 时不加内容门槛（模型分高的全列出来，含 0 赞碎片）")
    p.add_argument("--mark", default="", metavar="MID=0|1",
                   help="人工改判：0=不是抽象（误报），1=是抽象（漏报）")
    p.add_argument("--day", default="")
    p.add_argument("-n", type=int, default=5, help="obs 打几个点")

    p = sub.add_parser("fulltext", help="取一条帖的完整正文（微博搜索给的是截断版）")
    p.add_argument("mid")
    p.add_argument("--save", action="store_true", help="把全文写回 monitor.posts")

    p = sub.add_parser("mids", help="按 mid 批量取原帖（跨库：whistle 的 mid → monitor.posts）")
    p.add_argument("mids", nargs="*", help="一个或多个 mid")
    p.add_argument("--from", dest="frm", default="", metavar="议题",
                   help="从这个议题最新结论的 hit_mids 取 mid")
    p.add_argument("--kind", default="", choices=["", "target", "presup"],
                   help="只取靶子或预设命中")
    p.add_argument("--line", default="whistle", help="检测线库名")
    p.add_argument("-n", type=int, default=0, help="最多几条")
    p.add_argument("--width", type=int, default=140, help="正文截断宽度")

    p = sub.add_parser("judge", help="回放一条议题结论：看它当时判了哪些原帖")
    p.add_argument("topic")
    p.add_argument("--day", default="", help="限定检测日 YYYYMMDD（默认找最近一天）")
    p.add_argument("--line", default="whistle", help="检测线库名（whistle/rumor/spam）")
    p.add_argument("-n", type=int, default=0, help="最多显示几条帖（0 = 全部）")
    p.add_argument("--width", type=int, default=160, help="正文截断宽度")
    p.add_argument("--all", dest="full_text", action="store_true", help="打印完整正文")
    p.add_argument("--ablate", type=int, nargs="?", const=5, default=0,
                   metavar="K", help="消融：逐条移除前 K 条帖重算，看结论对哪条敏感（默认 5）")

    p = sub.add_parser("prune-likes",
                       help="删掉点赞不足的搜索帖，让老数据对齐采集门槛")
    p.add_argument("floor", nargs="?", type=int, default=100)
    p.add_argument("--yes", action="store_true", help="真删；不加只统计")
    p.add_argument("--all-src", action="store_true",
                   help="连转发链来的帖一起删（默认不删，那批本来就没多少赞）")

    for name in ("show", "recent", "find"):
        p = sub.add_parser(name)
        p.add_argument("db")
        p.add_argument("coll")
        if name == "find":
            p.add_argument("filter")
        else:
            p.add_argument("filter", nargs="?", default="")

    args = ap.parse_args()
    try:
        c = _client(_resolve_uri(args.uri))
        c.server_info()
    except Exception as e:                        # noqa: BLE001
        print(f"连不上 {_resolve_uri(args.uri)}：{type(e).__name__}: {e}")
        return 2

    if args.cmd == "post":
        return cmd_post(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "watch":
        return cmd_watch(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "series":
        return cmd_series(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "prune-likes":
        return cmd_prune_likes(_resolve_uri(args.uri),
                               getattr(args, "db", "") or "monitor", args)
    if args.cmd == "seed":
        return cmd_seed(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "weird":
        return cmd_weird(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "abstract":
        return cmd_abstract(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "report":
        return cmd_report(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "entity":
        return cmd_entity(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "fulltext":
        return cmd_fulltext(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "mids":
        return cmd_mids(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor", args)
    if args.cmd == "judge":
        return cmd_judge(_resolve_uri(args.uri),
                         getattr(args, "db", "") or "monitor", args)
    if args.cmd == "hits":
        # 签名不同：它按模块名去猜集合，不需要 client 已连好的 handle，
        # 硬塞进 fn 表会让所有命令改成两套签名。
        return cmd_hits(_resolve_uri(args.uri), getattr(args, "db", "") or "monitor")

    fn = {
        "dbs": cmd_dbs, "days": cmd_days, "timeline": cmd_timeline,
        "topics": cmd_topics, "show": cmd_show, "recent": cmd_recent,
        "find": cmd_find, "evidence": cmd_evidence,
    }[args.cmd]
    return fn(c, args)


if __name__ == "__main__":
    raise SystemExit(main())
