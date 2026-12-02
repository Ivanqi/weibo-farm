"""词条基线：让「小号 16% / 零赞 47%」这种数字变得可解释。

## 为什么要有它（2026-12-02 用户问「buzz 卡定位」）

卡片写了半年「未发现协同」，但读者没法判断这句话有信息量还是「我们的样本只有 20 帖」。
流行病学里这叫**没有对照组的阳性率**——PPV 完全由先验决定，单独一个比例不可解释。
审计里的对应物是「重要性水平」：先声明「多少钱以上我才发表意见」。

所以这张表要给出**同类词条的常态分布**：取近 N 天所有有量的热搜词条，逐词算
「发帖数 / 小号率 / 大V率 / 零赞率 / 同文重复率」，存中位与 p10/p90。
卡片上再把每个比例换成一个分位（「高于 82% 的词条」），负结论才有内容：
**「未发现协同」= 四个指标全落在常态区间内**，而不是「我们没看出来」。

## 口径（都写在这里，别散到调用方）

- 时间：按帖子**发布时间**（`times.pub_ts`），不是抓取时间（R6/R27）。
- 粉丝：只算「已知」的号（`followers > 0`），缺失不进分母（R7）——
  热搜帖里 54% 的 `followers` 是 0（抓取缺失），当成 0 会把小号率抬到 0.9。
- 小号：`followers < 500`；大V：`followers >= 50000`（与 `fan_bucket` 同源）。
- 同文重复率：`1 - 去重后文本数 / 帖数`（4-gram 精确去重，不聚类）。
- 只用 `n_posts >= MIN_POSTS` 的词条算分位，稀疏词单独排除（样本太小没有分布可言）。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "data" / "vet" / "baseline_words.json"

METRICS = ("n_posts", "small_share", "bigv_share", "zero_share", "dup_share")
LABEL = {
    "n_posts": "发帖量",
    "small_share": "小号率（<500 粉）",
    "bigv_share": "大V率（≥5万粉）",
    "zero_share": "零赞率",
    "dup_share": "同文重复率",
}


def load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def pct(metric: str, value) -> str:
    """给一个值，返回「高于 82% 的词条」这种说法；没基线就说没基线。"""
    b = load()
    rows = (b.get("dist") or {}).get(metric) or []
    if not rows or value is None:
        return ""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return ""
    n = len(rows)
    k = sum(1 for x in rows if x <= v)
    p = 100.0 * k / n
    if p >= 90:
        word = "高于 %d%% 的词条（偏高）" % round(p)
    elif p <= 10:
        word = "低于 %d%% 的词条（偏低）" % round(100 - p)
    else:
        word = "落在常态区间（%d%% 分位）" % round(p)
    return word


def line(metric: str, value, fmt: str = "%d%%") -> str:
    """「小号率 16% · 低于 88% 的词条」——卡片上直接用这一行。"""
    if value is None:
        return ""
    try:
        shown = fmt % (value * 100 if fmt.endswith("%%") and isinstance(value, float) else value)
    except (TypeError, ValueError):
        shown = str(value)
    p = pct(metric, value)
    return "%s %s%s" % (LABEL.get(metric, metric), shown, (" · " + p) if p else "")


def band(metric: str) -> dict:
    b = load()
    return ((b.get("bands") or {}).get(metric) or {})
