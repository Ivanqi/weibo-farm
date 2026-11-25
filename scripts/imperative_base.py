"""算「号召 / 紧急 / 断言」类措辞在 502 万条真人微博里的基线频率。

**为什么需要这一步。** `early.py` 现有的判据全是「有罪推定」：事实库 79 条、
4-gram 同源、协同刷屏。它们都缺一个东西 —— **正常人长什么样**。

`normal/` 那 1019 个号、502 万条微博正好只能给这个（它一个谣言都没有）。
拿到基线之后，「紧急扩散」这种词的处理方式就变了：

    不知道基线时：这词看着像谣言 → 算个弱信号 → 天天误报
    知道基线后：真人 58 万条里出现 6 次 → 频率 1e-5 → 出现一次就是 1000 倍异常

实测抽样 120 个号（586,461 条）时已经看到这个分化：
    「一定」1.30%     ← 高频日常词，没用
    「紧急扩散」0.001% ← 稀有到可以当判据

用法：
    python -m scripts.imperative_base              # 全量（多进程，约 10 分钟）
    python -m scripts.imperative_base --limit 120  # 抽样
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA = Path(r"D:\代码\talk\normal")
OUT = ROOT / "data" / "imperative" / "baseline.json"

# ── 词表 ────────────────────────────────────────────────────────
# 分五组，不是为了分类好看，是因为这五组在谣言里的作用不同：
#   扩散   —— 传播请求。谣言要人帮它传，正经内容不需要（媒体自己会投流）
#   求证   —— 不确定标记。真新闻有信源，假新闻靠「谁知道」把判断推给读者
#   紧急   —— 时间压力。压掉核实的那几秒
#   断言   —— 绝对化。真新闻写「初步判断」，假新闻写「一定是」
#   含糊源 —— 消息来源不可查。真新闻写「据新华社」，假新闻写「朋友说」
WORDS: dict[str, tuple[str, ...]] = {
    "扩散": (
        "紧急扩散", "求扩散", "帮忙转发", "转发周知", "转起来", "扩散一下",
        "让更多人看到", "求转发", "转需", "扩散", "速转", "帮转", "转发扩散",
        "奔走相告", "互相转告", "转告",
    ),
    "求证": (
        "求证实", "求证", "是真的吗", "有没有人知道", "谁知道", "在线等",
        "求解答", "有人知道吗", "真假", "是不是真的",
    ),
    "紧急": (
        "紧急", "速看", "急寻", "快看", "马上", "立刻", "赶紧", "抓紧",
        "第一时间", "今晚", "现在", "赶快",
    ),
    "断言": (
        "一定", "绝对", "百分百", "百分之百", "肯定", "必然", "无疑",
        "毫无疑问", "铁定", "确定是", "必须是",
    ),
    "含糊源": (
        "据说", "听说", "网传", "内部消息", "朋友说", "亲戚说", "同事说",
        "有人说", "传言", "小道消息", "可靠消息", "知情人士",
    ),
    "警示": (
        "注意", "警惕", "小心", "当心", "提醒", "别信", "不要信", "千万别",
        "务必", "千万", "切记",
    ),
    "情绪": (
        "救命", "太可怕", "震惊", "不敢信", "心疼", "愤怒", "气死",
        "看不下去", "太离谱", "恐怖",
    ),
}

ALL_WORDS = tuple({w for ws in WORDS.values() for w in ws})


def scan_zip(zp: str) -> tuple[int, dict[str, int]]:
    """一个号 → (帖数, {词: 命中帖数})。帖子级计数，一条帖同一个词只算一次。"""
    n = 0
    hit: collections.Counter = collections.Counter()
    try:
        with zipfile.ZipFile(zp) as z:
            for nm in z.namelist():
                if not (nm.startswith("events/") and nm.endswith(".json")):
                    continue
                try:
                    o = json.loads(z.read(nm))
                except Exception:
                    continue
                t = o.get("text_raw") or ""
                if not t:
                    continue
                n += 1
                for w in ALL_WORDS:
                    if w in t:
                        hit[w] += 1
    except Exception:
        pass
    return n, dict(hit)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()

    zs = sorted(DATA.glob("*.zip"))
    if args.limit and args.limit < len(zs):
        random.seed(args.seed)
        zs = random.sample(zs, args.limit)
    print(f"待扫 {len(zs)} 个号", flush=True)

    total = 0
    agg: collections.Counter = collections.Counter()
    per_user: list[tuple[str, int, int]] = []      # (uid, 帖数, 至少一个号召词的帖数)

    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for i, (zp, (n, hit)) in enumerate(
                zip(zs, ex.map(scan_zip, [str(p) for p in zs], chunksize=4)), 1):
            total += n
            agg.update(hit)
            anyw = 0
            if n:
                # 至少含一个「扩散/求证/紧急」类词的帖数（警示/情绪太日常，不算）
                keys = set(WORDS["扩散"]) | set(WORDS["求证"]) | set(WORDS["紧急"])
                anyw = sum(1 for k in keys if k in hit)   # 粗估：按词种数
            per_user.append((Path(zp).stem, n, anyw))
            if i % 100 == 0:
                print(f"  {i}/{len(zs)}  帖 {total:,}", flush=True)

    rows = []
    for group, ws in WORDS.items():
        for w in ws:
            c = agg.get(w, 0)
            rows.append({"word": w, "group": group, "n": c,
                         "rate": (c / total) if total else 0.0})
    rows.sort(key=lambda r: -r["n"])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "n_posts": total, "n_users": len(zs), "rows": rows,
        "source": "D:/代码/talk/normal", "seed": args.seed,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n总帖 {total:,} · 号 {len(zs)}")
    print(f"\n{'词':<10}{'组':<8}{'帖数':>10}{'占比':>10}")
    for r in rows:
        if r["n"]:
            print(f"{r['word']:<10}{r['group']:<8}{r['n']:>10,}{r['rate']*100:>9.3f}%")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
