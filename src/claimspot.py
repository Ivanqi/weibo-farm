"""Claim spotting —— 从一堆博文里挑出「值得核查的断言」。

这一步不判真假，只回答一个问题：**这条值不值得花时间去查**。

为什么要它：现有流程靠 `cases/early.yaml` 手写 queries，等于「人能想到要查
什么，才有机会查到」。真正要做早期监测，得先能自己从热搜/时间线里挑出候选。

判断依据来自 ClaimBuster（UT Arlington）那套 check-worthiness 打分，做了中文
适配。它的三类原始特征是：含不含事实要素、情绪强度、主观性。这里再加两类
跟谣言强相关的：可核查谓词（去世/离婚/被捕/判决）、官方信息缺位。

一条重要的设计取向：**情绪强不等于值得查，往往相反**。
"太可怕了！怎么会这样！！" 没有任何可核查的东西；"XX 公司被列为失信被执行
人，涉案 1210 万" 情绪为零，但每个词都能去查。前者是评论，后者才是断言。
随机 50 条基准里误报的三条全是情感博文，就是这条没做好的后果。
"""
from __future__ import annotations
from src.endpoints import E

import re
from dataclasses import dataclass

from .rumor import Post, strip_topics

# 可核查谓词：这些词一旦出现，断言就有一个明确的外部事实可以对照。
# 分三档，因为「被捕」和「结婚」的核查成本差得很远。
PRED_STRONG = {
    "去世": "生死", "逝世": "生死", "身亡": "生死", "自杀": "生死", "猝死": "生死",
    "被捕": "司法", "判刑": "司法", "判决": "司法", "获刑": "司法", "拘留": "司法",
    "立案": "司法", "起诉": "司法", "被执行": "司法", "失信": "司法", "老赖": "司法",
    "罚款": "处罚", "处罚": "处罚", "查处": "处罚", "封禁": "处罚", "下架": "处罚",
    "破产": "财务", "欠薪": "财务", "跑路": "财务", "倒闭": "财务", "亏损": "财务",
    "落马": "政治", "被查": "政治", "免职": "政治", "双开": "政治",
    "确诊": "医疗", "感染": "医疗", "中毒": "医疗", "疫苗": "医疗",
    "取消": "事件", "叫停": "事件", "推迟": "事件", "延期": "事件",
    "故障": "事件", "泄漏": "事件", "起火": "事件", "爆炸": "事件",
    "坠毁": "事件", "试飞": "事件", "发射": "事件", "回收": "事件",
    "停飞": "事件", "停运": "事件", "查获": "事件",
}
PRED_MEDIUM = {
    "离婚": "关系", "结婚": "关系", "复合": "关系", "分手": "关系",
    "怀孕": "关系", "生子": "关系", "出轨": "关系",
    "辞职": "职务", "离职": "职务", "接任": "职务", "任命": "职务",
    "退圈": "职业", "封杀": "职业", "解约": "职业", "签约": "职业",
    "涨价": "价格", "降价": "价格", "裁员": "就业", "扩招": "就业",
}

# 断言结构标记：这些词把一句话从「感想」变成「陈述某个事实」
RE_ASSERTIVE = re.compile(r"(被|已经|已|将|即将|系|均为|全部|正式|宣布|确认|证实|曝光)")
# 第一人称观点：写的是「我怎么想」，不是「发生了什么」
RE_OPINION = re.compile(r"(我觉得|我认为|我感觉|个人觉得|说实话|讲真|私以为|在我看来|不得不说)")
# 纯疑问/反问：提问题的人不一定在传谣，先降权再看
RE_PURE_Q = re.compile(r"[？?]\s*$")
# 官方信息标记
RE_OFFICIAL = re.compile(
    r"(通报|公告|声明|通告|警情|官方|回应|辟谣|澄清|据新华社|据人民日报|央视)")
# 数字/金额/日期/机构
RE_NUMERIC = re.compile(r"\d+(?:\.\d+)?\s*(?:万|亿|%|元|人|岁|次|天|年|月|日|倍)")
RE_DATE2 = re.compile(r"\d{1,2}\s*月\s*\d{1,2}\s*[日号]|\d{4}\s*年")
RE_ORG2 = re.compile(
    r"[\u4e00-\u9fa5]{2,14}?(?:有限责任公司|股份有限公司|有限公司|公司|集团|大学|医院|"
    r"法院|检察院|公安局|派出所|教育局|卫健委|市场监管局|银行|基金|协会)")
RE_EMO = re.compile(r"(震惊|可怕|恐怖|气愤|气死|离谱|恶心|无语|崩溃|心疼|泪目|绝了|服了|"
                    r"太过分|什么鬼|居然|竟然|天啊|我的天)")
# 人名：2~4 个汉字，后面紧跟谓语助词或动作词。中文人名无法定界，但这个
# 模式在"XX被列为/XX宣布/XX名下"这类断言句里命中率够用。
RE_PERSON = re.compile(
    r"([\u4e00-\u9fa5]{2,4})(?=被|是|成|已|将|宣布|涉嫌|名下|回应|否认|起诉|起诉了)")
# 产品/机构英文名 + 事件名词：防止「美国得克萨斯州 SpaceX 星舰……」把地点当前 12 字主体。
RE_EVENT_ENTITY = re.compile(
    r"([A-Za-z][A-Za-z0-9.&'\-]{1,})\s*"
    r"(星舰|火箭|飞船|卫星|航母|飞机|客机|列车|高铁|导弹|无人机|公司|集团|大学|医院|平台)?")
# 中文人名没法定界，上面那个模式会把「协议达（成）」「误以为（是）」这类
# 动词短语也当成主体。这个黑名单挡掉真正高频的误判，剩下的交给篇幅。
PERSON_STOP = {
    "协议", "误以", "答复", "说法", "表示", "认为", "目前", "近日", "如今",
    "突然", "同时", "此外", "因此", "但是", "而且", "并且", "不过", "虽然",
    "因为", "所以", "如果", "已经", "可以", "没有", "不是", "就是", "现在",
    "结果", "问题", "情况", "消息", "内容", "信息", "记者", "网友", "本人",
    "事情", "时候", "地方", "方面", "原因", "方式", "过程", "全部", "所有",
}
# 情绪符号密度：连续感叹号、语气词堆叠
RE_BANG = re.compile(r"[！!]{2,}|[？?]{2,}")

W = {
    "pred_strong": 0.28,
    "pred_medium": 0.16,
    "numeric": 0.18,
    "date": 0.10,
    "org": 0.14,
    "assertive": 0.10,
    "official": 0.08,
    "opinion": -0.22,
    "pure_q": -0.18,
    "emo_heavy": -0.16,
    "too_short": -0.14,
}
# 值得核查的分数线
WORTHY = 0.55


@dataclass
class Claim:
    """一条候选断言。"""
    text: str
    subject: str
    predicates: list[str]
    category: str
    score: float
    why: list[str]
    mid: str
    name: str
    when: str
    ts: float
    spread: int
    query: str
    url: str

    @property
    def worthy(self) -> bool:
        return self.score >= WORTHY


def _subject_of(text: str, post: Post) -> str:
    """取断言的主体。宁可粗糙也不能空 —— 后续现场检索要用它当检索词。"""
    cand = _subject_raw(text, post)
    # 剥掉话题标签被削掉内容后剩下的空括号（「【 】11月5日」这种）
    clean = re.sub(r"[【】\[\]（）()《》\s：:，,。.、|\"'“”]", "", cand or "")
    if len(clean) >= 2:
        return clean[:20]
    tail = re.sub(r"^[【\[（(][^】\]）)]*[】\]）)][，,：:]?\s*", "", text or "").strip()
    return (clean or tail)[:12]


def _subject_raw(text: str, post: Post) -> str:
    # 1. 话题标签里最长的那个，通常就是事件主体
    tags = re.findall(r"#([^#]{2,30})#", post.text)
    if tags:
        best = max(tags, key=len)
        # 「XX被列为失信被执行人」这种标签去掉谓词部分；但
        # 「SpaceX星舰发射前紧急叫停」去掉「叫停」只剩不完整短语，保留原标签。
        for p in list(PRED_STRONG) + list(PRED_MEDIUM):
            if best.endswith(p):
                prefix = best[: -len(p)]
                if prefix.endswith(("前", "前紧急", "时", "后")):
                    continue
                best = prefix
        if len(best) >= 2:
            return best
    # 1.5 英文品牌/型号 + 事件名词：如「SpaceX 星舰」「FAA 调查」
    for m in RE_EVENT_ENTITY.finditer(text):
        latin, noun = m.group(1), m.group(2) or ""
        if noun or len(latin) >= 4:
            return latin + noun
    # 2. 人名：2~4 字，后面紧跟谓语助词。中文人名没法定界，但这个模式够用
    for m in RE_PERSON.finditer(text):
        cand = m.group(1)
        if cand in PERSON_STOP or cand[-1:] in "的了是在":
            continue
        return cand
    # 3. 机构名
    m = RE_ORG2.search(text)
    if m:
        return m.group(0)
    # 4. 正文开头（去掉常见的引导词和括号）
    head = re.sub(r"^(据悉|据了解|网传|听说|刚刚|今天|昨天|【[^】]*】)[，,：:]?\s*", "", text)
    return head[:12].strip()


def spot_one(post: Post) -> Claim:
    """给一条帖子打 check-worthiness。"""
    body = strip_topics(post.text).replace("\n", " ").strip()
    why: list[str] = []
    score = 0.0

    preds, cat = [], ""
    for p, c in PRED_STRONG.items():
        if p in body:
            preds.append(p)
            cat = cat or c
    strong_hit = bool(preds)
    if strong_hit:
        score += W["pred_strong"]
        why.append(f"可核查谓词「{preds[0]}」")
    else:
        for p, c in PRED_MEDIUM.items():
            if p in body:
                preds.append(p)
                cat = cat or c
        if preds:
            score += W["pred_medium"]
            why.append(f"可核查谓词「{preds[0]}」")

    if RE_NUMERIC.search(body):
        score += W["numeric"]
        why.append("含具体数值")
    if RE_DATE2.search(body):
        score += W["date"]
        why.append("含日期")
    if RE_ORG2.search(body):
        score += W["org"]
        why.append("含具体机构")
    if RE_ASSERTIVE.search(body):
        score += W["assertive"]
        why.append("陈述句式")
    if RE_OFFICIAL.search(body):
        score += W["official"]
        why.append("提到官方信息")

    if RE_OPINION.search(body):
        score += W["opinion"]
        why.append("第一人称观点（−）")
    if RE_PURE_Q.search(body) and not strong_hit:
        score += W["pure_q"]
        why.append("纯提问（−）")
    emo = RE_EMO.findall(body)
    if len(emo) >= 2 or RE_BANG.search(body):
        score += W["emo_heavy"]
        why.append(f"情绪词 {len(emo)} 个（−）")
    if len(body) < 12:
        score += W["too_short"]
        why.append("过短（−）")

    score = max(0.0, min(1.0, score))
    # 没有任何可核查谓词的，多半是普通报道或感想。它们可能也值得看，但不该
    # 排在「某人被判了」前面 —— 封顶，不让「有数字有日期」自动进高危。
    if not preds:
        score = min(score, 0.45)
    return Claim(
        text=body[:160], subject=_subject_of(body, post),
        predicates=preds, category=cat, score=score, why=why,
        mid=post.mid, name=post.name, when=post.when, ts=post.ts,
        spread=post.spread, query=post.query,
        url=f'{E.base.m}/detail/{post.mid}',
    )


def spot(posts: list[Post], min_score: float = 0.0) -> list[Claim]:
    """批量打分，按分数降序。"""
    out = [spot_one(p) for p in posts]
    out = [c for c in out if c.score >= min_score]
    return sorted(out, key=lambda c: (-c.score, -c.spread))


def render(claims: list[Claim], title: str, limit: int = 20) -> str:
    """把候选清单排成一份可读的表。"""
    worthy = [c for c in claims if c.worthy]
    L = [f"# {title}", "",
         f"共 {len(claims)} 条候选，其中 **{len(worthy)} 条值得核查**"
         f"（阈值 {WORTHY}）。", ""]
    L.append("| # | 分数 | 主体 | 断言 | 谓词 | 为什么 | 传播 | 时间 |")
    L.append("|---|---|---|---|---|---|---|---|")
    for i, c in enumerate(claims[:limit], 1):
        flag = "🔴" if c.worthy else "·"
        why = "、".join(w.split("（")[0] for w in c.why)[:40]
        txt = c.text.replace("|", "｜")[:38]
        L.append(f"| {flag}{i} | {c.score:.2f} | {c.subject[:10]} | {txt} | "
                 f"{c.predicates[0] if c.predicates else '-'} | {why} | "
                 f"{c.spread} | {c.when} |")
    L.append("")
    L.append("## 值得核查的几条")
    for c in worthy[:10]:
        L.append(f"- **{c.score:.2f}** {c.subject}｜{c.text[:80]}")
        L.append(f"  {c.url}  · {c.when} · 传播 {c.spread}")
    return "\n".join(L)
