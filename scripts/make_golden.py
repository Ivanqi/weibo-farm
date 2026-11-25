"""把规则扫出来的 148 条二元样本落成回归测试集。

为什么要做这件事：现在每次改 `WEIGHTS` 或事实库正则，判断变没变、变对了还是
变错了，全靠"跑四个案子看起来还行"。这不是测试，是印象。上次把
`fact_conflict` 从 0.30 提到 0.55、加 `HARD` 硬规则、又换成 `stance`，
三次改动都是这么过去的。

这个脚本产出 `tests/golden.jsonl`，每行一条：

    {"id": "...", "slug": "...", "label": "positive|negative",
     "auto": "positive", "note": "", "name": "...", "text": "..."}

`label` 是**人工判定**的正确答案，`auto` 是规则当时给的。两者不一致的地方
就是规则错的地方 —— 那几条比其余 140 多条加起来更值得看。

用法：
    "$PY" -u scripts/make_golden.py           # 生成/刷新
    "$PY" -u scripts/make_golden.py --review  # 只打印待人工确认的
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml

from src.livefact import _is_negation
from src.rumor import strip_topics

GOLDEN = ROOT / "tests" / "golden.jsonl"

CASES = [
    ("rumors", "yuan_chengjie_laolai"),
    ("rumors", "wang_zixuan_yuzhi"),
    ("rumors_history", "kangxi_hong_chengchou"),
    ("rumors_history", "qianlong_haining"),
    ("rumors_history", "yongzheng_gai_zhao"),
    ("rumors_history", "manchu_han_no_marriage"),
    ("rumors_early", "jiuzhaigou_qiandui"),
    ("rumors_early", "bezos_zhifa"),
]

# 已经有定论的人工标注，脚本每次重跑都会覆盖 `auto`，但不会动这里。
# 键是 (slug, mid)。
#
# 这三条是逐条看出来的，每一类都值得记住为什么：
#
# 1. 「不像预制」—— `_is_negation` 的词表里有「不是」「并非」，没有「不像」。
#    这种"半否定"中文里很常见（不像、算不上、谈不上、说不上），词表永远补不全。
#    所以规则打标必须留一道人工口子，不能指望它自己全对。
#
# 2. 热搜词聚合 —— 有人会把十几个话题名连着打在一句话里蹭热度。它既不是断言
#    也不是反驳，是 tag spam。判 drop 而不是 negative，因为它没有"否定"这个语义。
MANUAL: dict[tuple[str, str], tuple[str, str]] = {
    ("wang_zixuan_yuzhi", "5362028525917782"): ("negative", "「不像预制」是反驳"),
    ("yuan_chengjie_laolai", "5362055458326206"): ("drop", "热搜词聚合，无断言"),
    ("yuan_chengjie_laolai", "5362057237235961"): ("drop", "热搜词聚合，无断言"),
}


def load_facts() -> tuple[list[re.Pattern], list[re.Pattern]]:
    """抽断言正则与豁免正则。

    **跳过 `kind: history` 的条目。** 历史类断言的正则不能用来打标，原因是
    结构性的：要辟「传位十四子」这个谣，就必须把「传位十四子」写进正文。
    实测雍正案 5 条正例，5 条全是辟谣帖（「专家称雍正没篡位」「之说也就不攻自破」
    「康熙遗诏是用满、汉、蒙三种文字书写的」…），正则一条都区分不出来。

    这类条目在 `early.py` 里仍然要留着（历史谣言在当代还传，得能检出），
    只是不能拿来自动造训练标签。检测和打标是两件事。
    """
    raw = yaml.safe_load((ROOT / "data" / "facts.yaml").read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("facts", [])
    wrong: list[re.Pattern] = []
    exempt: list[re.Pattern] = []
    for f in items:
        if f.get("kind") == "history":
            continue
        for p in (f.get("wrong_patterns") or []):
            try:
                wrong.append(re.compile(p))
            except re.error:
                pass
        for p in (f.get("exempt_patterns") or []):
            try:
                exempt.append(re.compile(p))
            except re.error:
                pass
    return wrong, exempt


def load_posts(base: str, slug: str) -> list[dict]:
    p = ROOT / "data" / base / slug / "posts.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def label_of(text: str, wrong, exempt) -> tuple[str, str]:
    # 必须先剥话题标签。`#袁成杰被列为失信被执行人#` 这个标签本身就命中断言正则，
    # 挂个标签说「这是谁」的帖子会被判成在传谣 —— 这正是 rumor.py 里早修过的
    # 老问题（拿指控证明指控），在这里又踩了一遍。
    body = strip_topics(text)
    if len(body.strip()) < 8:
        return "drop", "正文过短，只剩标签"
    if any(e.search(body) for e in exempt):
        return "negative", "命中豁免词"
    # 反驳也是否定。`我觉得王子璇这段话不像预制` 命中断言词但不是传谣。
    if _is_negation(body)[0]:
        return "negative", "否定/反驳"
    for i, w in enumerate(wrong):
        if w.search(body):
            return "positive", f"命中断言 #{i}"
    return "drop", ""


def build() -> list[dict]:
    wrong, exempt = load_facts()
    rows: list[dict] = []
    for base, slug in CASES:
        for d in load_posts(base, slug):
            auto, why = label_of(d["text"], wrong, exempt)
            if auto == "drop":
                continue
            key = (slug, d["mid"])
            if key in MANUAL:
                label, note = MANUAL[key]
            else:
                label, note = auto, ""
            rows.append({
                "id": f"{slug}:{d['mid']}",
                "slug": slug,
                "mid": d["mid"],
                "label": label,
                "auto": auto,
                "note": note,
                "why": why,
                "name": d["name"],
                "when": d.get("when", ""),
                "text": d["text"],
            })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--review", action="store_true", help="只打印正例供人工确认")
    args = ap.parse_args()

    rows = build()
    if args.review:
        pos = [r for r in rows if r["label"] == "positive"]
        print(f"正例 {len(pos)} 条，逐条确认是否真的在传谣：\n")
        for i, r in enumerate(pos, 1):
            mark = "⚠️ " if r["label"] != r["auto"] else "   "
            print(f"{mark}[{i:2d}] {r['slug']}  @{r['name']}  {r.get('when','')}")
            print(f"      {r['text'][:120]}")
            print()
        return 0

    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    with GOLDEN.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    pos = sum(1 for r in rows if r["label"] == "positive")
    neg = len(rows) - pos
    diff = [r for r in rows if r["label"] != r["auto"]]
    print(f"写入 {GOLDEN}")
    print(f"  {len(rows)} 条（正 {pos} / 负 {neg}）")
    if diff:
        print(f"  人工改标 {len(diff)} 条：")
        for r in diff:
            print(f"    {r['slug']} @{r['name']}  {r['auto']} → {r['label']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
