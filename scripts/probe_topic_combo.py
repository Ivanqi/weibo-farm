"""话题组合指纹：多个账号用**同一组话题**发帖，就是同一批投放。

撞见现场（2026-11-06 晚）：
    十二街甜味少女馆  92.7万粉  21:16:24
        #谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 成都太古里…
    小霸王的冒险      23.6万粉  21:16:33
        #谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 这段10秒看完…
    热血中央球场      24.2万粉  21:20:52
        #谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 从雪场到德基…

三条正文逐字重合 0%，4-gram 重合 0%，CV 都正常（人是按排期写的）。
唯一的共性是**话题组合**。

为什么这个话题组合是硬证据：
    `#谁懂谷爱凌这松弛的高级感#` 是微博给的自然话题
    `#波司登AREAL首店开进德基了#` 是品牌方开的商业话题
    两个连用 = 品牌方下发的投放模板（自然用户不会同时挂这两个）

单条不算，**多个账号连用同一组**才算 —— 这就是「组合」的意义。
它改不掉：正文能重写，话题是任务单给的。

判据（三条同时满足才报）：
    1. 同一组话题（≥2 个）被 ≥3 个不同账号使用
    2. 其中一个话题是**商业话题**（带品牌/门店/首店/上新/联名/发布会等）
    3. 这些帖子的发布时间在 6 小时窗口内

用法：
    "$PY" -u scripts/probe_topic_combo.py                    # 扫 posts.jsonl
    "$PY" -u scripts/probe_topic_combo.py --min-acc 2        # 放宽到 2 个账号
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import re
from collections import defaultdict
from datetime import datetime

RE_TAG = re.compile(r"#([^#\n]{2,40})#")

# 商业话题标记：只留「品牌下发话题才写」的词。
# 「福利」「优惠」「系列」「亮相」「同款」「广告」「海报」这些太宽，
# 新闻稿里也常见，会把「无薪招聘学校去年工资福利超206万」误判成商业话题。
RE_COMMERCIAL = re.compile(
    r"(首店|门店|开业|上新|新品|联名|限量|预售|发售|发布会|官宣|代言|"
    r"快闪|旗舰店|专柜|直播间|抢购|试用|种草|"
    r"携手|时装周|大片)")

# 商业品牌白名单（避免把「上新」这类普通词全当商业）
BRANDS = (
    "波司登", "谷爱凌", "华为", "小米", "苹果", "OPPO", "vivo", "荣耀",
    "耐克", "阿迪", "安踏", "李宁", "优衣库", "迪奥", "香奈儿", "兰蔻",
    "雅诗兰黛", "欧莱雅", "宝洁", "伊利", "蒙牛", "元气森林", "瑞幸",
    "星巴克", "麦当劳", "肯德基", "比亚迪", "特斯拉", "理想", "蔚来",
)

PARSE = ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S")


def ts_of(s: str) -> float:
    for f in PARSE:
        try:
            return datetime.strptime((s or "").strip(), f).timestamp()
        except ValueError:
            continue
    return 0.0


def tags_of(text: str) -> tuple[str, ...]:
    """话题组合，按原顺序、去重后作为键。"""
    seen, out = set(), []
    for t in RE_TAG.findall(text or ""):
        t = t.strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return tuple(out)


def is_commercial(tags: tuple[str, ...]) -> tuple[bool, str]:
    """这组话题里有没有商业话题。"""
    for t in tags:
        if any(b in t for b in BRANDS):
            return True, t
        if RE_COMMERCIAL.search(t):
            return True, t
    return False, ""


def scan(posts: list[dict], min_acc: int = 3, window_h: float = 6.0) -> list[dict]:
    """按话题组合分组，找出多账号共用的商业组合。"""
    groups: dict[tuple[str, ...], list[dict]] = defaultdict(list)
    for p in posts:
        tg = tags_of(p.get("text", ""))
        if len(tg) < 2:
            continue
        groups[tg].append(p)

    hits = []
    for tg, rows in groups.items():
        accts = {r.get("uid") for r in rows if r.get("uid")}
        if len(accts) < min_acc:
            continue
        ok, why = is_commercial(tg)
        if not ok:
            continue
        # 至少两个机构认证（媒体/政府/企业）→ 是新闻跟报，不是商单投放
        official = {r.get("uid") for r in rows
                    if (r.get("verified_type") or -1) in (1, 2, 3)}
        if len(official) >= 2:
            continue
        times = sorted(ts_of(r.get("created_at", "")) for r in rows)
        times = [t for t in times if t > 0]
        if not times:
            continue
        span_h = (times[-1] - times[0]) / 3600.0
        if span_h > window_h:
            continue
        hits.append(dict(
            tags=list(tg), n_posts=len(rows), n_accounts=len(accts),
            span_hours=round(span_h, 2), commercial_tag=why,
            accounts=sorted({(r.get("name") or r.get("uid"), r.get("uid")) for r in rows})[:40],
            samples=[(r.get("created_at", "")[:24], r.get("name", ""),
                      (r.get("text") or "")[:60]) for r in rows[:5]],
        ))
    hits.sort(key=lambda x: (-x["n_accounts"], x["span_hours"]))
    return hits


def main() -> None:
    from src.config import load
    cfg = load()
    args = sys.argv[1:]
    min_acc = 3
    if "--min-acc" in args:
        i = args.index("--min-acc")
        min_acc = int(args[i + 1]) if len(args) > i + 1 else 3

    path = cfg.path("data/corpus/posts.jsonl")
    posts = []
    for line in path.read_text(encoding="utf-8").split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            posts.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    print(f"语料 {len(posts)} 条，阈值 ≥{min_acc} 个账号\n")

    hits = scan(posts, min_acc=min_acc)
    if not hits:
        print("没有命中")
        return

    print(f"命中 {len(hits)} 组\n{'=' * 78}")
    for h in hits[:20]:
        print(f"\n★ {h['n_accounts']} 个账号 / {h['n_posts']} 条 / "
              f"跨度 {h['span_hours']:.1f}h")
        print(f"  话题：{' + '.join('#' + t + '#' for t in h['tags'][:4])}")
        print(f"  商业话题：{h['commercial_tag']}")
        print(f"  账号：{', '.join(a for a, _ in h['accounts'][:6])}")
        for when, name, text in h["samples"][:3]:
            print(f"    {when} {name[:12]:<12} {text}")

    dest = cfg.path("data/corpus/topic_combo.json")
    dest.write_text(json.dumps(hits, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n落盘 {dest}")


if __name__ == "__main__":
    main()
