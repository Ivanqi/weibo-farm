"""能不能从 400 条里筛出干净的二元标注样本？

上一支脚本算出：400 条帖子 + 91 条反证，但**没有逐条标签**。案级标签不够用——
「袁成杰案是谣言」不等于「这案子里每条帖子都在传谣」，里面混着陈述事实的、
辟谣的、聊别的的。

所以真正的问题是：用现有的 `subject_wrong` / `exempt_patterns` 正则去筛，
能筛出多少条**敢当标签用**的样本？

三个桶：
  positive  命中 wrong_patterns 且不含 exempt  → 在传谣
  negative  含有明确否定词                      → 在辟谣/反驳
  drop      其余（陈述事实、无关、聊别的）      → 丢
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml

from src.rumor import strip_topics

FACTS = ROOT / "data" / "facts.yaml"

# 明确的否定，用来打负标签
RE_NEG = re.compile(
    r"(辟谣|不实|系谣言|纯属虚构|无稽之谈|并非真实|不是真的|假的|"
    r"造谣|杜撰|捏造|查无此事|官方否认|已经澄清|误传|反转)")


def main() -> int:
    raw = yaml.safe_load(FACTS.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else (raw.get("facts") or raw.get("entries") or [])
    print(f"事实库 {len(items)} 条\n")

    # 全局 pattern 池。不按 slug 分案 —— facts.yaml 里的 key 是中文 subject
    # （「袁成杰」），而落盘目录名是 slug（`yuan_chengjie_laolai`），两者对不上。
    # 而且断言特征本来就该全局比对：任何一条帖子里出现「袁成杰被列为…」都算在传谣，
    # 不管它是从哪个案子的采集里来的。
    wrong_res: list[tuple[re.Pattern, str]] = []
    exempt_res: list[re.Pattern] = []
    for f in items:
        fid = f.get("id") or f.get("subject") or "?"
        for rx in (f.get("wrong_patterns") or []):
            try:
                wrong_res.append((re.compile(rx), fid))
            except re.error:
                pass
        for rx in (f.get("exempt_patterns") or []):
            try:
                exempt_res.append(re.compile(rx))
            except re.error:
                pass
    print(f"断言正则 {len(wrong_res)} 条，豁免正则 {len(exempt_res)} 条\n")

    base = ROOT / "data"
    buckets = {"positive": [], "negative": [], "drop": []}

    for d in sorted((base / "rumors").glob("*")) + sorted((base / "rumors_history").glob("*")):
        p = d / "posts.jsonl"
        if not p.exists():
            continue
        slug = d.name

        posts = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        for x in posts:
            body = strip_topics(x.get("text") or "")
            hit_ids = [fid for rx, fid in wrong_res if rx.search(body)]
            if hit_ids and not any(r.search(body) for r in exempt_res):
                buckets["positive"].append((slug, x["name"], f"{body[:62]}  [←{hit_ids[0]}]"))
            elif RE_NEG.search(body):
                buckets["negative"].append((slug, x["name"], body[:70]))
            else:
                buckets["drop"].append((slug, x["name"], body[:70]))

    # counters 全是负例
    for d in sorted((base / "rumors").glob("*")) + sorted((base / "rumors_history").glob("*")):
        c = d / "counters.jsonl"
        if not c.exists():
            continue
        for line in c.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            x = json.loads(line)
            buckets["negative"].append((d.name, x.get("name", "?"),
                                        (x.get("text") or "")[:70]))

    print(f"{'桶':10s} {'条数':>5s}")
    for k, v in buckets.items():
        print(f"{k:10s} {len(v):5d}")
    print()

    for k in ("positive", "negative"):
        print(f"—— {k} 样本（前 6 条）——")
        for slug, name, txt in buckets[k][:6]:
            print(f"  [{slug[:18]:18s}] @{name[:12]:12s} {txt}")
        print()

    npos, nneg = len(buckets["positive"]), len(buckets["negative"])
    print(f"可用二元样本 {npos + nneg} 条（正 {npos} / 负 {nneg}）")
    if npos and nneg:
        print(f"正负比 1 : {nneg / npos:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
