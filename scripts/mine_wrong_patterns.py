"""从传谣帖里挖「说法骨架」，给 `data/facts.yaml` 的 `wrong_patterns` 出候选。

## 为什么不能直接抄 claim

`wrong_patterns` 是**正则**，它的语义是「这句话在说那个错的说法」——
不是「这句话包含那个关键词」。所以候选必须是**能区分「在传」和「在辟」的片段**。

一条断言的标准形是：

    断言（claim）：行政事业单位吃掉了整个社保的40%
    在传（rumor）  ：基本属实！行政机关事业单位退休金占了社保支出四成
    在辟（debunk） ：偷换概念扯"行政事业单位吃掉了整个社保的40%"，实际只占21.8%

「在传」的帖会**把数字和因果换一种说法重复一遍**，「在辟」的帖会把原话
**加引号引用**。所以骨架要抓的是「换个说法的重复」，而不是原话本身。

## 算法

对一个 claim 下的所有 rumor 帖：

1. 剥话题、@、URL、HTML，只留汉字
2. 抽 2~6 的 n-gram
3. 统计「出现在 ≥ 占比阈值的帖里」的 n-gram（不是出现次数，是帖数）
4. 按长度降序取最长的那些 —— 长片段比短片段更具体，更不容易误报
5. 对**同一 claim 下的 debunk 帖**再算一遍，**在辟谣帖里也高频的片段剔掉**
   （那说明它只是话题词，不是「传谣说法」）

第 5 步是关键。没有它，「社保」「支出」「行政事业」这类词会全部留下，
写进 `facts.yaml` 就是灾难。

## 输出

`data/factlib/wrong_candidates.json`，每条：

    {"claim": ..., "n_rumor": 12, "n_debunk": 3,
     "skeletons": [{"gram": "基本属实", "r": 0.83, "d": 0.00, "lift": 99.0}, ...]}

`lift = r / max(d, 0.02)` —— 在传谣帖里的覆盖率 ÷ 在辟谣帖里的覆盖率。
lift 越高越像「传谣专用说法」。

用法：
    python -m scripts.mine_wrong_patterns
    python -m scripts.mine_wrong_patterns --min-rumor 2 --top 6 --show
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PAIRS = ("pairs_v3.jsonl", "pairs_auto.jsonl")

RE_TAG = re.compile(r"#[^#]{1,40}#")
RE_AT = re.compile(r"@[^\s:：,，。]{1,30}")
RE_URL = re.compile(r"https?://\S+")
RE_HTML = re.compile(r"<[^>]+>")
RE_NONCJK = re.compile(r"[^\u4e00-\u9fa5]")

# 这些片段在传谣帖里高频但不是「说法」，是口水词 / 报头
STOP = {
    "网页链接", "转发微博", "微博视频", "全文", "点击查看", "展开全文",
    "这个", "那个", "什么", "真的", "其实", "就是", "不是", "可以", "我们",
    "他们", "自己", "已经", "还是", "但是", "所以", "因为", "如果", "这样",
    "知道", "觉得", "应该", "可能", "现在", "时候", "问题", "事情", "情况",
    "表示", "认为", "指出", "报道", "消息", "记者", "来源", "编辑", "责编",
}


def is_claim_like(c: str) -> bool:
    """这条 claim 到底是不是「一个能被传的假说法」。

    实测 712 条唯一 claim 里，**一半根本不是断言**，是从辟谣帖里抽错的东西：

        真断言                                    不是断言
        ────────────────────────────────────────  ──────────────────────────────
        死者家属已退还1.9万元                      #警方通报男子冒充学生诋毁农民#
        泰山躲雨80元一小时                         #国家博物馆严正声明#
        果葡糖浆阻断钙吸收                         清朗·优化营商网络环境 整治恶意炒作
        亿万年张掖丹霞靠人工染色                    非官方"新生群"频繁出现，这份防骗指南请转给新生
        四川绵阳北川发生地震                        近日陕西文旅部门遭到自称"伪史论者

    右列的共同点：它们是**话题名 / 通报标题 / 提示语**，不是「有人在传这个说法」。
    拿它们当 `wrong_patterns` 的正则源，写出来的东西会匹配一整个话题而不是一个说法。

    所以先滤掉 —— 宁可少挖，不能挖出不能用的东西。
    """
    t = c.strip()
    if not t:
        return False
    # 整条就是一个话题标签
    if t.startswith("#") and t.endswith("#") and t.count("#") == 2:
        return False
    # 通报 / 声明 / 提示 / 指南 —— 这是「有人出来说话」，不是「有人说假话」
    if re.search(r"(通报|声明|提醒|警示|指南|请转给|必受严惩|绝不容忍|典型案例|"
                 r"被处罚|被行拘|行拘|依法采取|专项整治|清朗|整治)", t):
        return False
    # 「XXX？YYY回应」这种标题体
    if re.search(r"？.*(回应|辟谣|求证)", t):
        return False
    # 去掉话题与标点后太短
    core = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", t)
    if len(core) < 10:
        return False
    # 没有任何实体感（全是大词）—— 至少有数字或专名或地名
    if not (re.search(r"\d", core) or len(core) >= 14):
        return False
    return True


def clean(text: str) -> str:
    """剥 HTML / URL / 话题 / @，只留汉字。"""
    t = RE_HTML.sub("", text or "")
    t = RE_URL.sub("", t)
    t = RE_TAG.sub("", t)
    t = RE_AT.sub("", t)
    return RE_NONCJK.sub("", t)


def ngrams(s: str, lo: int = 2, hi: int = 6) -> set[str]:
    """一条帖能产出的所有 n-gram。

    返回 set —— 后面算的是「多少条帖包含它」，不是出现次数。
    同一帖里同一个片段说十遍也只算一次。
    """
    out: set[str] = set()
    n = len(s)
    for k in range(lo, hi + 1):
        for i in range(n - k + 1):
            g = s[i:i + k]
            if g in STOP:
                continue
            out.add(g)
    return out


def load_pairs() -> dict[str, dict]:
    """按 claim 聚合：rumor 帖正文列表 / debunk 帖正文列表。"""
    agg: dict[str, dict] = defaultdict(lambda: {"rumor": [], "debunk": []})
    for name in PAIRS:
        p = ROOT / "data" / "source_pair" / name
        if not p.exists():
            continue
        with p.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                claim = (r.get("claim") or "").strip()
                if len(claim) < 8:
                    continue
                for side in ("rumor", "debunk"):
                    for post in (r.get(side) or []):
                        t = post.get("text") or ""
                        if len(t) >= 20:
                            agg[claim][side].append(t)
    return agg


def cover(texts: list[str]) -> tuple[Counter, int]:
    """每个 n-gram 覆盖了多少条帖。"""
    c: Counter = Counter()
    for t in texts:
        for g in ngrams(clean(t)):
            c[g] += 1
    return c, len(texts)


def skeletons(claim: str, rumor: list[str], debunk: list[str],
              top: int = 6, echo: float = 0.6) -> list[dict]:
    """一个 claim 下「换了说法的重复」有哪些片段。

    ## 先剔「逐字复述」

    第一版直接对 rumor 帖算公共 n-gram，跑出来全是跨词碎片：

        几乎每一个在华的日本人都是日本的间谍特工。
          本人都是间谍 / 日本人都是间 / 一个在华的日

        彭宇最近表示，在2006年11月发生的意外中徐寿兰确实与其发生了碰撞
          发生了碰撞事 / 碰撞事后经法 / 经法院调解他

    因为这些帖是**同一段话被复制了 N 遍**（同一个号连发，或同一批号搬运），
    n-gram 完全重合。逐字复制当然是强信号，但它写不成正则 —— 写出来就是
    「把整句话存进 facts.yaml」。

    `wrong_patterns` 要的是**换了说法的重复**：
        断言：行政事业单位吃掉了整个社保的40%
        在传：行政机关事业单位退休金占了社保支出四成     ← 换说法，有用

    所以先把「与 claim 本身 4-gram 重叠 >= echo 的帖」剔掉，剩下来的才是变体。
    """
    cg = ngrams(clean(claim), 4, 4)
    variants = [t for t in rumor
                if not (cg and len(cg & ngrams(clean(t), 4, 4)) / max(len(cg), 1) >= echo)]

    rc, rn = cover(variants)
    if not rn:
        return []
    dc, dn = cover(debunk) if debunk else (Counter(), 0)

    # 只留「在谣传帖里覆盖 >= 60%」的片段
    cands = [(g, n) for g, n in rc.items() if n >= max(2, rn * 0.6)]
    if not cands:
        return []

    rows: list[dict] = []
    for g, n in cands:
        r = n / rn
        d = (dc.get(g, 0) / dn) if dn else 0.0
        rows.append({"gram": g, "r": round(r, 3), "d": round(d, 3),
                     "lift": round(r / max(d, 0.02), 2)})

    # 长片段优先，同长度比 lift
    rows.sort(key=lambda x: (-len(x["gram"]), -x["lift"]))
    # 去掉被更长片段包含的（「社保支出」已含「社保支出四成」就不留短的）
    kept: list[dict] = []
    for row in rows:
        if any(row["gram"] in k["gram"] for k in kept):
            continue
        kept.append(row)
        if len(kept) >= top:
            break
    return kept


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-rumor", type=int, default=2,
                    help="该 claim 至少有几条传谣帖才挖（1 条挖不出骨架）")
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--show", action="store_true", help="打印前 15 个 claim")
    ap.add_argument("--out", default="data/factlib/wrong_candidates.json")
    args = ap.parse_args()

    agg = load_pairs()
    rows: list[dict] = []
    skipped_not_claim = 0
    for claim, d in agg.items():
        n_r = len(d["rumor"])
        if n_r < args.min_rumor:
            continue
        if not is_claim_like(claim):
            skipped_not_claim += 1
            continue
        sk = skeletons(claim, d["rumor"], d["debunk"], args.top)
        if not sk:
            continue
        rows.append({"claim": claim, "n_rumor": n_r,
                     "n_debunk": len(d["debunk"]), "skeletons": sk})

    rows.sort(key=lambda x: -x["n_rumor"])
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"n": len(rows), "rows": rows},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"claim {len(agg)} 个 · 滤掉非断言 {skipped_not_claim} 个 · "
          f"有骨架的 {len(rows)} 个 → {out}")

    if args.show:
        for r in rows[:15]:
            print(f"\n── 传 {r['n_rumor']:>3} / 辟 {r['n_debunk']:>3}  {r['claim'][:40]}")
            for s in r["skeletons"]:
                print(f"     {s['gram']:<14} r={s['r']:.2f} d={s['d']:.2f} lift={s['lift']:.1f}")


if __name__ == "__main__":
    main()
