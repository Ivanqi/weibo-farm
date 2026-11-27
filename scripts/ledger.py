"""每日一页账（C 版）：把今天所有「有操作迹象」的事件压成一张表。

## 为什么要有这一页

证据卡是一件事一篇，长、慢、每天出不到几张。用户要的「少而准、一眼看完」
在这里：**每个事件一行，五个硬指标 + 一个判定档**，想深挖再点进对应的卡。

## 五个硬指标怎么算（都只用库里的东西，零新请求）

| 指标 | 算法 | 为什么是它 |
|---|---|---|
| 齐发号 | 同一 10 分钟桶里最多有几个不同的号 | 水军靠「分钟级同时唤起」，自然讨论撞不到 |
| 同骨架 | 去实体化后 4-gram 相同、≥3 个号 | 「换号换不掉模板」，生成器指纹 |
| 同注册 | 同一天注册的号 ≥3 个 | 批次的硬证据（比「低粉新号」硬） |
| 跨词条 | 同一批号出现在 ≥3 个词条里 | 战役级复用；但媒体通稿也会满足，故要和其他项一起看 |
| 低粉 | 已核验号里粉丝 <500 的占比 | 单独看没有区分度（86% 的号只出现一次），只当辅助 |

## 判定档（只写档名，不写结论句）

- `疑似投放`：齐发 ≥8 且（同骨架 ≥1 或 同注册 ≥1）
- `机构分发`：媒体/机构名占比 ≥60%（通稿、融媒体模板）
- `自然扩散`：齐发 <8 且 同骨架 0 且 同注册 0
- `待核`：其余

判定档故意粗：这一页的作用是**指路**，不是定案。
"""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

from src.mongo_store import MongoStore, default_db, default_uri
from src import account_kind as AK
from src import generator as GN

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "article" / "ledger"
CST = datetime.timezone(datetime.timedelta(hours=8))
DEMOG = ROOT / "data" / "vet" / "demog.json"

BURST_WIN = 60           # 齐发窗口（秒）
# 齐发门槛不能用绝对数：实测热搜词 10 分钟桶的号数 p50=15、p90=48，
# 「≥8 个号」这种阈值在热词上人人满足（2505 个桶里 95.4% 过线），一点区分度都没有。
# 改成「倍数」：某一分钟的号数 ÷ 这个词自己的每分钟中位数。
BURST_MIN = 6            # 同一分钟内至少几个号
BURST_RATIO = 3.0        # 且达到自身中位数的几倍
GEN_MIN_UIDS = 3         # 同骨架簇最少几个号
REG_MIN = 3              # 同注册日最少几个号
CROSS_MIN = 3            # 跨几个词条算「战役级复用」
LOWFAN = 500


# ---- 小工具 -------------------------------------------------------------
def _w(s: str) -> int:
    """东亚宽度：中文按 2 计，用于对齐。"""
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, n: int) -> str:
    s = str(s)
    gap = n - _w(s)
    return s + " " * max(0, gap)


def _day_range(day: str) -> tuple[float, float]:
    """`20261127` → 当天 [00:00, 24:00) 的 UTC 秒。"""
    d = datetime.datetime.strptime(day, "%Y%m%d").replace(tzinfo=CST)
    t0 = d.timestamp()
    return t0, t0 + 86400


def _load_demog() -> dict:
    """读主页核验缓存：`uid` 键存 profile，`d:<uid>` 键存 detail（注册日/属地）。"""
    if not DEMOG.exists():
        return {}
    try:
        return json.loads(DEMOG.read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        return {}


# ---- 五个指标 -----------------------------------------------------------
def burst_uids(rows: list[dict]) -> tuple[int, float]:
    """返回 (同一分钟内最多号数, 该值 ÷ 每分钟号数中位数)。

    倍数才是可比的：热词本来就每分钟好几个人发，冷词一个人发就是异常。
    """
    buckets: dict[int, set] = {}
    for r in rows:
        t = r.get("_t")
        uid = str(r.get("uid") or "")
        if not t or not uid:
            continue
        buckets.setdefault(int(t // BURST_WIN), set()).add(uid)
    if not buckets:
        return 0, 0.0
    counts = sorted(len(s) for s in buckets.values())
    # 取**下中位**：桶数为偶数时取偏小的那个，否则 `[1, 5]` 会算出中位 5、倍数 1.0，
    # 把「某一分钟炸了」判成「很平稳」（测试抓出来的）。
    mid = counts[(len(counts) - 1) // 2] or 1
    peak = counts[-1]
    return peak, round(peak / mid, 1)


def gen_stats(rows: list[dict]) -> dict:
    """同骨架簇：返回 {n: 簇数, top: 最大簇号数, top_media: 最大簇里媒体/政务名占比}。

    `top_media` 是关键：通稿分发与投放都会「同骨架」，区别只在**发的人是谁**。
    只看簇数会把每一次融媒通稿标成投放（实测改前 14 个事件 12 个「疑似投放」）。
    """
    out = {"n": 0, "top": 0, "top_media": 0.0}
    if len(rows) < GEN_MIN_UIDS:
        return out
    try:
        cl = GN.cluster(rows, min_uids=GEN_MIN_UIDS, key_text="text", key_time="_t")
    except Exception:                                    # noqa: BLE001
        return out
    if not cl:
        return out
    best = max(cl, key=lambda c: c.get("n_uids") or 0)
    names = [p.get("name") or "" for p in (best.get("posts") or [])]
    out["n"] = len(cl)
    out["top"] = int(best.get("n_uids") or 0)
    out["top_media"] = round(media_share(names), 2)
    out["top_text"] = (best.get("rep") or "")[:40]
    return out


def regday_groups(uids: list[str], cache: dict) -> tuple[int, str]:
    """同一天注册的号有几组（≥REG_MIN 个号算一组），返回 (组数, 例示日期)。"""
    tags: dict[str, set] = {}
    for u in uids:
        d = cache.get("d:" + str(u)) or {}
        day = d.get("reg_day") or ""
        if day:
            tags.setdefault(day, set()).add(u)
    hits = {d: s for d, s in tags.items() if len(s) >= REG_MIN}
    if not hits:
        return 0, ""
    best = max(hits.items(), key=lambda kv: len(kv[1]))
    return len(hits), best[0]


def lowfan_share(uids: list[str], cache: dict) -> float | None:
    """已核验号里粉丝 <500 的占比；一个都没核到就返回 None（缺失≠0）。"""
    fans = []
    for u in uids:
        p = cache.get(str(u)) or {}
        if p.get("ok") and p.get("fans") is not None:
            fans.append(int(p.get("fans") or 0))
    if not fans:
        return None
    return sum(1 for f in fans if f < LOWFAN) / len(fans)


def media_share(names: list[str]) -> float:
    if not names:
        return 0.0
    sh = AK.shares(names)
    return (sh.get("c_gov", 0) + sh.get("c_media", 0)) / max(1, sh.get("n", 1))


# ---- 判定档 -------------------------------------------------------------
def verdict_of(m: dict) -> str:
    """先判「机构分发」再判「疑似投放」：媒体通稿天然满足同骨架与齐发，

    顺序反过来会把每一次通稿分发都标成投放（实测改前 14 个事件里 12 个「疑似投放」）。
    """
    if m["media"] >= 0.60:
        return "机构分发"
    if (m["burst"] >= BURST_MIN and m["burst_r"] >= BURST_RATIO
            and m["gen"] >= 1 and m["gen_top"] >= GEN_MIN_UIDS
            and m["gen_top_media"] < 0.30):
        return "疑似投放"
    if m["burst_r"] < 1.5 and m["gen"] == 0 and m["reg"] == 0:
        return "自然扩散"
    return "待核"


# ---- 主流程 -------------------------------------------------------------
def collect(db, day: str, limit: int = 30, with_gen: bool = True) -> list[dict]:
    """今天的候选事件：优先取当天出过卡的对象，其次取当天报警的议题。"""
    t0, t1 = _day_range(day)
    cache = _load_demog()

    # 事件集合：当天卡片（buzz/claim/subject）+ 当天有帖的词条
    cards = list(db["evidence_cards"].find({"day": day}))
    subjects = [(c.get("kind"), c.get("subject")) for c in cards if c.get("subject")]

    # 跨词条：近 7 天同一 uid 出现在几个词条里（一次扫完，O(行数)）
    since = t1 - 7 * 86400
    uid_words: dict[str, set] = {}
    for r in db["hot_posts"].find({"ts": {"$gte": since}},
                                  {"uid": 1, "word": 1}):
        uid = str(r.get("uid") or "")
        if uid:
            uid_words.setdefault(uid, set()).add(r.get("word") or "")

    out: list[dict] = []
    seen: set[str] = set()
    for kind, word in subjects:
        if not word or word in seen:
            continue
        seen.add(word)
        rows = [dict(r) for r in db["hot_posts"].find(
            {"word": word, "ts": {"$gte": t0, "$lt": t1}},
            {"uid": 1, "name": 1, "ts": 1, "text": 1, "likes": 1})]
        if not rows:
            rows = [dict(r) for r in db["posts"].find(
                {"topic": word, "when_ts": {"$gte": t0, "$lt": t1}},
                {"uid": 1, "name": 1, "when_ts": 1, "text": 1, "likes": 1})]
            for r in rows:
                r["_t"] = r.get("when_ts")
        else:
            for r in rows:
                r["_t"] = r.get("ts")
        if len(rows) < BURST_MIN:
            continue
        uids = [str(r.get("uid") or "") for r in rows if r.get("uid")]
        names = [r.get("name") or "" for r in rows]
        cross = sum(1 for u in set(uids) if len(uid_words.get(u) or ()) >= CROSS_MIN)
        g, rd = regday_groups(uids, cache)
        peak, ratio = burst_uids(rows)
        gs = gen_stats(rows) if with_gen else {"n": 0, "top": 0, "top_media": 0.0}
        m = {
            "word": word, "kind": kind, "n_posts": len(rows), "n_uids": len(set(uids)),
            "burst": peak, "burst_r": ratio,
            "gen": gs["n"], "gen_top": gs["top"], "gen_top_media": gs["top_media"],
            "gen_text": gs.get("top_text", ""),
            "reg": g, "reg_day": rd,
            "cross": cross,
            "lowfan": lowfan_share(uids, cache),
            "media": media_share(names),
        }
        m["verdict"] = verdict_of(m)
        out.append(m)

    out.sort(key=lambda m: (-m["burst_r"], -m["gen"], -m["reg"]))
    return out[:limit]


def render(rows: list[dict], day: str) -> str:
    head = ["# 每日一页账 · %s" % day, ""]
    if not rows:
        head.append("今天没有可判的事件。")
        return "\n".join(head) + "\n"
    cols = [("事件", 26), ("帖", 5), ("号", 5), ("齐发", 5), ("倍数", 6),
            ("骨架/簇媒体", 12), ("同注册", 7), ("跨词条", 7), ("低粉", 6),
            ("媒体", 6), ("判定", 10)]
    lines = [" | ".join(_pad(t, w) for t, w in cols)]
    for m in rows:
        lf = "—" if m["lowfan"] is None else "%d%%" % round(m["lowfan"] * 100)
        lines.append(" | ".join([
            _pad(m["word"][:26], 26), _pad(m["n_posts"], 5), _pad(m["n_uids"], 5),
            _pad(m["burst"], 5), _pad("%.1fx" % m["burst_r"], 6),
            _pad("%d·%d%%" % (m["gen"], round(m["gen_top_media"] * 100)), 12),
            _pad(m["reg"], 7),
            _pad(m["cross"], 7), _pad(lf, 6),
            _pad("%d%%" % round(m["media"] * 100), 6), _pad(m["verdict"], 10),
        ]))
    body = [
        head[0], "",
        "口径：齐发=同一分钟内最多号数，倍数=该值÷这个词自己每分钟号数的中位数"
        "（用倍数是因为热词本来就每分钟好几个人发，绝对数人人过线）；"
        "同骨架=去实体化后 4-gram 相同（≥3 号），显示「簇数·最大簇里媒体/政务占比」"
        "——通稿和投放都有骨架，区别只在发的人是谁；同注册=同一天注册≥3 号；"
        "跨词条=近 7 天出现在≥3 个词条；低粉=已核验号里粉丝<500 的占比"
        "（一个都没核到的写 —，不当 0）；媒体=名字判为政务/媒体的占比。",
        "",
    ] + lines + [
        "",
        "判定档：机构分发=媒体/机构名≥60%% · 疑似投放=齐发≥%d 且 倍数≥%.0fx 且"
        "最大骨架簇≥3 号且簇内媒体<30%% · 自然扩散=倍数<1.5 且无同骨架无同注册 · 待核=其余。"
        % (BURST_MIN, BURST_RATIO),
    ]
    return "\n".join(body) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="每日一页账")
    ap.add_argument("--day", default=datetime.datetime.now(CST).strftime("%Y%m%d"))
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--no-gen", action="store_true", help="跳过同骨架计算（快，但判定只剩齐发）")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--tsv", action="store_true")
    a = ap.parse_args()

    db = MongoStore(default_uri(), default_db()).db
    rows = collect(db, a.day, a.top, with_gen=not a.no_gen)
    text = render(rows, a.day)
    print(text)
    if a.tsv:
        for m in rows:
            print("\t".join(str(m.get(k)) for k in
                            ("word", "n_posts", "n_uids", "burst", "gen", "reg",
                             "cross", "lowfan", "verdict")))
    if a.write:
        OUT.mkdir(parents=True, exist_ok=True)
        p = OUT / ("%s.md" % a.day)
        p.write_text(text, encoding="utf-8")
        print("→ %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
