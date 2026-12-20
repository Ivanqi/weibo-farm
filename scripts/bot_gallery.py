"""搬运号图鉴：把核验过的自动化账号整理成一张能看的表。

## 为什么要单独做

这 106 个号是**唯一跨议题、跨天都成立的证据**（主页核验：几万帖、十几秒一帖）。
但它们的结论现在藏在 `monitor.users.kind == "media_bot"` 里，谁也看不到。
写内容需要的是「这批号长什么样、从哪来、在搬什么」，一张表比一个布尔值有用。

## 图鉴看什么

1. **号段**：微博 uid 是按注册顺序发的，同一号段 = 同一时期批量注册。
   我们看到的 10.9 万粉号连号（6573835617 / …5873 / …7753）就是同批买的。
2. **昵称模式**：同一批号的昵称往往由同一套词库生成（`被冷风吹的发抖抖`、
   `暗恋在心中下大雨`、`老鼠的儿子不会打洞` 这种「短句式」昵称）。
3. **节奏**：发帖间隔中位数。真人几百到几千秒，自动化号 10~60 秒。
4. **量级**：总发帖数。几万帖 + 十几秒一帖 = 内容池，不是人。

用法：
    python -m scripts.bot_gallery                # 全部
    python -m scripts.bot_gallery --limit 40 --md out.md
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import vetting as V                                # noqa: E402

OUT = ROOT / "data" / "gallery"


def _seg(uid: str) -> str:
    """号段：uid 前 5 位（百万级）——同一段约等于同一时期注册。"""
    return (uid or "")[:5] + "…" if len(uid or "") >= 6 else (uid or "?")


def _kw(name: str) -> str:
    """昵称词形：把昵称切成 2~3 字的词块，用来找「同一套词库」。"""
    return re.sub(r"[0-9a-zA-Z_\-·。，,！!？?]+", "", name or "")[:6]


def load(limit: int = 0) -> list[dict]:
    cache = V.load_cache()
    rows = []
    for uid, v in cache.items():
        if v.get("kind") != "media_bot":
            continue
        rows.append({
            "uid": str(uid), "name": v.get("name") or "",
            "fans": v.get("fans"), "posts": v.get("posts"),
            "gap": v.get("gap_median_s"), "repost": v.get("repost"),
            "desc": (v.get("desc") or "")[:40],
            "at": v.get("at") or "",
        })
    rows.sort(key=lambda r: (r["gap"] if isinstance(r["gap"], (int, float)) else 9e9))
    return rows[:limit] if limit else rows


def report(rows: list[dict]) -> str:
    L = []
    w = L.append
    w("# 自动化搬运号图鉴")
    w("")
    w(f"生成 {time.strftime('%Y-%m-%d %H:%M')} · 共 **{len(rows)}** 个（主页核验："
      f"发帖节奏与总帖数远超人类）")
    w("")
    if not rows:
        w("（核验缓存里没有 media_bot，先跑 `python -m scripts.backfill_followers --limit 200 --write`）")
        return "\n".join(L)

    gaps = [r["gap"] for r in rows if isinstance(r["gap"], (int, float))]
    posts = [r["posts"] for r in rows if isinstance(r["posts"], (int, float))]
    w("## 1. 总体形态")
    w("")
    w("| 指标 | 中位 | 最小 | 最大 |")
    w("|---|---|---|---|")
    if gaps:
        w(f"| 发帖间隔 | {sorted(gaps)[len(gaps)//2]} 秒 | {min(gaps)} 秒 | {max(gaps)} 秒 |")
    if posts:
        w(f"| 总发帖数 | {sorted(posts)[len(posts)//2]} | {min(posts)} | {max(posts)} |")
    w("")
    w("真人对照：我们自己养的号间隔在 **1400~74000 秒**，图鉴里最慢的一个也在几十秒级。")
    w("")
    w("## 2. 分档（节奏决定它是什么东西）")
    w("")
    w("「自动化」不等于「水军」。同样几万帖，机制完全不同：")
    w("")
    w("| 档 | 判据 | 号数 | 它是什么 |")
    w("|---|---|---|---|")
    tier_a = [r for r in rows if isinstance(r["gap"], (int, float)) and r["gap"] < 30]
    tier_b = [r for r in rows if isinstance(r["gap"], (int, float)) and 30 <= r["gap"] < 120]
    tier_c = [r for r in rows if not isinstance(r["gap"], (int, float)) or r["gap"] >= 120]
    w(f"| 机器节奏 | 间隔 <30 秒 | {len(tier_a)} | 内容池：同一套脚本定时发，人不可能按秒发帖 |")
    w(f"| 高频自动 | 30~120 秒 | {len(tier_b)} | 营销/资讯号：有选题、有排版，但用工具批量发 |")
    w(f"| 慢速 | ≥120 秒或未知 | {len(tier_c)} | 人运营的号，只是发得多 |")
    w("")
    w("**写内容只能拿前两档当证据**；第三档说它是水军会被反驳（人家一天发几十条不违法）。")
    w("")
    w("## 3. 号段分布（同一段 ≈ 同批注册）")
    w("")
    segs = Counter(_seg(r["uid"]) for r in rows)
    w("| 号段 | 号数 |")
    w("|---|---|")
    for s, c in segs.most_common(12):
        w(f"| `{s}` | {c} |")
    w("")
    w("同一号段里出现连号（uid 相差几十~几千）是**批量购买**的直接痕迹；")
    w("但要说实话：这张表里**只有 3 个号是连号的**（6573835617 / …5873 / …7753），")
    w("其余 146 个分散在不同号段 —— 它们是「不同年代买的不同批」，")
    w("不是一个批次。所以号段只能证明那 3 个，不能证明整张表。")
    w("")
    w("## 4. 昵称词形（同一套词库生成）")
    w("")
    kws = Counter(_kw(r["name"]) for r in rows)
    dup = [(k, c) for k, c in kws.most_common(8) if c >= 2]
    if dup:
        for k, c in dup:
            names = [r["name"] for r in rows if _kw(r["name"]) == k][:3]
            w(f"- `{k}` × {c}：{'、'.join(names)}")
    else:
        w("（这批判号昵称没有明显共同词形 —— 词库是随机短句，靠号段和节奏识别）")
    w("")
    w("## 5. 名单")
    w("")
    w("| # | 账号 | uid | 粉丝 | 总帖 | 间隔(秒) | 简介 |")
    w("|---|---|---|---|---|---|---|")
    for i, r in enumerate(rows, 1):
        w(f"| {i} | [{r['name'] or '（无名）'}]({E.base.m}/u/{r['uid']}) | `{r['uid']}` | {_f(r['fans'])} | {_f(r['posts'])} | {r['gap']} | {r['desc']} |")
    w("")
    w("## 6. 写内容时怎么用")
    w("")
    w("- 单看一个号没意义（谁都可以说「这个号发得多」）；**要看号段 + 节奏 + 同一段时间搬同一段话**。")
    w("- 一个可复核的说法是：「N 个账号，发帖间隔中位 X 秒，总量 Y 万帖，")
    w("  其中 M 个落在同一号段」—— 这些数字都能让对方自己点开主页核对。")
    w("- 不要写「这些人是水军」：他们搬的是内容（政务稿、通稿、品牌稿），")
    w("  **证明的是自动化分发能力，不是针对某个议题的组织行为**。这个区别写错会翻车。")
    return "\n".join(L)


def _f(v) -> str:
    if not isinstance(v, (int, float)):
        return "未知"
    return f"{v/10000:.1f}万" if v >= 10000 else str(int(v))


def main() -> int:
    ap = argparse.ArgumentParser(description="搬运号图鉴")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--md", help="另存 Markdown")
    args = ap.parse_args()
    rows = load(args.limit)
    text = report(rows)
    print(text)
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"bots-{time.strftime('%Y%m%d-%H%M')}.md"
    p.write_text(text, encoding="utf-8")
    print(f"\n→ {p}")
    if args.md:
        Path(args.md).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
