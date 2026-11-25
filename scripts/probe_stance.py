"""在真实语料上跑立场对立度。

`texts.txt` 只有 mid / ts / text，没有 uid —— 对立度只判帖不判号，够用。

用法：
    python -m scripts.probe_stance                    # 全部议题
    python -m scripts.probe_stance --topic 卫生巾免税
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import dogwhistle as D
from src import stance as S

ROOT = Path(__file__).resolve().parents[1]
TEXTS = ROOT / "data" / "spammersd" / "texts.txt"
OUT = ROOT / "data" / "stance" / "stance.json"

# 每个议题给一组「月份窗口 + 两边关键词」
# `gate` 是前置筛：必须命中它才算「在谈这个话题」。
# 没有这道门，宽泛的关键词会在 27 万条里捞出几万条无关帖 —— 第一版就是这么错的。
TOPICS: dict[str, dict] = {
    "卫生巾免税": {
        "gate": ["卫生巾", "月经", "经期", "女性卫生"],
        "months": ["2023-09", "2023-10"],
        "A": ["免税", "降税", "月经贫困", "免费提供", "减税", "取消增值税", "不该征税"],
        "B": ["市场行为", "企业定价", "财政", "不该免", "凭什么", "补贴", "税基"],
    },
    "消失的她": {
        "gate": ["消失的她", "陈思诚", "朱一龙", "性别对立", "厌女", "女拳", "拳师"],
        "months": ["2023-06", "2023-07"],
        "A": ["厌女", "物化", "男性凝视", "女性困境", "杀妻", "性别暴力", "恐婚"],
        "B": ["打拳", "女拳", "烂片", "营销", "碰瓷", "制造对立", "男导演"],
    },
    "男童进女厕": {
        "gate": ["女厕", "男童", "第三卫生间", "男孩进"],
        "months": ["2023-01", "2023-02", "2023-03", "2023-04", "2023-05"],
        "A": ["男童", "进女厕", "家长", "不该", "隐私", "边界", "教育"],
        "B": ["打拳", "女拳", "上纲上线", "苛责", "带娃不容易", "矫情", "至于吗"],
    },
    "月经羞耻": {
        "gate": ["月经", "经期", "卫生巾", "痛经"],
        "months": ["2024-03", "2024-04", "2023-03"],
        "A": ["月经羞耻", "拒绝", "正视", "卫生巾", "公开谈论", "破除"],
        "B": ["恶心", "不雅", "不用公开", "私事", "没必要", "作"],
    },
}


def month_of(ts: str) -> str:
    try:
        v = int(float(ts))
    except (TypeError, ValueError):
        return ""
    if v <= 0:
        return ""
    return time.strftime("%Y-%m", time.localtime(v))


def load(months: set[str], gate: list[str]) -> list[str]:
    """只留「月份对 + 命中 gate」的帖。

    `gate` 是必过的一道门。没有它，宽泛的立场关键词会在 27 万条里捞出几万条
    无关帖 —— 第一版就是这么错的（「卫生巾免税」的 B 边 503 条全是双十一优惠券
    和电动车反补贴）。
    """
    out = []
    with open(TEXTS, encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.split("\t", 2)
            if len(parts) < 3:
                continue
            if month_of(parts[1]) not in months:
                continue
            t = parts[2].strip()
            if t and any(g in t for g in gate):
                out.append(t)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default="")
    ap.add_argument("--out", default=str(OUT.relative_to(ROOT)))
    a = ap.parse_args(argv)

    topics = {a.topic: TOPICS[a.topic]} if a.topic else TOPICS
    results = []
    for name, spec in topics.items():
        posts = load(set(spec["months"]), spec["gate"])
        keys = {"A": spec["A"], "B": spec["B"]}
        st = S.measure(name, posts, keys)
        results.append(st)
        print(f"\n{'='*70}")
        print(f"{name} · 窗口 {','.join(spec['months'])} · 过 gate 的 {len(posts)} 条")
        print(st.headline())
        print("    " + st.detail().replace("\n", "\n    "))

    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps([{k: v for k, v in s.__dict__.items()} for s in results],
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n产物 {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
