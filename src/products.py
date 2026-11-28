"""商品维度：把券帖从「话题」重排成「同一款商品」。

为什么要换维度：券帖的话题标签分布极散（一个词搜回来 40 个话题），
按话题聚合永远「样本不足」；而投放的单元其实是**商品**——同一款商品的
券在同一分钟内被一批号群发，这才是矩阵的形态。

所以这里的做法是：先从券帖正文里抽商品词，再按商品词把帖重新分组，
最后看每组「是不是同一批号、是不是同一分钟、是不是同一段模板」。
"""

from __future__ import annotations

import collections
import re
import time

# 商品词：中文品牌/商品名。抽法只有两种 —— 引号里的词组、后缀词前面的词。
RE_QUOTED = re.compile(r"[【「\[](?P<a>[^】」\]\n]{2,18})[】」\]]")
RE_SUFFIX = re.compile(
    r"(?P<b>[\u4e00-\u9fa5A-Za-z0-9]{2,4})"
    r"(?:卫生巾|纸巾|湿巾|洗发水|护发素|沐浴露|洗面奶|面膜|面霜|精华|奶粉|奶瓶|"
    r"耳机|手机|平板|键盘|显示器|充电器|充电宝|数据线|"
    r"零食|咖啡|奶茶|蛋糕|火锅|炸鸡|汉堡|牛奶|酸奶|可乐|"
    r"套装|件套|组合|礼盒|双肩包|背包|行李箱|拖鞋|袜子|内裤|"
    r"羽绒服|卫衣|T恤|外套|鞋|裤|裙|包)"
)
RE_LATIN = re.compile(r"\b(?P<c>[A-Z][A-Za-z]{2,12}(?:\s?[A-Z][A-Za-z]{2,12})?)\b")
RE_TAG = re.compile(r"<[^>]+>")

# 抽出来的东西有一半是噪声（「这个」「昨天」「还能」），必须挡掉。
STOP = {
    "这个", "那个", "今天", "昨天", "明天", "现在", "刚才", "大家", "我们", "你们",
    "他们", "自己", "真的", "可以", "已经", "还有", "然后", "就是", "不是", "什么",
    "怎么", "为什么", "因为", "所以", "如果", "但是", "而且", "或者", "以及", "这样",
    "那样", "一下", "一直", "开始", "最后", "第一", "第二", "全部", "所有", "每个",
    "京东", "淘宝", "天猫", "拼多多", "抖音", "微博", "直播", "直播间", "链接",
    "优惠", "活动", "价格", "红包", "会员", "新人", "限时", "限量", "秒杀", "库存",
    "品牌", "官方", "旗舰店", "店铺", "商品", "东西", "好物", "福利", "记得", "直接",
}


def _clean(text: str) -> str:
    return RE_TAG.sub("", text or "")


def extract(text: str, limit: int = 6) -> list[str]:
    """从一条券帖里抽商品词（按出现位置先后，去重后截断）。"""
    s = _clean(text)
    out, seen = [], set()

    def _add(t: str) -> None:
        t = (t or "").strip(" 　·-—_!！?？,，。.")
        t = re.sub(r"^\d+|[\d%.]+$", "", t)      # 「牛约堡3」→「牛约堡」
        if len(t) < 2 or len(t) > 16 or t in seen or t in STOP:
            return
        if t.isdigit():
            return
        seen.add(t)
        out.append(t)

    for m in RE_QUOTED.finditer(s):
        _add(m.group("a"))
    for m in RE_SUFFIX.finditer(s):
        _add(m.group("b"))
    for m in RE_LATIN.finditer(s):
        _add(m.group("c"))
    return out[:limit]


def _ts(post: dict) -> float:
    for k in ("when_ts", "t", "ts"):
        v = post.get(k)
        if isinstance(v, (int, float)) and v > 1e9:
            return float(v)
    w = post.get("when")
    if isinstance(w, str) and w:
        try:
            return time.mktime(time.strptime(w, "%a %b %d %H:%M:%S %z %Y"))
        except Exception:                                    # noqa: BLE001
            return 0.0
    return 0.0


def group(posts: list, min_posts: int = 2) -> list[dict]:
    """按商品词重新分组。

    返回每组：`{product, n, n_uids, t0, t1, burst, burst_ts, uids, posts}`，
    `burst` = **同一分钟**内不同账号数的最大值（券帖的投放形态是掐点群发，
    不用 10 分钟窗口 —— 实测 10 分钟窗口下几乎每条券帖都「齐发」）。
    """
    box = collections.defaultdict(list)
    for p in posts:
        for t in extract(p.get("text") or ""):
            box[t].append(p)
    out = []
    for prod, rows in box.items():
        uids = {str(r.get("uid") or "") for r in rows if r.get("uid")}
        if len(rows) < min_posts or len(uids) < 2:
            continue
        per_min = collections.defaultdict(set)
        for r in rows:
            t = _ts(r)
            if t:
                per_min[int(t // 60)].add(str(r.get("uid") or ""))
        burst = max((len(v) for v in per_min.values()), default=0)
        burst_ts = max(per_min, key=lambda k: len(per_min[k])) if per_min else 0
        ts = sorted(x for x in (_ts(r) for r in rows) if x)
        out.append({
            "product": prod, "n": len(rows), "n_uids": len(uids),
            "t0": ts[0] if ts else 0.0, "t1": ts[-1] if ts else 0.0,
            "burst": burst, "burst_ts": burst_ts * 60 if burst_ts else 0.0,
            "uids": sorted(uids), "posts": rows,
        })
    out.sort(key=lambda d: (-d["burst"], -d["n_uids"], -d["n"]))
    return out


def verdict_of(g: dict, skel_share: float = 0.0, media_share: float = 0.0) -> str:
    """三档：商品矩阵 / 分销（多号多商品）/ 单号（一个号自己发）。"""
    if g["n_uids"] <= 1:
        return "单号"
    if media_share >= 0.6:
        return "媒体分发"
    if g["burst"] >= 3 and (skel_share >= 0.5 or g["n_uids"] >= 4):
        return "商品矩阵"
    return "分销"
