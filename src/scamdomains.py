"""三个「水军活跃领域」的判据侧重 —— 电商带货 / 影视控评 / 游戏营销。

为什么单开一个文件而不是塞进 `src/buckets.py`：

`buckets` 回答「这条帖属于哪一行」（行业词），这里回答「这一行里水军靠什么把量做上去」
（动作词 + 该看哪几个读数）。前者是**分类**，后者是**打法**。混在一起会让
`buckets` 变成一张什么都往里塞的大表，而领域轮转要的是稳定的分类边界。

三个领域各自的「可伪造指标」不一样（2026-11-28 与用户对齐的行业常识）：

- 电商带货：销量、好评数、直播间人气。可伪造的是**评价**与**库存/销量**，
  文本侧留下的痕迹最重 —— 同一套券文案换号群发（实测卫生巾词条 11-23 11:06
  五个号同发同一段京东促销）。
- 影视控评：豆瓣评分、短评数、弹幕、播放量。可伪造的是**短评分**与**热搜位**；
  文本痕迹是「一句好评换个说法铺满短评区」，比电商更依赖**账号池**（需要大量
  低权重号把分数顶上去）。
- 游戏营销：预约数、开服人气、榜单排名。可伪造的是**预约**与**渠道分成位置**；
  文本痕迹集中在开服/福利话术，且常与**媒体分发网**混在一起（媒体发通稿、
  小号发福利口令），这一点与「时政通稿」同形，所以必须先看号的成分再看文案。

用法：`playbook(domain)` 给卡片写「本领域该看什么」；`signals(rows, domain)`
算三个本领域专属的读数，交给卡片的 §0.5 与每日账。
"""

from __future__ import annotations

import re

# 领域 -> 该看的三件事（写进卡里，让读者知道这不是一张通用模板）
PLAYBOOK: dict[str, tuple[str, ...]] = {
    "电商带货": (
        "券文案的同骨架率（换号换不掉模板）",
        "同分钟齐发的号数（库存压力下会掐点发）",
        "帖里的链接/券码是否指向同一个商品",
    ),
    "影视控评": (
        "短评正文的同骨架率（一句好评换说法铺量）",
        "参与号的粉丝档（控评分需要大量低权重号）",
        "评分词与情绪词的比例（真实观众会骂，控评只夸）",
    ),
    "游戏营销": (
        "开服/福利话术的同骨架率（福利口令比正文更模板化）",
        "参与号里媒体号占比（通稿分发 ≠ 投放）",
        "话题标签数（搬砖号常挂 3 个以上标签）",
    ),
}

# 本领域专属的「可伪造指标」词表 —— 只用来描述形态，不参与任何 hit 判定。
MARKERS: dict[str, tuple[str, ...]] = {
    # 「补贴/任选」太泛（「老人养老每月补5000元」被判成电商带货），只留强动作词
    "电商带货": ("领券", "拍下", "立减", "满减", "凑单", "到手价", "券后",
                 "返现", "百亿补贴", "秒杀价", "购物车", "带货"),
    "影视控评": ("豆瓣", "评分", "短评", "口碑", "弹幕", "票房", "播放量", "收视",
                 "控评", "刷分"),
    "游戏营销": ("开服", "公测", "内测", "预约", "礼包", "首充", "充值", "抽卡",
                 "限定池", "回归福利", "联动"),
}

# 领域 -> 一个「真实参与者会写、控评/水军不会写」的反证词。
# 作用是给卡片一条自我反驳的线：真要投放，这些词几乎不会出现在模板里。
COUNTER: dict[str, tuple[str, ...]] = {
    "电商带货": ("退货", "客服不理", "翻车", "假货", "涨价", "差评"),
    "影视控评": ("难看", "烂尾", "尴尬", "出戏", "诈骗", "劝退"),
    "游戏营销": ("氪金", "逼氪", "挂机", "bug", "肝", "跑路"),
}

RE_DIGIT = re.compile(r"\d")


def domain_of(text: str, min_hits: int = 2) -> str:
    """按 MARKERS 命中数判领域；命中不足 `min_hits` 返回空串（不强行归类）。

    为什么要 `min_hits=2`：一条通稿里偶尔出现「口碑」「福利」这种泛词太正常，
    命中 1 个就归类，实测把「牧民偶遇雪豹」判成了电商带货（2026-11-28）。
    宁可漏判，也不要让三个水军域变成「什么都能装的口袋」。
    """
    t = text or ""
    best, best_n = "", 0
    for d, ws in MARKERS.items():
        n = sum(t.count(w) for w in ws)
        if n > best_n:
            best, best_n = d, n
    return best if best_n >= min_hits else ""


def marker_share(rows: list, domain: str) -> float:
    """这批帖里带本领域动作词的比例 —— 用来判「这批号是在说这一行的话，还是随便蹭」。"""
    ws = MARKERS.get(domain) or ()
    if not rows or not ws:
        return 0.0
    hit = sum(1 for r in rows if any(w in (r.get("text") or "") for w in ws))
    return hit / len(rows)


def counter_share(rows: list, domain: str) -> float:
    """带「反证词」的比例。控评样本里这个值接近 0；真实观众样本里通常 >0.2。"""
    ws = COUNTER.get(domain) or ()
    if not rows or not ws:
        return 0.0
    hit = sum(1 for r in rows if any(w in (r.get("text") or "") for w in ws))
    return hit / len(rows)


def price_share(rows: list) -> float:
    """帖里出现数字（价格/券额/评分）的比例。

    三个领域的模板帖都离不开数字（「任选10件56」「7.2 分」「首充6元」），
    而真实吐槽往往不带数字 —— 这不是证据，是**形态描述**。
    """
    if not rows:
        return 0.0
    return sum(1 for r in rows if RE_DIGIT.search(r.get("text") or "")) / len(rows)


def signals(rows: list, domain: str) -> dict:
    """算本领域三个读数 + 一个反证读数，给卡片和每日账直接用。"""
    return {
        "domain": domain,
        "n": len(rows),
        "marker_share": round(marker_share(rows, domain), 3),
        "counter_share": round(counter_share(rows, domain), 3),
        "price_share": round(price_share(rows), 3),
    }


def playbook(domain: str) -> tuple[str, ...]:
    return PLAYBOOK.get(domain, ())


# ── 域内报警（2026-11-29）─────────────────────────────────────────────
# 议题线那套「零赞高 = 可疑」在域内不成立：券帖零赞率 65~89%（议题线 50%），
# 券本来就是发给搜券的人看的，没人赞是常态。转发链也薄（有转 2%~35%）。
# 所以域内只能靠两个同时成立的形态 + 一个排除条件：
#   齐发（同一分钟 >=4 个号） 且 同骨架（>=4 个号同一套文案）且 簇内媒体名 <30%
# 单条成立一律不报警 —— 分别对应「线报号按活动同时发」和「互助群复读」，
# 两种都见过且都不是投放。
ALARM_MIN_POSTS = 8
ALARM_PEAK = 4
ALARM_SKEL = 4
ALARM_MEDIA = 0.30


def alarm(peak: int, skel: int, media_share: float, n_posts: int) -> tuple[bool, str]:
    """返回 (是否报警, 理由)。纯函数，可离线回放。"""
    if n_posts < ALARM_MIN_POSTS:
        return False, "样本不足（%d 帖）" % n_posts
    if peak >= ALARM_PEAK and skel >= ALARM_SKEL and media_share < ALARM_MEDIA:
        return True, ("齐发 %d 号 + 同骨架 %d 号 + 媒体占比 %.0f%% → 疑似投放"
                      % (peak, skel, media_share * 100))
    if peak >= ALARM_PEAK and skel < ALARM_SKEL:
        return False, ("齐发 %d 号但骨架只 %d 号 —— 各发各的（线报号按活动同时发，不是同一套文案）"
                       % (peak, skel))
    if skel >= ALARM_SKEL and peak < ALARM_PEAK:
        return False, ("同骨架 %d 号但齐发只 %d 号 —— 互助群/复读机，不是统一调度"
                       % (skel, peak))
    if media_share >= ALARM_MEDIA:
        return False, "媒体/机构占比 %.0f%% —— 通稿分发" % (media_share * 100)
    return False, "齐发 %d / 骨架 %d / 媒体 %.0f%% —— 两项没同时成立" % (
        peak, skel, media_share * 100)
