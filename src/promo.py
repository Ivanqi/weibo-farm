"""推广形态判定（用账号侧证据，不靠文本）—— 补 `intent` 判不了的那一格。

为什么需要它：2026-12-04 人标集 178 条实测，意图模型对 `promo` 的召回只有 **0.12**
（25 条真推广里 22 条被判成 assert）。原因不是模型小，而是那些帖**字面上就是陈述**：
没有券、没有链接，只有品牌名和话题标签（「#好羽绒服总要有个答案# #李雪琴夸大众行云智行真行#」）。
文本里没有「这是投的」的痕迹，痕迹在**账号侧**：

    · 同一品牌/同一组话题栈，被一批号在同一时间窗里各发一遍
    · 这批号零赞率高、粉丝低（或粉丝缺失）
    · 文案骨架相同（只是换了昵称/语气词）

所以这里判的是形态，不是语义：
    brand_share   出现品牌/商业话题的帖占比
    zero_share    零赞帖占比
    low_share     粉丝 <500 的号占比（粉丝缺失不计入分母，R7）
    dup_groups    同文案骨架的组数（cohort.batch_signal 给）
    stack_groups  同一组话题栈被 ≥3 个号使用的组数（cohort.scan 给）

门槛（MIN_POSTS=8 / BRAND=0.50 / ZERO=0.50）是按「投放型词条 vs 自然词条」的
分布差距定的，不是拍脑袋：卫生巾线（带货）brand_share 0.7~0.9、零赞 0.6~0.8；
时政线 brand_share ≈ 0、零赞 0.1~0.3。
"""

from __future__ import annotations

from src import cohort as CO
from src.nums import to_int

MIN_POSTS = 8
AD_SHARE = 0.40      # 「商业动作」帖占比门槛
BRAND_SHARE = 0.50
ZERO_SHARE = 0.50
LOW_FANS = 500

# 商业动作词（不是品牌名，是「要你去买」的动作）
BUY_WORDS = ("领券", "券后", "拍下", "下单", "到手价", "补贴价", "百亿补贴", "秒杀",
             "预售", "链接", "口令", "同款", "专柜", "旗舰店", "直播间", "限时")
# 「商业动作」：不是提了品牌，而是这个牌子**在做动作**（官宣/代言/上新/开售…）。
# 只认品牌名会把「华为6万员工涨薪」这类新闻判成投放——实测 brand 77% / ad 0%。
AD_WORDS = ("官宣", "代言", "上新", "新品", "首发", "开售", "开卖", "联名", "合作款",
            "限量", "抽奖", "福利", "优惠", "折扣", "满减", "买一送一", "抢购")


def _brand_of(text: str) -> str:
    tags = CO.tags_of(text)
    ok, tag = CO.is_commercial(tags)
    if ok:
        return tag
    for w in BUY_WORDS:
        if w in text:
            return w
    return ""


def _ad_of(text: str) -> str:
    """这条帖里有没有「商业动作」字样（比品牌名严）。"""
    for w in AD_WORDS + BUY_WORDS:
        if w in text:
            return w
    return ""


def shape(rows: list[dict]) -> dict:
    """返回形态读数与判定。不抓网络，纯本地。"""
    n = len(rows)
    if n == 0:
        # 键必须齐：下游 line()/卡上直接取 s["brand_share"]，缺键会 KeyError
        return {"n": 0, "ok": False, "why": "没有样本", "brand": "",
                "brand_share": 0.0, "ad_share": 0.0, "zero_share": 0.0, "low_share": None,
                "dup_groups": 0, "stack_groups": 0}
    ad_hits = [r for r in rows if _ad_of((r.get("text") or ""))]
    ad_share = len(ad_hits) / n
    brand_hits = [r for r in rows if _brand_of((r.get("text") or ""))]
    brand_share = len(brand_hits) / n
    # 品牌名（取出现最多的那个，用于卡上说明「推的是谁」）
    from collections import Counter
    top_brand = ""
    if brand_hits:
        top_brand = Counter(_brand_of((r.get("text") or "")) for r in brand_hits).most_common(1)[0][0]

    zero = [r for r in rows if to_int(r.get("likes"), None) == 0]
    zero_share = len(zero) / n

    known = [r for r in rows if (to_int(r.get("followers"), 0) or 0) > 0]
    low = [r for r in known if (to_int(r.get("followers"), 0) or 0) < LOW_FANS]
    low_share = (len(low) / len(known)) if known else None

    dup_groups = stack_groups = 0
    try:
        bs = CO.batch_signal(rows)
        dup_groups = int(bs.get("dup_groups") or 0)
    except Exception:                                     # noqa: BLE001
        from src import safe
        safe.skip(__file__, None)
    try:
        sc = CO.scan(rows)
        # 2026-12-04 修：`shill_signal()` 返回的是**一个组**的字典
        # （`hit/n_accounts/tags/window_at/likes/uids/names`），没有 `coalitions` 这个键，
        # 所以原来那句恒取到空、`stack_groups` 永远是 0（视图里三张卡都写 0，
        # 而「代言」实测有 24 条帖共用同一对话题标签）。现在按「这一组算 1 组」计。
        if isinstance(sc, dict):
            stack_groups = 1 if sc.get("hit") and int(sc.get("n_accounts") or 0) >= 3 else 0
        else:
            stack_groups = len(sc or [])
    except Exception:                                     # noqa: BLE001
        from src import safe
        safe.skip(__file__, None)

    # 门槛调整（2026-12-04 实测）：零赞率在热搜语料里普遍 85~97%，没有区分度
    # （「好价」89%、「巴菲特去世」93%），所以**不能**再用它当必要条件。
    # 换成「商业动作字样的比例」——品牌名 + 动作才算投放形态：
    #   代言 87%/ad 高 → 过；华为6万员工涨薪 brand 77% 但 ad 0% → 不过。
    hit = bool(n >= MIN_POSTS and ad_share >= AD_SHARE
               and (brand_share >= 0.30 or stack_groups >= 1 or dup_groups >= 2))
    if hit:
        why = "品牌话术 %.0f%% + %s" % (
            100 * brand_share,
            "零赞 %.0f%%" % (100 * zero_share) if zero_share >= ZERO_SHARE
            else "同骨架 %d 组" % dup_groups)
    elif ad_share >= AD_SHARE:
        why = "商业动作 %.0f%% 但品牌只 %.0f%% —— 像活动不像投放" % (
            100 * ad_share, 100 * brand_share)
    else:
        why = "商业动作仅 %.0f%%（品牌 %.0f%%）" % (100 * ad_share, 100 * brand_share)

    return {"n": n, "ok": hit, "why": why, "brand": top_brand, "ad_share": round(ad_share, 3),
            "brand_share": round(brand_share, 3), "zero_share": round(zero_share, 3),
            "low_share": None if low_share is None else round(low_share, 3),
            "dup_groups": dup_groups, "stack_groups": stack_groups}


def line(s: dict) -> str:
    if not s or not s.get("n"):
        return ""
    head = "推广形态（账号侧，不看字面）：**%s**" % ("疑似投放" if s["ok"] else "未构成投放")
    bits = ["商业动作 %.0f%%" % (100 * s["ad_share"]),
            "品牌 %.0f%%" % (100 * s["brand_share"]),
            "零赞 %.0f%%" % (100 * s["zero_share"])]
    if s.get("low_share") is not None:
        bits.append("低粉 %.0f%%" % (100 * s["low_share"]))
    if s.get("dup_groups"):
        bits.append("同骨架 %d 组" % s["dup_groups"])
    tail = "（%s）" % s["why"] if not s["ok"] else "（推的是「%s」）" % s["brand"]
    return "> %s —— %s %s" % (head, " · ".join(bits), tail)


# ── 逐帖判（检测器用）─────────────────────────────────────────────────
# 为什么还要逐帖：议题级 shape() 只能回答「这个词条整体像不像投放」，
# 而卡上要说明「哪几条帖是投的」，也要在议题之间比较（谁的推广占比高）。
# 单帖证据弱（这是 promo 线的基本事实），所以做成**加分制**，够 3 分才算，
# 并且把每一分写成 tag，卡上能逐条复核。
PER_POST_MIN = 3


def per_post(p: dict) -> tuple[int, list[str]]:
    """单帖推广形态分（0~5）与依据。零网络。"""
    text = (p.get("text") or "")
    tags: list[str] = []
    sc = 0
    ad = _ad_of(text)
    if ad:
        sc += 2
        tags.append("动作:" + ad)
    br = _brand_of(text)
    if br:
        sc += 1
        tags.append("品牌:" + br)
    if to_int(p.get("likes"), None) == 0:
        sc += 1
        tags.append("零赞")
    body = text
    import re
    body = re.sub(r"#[^#\s]{1,24}#", "", body)
    if len(body.strip()) < 15:
        sc += 1
        tags.append("标签墙")
    return sc, tags


def ratio(rows: list[dict]) -> dict:
    """议题级推广占比（检测器写库用）。"""
    n = len(rows)
    if not n:
        return {"n": 0, "n_promo": 0, "ratio": 0.0, "kinds": {}, "samples": []}
    hit: list[tuple[int, list[str], dict]] = []
    for r in rows:
        sc, tags = per_post(r)
        if sc >= PER_POST_MIN:
            hit.append((sc, tags, r))
    kinds: dict[str, int] = {}
    for _sc, tags, _r in hit:
        for x in tags:
            k = x.split(":", 1)[0]
            kinds[k] = kinds.get(k, 0) + 1
    samples = [{"mid": str(r.get("mid") or ""), "score": sc, "tags": tags,
                "text": (r.get("text") or "")[:60]} for sc, tags, r in hit[:10]]
    return {"n": n, "n_promo": len(hit), "ratio": round(len(hit) / n, 3),
            "kinds": kinds, "samples": samples}


# ── 同栈号画像（2026-12-04）──────────────────────────────────────────
# 问题：软广判不出（文本全是陈述），但**任务号会按同一套话题标签交作业**。
# 做法：按每帖前两个话题标签分组，看组内的号数/帖数/粉丝档。
# 口径：同栈 ≠ 同谋。粉丝团按同一套标签发帖是常态，所以只报事实，
#      不下结论；判据仍是六信号+总闸。
STACK_MIN_UIDS = 3          # 少于 3 个号不成「一栈」
STACK_CAP = 3               # 卡上最多列 3 栈


def _fans_bucket(n):
    # `followers` 在库里可能是 `'8万'` 这种中文计数（第 N 次栽在这上面，
    # 见 docs/rules.md R7 与 src/nums.py），一律先过 to_int。
    try:
        from src import nums as NU
        n = NU.to_int(n, None)
    except Exception:
        n = None
    if n is None:
        return "未知"
    if n < 500:
        return "<500"
    if n < 5000:
        return "500~5k"
    if n < 50000:
        return "5k~5w"
    return ">=5w"


def _tags_of(p) -> list[str]:
    t = p.get("tags") or p.get("topics") or []
    if isinstance(t, str):
        t = [x for x in t.split() if x]
    t = [str(x) for x in t if str(x).strip()]
    if t:
        return t
    # 库里 `posts` / `hot_posts` 都**没有 tags 字段**——话题标签是嵌在正文里的
    # `#话题#`。第一版只读字段，实测 400 帖全 0 栈（2026-12-04）。
    import re
    txt = p.get("text") or ""
    return re.findall(r"#([^#\s]{1,24})#", txt)


def stacks(rows, cap: int = STACK_CAP) -> list[dict]:
    """按「前两个话题标签」给号分组，返回号数 ≥3 的栈（按号数降序）。"""
    import collections
    groups = collections.defaultdict(lambda: {"uids": set(), "posts": 0,
                                              "fans": collections.Counter(),
                                              "names": []})
    for p in rows:
        tags = _tags_of(p)
        if len(tags) < 2:
            continue
        key = " + ".join(tags[:2])
        g = groups[key]
        uid = str(p.get("uid") or "")
        if uid:
            g["uids"].add(uid)
        g["posts"] += 1
        g["fans"][_fans_bucket(p.get("fans"))] += 1
        nm = (p.get("name") or "").strip()
        if nm and nm not in g["names"]:
            g["names"].append(nm)
    out = []
    for key, g in groups.items():
        if len(g["uids"]) < STACK_MIN_UIDS:
            continue
        out.append({"stack": key, "n_uids": len(g["uids"]), "n_posts": g["posts"],
                    "fans": dict(g["fans"]), "names": g["names"][:3]})
    out.sort(key=lambda x: (-x["n_uids"], -x["n_posts"]))
    return out[:cap]


def stack_lines(st: list[dict]) -> str:
    """渲染成卡上一节（markdown）。空则返回空串 —— 不印「没有」占位。"""
    if not st:
        return ""
    L = ["### 同栈号画像（谁按同一套话题标签交作业）", "",
         "| 标签栈 | 号数 | 帖数 | 粉丝档 | 例 |", "|---|---|---|---|---|"]
    for s in st:
        fans = " · ".join("%s %d" % (k, v) for k, v in
                          sorted(s["fans"].items(), key=lambda kv: -kv[1]))
        L.append("| %s | %d | %d | %s | %s |" % (
            s["stack"].replace("|", "/")[:60], s["n_uids"], s["n_posts"],
            fans, "、".join(s["names"])[:30] or "-"))
    L += ["", "> 口径：按每帖前两个话题标签分组，只看号数 ≥3 的栈。"
              "**同栈 ≠ 同谋** —— 粉丝团、任务号按同一套标签发帖是常态；"
              "这一节只回答「有没有一拨人挂同一对标签」，"
              "判不判投放仍看六信号与总闸。"]
    return "\n".join(L)
