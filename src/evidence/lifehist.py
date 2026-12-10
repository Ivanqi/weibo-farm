"""词条生命史 —— 这个词条是从哪儿来的、怎么上来的、谁在接力、有没有反向词条。

回答的是「它怎么被造出来、现在被谁用着」，**不是**「为什么会有这个热搜」：
后者要推断平台排序权重与运营干预，我们的数据里没有这些，硬答就是猜。
所以五段里最后一段固定写「不能说的」，把边界摆在卡上（R8：结论要指得出原始数据）。

数据全部现成，零请求：
- `monitor.hot_items`：这个词条<什么时候上榜、第几名>
- `monitor.hot_posts`：这个词条下的帖<谁发的、几点发的、转赞>
- `split`（`split_family.split_count`）：它属于哪个事件族、族里还有几条词条
- `account_kind.kind_of()`：作者是媒体 / 政务 / 机构 / 个人

两个坑（2026-12-10 实测）：
1. `hot_items.ts` 与 `hot_posts.ts` 在库里是**字符串**，`{"ts": {"$gte": 数字}}` 查不出东西，
   而且不报错（R7 类）。所以这里全部取回来在 Python 里 `float()` 过滤。
2. 「首次上榜」与「首帖发布」是两个时刻，差多少小时才是我们自己的采集滞后（R6）。
"""

from __future__ import annotations

from src import times as T
from src import account_kind as AK

COLL_ITEMS = "hot_items"
COLL_POSTS = "hot_posts"
MAX_POSTS = 5000

# 词条名里「往坏 / 往好」走的评价词。只用来判**同族词条之间方向是否相反**，
# 不判任何人或事的对错——方向相反本身就是事实（同一主体，两种评价同时在榜）。
NEG = ("反转", "塌房", "翻车", "黑料", "争议", "质疑", "被骂", "脱粉", "骂战",
       "批评", "不满", "下架", "抵制", "凉了", "道歉", "翻脸", "打脸")
POS = ("火力全开", "封神", "好评", "口碑爆", "赢麻", "力挺", "称赞", "点赞",
       "夺冠", "破纪录", "出圈", "圈粉", "状态火热", "太强了")

KIND_CN = {"media": "媒体", "gov": "政务", "org": "机构", "person": "个人"}


def _f(v):
    """字符串数字 → float；拿不到就 None（缺失 ≠ 0，R7）。"""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _kind(name: str) -> str:
    try:
        return AK.kind_of(str(name or ""))
    except Exception:                                       # noqa: BLE001
        return "person"


def _coll(db, name: str):
    if hasattr(db, "client"):
        return db.client["monitor"][name]
    return db[name]


def birth(db, word: str, days: float = 7.0) -> dict:
    """上榜史 + 首帖。返回 {} 表示一条数据都没有（不是「没有发生」，R2）。"""
    cut = T.now() - days * 86400
    items = []
    for r in _coll(db, COLL_ITEMS).find({"word": word}, {"ts": 1, "rank": 1}):
        ts = _f(r.get("ts"))
        if ts is None or ts < cut:
            continue
        items.append((ts, _f(r.get("rank"))))
    posts = []
    for r in _coll(db, COLL_POSTS).find(
            {"word": word},
            {"when_ts": 1, "ts": 1, "name": 1, "mid": 1, "uid": 1}).limit(MAX_POSTS):
        pub = T.pub_ts(r)
        seen = T.seen_ts(r)
        if not pub:
            continue
        posts.append((pub, seen, r.get("name") or "", r.get("mid") or ""))

    out = {"days": days, "n_items": len(items), "n_posts": len(posts)}
    if not items and not posts:
        return {}                                       # 一条都没有 → 让调用方明说没算出来
    if items:
        items.sort()
        ranks = [rk for _ts, rk in items if rk]
        out["first_item_ts"] = items[0][0]
        out["first_item_rank"] = items[0][1]
        out["last_item_ts"] = items[-1][0]
        out["best_rank"] = min(ranks) if ranks else None
    if posts:
        posts.sort()
        pub, seen, name, mid = posts[0]
        out["first_post_ts"] = pub
        out["first_post_name"] = name
        out["first_post_mid"] = mid
        out["first_post_kind"] = _kind(name)
        out["first_seen_ts"] = seen or 0.0
        if out.get("first_item_ts") and pub:
            out["board_lag_h"] = round((out["first_item_ts"] - pub) / 3600.0, 1)
        if seen and pub:
            out["pick_lag_h"] = round((seen - pub) / 3600.0, 1)
    return out


def relay(rows: list[dict], cap: int = 3) -> dict:
    """谁在接力：转发最多的几个号 + 媒体/政务占比。"""
    rows = [r for r in rows if r.get("name") or r.get("uid")]
    tot = len(rows)
    kinds = [_kind(r.get("name")) for r in rows]
    official = sum(1 for k in kinds if k in ("media", "gov", "org"))
    ranked = sorted(rows, key=lambda r: (-(_f(r.get("reposts")) or 0),
                                         -(_f(r.get("likes")) or 0)))
    top = []
    seen = set()
    for r in ranked:
        key = str(r.get("uid") or r.get("mid") or "")
        if key in seen:
            continue
        seen.add(key)
        top.append({"name": r.get("name") or "", "uid": r.get("uid") or "",
                    "reposts": int(_f(r.get("reposts")) or 0),
                    "likes": int(_f(r.get("likes")) or 0),
                    "kind": _kind(r.get("name"))})
        if len(top) >= cap:
            break
    return {"n": tot, "official": official,
            "official_share": (official / tot) if tot else None, "top": top}


def _polarity(name: str, subject: str) -> int:
    rest = str(name or "")
    if subject and subject in rest:
        rest = rest.replace(subject, "")
    n = sum(1 for w in NEG if w in rest)
    p = sum(1 for w in POS if w in rest)
    if p > n:
        return 1
    if n > p:
        return -1
    return 0


def counter(split: dict, word: str) -> list[str]:
    """同族里方向相反的词条（同一个主体，两种评价同时在榜）。"""
    items = [str(w) for w in (split or {}).get("examples") or [] if w]
    subject = str((split or {}).get("frag") or "")
    mine = _polarity(word, subject)
    if not mine:
        return []
    return [w for w in items if w != word and _polarity(w, subject) == -mine][:3]


def counter_from_board(db, word: str, hours: float = 48.0) -> list[str]:
    """不依赖 split 的对冲检测：直接在 `hot_items` 里找同主体、方向相反的词条。

    为什么需要这一条：`split` 只有 `evidence_words` 那一层会算，走
    `scripts/evidence_buzz --word` 时它是空的，于是「对冲」那一行整段不出现
    （2026-12-10 实测：谷爱凌火力全开 vs 谷爱凌从被质疑到捐款第二，一对都没印出来）。
    主体用 `eventid.entity_norm()`（R4：一处实现），查不到就退回词条前 4 字。
    """
    if db is None or not word:
        return []
    try:
        from src import eventid as _EID
        subject = _EID.entity_norm(word) or ""
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _s
        _s.skip("lifehist.py:entity_norm", e)
        subject = ""
    if len(subject) < 2:
        subject = word[:4]
    mine = _polarity(word, "")
    if not mine:
        return []
    cut = T.now() - hours * 3600
    seen = []
    try:
        for r in _coll(db, COLL_ITEMS).find({}, {"word": 1, "ts": 1}):
            ts = _f(r.get("ts"))
            if ts is None or ts < cut:
                continue
            w = str(r.get("word") or "")
            if not w or w == word or subject not in w or w in seen:
                continue
            if _polarity(w, subject) == -mine:
                seen.append(w)
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _s
        _s.skip("lifehist.py:counter_board", e)
        return []
    return seen[:3]


def build(db, word: str, rows: list[dict], split: dict | None = None,
          days: float = 7.0) -> dict:
    if db is None or not word:
        return {}
    try:
        h = birth(db, word, days=days)
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _s
        _s.skip("lifehist.py:birth", e)
        return {}
    if not h:
        return {}
    # hot_posts 里没有这个词条的行时（直搜/哨点捞到的词就常是这样），
    # 退一步用**本卡样本**里最早的一条，但措辞必须说清「本卡样本里」——
    # 样本最早 ≠ 事件最早（R6：别把观测时间当发生时间）。
    if not h.get("first_post_ts") and rows:
        cand = [(T.pub_ts(r), r) for r in rows if T.pub_ts(r)]
        if cand:
            cand.sort(key=lambda x: x[0])
            pub, r = cand[0]
            h["first_post_ts"] = pub
            h["first_post_name"] = r.get("name") or ""
            h["first_post_kind"] = _kind(r.get("name"))
            h["first_post_src"] = "sample"
    h["relay"] = relay(rows or [])
    h["counter"] = counter(split or {}, word) or counter_from_board(db, word)
    h["word"] = word
    return h


def _pct(x) -> str:
    return "—" if x is None else "%d%%" % round(x * 100)


def lines(h: dict) -> list[str]:
    """渲染成 markdown 列表项。调用方负责挂到哪一段下面。"""
    if not h:
        return []
    out = []
    if h.get("n_items"):
        rk = h.get("first_item_rank")
        best = h.get("best_rank")
        out.append("- 上架：**%s** 第一次出现在榜上%s，到 %s 为止共 **%d 次**%s。" % (
            T.fmt(h["first_item_ts"]),
            ("（第 %d 名）" % int(rk)) if rk else "",
            T.fmt(h.get("last_item_ts") or 0),
            h["n_items"],
            ("，最好第 %d 名" % int(best)) if best else ""))
    else:
        out.append("- 上架：近 %d 天的 `hot_items` 里**没有这个词条**——"
                   "也就是说它不是从热搜榜进来的（可能是直搜或哨点捞到的）。"
                   % int(h.get("days") or 7))
    if h.get("first_post_ts"):
        lag = h.get("board_lag_h")
        if lag is None:
            _rel = ""
        elif lag >= 0:
            _rel = "；比它第一次上榜早 **%.1f 小时**" % lag
        else:
            # 词条先上榜、帖后抓到 —— 这是我们的采样起点，不是「事件的第一条帖」。
            _rel = "；比它第一次上榜晚 **%.1f 小时**（这是我们的采样起点，不能当「事件的第一条帖」）" % abs(lag)
        _srcnote = ("（本卡样本里最早的一条）"
                    if h.get("first_post_src") == "sample" else "")
        out.append("- 最早一条帖：%s 发的（%s）%s%s。" % (
            T.fmt(h["first_post_ts"]),
            KIND_CN.get(h.get("first_post_kind") or "person", "个人"),
            _rel, _srcnote))
    rl = h.get("relay") or {}
    if rl.get("top"):
        names = "、".join("@%s（转 %d / 赞 %d）" % (t["name"] or t["uid"], t["reposts"], t["likes"])
                         for t in rl["top"])
        out.append("- 接力：转发最多的 %d 个号是 %s；媒体/政务/机构占 **%s**（%d 帖 %d 个）。" % (
            len(rl["top"]), names, _pct(rl.get("official_share")),
            rl.get("n") or 0, rl.get("official") or 0))
    if h.get("counter"):
        items = "".join("「%s」" % w for w in h["counter"])
        out.append("- 对冲：同一主体还有 %d 条方向相反的词条在榜 %s—— 同一个主体，"
                   "两种评价同时在榜（不是「谁说得对」，是两种说法都上来了）。"
                   % (len(h["counter"]), items))
    out.append("- 不能说的：榜单排序权重、商业合作位、运营干预我们都看不到；"
               "这一段只说「它出现在哪、谁在传」，不回答「为什么是它」。")
    return out


def section(h: dict) -> str:
    ls = lines(h)
    if not ls:
        return ""
    return "## 这个词条是怎么来的\n" + "\n".join(ls) + "\n"
