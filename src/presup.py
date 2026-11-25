"""预设抽取：把「藏进前提里的结论」提出来。

和另外几个判据的分工：

  early.py     「这个说法是不是假的」     —— 要事实核查
  stance.py    「在打谁」               —— 要假想敌
  target_infer 「敌意指向谁」            —— 要靶子
  juxta.py     「两件事并置在暗示什么」   —— 要转折
  presup.py    「把什么当成了既定事实」   ← 这个

预设（presupposition）和其他隐含义的区别：**它不随否定、疑问、情态而消失**。
  「卫生巾终于塌了」→ 预设「之前没塌 / 本该早些处理」
  「卫生巾终于没塌」→ 同一个预设，还是「之前没塌」
  「卫生巾终于塌了吗？」→ 还是
这个性质叫投射（projection），是判断「这到底算不算预设」的唯一硬标准。

为什么语篇级才有意义：
  单条帖的预设是正常的（新闻写作里「终于」天天用）。
  但一批帖各自说不同的话、却在给读者植入**同一个未证实的前提** ——
  这就是框架植入。没有一条在造谣，合起来是一个主张。

参考：
  许光灿《汉语预设触发语系统探索》2024 —— 触发语利用自身词义提示听者
    从「预设体现成分」中推导出预设命题。
  Sieker et al. 2025 (FLEX) —— 假预设检测，触发语 7 类 × 嵌入语境 3 类。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

import jieba
import jieba.posseg as pseg

# --------------------------------------------------------------------------
# 触发语表
#
# 只收「能把未证实的前提包装成既定事实」的三类。全量实测密度（150 万条）：
#   change  8.61%   factive  6.31%   eval  2.24%
# 这三类是**硬触发**，即出现就一定有预设；不含「定指」（15.4% 里绝大多数是
# 回指，如「那些人」指前文已出现的人，不引入新前提）。
#
# 每类记的不是「触发语」而是「它预设了什么形状的东西」——
# 决定下游怎么聚合。
# --------------------------------------------------------------------------
TRIGGERS: dict[str, dict] = {
    # 预设：存在一个「本该如此但没有」的前状态
    #
    # 第一版收了「已经 / 开始 / 停止 / 恢复 / 仍然 / 不再」，全量密度冲到 8.6%，
    # 但在六份事件上 514 句只抽到 21 个预设，且几乎全是普通时间副词
    # （「下来已经重度贫血了」）——**普通用法淹掉了真预设**。
    # 只留带「反常 / 应该更早」色彩的，这一类才真的预设前状态。
    "change": {
        "words": ("终于", "总算", "早就", "至今", "一直以来", "从来",
                  "还在", "又开始", "还没", "竟然还", "居然还"),
        "presupposes": "存在一个反常的前状态",
        "example": "卫生巾终于要塌了 → 预设「本来就该塌 / 之前一直在拖」",
    },
    # 预设：补足语的内容是真的
    #
    # 同样瘦身：去掉「知道 / 明白 / 看出 / 记得 / 忘记 / 发现」这些认知动词 ——
    # 「我就知道…」预设的其实是说话人的先见，不是补足语为真，属于另一回事。
    # 留下的都是「说出这件事就等于承认它是事实」的动词。
    "factive": {
        "words": ("承认", "供认", "证实", "查实", "坦言", "自曝",
                  "曝光", "揭露", "指出", "透露"),
        "presupposes": "补足语的内容是真的",
        "example": "黄仁勋承认出轨 → 预设「出轨成立」（不需要证据）",
    },
    # 预设：这不该发生（规范性指控，不需要论证）
    #
    # 去掉「果然 / 简直 / 真是」—— 它们表感叹不表规范违反，
    # 「真是好领导」是反讽（归 irony.py），不是预设。
    "eval": {
        "words": ("居然", "竟然", "甚至", "偏偏", "没想到",
                  "还敢", "还有脸", "也好意思", "竟然还", "居然还"),
        "presupposes": "存在一条被违反的规范",
        "example": "居然还有人替商家说话 → 预设「替商家说话是错的」",
    },
}

# 触发语前找主语时，跳过这些（量词、副词、连词、标点）
_SKIP_POS = {"d", "p", "c", "u", "ul", "uj", "y", "e", "o", "q", "m", "r", "x", "w"}
# 名词类词性
_NOUN_POS = {"n", "nz", "nr", "ns", "nt", "nw", "vn", "an", "j", "l", "i", "eng"}

SUBJ_WINDOW = 14        # 触发语往前找主语的最大字符数
# 4 不是 10：「卫生巾终于塌了」只有 7 字 —— 预设句天然短，
# 门槛卡在 10 会把最典型的例子全挡在外面（第一版就是这么错的）。
MIN_CHARS = 4
MAX_CARRIER = 80        # 承载句截断长度

# 句界
RE_SENT = re.compile(r"[^。！？!?；;\n]{4,200}")
# HTML / URL
RE_HTML = re.compile(r"<[^<>]{0,400}>")
RE_HTML_TAIL = re.compile(r"<[^<>]{0,400}$")     # 行尾被截断的标签
RE_URL = re.compile(r"https?://\S+")
RE_TAG_ATTR = re.compile(r"\b(?:href|src|alt|class|style|data-[a-z-]+)=\"[^\"]{0,200}\"")
# 转发链前缀：`// @某人 :` / `//@某人:`（含全角冒号）
RE_CHAIN = re.compile(r"(?:/{1,2}\s*@[^\s:：]{1,20}\s*[:：]\s*)")
RE_AT_HEAD = re.compile(r"^@[^\s:：]{1,20}\s*[:：]\s*")


def clean(text: str) -> str:
    t = text or ""
    # 转发链必须**循环**剥：「// @A :// @B :正确的// @C :// @D :同意」剥一次
    # 只去掉最外层，剩下还是别人的话（实测 400 条里有 2 条这么漏的）。
    while True:
        t2 = RE_CHAIN.sub(" ", t)
        if t2 == t:
            break
        t = t2
    t = RE_AT_HEAD.sub(" ", t)
    # HTML 两轮：微博原文里 `<a href="https://...` 常被截断，没有闭合 `>`，
    # 单靠 `<[^<>]*>` 剥不掉；再剥掉属性残留和孤立的 `<`/`>`。
    for _ in range(2):
        t = RE_HTML.sub(" ", t)
        t = RE_HTML_TAIL.sub(" ", t)
        t = RE_TAG_ATTR.sub(" ", t)
    t = re.sub(r"[<>]", " ", t)
    t = RE_URL.sub(" ", t)
    # 话题标签只剥 # 保留内容（标签里常有预设承载的词）
    t = re.sub(r"#([^#]{1,60})#", r" \g<1> ", t)
    return re.sub(r"\s+", " ", t).strip()


def _subj_before(text: str, pos: int) -> str:
    """触发语位置 pos 往前找最近的名词短语。找不到返回空串。

    不用 BIO 模型：这里只要「话题是什么」，不需要实体边界精确 ——
    抽错一个字的代价是多聚一组，不是误报。
    """
    if pos <= 0:
        return ""
    head = text[:pos]
    lo = max(0, pos - SUBJ_WINDOW)
    seg = head[lo:]
    words = [(w, f) for w, f in pseg.cut(seg) if w.strip()]
    if not words:
        return ""
    # 从右往左取连续的名词串（最多 3 个词）
    out: list[str] = []
    for w, f in reversed(words):
        flag = f[:2] if f.startswith("n") else f
        if flag in _NOUN_POS or f.startswith("n"):
            out.insert(0, w)
            if len(out) >= 3:
                break
        elif w in _SKIP_POS or f in _SKIP_POS:
            if out:
                break          # 名词串后面遇到修饰词，串结束
            continue           # 还没进名词串，允许跳过
        else:
            if out:
                break
    return "".join(out)


def _subj_after(text: str, pos: int) -> str:
    """触发语位置之后取最近的成分。给 factive 用。

    factive 动词的**补足语**才是被预设为事实的内容，施动者不是：
      「黄仁勋承认出轨」→ 预设「出轨成立」，不是「黄仁勋成立」
    第一版只往前找，把「出轨」这类全丢了。
    """
    tail = text[pos:]
    # 跳过触发语本身（调用方从触发语结尾传 pos）
    words = [(w, f) for w, f in pseg.cut(tail[:SUBJ_WINDOW]) if w.strip()]
    out: list[str] = []
    for w, f in words:
        flag = f[:2] if f.startswith("n") else f
        # 补足语可以是动词短语（「承认出轨」「发现被骗」），不只名词
        if flag in _NOUN_POS or f.startswith("n") or f in ("v", "vn", "a", "an"):
            out.append(w)
            if len(out) >= 3:
                break
        elif out:
            break
    return "".join(out)


@dataclass
class Presup:
    kind: str            # change / factive / eval
    trigger: str
    carrier: str         # 承载预设的那句话（原文截断）
    subject: str = ""    # 预设说的是谁
    presupposes: str = ""  # 这类预设的通用形状

    @property
    def ok(self) -> bool:
        return bool(self.trigger and self.carrier)

    def headline(self) -> str:
        subj = self.subject or "（无主语）"
        return f"{subj} ← {self.trigger} ［{self.kind}］"


def presup_of(text: str) -> list[Presup]:
    """抽一句话里所有预设。返回按出现顺序，同一类只留第一条。

    空文本 / 太短 / 无触发语 → 空列表（不是异常）。
    """
    t = clean(text)
    if len(t) < MIN_CHARS:
        return []

    out: list[Presup] = []
    seen: set[str] = set()
    for sent in RE_SENT.findall(t):
        for kind, cfg in TRIGGERS.items():
            if kind in seen:
                continue
            for w in cfg["words"]:
                i = sent.find(w)
                if i < 0:
                    continue
                # factive 的预设内容是补足语（在触发语后面）；
                # change / eval 预设的是「前状态」「被违反的规范」，主语在前面。
                subj = (_subj_after(sent, i + len(w)) if kind == "factive"
                        else _subj_before(sent, i))
                out.append(Presup(
                    kind=kind,
                    trigger=w,
                    carrier=sent[:MAX_CARRIER],
                    subject=subj,
                    presupposes=cfg["presupposes"],
                ))
                seen.add(kind)
                break
    return out


def spans_of_text(posts: Iterable[str]) -> list[Presup]:
    out: list[Presup] = []
    for p in posts:
        out.extend(presup_of(p))
    return out


# --------------------------------------------------------------------------
# L2：语篇级聚合
#
# 判据不是「预设对不对」（那要事实核查），而是
#   「这批帖是不是在共享同一个前状态」。
# 和 focus()（靶子集中度）同构：focus 测「骂谁」，frame 测「假设了什么」。
# --------------------------------------------------------------------------

FRAME_MIN_POSTS = 8       # 少于 8 条帖不下结论
FRAME_MIN_HITS = 6        # 少于 6 条带预设的帖不下结论
FRAME_SHARE = 0.30        # 同一主语占全部预设 >= 30% 才算「共享」
FRAME_KIND_SHARE = 0.50   # 且同一类触发语也占主导

# 抽出的主语可能是这些空词，单独聚没意义
EMPTY_SUBJ = {"", "这", "那", "他", "她", "它", "我", "你", "们",
              "有人", "大家", "别人", "所有人", "很多人", "部分", "一些"}


def frame(posts: Iterable[str]) -> dict:
    """跨帖预设聚合。

    返回 {top, share, kind, kind_share, n_posts, n_hit, enough, framed}
    不够量时 share = -1.0（**不是 0**），0 会被读成「测了，很分散」。
    """
    texts = [t for t in posts if t]
    n_posts = len(texts)
    items = spans_of_text(texts)
    n_hit = len(items)

    res = {"top": "", "share": -1.0, "kind": "", "kind_share": -1.0,
           "n_posts": n_posts, "n_hit": n_hit, "enough": False, "framed": False}
    if n_posts < FRAME_MIN_POSTS or n_hit < FRAME_MIN_HITS:
        return res

    # 主语计数（剔空主语）
    subj: dict[str, int] = {}
    kind: dict[str, int] = {}
    for it in items:
        kind[it.kind] = kind.get(it.kind, 0) + 1
        s = it.subject.strip()
        if s and s not in EMPTY_SUBJ and len(s) >= 2:
            subj[s] = subj.get(s, 0) + 1

    if not subj:
        res["enough"] = True       # 量够，但没有可聚合的主语
        return res

    top_s, top_n = max(subj.items(), key=lambda kv: (kv[1], kv[0]))
    top_k, top_kn = max(kind.items(), key=lambda kv: (kv[1], kv[0]))

    res.update({
        "top": top_s,
        "share": round(top_n / len(items), 3),
        "kind": top_k,
        "kind_share": round(top_kn / len(items), 3),
        "enough": True,
    })
    res["framed"] = res["share"] >= FRAME_SHARE and res["kind_share"] >= FRAME_KIND_SHARE
    return res


def frame_note(posts: Iterable[str]) -> str:
    """集中时给一句话，否则空串。"""
    f = frame(posts)
    if not f["enough"] or not f["framed"]:
        return ""
    kind_cn = {"change": "前状态", "factive": "既定事实", "eval": "被违反的规范"}
    return (f"预设集中 {f['share']:.0%}（{f['n_hit']}/{f['n_posts']} 条有预设），"
            f"共同假设「{f['top']}」的{kind_cn.get(f['kind'], f['kind'])}")


def report(items: list[Presup], limit: int = 10) -> str:
    """给人看的一段。"""
    if not items:
        return "（没有抽到预设）"
    lines = [f"{len(items)} 个预设："]
    for it in items[:limit]:
        lines.append(f"  [{it.kind}] {it.trigger} · {it.headline()}")
        lines.append(f"        预设：{it.presupposes}")
    if len(items) > limit:
        lines.append(f"  ……另有 {len(items) - limit} 个")
    return "\n".join(lines)
