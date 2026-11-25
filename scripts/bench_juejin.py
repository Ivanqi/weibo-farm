"""拿掘金那篇的 568 个标注样本，验证我们的泛水军类型学。

## 为什么这个数据集特殊

它是**唯一一份带真实正例的微博数据**：274 个水军 / 294 个真人，人工标注，
每条 20 条微博正文 + 用户指标。我们自己的 10013 条语料里一个水军都没有。

所以这是唯一一次能算出「类型学的准确率」的机会。

## 要回答的问题

1. 这 274 个「水军」在 2021 年被标成水军时，是什么样子？
2. 我们的五类（`src/archetype.py`）把它们分到哪里去了？
   - 如果大部分进水军类别 → 类型学废了（分不出）
   - 如果大部分是「未归类」→ 类型学有用
3. 两组的用户指标分布差多少？（`FF` / `AW` / 认证类型 —— 通信学报那篇的六个特征）
4. 文案重复度、正文长度、话题使用率

## 已知局限

- 2021 年的数据，平台反作弊早换代了
- 「水军/营销粉」被合并成一类，标注标准不明
- uid 现在可能被删/改名
"""
from __future__ import annotations

import ast
import csv
import io
import json
import statistics as st
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import archetype as A
from src.profile import parse_count

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "botset" / "weibo_dataset.csv"
OUT = ROOT / "data" / "botset" / "juejin_report.md"


def load() -> list[dict]:
    raw = SRC.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw)))
    out = []
    for r in rows:
        try:
            weibos = ast.literal_eval(r.get("n_weibos") or "[]")
        except (ValueError, SyntaxError):
            weibos = []
        try:
            topics = ast.literal_eval(r.get("n_topics") or "[]")
        except (ValueError, SyntaxError):
            topics = []
        if not isinstance(weibos, list):
            weibos = []
        if not isinstance(topics, list):
            topics = []
        out.append({
            "uid": str(r.get("uid") or "").strip(),
            "label": int(r.get("label") or 0),
            "weibos": [str(w) for w in weibos if isinstance(w, str)],
            "topics": [str(t) for t in topics if isinstance(t, str)],
            "follow": parse_count(r.get("follow_count")),
            "followers": parse_count(r.get("followers_count")),
            "statuses": parse_count(r.get("statuses_count")),
            "interact": parse_count(r.get("interact")),
            "urank": parse_count(r.get("urank")),
            "mbrank": parse_count(r.get("mbrank")),
            "mbtype": parse_count(r.get("mbtype")),
            "verified": str(r.get("verified") or ""),
            "vtype": parse_count(r.get("verified_type")),
        })
    return out


def pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    i = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[i]


def desc(vals: list[float]) -> str:
    if not vals:
        return "—"
    return f"{pct(vals,0.25):.1f} / {pct(vals,0.5):.1f} / {pct(vals,0.75):.1f}"


def main() -> None:
    data = load()
    bots = [d for d in data if d["label"] == 1]
    humans = [d for d in data if d["label"] == 0]
    print(f"样本 {len(data)}：水军 {len(bots)} / 真人 {len(humans)}\n")

    L: list[str] = []
    L.append(f"# 568 个标注样本：泛水军类型学能在真水军上成立吗\n")
    L.append(f"样本 {len(data)} 条（水军 {len(bots)} / 真人 {len(humans)}），"
             f"来源 `weibo_baselines/weibo0.85split_testAcc98.84%/weibo_dataset.csv`。\n")

    # ── 一、用户指标 ──────────────────────────────────────────
    print("=" * 78)
    print("一、用户指标分布（水军 vs 真人）")
    print("=" * 78)
    L.append("## 一、用户指标分布\n")
    L.append("| 指标 | 水军 P25/中位/P75 | 真人 P25/中位/P75 |")
    L.append("|---|---|---|")
    print(f"{'指标':<16}{'水军':>22}{'真人':>22}")
    for k, name in [("follow", "关注数"), ("followers", "粉丝数"),
                    ("statuses", "微博数"), ("interact", "互动数"),
                    ("urank", "urank"), ("mbrank", "mbrank")]:
        a = [d[k] for d in bots]
        b = [d[k] for d in humans]
        line = f"{name:<16}{desc(a):>22}{desc(b):>22}"
        print(line)
        L.append(f"| {name} | {desc(a)} | {desc(b)} |")

    # FF 与 AW
    def ff(d):
        return d["followers"] / d["follow"] if d["follow"] > 0 else 0.0
    fa = [ff(d) for d in bots if d["follow"] > 0]
    fb = [ff(d) for d in humans if d["follow"] > 0]
    print(f"{'FF 粉丝/关注':<16}{desc(fa):>22}{desc(fb):>22}")
    L.append(f"| FF 粉丝/关注 | {desc(fa)} | {desc(fb)} |")
    print(f"{'AW 微博/天':<16}{'—（无注册时间）':>22}{'—':>22}")

    # 认证类型
    for grp, name in ((bots, "水军"), (humans, "真人")):
        c = Counter(d["vtype"] for d in grp)
        print(f"\n{name} verified_type 分布: {c.most_common(6)}")
    L.append("\n认证类型分布：")
    for grp, name in ((bots, "水军"), (humans, "真人")):
        c = Counter(d["vtype"] for d in grp)
        L.append(f"- {name}：{c.most_common(6)}")

    # ── 二、类型学分类结果 ────────────────────────────────────
    print("\n" + "=" * 78)
    print("二、五类类型学把它们分到哪里去了")
    print("=" * 78)
    L.append("\n## 二、五类类型学把它们分到哪里去了\n")

    groups = {}
    for label, name in ((1, "水军"), (0, "真人")):
        rs = [d for d in data if d["label"] == label]
        cnt_lab, cnt_unlab = 0, 0
        by_kind: Counter = Counter()
        for d in rs:
            v = A.classify(d["uid"], d["weibos"], d["vtype"], followers=d["followers"])
            if v.kinds:
                cnt_lab += 1
                for k in v.kinds:
                    by_kind[A.ARCHETYPES[k].name] += 1
            else:
                cnt_unlab += 1
        groups[name] = (rs, cnt_lab, cnt_unlab, by_kind)
        print(f"\n{name}（{len(rs)} 个）：已归类 {cnt_lab}（{cnt_lab/len(rs):.1%}）"
              f"· 未归类 {cnt_unlab}（{cnt_unlab/len(rs):.1%}）")
        for k, c in by_kind.most_common():
            print(f"    {k:<12}{c:>4}（{c/len(rs):>5.1%}）")
        L.append(f"**{name}**（{len(rs)} 个）：已归类 {cnt_lab}（{cnt_lab/len(rs):.1%}）"
                 f"· 未归类 {cnt_unlab}（{cnt_unlab/len(rs):.1%}）\n")
        for k, c in by_kind.most_common():
            L.append(f"- {k}：{c}（{c/len(rs):.1%}）")

    # 关键判据：如果「未归类」占比在两组差不多，类型学就没有区分力
    b_unlab_ratio = groups["水军"][2] / len(groups["水军"][0])
    h_unlab_ratio = groups["真人"][2] / len(groups["真人"][0])
    print(f"\n未归类占比：水军 {b_unlab_ratio:.1%} · 真人 {h_unlab_ratio:.1%}"
          f"（差 {abs(b_unlab_ratio - h_unlab_ratio):.1%}）")
    L.append(f"\n**未归类占比：水军 {b_unlab_ratio:.1%} · 真人 {h_unlab_ratio:.1%}**"
             f"（差 {abs(b_unlab_ratio-h_unlab_ratio):.1%}）\n")

    # ── 三、文案与内容特征 ────────────────────────────────────
    print("\n" + "=" * 78)
    print("三、内容特征")
    print("=" * 78)
    L.append("\n## 三、内容特征\n")
    L.append("| 指标 | 水军 P25/中位/P75 | 真人 P25/中位/P75 |")
    L.append("|---|---|---|")

    def uniformity(texts: list[str]) -> float:
        if len(texts) < 3:
            return 0.0
        c = Counter(t.strip() for t in texts if t.strip())
        if not c:
            return 0.0
        top = c.most_common(1)[0][1]
        return top / len(texts)

    for k, name, fn in [
        ("n", "微博条数", lambda d: len(d["weibos"])),
        ("len", "平均正文长度", lambda d: st.mean([len(w) for w in d["weibos"]]) if d["weibos"] else 0),
        ("uni", "最高同句占比", lambda d: uniformity(d["weibos"])),
        ("topic", "带话题比例", lambda d: sum(1 for t in d["topics"] if t.strip()) / max(1, len(d["topics"]))),
    ]:
        a = [fn(d) for d in bots]
        b = [fn(d) for d in humans]
        print(f"{name:<16}{desc(a):>22}{desc(b):>22}")
        L.append(f"| {name} | {desc(a)} | {desc(b)} |")

    # 转发微博占比
    def bare(texts: list[str]) -> float:
        if not texts:
            return 0.0
        return sum(1 for t in texts if t.strip() in ("转发微博", "转发", "")) / len(texts)
    a = [bare(d["weibos"]) for d in bots]
    b = [bare(d["weibos"]) for d in humans]
    print(f"{'纯转发占比':<16}{desc(a):>22}{desc(b):>22}")
    L.append(f"| 纯转发占比 | {desc(a)} | {desc(b)} |")

    # ── 四、举例 ──────────────────────────────────────────────
    print("\n" + "=" * 78)
    print("四、水军样本举例（label=1，前 6 个）")
    print("=" * 78)
    L.append("\n## 四、水军样本举例\n")
    for d in bots[:6]:
        v = A.classify(d["uid"], d["weibos"], d["vtype"], followers=d["followers"])
        print(f"\nuid {d['uid']} · 粉丝 {d['followers']} · 关注 {d['follow']} "
              f"· 微博 {d['statuses']} · vt {d['vtype']} · → {v.label}")
        for w in d["weibos"][:3]:
            print(f"    · {w[:70]}")
        L.append(f"\n**uid {d['uid']}** 粉丝 {d['followers']} · 关注 {d['follow']} "
                 f"· 微博 {d['statuses']} · vt {d['vtype']} · 类型学判为 `{v.label}`")
        for w in d["weibos"][:3]:
            L.append(f"- {w[:70]}")

    OUT.write_text("\n".join(L), encoding="utf-8", newline="\n")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
