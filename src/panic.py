"""恐慌营销（fear-marketing）结构判定：威胁 → 解药 → 催促。

为什么不是「情绪词密度」：2026-12-06 在微博 18 万帖上实测，三段式（威胁+解药
指向自己+催促）全命中只有 **0.006%**，且那 11 条是官方召回公告与汽车讨论——
词表法在微博线上量到的是新闻，不是营销。这类内容的判据必须是**结构**：

    威胁（具体化的危险） + 解药（明确指向自己的商品/私域/课程） [+ 催促]

广告学里这套叫 fear appeal，三段是 severity / susceptibility /
**efficacy 指向谁**；反诈里叫 scam funnel（lure → urgency → conversion）。
分水岭只有一个：**解药指向自己，还是指向官方/专业机构**。

判据设计（三条硬规矩）：
1. 威胁必须「具体化」：有疾病名/危害物/数字，否则只是情绪（「好可怕」不算）。
2. 解药必须「指向自己」：商品名/链接/私域/课程；指向医院、官方指南的判科普。
3. 只输出「结构 + 证据片段」，不输出「故意」——故意性不可观测，卡上要给
   竞争假设（也可能是正常商家提示风险）。
"""

from __future__ import annotations

import re

# ── 威胁：具体危害物 / 疾病名（不是「危险」这种泛词） ────────────────────
RE_THREAT = re.compile(
    r"甲醛|苯|TVOC|重金属|辐射|核辐射|黄曲霉|亚硝酸盐|防腐剂|激素|抗生素"
    r"|致癌|白血病|肿瘤|不育|畸形|猝死|中毒|过敏|哮喘|皮炎|脱发|失眠"
    r"|超标|检出|残留|污染|甲醛超标|细菌超标|菌落总数"
)
# ── 具体化：数字/机构/时间（威胁越具体，越像在制造可感知的恐惧） ────────
RE_NUM = re.compile(r"\d+\s*(?:种|个|倍|%|小时|天|周|年|次|毫克|mg|微克|μg|纳米|平米|㎡)")
# ── 解药要指向「自己的东西」：产品名、购买动作、私域 ────────────────────
RE_PRODUCT = re.compile(
    r"除醛|除甲醛|检测仪|检测盒|净化器|空气净化|净水器|滤芯|活性炭|绿植|除味"
    r"|喷雾|香薰|消毒|口服液|益生菌|维生素|钙片|胶原|面膜|精油|贴片|护颈|护腰"
    r"|神器|好物|同款|专业治理|上门治理|治理服务|母婴|孕妇专用"
)
RE_ACTION = re.compile(
    r"链接|小黄车|橱窗|店铺|下单|入手|拍下|囤|买|私信|评论区|主页|加我|微信|vx|VX"
    r"|二维码|扫码|咨询|课程|报名|私域|群"
)
RE_URG = re.compile(r"赶紧|再不|立刻|马上|别等|最后|限时|趁现在|早发现|拖不得|后悔")
# ── 信源：模糊来源 vs 具名机构（区分「我说」与「XX 医院说」） ─────────────
RE_VAGUE_SRC = re.compile(r"专家(?:说|表示|提醒)|研究表明|有研究|数据显示|据说|业内人士|内部消息")
RE_ORG = re.compile(r"医院|大学|研究院|研究所|疾控|卫健委|市场监管|药监|协会|实验室|期刊|通报|公告")
# ── 立场闸门：同样的「威胁 + 解药」结构，辟谣文与营销文主张相反 ──────────
# 实测教训：第一批 170 条里「微波炉致癌？WHO：比晒太阳还安全」「隔夜菜致癌？
# 90% 的人都搞错了」这类辟谣科普被判成 0.75 营销 —— 情绪结构与营销同形，
# 但立场相反。不判这一条，命中率里会混进大量科普与新闻。
RE_DEBUNK = re.compile(
    r"不实|谣言|辟谣|假的|别信|不要信|智商税|没必要|无需|并不会|不会致癌|反而|真相是"
    r"|别再传|别被|比.{0,6}还安全|安全得很|辟个谣|搞错|误区|没这回事|不成立|并不成立|别焦虑|无需恐慌"
)
RE_REPORT = re.compile(
    r"央视新闻|新华社|人民日报|中新社|记者|通讯员|通报|公告|卫健委|疾控|WHO|世界卫生组织"
)

# ── 转化通道（比「动作词」更硬的四类出口） ───────────────────────────────
RE_CHANNEL = {
    "链接": re.compile(r"https?://|t\.cn/|链接"),
    "私域": re.compile(r"微信|vx|VX|加我|私信|群|二维码|扫码"),
    "店铺": re.compile(r"小黄车|橱窗|店铺|下单|拍下|同款"),
    "课程": re.compile(r"课程|训练营|报名|咨询"),
}


def parts(text: str) -> dict:
    """拆出四件：威胁 / 具体化 / 解药 / 催促。返回布尔 + 证据片段。"""
    t = text or ""
    th = RE_THREAT.search(t)
    num = RE_NUM.search(t)
    prod = RE_PRODUCT.search(t)
    act = RE_ACTION.search(t)
    urg = RE_URG.search(t)
    vague = RE_VAGUE_SRC.search(t)
    org = RE_ORG.search(t)
    return {
        "threat": bool(th), "threat_w": th.group(0) if th else "",
        "concrete": bool(num), "num": num.group(0) if num else "",
        "product": bool(prod), "product_w": prod.group(0) if prod else "",
        "action": bool(act), "action_w": act.group(0) if act else "",
        "urgency": bool(urg), "urgency_w": urg.group(0) if urg else "",
        "vague_src": bool(vague), "org": bool(org),
    }


def channels(text: str) -> list[str]:
    """命中的转化通道类型（这是「营销」最硬的一条证据，比话术硬）。"""
    return [k for k, rx in RE_CHANNEL.items() if rx.search(text or "")]


def judge(text: str) -> dict:
    """三档：panic_marketing / science_outreach（指向官方）/ no_threat。

    故意性**不判**：`why` 只写结构证据，卡上必须并列竞争假设。
    """
    p = parts(text)
    ch = channels(text)
    has_remedy = p["product"] or p["action"]
    if not p["threat"]:
        return {"verdict": "no_threat", "score": 0.0, "channels": ch, "p": p,
                "why": "没有具体危害物/疾病名，只是情绪或日常表达"}
    # 立场闸门：辟谣/否定 → 与营销主张相反，直接降到科普档
    _deb = RE_DEBUNK.search(text or "")
    if _deb:
        return {"verdict": "debunking", "score": round(0.15 + 0.05 * p["concrete"], 2),
                "channels": ch, "p": p,
                "why": "在辟谣/否定这个说法（「%s」），不是在生产恐惧" % _deb.group(0)}
    if p["threat"] and not has_remedy:
        # 只讲危险不给解药：更像科普/新闻/恐吓式标题党，不算营销
        return {"verdict": "threat_only", "score": 0.30 + 0.10 * p["concrete"],
                "channels": ch, "p": p, "why": "有具体威胁但没有指向自己的解药"}
    score = 0.40
    score += 0.15 if p["product"] else 0.0        # 指名产品
    score += 0.10 if p["action"] else 0.0         # 购买/私域动作
    score += 0.10 if ch else 0.0                  # 有明确通道
    score += 0.10 if p["urgency"] else 0.0
    score += 0.10 if p["concrete"] else 0.0
    score += 0.05 if (p["vague_src"] and not p["org"]) else 0.0   # 模糊信源
    score -= 0.10 if p["org"] else 0.0            # 引了具名机构，降权
    score = round(max(0.0, min(1.0, score)), 2)
    verdict = "panic_marketing" if score >= 0.60 else "threat_with_remedy"
    ev = [x for x in (
        ("威胁:%s" % p["threat_w"]) if p["threat"] else "",
        ("产品:%s" % p["product_w"]) if p["product"] else "",
        ("动作:%s" % p["action_w"]) if p["action"] else "",
        ("催促:%s" % p["urgency_w"]) if p["urgency"] else "",
        ("通道:%s" % "/".join(ch)) if ch else "",
        ("具名机构" if p["org"] else ("模糊信源" if p["vague_src"] else "")),
    ) if x]
    return {"verdict": verdict, "score": score, "channels": ch, "p": p,
            "why": " · ".join(ev)}
