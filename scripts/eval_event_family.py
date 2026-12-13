"""事件族聚类的**验收**：手标 gold + 精确率/召回率（零请求）。

为什么必须先有它：事件族改过三代口径（任意子串 → 主实体 → 帖级共现），
每次都能找到「这张卡看起来对了」的证据，但没有一次能量出好坏 ——
换口径时无法判断是变好还是只是变了。这里是唯一的量尺。

判分方式（检索式，不是分区式）：
  对每个事件取「帖数最多」的那个成员作锚 → 看锚所在族里装了什么。
  召回 = 族里含有多少 gold 成员 / gold 全部成员
  混入 = 族里有多少条**不在 gold 里**（会连同词一起打出来，人工看是不是真错）
注意：混入不一定是错的（gold 只标了我能确认的），所以它叫「混入」不叫「错」。

用法：
    "$PY" -m scripts.eval_event_family --days 3
    "$PY" -m scripts.eval_event_family --days 3 --dump data/vet/event_gold.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.mongo_store import MongoStore, as_db, default_db, default_uri
from src import eventfamily as EF

GOLD: dict[str, list[str]] = {
    "霍启山娜然婚礼": [
        "霍启山娜然接吻霍启刚郭晶晶表情", "霍家三个不同国籍的儿媳同框", "霍启山亲吻娜然",
        "霍启仁老婆腹部隆起疑怀孕", "霍启山娜然中式婚纱照", "霍启山娜然给霍启刚郭晶晶敬茶",
        "霍启山娜然听到霍启刚催生的反应", "霍启刚为霍启山娜然婚礼迎宾", "何猷君妈妈现身霍启山娜然婚礼",
        "何超琼陪着霍家站在酒店门口迎接宾客", "何超琼出席霍启山娜然婚礼酒会",
        "李嘉欣许晋亨出席霍启山娜然婚礼", "霍启山娜然婚礼嘉宾", "霍启山娜然婚纱照公开",
        "霍启山娜然婚礼上的郭晶晶", "霍启山娜然婚礼", "霍启山娜然婚礼酒会",
        "霍启刚酒店门口亲自迎接李家超",
    ],
    "梁杰财案": [
        "梁杰财案13岁嫌疑人首次发声", "特朗普质问梁杰财案肇事者家属", "千万美元捐款不属于梁杰财遗产",
        "梁杰财儿子将赴美参加葬礼", "梁杰财表弟回应成立基金会", "梁杰财儿子不会出席追思会",
        "梁杰财案庭外黑人妇女抱怨生存环境", "特朗普就梁杰财案致电中方", "梁杰财儿子姐姐等亲属抵达纽约",
        "梁杰财儿子赴美前仍不知父亲死讯", "梁杰财的妻子没在广东", "全球多地抗议梁杰财案",
    ],
    "莎头混双夺冠": [
        "莎头组合首次夺得WTT总决赛混双冠军", "莎头夺冠场内球迷用灯海庆祝", "莎头混双夺冠采访",
        "莎头混双夺冠弥补遗憾", "莎头组合混双夺冠自拍", "莎头组合复盘夺冠", "邓亚萍祝贺莎头混双夺冠",
        "王楚钦孙颖莎WTT总决赛混双夺冠", "孙颖莎王楚钦冠军奖杯自拍", "王楚钦孙颖莎颁奖笑料不断",
        "刘诗雯谈王楚钦孙颖莎混双夺冠", "王楚钦孙颖莎混双赛场精彩瞬间",
    ],
    "云初令开播": [
        "云初令", "云初令男女主现状", "虞书欣云初令9744险胜云之羽", "云初令里演技最好的就是她",
        "云初令直播", "云初令微博追剧团", "云初令爱奇艺热度破9500", "虞书欣云初令伴手礼",
        "云初令首日播放量不如灿如繁星", "虞书欣爆料云初令吻戏", "云初令令人上头观后感",
        "虞书欣云初令开播海报", "虞书欣云初令百指破4万", "虞书欣云初令演技爆发",
    ],
    "国家公祭日": [
        "国家公祭日", "今年国家公祭仪式没有幸存者到场", "国家公祭仪式", "国家公祭",
        "南京大屠杀死难者国家公祭日", "国家公祭日勿忘历史吾辈自强", "南京大屠杀",
        "南京下半旗", "南京为30余万遇难同胞下半旗", "南京大屠杀惨案89周年",
        "为30多万南京大屠杀死难者默哀", "南京大屠杀每12秒一人殒命",
    ],
    "四六级考试": [
        "六级", "六级答案", "六级作文 没看懂", "六级预测", "六级作文",
        "六级作文 轻轻松松写跑题", "六级段落匹配", "六级听力", "六级阅读",
        "六级考后估分能过吗", "怎样评价今年四六级", "六级作文proficiency",
        "四级翻译", "四级答案", "四级作文", "四级", "四级听力",
        "四级段落匹配 难绷", "四级 催婚", "四级翻译 新郎新娘",
    ],
    "张萌鱼生肝吸虫": [
        "张萌吃鱼生感染肝吸虫", "孟子义带张萌吃的鱼生", "什么是肝吸虫", "淡水鱼生 肝吸虫",
        "肝吸虫成虫可存活20至30年", "三甲医生回应张萌吃鱼生感染肝吸虫", "生腌 肝吸虫",
        "张萌回应孟子义身体状况", "广东鱼生 淡水鱼",
    ],
    "茶百道苹果糖": [
        "网友喊话茶百道下架苹果糖", "爱吃苹果糖的人天塌了", "茶百道出苹果糖引争议",
        "第一个反对奶茶店苹果糖的人真好", "茶百道员工说做苹果糖近5小时", "奶茶店 苹果糖",
        "苹果糖不就是糖葫芦", "继超长蛋挞之后奶油苹果糖又走红", "苹果糖其实就是苹果裹上糖浆",
        "苹果糖爆火背后的原因", "苹果糖热销店员也希望下架", "茶百道仍置顶苹果糖宣发",
        "多家奶茶店回应上架苹果糖", "茶百道员工好多加班到凌晨",
    ],
    "烟台科技学院师生互扇": [
        "烟台科技学院师生互扇处理结果", "学生老师互扇巴掌因学生玩手游引起", "互扇事件教师称吃不下睡不着",
        "辞退互扇耳光老师舆论为何不买账", "师生互扇事件舆论为何一边倒", "互扇事件老师担心舆论影响学生前途",
        "互扇巴掌老师说承受巨大压力", "互扇事件教师对学校公布其姓名不适", "互扇事件老师身心疲惫",
        "师生互扇原视频老师先动手", "互扇事件学生向老师鞠躬道歉", "互扇事件老师称还遭学生掐脖子",
        "互扇事件后老师还敢管吗", "师生互扇遭解聘别让老师不敢再管", "烟台科技学院师生已互相道歉",
    ],
    "近十年真爆剧": [
        "近十年真爆剧仅15部", "十年真爆剧没有现偶", "网友总结近十年真爆剧",
        "亲爱的热爱的不算爆剧吗", "近十年真爆剧仅15部引争议",
    ],
    "充电宝新规": ["坐飞机带充电宝要求再升级", "充电宝 新国标"],
    "小米18发布会": [
        "小米发布会", "小米18起售价5499元", "小米18首销销量远超上代", "小米18首发不冲了",
        "小米18首发评测", "小米18的512版本补货", "小米18对比荣耀Magic9", "小米18首销含金量",
        "小米手表6", "小米18定价4999做不到", "小米18国补到手价4999元", "小米18首发冲不冲",
        "雷军问要不要换小米18碎冰紫",
    ],
    "小米SU7智驾撞车": [
        "门店回应小米SU7智驾实线变道撞车", "小米SU7智驾变道撞车 门店回应",
        "小米SU7被指智驾实线变道撞货车", "律师回应小米SU7被指智驾撞车",
        "小米SU7智驾撞货车车主称无预警",
    ],
    "王嘉尔演唱会取消": [
        "王嘉尔演唱会取消", "王嘉尔突发身体不适", "王嘉尔演唱会突发身体不适",
        "王嘉尔演唱会取消粉丝现状", "王嘉尔团队鞠躬道歉",
    ],
    "金价大跌": [
        "金价60多年来罕见大跌", "金价明年会涨吗", "金价又魔幻了", "金价跌到多少能抄底",
        "金价仍有10%下降空间", "金价跌破3650", "金价跌了杭州水贝人从众", "老板预测金价年内稳升年后大涨",
    ],
    "许飞王牌事件": [
        "许飞承认王牌事件自己有主动性", "尚雯婕回应王牌事件", "许飞谈质问尚雯婕曾遭舆论审判",
        "许飞每件事都忘了每件事都承认", "何炅目送许飞离开又接她回家",
    ],
    "谷江山已婚": [
        "曝谷江山已婚", "怼子回应和谷江山结婚", "谷江山宣布结婚", "谷江山发文道歉",
        "谷江山结婚为啥会引起这么大轰动", "谷江山隐婚养女友粉遭反噬", "谷江山将向公安机关报案",
        "谷江山 怼子", "谷江山称感到震惊和不知所措", "谷江山方已固定证据",
        "谷江山曾称结婚肯定要能对得起对方",
    ],
    "喜人3玩梗防弹争议": [
        "喜人3玩梗防弹少年团引争议", "喜人3玩梗争议与笑点", "防弹少年团这样上喜人",
    ],
    "王一博岚图代言": ["王一博同款岚图梦想家", "王一博岚图品牌全球代言人"],
    "内塔尼亚胡下台": ["内塔尼亚胡正式下台", "内塔尼亚胡直接离场"],
}

# 说不清算不算同一件事的（口径未定）—— 判分时**既不算对也不算错**，
# 但会单独列出来：它们的数量本身就是「口径模糊度」的度量。
BOUNDARY: dict[str, list[str]] = {
    "霍启山娜然婚礼": ["婚礼前两天霍启山继祖母去世"],
    "梁杰财案": ["好莱坞对梁杰财遇害集体冷漠", "谷爱凌梁杰财事件表态争议",
             "陈岚称梁杰财捐款变味了", "叶舒华多国语言悼念梁杰财"],
    "国家公祭日": ["这是今日的南京", "警报声再一次响彻南京上空"],
    "张萌鱼生肝吸虫": ["张新成吃鱼生怕被感染肝吸虫", "广东一家8口吃鱼生6人惹上肝吸虫"],
    "充电宝新规": ["品胜旗舰店下架全部充电宝"],
    "王嘉尔演唱会取消": ["王嘉尔全方位展示肱二头肌"],
    "许飞王牌事件": ["声生不息全员串许飞", "许飞在机场大厅哭到凌晨1点", "许飞银河左岸音乐节取消"],
    "谷江山已婚": ["谷江山下沉市场口碑"],
    "喜人3玩梗防弹争议": ["喜人奇妙夜3反馈", "喜人3 网梗", "喜人3最好笑的谐音梗出现了",
                     "喜人3破25000", "喜人奇妙夜3首播反馈"],
    "王一博岚图代言": ["王一博赛前试车刷新个人最快圈速", "王一博雪邦12小时耐力赛成绩",
                  "王一博12小时耐力赛赛程", "王一博85号黑粉涂装"],
}

# 追加标注（2026-12-13，按帖子正文逐条核对后补的；gold 的完整性决定精确率能否算）
ADD: dict[str, list[str]] = {
    "梁杰财案": [
        "美国政客集体声援梁杰财", "法官裁定15岁被告未导致梁杰财死亡", "梁杰财案嫌疑人被曝面临指控升级",
        "梁杰财惨案奥巴马选择沉默", "黑人评论员呼吁判梁杰财案嫌犯死刑", "在美华人17城同步集会悼念梁杰财",
        "梁杰财案15岁嫌犯母亲正脸曝光", "梁杰财案庭外声援华人翻倍", "梁杰财案15岁嫌犯降格为袭击未遂",
        "梁杰财案捐款超7500万元", "特朗普个人承担梁杰财葬礼费用", "梁杰财表弟称愿意抚养表哥儿子",
        "梁杰财案15岁女嫌犯母亲举手臂捂脸", "美国脱口秀演员为梁杰财发声", "梁杰财案13岁嫌犯说很抱歉",
        "三名嫌犯残忍杀害梁杰财前在做什么", "梁杰财案三名嫌犯曾互相摆出打架架势",
        "何猷君为梁杰财案发声", "杀害梁杰财12岁嫌犯施暴后整夜未回家", "广东恩平同乡会董事长发声",
        "梁杰财案3名被告挑衅掀帽引发追打", "梁杰财案15岁嫌疑人听证会推迟",
        "梁杰财家属处理好后事再告知其母亲", "美媒称法官又偏袒梁杰财案嫌犯",
        "梁杰财案捐款离弗洛伊德案只差280万",
    ],
    "莎头混双夺冠": [
        "王楚钦孙颖莎总决赛混双夺冠", "孙颖莎拒绝双人镜头签名", "王楚钦孙颖莎vs林昀儒郑怡静",
        "王楚钦孙颖莎3比1林昀儒郑怡静", "WTT", "王楚钦总决赛混双夺冠谈成绩",
        "王楚钦回应与孙颖莎配合默契", "国家队恭喜王楚钦孙颖莎混双夺冠",
    ],
    "小米18发布会": [
        "小米18标准版Pro同款影像", "小米18开售门店人气", "雷军回应小米18标准版销量",
        "小米手表6开启预售", "雷军预热小米18发布会", "小米18", "小米AI眼镜Pro双尺寸设计",
        "上京东和毛晓彤一起买Xiaomi 18", "雷军来不及赶到小米18发布会现场", "小米18标准版配置汇总",
        "小米18标准版对标友商Pro", "小米18新一代钉子户专用机", "雷军回应看发布会摸鱼",
        "小米18首销同比翻倍", "卢伟冰回应小米18首销表现", "卢伟冰称小米18首销表现亮眼",
        "小米智能音箱", "小米1用户换小米18", "小米18开售4小时超上代28小时",
        "小米18标准版电池比Pro大",
    ],
    "四六级考试": [
        "六级", "六级答案", "六级作文 没看懂", "六级预测", "六级作文",
        "六级作文 轻轻松松写跑题", "六级段落匹配", "六级听力", "六级阅读",
        "六级考后估分能过吗", "怎样评价今年四六级", "六级作文proficiency",
        "四级翻译", "四级答案", "四级作文", "四级", "四级听力",
        "四级段落匹配 难绷", "四级 催婚", "四级翻译 新郎新娘",
        "四六级准考证打印错", "四六级刚好425", "刘晓燕回应被四六级翻译气晕了",
        "六级作文align什么意思", "四六级今天开考",
    ],
    "王一博雪邦12小时耐力赛": [
        "85号车组雪邦排位赛头排发车", "王一博雪邦粉色赛车", "王一博完赛镜头切粉丝", "85racing",
        "王一博排位赛破个人纪录", "王一博12小时耐力赛排位落定", "王一博排位赛获全场第二",
        "王一博赛车没有安装空调", "王一博开全球仅7台兰博基尼", "王一博开的兰博基尼全球限量8台",
        "王一博雪邦12小时赛前预热", "王一博85号车组阵容", "王一博粉色赛车服合影",
        "王一博从头磨合新车", "雪邦12小时耐力赛", "王一博比赛看台全绿",
        "王一博比赛日第一天状态", "王一博雪邦赛场观赛好松弛", "王一博12小时耐力赛镜头",
        "王一博比赛", "王一博赛前试车刷新个人最快圈速", "王一博雪邦12小时耐力赛成绩",
        "王一博12小时耐力赛赛程", "王一博85号黑粉涂装",
    ],
    "王一博岚图代言": [
        "王一博的新选择岚图汽车", "曝王一博本月会官宣两个顶级代言", "王一博代言的播放量",
    ],
    "茶百道苹果糖": ["茶百道苹果糖", "苹果糖"],
}

# 明确**不属于**该事件的（同族里被误并进来的）—— 只有这些算「错」，
# 未标注的算「还没标」，不许混进分母当错（否则量的是 gold 缺口，不是算法）。
WRONG_IN: dict[str, list[str]] = {
    "梁杰财案": ["特朗普谈中方将出席G20峰会", "美航要求亚裔女性让出头等舱",
             "成龙不靠亚裔身份闯好莱坞", "中餐馆老板背枪炒菜", "甲亢哥深圳直播得知梁杰财遇害"],
    "小米18发布会": ["智驾收费争议再起", "车企智驾收费争议与用户权益",
                "车企智驾收费模式分化", "吉利银河M8限时先享价16.98万起"],
    "莎头混双夺冠": ["孙颖莎 WTT"],
    "四六级考试": ["六级 薛仁雅采访", "官俊臣 四级"],
    "王一博岚图代言": ["王一博比赛粉丝应援", "王一博"],
}

# 反例：同城/同名/同人但**另一件事** —— 必须不与该事件的族合并
NEGATIVES: list[str] = ["南京博物院", "南京马拉松", "虞书欣 宋亚轩", "孙颖莎vs桥本帆乃香",
                        "张萌让青稚把她删了", "张萌质问马天宇为什么和公司艺人泄密"]


def merged_gold() -> dict:
    """GOLD + ADD（ADD 是 2026-12-13 按正文逐条核对后补的标注）。"""
    out = {k: list(v) for k, v in GOLD.items()}
    for k, ws in ADD.items():
        out.setdefault(k, [])
        for w in ws:
            if w not in out[k]:
                out[k].append(w)
    return out


def load_gold(path: str = "") -> tuple[dict, dict, list]:
    """返回 (gold, boundary, negatives)。旧格式（纯 dict）也能吃：当 gold 用。"""
    if path and Path(path).exists():
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if "events" in d:
            return d["events"], d.get("boundary") or {}, d.get("negatives") or []
        return {k: v for k, v in d.items() if k != "边界"}, d.get("边界") or {}, []
    return merged_gold(), BOUNDARY, NEGATIVES


def _owner(gold: dict, boundary: dict) -> tuple[dict, dict]:
    own = {}
    for ev, ws in gold.items():
        for w in ws:
            own.setdefault(w, ev)
    bnd = {w for ws in boundary.values() for w in ws}
    return own, bnd


def _family_index(fams: dict) -> dict:
    idx = {}
    for key, rows in fams.items():
        for r in rows:
            idx[r["word"]] = key
    return idx


def precision(fams: dict, gold: dict, boundary: dict) -> dict:
    """精确率 = 族里「属于该族主事件」的词条 / 族里能判的词条。

    族的主事件 = 族内 gold 成员最多的那个事件；边界词两不算；一条 gold 都没有的族
    判不了（记 unlabeled），不许当成对的混进分子。
    """
    own, bnd = _owner(gold, boundary)
    tp = fp = unl = 0
    unlabeled = []
    bad = []
    for key, rows in fams.items():
        words = [r["word"] for r in rows]
        cnt: dict[str, int] = {}
        for w in words:
            if w in own:
                cnt[own[w]] = cnt.get(own[w], 0) + 1
        if not cnt:
            unl += 1
            continue
        ev = max(cnt, key=lambda k: cnt[k])
        good = cnt[ev]
        _wrong = set(WRONG_IN.get(ev) or [])
        wrong = [w for w in words if w not in bnd and (w in _wrong or (w in own and own[w] != ev))]
        free = [w for w in words if w not in bnd and w not in own and w not in _wrong]
        tp += good
        fp += len(wrong)
        unlabeled += free
        if wrong:
            bad.append((key, ev, good, wrong))
    bad.sort(key=lambda x: len(x[3]), reverse=True)
    return {"tp": tp, "fp": fp, "unlabeled": unl, "free": unlabeled,
            "p": tp / max(1, tp + fp), "bad": bad}


def recall(fams: dict, gold: dict, have: set[str]) -> list[dict]:
    """每个事件取「装进 gold 成员最多」的那个族算召回（比拿锚点判更公平）。"""
    idx = _family_index(fams)
    rows = []
    for ev, members in gold.items():
        ms = [w for w in members if w in have]
        if not ms:
            rows.append({"name": ev, "n_gold": len(members), "n_have": 0, "recall": None,
                         "hit": [], "miss": members, "single": []})
            continue
        by_key: dict[str, list] = {}
        for w in ms:
            k = idx.get(w)
            if k:
                by_key.setdefault(k, []).append(w)
        if by_key:
            best = max(by_key, key=lambda k: len(by_key[k]))
            hit = by_key[best]
        else:
            hit = []
        single = [w for w in ms if w not in idx]
        rows.append({"name": ev, "n_gold": len(members), "n_have": len(ms),
                     "recall": len(hit) / len(ms), "hit": hit,
                     "miss": [w for w in ms if w not in hit], "single": single})
    return rows


def negatives_hit(fams: dict, gold: dict, negatives: list) -> list[str]:
    """反例词若是「和某个 gold 成员同族」就算误并。单独成条不算错。"""
    idx = _family_index(fams)
    own, _ = _owner(gold, {})
    out = []
    for w in negatives:
        k = idx.get(w)
        if not k:
            continue
        same = [r["word"] for r in fams[k] if r["word"] in own]
        if same:
            out.append("%s ↔ %s" % (w, "、".join(same[:3])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--min-posts", type=int, default=4)
    ap.add_argument("--gold", default="")
    ap.add_argument("--dump", default="")
    ap.add_argument("--top-bad", type=int, default=6)
    args = ap.parse_args()

    db = as_db(MongoStore(default_uri(), default_db()))
    fams = EF.mine(db, days=args.days, min_posts=args.min_posts)
    have = {r["word"] for v in fams.values() for r in v}
    st = EF._LAST.get("stats") or {}
    if st:
        print("出口自证：词条 %(words)s · 过判据的边 %(edges_ok)s · 成族 %(groups)s · "
              "合并 %(merged)s · 撞族上限 %(capped)s · 退回实体 %(rest_entity)s" % st)
    else:
        print("出口自证：缺（mine 没写 stats）")

    gold, boundary, negatives = load_gold(args.gold)
    pr = precision(fams, gold, boundary)
    rc = recall(fams, gold, have)
    tot_hit = sum(len(r["hit"]) for r in rc)
    tot_gold = sum(r["n_have"] for r in rc)
    n_single = sum(len([w for w in r["single"]]) for r in rc)

    print("\n覆盖：窗口内 gold 词条 %d 条 · 其中 %d 条没演进任何族（单条成词，族无从谈起）"
          % (tot_gold, n_single))
    print("精确率 %.0f%%（TP %d / 可判 %d；%d 个族没有 gold 标不出对错，不计入）"
          % (pr["p"] * 100, pr["tp"], pr["tp"] + pr["fp"], pr["unlabeled"]))
    print("召回  %.0f%%（%d / %d）" % (tot_hit / max(1, tot_gold) * 100, tot_hit, tot_gold))

    for r in rc:
        if r["recall"] is None or r["recall"] >= 0.999:
            continue
        print("\n[漏] %s：%d / %d" % (r["name"], len(r["hit"]), r["n_have"]))
        if r["miss"]:
            print("     没并进来：", " · ".join(w[:22] for w in r["miss"][:8]))

    if pr["bad"]:
        print("\n不纯的族（前 %d）：" % args.top_bad)
        for key, ev, good, extra in pr["bad"][:args.top_bad]:
            print("  [%s] 主事件 %s 对 %d 条，另有 %d 条不属该事件：%s"
                  % (key[:20], ev, good, len(extra), " · ".join(w[:18] for w in extra[:6])))

    neg = negatives_hit(fams, gold, negatives)
    print("\n反例 %d 个 · 被并进真事件族的 %d 个%s"
          % (len(negatives), len(neg), ("：" + " | ".join(neg)) if neg else ""))

    if args.dump:
        p = Path(args.dump)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"events": GOLD, "boundary": BOUNDARY,
                                 "negatives": NEGATIVES}, ensure_ascii=False, indent=1),
                     encoding="utf-8")
        print("\ngold 已写：", p)


if __name__ == "__main__":
    main()
