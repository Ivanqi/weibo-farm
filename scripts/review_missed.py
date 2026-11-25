"""队列漏报回看：`imperative` 没命中的时候，措辞长什么样。

## 为什么要这个脚本

`imperative` 的实测数字很漂亮（误报 0.02%），但它只抓一种谣言：
**带「紧急扩散」「求转发」「求证实」的传播请求型**。真实谣言里绝大多数没有这些话：

    曝某某被列为失信被执行人          ← 纯断言，一个字都不求转发

所以真正的问题不是「误报多少」，是「漏了多少、漏的那些长什么样」。
这个脚本把漏掉的那批摊开，回答三个问题：

  1. 人工标成谣言（`label=positive`）的帖子里，`imperative` 命中几条？
  2. 没命中的那些，**靠什么信号才判得出来**（还是根本没判出来）？
  3. 反过来，误报的那两条措辞和真谣言差在哪？

## 输入

`tests/golden.jsonl` —— 84 条人工标注（positive 46 / negative 36 / drop 2），
来自 8 个案子的真实微博。它是唯一一份「知道哪条是谣言」的数据。

## 输出

`data/review/missed.md` —— 分四节：
  一 命中率总表
  二 漏报的措辞画像（长度/话题/@/问号/感叹号/数字，命中组 vs 漏报组）
  三 漏报逐条：正文 + 全部信号 + 判定
  四 误报逐条

## 用法

    python -m scripts.review_missed
    python -m scripts.review_missed --show 30      # 多看几条原文
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import load
from src.early import EarlyDetector
from src.rumor import Post, strip_topics

GOLDEN = ROOT / "tests" / "golden.jsonl"
OUT = ROOT / "data" / "review" / "missed.md"

RE_AT = re.compile(r"@[\u4e00-\u9fa5A-Za-z0-9_\-]{1,20}")
RE_TOPIC = re.compile(r"#([^#\n]{2,40})#")
RE_DIGIT = re.compile(r"\d")


def shape(text: str) -> dict:
    """一条帖子的「措辞形状」—— 只看形式，不看内容。"""
    body = strip_topics(text or "")
    return {
        "len": len(body),
        "topics": len(RE_TOPIC.findall(text or "")),
        "ats": len(RE_AT.findall(text or "")),
        "quest": (text or "").count("？") + (text or "").count("?"),
        "excl": (text or "").count("！") + (text or "").count("!"),
        "digits": len(RE_DIGIT.findall(body)),
        "has_url": "http" in (text or "") or "网页链接" in (text or ""),
    }


def agg(rows: list[dict]) -> dict:
    if not rows:
        return {}
    out = {}
    for k in rows[0]:
        vs = [r[k] for r in rows]
        out[k] = {"median": statistics.median(vs), "mean": round(sum(vs) / len(vs), 2)}
    return out


def fmt_agg(a: dict) -> str:
    return " · ".join(f"{k} {v['median']:g}" for k, v in a.items())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", type=int, default=12)
    args = ap.parse_args()

    if not GOLDEN.exists():
        print(f"{GOLDEN} 不存在，先跑 scripts/make_golden.py")
        return

    cfg = load()
    det = EarlyDetector(cfg)
    rows = [json.loads(l) for l in GOLDEN.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"golden {len(rows)} 条 · 基线 {len(det.imp_base)} 词")

    rec: list[dict] = []
    for r in rows:
        t = r.get("text") or ""
        p = Post(mid=str(r.get("mid") or ""), uid=str(r.get("id") or ""),
                 name=r.get("name") or "", verified_type=-1, text=t,
                 raw_time=r.get("when") or "", ts=0.0)
        try:
            v = det.scan([p], claim="")
        except Exception as e:
            rec.append({**r, "imp": None, "stance": "error", "err": str(e)[:80],
                        "shape": shape(t)})
            continue
        imp = next((s for s in v.signals if s.key == "imperative"), None)
        rec.append({
            **r,
            "imp": bool(imp and imp.hit),
            "imp_score": imp.score if imp else 0.0,
            "stance": v.stance,
            "priority": v.priority,
            "sig_hits": [s.key for s in v.signals if s.hit],
            "sig_top": max(v.signals, key=lambda s: s.score).key if v.signals else "",
            "shape": shape(t),
        })

    pos = [r for r in rec if r.get("label") == "positive"]
    neg = [r for r in rec if r.get("label") == "negative"]
    pos_hit = [r for r in pos if r.get("imp")]
    pos_miss = [r for r in pos if not r.get("imp")]
    neg_hit = [r for r in neg if r.get("imp")]

    L: list[str] = []
    L.append("# 队列漏报回看：`imperative` 命中与漏掉的措辞\n")
    L.append(f"golden {len(rec)} 条（positive {len(pos)} / negative {len(neg)} / "
             f"drop {len(rec) - len(pos) - len(neg)}）· 号召词基线 {len(det.imp_base)} 词\n")

    # ── 一 总表
    L.append("## 一 命中率\n")
    L.append("| 组 | n | imperative 命中 | 命中率 |")
    L.append("|---|---|---|---|")
    L.append(f"| 人工标为谣言 | {len(pos)} | {len(pos_hit)} | "
             f"{len(pos_hit) / max(len(pos), 1) * 100:.1f}% |")
    L.append(f"| 人工标为正常 | {len(neg)} | {len(neg_hit)} | "
             f"{len(neg_hit) / max(len(neg), 1) * 100:.1f}% |")
    L.append("")
    L.append("**这个命中率就是它的召回上限。** 它只抓「传播请求型」谣言，"
             "纯断言型（「曝某某被列为失信被执行人」）一个字都不会响。\n")

    # ── 二 措辞画像
    L.append("## 二 漏报的措辞画像\n")
    L.append("只看形式，不看内容。三个组对比：\n")
    L.append("| 组 | n | " + " | ".join(shape("").keys()) + " |")
    L.append("|---|---|" + "---|" * 7)
    for name, group in (("命中（谣言）", pos_hit), ("漏报（谣言）", pos_miss),
                        ("误报（正常）", neg_hit), ("全部正常", neg)):
        if not group:
            continue
        a = agg([r["shape"] for r in group])
        L.append(f"| {name} | {len(group)} | "
                 + " | ".join(f"{a[k]['median']:g}" for k in a) + " |")
    L.append("")

    # ── 三 漏报逐条
    L.append(f"## 三 漏报逐条（{len(pos_miss)} 条，按 priority 降序）\n")
    for r in sorted(pos_miss, key=lambda x: -(x.get("priority") or 0))[: args.show]:
        L.append(f"### `{r['slug']}` @{r['name']}\n")
        L.append(f"- 判定 **{r['stance']}** · priority {r.get('priority')} "
                 f"· 最高分信号 `{r.get('sig_top')}`")
        L.append(f"- 命中的信号：{', '.join(r.get('sig_hits') or []) or '无'}")
        s = r["shape"]
        L.append(f"- 形状：{s['len']} 字 · 话题 {s['topics']} · @ {s['ats']} "
                 f"· 问号 {s['quest']} · 感叹 {s['excl']} · 数字 {s['digits']}"
                 f"{' · 带链接' if s['has_url'] else ''}")
        body = (r.get("text") or "").replace("\n", " ")[:220]
        L.append(f"- 正文：{body}\n")
    if len(pos_miss) > args.show:
        L.append(f"（还有 {len(pos_miss) - args.show} 条未列出）\n")

    # ── 四 误报
    L.append(f"## 四 误报（{len(neg_hit)} 条）\n")
    for r in neg_hit:
        L.append(f"### `{r['slug']}` @{r['name']}\n")
        L.append(f"- imperative score {r.get('imp_score')} · 判定 {r['stance']}")
        body = (r.get("text") or "").replace("\n", " ")[:200]
        L.append(f"- 正文：{body}\n")

    # ── 五 结论
    L.append("## 五 这组数字说明了什么\n")
    by_slug: dict[str, list[dict]] = {}
    for r in pos:
        by_slug.setdefault(r["slug"], []).append(r)
    L.append("| 案子 | 谣言帖 | imperative 命中 |")
    L.append("|---|---|---|")
    for slug, group in sorted(by_slug.items()):
        h = sum(1 for r in group if r.get("imp"))
        L.append(f"| `{slug}` | {len(group)} | {h} |")
    L.append("")
    zero = [s for s, g in by_slug.items() if not any(r.get("imp") for r in g)]
    if zero:
        L.append(f"**{len(zero)} 个案子 imperative 完全没命中**："
                 + "、".join(f"`{s}`" for s in zero))
        L.append("")
        L.append("这些是纯断言型谣言。它们只能靠事实库（`data/facts.yaml` + `piyao`）"
                 "或者现场辟谣检索拿分，`imperative` 对它们无能为力 —— "
                 "这是设计边界，不是缺陷。")
    L.append("")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(L), encoding="utf-8", newline="\n")
    print(f"\n→ {OUT}")

    print(f"\n谣言 {len(pos)} 条命中 {len(pos_hit)} · 正常 {len(neg)} 条误报 {len(neg_hit)}")
    print(f"\n漏报形状中位：{fmt_agg(agg([r['shape'] for r in pos_miss])) if pos_miss else '—'}")
    print(f"命中形状中位：{fmt_agg(agg([r['shape'] for r in pos_hit])) if pos_hit else '—'}")
    if zero:
        print(f"\n零命中案子 {len(zero)}：{'、'.join(zero)}")


if __name__ == "__main__":
    main()
