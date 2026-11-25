"""标注工具：一次一条，按键判定，写回 jsonl，支持断点续跑

## 为什么要有这个

`tests/golden.jsonl` 只有 84 条，算不出召回率。485 万条全量扫描也只能测覆盖率
（1.617%），测不出「命中里有多少是对的」。

补标注不能在编辑器里手改 jsonl —— 一条帖的正文几百字、还要看它是不是复述、
有没有转发链、是不是辟谣号发的。所以单独做一个工具：**一次只显示一条要判的，
你按键，它写盘，下次接着上次的位置**。

## 四份要标的，标的不是同一件事

| 文件 | 条数 | 标什么 | 为什么 |
|---|---|---|---|
| `data/source_pair/pairs.jsonl` | 132 条断言 / 49 对 | ① 这个断言是真谣言吗 ② 传谣帖和辟谣帖是不是同一件事 | 现在是机器配的对，没验过 |
| `tests/golden.jsonl` | 84 条（要扩到 300） | 这条帖在传谣吗 | 唯一的内容层评估集，太小 |
| `data/corpus/posts.jsonl` | 10,016 条（抽 300） | 这条帖在传谣吗 | 热搜语料，没标签 |
| `data/zyj/posts.jsonl` | 1,846 条（抽 is_debunk=True 的 190） | `is_debunk` 判得对吗 | 机器判的，拿它当标签等于自证 |

**账号层不用标**：`data/botset/weibo_dataset.csv`（568 号）和 TwiBot-22（41.5 万号）
都带官方 label。26 个商单矩阵号也已有事实判据（同一小时发同一商单、同秒注册）。

## 用法

```bash
# 先看队列有多少条、进度到哪
python -m scripts.label_tool --file pairs --status

# 开始标（一次一条，回车提交）
python -m scripts.label_tool --file pairs

# 只标「还没标的」
python -m scripts.label_tool --file golden --todo

# 导出统计
python -m scripts.label_tool --file golden --stat
```

按键：
```
1  谣言 / 在传谣          2  正常 / 不是谣言
3  跳过（看不懂）          4  不确定（存疑但不算跳过）
5  这条是辟谣              s  保存并退出
```

## 标签存哪

`data/labels/<file>.jsonl`，一行一条，带 `key`（去重键）和 `ts`（标的时间）。
**不改原文件** —— 原语料是数据，标签是另一层，混在一起就没法回滚了。
"""

# 本文件既是工具也是规范。规范写在下面 README_FOR_LABELERS 里，
# `--guide` 会把它打出来。
#
# 注意：`from __future__` 不能出现在这里 —— 它必须是模块里第一个语句
# （docstring 之后）。第一版把规范字符串放在 import 之前，直接
# `SyntaxError: from __future__ imports must occur at the beginning of the file`。
# Python 3.12 本来也不需要它，直接删了。
README_FOR_LABELERS = """
=== 标注规范 ===

只回答一个问题：**这条帖在不在传播一个未经证实、可能不实的说法？**

要标「谣言」的：
  · 陈述一件具体的事（有人、有数、有时、有地），但没有任何来源
  · 「据说」「网传」「有消息称」开头，后面是完整叙事
  · 带强烈情绪要求你相信或转发（「太可怕了」「赶紧告诉家人」）
  · 复述别人的说法并当成事实（「某某说他亲眼看见……」）

要标「正常」的：
  · 明确标了来源（「据新华社」「XX 通报」）
  · 在辟谣（「这是假的」「已核实不实」「警方回应」）
  · 只是评论、感慨、玩梗，没有具体事实主张
  · 新闻转载，且原发媒体可查

标「不确定」的：
  · 有具体事实但你看不出真假（「某地房价跌了 30%」—— 可能是真的）
  · 反讽、转述他人观点、引用但态度不明
  这类不要硬猜。**猜错的标签比没有标签更坏** —— 它会让后续所有评估都偏。

标「跳过」的：
  · 正文被截断到读不通
  · 纯图/纯链接无文字
  · 广告、抽奖、投票

=== 三条铁律 ===

1. **不看转发数、不看是谁发的。** 只看正文说了什么。
   大 V 也会传谣，小号也会说实话。带粉丝数和认证信息的版本是给人看的参考，
   不是判据 —— 工具里那两行是灰色的。

2. **「后来被证明是真的」不算。** 标注的是「发这条的时候，这个说法有没有依据」，
   不是「最后真假」。一亩地报出 1200 公斤当时没人能证伪，标「正常」。

3. **同一个说法重复出现，每条单独标。** 不要因为「上一条已经标过类似的」就跳。
   标注集要能反映真实的重复度。
"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

LABEL_DIR = ROOT / "data" / "labels"

# (文件, 取 key 的字段, 取正文的字段, 取上下文的字段列表)
SOURCES = {
    "pairs": ("data/source_pair/pairs.jsonl", "id", "claim", ("src", "url")),
    "golden": ("tests/golden.jsonl", "id", "text", ("label", "note")),
    "corpus": ("data/corpus/posts.jsonl", "mid", "text",
               ("topic", "name", "verified_type", "created_at")),
    "zyj": ("data/zyj/posts.jsonl", "mid", "text",
            ("name", "created_at", "is_debunk")),
}

KEYS = {"1": "rumor", "2": "normal", "3": "skip", "4": "unsure", "5": "debunk"}


def _load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def _labels_path(name: str) -> Path:
    return LABEL_DIR / f"{name}.jsonl"


def _done(name: str) -> dict[str, str]:
    return {r["key"]: r["label"] for r in _load(_labels_path(name)) if r.get("key")}


def _append(name: str, key: str, label: str, note: str = "") -> None:
    LABEL_DIR.mkdir(parents=True, exist_ok=True)
    with _labels_path(name).open("a", encoding="utf-8") as f:
        f.write(json.dumps({"key": key, "label": label, "note": note,
                            "ts": int(time.time())}, ensure_ascii=False) + "\n")


def _queue(name: str, todo_only: bool = True) -> list[dict]:
    """待标队列。

    `todo_only=True` **是默认** —— 跳过已标的，从中断处接着标。

    第一版把它写成了「只有传 `--todo` 才跳过」，于是中途按 `s` 退出再
    进来时，队列又从第 1 条开始。结果：

        132 条断言 → 158 行标签 · 22 个 key 被标 2~3 次
        第一轮标的 3 条 normal 全被后面的 rumor 覆盖
        去重取最后一次：rumor 132 / normal 0

    这是个把「继续」当成「重来」的错误，代价是一整份标注作废。
    要重标整份，显式传 `--all`。
    """
    rel, keyf, textf, _ = SOURCES[name]
    rows = _load(ROOT / rel)
    done = _done(name) if todo_only else {}
    out = []
    for r in rows:
        k = str(r.get(keyf) or "")
        if not k:
            continue
        if todo_only and k in done:
            continue
        out.append(r)
    return out


def _check_pace(name: str, min_sec: float = 3.0) -> None:
    """标太快就报出来。

    「1 秒一条」不可能读过 —— 中位间隔 1.00 秒的那 132 条，
    标签分布是 rumor 132 / normal 0，等于没分。这个检查不阻止标注，
    只在 `--stat` 时提醒：低于 `min_sec` 的占比过半，这份标注要重来。
    """
    rows = _load(_labels_path(name))
    ts = sorted(float(r.get("ts") or 0) for r in rows if r.get("ts"))
    if len(ts) < 10:
        return
    gaps = [ts[i + 1] - ts[i] for i in range(len(ts) - 1)]
    gaps = [g for g in gaps if g < 3600]           # 排除跨天的空档
    if not gaps:
        return
    gaps.sort()
    med = gaps[len(gaps) // 2]
    fast = sum(1 for g in gaps if g < min_sec)
    if fast / len(gaps) >= 0.5:
        print(f"\n  ⚠ 相邻两条间隔中位 {med:.2f}s，{fast}/{len(gaps)} 条低于 "
              f"{min_sec:.0f}s —— 这份标注很可能是连按出来的，建议重标：")
        print(f"     python -m scripts.label_tool --file {name} --all")


def _show(name: str, r: dict, idx: int, total: int) -> None:
    _, _, textf, ctxf = SOURCES[name]
    print("\x1b[2J\x1b[H", end="")   # 清屏
    print(f"── {name}  {idx}/{total} ──")
    ctx = []
    for f in ctxf:
        v = r.get(f)
        if v not in (None, "", 0):
            ctx.append(f"{f}={v}")
    if ctx:
        print("\x1b[90m" + "  ".join(ctx) + "\x1b[0m")
    print()
    text = str(r.get(textf) or "")
    if name == "pairs":
        # 断言只有一行标题，把 rumor/debunk 条数也带出来
        print(f"  传谣帖 {len(r.get('rumor') or [])} 条 · "
              f"辟谣帖 {len(r.get('debunk') or [])} 条")
    for i in range(0, len(text), 78):
        print("  " + text[i:i+78])
    print()
    print("  [1]谣言  [2]正常  [3]跳过  [4]不确定  [5]辟谣  [s]保存退出")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="标注工具（--guide 看规范）")
    ap.add_argument("--file", choices=list(SOURCES), default="pairs")
    ap.add_argument("--all", action="store_true",
                    help="从第 1 条开始重标（默认跳过已标）")
    ap.add_argument("--status", action="store_true", help="看进度")
    ap.add_argument("--stat", action="store_true", help="看标签分布")
    ap.add_argument("--guide", action="store_true", help="打印标注规范")
    ap.add_argument("--note", default="", help="给当前这条附一句备注")
    args = ap.parse_args(argv)

    if args.guide:
        print(README_FOR_LABELERS)
        return 0

    if args.status:
        rel = SOURCES[args.file][0]
        total = len(_load(ROOT / rel))
        done = _done(args.file)
        print(f"{args.file}: {len(done)} / {total} 已标 "
              f"({len(done)/max(total,1):.1%})")
        for k, n in sorted(_dist(args.file).items()):
            print(f"  {k:8} {n}")
        return 0

    if args.stat:
        d = _dist(args.file)
        tot = sum(d.values())
        for k, n in sorted(d.items()):
            print(f"  {k:8} {n:6}  {n/max(tot,1):.1%}")
        _check_pace(args.file)
        return 0

    q = _queue(args.file, not args.all)
    if not q:
        print("队列空了。")
        return 0

    print(f"待标 {len(q)} 条。输入 s 随时保存退出。")
    for i, r in enumerate(q, 1):
        _show(args.file, r, i, len(q))
        while True:
            try:
                k = input("  > ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print("\n保存退出。")
                return 0
            if k == "s":
                print("保存退出。")
                return 0
            if k in KEYS:
                _append(args.file, str(r.get(SOURCES[args.file][1])),
                        KEYS[k], args.note)
                break
            if k:
                print("  1/2/3/4/5/s")
    print("全部标完。")
    return 0


def _dist(name: str) -> dict[str, int]:
    d: dict[str, int] = {}
    for r in _load(_labels_path(name)):
        d[r.get("label", "?")] = d.get(r.get("label", "?"), 0) + 1
    return d


if __name__ == "__main__":
    raise SystemExit(main())
