"""狗哨议题检测：把四个模块拼成一个判断。

狗哨（dog whistle）不是「有人在骂人」，是**表面在谈一件事，实际在向某群人喊话**。
它的结构特征在四个地方同时露出来：

    靶子抽取   → 骂的是同一批人（不是各骂各的）
    实体链接   → 那批人在不同帖里有不同写法（归一后才看得出是同一批）
    褒贬检测   → 对那批人的态度是系统性单向的（不是有褒有贬的争议）
    预设抽取   → 大家在共享同一套未验证的前提（不是各自陈述事实）

单独任何一个都可能是噪声：
    靶子集中   —— 一场真实事故里大家当然都骂肇事者
    褒贬单向   —— 一条测评帖当然只说缺点
    预设集中   —— 一份新闻通稿当然共享前提

**三个同时出现**才是狗哨：同一批人、单向贬、共享未验证前提。

这一层不重新实现任何抽取，全部复用：
    src/target_infer.py   目标焦点（BIO，句级 F1 81.6%）
    src/attitude.py       褒贬 + merge_entities 实体链接（方向 F1 65.7% 生产口径）
    src/presup_clf.py     预设二分类（盲测 F1 83.2%）
    scripts/presup_frame.py  预设的名词集中度
"""
from __future__ import annotations

import re

import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 四个模块分别可能加载失败（缺权重、缺依赖），任何一个挂了都要能降级跑
try:
    from src import target_infer as tg
except Exception:                                    # pragma: no cover
    tg = None
try:
    from src import attitude as at
except Exception:                                    # pragma: no cover
    at = None
try:
    from src import presup_clf as pc
except Exception:                                    # pragma: no cover
    pc = None
try:
    from scripts import presup_frame as pf
except Exception:                                    # pragma: no cover
    pf = None


MIN_POSTS = 20          # 少于 20 条帖不下任何结论 —— 三条判据在小样本上全是噪声
MIN_OK = 12             # 可判帖（非空转发、够长）少于 12 条也不下结论
# 2026-11-23 用 1424 条真实判定行重定，原值 0.40 / 0.55 在数据量上来后失效：
#   target_share  p50=0.25 p90=0.38 max=0.41  → 0.40 几乎摸不到（只有 1~2% 的格越过）
#   neg_ratio     p50=0.71 p90=0.86           → 0.55 低于中位数，「褒贬单向」恒真
#   presup_share  p50=1.00 p90=1.00           → 整列饱和，任何阈值都恒真
# 结果是「任意 2/3」退化成「褒贬 + 预设」两条恒真判据，87% 的议题轮次都判疑似狗哨。
# 新口径：**靶子是必要条件**（狗哨的定义就是「有靶子的贬低」，没打到靶子不该算），
# 阈值按 p90 取，两条都中才算疑似。
# 2026-11-26 第二次收紧：0.30 时体检 8.4~10.4%（设计区间 3~8）。
# 用 verdict_of 对库内 detail 回放三天（靶子为必要条件 + 褒贬≥0.80）：
#   0.30 → 5.2/9.6/10.4%   0.34 → 0/7.3/9.8%   0.35 → 0/4.0/4.3%
#   0.40 → 0/3.1/0%        0.45 → 0/0.8/0%（判据等于关掉）
# 2026-11-28 换口径：`target_share` 从「top3 实体 / 全部实体提及」改成
# **「有靶子的帖 / 可判帖」**（B），与跨帖号那条同一把尺。
# 原因：旧口径量的是实体集中度，分母里含大量「一条帖提五个实体」的情况，
# 16 个议题里只有女权主义能越过 0.35，改前连吃两天 0.0%（体检区间 3~8%）。
# 回放三天 28 格（scripts/replay_share.py）：B 中位 0.23，女权主义 0.44/0.63/0.65
# 三天都过 0.30；其余议题最高 0.36（宠物动保，但褒贬 0.76 不够）。
TARGET_SHARE = 0.30     # 有靶帖占比门槛（B）
MIN_HIT_POSTS = 15      # 有靶帖绝对数下限：21 条帖里 12 条有靶子（0.57）不构成结论
NEG_RATIO = 0.80        # 褒贬单向（p90=0.86；0.80 砍掉 70% 的格）
# 严格线：两条都越过才叫「狗哨」而不是「疑似」。必须 > TARGET_SHARE，
# 否则「靶子+褒贬」一进来就是 3/3（0.35/0.45 那次改动踩过：入门线抬到 0.45 后，
# 严格线 0.35 反而低于它，等于没有严格线）。
TARGET_STRICT = 0.45
NEG_STRICT = 0.85
# 抽象度门槛：整活帖占可判帖的比例。
# 实测 16 个议题落在 10~54%，0.30 划出前五个（激女 47/卫生巾 54/同性恋 34/打拳 35/隐形弟弟 34）。
ABST_THR = 0.30
# 抽象率的「升级线」：只有 2/3（差一条）时才可能被它升到 3/3，而且门槛要
# 远高于噪声带（0.45 vs 各议题的 0.11~0.35）。理由见 `maybe_upgrade` 的注释。
UPGRADE_ABST = 0.45
# 预设判据只展示、不计分：1424 条真实判定里 presup_share 的 p50 与 p90 都是 1.00
# （top5 预设名词总能覆盖全部命中），它区分不了任何东西。留着是为了报告里能写
# 「共同假设：男方×52、女方×51」——那是给人看的证据，不是给分数看的。
PRESUP_SHARE = 0.95
SCORE_HIT = 2           # 靶子 + 贬，两条都中才算「疑似」
ALERT_HIT = 2           # 报警线与疑似线同：靶子没打中就不该报警

# 这些「实体」不是靶子也不是议题对象，是空指代或说话人自己
# 每个判据最多存几个证据 mid。存全量没必要 —— 复核一条警报看前 30 条足够，
# 而且 whistle 一轮跑 145 条帖时明细会把 detail 撑到几十 KB。
EVIDENCE_MAX = 30

NEUTRAL = frozenset({
    "对方", "某些人", "这些人", "那些人", "这种人", "这类人", "的人", "当事人",
    "所有人", "大家", "别人", "有人", "自己", "我们", "你们", "他们", "她们",
    "网友", "评论区", "博主", "作者", "小编", "up主",
})
# 纯评价词被 attitude 抽成实体时也会污染 top —— 它们不是「谁被贬」
JUDGE_WORDS = frozenset({
    "问题", "情况", "事实", "东西", "事情", "方面", "地方", "时候", "样子",
    "水平", "质量", "价格", "态度", "行为", "做法", "想法", "感觉",
})


@dataclass
class Whistle:
    topic: str = ""
    n: int = 0                              # 传入帖数
    n_ok: int = 0                           # 可判帖数
    targets: list = field(default_factory=list)        # [(靶子, 次数)]
    target_share: float = -1.0              # 有靶帖/可判帖；-1 = 测不了，不是 0
    target_n_hit: int = 0                   # 有靶子的帖数（绝对数下限用）
    target_hit: bool = False
    ents: dict = field(default_factory=dict)           # {实体: {"pos":n,"neg":m}}
    top_neg: list = field(default_factory=list)        # [(实体, neg, pos)]
    neg_ratio: float = -1.0
    neg_hit: bool = False
    presup_n: int = 0
    presup_share: float = -1.0
    presup_hit: bool = False
    top_presup: list = field(default_factory=list)     # [(名词, 次数)]
    abstract_ratio: float = -1.0            # 抽象率（整活帖占比），-1 = 没测
    abstract_hit: bool = False
    abstract_upgrade: bool = False          # 是否靠抽象率从 2/3 升到 3/3
    score: int = 0                          # 0~4 条判据命中几条
    verdict: str = "样本不足"
    notes: list = field(default_factory=list)
    # 每条判据的「证据帖」。结构 {判据: [(mid, 抽到的东西), ...]}
    #   target → [(mid, ["女司机","串子"]), ...]      这几条帖里抽到了靶子
    #   presup → [(mid, True), ...]                    这几条帖被判有预设
    # 不加这个字段的话，verdict 里只有 `targets: [('女司机', 5)]` —— 说不出是哪 5 条，
    # 事后想复核一条警报就只能全量重跑。
    evidence: dict = field(default_factory=dict)
    # 这次判断实际用到的帖（mid，按传入顺序）。
    #
    # 为什么必须存：没有它，一条「狗哨 3/3」的记录**没法人工复核** ——
    # 证据只有命中靶子/预设的那十几条，另外十几条「判了但没命中」的帖
    # 在库里查不到任何痕迹，人只能对着分数点头。
    post_mids: list = field(default_factory=list)

    def detail(self) -> dict:
        """写进库的那份 detail。`monitor.py` 和 `mongo_q.py` 都按这个键名读。"""
        return {
            "n": self.n, "n_ok": self.n_ok,
            "target_share": round(self.target_share, 3),
            "target_n_hit": self.target_n_hit,
            "neg_ratio": round(self.neg_ratio, 3),
            "presup_share": round(self.presup_share, 3),
            "abstract_ratio": round(self.abstract_ratio, 3),
            "abstract_hit": bool(self.abstract_hit),
            "abstract_upgrade": bool(self.abstract_upgrade),
            "targets": self.targets[:5],
            "top_presup": self.top_presup[:5],
            "top_neg": self.top_neg[:5],
            # 实体链接的完整结果只留 top10（负向优先）—— 原来只存了 top_neg 的 5 条，
            # 看议题级行会以为「没做实体链接」。`ents` 是 {实体: {pos, neg}}。
            "entities": [
                [k, int(v.get("neg", 0)), int(v.get("pos", 0))]
                for k, v in sorted(
                    (self.ents or {}).items(),
                    key=lambda kv: (-(kv[1].get("neg", 0) + kv[1].get("pos", 0)),
                                    -(kv[1].get("neg", 0))))
            ][:10],
            "headline": self.headline(),
            "notes": self.notes[:5],
            # 证据帖：mid + 判据命中的实体 + 正文前 120 字。
            # 正文是**当时的快照**，不是权威副本 —— posts 里的正文会被微博改文
            # 覆盖（`$setOnInsert` 其实也不覆盖），这里的片段只为「点开就能看」。
            # 真要完整原文回 posts 按 mid 查。
            "evidence": {k: [{"mid": m, "ents": v, "text": (t or "")[:120]}
                             for m, v, t in (items[:EVIDENCE_MAX] if items and len(items[0]) == 3
                                             else [(m, v, "") for m, v in items[:EVIDENCE_MAX]])]
                         for k, items in self.evidence.items()},
            "evidence_n": {k: len(items) for k, items in self.evidence.items()},
            # 判过的帖清单：复核视图靠它把原帖逐条捞出来。
            # 只存 mid（26~130 个字符串，几 KB），正文回 posts 查，不重复存。
            "post_mids": self.post_mids,
            # 每条判据的命中帖 mid，复核时用来标「这条帖参与了哪个判据」。
            "hit_mids": {
                "target": [x[0] for x in (self.evidence.get("target") or [])],
                "presup": [x[0] for x in (self.evidence.get("presup") or [])],
            },
        }

    def headline(self) -> str:
        if self.verdict == "样本不足":
            return f"{self.topic or '议题'}：样本不足（{self.n_ok}/{self.n} 可判）"
        tgt = "、".join(w for w, _ in self.targets[:3]) or "（无）"
        return (f"{self.topic or '议题'}：{self.verdict} · 分数 {self.score}/3 · "
                f"靶子 {tgt}")


# 转发链里的 @昵称必须剥掉，否则**用户名会被当成靶子**。
#
# 实测：一条帖里有 `//@小虾才没香喷喷:串子无法拥有的脑回路`，靶子抽取抽出
# 「小虾」并给了高分 —— 那不是圈内绰号，是有人叫「小虾才没香喷喷」。
# 这类假靶子会让「靶子集中」这个判据在转发密集的数据上系统性虚高
# （转发链天然带一堆 @昵称，而且反复是同一批人）。
RE_AT = re.compile(r"@[\w\u4e00-\u9fa5\-]{1,30}")


def _plain(text: str) -> str:
    """剥 @昵称 + HTML。

    只剥 @昵称是不够的：微博原文里有被截断的 `<a href="...` （没有闭合 `>`），
    直接当正文用会：① 靶子/预设从 URL 里抽出 `containerid` 这种东西
    ② 证据帖在库里显示成一堆 HTML，人根本看不出这条帖说了什么。
    直接复用 `presup_clf.plain()` —— 它已经修过五轮（完整标签/行尾截断标签/
    属性残留/域名/query 参数），再写一份只会漏。
    """
    t = RE_AT.sub(" ", text or "")
    try:
        from .presup_clf import plain as _full
        return _full(t)
    except Exception:
        return t


def _texts(posts) -> list[str]:
    """帖可以是 str、dict({"text"/"x"}) 或带 .text 的对象 —— 三种都吃。"""
    out = []
    for p in posts:
        if isinstance(p, str):
            out.append(_plain(p))
        elif isinstance(p, dict):
            out.append(_plain(p.get("text") or p.get("x") or ""))
        else:
            out.append(_plain(getattr(p, "text", "") or ""))
    return out


def _ids(posts) -> list[str]:
    """和 `_texts()` 逐条对齐的 mid 列表。取不到就给空串 —— 位置必须对得上，
    否则「第 3 条帖的证据」会指到第 5 条帖上。"""
    out = []
    for p in posts:
        if isinstance(p, str):
            out.append("")
        elif isinstance(p, dict):
            out.append(str(p.get("mid") or ""))
        else:
            out.append(str(getattr(p, "mid", "") or ""))
    return out


def maybe_upgrade(base: int, abstract_ratio: float) -> tuple[int, bool]:
    """抽象率的唯一用法：**只升级、不降级**，且只在差一条时生效。

    2026-11-18 评估过「当第四条同权判据」，回退了：
        16 个议题只有 2 个结论变化；与「褒贬单向」相关 r=+0.43；
        抽象率 ±0.05 抖动就让 3/16 个议题的报警状态翻转 —— 噪声大于信息。

    这个版本规避了上面三点：
        · 只从 2/3 升到 3/3（不降级，所以不会把真狗哨打下来）
        · 门槛 0.45 远高于现网各议题的 0.11~0.35，抖动 0.05 够不到
        · 1/3 和 0/3 完全不看抽象率 —— 「没打到靶子」不该被「玩梗多」救活
    """
    hit = bool(abstract_ratio is not None and abstract_ratio >= UPGRADE_ABST)
    if base == 2 and hit:
        return 3, True
    return base, False


def verdict_of(target_share: float, neg_ratio: float,
               target_hit: bool | None = None,
               neg_hit: bool | None = None) -> tuple[int, str]:
    """按新口径给分：**靶子是必要条件**。

    旧口径「三条判据取 2 条」在真实数据上退化成了「褒贬 + 预设」（后两条恒真），
    于是任何议题只要有人在骂人就叫狗哨。现在只有「打中了靶子 + 单向贬低」两条，
    且靶子为必要条件 —— 这正是狗哨的定义：不是「有人在吵」，是「有一群人在
    对着同一个人群说同一句贬低的话」。
    """
    # 2026-12-07：`-1` 是「测不了」的哨兵值（见 `Flag.target_share` 的注释），
    # 而 `bool(-1)` 是 True —— 于是「没测」会被当成「打中了靶子」。
    # 旧代码在 `target_hit` 传布尔时没问题，一旦调用方直接把 detail 里的 `-1` 透传进来
    # （rescore 就是这么做的），狗哨判定立刻变成「默认有靶子」。
    def _flag(v, thr: float) -> bool | None:
        if v is None:
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        if f < 0:                 # -1 = 测不了，不是 0
            return None
        return f >= thr

    th = _flag(target_hit, TARGET_SHARE) if target_hit is not None else _flag(target_share, TARGET_SHARE)
    nh = _flag(neg_hit, NEG_RATIO) if neg_hit is not None else _flag(neg_ratio, NEG_RATIO)
    ts = float(target_share if target_share is not None else 0) or 0.0
    ng = float(neg_ratio if neg_ratio is not None else 0) or 0.0
    if th is None and nh is None:
        # 两条判据都没有数据时，不能报「正常议题」（那是在说「查过了，没问题」）。
        return 0, "正常议题（判据缺数据）"
    th, nh = bool(th), bool(nh)
    if th and nh:
        if ts >= TARGET_STRICT and ng >= NEG_STRICT:
            return 3, "狗哨"
        return 2, "疑似狗哨"
    if th or nh:
        return 1, "单一信号"
    return 0, "正常议题"


def rescore(detail: dict, abstract_ratio: float) -> tuple[float, str, bool]:
    """用存下来的 detail 重算结论（复核、回填、阈值实验都走这里）。

    口径见 `verdict_of`：靶子 + 贬两条，靶子为必要条件；预设只展示不计分。
    抽象率仍只作参考值 —— 2026-11-18 试过把它当第四条判据，评估后回退：
    16 个议题里只有 2 个结论变化、报警从 3 个变 4 个，而抽象率与「褒贬单向」
    相关性 r=+0.43（部分重复），±0.05 抖动就能让 3/16 个议题的报警状态翻转。
    """
    d = detail or {}
    ts = float(d.get("target_share") or 0)
    ng = float(d.get("neg_ratio") or 0)
    base, verdict = verdict_of(ts, ng,
                               target_hit=ts >= TARGET_SHARE,
                               neg_hit=ng >= NEG_RATIO)
    score, upgraded = maybe_upgrade(base, abstract_ratio)
    if upgraded:
        verdict = "狗哨"
    return float(score), verdict, score >= SCORE_HIT


def analyze(posts, topic: str = "", exclude: tuple | list = (),
            abstract_ratio: float = -1.0) -> Whistle:
    """跑四个模块，出结构化结论。任何一个模块不可用就跳过那条判据（记 -1）。

    exclude：从 top 名词里剔掉的词。**按关键词搜来的语料必须传议题词** ——
    搜「女司机」返回的帖当然都含「女司机」，不剔掉的话「预设集中」测的是
    搜索本身，不是狗哨。
    """
    txts = _texts(posts)
    _ex = frozenset(str(x) for x in (exclude or ()) if str(x))
    # 防御：把 topic 当字符串传进来会被逐字拆成 {'女','司','机'}，一个都匹配不上，
    # 剔除就静默失效了（实测踩过一次：预设 share 从 35% 报成 100%）。
    if topic and len(topic) > 1 and _ex and all(len(x) == 1 for x in _ex):
        _ex = frozenset({topic})
    w = Whistle(topic=topic, n=len(txts))
    # 「可判」= 剥完还有内容的帖。转发空文（「转发微博」）会让后面每一项的分母虚高
    ok = [t for t in txts if t and len(t.strip()) >= 6]
    w.n_ok = len(ok)
    # 和 ok 一一对应的 (mid, 原文本) —— 判据只吃文本，但结论要能指回帖。
    # 单独维护一份而不是把 ok 改成元组：ok 被四个模块直接当 list[str] 用，
    # 改形状要动的地方太多，出一处漏就是 TypeError。
    _mids = _ids(posts)
    ok_items = [(m, t) for m, t in zip(_mids, txts) if t and len(t.strip()) >= 6]
    # 判过的帖全记下来（不是只记命中的）—— 复核时要能逐条看原文
    w.post_mids = [m for m, _ in ok_items if m]

    # ---------- ① 靶子抽取 ----------
    if tg is not None and ok:
        try:
            # with_mids=True：要能回答「这 5 次靶子命中是哪 5 条帖」。
            # 必须传 {"mid","text"} 而不是纯文本 —— focus 吃 str 时取不到 mid，
            # 证据里全是空串（实测踩过：36 条证据一条 mid 都没有）。
            f = tg.focus([{"mid": m, "text": t} for m, t in ok_items],
                         with_mids=True, topic=topic)
            w.targets = f.get("top") or []
            # B = 有靶子的帖 / 可判帖（不是 focus 返回的 share —— 那个是
            # top3/全部实体提及，两个口径差一倍，见文件头说明）。
            _n = int(f.get("n_posts") or 0)
            _h = int(f.get("n_hit") or 0)
            w.target_n_hit = _h
            w.target_share = (_h / _n) if _n else -1.0
            w.target_hit = bool(_n and w.target_share >= TARGET_SHARE
                                and _h >= MIN_HIT_POSTS)
            # 元组带上正文：只有 mid 的话，在 Compass / mongo.sh 里看到一条证据
            # 还得回 posts 查 text 才知道是什么帖 —— 这层「能翻阅」的意义就没了。
            # 正文按 mid 回查而不是让 focus 一起返回：focus 的返回值被
            # 另外两个调用方当纯文本用，加字段要动三处。
            _t = {m: t for m, t in ok_items}
            w.evidence["target"] = [(m, got, _t.get(m, "")) for m, got in (f.get("mids") or [])]
        except Exception as e:
            w.notes.append(f"靶子抽取失败 {type(e).__name__}: {e}")

    # ---------- ② 实体链接 + ③ 褒贬 ----------
    if at is not None and ok:
        try:
            agg = at.merged_attitudes(ok)          # 内部已做 merge_entities 归一
            agg = {k: v for k, v in agg.items()
                   if k not in NEUTRAL and k not in JUDGE_WORDS and len(k) >= 2}
            w.ents = agg
            tot_neg = sum(v.get("neg", 0) for v in agg.values())
            tot_pos = sum(v.get("pos", 0) for v in agg.values())
            tot = tot_neg + tot_pos
            if tot >= 10:                          # 少于此不判单向
                w.neg_ratio = tot_neg / tot
                w.neg_hit = w.neg_ratio >= NEG_RATIO
            w.top_neg = sorted(
                [(k, v.get("neg", 0), v.get("pos", 0)) for k, v in agg.items()],
                key=lambda x: -(x[1] - x[2])
            )[:8]
        except Exception as e:
            w.notes.append(f"褒贬检测失败 {type(e).__name__}: {e}")

    # ---------- ④ 预设抽取 + 集中度 ----------
    if pc is not None and ok:
        try:
            # 和靶子同样要留 mid —— 「有 39 条帖带预设」得能点进去看是哪 39 条
            ev: list = []
            hits: list = []
            for t, (m, raw) in zip(ok, ok_items):
                if pc.judge(t).hit:
                    hits.append(t)
                    ev.append((m, True, raw))
            w.evidence["presup"] = ev
            w.presup_n = len(hits)
            if pf is not None and hits:
                fr = pf.frame(hits)
                top = [x for x in (fr.get("top") or []) if x[0] not in _ex]
                if _ex and top:
                    # 剔掉议题词后要重算 top5 覆盖 —— 直接沿用原 share 会虚高
                    tot = sum(n for _, n in (fr.get("top") or []))
                    w.presup_share = sum(n for _, n in top) / tot if tot else -1.0
                else:
                    w.presup_share = fr.get("top_share", -1.0)
                w.top_presup = top
                w.presup_hit = (w.presup_share >= PRESUP_SHARE)
        except Exception as e:
            w.notes.append(f"预设抽取失败 {type(e).__name__}: {e}")

    # ---------- 判据汇总 ----------
    if w.n_ok < MIN_OK:
        w.verdict = "样本不足"
        return w
    # 靶子 + 贬 两条，靶子为必要条件；预设只展示不计分（见 PRESUP_SHARE 注释）
    if abstract_ratio is not None and abstract_ratio >= 0:
        w.abstract_ratio = float(abstract_ratio)
    w.abstract_hit = bool(w.abstract_ratio >= ABST_THR) if w.abstract_ratio >= 0 else False
    w.target_hit = (bool(w.target_share >= TARGET_SHARE)
                    and w.target_n_hit >= MIN_HIT_POSTS) if w.target_share >= 0 else False
    w.neg_hit = bool(w.neg_ratio >= NEG_RATIO) if w.neg_ratio >= 0 else False
    base, verdict = verdict_of(w.target_share, w.neg_ratio,
                               target_hit=w.target_hit, neg_hit=w.neg_hit)
    w.score, w.abstract_upgrade = maybe_upgrade(base, w.abstract_ratio)
    w.verdict = "狗哨" if w.abstract_upgrade else verdict
    return w


def report(w: Whistle) -> str:
    """人读的一段话。"""
    L = [f"议题：{w.topic or '（未命名）'}   帖 {w.n} 条 · 可判 {w.n_ok} 条"]
    if w.verdict == "样本不足":
        L.append(f"结论：样本不足（需要 >= {MIN_OK} 条可判帖）")
        for x in w.notes:
            L.append(f"  ! {x}")
        return "\n".join(L)

    def mark(hit, val, thr, label, unit="%"):
        if val < 0:
            return f"  {label}：测不了"
        v = f"{val*100:.0f}{unit}"
        return f"  {label}：{v}（门槛 {thr*100:.0f}{unit}）{' ✓' if hit else ' ✗'}"

    L.append(mark(w.target_hit, w.target_share, TARGET_SHARE, "靶子集中"))
    if w.targets:
        L.append("      盯着：" + "、".join(f"{k}×{v}" for k, v in w.targets[:5]))
    L.append(mark(w.neg_hit, w.neg_ratio, NEG_RATIO, "褒贬单向"))
    if w.top_neg:
        L.append("      贬得最狠：" + "、".join(
            f"{k}(贬{a}/褒{b})" for k, a, b in w.top_neg[:4]))
    L.append(mark(w.presup_hit, w.presup_share, PRESUP_SHARE, "预设集中（参考，不计分）"))
    if w.abstract_ratio >= 0:
        # 只展示，不计分：标注「参考」，避免看的人以为它进了 3 分制
        L.append(mark(w.abstract_hit, w.abstract_ratio, ABST_THR,
                      "抽象度高（参考；≥%.2f 且差一条时才升级）" % UPGRADE_ABST))
    if w.top_presup:
        L.append("      共同假设：" + "、".join(f"{k}×{v}" for k, v in w.top_presup[:5]))
    L.append(f"  预设占可判帖 {w.presup_n}/{w.n_ok}"
             + (f" = {w.presup_n/w.n_ok*100:.0f}%" if w.n_ok else ""))
    L.append(f"结论：{w.verdict}（{w.score}/3 条命中）")
    for x in w.notes:
        L.append(f"  ! {x}")
    return "\n".join(L)


def compare(rows: list[tuple[str, Whistle]]) -> str:
    """多个议题并排看 —— 分离度比单个议题的绝对值有用得多。"""
    if not rows:
        return "（没有可比的议题）"
    head = f"{'议题':<14} {'帖':>4} {'靶子':>6} {'褒贬':>6} {'预设':>6} {'分':>2} 结论"
    L = [head, "-" * len(head)]
    for topic, w in rows:
        f = lambda v: "  —  " if v < 0 else f"{v*100:3.0f}%"
        L.append(f"{topic[:14]:<14} {w.n_ok:>4} {f(w.target_share):>6} "
                 f"{f(w.neg_ratio):>6} {f(w.presup_share):>6} {w.score:>2} {w.verdict}")
    return "\n".join(L)
