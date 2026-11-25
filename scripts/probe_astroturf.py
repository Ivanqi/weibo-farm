"""探查：高重叠的帖子，是「有组织的刷屏」还是「同一份稿子在传谣」。

用户提的问题（m03987）：
    如果一堆人在极短时间内带节奏，是不是也会被判成谣言？
    其实那是别人买水军在中伤他。

这是 `detail_sync` 的真实漏洞：它测的是**传播方式**（多号发一样的话），
不是**内容真假**。水军刷屏和谣言扩散在结构上完全一样。

要分开，得看断言的**具体程度**：
  - 水军/粉丝刷屏：口号、情绪、零指称。「这期王子璇独爆了」「人渣就该封杀」
  - 同源造谣：带金额、时间、地点、机构。「涉案金额高达1210万元，
    持股公司被执行26万余元」——指称越具体，越是在传一个可检验的说法

假设：高重叠的帖子里，指称密度（每条的指称数）能把两类分开。

跑法：
    "$PY" -u scripts/probe_astroturf.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.early import NG_STOP, EarlyDetector      # noqa: E402
from src.rumor import Post, strip_topics           # noqa: E402
from src.config import load as load_cfg            # noqa: E402
from src.early import FactBase                     # noqa: E402

N = 4


def ngrams(text: str) -> set[str]:
    t = re.sub(r"[^\u4e00-\u9fa5]", "", strip_topics(text))
    gs = {t[i:i + N] for i in range(max(0, len(t) - N + 1))}
    return {g for g in gs if not any(s in g for s in NG_STOP)}


def load_posts(slug: str) -> list[Post]:
    for base in ("rumors", "rumors_early", "rumors_history"):
        p = ROOT / "data" / base / slug / "posts.jsonl"
        if not p.exists():
            continue
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            d = json.loads(line)
            out.append(Post(
                mid=d["mid"], uid=d["uid"], name=d["name"],
                verified_type=d.get("verified_type", -1), text=d["text"],
                raw_time=d.get("raw_time", ""), ts=d["ts"], reposts=d["reposts"],
                comments=d["comments"], likes=d["likes"],
                has_video=d.get("has_video", False), source=d.get("source", ""),
                is_original=d.get("is_original", True),
                followers=str(d.get("followers", "0")), query=d.get("query", "")))
        return out
    return []


# 人工造的对照样本：典型水军/粉丝刷屏文案（零指称、纯口号）
ASTROTURF = [
    "这期后会友期王子璇独爆了",
    "王子璇真的绝了，独爆全场",
    "王子璇这期太顶了兄弟们冲",
    "某些人真的恶心，人渣就该封杀",
    "又一个塌房的，早该管了",
    "这种人还能上节目？建议封杀",
]


def main():
    cfg = load_cfg()
    det = EarlyDetector(cfg, FactBase(Path("data/facts.yaml")))

    print(f"{'案子':26s} {'高重叠帖':>6s} {'均指称':>6s} {'均字数':>6s}  判断")
    print("-" * 84)

    for slug in ("yuan_chengjie_laolai", "wang_zixuan_yuzhi",
                 "jiuzhaigou_qiandui", "kangxi_hong_chengchou",
                 "yongzheng_gai_zhao"):
        posts = load_posts(slug)
        if not posts:
            continue
        grams = [(p, ngrams(p.text)) for p in posts]
        df: dict[str, set[str]] = {}
        for p, gs in grams:
            for g in gs:
                df.setdefault(g, set()).add(p.uid)
        shared = {g for g, us in df.items() if len(us) >= 2}

        strong = []
        for p, gs in grams:
            if not gs or p.verified_type in (1, 2, 3):
                continue
            r = len(gs & shared) / len(gs)
            if r >= 0.40:
                strong.append((r, p))

        if not strong:
            print(f"{slug:26s} {'0':>6s} {'-':>6s} {'-':>6s}  无高重叠帖")
            continue

        refs = [len(det.referents(p.text)) for _, p in strong]
        lens = [len(strip_topics(p.text)) for _, p in strong]
        avg_ref = sum(refs) / len(refs)
        avg_len = sum(lens) / len(lens)
        kind = ("同源造谣（带具体指称）" if avg_ref >= 1.5
                else "有组织刷屏（口号型，真假未知）")
        print(f"{slug:26s} {len(strong):6d} {avg_ref:6.2f} {avg_len:6.0f}  {kind}")

    # 对照组：人工水军文案
    print(f"\n【对照·人工水军文案 {len(ASTROTURF)} 条】")
    for t in ASTROTURF:
        print(f"  指称 {len(det.referents(t))} · {t}")


if __name__ == "__main__":
    main()
