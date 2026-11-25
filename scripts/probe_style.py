"""样式转移检测：同一个账号的写作风格有没有突变。

## 来源

乐思舆情那篇博客提到的三种 LLM 方法里，第三种是：

> 样式转移检测：利用 LLM 的文本编码能力，对同一账号的多条评论进行风格分析。
> 正常用户的风格会自然演变，但水军账号的风格往往突然改变（可能是换人管理）。

前两种（直接风险评分、图论+LLM）我们都有了或做不了，这一种确实没做：
`text_uniformity` 比的是**重复**（同一句话刷屏），量不出**换人**。

博客说要 LLM，但这件事纯统计能做——风格不需要语义理解，只需要字符分布。

## 特征（全部不依赖模型）

每条正文取 6 个标量 + 1 个字符分布：
    len       长度
    sent      平均句长（按 。！？；… 切）
    sent_sd   句长标准差
    punct     标点密度（，。！？…～、；：）
    excl      感叹号占标点比例
    quest     问号占标点比例
    emoji     表情/符号密度（非汉字非字母数字非标点的字符占比）
    latin     拉丁字母占比
    digit     数字占比
    top2      最高频 2-gram 的占比（用词集中度）

一个账号的风格向量 = 它所有正文这 10 个特征的均值 + 标准差。
「突变」= 把 30 条按时间切两半，两半的向量**余弦距离**大。

## 判据

**先量分布再定阈值**。真人账号前后半的风格也会变（换了话题、心情不同、从手机换电脑），
所以这里只输出分布。等有了正例（已知换过人的号）再定切点——
和 `src/spread.py`、`scripts/bench_birthrate.py` 面对的是同一个困境。

## 用法

    python -u scripts/probe_style.py               # 446 个号的分布
    python -u scripts/probe_style.py --top 30      # 只看漂移最大的 30 个
    python -u scripts/probe_style.py --uid UID      # 单号逐窗打印
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
import math
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from src.config import load  # noqa: E402

RE_SENT = re.compile(r"[。！？；…!?;]+")
RE_PUNCT = re.compile(r"[，。！？…～、；：,.!?;:~]")
RE_HAN = re.compile(r"[\u4e00-\u9fa5]")
RE_LATIN = re.compile(r"[A-Za-z]")
RE_DIGIT = re.compile(r"\d")
RE_TOPIC = re.compile(r"#[^#]{1,60}#")
RE_URL = re.compile(r"https?://\S+")

FEATS = ("len", "sent", "sent_sd", "punct", "excl", "quest",
         "emoji", "latin", "digit", "top2")


def clean(t: str) -> str:
    t = RE_TOPIC.sub("", t or "")
    t = RE_URL.sub("", t)
    return t.strip()


def feats_of(text: str) -> dict:
    t = clean(text)
    n = len(t) or 1
    sents = [s for s in RE_SENT.split(t) if s.strip()]
    lens = [len(s) for s in sents] or [n]
    mean = sum(lens) / len(lens)
    sd = math.sqrt(sum((x - mean) ** 2 for x in lens) / len(lens)) if len(lens) > 1 else 0.0

    punct = len(RE_PUNCT.findall(t))
    excl = t.count("！") + t.count("!")
    quest = t.count("？") + t.count("?")
    han = len(RE_HAN.findall(t))
    latin = len(RE_LATIN.findall(t))
    digit = len(RE_DIGIT.findall(t))
    other = max(n - han - latin - digit - punct, 0)

    # 用词集中度：最高频 2-gram 占全部 2-gram 的比例
    grams = [t[i:i + 2] for i in range(len(t) - 1)]
    top2 = (Counter(grams).most_common(1)[0][1] / len(grams)) if grams else 0.0

    return {"len": n, "sent": mean, "sent_sd": sd,
            "punct": punct / n,
            "excl": (excl / punct) if punct else 0.0,
            "quest": (quest / punct) if punct else 0.0,
            "emoji": other / n, "latin": latin / n, "digit": digit / n,
            "top2": top2}


def vector(texts: list[str]) -> dict:
    """一组正文的均值+离散度。"""
    fss = [feats_of(t) for t in texts if (t or "").strip()]
    if not fss:
        return {}
    out = {}
    for k in FEATS:
        xs = [f[k] for f in fss]
        m = sum(xs) / len(xs)
        sd = math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs)) if len(xs) > 1 else 0.0
        out[k] = (m, sd)
    return out


SCALE = {"len": 200.0, "sent": 20.0, "sent_sd": 10.0, "punct": 0.1,
         "excl": 0.3, "quest": 0.3, "emoji": 0.1, "latin": 0.1,
         "digit": 0.1, "top2": 0.1}


def calibrated_dist(a: dict, b: dict, mu: dict, sd: dict) -> float:
    """z-score 后的欧氏距离。

    不能直接用余弦：某一维从 0.000 变到 0.127（latin 从无到有）在余弦里几乎不动，
    因为其他维度贡献了向量长度。逐维按全体分布标准化再算欧氏距离，
    「一维从无到有」才会成为一个大数。
    """
    ks = [k for k in FEATS if k in a and k in b]
    s = 0.0
    for k in ks:
        z = (a[k][0] - b[k][0]) / (sd.get(k) or SCALE.get(k, 1.0))
        s += z * z
    return math.sqrt(s / max(len(ks), 1))


def _ts(v) -> float:
    """把时间戳统一成 epoch 秒。

    `data/corpus/accounts.jsonl` 的 `times` 是微博原始格式
    （`Fri Nov 06 14:25:28 +0800 2026`），既不是 float 也不是 ISO 串。
    直接按字符串排序更糟：`Fri` < `Mon`，按星期几排。
    """
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return 0.0
    try:
        return float(s)
    except ValueError:
        pass
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).timestamp()
        except ValueError:
            continue
    return 0.0


def split_halves(texts: list[str], times: list[float]) -> tuple[list[str], list[str]]:
    idx = sorted(range(len(texts)), key=lambda i: _ts(times[i]) if i < len(times) else 0.0)
    order = [texts[i] for i in idx]
    h = len(order) // 2
    return order[:h], order[h:]


def halves(texts: list[str], times: list[float]) -> tuple[dict, dict, int, int, float]:
    a, b = split_halves(texts, times)
    va, vb = vector(a), vector(b)
    span = 0.0
    ts = []
    for t in times:
        v = _ts(t)
        if v:
            ts.append(v)
    if len(ts) >= 2:
        span = (max(ts) - min(ts)) / 86400.0
    return va, vb, len(a), len(b), span


def drift(va: dict, vb: dict, mu: dict, sd: dict) -> dict:
    if not va or not vb:
        return {}
    d = calibrated_dist(va, vb, mu, sd)
    # 逐维看哪一维变最多
    dims = sorted(((abs(va[k][0] - vb[k][0]) / (sd.get(k) or SCALE.get(k, 1.0)), k,
                    va[k][0], vb[k][0]) for k in FEATS if k in va and k in vb),
                  reverse=True)
    return {"dist": d,
            "top_dim": dims[0][1] if dims else "",
            "a": dims[0][2] if dims else 0.0,
            "b": dims[0][3] if dims else 0.0,
            "dims": [(k, x, y) for _, k, x, y in dims[:3]]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--uid", default="")
    ap.add_argument("--min-n", type=int, default=10, help="至少几条正文才算")
    ap.add_argument("--min-span", type=float, default=30.0,
                    help="前后半的最小时间跨度（天）。一周内换人不现实，默认 30")
    a = ap.parse_args()

    cfg = load()
    f = cfg.path("data/corpus/accounts.jsonl")
    if not f.exists():
        print(f"没有 {f}，先跑 scripts/corpus.py profiles")
        return 1

    stage = []
    for line in f.read_text(encoding="utf-8", errors="replace").split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        texts = [t for t in (r.get("texts") or []) if (t or "").strip()]
        times = r.get("times") or []
        if len(texts) < a.min_n:
            continue
        uid = str(r.get("uid"))
        if a.uid and uid != a.uid:
            continue
        va, vb, na, nb, span = halves(texts, times)
        if not va or not vb or span < a.min_span:
            continue
        stage.append({"uid": uid, "n": len(texts), "span": span,
                      "na": na, "nb": nb, "va": va, "vb": vb})

    if not stage:
        print(f"没有可用账号（≥{a.min_n} 条正文且时间跨度 ≥{a.min_span:g} 天）")
        return 1

    # 每一维的全体均值与标准差：把「这一维变了多少」换算成可比的分贝。
    # 不做这一步的话，长度（几十~几百）会把比例（0~1）完全压住。
    mu, sd = {}, {}
    for k in FEATS:
        vals = ([x["va"][k][0] for x in stage if k in x["va"]]
                + [x["vb"][k][0] for x in stage if k in x["vb"]])
        if not vals:
            continue
        m = sum(vals) / len(vals)
        mu[k] = m
        sd[k] = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or SCALE.get(k, 1.0)

    rows = []
    for x in stage:
        d = drift(x["va"], x["vb"], mu, sd)
        if not d:
            continue
        d.update({"uid": x["uid"], "n": x["n"], "span": x["span"]})
        rows.append(d)

    if a.uid:
        r = rows[0]
        print(f"uid {r['uid']}  {r['n']} 条 / {r['span']:.0f} 天 · z 距 {r['dist']:.3f}")
        print(f"  变化最大的维度：{r['top_dim']} {r['a']:.3f} → {r['b']:.3f}")
        for k, xx, yy in r["dims"]:
            print(f"    {k:<8}{xx:>10.4f} → {yy:>10.4f}")
        return 0

    ds = sorted(x["dist"] for x in rows)
    n = len(ds)

    def q(p):
        return ds[min(int(n * p), n - 1)]

    spans = sorted(x["span"] for x in rows)
    print(f"=== 样式漂移（{n} 个账号，每号 ≥{a.min_n} 条且跨度 ≥{a.min_span:g} 天）===\n")
    print(f"  时间跨度  中位 {spans[n // 2]:.0f} 天 · 最大 {spans[-1]:.0f} 天")
    print(f"  距离是 z-score 后的欧氏距离（逐维按全体分布标准化，不是余弦）\n")
    print(f"  P10 {q(.10):.3f} · P25 {q(.25):.3f} · 中位 {q(.50):.3f} · "
          f"P75 {q(.75):.3f} · P90 {q(.90):.3f} · P99 {q(.99):.3f} · 最大 {ds[-1]:.3f}")
    for cut in (0.8, 1.0, 1.2, 1.5):
        c = sum(1 for d in ds if d > cut)
        print(f"  >{cut:.1f}  {c:>4} 个（{c / n:.1%}）")

    print(f"\n=== 漂移最大的 {a.top} 个 ===")
    for r in sorted(rows, key=lambda x: -x["dist"])[:a.top]:
        print(f"  {r['dist']:.3f}  uid {r['uid']:<12}{r['n']:>3} 条 / {r['span']:>4.0f} 天  "
              f"主变 {r['top_dim']} {r['a']:.3f}→{r['b']:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
