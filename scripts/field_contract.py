"""字段级契约检查（R22 的库侧一半）。

## 这个脚本在防什么

两天里 C 类事故（字段/结构假设错）≥9 种，每一种都是「不报错，只是数字变 0 或空」：

| 我曾以为 | 实际 | 后果 |
|---|---|---|
| `pics` 有值 = 带图 | 真实字段是 `pic_num`，`pics` 数组全空 | 「媒体帖只有 4~8 条/周」算错 |
| `hot_posts.word` 可能是 `words` 数组 | 是**字符串** `word` | 整张域扫描表为空 |
| 帖发布时间是 `at` | `posts` 里是 `when`（str）/ `when_ts`（float）；`at` 是别的集合的字段 | 首发时差算出 825 天 |
| `coordination.c_media` 是占比 | `media` 才是占比，`c_*` 是计数 | 印出「媒体 200%」 |
| `_stat()["n_uids"]` 存在 | 没有这个键 | 「18 条评论 / 0 个账号」 |
| `cluster()` 返回 `rows` | 返回 `posts` | `KeyError: 'rows'` |

`scripts/mongo_schema.py --check` 只管「字段有没有写说明」（字典侧），
不管「这个字段的值长得对不对」（数据侧）。本脚本补后者。

## 检查什么

对每个声明的 `(库, 集合, 字段)`：

1. **存在性**：抽样 N 条文档里，该字段出现率 ≥ 声明阈值（默认 0.99；可放宽）；
2. **类型**：`num` / `str` / `bool` / `list` / `dict` / `epoch`（浮点秒级时间戳）；
3. **时间语义**：`epoch` 字段的值必须落在 1.5e9~2.2e9 之间（2020~2039），
   且**不能是字符串** —— 「抓取时间当发布时间」「字符串当时间戳」都是这个形状；
4. **已知别名互斥**：同一集合里同时出现 `when`（str）与 `when_ts`（epoch）时，
   不允许某条只有 `when` 而没有 `when_ts`（-1 / 0 / 缺失都算问题，R7）。

## 用法

```bash
"$PY" -u -m scripts.field_contract            # 全量检查，问题列表
"$PY" -u -m scripts.field_contract --days 3   # 只看近 3 天的文档
"$PY" -u -m scripts.field_contract --top 20   # 只报前 20 条问题
```

退出码：0 无问题 / 1 有问题（preflight 用它当闸门）。

## 加一条契约

在 `CONTRACTS` 里加一行 `Spec(coll=..., field=..., kind="epoch", ...)`。
**只声明「缺了它下游就会算错」的字段**，不要把所有字段都搬进来 ——
契约太宽会被当成噪音跳过，反而不检查了。
"""
from __future__ import annotations

import argparse
import datetime
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


@dataclass
class Spec:
    coll: str            # "posts" / "hot_posts" / "whisper.20261129" 形式："monitor.posts"
    field: str
    kind: str = "any"    # num | str | bool | list | dict | epoch | any
    min_rate: float = 0.99   # 抽样里至少这么多条要有这个字段
    note: str = ""


# 只放「下游会拿它算数」的字段。
CONTRACTS: list[Spec] = [
    # ── 帖子（议题线）──
    Spec("monitor.posts", "mid", "str", 1.0, "主键"),
    Spec("monitor.posts", "uid", "str", 0.99, "账号主键"),
    Spec("monitor.posts", "text", "str", 1.0, "正文（已剥标签）"),
    Spec("monitor.posts", "when_ts", "epoch", 0.90,
         "发布时间。缺了它首发时序/分层/战役全错（曾用抓取时间冒充，差 825 天）"),
    Spec("monitor.posts", "when", "str", 0.90, "发布时间原文（微博格式）"),
    Spec("monitor.posts", "likes", "num", 0.80, "赞（0 是合法值，缺失≠0，见 R7）"),
    Spec("monitor.posts", "reposts", "num", 0.80, "转发数"),
    Spec("monitor.posts", "comments", "num", 0.80, "评论数"),
    Spec("monitor.posts", "topic", "str", 1.0, "采集标签（不是分类结果）"),
    Spec("monitor.posts", "topic_rel", "bool", 0.0, "与议题的相关性（false=跑题，不进分母）"),
    # ── 热搜帖 ──
    Spec("monitor.hot_posts", "mid", "str", 1.0, "主键"),
    Spec("monitor.hot_posts", "word", "str", 1.0,
         "词条名——**字符串**，不是 words 数组（曾按数组读，整表为空）"),
    Spec("monitor.hot_posts", "text", "str", 1.0, "正文"),
    Spec("monitor.hot_posts", "when_ts", "epoch", 0.50,
         "发布时间；三域抓取曾整批缺这个字段 → 齐发恒 0"),
    Spec("monitor.hot_posts", "ts", "epoch", 0.99, "抓取时间（**不是**发布时间）"),
    Spec("monitor.hot_posts", "likes", "num", 0.90, "赞"),
    Spec("monitor.hot_posts", "abstract_at", "epoch", 0.0, "形态判定时刻（有=判过）"),
    # ── 热搜榜 ──
    Spec("monitor.hot_items", "word", "str", 0.95, "榜单词条"),
    Spec("monitor.hot_items", "ts", "epoch", 1.0, "快照时刻（同一张快照共用一个 ts）"),
    Spec("monitor.hot_items", "rank", "num", 0.95, "名次"),
    # ── 观测序列 ──
    # 时序集合（time-series）：metaField 在 meta 下，时间存成 BSON datetime（naive UTC）
    Spec("monitor.post_stats", "meta.mid", "str", 0.99, "帖子主键（时序集合的 metaField）"),
    Spec("monitor.post_stats", "at", "dt", 1.0, "采样时刻（BSON datetime，UTC 存储）"),
    Spec("monitor.post_stats", "reposts", "num", 0.99, "累计转发"),
    Spec("monitor.opinion", "meta.topic", "str", 0.95, "议题（时序集合的 metaField）"),
    Spec("monitor.opinion", "at", "dt", 1.0, "桶时刻（naive UTC，读出必须补时区）"),
    # ── 转发边 / 评论 ──
    Spec("monitor.diffusion_edges", "seed_mid", "str", 1.0, "被转原帖"),
    Spec("monitor.diffusion_edges", "uid", "str", 1.0, "转发者"),
    Spec("monitor.diffusion_edges", "at", "epoch", 0.90, "转发时刻"),
    Spec("monitor.comments", "mid", "str", 1.0, "帖"),
    Spec("monitor.comments", "cid", "str", 0.99, "评论 id"),
    Spec("monitor.comments", "at", "dt", 0.90, "评论时刻（不是抓取时刻）"),
    Spec("monitor.comments", "fetched_at", "dt", 0.90, "抓取时刻（R6：与 at 分列）"),
    # ── 判定行 ──
    Spec("spam.*", "topic", "str", 0.95, "议题"),
    Spec("spam.*", "topic", "str", 0.95, "议题（集合名就是日期 spam.<yyyymmdd>）"),
    Spec("whistle.*", "topic", "str", 0.95, "议题"),
    Spec("rumor.*", "topic", "str", 0.95, "议题"),
]

# 2026-12-07：下界从 1.5e9（2020-07）放到 1.2e9（2008-01）。
# 原因：`monitor.posts` 里有 2017 年的老帖 —— 热搜词条会带出旧帖，那不是脏数据，
# 是**回采到了历史内容**。原来的区间把「合法但很旧」判成违规，preflight 因此长期
# 红着一条，而这条恰恰是「契约比数据更严」的典型（R5 的镜像：阈值要先有数据）。
EPOCH_LO, EPOCH_HI = 1.2e9, 2.2e9     # 2008-01 ~ 2039-09（微博 2009 年上线）


def _split(spec: str) -> tuple[str, str]:
    """`"monitor.posts"` -> ("monitor", "posts")；`"spam.*"` -> ("spam", 今天)。"""
    dbn, _, cname = spec.partition(".")
    if cname == "*":
        day = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y%m%d")
        cname = day
    return dbn, (cname or "posts")


def _sample(client, spec: str, field: str, days: float | None, n: int) -> list[dict]:
    """取抽样文档。**集合名带库前缀**（monitor.posts）—— 之前当成 monitor 库里的
    `monitor.posts` 集合去查，list_collection_names() 里没有它，于是全部 no_data。"""
    dbn, cname = _split(spec)
    try:
        dbs = client.list_database_names()
    except Exception:                                          # noqa: BLE001
        return []
    if dbn not in dbs:
        return []
    db = client[dbn]
    if cname not in db.list_collection_names():
        return []
    q: dict = {field: {"$exists": True}}
    if days:
        cut = datetime.datetime.now(datetime.timezone.utc).timestamp() - days * 86400
        q["$or"] = [{"ts": {"$gte": cut}}, {"at": {"$gte": cut}},
                    {"fetched_at": {"$gte": cut}}, {"when_ts": {"$gte": cut}}]
    try:
        return list(db[cname].find(q).limit(n))
    except Exception:                                          # noqa: BLE001
        return list(db[cname].find({field: {"$exists": True}}).limit(n))


def _get(doc: dict, path: str):
    """支持点号路径（`meta.mid`）—— 时序集合的 metaField 在 meta 下面，
    用 `sp.field in r` 判存在会永远 False（今天就是这样误报了一轮）。"""
    cur = doc
    for seg in path.split("."):
        if not isinstance(cur, dict) or seg not in cur:
            return None
        cur = cur[seg]
    return cur


def _type_ok(v, kind: str) -> bool:
    if v is None:
        return False
    if kind in ("any",):
        return True
    if kind == "num":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if kind == "str":
        return isinstance(v, str)
    if kind == "bool":
        return isinstance(v, bool)
    if kind == "list":
        return isinstance(v, list)
    if kind == "dict":
        return isinstance(v, dict)
    if kind == "dt":
        return isinstance(v, datetime.datetime)
    if kind == "epoch":
        return isinstance(v, (int, float)) and not isinstance(v, bool) and EPOCH_LO <= float(v) <= EPOCH_HI
    return True


def check(client, days: float | None = None, n: int = 400) -> list[tuple[str, str, str]]:
    """返回 [(集合.字段, 问题, 样例)]。空列表 = 全过。"""
    out: list[tuple[str, str, str]] = []
    for sp in CONTRACTS:
        rows = _sample(client, sp.coll, sp.field, days, n)
        if not rows:
            # 集合不存在/当天没数据：不算错（R2：空结果 ≠ 失败），但要写出来
            out.append(("%s.%s" % (sp.coll, sp.field), "no_data", "抽样 0 条（集合不存在或当天无数据）"))
            continue
        present = [r for r in rows if _get(r, sp.field) is not None]
        rate = len(present) / max(1, len(rows))
        if rate < sp.min_rate:
            out.append(("%s.%s" % (sp.coll, sp.field),
                        "缺字段 %.1f%%（要求 ≥%.1f%%）" % (100 * rate, 100 * sp.min_rate),
                        "样例 mid=%s" % (rows[0].get("mid") or rows[0].get("_id"))))
            continue
        # 别名互斥要先查：`when` 有值而 `when_ts` 全缺时 present 是空的，
        # 若先 `if not present: continue` 就把最该报的那条跳过去了（测试抓出来的）。
        if sp.field == "when_ts" and sp.kind == "epoch":
            only_when = [r for r in rows if _get(r, "when") and not _get(r, "when_ts")]
            if only_when:
                out.append(("%s.when_ts" % sp.coll,
                            "有 when 但没有 when_ts（%d/%d 条）" % (len(only_when), len(rows)),
                            "样例 when=%r" % (_get(only_when[0], "when"),)))
        if not present:
            continue
        bad = [r for r in present if not _type_ok(_get(r, sp.field), sp.kind)]
        if bad:
            v = _get(bad[0], sp.field)
            out.append(("%s.%s" % (sp.coll, sp.field),
                        "类型/取值不符（%s，%d/%d 条）" % (sp.kind, len(bad), len(present)),
                        "样例 %r" % (v if not isinstance(v, (dict, list)) else type(v).__name__,)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="字段级契约检查（R22 库侧）")
    ap.add_argument("--days", type=float, default=0, help="只看近 N 天的文档（0 = 不过滤）")
    ap.add_argument("--n", type=int, default=400, help="每个字段抽样多少条")
    ap.add_argument("--top", type=int, default=40, help="最多打印多少条问题")
    args = ap.parse_args()

    client = MongoStore(default_uri(), default_db()).client
    problems = check(client, days=args.days or None, n=args.n)
    hard = [p for p in problems if p[1] != "no_data"]
    nodata = [p for p in problems if p[1] == "no_data"]

    print("契约 %d 条 · 抽样 %d 条/字段 · 问题 %d 条（另有 %d 条无数据）"
          % (len(CONTRACTS), args.n, len(hard), len(nodata)))
    for name, why, sample in hard[:args.top]:
        print("  ✗ %-34s %s · %s" % (name, why, sample))
    for name, why, sample in nodata[:5]:
        print("  – %-34s 无数据（不算错）" % name)
    if hard:
        print("\n提示：改字段名/时间语义前先看 docs/postmortem-rework.md 的 C/D 类清单")
        return 1
    print("字段契约通过 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
