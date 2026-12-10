"""事件族：把「词条」归到「一条事件」下（2026-12-05 重写键选择）。

为什么需要它：热搜词条是**切片**，不是事件。实测近 24h 411 个够格词条里，
显式带「反转/回应/后续」记号的只有 9 个（2%），但跨天按实体数：
`厉娜` 25 个词条、`黄仁勋` 29 个、`沈海高速` 10 个。

**键怎么选（v2，2026-12-05 22:00）**：v1 按「覆盖词条数」贪心取字符 n-gram，
结果 `老板想7000块挖李佳琦` 的族键成了「老板」、`面包树设计师…` 成了「设计」。
原因是覆盖优先让通称赢；而 IDF 也救不了（2,292 个词条里「老板」只出现 4 次、
「李佳琦」1 次，频率几乎一样低）。所以改成**主体打分**：

    score = 覆盖词条数 × (1 + 0.6 × 出现在标题首词的比例) × 实体加分

- **角色通称是封闭类**（老板/网友/男子/妈妈/保安/外卖员…约 120 个），
  直接排除，不能当族键——对应生物信息学里的 repeat masking：
  掩掉的是「低复杂度序列」，不是逐个列举重复片段。
- **地名/品牌/人名是开放类**，不禁止，靠实体加分（城市表 / 游戏名 / 机构后缀）
  与位置信号胜出。这样「哈尔滨」能当键，「南京」只有在它真是主体时才当键。
- 每个连通分量（共享 token 的词条）**只取一个最高分键**，不再做「谁先认领」的贪心。

键必须可审计：`_why()` 给出「出现在 N 个词条里、M 次在标题首词、非角色通称」，
卡上把它印出来——读者能当场反驳，而不是只能怀疑。
"""
from __future__ import annotations
from src import safe as _safe

import datetime as dt
import os
import re
from collections import defaultdict

from src import eventid as _EID

# 泛义词：出现在词条里但不指向任何具体事件/主体
STOP = {
    "回应", "反转", "曝光", "后续", "官宣", "道歉", "辟谣", "最新", "现场", "视频",
    "为什么", "疑似", "消息", "事件", "发声", "澄清", "直播", "官方", "网友", "手机",
    "被查", "热搜", "第一", "回应了", "否认", "承认", "解释", "致歉", "通报", "处置",
    "记者", "报道", "独家", "揭秘", "真相", "细节", "进展", "公布", "召开", "发布会",
    "我们", "他们", "自己", "什么", "怎么", "如何", "真的", "已经", "一个", "这个",
}
# 类别/地域等**非实体**词：不许当键（地名另有一份白名单 CITY_KEYS，靠分数赢）
GENERIC = {
    "中国", "美国", "英国", "日本", "韩国", "法国", "德国", "俄罗斯", "印度", "全国",
    "网友", "官方", "警方", "公司", "学校", "医院", "员工", "孩子", "父母", "家长",
    "高速", "列车", "地铁", "航班", "景区", "演唱会", "记者会", "新闻", "重磅",
    "AI", "ai", "全球", "正式", "确认", "女子", "男子", "事故",
    "世界", "国际", "国内", "海外", "全网", "网友热议", "第一", "最新",
    "博物馆", "博物院", "美术馆", "图书馆", "展览", "文物", "藏品", "文创",
    "大学", "学院", "中学", "小学", "幼儿园", "研究院", "研究所", "协会", "基金会",
    "电影节", "综艺", "电视剧", "电影", "节目", "演唱会现场", "音乐节",
}

# 角色通称（**封闭类**）：中文里能指"某个人"的通称基本就这些，穷举得起。
# 理由见文件头：开放类（实体）不能穷举，闭类（角色）必须穷举。
# 品牌/公司名单独当族键会把「同一家公司的不同事件」并成一个族
# （实测：小米充电桩故障 ← 被并进「小米汽车手机涨价」「小米YU7GT涨价」）。
# 2026-12-06：品牌键必须再配一个「产品/部件/动作」才能立族。
TOPIC_MIN_POSTS = int(__import__("os").environ.get("EF_TOPIC_MIN_POSTS", "100"))
COVER_MIN = float(__import__("os").environ.get("EF_COVER_MIN", "0.6"))

# 话题级键：这些词本身就是一个「话题」（不是某一件事），一个词条可能同时属于
# 「具体事件族」和「话题族」。加它们是补充而不是替代——星形分配仍只给一个主族，
# 这里额外补一个话题族，否则「币圈继续崩盘」会被「美股」抢走、整族消失（2026-12-06）。
TOPIC_KEYS = {"币圈", "加密", "币市", "稳定币", "A股", "美股", "港股", "黄金", "油价", "房价", "芯片", "大模型"}

ROAD_KEYS = {
    "沈海高速", "沈海", "京港澳", "沪昆", "连霍", "大广", "京沪高速", "京台",
    "沈海高速", "长深", "青银", "福银", "沪蓉", "包茂", "杭瑞", "荣乌",
}

BRANDS = {
    "小米", "华为", "苹果", "特斯拉", "比亚迪", "丰田", "本田", "理想", "蔚来", "小鹏",
    "问界", "极氪", "零跑", "三星", "荣耀", "OPPO", "vivo", "一加", "红米", "联想",
    "腾讯", "字节", "阿里", "百度", "网易", "京东", "淘宝", "拼多多", "美团", "抖音",
    "快手", "微博", "小红书", "米哈游", "网易游戏", "鹰角", "库洛", "完美世界",
    "宁德时代", "中芯", "台积电", "英伟达", "英特尔", "AMD", "高通", "微软", "谷歌",
    "OpenAI", "DeepSeek", "Anthropic", "Meta", "亚马逊", "沃尔玛", "星巴克", "瑞幸",
}

ROLE_NOUNS = {
    "老板", "老板娘", "网友", "男子", "女子", "女生", "男生", "妈妈", "爸爸", "父母",
    "孩子", "娃", "宝宝", "夫妻", "妻子", "丈夫", "老婆", "老公", "老人", "大爷", "大妈",
    "奶奶", "爷爷", "外婆", "外公", "学生", "大学生", "高中生", "初中生", "小学生",
    "老师", "教授", "医生", "护士", "司机", "外卖员", "骑手", "快递员", "保安", "保洁",
    "顾客", "消费者", "业主", "租客", "房东", "家长", "员工", "同事",
    "婆婆", "公公", "媳妇", "女婿", "丈母娘", "岳父", "闺蜜", "朋友", "室友", "邻居",
    "男友", "女友", "前夫", "前妻", "相亲对象", "对象", "小姨", "舅舅", "姑姑", "表哥",
    "表姐", "堂哥", "堂姐", "姐姐", "妹妹", "哥哥", "弟弟", "孙子", "孙女", "儿子",
    "女儿", "孕妇", "宝妈", "宝爸", "全职妈妈", "打工人", "白领", "程序员", "网红",
    "博主", "主播", "up主", "粉丝", "偶像", "明星", "艺人", "经纪人", "助理", "群演",
    "销售", "中介", "当事人", "目击者", "路人", "乘客", "旅客", "游客", "患者",
    "受害者", "嫌疑人", "被告人", "原告", "证人", "律师", "法官", "警察", "民警",
    "消防员", "军人", "干部", "领导", "负责人", "厂长", "经理", "总裁", "创始人",
}


# 事件动作词（闭类）：描述"发生了什么"，不是主体。2026-12-05 踩过：
# 「面包树设计师怕麻雀咬不动提前开口」的族键成了「设计」（同族是"26岁设计师猝死""皮肤设计大赛"）。
ACTION_NOUNS = {
    "继续", "持续", "再次", "又是", "还有", "已经", "刚刚", "今天", "昨日", "最新",
    "反转", "回应", "发文", "致歉", "道歉", "宣布", "疑似", "确认", "正式", "首次",

    "设计", "改造", "装修", "施工", "开业", "招聘", "涨价", "降价", "降温", "升温",
    "上线", "下线", "发布", "开赛", "大赛", "比赛", "决赛", "首秀", "开播", "定档",
    "撤档", "复工", "停业", "破产", "裁员", "扩招", "减税", "免职", "辞职", "落马",
    "被查", "解约", "道歉", "致歉", "回应", "反转", "辟谣", "爆料", "曝光", "官宣",
}

# 地名（可以当键，但必须靠分数赢：出现在标题首词 + 同族词条高度一致）
CITY_KEYS = {
    "南京", "上海", "北京", "广州", "深圳", "杭州", "成都", "武汉", "西安", "重庆",
    "天津", "苏州", "长沙", "郑州", "济南", "合肥", "福州", "厦门", "青岛", "大连",
    "沈阳", "哈尔滨", "长春", "昆明", "贵阳", "南宁", "兰州", "西宁", "银川",
    "乌鲁木齐", "拉萨", "海口", "太原", "石家庄", "南昌", "呼和浩特", "香港", "澳门", "台湾",
}

# 机构后缀：命中就算实体加分（「惠来农商银行」「省疾控中心」这类）
ORG_SUFFIX = ("部", "局", "院", "厅", "署", "委", "办", "中心", "银行", "大学", "学院",
              "公司", "集团", "医院", "法院", "检察院", "政府", "协会", "基金会", "社",
              "报", "台", "俱乐部", "球队", "战队")
# 2026-12-05：身份证里"南博"等简称归一到全称，否则永远不合族
ALIAS = {
    "南博": "南京博物院",
    "博物院": "博物馆",
    "南京博物馆": "南京博物院",
}
MIN_KEY = 2      # 实体键最短字数
MAX_KEY = 8
MAX_SUBJECT = 14  # 主实体最长字数（`中国今年石油消费` 8 字已到边界，长于此的不是实体）
MIN_WORDS = 2    # 至少被这么多个词条共享才算一个事件族
SYNTH_PREFIX = "回采·"      # 回采子事件词条（我们自己造的名字，不参与族键投票）
_RE_SYNTH = re.compile(r"^回采·")   # 统计口径用它排除合成词条（前缀仅作回退，主口径是 synthetic 字段）

DAYS = 7.0

_LAST: dict = {"fams": {}, "why": {}}


def _words(db, days: float = DAYS, min_posts: int = 4) -> list[dict]:
    """近 N 天够格词条：[{word, n, first, last}]（按帖数降序）。

    注意必须用 isinstance 判断：pymongo 的 Database.__getattr__ 会为任意名字
    返回一个 Collection，所以 getattr(db, "db", db) 会拿到 Collection("db")，
    聚合永远为空（踩过）。
    """
    from pymongo.database import Database
    if not isinstance(db, Database):
        db = getattr(db, "db", db)
    hp = db["hot_posts"]
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).timestamp()
    from src.hp_words import words as _hpw
    return [dict(r) for r in _hpw(db, days=days, min_posts=min_posts)]
    rows = list(hp.aggregate([       # 旧实现保留在下面，仅作可读参考（不会被走到）
        {"$match": {"ts": {"$gte": cut}, "synthetic": {"$ne": True},
                    "word": {"$not": _RE_SYNTH}}},
        {"$group": {"_id": "$word", "n": {"$sum": 1},
                    "first": {"$min": "$ts"}, "last": {"$max": "$ts"}}},
        {"$match": {"n": {"$gte": min_posts}}},
        {"$sort": {"n": -1}},
    ]))
    return [{"word": r["_id"], "n": r["n"], "first": r["first"], "last": r["last"]}
            for r in rows if r["_id"]]


def _substrings(w: str):
    w = re.sub(r"\s+", "", w or "")
    for ln in range(min(MAX_KEY, len(w)), MIN_KEY - 1, -1):
        for i in range(len(w) - ln + 1):
            yield w[i:i + ln]


def _entity_bonus(tok: str) -> float:
    """实体加分：地名 / 游戏名 / 机构后缀 → ×1.3，其余 ×1.0。"""
    if tok in CITY_KEYS:
        return 1.3
    try:
        from src.buckets import GAME_NAMES
        if tok in GAME_NAMES:
            return 1.3
    except Exception as e:                      # noqa: BLE001
        from src import safe
        safe.skip(__file__, e)
    if tok.endswith(ORG_SUFFIX):
        return 1.3
    return 1.0


def _why(key: str, ws: list[str], score: float) -> str:
    start = sum(1 for w in ws if w.startswith(key))
    parts = ["出现在 **%d** 个词条里" % len(ws), "%d 次在标题首词" % start, "非角色通称"]
    if key in CITY_KEYS:
        parts.append("地名（按实体加分，不是泛词）")
    elif _entity_bonus(key) > 1.0:
        parts.append("像机构/作品名")
    return "族键依据：%s —— %s（score %.1f）" % (key, "、".join(parts), score)


def family_id(key: str) -> str:
    """族的**稳定标识**：内容寻址（sha1(键)），不随成员增减/序号变化。

    跨领域同做法：Git 的 blob 哈希、GDELT 的 GlobalEventID（分配后不改）、
    DOI、EHR 的 MRN。序号（第 N/M）只用于展示，写在后面并标「当时」。
    """
    import hashlib
    return "f:" + hashlib.sha1(str(key).encode("utf-8")).hexdigest()[:8]


def mine(db, days: float = DAYS, min_posts: int = 4) -> dict[str, list[dict]]:
    """返回 {族键: [词条行]}。

    v2：①角色通称直接排除 ②按主体打分（覆盖 × 首词位置 × 实体加成）
    ③连通分量内只取最高分键（不再「先到先得」）。
    """
    # 回采子事件词条是我们自己命名的（回采·<键>·<实体>·<日期>），
    # 若参与族键投票，会反过来抬高它所属键的覆盖分（自我强化，二阶污染）。
    rows = [r for r in _words(db, days, min_posts)
            if not str(r["word"]).startswith(SYNTH_PREFIX)]
    by_word = {r["word"]: r for r in rows}
    df: dict[str, set] = defaultdict(set)
    ent_of: dict[str, str] = {}     # 词条 → 主实体（v3 才有，legacy 为空）
    if os.environ.get("EF_LEGACY_SUBSTR") == "1":
        for r in rows:
            for s in set(_substrings(r["word"])):
                if s in STOP or s in ROLE_NOUNS or s in GENERIC or s in ACTION_NOUNS:
                    continue
                # 双向：键是类别词的一部分（博物 ⊂ 博物馆）或类别词是键的一部分，都不能当键。
                # 2026-12-05 只判了前一个方向，结果「博物」当上了族键。
                if any(g != s and (g in s or s in g) for g in (GENERIC | ROLE_NOUNS)):
                    continue
                if any(ch.isdigit() for ch in s):
                    continue
                # 英文碎片（iP / vs / PS）没有主体意义：长度 <4 的拉丁串一律不当键
                if len(s) < 4 and any(ord(ch) < 128 for ch in s):
                    continue
                if any(t in s for t in ("的", "了", "是", "在", "和", "与", "个", "次")):
                    continue
                df[s].add(r["word"])
    else:
        # v3（2026-12-10）：族键 = **主实体**（`eventid.entity_norm`），不再切任意子串。
        # 为什么必须换：v2 实测把「纪录片 / 唐钱婷破世界纪录 / 克莱单场14记三分纪录 /
        # 小鹏GX吉尼斯世界纪录 / 中国今年石油消费降幅预计创纪录」并成一族【界纪录】、
        # 「好莱坞对梁杰财遇害集体冷漠」并进【遇害】族 —— 它们共享的只是**类别词**
        # （纪录/遇害），四件事互不相干。反过来真同事件（梁杰财 7 个词条）反而聚不全。
        # 判据的差别不在词形，在**主体是不是同一个**：拿实体当键，泛词当不了键，
        # 不相干的事自然各成一族（族大小 1 → 不出段，比错并更诚实）。
        for r in rows:
            try:
                _e = _EID.entity_norm(r["word"])
            except Exception as e:              # noqa: BLE001
                _safe.skip("eventfamily.py:mine/entity_norm", e)
                continue
            if not _e or len(_e) < MIN_KEY or len(_e) > MAX_SUBJECT:
                continue
            if _e in STOP or _e in ROLE_NOUNS or _e in GENERIC or _e in ACTION_NOUNS:
                continue
            if any(g != _e and (g in _e or _e in g) for g in (GENERIC | ROLE_NOUNS)):
                continue
            if any(ch.isdigit() for ch in _e):
                continue
            df[_e].add(r["word"])
            ent_of[r["word"]] = _e

    score: dict[str, float] = {}
    for tok, ws in df.items():
        if len(ws) < MIN_WORDS:
            _t = sum(int(by_word[x].get("n") or 0) for x in ws if x in by_word)
            if not (len(ws) >= 2 and _t >= TOPIC_MIN_POSTS):
                continue
        start = sum(1 for w in ws if w.startswith(tok)) / max(1, len(ws))
        _tot = sum(int(by_word[x].get("n") or 0) for x in ws if x in by_word)
        _vol = 0.5 * __import__("math").log1p(_tot)
        score[tok] = (len(ws) + _vol) * (1.0 + 0.6 * start) * _entity_bonus(tok)

    # 每个词条只认**一个**键：它包含的 token 里 score 最高的那个。
    # 不做连通分量——2026-12-05 试过并查集闭包，1,463 个词条被「之夜/白小」这类
    # 桥 token 连成 1,229 个词的巨族（族键还挂到了「厉娜」上）。星形分配可预测。
    assign: dict[str, str] = {}
    for w in by_word:
        best = None
        for tok in df:
            if tok not in w and ent_of.get(w) != tok:
                continue
            if len(df[tok]) < MIN_WORDS:
                # 主题级键：词条少但体量大（币圈：2 个词条 / 171 帖）也要能当键
                _tot = sum(int(by_word[x].get("n") or 0) for x in df[tok] if x in by_word)
                if not (len(df[tok]) >= 2 and _tot >= TOPIC_MIN_POSTS):
                    continue
            # 地名只有在「这一族的词条都以它开头」时才算主体；
            # 否则它是事发地，不是事件（反例：南京博物院…被并进「南京大屠杀」族）。
            if tok in CITY_KEYS and not all(x.startswith(tok) for x in df[tok]):
                continue
            if best is None or score.get(tok, 0.0) > score.get(best, 0.0):
                best = tok
        if best:
            assign[w] = best

    # 键截断修正：单字/双字片段常因覆盖相同而胜出（「黄仁」33 vs「黄仁勋」33）。
    # 规则：若存在更长的 token t，使 df[t] == df[key]，取最长的那个。
    try:
        _longer: dict[str, str] = {}
        for tok in list(df):
            for t in df:
                if (len(t) > len(tok) and tok in t
                        and len(df[tok] & df[t]) >= COVER_MIN * len(df[tok])):
                    _longer[tok] = max(_longer.get(tok, ""), t, key=len)
        if _longer:
            _new_assign = {w: _longer.get(k, k) for w, k in assign.items()}
            assign = _new_assign
    except Exception as e:                     # noqa: BLE001
        from src import safe
        safe.skip(__file__, e)

    fams: dict[str, list[dict]] = {}
    why: dict[str, str] = {}
    for w, tok in assign.items():
        fams.setdefault(tok, []).append(by_word[w])
    # 族内按发布时间排序（family_of 里还要再排，这里保持一致）
    for tok in list(fams):
        ws = fams[tok]
        if len(ws) < MIN_WORDS:
            # 主题级族：词条太少但体量大（币圈继续崩盘 163 帖 + 币圈爆仓带崩美股 8 帖），
            # 删掉会让读者以为「没有前情」。规则：≥2 个词条且合计 ≥TOPIC_MIN_POSTS。
            tot = sum(int(r.get("n") or 0) for r in ws)
            if len(ws) >= 2 and tot >= TOPIC_MIN_POSTS:
                fams[tok] = sorted(ws, key=lambda r: r["first"] or 0)
                why[tok] = ("主题级族：只有 %d 个词条（＜%d），但合计 %d 帖，"
                            "按主题聚而不是按事件聚" % (len(ws), MIN_WORDS, tot))
                continue
            del fams[tok]
            continue
        fams[tok] = sorted(ws, key=lambda r: r["first"] or 0)
        why[tok] = _why(tok, [r["word"] for r in fams[tok]], score.get(tok, 0.0))

    # 品牌键细化：品牌 + 产品/部件才是一个「事件」
    try:
        from collections import Counter as _C
        for tok in list(fams):
            if tok not in BRANDS or len(fams[tok]) < 2:
                continue
            words = [r["word"] for r in fams[tok]]
            cnt = _C()
            for w in words:
                for s2 in _substrings(w):
                    if s2 == tok or len(s2) < 2 or len(s2) > 5:
                        continue
                    if s2 in STOP or s2 in ROLE_NOUNS or s2 in GENERIC or s2 in ACTION_NOUNS:
                        continue
                    if any(ch.isdigit() for ch in s2) or any(ch in s2 for ch in "的了是在和与个次"):
                        continue
                    cnt[s2] += 1
            hit = [(c, s2) for s2, c in cnt.items() if c >= 2]
            if not hit:
                why[tok] = (why.get(tok) or "") + ("｜**主体级**：路名/地名，同一条路上有多起事故，"
                                                   "这一族只表示「同一路段」，不表示同一件事"
                                                   if tok in ROAD_KEYS else
                                                   "｜主体级：品牌没配上产品/部件，这一族只能按主体聚")
                continue
            c, sub = max(hit, key=lambda x: (x[0], len(x[1])))
            for t2 in list(cnt):
                if len(t2) > len(sub) and sub in t2 and cnt.get(t2, 0) >= max(2, c - 1):
                    sub = t2
            # 子键不能把品牌名再包进来（出现过「小米·小米充电桩」）
            if tok in sub:
                sub = sub.replace(tok, "") or sub
            with_sub = [r for r in fams[tok] if sub in r["word"]]
            rest = [r for r in fams[tok] if sub not in r["word"]]
            if len(with_sub) >= 2:
                newk = "%s·%s" % (tok, sub)
                fams[newk] = sorted(with_sub, key=lambda r: r["first"] or 0)
                why[newk] = "品牌+产品/部件：%s（原主体键「%s」会把不同事件并在一起）" % (newk, tok)
            if len(rest) >= MIN_WORDS:
                fams[tok] = rest
            else:
                fams.pop(tok, None)
                why.pop(tok, None)
    except Exception as e:                     # noqa: BLE001
        from src import safe
        safe.skip(__file__, e)
    # 话题族（补充族，不抢主族）：同一话题下的多个词条也归一族，供「前情」使用
    for _tk in TOPIC_KEYS:
        _ws = [r for r in rows if _tk in r["word"]]
        if len(_ws) >= 2 and _tk not in fams:
            fams[_tk] = sorted(_ws, key=lambda r: r["first"] or 0)
            why[_tk] = ("话题族：%d 个词条都含「%s」（合计 %d 帖）——"
                        "这是同一话题下的多件事，不是同一件事"
                        % (len(_ws), _tk, sum(int(r.get("n") or 0) for r in _ws)))
    _LAST["fams"], _LAST["why"] = fams, why
    return fams


def _n_synth(db, key: str, days: float = DAYS) -> int:
    """族内有多少个词条是我们回采补的（不是平台热搜词条）。"""
    from pymongo.database import Database
    if not isinstance(db, Database):
        db = getattr(db, "db", db)
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).timestamp()
    try:
        return len([w for w in db["hot_posts"].distinct(
            "word", {"synthetic": True, "ts": {"$gte": cut},
                     "word": {"$regex": "^回采·" + re.escape(key)}})])
    except Exception as e:                      # noqa: BLE001
        from src import safe
        safe.skip(__file__, e)
        return 0


def _family_rows(db, key: str, days: float, min_posts: int) -> list[dict]:
    """族内全部词条（热搜词条 + 回采子事件），按首次出现时间排序。"""
    fams = mine(db, days, min_posts)
    rows = list(fams.get(key) or [])
    try:
        _hp = db.client["monitor"]["hot_posts"] if hasattr(db, "client") else db["hot_posts"]
        for d in _hp.aggregate([
                {"$match": {"word": {"$regex": "^回采·%s·" % re.escape(key)}}},
                {"$group": {"_id": "$word", "n": {"$sum": 1},
                            "first": {"$min": "$when_ts"}}}]):
            if d["_id"] not in {r["word"] for r in rows}:
                rows.append({"word": d["_id"], "n": d.get("n") or 0,
                             "first": d.get("first") or 0, "n_uids": d.get("n") or 0})
    except Exception as e:                     # noqa: BLE001
        print("  [family] 回采词条并入失败：%r" % (e,))
        _safe.skip('eventfamily.py:391', e)
    return sorted(rows, key=lambda r: r["first"] or 0)


def family_of(db, word: str, days: float = DAYS, min_posts: int = 4):
    """某个词条属于哪个事件族 → (key, 序号, 总数, 前序词条列表, 键依据)。"""
    _LAST["db"] = db                      # lines() 要用它统计回采条数
    # 回采子事件词条（`回采·<键>·<实体>·<MM-DD>`）自带族键，直接按名字归属，
    # 不必再靠 n-gram 猜（2026-12-06：实测这类词条常常聚不出族）。
    if word.startswith("回采·"):
        _parts = word.split("·")
        if len(_parts) >= 3 and _parts[1]:
            _k = _parts[1]
            _rows = _family_rows(db, _k, days, min_posts)
            if _rows:
                _idx = next((i for i, r in enumerate(_rows) if r["word"] == word), None)
                if _idx is not None:
                    return (_k, _idx + 1, len(_rows), _rows[:_idx],
                            _LAST["why"].get(_k, "词条名自带族键（回采子事件）"))

    fams = mine(db, days, min_posts)
    best = None
    for key, rows in fams.items():
        if word not in {r["word"] for r in rows}:
            continue
        if best is None or len(rows) > len(best[1]):
            best = (key, rows)
    if not best:
        return None
    key, rows = best
    # 回采补出来的词条（`回采·<键>·<MM-DD>`）也算族成员 —— 它们是「实体回采」找到的
    # 前情（scripts/family_backfill.py），不来自热搜榜，但同样属于这件事。
    try:
        _hp = db.client["monitor"]["hot_posts"] if hasattr(db, "client") else db["hot_posts"]
        for d in _hp.aggregate([
                {"$match": {"word": {"$regex": "^回采·%s·" % re.escape(key)}}},
                {"$group": {"_id": "$word", "n": {"$sum": 1},
                            "first": {"$min": "$when_ts"}}}]):
            rows.append({"word": d["_id"], "n": d.get("n") or 0,
                         "first": d.get("first") or 0,
                         "n_uids": d.get("n") or 0})
    except Exception as e:                     # noqa: BLE001
        print("  [family] 回采词条并入失败：%r" % (e,))
        _safe.skip('eventfamily.py:433', e)
    rows = sorted(rows, key=lambda r: r["first"] or 0)
    idx = next((i for i, r in enumerate(rows) if r["word"] == word), None)
    if idx is None:
        return None
    return key, idx + 1, len(rows), rows[:idx], _LAST["why"].get(key, "")


def lines(fam, word: str) -> list[str]:
    """卡上三行：属于哪个事件族 + 前情 + 键依据（可反驳）。"""
    if not fam:
        return []
    key, idx, total, prev = fam[0], fam[1], fam[2], fam[3]
    n_syn = 0
    try:
        n_syn = _n_synth(_LAST.get("db"), key) if _LAST.get("db") is not None else 0
    except Exception:                           # noqa: BLE001
        n_syn = 0
    _tag = "（含回采 %d 个）" % n_syn if n_syn else ""
    _fid = family_id(key)
    out = ["> 事件族【%s】（`%s`）当时第 **%d / %d** 个词条%s —— 这条不算独立的事，"
           "是同一件事的第 %d 次上热搜；序号会随后续词条变化，**族标识不变**"
           % (key, _fid, idx, total, _tag, idx)]
    if prev:
        tail = prev[-3:]
        _parts2 = []
        for r in tail:
            _mk = "（回采）" if str(r["word"]).startswith(SYNTH_PREFIX) else ""
            _parts2.append("%s（%d 帖）%s" % (r["word"][:18], r["n"], _mk))
        out.append("> 前情：%s%s" % (" → ".join(_parts2),
                                     "　※ 标「回采」的是我们按实体补搜的，不是平台热搜词条" if any(
                                         str(r["word"]).startswith(SYNTH_PREFIX) for r in tail) else ""))
    else:
        out.append("> 前情：这是该事件族的**第一个**词条（往后还会有后续）")
    why = fam[4] if len(fam) > 4 else ""
    if why:
        out.append("> %s。若你认为这不是同一件事，报这个词条，我加反例。" % why)
    return out


def fmt_word(r: dict) -> str:
    t = dt.datetime.fromtimestamp(r["first"], dt.timezone(dt.timedelta(hours=8)))
    return "%s  %-26s %5d 帖" % (t.strftime("%m-%d %H:%M"), r["word"][:26], r["n"])
