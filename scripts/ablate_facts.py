"""消融实验：删掉事实库里的一条，看风险分掉到多少。

回答的问题是：这套早期识别到底有多少分是靠「人工维护的事实库」撑起来的？
如果删掉一条就直接掉出高危线，那它的真实能力不是「识别谣言」，
而是「在已知事实的名单上做匹配」—— 后者是验证，不是检索。
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import load
from src.early import EarlyDetector, FactBase
from src.rumor import Post


def load_posts(p: Path) -> list[Post]:
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        out.append(Post(
            mid=d["mid"], uid=d["uid"], name=d["name"],
            verified_type=d.get("verified_type", -1), text=d["text"],
            raw_time=d["raw_time"], ts=d["ts"],
            reposts=d.get("reposts", 0), comments=d.get("comments", 0),
            likes=d.get("likes", 0), has_video=d.get("has_video", False),
            source=d.get("source", ""), is_original=True,
            followers=d.get("followers", 0), query=d.get("query", ""),
        ))
    return out


def entries_of(raw):
    """facts.yaml 的顶层可能是 list，也可能是 {facts: [...]} / {entries: [...]}。"""
    if isinstance(raw, list):
        return raw, "list"
    for k in ("facts", "entries", "items"):
        if isinstance(raw.get(k), list):
            return raw[k], k
    raise SystemExit(f"认不出 facts.yaml 结构: {list(raw)[:5]}")


def run(cfg, posts, facts_obj, label):
    tmp = cfg.path("data/_ablate_facts.yaml")
    import yaml
    tmp.write_text(yaml.safe_dump(facts_obj, allow_unicode=True), encoding="utf-8")
    try:
        det = EarlyDetector(cfg, FactBase(tmp))
        v = det.scan(posts, slug="ablate", claim="")
    finally:
        tmp.unlink(missing_ok=True)
    print(f"\n{label}")
    print(f"  风险分 {v.risk:.2f} / {v.level}")
    for s in v.signals:
        if s.hit:
            print(f"    + {s.label:<12} {s.weight:<5} {s.detail[:60]}")
    return v


def main():
    cfg = load()
    import yaml
    raw = yaml.safe_load(cfg.path("data/facts.yaml").read_text(encoding="utf-8"))
    items, key = entries_of(raw)
    print(f"事实库共 {len(items)} 条，条目 id：{[f.get('id') for f in items]}")

    targets = [
        ("bezos_zhifa", "bezos_hair_2026", "贝索斯植发"),
        ("jiuzhaigou_qiandui", "jiuzhaigou_2026", "九寨沟老人打人"),
    ]
    for slug, drop, label in targets:
        posts = load_posts(cfg.path(f"data/rumors_early/{slug}/posts.jsonl"))
        print(f"\n{'='*66}\n{label}：样本 {len(posts)} 条（已落盘，不联网）")

        full = run(cfg, posts, copy.deepcopy(raw), "【A】完整事实库")

        if isinstance(raw, list):
            reduced = [f for f in raw if f.get("id") != drop]
        else:
            reduced = copy.deepcopy(raw)
            reduced[key] = [f for f in reduced[key] if f.get("id") != drop]
        cut = run(cfg, posts, reduced, f"【B】删掉 {drop}（模拟库里没有这条）")
        print(f"\n  >>> 差值 {full.risk - cut.risk:+.2f}：{full.level} -> {cut.level}")

        run(cfg, posts, type(raw)(), "【C】事实库整个清空（只剩结构信号）")


if __name__ == "__main__":
    main()
