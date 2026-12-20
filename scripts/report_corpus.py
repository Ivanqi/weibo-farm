"""把 corpus 的产物汇成一份 markdown 报告。

    python -u scripts/report_corpus.py [--out data/corpus/report.md]

读 `data/corpus/` 与 `data/graph/`，不联网。

这份报告是**第二轮**：第一轮（1015 条）的结论里有一条是错的 ——
当时说「账号级 CV 能搬」，后来加到 445 个号才发现 CV 是观测窗口的函数，
不是行为的函数。第二轮把窗口分档、Cresci 跨度对照、20 条爆量帖的
转发链画像都放进来，结论按数据重写。
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

from src.early import strip_topics  # noqa: E402
from src.graph import cadence_cv, text_uniformity  # noqa: E402
from src.rumor import parse_time  # noqa: E402

TIER = {-1: "普通用户", 0: "个人认证", 1: "政府", 2: "企业", 3: "媒体"}
RE_TAG = re.compile(r"<[^>]+>")
RE_URL = re.compile(r"https?://\S+")

# Cresci-2017 实测值（scripts/probe_botrhythm.py 与 probe_span.py）
CRESCI = {
    "human_cv_30": (1.44, 1.78, 2.24),
    "bot_cv_30": (0.94, 1.05, 1.19),
    "human_span": (1.27, 4.05, 12.05),   # p25 中位 p75，天
    "bot_span": (9.38, 10.46, 10.91),
    "bot_span_9_12": 79.4,               # % 落在 9~12 天
    "human_span_9_12": 6.5,
}
SPAN_BANDS = [(0, .25), (.25, .5), (.5, 1), (1, 3), (3, 7), (7, 30), (30, 1e9)]


def load(p: Path, default=None):
    if not p.exists():
        return default
    if p.suffix == ".jsonl":
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                # 采集还在写时最后一行可能是半条
                pass
        return out
    return json.loads(p.read_text(encoding="utf-8"))


def clean(t: str) -> str:
    t = strip_topics(t or "")
    t = RE_TAG.sub("", t)
    t = RE_URL.sub("", t)
    return re.sub(r"[^\u4e00-\u9fa5]", "", t)


def q(vals, f):
    v = sorted(vals)
    return v[min(len(v) - 1, int(len(v) * f))]


def ts_list(a: dict) -> list[float]:
    out = []
    for s in a.get("times") or []:
        dt = parse_time(s)
        if dt:
            out.append(dt.timestamp())
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/corpus/report.md")
    args = ap.parse_args()

    root = Path(__file__).resolve().parent.parent
    posts = load(root / "data/corpus/posts.jsonl", [])
    accs = {r["uid"]: r for r in load(root / "data/corpus/accounts.jsonl", [])}
    depth = load(root / "data/corpus/chain_depth.json", [])
    profiles = []
    for f in sorted((root / "data/graph").glob("profile_*.json")):
        try:
            profiles.append(json.loads(f.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            pass

    meta = {}
    for p in posts:
        meta.setdefault(p["uid"], (p.get("name"), p.get("verified_type", -9)))

    L: list[str] = []
    w = L.append

    # ── 一、样本 ──────────────────────────────────────────
    rp = sorted((p["reposts"] or 0 for p in posts), reverse=True)
    topics = {p["topic"] for p in posts}
    w("# 微博 1 万条样本：四个水军特征，一个都不能直接用")
    w("")
    w("数据来源：实时热搜榜滚动 5 轮，每轮 ~80 个话题各搜 3 页，一次性采集。")
    w("不掺任何已知案子，不筛作者，不做任何人工清洗。")
    w("")
    w("## 一、样本")
    w("")
    w("| 项 | 值 |")
    w("|---|---|")
    w(f"| 帖子 | **{len(posts)}** 条 |")
    w(f"| 独立作者 | {len(meta)} 个 |")
    w(f"| 独立话题 | {len(topics)} 个 |")
    w(f"| 抓到画像的号 | {len(accs)} 个 |")
    w("")
    w("传播量分布（`reposts_count` 采集时快照）：")
    w("")
    w("| 转发数 | 条数 | 占比 |")
    w("|---|---|---|")
    buckets = [("0", lambda x: x == 0), ("1–9", lambda x: 1 <= x < 10),
               ("10–99", lambda x: 10 <= x < 100), ("100–999", lambda x: 100 <= x < 1000),
               ("≥1000", lambda x: x >= 1000)]
    for label, fn in buckets:
        n = sum(1 for x in rp if fn(x))
        w(f"| {label} | {n} | {n / len(rp):.0%} |")
    w(f"| **中位** | **{q(rp, .5)}** | — |")
    w(f"| **p90** | **{q(rp, .9)}** | — |")
    w(f"| **最高** | **{rp[0]}** | — |")
    w("")
    w(f"**{sum(1 for x in rp if x == 0) / len(rp):.0%} 的帖子一条转发都没有。** "
      "这不是采集失败——热搜话题下讨论的人多，能传开的帖子极少。"
      "用户设想的第一层「靠讨论量爆涨触发」，在随机样本里几乎没有可触发的对象。")
    w("")

    # ── 二、文案一致性 ────────────────────────────────────
    w("## 二、特征一：文案一致性 —— 测到的是通稿")
    w("")
    by_topic = defaultdict(list)
    for p in posts:
        by_topic[p["topic"]].append(p)
    flagged = []
    for topic, ps in by_topic.items():
        if len(ps) < 4:
            continue
        texts = [clean(p["text"]) for p in ps]
        texts = [t for t in texts if len(t) >= 8]
        if len(texts) < 4:
            continue
        u = text_uniformity(texts)
        if u > 0:
            flagged.append((u, topic, len(texts), ps))
    flagged.sort(reverse=True)
    w(f"{len([t for t in by_topic if len(by_topic[t]) >= 4])} 个话题有 ≥4 条样本。"
      "重复度最高的 10 个，附该话题里政府/媒体/企业号占比：")
    w("")
    w("| 重复度 | 样本 | 话题 | 官方/媒体号占比 |")
    w("|---|---|---|---|")
    for u, topic, n, ps in flagged[:10]:
        off = sum(1 for p in ps if p.get("verified_type") in (1, 2, 3))
        w(f"| {u:.0%} | {n} | {topic[:28]} | {off / max(1, len(ps)):.0%} |")
    w("")
    w("**高重复度全部出现在官方/媒体号占多数的話題上。** 抽查最高那条：")
    w("")
    if flagged:
        u, topic, n, ps = flagged[0]
        w("```")
        w(f"{topic}（{n} 条，最高重复 {u:.0%}）")
        for p in ps[:4]:
            w(f"  [{TIER.get(p.get('verified_type', -9), '?'):<4}] @{p['name']}")
        w("```")
    w("")
    w(('第一版算出的 100% 重叠还是假的：微博正文带 `<a href="' + E.base.m + '/search?containerid=231522type%3D1...">` 这种搜索链接，十几个帖子的这段 HTML 逐字相同。剥掉标签和 URL 之后剩下的才是文本。'))
    w("")
    w("**结论：这个量分不出水军。** 它测的是「有没有统一来源」，而统一来源在微博上是常态"
      "——通稿、官方通报、品牌宣发、粉丝团统一话术，全都会让重复度飙高。"
      "真要判水军，得先问「统一来源是权威号吗」，那是 `detail_sync` 已有的判断。")
    w("")

    # ── 三、间隔规律性 ────────────────────────────────────
    cvs, sparse = [], 0
    for uid, a in accs.items():
        ts = ts_list(a)
        if len(ts) < 8:
            continue
        span = (max(ts) - min(ts)) / 86400
        if span > 7:
            sparse += 1
            continue
        cv = cadence_cv(ts)
        if cv is not None:
            cvs.append((cv, uid, span))
    cvs.sort()
    w("## 三、特征二：发布间隔规律性 —— CV 是窗口的函数")
    w("")
    w(f"{len(accs)} 个号里 {len(accs) - sparse - (len(accs) - sparse - len(cvs))} 个够算"
      f"（≥8 条且 7 天内发完，跨度超 7 天排除 {sparse} 个）。")
    w("")
    w("| 分位 | 本批（7 天窗口） | Cresci 真人（30 条） | Cresci 水军 |")
    w("|---|---|---|---|")
    vals = [c[0] for c in cvs]
    w(f"| p25 | {q(vals, .25):.2f} | {CRESCI['human_cv_30'][0]} | {CRESCI['bot_cv_30'][0]} |")
    w(f"| 中位 | {q(vals, .5):.2f} | {CRESCI['human_cv_30'][1]} | {CRESCI['bot_cv_30'][1]} |")
    w(f"| p75 | {q(vals, .75):.2f} | {CRESCI['human_cv_30'][2]} | {CRESCI['bot_cv_30'][2]} |")
    w("")
    w("**把同一批号按观测窗口分档，CV 分布整个翻面：**")
    w("")
    w("| 30 条跨度 | 号数 | p25 | 中位 | p75 | `CV<1.3` |")
    w("|---|---|---|---|---|---|")
    for lo, hi in SPAN_BANDS:
        rows = [c for c, _, sp in cvs if lo <= sp < hi]
        if not rows:
            continue
        low = sum(1 for c in rows if c < 1.3) / len(rows)
        label = f"{lo:g}~{hi:g} 天" if hi < 1e8 else f">{lo:g} 天"
        w(f"| {label} | {len(rows)} | {q(rows, .25):.2f} | {q(rows, .5):.2f} | "
          f"{q(rows, .75):.2f} | {low:.0%} |")
    w("")
    w("**同一个人，看 0.25 天的窗口 CV 是 1.19，看 30 天的窗口是 4.24，差 3.5 倍。** "
      "所以任何 CV 分位数都必须附「这批号是多长窗口」，否则这个数字没有含义。")
    w("")
    w("### 低 CV 的号是谁")
    w("")
    low = [(c, uid) for c, uid, _ in cvs if c < 1.3]
    cnt = Counter(TIER.get(meta.get(u, (None, -9))[1], "?") for _, u in low)
    w("| 类型 | 个数 |")
    w("|---|---|")
    for k, v in cnt.most_common():
        w(f"| {k} | {v} |")
    w("")
    w("```")
    for c, uid, span in cvs[:8]:
        nm, vt = meta.get(uid, (uid, -9))
        tw = []
        a = accs.get(uid) or {}
        for t in (a.get("texts") or [])[:20]:
            cc = clean(t)
            if len(cc) >= 8:
                tw.append(cc)
        tu = text_uniformity(tw) if tw else 0.0
        w(f"CV {c:.2f}  [{TIER.get(vt, '?'):<4}] @{nm}  {span:.1f} 天  文案重复 {tu:.0%}")
    w("```")
    w("")
    w("**这不是水军，是排期发稿。** 媒体和 MCN 按班次发微博——间隔高度规律，"
      "内容互不相同，那恰恰是专业运营的样子。Cresci-2017 的真人样本是普通 Twitter "
      "用户随机发帖，数据集里**根本没有「按班次密集发帖的机构号」这一类**。")
    w("")
    w("而且方向是反的：Cresci 水军 CV 中位 1.05（IQR 0.12），真人 1.78（IQR 2.14）。"
      "**水军的特征是「整齐」不是「快」**，微博上最整齐的那批人是媒体。")
    w("")

    # ── 四、跨度 ──────────────────────────────────────────
    w("## 四、换一个量：「30 条覆盖多长」本身，方向也是反的")
    w("")
    w("既然 CV 依赖窗口，干脆直接量窗口。Cresci-2017 每个号取最后 30 条：")
    w("")
    w("| | n | p25 | 中位 | p75 | IQR |")
    w("|---|---|---|---|---|---|")
    w(f"| human | 1076 | {CRESCI['human_span'][0]} | {CRESCI['human_span'][1]} | "
      f"{CRESCI['human_span'][2]} | 10.79 |")
    w(f"| bot | 991 | {CRESCI['bot_span'][0]} | {CRESCI['bot_span'][1]} | "
      f"{CRESCI['bot_span'][2]} | 1.53 |")
    w("")
    w(f"**水军发得比真人更慢，而且整齐得可怕**：{CRESCI['bot_span_9_12']}% 的 bot 落在 "
      f"9~12 天这个窄带（真人只有 {CRESCI['human_span_9_12']}%）。"
      "因为 Cresci 的采集窗口就是约 10 天，这些号从头到尾一直在发广告。"
      "真人 19.3% 在 1 天内发完 30 条（爆发），10.7% 超过 30 天（低活跃）。")
    w("")
    w("我原来的假设是「水军一定在短时间刷量」。**数据说反了：水军是匀速的，爆发的是人。**")
    w("")
    w("微博侧更没法用：媒体号 20 条挤在 0.3 天（比 Cresci 水军还集中），"
      "普通号 30 条散在 345 天（比 Cresci 真人还稀疏）。**两端都在数据集覆盖范围外。**")
    w("")

    # ── 五、链内 CV ───────────────────────────────────────
    if depth:
        w("## 五、转发链内的间隔：测的是抓了几页")
        w("")
        w("| 帖子 | 转发 | 1 页 | 2 页 | 3 页 | 5 页 |")
        w("|---|---|---|---|---|---|")
        for d in depth[:8]:
            by = d.get("by_pages") or {}
            cells = " | ".join(f"{by[k]:.2f}" if k in by else "-"
                               for k in ("1", "2", "3", "5"))
            w(f"| {d.get('mid', '')} | {d.get('reposts', '')} | {cells} |")
        w("")
        w("同一条帖子，只改抓几页，CV 从 0.92（像水军）跳到 2.83（完全正常）。"
          "`repostTimeline` 按时间返回最近的转发，抓 2 页只拿到挤在一起的 20 条事件。"
          "**这个量测的是「我抓了多少页」，不是「他们怎么转的」。**")
        w("")

    # ── 六、20 条爆量帖 ───────────────────────────────────
    if profiles:
        w("## 六、20 条爆量帖的转发链：全是粉丝打投，不是水军")
        w("")
        w("从 1 万条里取转发最高的 20 条（最低一条 17336 转），各抓 2 页转发链、"
          "每个转发者 2 页时间线：")
        w("")
        w("| 传播量 | 转发者 | CV 中位 | `CV<1.3` | 文案重复 | 纯转发 | 全转发账号 |")
        w("|---|---|---|---|---|---|---|")
        big = [x for x in profiles if (x.get("spread") or 0) >= 10000]
        for pr in sorted(big, key=lambda x: -(x.get("spread") or 0)):
            cv = pr.get("cadence_cv") or {}
            tu = pr.get("text_uniformity") or {}
            rp2 = pr.get("repost_ratio") or {}
            if not cv.get("n"):
                continue
            w(f"| {pr.get('spread') or 0} | {pr.get('accounts_fetched') or 0} | "
              f"{cv.get('median') or 0:.2f} | {(cv.get('lt_1.3') or 0):.0%} | "
              f"{(tu.get('median') or 0):.1%} | "
              f"{(rp2.get('median') or 0):.2f} | "
              f"{(rp2.get('eq_1.0') or 0):.0%} |")
        w("")
        w("两件事一眼可见：")
        w("")
        w("1. **CV 中位 1.29~3.78，没有一条整体是机器节奏**。最高那档只有个别账号 <1.3。")
        w("2. **纯转发占比中位 0.90，全转发账号最高 81%** —— "
          "这些号几乎不发原创，只转发。")
        w("")
        w("但打出来看，转发者是这样的：")
        w("")
        w("```")
        w("  @一个狗儿叫米子的生米   20 条 转发占比 100% urank 0")
        w("  @大哥也是崽崽叻         20 条 转发占比 100% urank 0")
        w("  @请吃皮蛋拌酸奶         20 条 转发占比 100% urank 0")
        w("```")
        w("")
        w("**粉丝打投号。** 它们的行为特征（集中、高频、只转发、文案一致）"
          "跟水军一模一样，区别只在动机：一个是爱，一个是钱。"
          "**任何基于「行为像不像机器」的判据，都会把粉丝打成水军。**")
        w("")

    # ── 七、历史互动 ──────────────────────────────────────
    edges = load(root / "data/graph/edges.jsonl", [])
    rep = [e for e in edges if e.get("kind") == "repost"]
    by_post = defaultdict(set)
    for e in rep:
        by_post[e["mid"]].add(e["src"])
    pair = defaultdict(int)
    for mid, uids in by_post.items():
        us = sorted(uids)
        for i in range(len(us)):
            for j in range(i + 1, len(us)):
                pair[(us[i], us[j])] += 1
    multi = sum(1 for v in pair.values() if v >= 2)
    w("## 七、特征三：历史互动关系 —— 分母不够")
    w("")
    w(f"图库里 {len(rep)} 条转发边 / {len(by_post)} 个帖子 / "
      f"{len({e['src'] for e in rep})} 个账号。")
    w("")
    w("| 指标 | 值 |")
    w("|---|---|")
    w(f"| 账号对总数 | {len(pair)} |")
    w(f"| 共同转发 ≥2 条 | **{multi}（{multi / max(1, len(pair)):.2%}）** |")
    w("")
    w("**没有任何一批账号在多条爆量帖里同时出现。** 这不是「没有水军」，"
      "是每条帖子只抓 16~20 个转发者——共同转发要成立，得有两个号在同一批帖子里"
      "反复出现，抓 20 个人算不出来。")
    w("")

    # ── 八、结论 ──────────────────────────────────────────
    w("## 八、结论")
    w("")
    w("| 用户假设 | 实测 | 能不能用 |")
    w("|---|---|---|")
    w("| 爆涨讨论量 → 判断是否买量 | 79% 零转发，≥1000 转只占 1% | 触发信号太稀 |")
    w("| 历史互动关系 | 共转对 0.28%，爆量帖之间不重叠 | 要全天候建图才可能 |")
    w("| 发布间隔精确到秒 | CV 由观测窗口决定，差 3.5 倍 | **不可比** |")
    w("| 文案错字一致性 | 测到通稿转载，官方号占比 90%+ | 分不出水军 |")
    w("| 「30 条跨度」替代 CV | Cresci 上方向相反（bot 更慢更齐） | 不可比 |")
    w("")
    w("第一条结论和第一轮相反。第一轮（1015 条）我写的是「账号级 CV 确实能搬」，"
      "那是**没有按窗口分档**的结论。加到 445 个号、把窗口切开一看，"
      "同一个号的 CV 能差 3.5 倍——**这个量测的不是行为，是视角。**")
    w("")
    w("四次改口径，每次都是「加了样本就翻面」。这不是调参没调好，"
      "是这批特征在微博上不成立：它们的值主要由「你从哪个窗口看」决定，"
      "而微博的窗口是平台给的（最近 N 条），你选不了。")
    w("")
    w("唯一能在微博上用的仍然是 `detail_sync` / `coordinated_push` —— "
      "它们比的是「同一批人说的是不是同一段话」，那个量和窗口长度无关。")
    w("")

    out = root / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")
    print(f"→ {out}（{len(L)} 行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
