"""二创素材排序：哪条「抽象」值得对着它说点什么。

## 为什么不能按 abstract_score 排

`abstract_score` 量的是「这段文字多像整活」，那是**好笑程度**。但二创要的不是
好笑 —— 是「有话说」。一条 269 字的正经控诉可能一点都不整活，却最好吐槽；
反过来「哈哈哈哈是坏狗」是纯情绪，谁都接不上话。

实测（近 7 天 89 条可用素材）按分数排出来，前 10 条里 6 条是「纯情绪 + 无对象」，
读者能做的只有重复一遍笑。

## 四个维度（全部确定性，不调模型）

1. **roast 可吐槽度** —— 正文里有没有「可被反驳的东西」：绝对化断言、群体归因、
   双标句式、挑衅反问、带锚点的事实主张（数字/时间/机构）。
   这是「二创有话可说」的必要条件：没有可反驳点，吐槽只能变成骂。
2. **target 对象明确度** —— 有没有具体的人/机构/群体可指。指不到对象，态度落空。
3. **material 素材完整度** —— 有没有配图/视频、原文是否完整（`text_truncated`
   为真时引用会断章，二创最忌讳这个）。
4. **spread 传播度** —— 点赞量级 + 争议度（评/赞）。争议度高说明这条**正在被吵**，
   适合「接话」；争议度极低说明是一边倒的共鸣，接话没人看。

权重 `W` 是排序口径，可以改；改之前先看 `--explain` 打出来的分项。
"""
from __future__ import annotations

import math
import re

# ---------------------------------------------------------------- 权重

W = {"roast": 0.40, "target": 0.25, "material": 0.20, "spread": 0.15}

# ---------------------------------------------------------------- 可吐槽度

# 绝对化 / 极端断言：这类句子最容易被举例反驳，是二创的抓手。
ABSOLUTE = ("所有", "全都", "一律", "永远", "绝对", "必然", "从来不", "根本不会",
            "无一例外", "任何", "没人能", "谁都得", "天生", "本质就是", "就是垃圾",
            "不配", "活该", "就该", "必须", "只能")

# 群体归因：把个体行为上升到整个群体 —— 二创最常打的点。
GROUP_WORDS = ("男的", "女的", "男人", "女人", "男性", "女性", "女权", "女拳",
               "拳师", "国男", "小仙女", "婆婆", "婆家", "老公", "妻子", "丈夫",
               "全职妈妈", "宝妈", "留学生", "同性恋", "异性恋", "他们", "她们")

# 双标 / 对比句式：自己就能构成矛盾，吐槽成本最低。
CONTRAST = ("但是", "然而", "可笑的是", "问题是", "说白了", "实际上", "明明",
            "一边", "凭什么", "难道", "居然", "竟然", "反过来", "双标")

# 挑衅/反问：天然带情绪缺口，适合接话。
PROVOKE = ("？", "？", "!", "！", "呵呵", "笑死", "急了", "典", "就问", "懂吗")

# 事实主张锚点：有数字/时间/机构，就能查、能打脸。
RE_NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|万|亿|元|块|年|个月|天|小时|岁|次|人|条)")
RE_ORG = re.compile(r"(?:公司|学校|大学|学院|医院|法院|检察院|政府|部门|协会|基金会|"
                    r"媒体|电视台|报社|平台|银行|物业|街道|社区)")

# **有没有态度**：二创接的是「态度」，不是「事实」。
# 实测第一版把「刘亦菲《花木兰》播出记录（14 图）」排到第 2 名 —— 它有一堆数字
# 和机构名（roast 0.78），但通篇是资料汇总，没有一句可反驳的判断。
STANCE = ("觉得", "认为", "应该", "不该", "离谱", "可笑", "过分", "恶心", "无语",
          "合理", "不合理", "凭什么", "难道", "说白了", "其实", "问题在于",
          "我看", "说实话", "有一说一", "不是吧", "真就", "愣是", "居然")

# 推广 / 资料汇总型：有锚点、无态度，二创接不上（接了就成免费广告）。
PROMO = ("官宣", "播出", "发布会", "上新", "同款", "预售", "代言", "票房", "收视",
         "开播", "定档", "周边", "联名", "折扣", "优惠", "直播带货", "抽奖")


def roast(text: str) -> tuple[float, list[str]]:
    """可吐槽度 0~1 + 命中的理由标签。

    用饱和函数而不是线性计数：命中 8 个绝对化词的帖，并不比命中 3 个更值得吐槽
    （多半是同一句话在重复），线性会让长文天然占优。
    """
    t = text or ""
    tags: list[str] = []
    n = 0
    abs_hits = [w for w in ABSOLUTE if w in t]
    if abs_hits:
        n += min(3, len(abs_hits))
        tags.append("绝对化")
    grp = [w for w in GROUP_WORDS if w in t]
    if grp and any(w in t for w in ("都", "就该", "只会", "从来", "本质")):
        n += 3
        tags.append("群体归因")
    elif grp:
        n += 1
        tags.append("提到群体")
    if sum(1 for w in CONTRAST if w in t) >= 2:
        n += 2
        tags.append("对比/双标")
    if sum(1 for w in PROVOKE if w in t) >= 2:
        n += 1
        tags.append("带情绪")
    if RE_NUM.search(t) or RE_ORG.search(t):
        n += 2
        tags.append("有事实锚点")
    if re.search(r"(?:据说|听说|据.{0,6}报道|网传|有消息称)", t):
        n += 2
        tags.append("二手转述")

    # **态度闸门**：上面全是「像可吐槽」的形态，但只有带上判断才真的能接话。
    # 资料汇总（播出记录/新闻罗列）和推广贴同样满是数字与机构名，吐槽无从下手。
    has_stance = any(w in t for w in STANCE) or any(w in t for w in CONTRAST)
    if has_stance:
        n += 2                                  # 「有判断」本身就是可吐槽点
        tags.append("有态度")
    else:
        n = int(n * 0.4)
        tags.append("无态度")
    if any(w in t for w in PROMO) and not has_stance:
        n = int(n * 0.5)
        tags.append("推广/汇总")

    score = 1.0 - math.exp(-0.5 * n)          # n=2→0.63, 4→0.86, 6→0.95
    return round(score, 3), tags


# ---------------------------------------------------------------- 对象明确度

RE_PERSON = re.compile(r"@[\w\-\u4e00-\u9fa5]{2,20}")
RE_PLACE = re.compile(r"(?:北京|上海|广东|江苏|浙江|山东|河南|四川|湖南|湖北|河北|"
                      r"福建|安徽|陕西|辽宁|广西|云南|贵州|山西|江西|重庆|天津|"
                      r"新疆|内蒙|甘肃|海南|宁夏|青海|西藏|香港|澳门|台湾)")


def target_clear(text: str) -> tuple[float, list[str]]:
    """有没有「指得到的对象」。指不到，态度就没有落点。"""
    t = text or ""
    tags: list[str] = []
    s = 0.0
    if RE_ORG.search(t):
        s += 0.45
        tags.append("机构")
    if RE_PERSON.search(t):
        s += 0.35
        tags.append("点名")
    if RE_PLACE.search(t):
        s += 0.20
        tags.append("地点")
    if any(w in t for w in GROUP_WORDS):
        s += 0.25
        tags.append("群体")
    return round(min(1.0, s), 3), tags


# ---------------------------------------------------------------- 素材完整度

def material(post: dict) -> tuple[float, list[str]]:
    """二创时要「对着原文说话」，所以看：有没有图、原文全不全、够不够长。"""
    tags: list[str] = []
    s = 0.0
    if int(post.get("pic_num") or 0) > 0:
        s += 0.40
        tags.append("配图%d" % int(post.get("pic_num") or 0))
    if post.get("has_video"):
        s += 0.40
        tags.append("视频")
    ocr = str(post.get("ocr_text") or "")
    if len(ocr) >= 40:
        s += 0.15
        tags.append("图内有字")
    n = len(str(post.get("text") or ""))
    if n >= 40:
        s += 0.20
        tags.append("正文够长")
    elif n < 15:
        s -= 0.20
        tags.append("正文太短")
    # 断章风险：引用别人半句话去吐槽，最容易翻车
    if post.get("text_truncated"):
        s -= 0.35
        tags.append("原文被截断")
    return round(max(0.0, min(1.0, s)), 3), tags


# ---------------------------------------------------------------- 传播度

def spread(post: dict, slope: float | None = None) -> tuple[float, list[str]]:
    """量级 + 争议度。争议度 = 评论/点赞，高说明「正在被吵」，适合接话。"""
    tags: list[str] = []
    likes = int(post.get("likes") or 0)
    cmts = int(post.get("comments") or 0)
    s = min(1.0, math.log10(likes + 1) / 4.0)          # 1 万赞 ≈ 1.0
    if likes >= 1000:
        tags.append("千赞")
    elif likes >= 300:
        tags.append("三百赞")
    ratio = cmts / likes if likes else 0.0
    if ratio >= 0.25:
        s = min(1.0, s + 0.25)
        tags.append("争议大(%.2f)" % ratio)
    elif ratio >= 0.10:
        s = min(1.0, s + 0.10)
        tags.append("有讨论(%.2f)" % ratio)
    if slope is not None and slope > 0:
        tags.append("涨%.1f/时" % slope)
    return round(s, 3), tags


# ---------------------------------------------------------------- 排序

def score(post: dict, slope: float | None = None) -> dict:
    r, rt = roast(str(post.get("text") or ""))
    g, gt = target_clear(str(post.get("text") or ""))
    m, mt = material(post)
    p, pt = spread(post, slope)
    total = (W["roast"] * r + W["target"] * g
             + W["material"] * m + W["spread"] * p)
    # 广告/带货：不是「分低」，是**不该进池**（见文件尾 ad_like 的注释）
    _ad, _ad_why = ad_like(str(post.get("text") or ""))
    if _ad >= 2:
        total = 0.0
    return {"mid": str(post.get("mid") or ""), "topic": post.get("topic") or "",
            "total": round(total, 3), "roast": r, "target": g,
            "material": m, "spread": p,
            "likes": int(post.get("likes") or 0),
            "comments": int(post.get("comments") or 0),
            "reposts": int(post.get("reposts") or 0),
            "tags": rt + gt + mt + pt,
            "text": str(post.get("text") or ""),
            "post": post}


def rank(posts, slopes: dict[str, float] | None = None, top: int = 20) -> list[dict]:
    """按总分降序；同分时点赞高的在前（读者更容易共情）。"""
    slopes = slopes or {}
    rows = [score(p, slopes.get(str(p.get("mid") or ""))) for p in posts]
    rows.sort(key=lambda r: (-r["total"], -r["likes"]))
    return rows[:top] if top else rows

# ── 广告/带货的一票否决（2026-11-30） ────────────────────────────────────
# 为什么不是继续调 abstract 阈值：券文案和整活在**词表层面**是同构的
# （「不用凑单」「拍下秒成立」「抢」都会命中语气词表），阈值再动也分不开。
# 广告是可枚举的**形式**（有券码 / 有购买链接 / 有价格锚），所以用白名单式规则挡。
# 广告/带货标记。两条纪律（2026-11-30 实测踩过）：
# 1. **不要把「网页链接」当广告证据** —— 那是 `plain_text()` 给长文做的占位符，
#    同人文、抽奖博、求助博里到处都是。第一次写进 AD_HARD 时，72 条抽象命中里
#    8 条被判成广告，其中 5 条是同人文/抽奖，纯误杀。
# 2. 单价词（券/链接/码）单独出现不算，**必须是交易动作**（拍下/凑单/领券/包邮）
#    或硬标记（shop_sc / 💰 / 🧧）。宁可漏，不要一刀切掉整批素材。
AD_CODE = ("拍下", "凑单", "包邮", "领券", "领卷", "优惠券", "限时", "秒杀", "预售",
           "库存", "立即购买", "下单", "到手价", "补贴价", "满减", "任选", "百亿补贴",
           "直播间", "返利", "内部券", "隐藏券", "清仓", "尾货", "工厂直发")
AD_HARD = ("shop_sc", "💰", "🧧", "₤")


def ad_like(text: str) -> tuple[int, str]:
    """返回（广告分, 依据）。≥2 分视为广告素材，不进二创池。"""
    t = text or ""
    n = sum(1 for w in AD_CODE if w in t)
    if any(w in t for w in AD_HARD):
        n += 2
    why = "券码/链接/价格锚" if n >= 2 else ""
    return n, why


# ── 反讽加成（2026-12-04）
# 反讽模型在两批人标上只有 P 0.50 / R 0.59，**不足以上卡或报警**；
# 唯一站得住的用法是当排序信号：一句带反讽的话更容易被二创、也更容易被读者接话。
# 所以权重故意压得很小（0.10），且只影响候选顺序，不影响任何判据。
MOCK_W = 0.10


def with_mock(rows: list[dict], probs: dict[str, float], w: float = MOCK_W) -> list[dict]:
    """给候选行加 mock 概率并按新总分重排。

    probs: {mid: mock_prob}（缺失按 0 处理，缺失≠反讽）。
    """
    for r in rows:
        p = float(probs.get(str(r.get("mid")), 0.0) or 0.0)
        r["mock"] = round(p, 2)
        r["total"] = round(float(r.get("total") or 0.0) + w * p, 3)
    rows.sort(key=lambda r: (-r["total"], -int(r.get("likes") or 0)))
    return rows
