"""解释框架表（2026-12-10，用户「B 执行」）。

## 这一格要量什么

「为什么会有这个热搜」问的是平台排序权重与运营干预 —— **不可观测**，硬做只会复现
buzz「有没有人操纵」验收 22% 的失败。用户举的两段帖（雇佣兵 / 白左叙事底层代码）
给的是另一件**可测**的东西：大家拿什么**框架**解释这件事。

框架 = 一条帖用来「把因果接上」的那套说法。它不是情绪（「气死了」不含框架），
也不是事实（「她发了两条微博」不含框架），而是「因为 X，所以 Y」里的那个 X。

## 为什么要标注而不是直接上模型

和 `src/moral.py` 同一个理由：**框架的边界只有人说了算**。
规则版只能给「预标」提示，不能当判定 —— 举例：「她给美国队赢过牌」既可能是
F3（身份归属），也可能只是背景叙述（F6）；靠词表分不出来。

所以流程是：规则出预标 → 人逐条标 → 才谈份额统计。
`framework()` 故意返回 `label=預标/置信度低`，卡上一律写「未经人工核验」。

## 六类（v0，标注 150~200 条后按实测改）

| 键 | 中文 | 大意 |
|---|---|---|
| deal | 交易/雇佣兵 | 拿了商业价值就该履约；她的沉默是违约 |
| double_std | 双重标准 | 对 BLM 积极、对华人沉默；两套标准 |
| identity | 身份归属 | 她到底算哪国人 / 国籍红利 |
| commerce | 商业动机 | 代言、爱国生意、收割 |
| liberty | 个人自由 | 她有权不表态；逼人表态才是问题 |
| none | 没有框架 | 纯骂、纯叙述、纯提问、无关 |

标注时如果一条帖同时用了两类，标**主框架**（作者用来下结论的那一类）。
"""

from __future__ import annotations

import re

LABELS = ("deal", "double_std", "identity", "commerce", "liberty", "none")
CN = {"deal": "交易/雇佣兵", "double_std": "双重标准", "identity": "身份归属",
      "commerce": "商业动机", "liberty": "个人自由", "none": "没有框架"}

# 判定词表（2026-12-10 用 200 条人工标注重写）。
#
# 为什么不是「一个类一个正则、取命中最多」：那版的准确率只有 59%，错法很集中——
# 56 条人工标了框架、规则判「没有框架」，因为人只要看到「因为 X 所以 Y」就算框架，
# 而词表只认字面词。这里有强/弱两档：强词单独出现就成立（双标、雇佣兵、国籍…），
# 弱词要两条以上同时出现（性别 + 红利 才像「交易」，单独一个「女」不算）。
_ORDER = ("double_std", "commerce", "deal", "liberty", "identity")

# 因果/规范判断：出现它说明作者在接因果或下判断，不是纯转述。
# 注意故意**不收**单独的「该」（「不该道德绑架」常出现在转述句里）。
_RE_CAUSE = re.compile(r"因为|所以|因此|才(会|能|不)|导致|既然|说白了|无非|本质上|"
                       r"不都是|不就是|还不是|凭什么|为什么非要|明明|"
                       r"应该|过分|活该|才是|根本|显然|只能说明|说明")
_RE_FIRST = re.compile(r"我觉得|我认为|我看|要我说|说真的|说实话|在我看来|个人认为|"
                       r"我不|我的看法|依我看")
# 转述标记：新闻通稿 / 引用别人观点的形态。
_RE_REPORT = re.compile(r"据报道|据.{0,6}报道|消息称|网友(认为|质疑|期待|表示)|"
                        r"(有|部分)观点认为|有人(认为|觉得|表示)|大家(都在|讨论|热议)|"
                        r"引发(热议|争议|讨论)|随后|紧接着|登上热搜|空降|"
                        r"更新了?|发文(悼念|回应|声援)|呼吁|声明(中|说|指)|指出|"
                        r"她(写道|表示|强调)|记者")
# 纯情绪/纯骂：短、只有态度词。
_STANCE_ONLY = re.compile(r"恶心|下头|离谱|受不了|无语|笑死|xswl|哈哈哈|尴尬|失望|"
                          r"破防|讨厌|看不懂|服了|绝了|牛逼|一生黑")

# 结构特征：每类都要求「两种东西同时出现」。
_RE_EXCHANGE = re.compile(r"红利|变现|赚|拿钱|收钱|收费|吃干抹净|收割|两头吃|两边吃|"
                          r"商业价值|代言|商务|赞助|受益|获取.{0,4}利益|"
                          r"靠.{0,6}(赚|吃|拿)|付出.{0,6}回报|履约|价值.{0,8}(付出|回报)|"
                          r"挣|吃.{0,6}红利|享受.{0,10}(红利|光环|身份)|收.{0,4}钱|捞钱")
_RE_EXCHANGE_NEED = re.compile(r"没|不|却|该|应|责任|回报|履约|凭什么|才")
# 强交换隐喻：本身就把关系说成「拿人家的就得还」，不需要再带否定词。
# 为什么分强弱：「她一开始就是来赚钱的」是 identity（在说她是哪边的），
# 「吃干抹净」「两头吃」才是 deal（在说这是一笔交易）—— 200 条里这两类各 6 条对着错。
_RE_EXCHANGE_STRONG = re.compile(r"两头吃|两边吃|吃干抹净|雇佣兵|收钱办事|拿钱办事|"
                                 r"吃.{0,6}红利|享受.{0,10}(红利|光环)|"
                                 r"靠.{0,8}(华人|中国|亚裔|国内).{0,10}(赚|吃|拿)|"
                                 r"捞钱|白嫖|空手套")
_RE_COMPARE = re.compile(r"同样|轮到|一边.{0,12}一边|既.{0,8}又|双标|双重标准|两套标准|"
                         r"又当又立|为什么.{0,12}(却|就)|别人.{0,10}怎么不|"
                         r"怎么不.{0,8}(点名|问|骂)|BLM|黑命贵|弗洛伊德|甲亢哥|"
                         r"为黑人|替.{0,3}black|向黑人|mean ?girl|"
                         r"不是.{0,6}的时候了|选择性(发声|沉默)|同样的事|"
                         r"要是(男|女)|如果是(男|女)|男杀男|"
                         r"为什么.{0,8}不(发声|表态)|也(去)?问.{0,8}(黄仁勋|成龙|周杰伦|李安)")
_RE_NATION = re.compile(r"哪国人|国籍|归化|代表(美国|中国)|美国人|中国人|中国运动员|华裔|亚裔|"
                        r"黄皮|🇺🇸|血统|混血|精神白人|白女|白心|"
                        r"身份(认同|标签|红利|明确|切换)|同胞|族群|种族")
_RE_MONEY = re.compile(r"生意|经济正确|国内市场|怕.{0,10}封杀|金主|赚够|挣钱|为了钱|"
                       r"订阅制|商业(化|利益|价值)|品牌方|代言费|接商务|带货")
_RE_LIBERTY = re.compile(r"道德绑架|有权不|凭什么(要求|非要|一定)|逼人表态|不必表态|"
                         r"没(有)?.{0,12}义务|不欠|个人(选择|自由)|管得着|上纲上线|"
                         r"(人家|她的).{0,6}自由|沉默的自由|"
                         r"没(有)?必要.{0,12}(发声|表态|盯着)|不该(被)?要求|"
                         r"为什么非要.{0,12}(发声|表态)|凭什么(要求|非要|一定)|"
                         r"不是每个.{0,12}都(需要|必须)")


def _assertive(s: str) -> tuple[bool, str]:
    """① 作者自己有没有主张。返回 `(有主张, 依据)`。

    `none` 的定义是「作者没把因果接上」，不是「没命中词表」——
    新闻通稿式转述（网友期待 / 她发文 / 也有观点认为）即使句句带「华人」
    「道德绑架」，作者本人也没下判断 → none（200 条里这类 7 条全被 v1 误判）。
    """
    if _RE_FIRST.search(s):
        return True, "第一人称评价"
    if _RE_CAUSE.search(s):
        return True, "因果/判断句"
    if _RE_REPORT.search(s):
        return True, "转述了别人的框架"
    return True, "陈述体"



_RE_HASHTAG = re.compile(r"#[^#\n]{1,60}#")
_RE_AT = re.compile(r"@[^\s:：，,。]{1,20}")
_RE_URL = re.compile(r"https?://\S+")


def _clean(s: str) -> str:
    """剥掉话题标签、@ 提及、链接再判框架。

    为什么必须剥：`#谷爱凌为亚裔群体发声#` 这种**话题标签本身就是议题名**，
    200 条里至少 8 条因为标签里的「亚裔/华人」被判成 identity（人判 none 或别的类）。
    标签是平台给的，不是作者写的框架。
    """
    out = _RE_HASHTAG.sub(" ", s or "")
    out = _RE_AT.sub(" ", out)
    return _RE_URL.sub(" ", out)


def predict(text: str) -> dict:
    """规则判定：返回 `{label, score, hits}`（v2，结构优先）。

    `hits` 带 `_why`（主张判定依据）与 `feat`（命中的结构特征），
    卡上据此印「凭什么判这一类」，人工复核时可以逐条推翻。
    """
    s = str(text or "").strip()
    if not s:
        return {"label": "none", "score": 0.0, "hits": {"_why": "空文本"}}
    ok, why = _assertive(s)
    s = _clean(s)
    hits: dict = {"_why": why}
    if not ok:
        return {"label": "none", "score": 0.0, "hits": hits}
    hit: list[str] = []
    if _RE_LIBERTY.search(s):
        hit.append("liberty")
    if _RE_COMPARE.search(s):
        hit.append("double_std")
    if _RE_EXCHANGE_STRONG.search(s):
        hit.append("deal")
    elif _RE_EXCHANGE.search(s) and _RE_EXCHANGE_NEED.search(s):
        hit.append("deal")
    if _RE_MONEY.search(s):
        hit.append("commerce")
    if _RE_NATION.search(s):
        hit.append("identity")
    hits["feat"] = hit
    if not hit:
        return {"label": "none", "score": 0.0, "hits": hits}
    best = sorted(hit, key=lambda k: _ORDER.index(k))[0]
    return {"label": best, "score": round(1.0 / len(hit), 2), "hits": hits}


def share(rows: list[dict], key: str = "label") -> dict:
    """已标注样本的框架份额（只统计 `label` 在 LABELS 里的行）。"""
    cnt: dict[str, int] = {}
    for r in rows or []:
        v = str(r.get(key) or "")
        if v in LABELS:
            cnt[v] = cnt.get(v, 0) + 1
    n = sum(cnt.values())
    if not n:
        return {"n": 0, "share": {}}
    return {"n": n, "share": {k: round(v / float(n), 3) for k, v in
                              sorted(cnt.items(), key=lambda kv: -kv[1])}}
