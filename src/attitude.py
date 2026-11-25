"""态度抽取：一句话里，对谁什么态度。

与 `src/target_infer.py` 的区别（这轮才分清的概念差）：
  target_infer  「这句话在骂谁」—— 只标有敌意的；达人语料上只覆盖 1%
  attitude      「这句话对谁什么态度」—— 褒贬都标；实测覆盖 77.7%

评价翻转、并置嘲讽、狗靶子集中度都要后者。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

# 同口径对照。注意留出集的差别 —— 前三个评在 clean 的 509 条切分上，
# 第四个（v2）必须评在「它新增那批的留出集」上，否则会把 clean 的训练数据当测试。
#
#   attitude_bio2    labels.jsonl（42% 重复行）        方向 67.0% / 帖级 39.7% / 贬 48.1%
#   attitude_bio3    labels_clean + NEG_REPEAT=2      方向 66.3% / 帖级 35.4% / 贬 41.6%
#   attitude_clean0  labels_clean，无上采样            方向 68.6% / 帖级 41.7% / 贬 49.4%
#   attitude_v2      +3,674 条补标的负向帖             方向 74.4% / 帖级 48.7% / 贬 61.4%
#
# ⚠ 上面 v2 那行是 **tag 级 argmax 口径**（decode 时取 argmax，不设概率门槛）。
#   真实生产走 extract()，过 THR=0.30 的门槛，同留出集上是：
#       方向 F1 65.7%（P 79.2% / R 56.2%）· 帖级 31.0%
#   差 8.7 点 —— 门槛砍掉了低置信实体，召回从 66.0% 掉到 56.2%。
#   扫过 THR 0.30 / 0.20 / 0.15，F1 都是 65.7~65.8%，说明不是门槛设错，
#   是「模型给了低分」的那批本来就对不上 gold 的实体边界。
MODEL = os.environ.get("ATT_MODEL", "models/attitude_va2")
#
# v2 和前三个不能直接比（留出集不同）。公平对照在「v2 新增那批的后 10%」
# （338 条，clean0 从没见过、v2 见过 90%）：
#   clean0  严格 31.4% 宽松 53.8% 方向 62.0% 帖级 35.8% 褒 45.2% 贬 53.9%
#   v2      严格 39.7% 宽松 66.5% 方向 74.4% 帖级 48.7% 褒 64.8% 贬 61.4%
# 补标 neg 是唯一有效的处方：上采样让「贬」掉 7.8 点，补新负向帖让它涨 7.5 点。
THR = float(os.environ.get("ATT_THR", "0.30"))
MAX_N = int(os.environ.get("ATT_MAX_N", "4"))
ENTITY_MAX_CHARS = int(os.environ.get("ATT_MAX_CHARS", "12"))
# 实体尾部常被吞进来的谓词/助词 —— 只在长度超限时剥，不平时乱切
TAIL_TRIM = ("的人", "的身高", "的说法", "的行为", "的问题", "的情况", "的态度",
             "的", "了", "很", "太", "都", "也", "就")

# ④ 态度词前置门。
#
# 盲测集（399 条，entity 级匹配）实测：
#   不加门        P 94.3% R 60.8% F1 73.9%
#   有态度词才判   P 90.6% R 65.8% F1 76.2%   <- 跳过 62.7% 的帖
#
# 精确率掉 3.7 换召回 +5.0，F1 +2.3。代价是「没有态度词的帖」直接不判 ——
# 那批本来就多半是真的没态度（纯陈述/纯报道），LLM 标的时候也常返空。
# 开关默认关（ATT_GATE=1 开），因为下游 flip_note2 需要跨帖样本，跳太多会配不上对。
ATT_GATE = os.environ.get("ATT_GATE", "0") == "1"
RE_ATT = re.compile(
    r"(垃圾|恶心|离谱|无语|黑心|坑人|骗人|忽悠|失望|翻车|牛逼|厉害|优秀|靠谱|良心|"
    r"推荐|好用|喜欢|讨厌|难受|生气|愤怒|搞笑|过分|支持|反对|佩服|鄙视|羞耻|丢人|"
    r"漂亮|难看|差劲|糟糕|完美|真香|拉胯|缺斤少两|缩水|偷工|造假|虚标|欺诈|糊弄|失职|"
    r"维权|投诉|曝光|塌房|智商税|割韭菜|减配|超标|违规|处罚|道歉|致歉|甩锅|推诿|"
    r"不行|够呛|好笑|可笑|荒唐|荒谬|扯淡|胡说|瞎说|瞎搞|胡来|乱来|好评|差评)")

MIN_CHARS = 6
OPI_MAX_GAP = 8           # opinion 与 entity 的最大字符距离，超过不配
                          # 实测 gold 距离中位 1 · p75 5 · p90 20，65.5% 在 2 字内

# 代词不当实体。实测 fp 里 ('他们','neg') / ('这个','pos') / ('用户','neg') 大量出现，
# 是标注口径不统一（有时标有时不标）导致的，模型学到一半。
# 「我」「你」尤其危险 —— 反讽里满篇都是，一标就把整句判成对它褒贬。
PRONOUNS = frozenset({
    "我","你","他","她","它","我们","你们","他们","她们","它们","咱","咱们",
    "自己","别人","人家","大家","各位","某人","有人","这个","那个","这些","那些",
    "这种","那种","这样","那样","这里","那里","这儿","那儿","什么","谁","哪",
    "本人","对方","双方","彼此","各自",
})

# 营销文案判定。两层：
#   AD_STRONG  有明确交易信号（券后/下单/扫码/折扣）—— 一票通过
#   AD_PITCH   卖点罗列型文案 —— 没有任何交易信号，但满是发布/夸张词
#
# 第一版只看交易信号，只命中 1.0%，漏掉的是达人池里最常见的软广：
#   「一加 Ace 7 Pro 搭载第五代骁龙 8 至尊版 +「风驰游戏内核」…」
#   「米家智能晾衣机 3Max 今晚8点抢福利价！新首创柔烘专区…」
# 它们不喊「买」，只把卖点铺一遍 —— 靠词表抓不到，要看「结构」。
AD_STRONG = re.compile(
    r"(券后|领券|优惠券|满减|特价|秒杀|抢购|包邮|到手价|先到先得|"
    r"(?:[0-9０-９]+|[一二三四五六七八九])\s*折|(?:[0-9０-９]+)\s*[¥￥]|[¥￥]\s*(?:[0-9０-９]+))")

AD_WEAK = re.compile(
    r"(下单|旗舰店|官旗|直播间|扫码|领取|限时|库存|新品|拍下|凑单|"
    r"同款|链接|现货|上新|折扣|优惠|促销|尾款|凑满)")

# 发布/上新词。出现 >=2 次基本就是产品稿。
AD_LAUNCH = re.compile(
    r"(首发|首秀|亮相|上线|官宣|搭载|全新|升级|开售|预热|发售|"
    r"独家|联名|新品|发布|上市|登场|来袭|首创|代言|新卡|新歌|"
    r"抢福利|福利价|抢先|开抢|到手)")

# 夸张营销词。出现 >=2 次基本就是软广。
AD_PUFF = re.compile(
    r"(超级|极致|拉满|天花板|封神|硬核|潮流|质感|高级感|氛围感|"
    r"秒杀级|重磅|爆款|逆天|炸裂|治愈|焕新|重塑|定义|颠覆|"
    r"爆棚|高能|火力全开|诚意|宠粉|惊喜)")

# 品牌/商品信号：@品牌号，或「型号 + 量词 + 产品名」的形态
AD_BRAND = re.compile(r"@[一-龥A-Za-z0-9]{2,20}")

# 新闻/政务通稿不是广告 —— 有明确的事件主体和时态，只是语气正面。
# 不加这条会把「恭喜X获奖」「第九届进博会亮点扎堆」全判成广告。
AD_NEWS = re.compile(
    r"(发布会|开幕式|峰会|论坛|座谈会|通报|表彰|荣获|获得|颁奖|获奖|"
    r"记者|据介绍|报道|宣布|签约|调研|考察|开幕|举办)")


def ad_score(t: str) -> int:
    """营销文案得分。>=2 判广告，只压 pos 不压 neg。"""
    if AD_STRONG.search(t):
        return 9
    if AD_NEWS.search(t):
        return 0
    n = 0
    if len(set(AD_LAUNCH.findall(t))) >= 2:
        n += 2
    if len(set(AD_PUFF.findall(t))) >= 2:
        n += 2
    if len(set(AD_WEAK.findall(t))) >= 2:
        n += 2
    if AD_BRAND.search(t) and not AD_STRONG.search(t):
        n += 1
    return n


def is_ad(t: str) -> bool:
    return ad_score(t) >= 2

# BIO 不允许跨 jieba 词边界 —— 实测 `品牌工厂` 被切成 `品牌工`、`加拿大鹅` 被并成 `山姆加拿大鹅`。
# 判据：实体首尾必须落在某个词的边界上（词起点或词终点）。
_seg_cache: dict = {}

def _seg(t: str) -> list[tuple[int, int]]:
    """返回 [(start, end)] 词边界，给 BIO 后处理用。"""
    if t in _seg_cache:
        return _seg_cache[t]
    try:
        import jieba
        sp = list(jieba.tokenize(t))
    except Exception:
        sp = [(t, i, i + len(t)) for i in range(len(t))]
    seg = [(a, b) for _, a, b in sp]
    if len(_seg_cache) > 2048:
        _seg_cache.clear()
    _seg_cache[t] = seg
    return seg

_cache: dict = {}


def _load():
    if "m" in _cache:
        return _cache["tok"], _cache["m"], _cache["dev"]
    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    tok = AutoTokenizer.from_pretrained(MODEL)
    m = AutoModelForTokenClassification.from_pretrained(MODEL).to(dev).eval()
    _cache.update(tok=tok, m=m, dev=dev)
    return tok, m, dev


@dataclass
class Att:
    entity: str
    polarity: str            # pos / neg
    score: float
    opinion: str = ""        # 表达这个态度的词（va2 才有，v3 留空）

    def headline(self) -> str:
        return f"{self.entity}({'褒' if self.polarity == 'pos' else '贬'} {self.score:.2f})"


def plain(t: str) -> str:
    t = re.sub(r"<[^<>]{0,400}>", " ", t or "")
    t = re.sub(r"<[^<>]{0,400}$", " ", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"#([^#]{1,60})#", r" \g<1> ", t)
    return re.sub(r"\s+", " ", t).strip()


def extract(text: str, thr: float = 0, max_n: int = 0) -> list[Att]:
    t = plain(text)
    if len(t) < MIN_CHARS:
        return []
    if ATT_GATE and not RE_ATT.search(t):
        return []
    thr = THR if thr <= 0 else thr
    max_n = MAX_N if max_n <= 0 else max_n
    import torch
    tok, m, dev = _load()
    enc = tok(t, truncation=True, max_length=160, return_offsets_mapping=True,
              return_tensors="pt")
    off = enc.pop("offset_mapping")[0].tolist()
    with torch.no_grad():
        logits = m(**{k: v.to(dev) for k, v in enc.items()}).logits[0]
    prob = logits.softmax(-1).tolist()
    # va2 有 7 个标签（多 B-OPI/I-OPI）；v3 只有 5 个。
    # 用模型自己的 config.num_labels 判断，不靠模型名猜。
    names = ["O", "B-POS", "I-POS", "B-NEG", "I-NEG", "B-OPI", "I-OPI"][: m.config.num_labels]
    out: list[Att] = []
    opi: list[dict] = []
    cur = None
    cur_o = None
    for (a, b), pr in zip(off, prob):
        if b <= a:
            continue
        k = max(range(len(names)), key=lambda i: pr[i])
        if k in (1, 3) and pr[k] >= thr:            # B-POS / B-NEG
            if cur:
                out.append(cur)
            if cur_o:
                opi.append(cur_o); cur_o = None
            cur = {"s": a, "e": b, "pol": "pos" if k == 1 else "neg", "sc": pr[k]}
        elif k in (2, 4) and cur and pr[k] >= thr:  # I-POS / I-NEG
            cur["e"] = b
            cur["sc"] = min(cur["sc"], pr[k])
        elif k in (5, 6) and pr[k] >= thr:          # B-OPI / I-OPI
            if cur:
                out.append(cur); cur = None
            if k == 5 or not cur_o:
                if cur_o:
                    opi.append(cur_o)
                cur_o = {"s": a, "e": b, "sc": pr[k]}
            else:
                cur_o["e"] = b
                cur_o["sc"] = min(cur_o["sc"], pr[k])
        else:
            if cur:
                out.append(cur); cur = None
            if cur_o:
                opi.append(cur_o); cur_o = None
    if cur:
        out.append(cur)
    if cur_o:
        opi.append(cur_o)
    seg = _seg(t)
    starts = {a for a, _ in seg}
    ends = {b for _, b in seg}
    ad_hit = os.environ.get("ATT_AD", "1") != "0" and is_ad(t)
    BOUND = os.environ.get("ATT_BOUND", "0") != "0"

    res = []
    for c in out:
        if BOUND:
            # 边界闸：首尾都得落在词边界上，否则只取覆盖到的完整词。
            # 实测净亏（F1 −2.6）—— 留着开关，默认关。
            a0, b0 = c["s"], c["e"]
            a1 = min((x for x in starts if x >= a0), default=a0)
            b1 = max((x for x in ends if x <= b0), default=b0)
            if a1 >= b1:
                continue
            c = {"s": a1, "e": b1, "pol": c["pol"], "sc": c["sc"]}
        e = t[c["s"]:c["e"]].strip()
        if len(e) > ENTITY_MAX_CHARS:
            for suf in TAIL_TRIM:
                if e.endswith(suf) and len(e) - len(suf) >= 2:
                    e = e[: -len(suf)].strip()
                    break
        if e in PRONOUNS:                      # 代词闸
            continue
        if ad_hit and c["pol"] == "pos":       # 广告闸：只压褒
            continue
        if 1 <= len(e) <= 24:
            op_w = ""
            if opi:
                # 就近配：取与这个 entity 距离最小的 opinion，且两者不重叠
                cand = []
                for o in opi:
                    if o["e"] <= c["s"]:
                        d = c["s"] - o["e"]
                    elif o["s"] >= c["e"]:
                        d = o["s"] - c["e"]
                    else:
                        continue                       # 重叠，跳过
                    if d <= OPI_MAX_GAP:
                        cand.append((d, o))
                if cand:
                    cand.sort(key=lambda x: x[0])
                    o = cand[0][1]
                    op_w = t[o["s"]:o["e"]].strip()[:12]
            res.append(Att(e, c["pol"], round(c["sc"], 3), op_w))
    res.sort(key=lambda x: -x.score)
    return res[:max_n]


def attitudes(posts) -> dict[str, dict[str, int]]:
    """一批帖 → {实体: {"pos": n, "neg": m}}。给 focus 类判据用。"""
    agg: dict[str, dict[str, int]] = {}
    for p in posts:
        txt = getattr(p, "text", p) if not isinstance(p, str) else p
        for a in extract(txt or ""):
            d = agg.setdefault(a.entity, {"pos": 0, "neg": 0})
            d[a.polarity] += 1
    return agg


PAIR_MIN_SENTS = 8          # 少于 8 句不下结论
PAIR_MIN_HIT = 3            # 少于 3 句「一褒一贬」不下结论
PAIR_SHARE = 0.10           # 一褒一贬的句子占比 >= 10% 才算「靠并置在表达」


def pairs(posts) -> dict[tuple[str, str], int]:
    """{(贬的实体, 褒的实体): 次数} —— 同一句里同时出现的一褒一贬。

    这是「并置」的可操作定义。实测六份事件 339 句里 16 句 (4.7%) 有一褒一贬，
    大部分是正常正反论述（「卫生巾塌房，女性安全该重视」），
    真并置嘲讽长这样：「卫生巾缺斤少两，但男生虚报身高刚好弥补了这点」。
    """
    out: dict[tuple[str, str], int] = {}
    for p in posts:
        txt = getattr(p, "text", p) if not isinstance(p, str) else p
        r = extract(txt or "")
        if len(r) < 2:
            continue
        pos = [x.entity for x in r if x.polarity == "pos"]
        neg = [x.entity for x in r if x.polarity == "neg"]
        for a in neg:
            for b in pos:
                out[(a, b)] = out.get((a, b), 0) + 1
    return out


def pair_note(posts, min_share: float = 0.0) -> str:
    """并置提示：同一批帖里反复出现「贬 A + 褒 B」。"""
    ps = [getattr(p, "text", p) if not isinstance(p, str) else p for p in posts]
    ps = [x for x in ps if x and len(plain(x)) >= MIN_CHARS]
    if len(ps) < PAIR_MIN_SENTS:
        return ""
    d = pairs(ps)
    total = sum(d.values())
    if total < PAIR_MIN_HIT:
        return ""
    share = min_share if min_share > 0 else PAIR_SHARE
    top = sorted(d.items(), key=lambda kv: -kv[1])[:1]
    if not top:
        return ""
    (a, b), n = top[0]
    if n / max(1, len(ps)) < share:
        return ""
    return f"并置：{n}/{len(ps)} 句里「贬 {a} + 褒 {b}」"


def flip_note(posts) -> str:
    """同一批帖里，有没有实体被两边都提（褒贬都出现）。"""
    agg = attitudes(posts)
    both = [(e, d) for e, d in agg.items() if d["pos"] >= 1 and d["neg"] >= 1]
    if len(both) < 2:
        return ""
    both.sort(key=lambda x: -(x[1]["pos"] + x[1]["neg"]))
    top = "、".join(f"{e}(褒{d['pos']}/贬{d['neg']})" for e, d in both[:3])
    return f"同一实体褒贬并存 {len(both)} 个：{top}"

# ── 实体归一：按 span 不比字符串 ───────────────────────────────────────
# 实测（scripts/probe_att_consist.py，500 条）：同一 prompt 标两遍，
# span 级 F1 94.3%，字符串级只有 75.4%。那 19 点是「虚报的身高」吃不吃进去的差别。
# 所以归一必须在 span 层做：两个实体 overlap >= 一半就是同一个，取更短的当代表。
NORM_OVERLAP = 0.5


def _find(text: str, e: str, from_idx: int = 0) -> int:
    return text.find(e, from_idx)


def canon(text: str, items, overlap: float = 0.0) -> list[tuple[str, str]]:
    """把一个句子的实体归一到更短的代表形式。

    「某些人男生虚报的身高」和「某些人男生」在 span 上重叠 5/9 = 0.56 —— 归一。
    取更短的原因是：短的更可能是纯实体，长的吃进了谓语。
    """
    ov = NORM_OVERLAP if overlap <= 0 else overlap
    sp = []
    for it in items:
        # 两种入参都吃：Att 对象和 {"entity","polarity"} 字典
        e = it.entity if hasattr(it, "entity") else it["entity"]
        pol = it.polarity if hasattr(it, "polarity") else it["polarity"]
        st = text.find(e)
        if st < 0:
            continue
        sp.append([st, st + len(e), e, pol])
    sp.sort(key=lambda x: (x[1] - x[0]))
    out: list[tuple[str, str]] = []
    for i, a in enumerate(sp):
        merged = False
        for b in sp[:i]:
            lo = max(a[0], b[0]); hi = min(a[1], b[1])
            if hi > lo and (hi - lo) >= ov * min(a[1] - a[0], b[1] - b[0]):
                if b[3] == a[3]:
                    merged = True
                break
        if not merged:
            out.append((a[2], a[3]))
    return out


def canon_attitudes(posts) -> dict[str, dict[str, int]]:
    """`attitudes()` 的归一版 —— 同一批帖里 span 重叠的实体合成一个。"""
    agg: dict[str, dict[str, int]] = {}
    for p in posts:
        txt = getattr(p, "text", p) if not isinstance(p, str) else p
        if not txt:
            continue
        for e, pol in canon(txt, extract(txt)):
            d = agg.setdefault(e, {"pos": 0, "neg": 0})
            d[pol] += 1
    return agg

# ── 跨句实体归一：全局并查集 ────────────────────────────────────────────
# 上面 `canon()` 只在一个句子内部合并重叠的 span。
# 「某些人男生虚报的身高」和「对方虚报的身高」在**不同句子**里，句内合并碰不到。
# 跨句归一用字符级并查集：共享 >= MERGE_MIN 个连续汉字（或一方包含另一方且够长）就合并，
# 取「出现次数最多、且最短」的那个当代表。
MERGE_MIN = 3          # 共享连续汉字的最短长度
MERGE_MAX_CHARS = 14   # 超过这个长度的实体不参与合并（多是长句碎片）
MERGE_KEEP_LEN = 2     # 代表元至少 2 字


def _lcs(a: str, b: str) -> int:
    """最长公共子串长度（只用来判合并，实体都很短，O(nm) 够）。"""
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for ca in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def merge_entities(posts, min_common: int = 0) -> dict[str, str]:
    """一批帖的实体 → {原实体: 代表元}。

    合并规则（任一）：
      · 一方包含另一方，且较短者 >= 2 字，长度差 <= 4
      · 最长公共子串 >= MERGE_MIN 且占较短者 >= 60%
    代表元选择：出现次数最多优先，其次最短。
    """
    mc = MERGE_MIN if min_common <= 0 else min_common
    cnt: dict[str, int] = {}
    for p in posts:
        txt = getattr(p, "text", p) if not isinstance(p, str) else p
        if not txt:
            continue
        for e, _pol in canon(txt, extract(txt)):
            if len(e) <= MERGE_MAX_CHARS:
                cnt[e] = cnt.get(e, 0) + 1
    names = sorted(cnt, key=lambda x: (len(x), -cnt[x]))
    parent = {n: n for n in names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, a in enumerate(names):
        for b in names[i + 1:]:
            la, lb = len(a), len(b)
            if la > MERGE_MAX_CHARS or lb > MERGE_MAX_CHARS:
                continue
            short, long_ = (a, b) if la <= lb else (b, a)
            if len(short) >= MERGE_KEEP_LEN and short in long_ and len(long_) - len(short) <= 4:
                union(short, long_)          # 短的是代表
                continue
            c = _lcs(a, b)
            if c >= mc and c >= 0.6 * min(la, lb):
                union(short, long_)
    rep: dict[str, str] = {}
    for n in names:
        r = find(n)
        # 组内选「次数最多、最短」的
        grp = [x for x in names if find(x) == r]
        best = max(grp, key=lambda x: (cnt[x], -len(x)))
        rep[n] = best
    return rep


def merged_attitudes(posts) -> dict[str, dict[str, int]]:
    """全局归一后的 {实体: {pos, neg}}。"""
    txts = [getattr(p, "text", p) if not isinstance(p, str) else p for p in posts]
    txts = [t for t in txts if t]
    rep = merge_entities(txts)
    agg: dict[str, dict[str, int]] = {}
    for t in txts:
        for e, pol in canon(t, extract(t)):
            k = rep.get(e, e)
            d = agg.setdefault(k, {"pos": 0, "neg": 0})
            d[pol] += 1
    return agg


def flip_note2(posts, min_total: int = 3) -> str:
    """全局归一后的翻转提示（>= min_total 次提及且褒贬并存）。"""
    agg = merged_attitudes(posts)
    both = [(e, d) for e, d in agg.items()
            if d["pos"] >= 1 and d["neg"] >= 1 and d["pos"] + d["neg"] >= min_total]
    if not both:
        return ""
    both.sort(key=lambda x: -(x[1]["pos"] + x[1]["neg"]))
    top = "、".join(f"{e}(褒{d['pos']}/贬{d['neg']})" for e, d in both[:3])
    return f"归一后褒贬并存 {len(both)} 个：{top}"
