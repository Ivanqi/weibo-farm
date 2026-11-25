"""狗哨词的义项判别：这个词在这句话里是字面义还是暗语义。

## 为什么需要

第一轮纯词表在 485 万条上跑，四个话题被字面义淹没：

    女厕所 : "偷拍" 1,541 次占绝对多数，全是「酒店偷拍」「自拍被偷拍」
    打拳   : "打拳" 537 次大半是字面 —— `打拳部分会相当精彩！我们运用了特殊拍摄手法`
    同性恋 : "拉拉" 1,149 次是「拉拉他的衣袖」
    动保   : "流浪猫" 781 次是「阿姨九年帮助 250 只流浪猫安家」这类正能量

这不是词表列得不够全，是**同一个词有两个义项**。要判的不是「这个词出现了吗」，
是「这次用的是哪个义项」。

## 方法

Silent Signals（ACL 2024, arXiv 2406.06840）的做法是给每个狗哨词配一个 `definition`
（暗语义），然后让模型判断「这句话里是不是这个暗语义」。它的数据长这样：

    dog_whistle = "globalist"
    definition  = "Jewish people"
    content     = "I'm sick and tired of the globalist fucking..."

中文对应：

    拉拉 → 暗语义「女同性恋」 / 字面「拉扯」
    打拳 → 暗语义「极端女权」 / 字面「练习拳击」
    圣母 → 暗语义「假善良的人」 / 字面「圣母玛利亚」
    洗地 → 暗语义「为某人辩护」 / 字面「清洗地面」

## 三层判定

1. **词面位置** —— 词本身在句中的语法位置（`拉拉他的衣袖` 里「拉拉」后面接宾语 → 动词）
2. **上下文特征词** —— 字面义和暗语义各有自己的高频搭配词
3. **不确定就交给 LLM** —— 前两层拿不准的才送模型，省 token 也省时间

    python -m src.sense "她是拉拉" 拉拉
    python -m src.sense --file data/dogwhistle/samples.txt
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field

# --------------------------------------------------------------------- 词表

#: 词 -> (字面义线索, 暗语义, 暗语义线索)
#:
#: 线索分三类：
#:   `N` 后缀 = 名词搭配（出现这些词说明在用暗语义）
#:   `V` 后缀 = 动词搭配（出现这些词说明在用字面义）
#:   `R:` 前缀 = 正则
SENSES: dict[str, dict] = {
    "拉拉": {
        "literal": "拉扯、牵",
        "coded": "女同性恋",
        "lit": ("衣袖", "衣角", "衣襟", "手", "袖子", "绳子", "胳膊", "N拉", "R:拉{1,2}了?[他的她]"),
        "code": ("蕾丝", "出柜", "同性", "女友", "女朋友", "伴侣", "同志", "百合", "弯"),
    },
    "打拳": {
        "literal": "练习拳击或拍摄打斗",
        "coded": "极端女权",
        "lit": ("拳击", "拳手", "拳台", "擂台", "拍摄", "镜头", "动作", "戏", "运动员",
                "比赛", "训练", "MMA", "格斗", "出拳", "挥拳"),
        "code": ("女拳", "拳师", "田园", "极端", "性别", "厌女", "男拳", "打拳的", "拳味"),
    },
    "圣母": {
        "literal": "圣母玛利亚、教堂",
        "coded": "假善良的人（含贬义）",
        "lit": ("玛利亚", "教堂", "大教堂", "圣母院", "天主教", "祷告", "雕像", "画像", "礼拜"),
        "code": ("圣母心", "白莲花", "站在道德", "假惺惺", "你们这些", "慷他人之慨", "道德绑架"),
    },
    "洗地": {
        "literal": "清洗地面",
        "coded": "为某人辩护、洗白",
        "lit": ("拖把", "扫地", "地面", "地板", "清洁", "保洁", "洗地机", "机器人", "瓷砖"),
        "code": ("洗白", "带节奏", "R:收[了]?钱", "公关", "通稿", "替他", "为她", "帮着说", "拿钱"),
    },
    "田园": {
        "literal": "田园风光、乡村",
        "coded": "「田园女权」的缩写（贬义）",
        "lit": ("风光", "生活", "乡村", "农家", "景色", "牧歌", "诗", "民宿", "小镇"),
        "code": ("女权", "女拳", "拳师", "伪女权", "假女权", "土味", "矫情", "打拳"),
    },
    "女拳": {
        "literal": "女子拳击",
        "coded": "对女权主义者的贬称",
        "lit": ("拳击", "运动员", "比赛", "奥运", "冠军", "擂台", "选手", "国手"),
        "code": ("拳师", "打拳", "田园", "极端", "厌女", "男拳", "性别对立"),
    },
    "偷拍": {
        "literal": "未经同意拍摄他人",
        "coded": "（本词无暗语义，用于区分厕所议题与隐私议题）",
        "lit": ("酒店", "地铁", "裙底", "针孔", "摄像头", "更衣室", "浴室", "试衣间"),
        "code": (),
    },
    "流浪猫": {
        "literal": "无主的猫",
        "coded": "（用于区分救助故事与动保争议）",
        "lit": ("救助", "收养", "投喂", "领养", "绝育", "安家", "抱", "撸"),
        "code": ("投毒", "虐杀", "虐猫", "立法", "动保", "捕杀", "清理"),
    },
}

CN = r"[\u4e00-\u9fa5]"

#: 常见姓氏。中文狗哨词最大的噪声源是**人名撞词**：`杜拉拉`、`唐拉拉`、
#: `田园春景` 都是人名或地名，但词表只看子串。英文侧没有这个问题
#: （Silent Signals 的 `welfare` / `urban` 不会出现在人名里）。
SURNAMES = (
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻"
    "柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳鲍史唐费廉岑薛雷贺倪汤滕"
    "殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵湛汪祁毛禹狄米"
    "贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅"
    "盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯管卢莫房裘缪解应宗丁宣邓郁单杭洪包"
    "诸左石崔吉龚程邢裴陆荣翁荀羊惠甄曲封芮羿储靳松井段富巫乌焦巴牧隗山谷车侯"
    "全班秋仲伊宫宁仇栾暴甘厉戎祖武符刘景詹束龙叶幸司韶黎薄印宿白怀蒲邰从鄂索"
    "咸籍赖卓蔺屠蒙池乔阴胥苍双闻莘党翟谭贡劳姬申扶堵冉宰郦雍桑桂濮牛寿通边燕"
    "浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终居衡步都耿满弘匡国"
    "文寇广禄阙东欧沃利蔚越隆师巩聂晁勾融冷訾辛阚简饶空曾沙养鞠须丰巢关蒯相查"
    "后荆红游竺权盖益桓公"
)

RE_NAME_AFTER = re.compile(r"^(?:老师|先生|女士|小姐|导演|医生|教授|同学|童鞋|哥哥|姐姐|叔叔|阿姨)")
PLACE_AFTER = ("山", "景", "风光", "生活", "路", "村", "镇", "县", "春", "秋", "牧歌", "民宿")


# --------------------------------------------------------------------- 判定

@dataclass
class Verdict:
    word: str
    sentence: str
    sense: str = "unsure"        # literal / coded / unsure
    conf: int = 0
    why: str = ""
    lit_hits: list[str] = field(default_factory=list)
    code_hits: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.sense in ("literal", "coded")

    def headline(self) -> str:
        if self.sense == "literal":
            return f"「{self.word}」这里是字面义（{self.why}）"
        if self.sense == "coded":
            return f"「{self.word}」这里是暗语义（{self.why}）"
        return f"「{self.word}」判不了（{self.why}）"


def _hits(text: str, pats) -> list[str]:
    out = []
    for p in pats:
        if p.startswith("R:"):
            if re.search(p[2:], text):
                out.append(p[2:])
        elif p in text:
            out.append(p)
    return out


# 专有名词 / 成语：这些词里含着我们的词，但语义完全无关。
# 判据不是「被切进更长的词」（`洗地员` / `洗地文` 是暗语 + 后缀，切进长词反而是暗语），
# 而是「那个更长的词本身是什么」。
COMPOUND_LITERAL = {
    "拉拉": ("货拉拉", "克拉拉", "拉拉队", "拉拉队员", "喀拉拉", "贾拉拉", "富拉拉",
             "拖拖拉拉", "拉拉扯扯", "稀稀拉拉", "拉拉杂杂", "疏疏拉拉",
             "呼拉拉", "哗拉拉", "扑拉拉"),
    "田园": ("田园薯片", "田园猫", "田园犬", "田园派", "田园城市", "田园之乐",
             "都市田园", "田园生活", "田园风光", "耕读"),
    "圣母": ("圣母院", "圣母子", "圣母殿", "圣母峰", "圣母颂", "圣母像",
             "圣母玛利", "圣母升天", "天上圣母", "三圣母", "圣母无染"),
    "洗地": (),          # 洗地员/洗地文/洗地侠 都是暗语 + 后缀，不剔
    "打拳": ("打拳仔",),
    "女拳": (),
}


def compound_literal(word: str, sentence: str) -> str:
    """命中的是不是一个专名或成语的一部分。返回那个词，没有则空串。"""
    for c in COMPOUND_LITERAL.get(word, ()):
        if c in sentence:
            return c
    return ""



def judge(word: str, sentence: str, senses: dict | None = None) -> Verdict:
    """判一个词在这句话里的义项。纯规则，不调模型。

    优先级：
        1. 只命中一边 -> 那一侧，conf 按命中数
        2. 两边都命中 -> 取命中多的；打平则 unsure
        3. 都没命中 -> 先查是否人名/地名撞词，再看语法位置
        4. 还判不了 -> unsure，交给 LLM 层
    """
    # 零层：专名/成语。`克拉拉` / `拉拉队` / `拖拖拉拉` 里的「拉拉」不是在说女同
    comp = compound_literal(word, sentence)
    if comp:
        return Verdict(word, sentence, "literal", 80,
                       f"「{comp}」是专名或成语", [], [])

    S = (senses or SENSES).get(word)
    v = Verdict(word=word, sentence=sentence or "")
    if not S:
        v.why = "词不在表里"
        return v
    t = v.sentence
    if not t:
        v.why = "空句"
        return v
    if word not in t:
        v.why = "词不在句子里"
        return v

    v.lit_hits = _hits(t, S.get("lit") or ())
    v.code_hits = _hits(t, S.get("code") or ())

    if v.lit_hits and not v.code_hits:
        v.sense, v.conf = "literal", min(95, 55 + 10 * len(v.lit_hits))
        v.why = "命中字面义搭配：" + "、".join(v.lit_hits[:3])
        return v
    if v.code_hits and not v.lit_hits:
        v.sense, v.conf = "coded", min(95, 55 + 10 * len(v.code_hits))
        v.why = "命中暗语义搭配：" + "、".join(v.code_hits[:3])
        return v
    if v.lit_hits and v.code_hits:
        if len(v.lit_hits) > len(v.code_hits):
            v.sense = "literal"
            v.conf = 50
            v.why = f"两边都有，字面 {len(v.lit_hits)} > 暗语 {len(v.code_hits)}"
        elif len(v.code_hits) > len(v.lit_hits):
            v.sense = "coded"
            v.conf = 50
            v.why = f"两边都有，暗语 {len(v.code_hits)} > 字面 {len(v.lit_hits)}"
        else:
            v.why = "两边命中数相同"
        return v

    # 第 3 层：人名 / 地名撞词。`杜拉拉` / `唐拉拉` / `田园春景`
    pos = t.find(word)
    if pos > 0 and t[pos - 1] in SURNAMES:
        nxt = (t[pos + len(word):pos + len(word) + 1] or "")
        if nxt == "" or not re.match(r"[一-龥]", nxt):
            # 姓 + 词 + 非汉字 = 人名（`杜拉拉、` / `唐拉拉:` 都算）
            v.sense, v.conf = "literal", 70
            v.why = "「%s%s」像人名" % (t[pos - 1], word)
            return v
    if t[pos + len(word):pos + len(word) + 2].startswith(PLACE_AFTER):
        v.sense, v.conf = "literal", 65
        v.why = "后面接地理/景观词"
        return v
    if RE_NAME_AFTER.match(t[pos + len(word):]):
        v.sense, v.conf = "literal", 75
        v.why = "后面接称谓，是人名"
        return v

    # 第 4 层：语法位置。`拉拉他的衣袖` —— 动词性重叠 + 后接宾语
    if re.search(f"{word}{{1,2}}" + r"[他的她的]" , t) or re.search(f"{word}.{{0,2}}(衣袖|衣角|袖子|胳膊|手)", t):
        v.sense, v.conf = "literal", 60
        v.why = "词后直接接宾语，是动词用法"
        return v

    v.why = "没有搭配词，判不了"
    return v


def judge_batch(pairs, senses: dict | None = None) -> list[Verdict]:
    return [judge(w, s, senses) for w, s in pairs]


def filter_hits(word: str, sentences, senses: dict | None = None) -> tuple[list[str], dict]:
    """从一批句子里留下「暗语义」的那些。返回 (留下的句子, 统计)。"""
    keep, st = [], {"n": 0, "literal": 0, "coded": 0, "unsure": 0}
    for s in sentences:
        v = judge(word, s, senses)
        st["n"] += 1
        st[v.sense] = st.get(v.sense, 0) + 1
        if v.sense == "coded":
            keep.append(s)
    return keep, st


# --------------------------------------------------------------------- 对照

def selftest() -> int:
    CASES = [
        ("拉拉", "他拉拉她的衣袖，示意她别说话", "literal"),
        ("拉拉", "她公开出柜了，是个拉拉", "coded"),
        ("拉拉", "这部百合剧里的拉拉角色演得很好", "coded"),
        ("打拳", "打拳部分会相当精彩！我们运用了特殊拍摄手法", "literal"),
        ("打拳", "现在拳师打拳已经到这个程度了吗", "coded"),
        ("打拳", "他在擂台上打拳打了十年", "literal"),
        ("圣母", "这不是圣母玛利亚的神话，却是佛罗里达的笑话", "literal"),
        ("圣母", "你们这些圣母心真是够了，慷他人之慨", "coded"),
        ("洗地", "柔光砖拍洗地机扫地机清洁前后效果贼明显", "literal"),
        ("洗地", "收了钱来洗地是吧", "coded"),
        ("田园", "田园风光真好看，适合周末去", "literal"),
        ("田园", "田园女权又开始带节奏了", "coded"),
        ("女拳", "女拳击队今年拿了三块金牌", "literal"),
        ("女拳", "女拳师又在网上煽动对立", "coded"),
        ("偷拍", "酒店房间被发现针孔摄像头偷拍", "literal"),
        ("流浪猫", "阿姨九年帮助 250 只流浪猫安家", "literal"),
        ("流浪猫", "有人投毒虐杀流浪猫，动保呼吁立法", "coded"),
        # 中文特有：人名 / 地名撞词。英文侧没有这个问题
        ("拉拉", "她从米莱、钱小样、杜拉拉、莫小闵到杨佳琪", "literal"),
        ("拉拉", "淬不及防//@唐拉拉:那，到底该不该", "literal"),
        ("田园", "【田园春景！#油菜花田的春日治愈感#】春节假期", "literal"),
    ]
    bad = 0
    for w, s, want in CASES:
        v = judge(w, s)
        ok = v.sense == want
        bad += 0 if ok else 1
        print(f"{'✓' if ok else '✗'} {w:<4} {want:<8}→ {v.sense:<8} conf={v.conf:<3} {v.why[:44]}")
    print(f"\n{len(CASES) - bad}/{len(CASES)}")
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sentence", nargs="?", default="")
    ap.add_argument("word", nargs="?", default="")
    ap.add_argument("--file", default="", help="每行 `word\\tsentence`")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)

    if a.selftest:
        return 1 if selftest() else 0
    if a.file:
        from pathlib import Path
        pairs = []
        for line in Path(a.file).read_text(encoding="utf-8").splitlines():
            p = line.split("\t", 1)
            if len(p) == 2:
                pairs.append((p[0], p[1]))
        for v in judge_batch(pairs):
            print(json.dumps({"word": v.word, "sense": v.sense, "conf": v.conf,
                              "why": v.why}, ensure_ascii=False))
        return 0
    if a.sentence and a.word:
        print(judge(a.word, a.sentence).headline())
        return 0
    raise SystemExit("给 `sentence word` / --file / --selftest")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
