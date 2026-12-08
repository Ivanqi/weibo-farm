"""谣言检测：一批帖里，同一断言被多少个**独立账号**说过。

和 `src/early.py` 的分工，写在两边的 docstring 里也是同一条线：

    early   单帖。这条的断言结构可疑吗？可检验指称 / 无材料 / 丢举证责任 / 撞事实库。
            不需要样本量，1 条也能跑。
    rumor   跨帖。这个断言在这批帖里重现了几次、是不是同一份稿子？
            需要一批帖，1 条跑不了。

**为什么需要跨帖这一层**：一条帖说「某公司裁员 3000 人」，结构上就是一个正常断言 ——
新闻也是这么写的。只有当它在若干账号上用近乎相同的措辞出现、而**没有一个给出材料**，
才叫「谣言在传播」。单帖判不了这件事，这是定义问题不是模型问题。

## 三个量

1. **独立账号数** —— 转发不算。`retweeted_status` 来的帖在入库时已经按 mid 去重，
   这里再看一次 uid 去重：同一个号发三遍是刷屏，不是扩散。
2. **措辞重合度** —— 4-gram Jaccard。中文里改一两个字不算改写，
   但整句重排就换了一次表达，那是两个人在说同一件事，不是同一个人说两遍。
3. **有没有材料** —— 链接、文号、通报、判决书、记者署名、来源标注。
   **这一条是判定谣言的关键**：有材料的断言是「待核新闻」，没材料的才是「谣言」。

## 不下结论的地方

「有没有材料」只能看见**文本里**的材料。截图里带链接、视频里有通报画面，
文本检测看不见。所以材料缺失只能当负分项，不能当定罪项 ——
最终它给的是「这条断言在 X 个号上以近乎相同措辞出现，且都没给材料」，
剩下的事（去查）由 `early.py` 的 `verify_todo` 交给人。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from itertools import combinations

# ---------------------------------------------------------------- 常量
NG = 4                       # n-gram 长度
MIN_CLUSTER = 3              # 至少几个独立账号才算「在传播」
MIN_CHARS = 12               # 太短的断言没法比（「他被抓了」）
COH_MIN = 0.34               # 簇内平均相近度下限。低于它就是「同一个话题、各说各的」
                             # 而不是「同一条断言在传」——并查集的链式尾巴都在这档
CLUSTER_THR = 0.45           # 4-gram Jaccard 到这个值算同一断言（字面复制）
NOUN_THR = 0.34              # 名词 overlap 到这个值算同一断言（换人重写）
MAX_PAIRS = 4000             # 两两比对的成本上限，超过就退化成按首句哈希分组

# 2026-11-23 重定分档：1424 条真实判定里旧口径（score>=0.6 即「疑似谣言」）命中 84%。
# 原因是 score = breadth × bare × hedge，而这几个议题里「不给来源」几乎恒真
# （bare≈1），breadth 在 spread>=5 就拉满 —— 所以只要有人复读同一句话就是 1.0。
# 实测 spread p50=7 / p90=34，cohesion p50=0.64，单看任一维度都分不开。
# 新口径同时要求「够多人 + 真的在逐字复读」：
#   疑似谣言：spread>=10 且 cohesion>=0.55  → 1424 格里 8.1%
#   需核查：  spread>=8  且 cohesion>=0.45  → 约 20%
SUSPECT_SPREAD = 10
SUSPECT_COH = 0.55
CHECK_SPREAD = 8
CHECK_COH = 0.45

RE_MATERIAL = re.compile(
    r"(https?://|网页链接|原文链接|点击查看|详见|来源[:：]|记者|通讯员|"
    r"通报|公告|文件|文号|判决书|裁定书|行政处罚|公示|公示期|"
    r"信用中国|天眼查|企查查|年报|财报|截图|录音|视频)"
)
# 这些词出现在断言里，说明发帖人自己在给断言打折扣 —— 那不是谣言，
# 是「我听说」。真正的谣言说得比新闻还肯定。
RE_HAN = re.compile(r"[一-龥]")
# 纯转发：正文以 // 或 Repost 开头。剥掉转发链之后剩下的字是**原作者的**，
# 不是转发者的独立表达。四个号转同一条评论，看起来像「四个人说同一件事」，
# 实际是「一个人的话被转了四次」—— 这是传播，不是独立来源。
RE_PURE_REPOST = re.compile(r"^\s*(?://|Repost|转发微博|轉發微博|[转发])")
RE_ONLY_CHAIN = re.compile(r"^(?:\s*(?://|Repost|转发微博)\s*)+$")


_STOP_NOUN = frozenset("""
问题 情况 事实 东西 事情 方面 地方 时候 样子 水平 质量 价格 态度 行为 做法
想法 感觉 这个 那个 什么 怎么 为什么 已经 一直 现在 今天 昨天 明天 时间 网友
大家 自己 我们 你们 他们 她们 一个 一些 这种 那种 这些 那些 好多 好几 厘米
根本 实际 只有 不是 就是 还是 可以 应该 需要 觉得 认为 知道 看到 听说
中国 中国人 女人 男人 女性 男性 孩子 小孩 大人 老人 网友 大家 生活 工作
事情 问题 情况 东西 消息 内容 报道 记者 新闻 事件 社会 国家 政府 部门
单位 公司 企业 人员 时候 方面 地方 样子 视频 图片 微博 转发 评论 点赞
关注 链接 详情 全文 网页 文章 今天 昨天 明天 现在 一下 一些 好多 好几
因为 所以 但是 如果 虽然 而且 已经 这种 那种 一个 我们 你们 他们 她们
""".split())
_keycache: dict[str, frozenset[str]] = {}

def keys_of(text: str) -> frozenset[str]:
    """聚类键：整句的名词。

    为什么不用 4-gram：同一谣言的五种真人说法，4-gram Jaccard 最大 0.075，
    门槛是 0.45 —— 一条都进不来。跨族也是 0，同族跨族没区别，等于没信号。
    合成场景能到 0.9 只因为那是「同一句 + 后缀」，真实谣言是换人重写的。

    为什么不用 attitude 抽的实体：实体边界不稳。「卫生巾长度普遍缩水」抽出
    的实体是「卫生巾长度」，另一条只抽到「卫生巾」；「某乳业公司用皮革水解
    蛋白冒充奶粉」整句粘成一个实体，「奶粉」被吞掉。拿它当键会把同一个东西
    切成不同碎片。

    整句名词在三个家族上的实测：同族过门槛 14/19，跨族 0/3。
    """
    k = _keycache.get(text)
    if k is not None:
        return k
    try:
        import jieba.posseg as pseg
        out = set()
        for w, f in pseg.cut(text):
            if len(w) < 2 or w in _STOP_NOUN:
                continue
            if f[0] in "na" or f in ("ns", "nt", "nz", "vn", "an", "j"):
                out.add(w)
    except Exception:                                    # noqa: BLE001
        out = set()
    k = frozenset(out)
    if len(_keycache) > 20000:
        _keycache.clear()
    _keycache[text] = k
    return k


def _near(a: frozenset, b: frozenset, thr: float = NOUN_THR,
          idf: dict | None = None) -> bool:
    """两条帖是不是在说同一件事。

    纯数名词会过度合并：微博里任意两条社会议题帖都共享「中国」「女人」「孩子」
    这几个词，实测能把 71 条毫无关系的帖连成一簇。泛化词靠 `_STOP_NOUN` 处理，
    具体词（奶粉 / 化工厂 / 卫生巾）本身在表外，共享它们才算。

    试过在批内算 IDF，那是错的 —— 同一件事的核心词在簇内必然高频
    （皮革族「奶粉」出现在 4/5 条 → idf 0.288），反而被压下去，spread 从 5 掉到 2。
    """
    if not a or not b:
        return False
    inter = a & b
    if not inter:
        return False
    return len(inter) / min(len(a), len(b)) >= thr


def is_pure_repost(text: str) -> bool:
    """这条帖除了转发链之外，自己有没有说话。"""
    raw = (text or "").strip()
    if not raw:
        return True
    if RE_ONLY_CHAIN.match(raw):
        return True
    if RE_PURE_REPOST.match(raw):
        # 以 // 开头，且 // 之前没有自己的话 —— 那就是纯转
        # （前面有字的形如「说两句 //@A:…」，要先剥链子看剩多少）
        return True
    return False
RE_TAIL_JUNK = re.compile(r"(containerid|type%3D|m\.weibo\.cn|weibo\.com|&quot;|&amp;|&#|http)")
RE_HEDGE = re.compile(
    r"(据说|听说|网传|疑似|传言|有消息称|据传|坊间|未证实|有待核实|"
    r"不清楚|不确定|可能是|也许|大概)"
)


def _body(text: str) -> str:
    """去掉话题标签、转发链、HTML、URL，只留断言本身。

    必须借 `presup_clf.plain()`：微博原文里 `<a href="...">` 大量是被截断的
    （没有闭合 `>`），`<[^<>]*>` 剥不掉，会残留成 `m.weibo.cn/search?containerid=...`。
    第一版自己写了三条正则，结果所有断言都成了 URL 前缀 —— 而且 `RE_MATERIAL`
    把残留的 `https://` 当成「有材料」，整批数据全判 0。
    """
    try:
        from .presup_clf import plain
        t = plain(text or "")
    except Exception:
        t = text or ""
    t = re.sub(r"//\s*@[^:：]{1,20}[:：]", " ", t)
    t = re.sub(r"#[^#]{1,60}#", " ", t)
    t = re.sub(r"@[一-龥A-Za-z0-9_\-]{1,20}", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _grams(s: str) -> set[str]:
    s = re.sub(r"\s+", "", s)
    if len(s) <= NG:
        return {s} if s else set()
    return {s[i:i + NG] for i in range(len(s) - NG + 1)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if not inter:
        return 0.0
    return inter / (len(a) + len(b) - inter)


RE_QUESTION = re.compile(r"[？?]\s*$")
RE_HYPOTHETICAL = re.compile(r"(如果|要是|假如|倘若|万一|巴不得|但愿|好想|真希望|希望有|"
                             r"要是我|换我|让我遇到)")
RE_STANCE_TAIL = re.compile(r"(吧|啊|呀|呢|嘛|哦|哟|哈|了)[！!。.\s]*$")
RE_IMPERATIVE = re.compile(r"^(支持|反对|必须|应该|建议|呼吁|要求|希望|请|别|不要|赶紧)")
# 用 chr(10) 拼，别写字面量 —— bash heredoc 会把 "\n" 变成真换行断在源码里（第四次踩）
# 问号故意留在句内：它是「这句是反问」的唯一标记，当分割符吃掉就判断不出来了
# （「考公是为了什么？还会为人民服务嘛？」被切成两句都不带问号 → 误判成断言）
_SPLIT = "[。！!；;" + chr(10) + "]"

def _sentences(text: str) -> list[str]:
    body = _body(text)
    out = [x.strip() for x in re.split(_SPLIT, body) if x.strip()]
    return out or ([body.strip()] if body.strip() else [])

def is_assertion(text: str) -> bool:
    """这条帖在陈述一件可核查的事，还是在表达态度。

    判谣言要的是「同一件未经核实的事被多人各自说出」。但「我要是遇到这种
    司机我真的会嫁给她的」被转三遍、以及「考公是为了什么？还会为人民服务嘛？」
    被三种问法说出来，都不是这件事 —— 它们是同一份情绪的复读。

    实测这两个簇正好是当时唯二的误报（score 0.333、auto_hit=1）。区分方法很土：
    反问、假设、祈使都不是断言。超过一半的分句是这三类，整条就不算断言。
    """
    sents = _sentences(text)
    if not sents:
        return False
    ok = 0
    for st in sents:
        if RE_QUESTION.search(st):
            continue
        if RE_HYPOTHETICAL.search(st):
            continue
        if RE_IMPERATIVE.search(st) and RE_STANCE_TAIL.search(st):
            continue
        if len(re.findall(r"[一-龥]", st)) < 5:
            continue
        ok += 1
    return ok >= max(1, len(sents) / 2)


def has_material(text: str) -> bool:
    return bool(RE_MATERIAL.search(text or ""))


def is_hedged(text: str) -> bool:
    return bool(RE_HEDGE.search(_body(text)))


# ---------------------------------------------------------------- 簇
@dataclass
class Cluster:
    """一组在说同一件事的帖。"""
    claim: str = ""                       # 代表断言（簇里最长的那条）
    mids: list[str] = field(default_factory=list)
    accounts: list[str] = field(default_factory=list)   # uid 去重
    names: list[str] = field(default_factory=list)
    n_posts: int = 0
    n_reposts: int = 0                    # 其中纯转发的帖数（算传播不算独立来源）
    n_material: int = 0                   # 给了材料的帖数
    n_hedge: int = 0                      # 自己打了折扣的帖数
    n_stance: int = 0                     # 表态帖（反问/假设/祈使）：不算独立来源
    cohesion: float = 0.0                 # 簇内平均包含度（旧口径，保留对照）
    center: float = 0.0                   # 簇内断言中心度（新口径，判定用它）
    n_anchor: int = 0                     # 带可核查锚点（时间/金额/机构/转述）的断言数

    @property
    def spread(self) -> int:
        return len(self.accounts)

    @property
    def material_ratio(self) -> float:
        return self.n_material / self.n_posts if self.n_posts else 0.0

    @property
    def score(self) -> float:
        """0~1。三个因子相乘，任一为 0 就整个为 0。

        - 广度：1 个号 0 分，5 个号拉满。3 个号 = 0.4，够进「关注」。
        - 材料：全给材料 = 0 分（那是新闻）。全没给 = 1 分。
        - 确信度：自己说「据说」「网传」的，减半 —— 那不是谣言，是转述。
        """
        if self.spread < 2:
            return 0.0
        breadth = min(1.0, (self.spread - 1) / 4.0)
        bare = 1.0 - self.material_ratio
        hedge = 1.0 - 0.5 * (self.n_hedge / self.n_posts if self.n_posts else 0.0)
        return round(breadth * bare * hedge, 3)

    @property
    def hit(self) -> bool:
        # 三条同时成立：够多独立账号、没人给来源、而且他们说的是**同一条**断言。
        # 最后这条最容易被忽略：并查集能把 70 多条谈同一议题但各说各的帖连成一簇，
        # 那时 spread 很高、材料很少，看起来像谣言，其实只是一堆讨论。
        # 实测真簇 cohesion 0.35~0.83，链式传染的假簇 0.21~0.32。
        return (self.spread >= MIN_CLUSTER
                and self.material_ratio < 0.5
                and self.cohesion >= COH_MIN)

    def headline(self) -> str:
        if not self.n_posts:
            return "无"
        extra = f"，另有 {self.n_reposts} 条纯转发" if self.n_reposts else ""
        return (f"{self.spread} 个账号独立说同一件事（共 {self.n_posts} 条{extra}，"
                f"给材料的 {self.n_material} 条）· {self.claim[:40]}")


def _star_refine(groups: dict[int, list[int]],
                 items: list, thr: float = CLUSTER_THR,
                 idf: dict[str, float] | None = None) -> dict[int, list[int]]:
    """把并查集提名的组收敛成星型：一个中心 + 只留与中心直接相近的成员。

    中心选「与组内其他成员相近条数最多」的那条（并列时取名词最多的，短句的
    名词集太小，当中心容易把长帖全甩掉）。任何与中心都不相近的成员自己离开，
    所以链式传染的尾巴会被切掉。
    """
    out: dict[int, list[int]] = {}
    for root, idxs in groups.items():
        if len(idxs) <= 2:
            out[root] = idxs
            continue

        def link(i: int, j: int) -> bool:
            return (_jaccard(items[i][2], items[j][2]) >= thr
                    or _near(items[i][3], items[j][3], idf=idf))

        best, best_n = idxs[0], -1
        for i in idxs:
            n = sum(1 for j in idxs if j != i and link(i, j))
            if n > best_n or (n == best_n and len(items[i][3]) > len(items[best][3])):
                best, best_n = i, n

        keep = [best] + [j for j in idxs if j != best and link(best, j)]
        if len(keep) < len(idxs):
            out[(root, 1)] = keep          # 换个键，免得和原 root 撞
        else:
            out[root] = keep
    return out



def centroid_cohesion(keys: list[set], majority: float = 0.5) -> float:
    """簇内「断言中心度」：先取多数帖都提到的名词当共识集，再看每条帖覆盖了多少。

    **为什么换掉两两平均**：两两包含度奖励「逐字复读」——同一个说法换三种讲法，
    两两相似度会被拉低到 0.3 以下，可它们明明是同一件事。中心度衡量的是
    「大家是否围绕同一组核心词」，与措辞无关。

    跨领域同一思路：主题模型的 topic coherence（C_v）、生物信息学的 consensus
    sequence / motif coverage、图论的 degree centrality（对着共识节点的连边）、
    社会选择里的 Fleiss' kappa（对同一「共同选项」的一致度）。

    返回 0~1；`keys` 是每条帖的名词集合。
    """
    keys = [k for k in keys if k]
    if not keys:
        return 0.0
    if len(keys) == 1:
        return 1.0
    cnt: dict[str, int] = {}
    for k in keys:
        for w in k:
            cnt[w] = cnt.get(w, 0) + 1
    need = max(1, int(len(keys) * majority) + (1 if len(keys) * majority % 1 else 0))
    core = {w for w, c in cnt.items() if c >= need}
    if not core:
        return 0.0
    return round(sum(len(k & core) / len(core) for k in keys) / len(keys), 3)

def clusters(posts: list[dict], thr: float = CLUSTER_THR,
             min_chars: int = MIN_CHARS,
             gate_out: dict | None = None) -> list[Cluster]:
    """把一批帖按断言相似度聚类。返回按 score 降序的簇。

    gate_out：传一个 dict 进来，会把「过闸统计」写进去（considered/kept/dropped/
    refill/floor），供 detail 与证据卡展示「这个议题有多少句被分类器挡掉了」。
    """
    items: list[tuple[dict, str, set[str], frozenset]] = []
    dropped: list[tuple[dict, str, float]] = []   # 被分类器挡掉、可能被兜底补回的
    n_considered = 0
    for p in posts:
        body = _body(p.get("text") or p.get("x") or "")
        # 汉字数才是内容量；残留 URL 的「长度」不算。
        if len(RE_HAN.findall(body)) < min_chars or RE_TAIL_JUNK.search(body):
            continue
        if CLAIM_MODE == "sentence":
            # 只拿最像「可核查事实陈述」的那一句进去聚类。
            # 挑不出来 = 这帖没有在陈述可核查的事，不该进谣言线。
            claim = claim_sentence(body)
            if not claim or _is_story(claim):
                # 退一档：只要像陈述就收，能不能定罪交给 tier（要求断言句≥2 且带锚点）
                weak = claim_sentence_weak(body)
                # 2026-12-07 实测：不加这道闸，「弱断言」会把日记/观点/交易/招募都收进来
                # —— 30 条命中簇人工抽看，只有 2 条含可核查信号（辟谣/通报/机构/判）。
                # 判据问的是「有没有一条可核查的说法在传」，不是「有没有一句话被很多人说」。
                if weak and not RE_VERIFIABLE.search(weak):
                    weak = ""
                if not weak or _is_story(weak):
                    continue
                claim = weak
            # 第二道（可选）：句级分类器只放行「可核查的事实主张」。
            # 默认关闭 —— 2026-11-24 首版模型在真实候选上还不过关：
            # 「#话题词#该」这种纯标签碎片被判 fact 0.95，卫生巾那 40 条全灭，
            # 小说片段又漏进 0.57。开着它会把「标290实际只有250」这类真断言丢掉，
            # 所以先留开关，补完负样本重训再默认开。RUMOR_SENT_CLF=1 才启用。
            n_considered += 1
            if RUMOR_SENT_CLF and not _clf_keep(claim):
                dropped.append((p, claim, _clf_score(claim)))
                continue
            text = claim
        else:
            if _is_story(body):
                continue
            text = body
        items.append((p, text, _grams(text), keys_of(text), has_anchor(text)))

    # 过闸下限：一句不剩 = 这个议题在谣言线上「不存在」，会被误读成没有说法在传。
    refilled = 0
    if RUMOR_SENT_CLF and len(items) < CLAIM_FLOOR and dropped:
        dropped.sort(key=lambda x: (-x[2], len(x[1])))
        for p, claim, _sc in dropped[: max(0, CLAIM_FLOOR - len(items))]:
            items.append((p, claim, _grams(claim), keys_of(claim), has_anchor(claim)))
            refilled += 1
    if gate_out is not None:
        gate_out.update({
            "n_considered": n_considered, "n_kept": len(items),
            "n_dropped": len(dropped), "n_refill": refilled, "floor": CLAIM_FLOOR,
        })

    if not items:
        return []

    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    pairs = list(combinations(range(len(items)), 2))
    if len(pairs) > MAX_PAIRS:
        # 帖子太多时两两比不动。退化成「按首句分桶」：同一句话开头的才比。
        # 按「名词最多的那个词」分桶 —— 同一件事的帖几乎必然共享一个高频名词，
        # 而按开头 10 个字分桶对换说法的帖完全无效。
        buckets: dict[str, list[int]] = {}
        for i, (_, body, _, ks, _a) in enumerate(items):
            for k in (sorted(ks, key=len)[-2:] or [body[:10]]):
                buckets.setdefault(k, []).append(i)
        pairs = sorted({pr for idxs in buckets.values() if len(idxs) > 1
                        for pr in combinations(idxs, 2)})

    for i, j in pairs:
        # 两条路取或：字面复制（同一句被复读）走 4-gram，换人重写走名词。
        # 只留 4-gram 的话真实数据一条都进不来；只留名词的话
        # 「五个号复制同一句」这种最该抓的形态反而没有名词差异可依赖。
        if (_jaccard(items[i][2], items[j][2]) >= thr
                or _near(items[i][3], items[j][3])):
            union(i, j)

    groups: dict[int, list[int]] = {}
    for i in range(len(items)):
        groups.setdefault(find(i), []).append(i)

    # 并查集是 single-linkage：A~B、B~C 就会把 A、C 连起来，哪怕它们毫无关系。
    # 社会议题的帖都共享「中国」「女人」「孩子」这类高频名词，实测能把 71 条
    # 毫无关系的帖连成一簇（coh 0.314）。所以并查集只用来**提名**，真正定成员
    # 要靠星型收敛：选一个中心，只留与中心直接相近的那部分。
    groups = _star_refine(groups, items, thr)

    out: list[Cluster] = []
    for idxs in groups.values():
        rows = [items[i][0] for i in idxs]
        bodies = [items[i][1] for i in idxs]
        uids, names = [], []
        n_rep = 0
        n_stance = 0
        for p in rows:
            txt = p.get("text") or ""
            if is_pure_repost(txt):
                n_rep += 1
                continue        # 纯转发不进 accounts：它证明「这句话在传」，
                                # 不证明「有第二个人独立这么想」
            if not is_assertion(txt):
                n_stance += 1
                continue        # 表态也不进：三句「我真希望遇到这种司机」是同一份
                                # 情绪的三次表达，不是三个人各自陈述同一件事实
            u = str(p.get("uid") or "")
            if u and u not in uids:
                uids.append(u)
                names.append(str(p.get("name") or ""))
        # cohesion 用名词 overlap —— 4-gram 那套在换说法的真实语料上恒为 0，
        # 拿它当「有多紧」的指标等于永远报 0。
        sims = []
        if len(idxs) > 1:
            for a, b in combinations(idxs, 2):
                ka, kb = items[a][3], items[b][3]
                sims.append(len(ka & kb) / max(1, min(len(ka), len(kb)))
                            if ka and kb else 0.0)
        c = Cluster(
            claim=max(bodies, key=len)[:200],
            mids=[str(p.get("mid") or "") for p in rows],
            accounts=uids, names=names,
            n_posts=len(rows), n_reposts=n_rep,
            n_material=sum(1 for p in rows if has_material(p.get("text") or "")),
            n_hedge=sum(1 for p in rows if is_hedged(p.get("text") or "")),
            n_stance=n_stance,
            cohesion=round(sum(sims) / len(sims), 3) if sims else 1.0,
            center=centroid_cohesion([items[i][3] for i in idxs]),
            n_anchor=sum(1 for i in idxs if items[i][4]),
        )
        out.append(c)

    out.sort(key=lambda c: (-c.score, -c.spread, -c.n_posts))
    return out


# ---------------------------------------------------------------- 判定
@dataclass
class Verdict:
    score: float = -1.0
    verdict: str = ""
    clusters: list[Cluster] = field(default_factory=list)
    n_posts: int = 0
    n_claims: int = 0
    gate: dict = field(default_factory=dict)

    @property
    def hit(self) -> bool:
        # 单个簇 hit 只说明「这个簇长得像」，整体要够分才算。
        # 差别在样本规模：一个议题里可能有二十个簇，其中一个是三句「全职妈妈
        # 好辛苦」的共鸣 —— 它过了簇级判据（三个账号、没给来源、说得像），
        # 但整批数据整体只有 0.3 分，不该告警。
        # 2026-11-23：报警线从「score>=0.60」改成与 verdict 同一套 tier 判据，
        # 否则会出现「结论写需核查、hit 却为 True」的自相矛盾。
        t = self.top
        # 2026-12-07：hit 必须和 verdict 同步关闭，否则出现「结论写『表述扩散』
        # 却 hit=True」的自相矛盾（就是上面 2026-11-23 那条注释警告的情形）。
        return bool(RUMOR_ALARM and t is not None and tier(t, self.n_posts)[1])

    @property
    def top(self) -> Cluster | None:
        return self.clusters[0] if self.clusters else None

    def headline(self) -> str:
        t = self.top
        if not t:
            return "谣言：没有可比的断言"
        return f"谣言 {self.score:.2f} · {t.headline()}"

    def detail(self) -> dict:
        return {
            "score": self.score,
            "verdict": self.verdict,
            "n_posts": self.n_posts,
            "n_claims": self.n_claims,
            "gate": self.gate,
            "clusters": [
                {"claim": c.claim[:120], "spread": c.spread, "posts": c.n_posts,
                 "material": c.n_material, "hedge": c.n_hedge,
                 "cohesion": c.cohesion, "center": c.center, "score": c.score,
                 # 2026-12-05：以前 detail 里没有 mid，审计表里「未核实」行的 mid
                 # 一直是空数组——结论指不回原帖，读者无法复核。这里补上。
                 "mids": [m for m in c.mids if m][:10]}
                for c in self.clusters[:5]
            ],
        }


def _need_spread(n_posts: int, cap: int, floor: int, share: float) -> int:
    """把绝对门槛按窗口大小缩放。

    纯绝对门槛的问题：真实议题窗口 100~400 条，spread>=10 才报是对的；
    但一个只有 5 条帖的窗口（刚起来的议题、或者测试夹具）永远够不到 10，
    哪怕它 5 条里有 5 条在传同一句没来源的话 —— 那是这个窗口里最强的信号。
    所以门槛 = max(floor, min(cap, 窗口条数 × share))。
    窗口越大越接近绝对门槛，窗口小时退化成「占比」。
    """
    n = max(1, int(n_posts or 0))
    return max(floor, min(cap, -(-int(n * share) // 1)))


def tier(c: "Cluster", n_posts: int = 0) -> tuple[str, bool]:
    """把一个簇分档：未核实说法 / 需核查 / 单一来源。返回 (verdict, 是否报警)。

    旧口径只用 score>=0.6，而 score 在「有人复读 + 不给来源」时恒为 1.0，
    实测 84% 的议题轮次都判疑似 —— 那不是信号，是背景噪声。这里改成
    「够多人（spread）+ 真的逐字复读（cohesion）」双条件，阈值见常量注释。
    2026-11-23：spread 门槛按窗口大小缩放，小窗口不是被放过，而是按占比判。
    2026-11-24：措辞从「疑似谣言」改成「未核实说法」。我们判的是形态
    （一条可核查的说法在没有出处的情况下被多人转述），不是真伪；
    叫「谣言」等于替用户下了一个我们拿不出证据的结论。
    """
    need_s = _need_spread(n_posts or c.n_posts or c.spread, SUSPECT_SPREAD, 5, 0.25)
    need_c = _need_spread(n_posts or c.n_posts or c.spread, CHECK_SPREAD, 4, 0.15)
    # 断言门槛（2026-11-27 用户定）：升到「未核实说法」要**断言句 ≥2 且其中 ≥1 条带锚点**。
    # 理由：sentence 模式下只用锚点做硬门槛，把未核实率压到 3.9%（设计区间 5~12%），
    # 而「某乳业公司用皮革掺奶粉」这类改写式断言语料里到处都是，却没有数字可锚。
    # 折中：弱断言可以进候选（claim_sentence_weak），但**单条弱断言永不单独成案** ——
    # 至少要两个人各自陈述，且其中一个人给了时间/金额/机构/转述来源之一。
    ok_claim = c.n_anchor >= 1 and c.n_posts >= 2
    # 2026-12-05：加「可复核」硬条件 —— 簇里必须有 ≥2 条带 mid 的帖，
    # 否则结论指不回原帖（审计表里那 7 条 mid 全空就是这么来的）。
    _mids = [m for m in c.mids if m]
    ok_evidence = len(_mids) >= 2
    # 2026-12-06：把关统计量从 cohesion 换成 center（簇内断言中心度）。
    # 实测 199 行 0 命中，卡住的是 cohesion=0.503 < 0.55 —— 而 cohesion 是**两两相似度均值**，
    # 对「同一件事、各家换着写法转载」天然偏低（当前议题形态就是通稿转载）。
    # 同一批簇 center=0.871。cohesion 仍写进 detail 当参考，不再当闸门。
    # 2026-12-07：**同稿分发 ≠ 说法在传**。实测 12-07 那 50 条「未核实说法」，
    # 命中簇 center 全是 1.00/0.96/0.93 —— 不是「很多人用各自的话说同一件事」，
    # 而是「同一段新闻稿被几十个号照抄」（亲子/游戏/财经通稿）。这类该归搬运线
    # （spam 的 dup_groups / copy 型），标成「谣言·未核实」是错标签。
    # 判据：center 是簇内被最多帖共同断言的句子所占比例，接近 1.0 = 逐字同句。
    # 代价：真·同句复读的谣言会被一起放过 —— 那是可接受的漏检，因为
    # 「一句话被抄 50 遍」这件事由搬运判据报告更准（R33：主语是行为不是词形）。
    _coh = max(c.cohesion, c.center)
    if _coh >= COPY_CENTER:
        return VERDICT_COPY, False
    if c.spread >= need_s and _coh >= SUSPECT_COH and ok_claim and ok_evidence:
        return VERDICT_HIT, True
    if c.spread >= need_c and c.cohesion >= CHECK_COH:
        return "需核查", False
    # 小窗口里的主导断言：过半帖子在传同一条没来源的说法，哪怕写法各不相同。
    # 实测真簇 cohesion 0.35~0.83，链式传染的假簇 0.21~0.32，所以这里用 COH_MIN。
    if (c.spread >= max(4, -(-int(0.5 * max(1, n_posts)) // 1))
            and c.cohesion >= COH_MIN and c.score >= 0.50):
        return VERDICT_HIT, True
    return "单一来源", False


# 连载/小说/爽文这些不是「可核查的说法」，是内容本身。
# 实测 2026-11-24：大女主议题判「疑似谣言」的那一簇，原文是
# 「轻轻控局-第41集-沈羽轻本是顶级大女主爽文的通关者…」——是网文连载被几个人转发。
# 打拳议题最大簇是「有一说一，拳师们虽然人品差，但能力还是挺强的…」——反讽评论。
# 这两类都不该进谣言候选：它们没有「可被证伪的事实主张」。
_NOVEL = re.compile(r"第\s*\d{1,3}\s*[集章回]|连载|更新至|新书|小说|爽文|作者[:：]|读到这|下一章|全书完")


def _is_story(text: str) -> bool:
    return bool(_NOVEL.search(text or ""))


# ---------------------------------------------------------------- 句级断言
#
# 2026-11-24 实测：把「整帖前 60 字」当断言，510 条候选里 86.5% 是长文开头
# （「2026年最新卫生巾标准：帮你看懂检测报告…」「留学生美本教授临时取消面谈怎么办」）。
# 用这种输入聚类，一篇热帖被 200 个号转发就变成「一条被 206 个号传播的断言」——
# 那不是谣言信号，是「这篇文章很火」。所以先切句，只拿最像「可核查事实陈述」
# 的那一句进候选；一句话都挑不出来的帖直接不进谣言线（它进别的判据）。
RUMOR_ALARM = os.environ.get("RUMOR_ALARM") == "1"   # 议题线是否仍出「未核实说法」结论（默认关）
VERDICT_COPY = "同稿分发"
# 2026-12-07 实测：把门槛设成 0.95 会把两天的命中**全部**掐掉（12-06 3.1%→0、
# 12-07 22.5%→0）—— 因为真·复读的谣言 center 同样是 1.0。所以 0.95 不能用。
# 结论：这条闸门保留代码但**关闭**（1.01 = 永不触发），留作后续「同稿分发」
# 独立标签的入口；不要靠它调命中率。
COPY_CENTER = 1.01
VERDICT_HIT = "未核实说法"          # 对外措辞：判形态，不判真伪
CLAIM_MODE = os.environ.get("RUMOR_CLAIM_MODE", "sentence")   # sentence|post
# 句级分类器（第二道）：库层面默认**关**，理由有两条 ——
# ① 测试要快且确定：判据单测不该背一个 100 MB 模型；
# ② 模型在真实候选上还有已知偏差（#话题标签# 碎片会被判 fact）。
# 采集端由 daemons.sh 显式设 RUMOR_SENT_CLF=1 打开；手动跑脚本时可自己加。
# 实测（2500 条扩标 + 300 条人工，按议题切分验证）：五分类准确率 0.817、
# fact 精确率 0.724 / 召回 0.808 / F1 0.764；开着时月经 182 句留 27%、
# 卫生巾 158 句几乎全灭（那议题 88% 是电商文案）。
RUMOR_SENT_CLF = os.environ.get("RUMOR_SENT_CLF", "") not in ("", "0", "false", "False")


# 每议题过闸下限：句级分类器把整个议题杀光时，按 p_fact 从高到低补回若干句。
# 为什么需要：判据要「报得准」，但「整议题一句不剩」会被读成「这议题没有说法
# 在传」——2026-11-24 卫生巾议题 60 句过闸 0 句就是这种形状（88% 是电商文案）。
# 补回来的句子带 n_refill 计数，下游知道它们没过闸。
CLAIM_FLOOR = int(os.environ.get("RUMOR_CLAIM_FLOOR", "8"))


def _clf_score(text: str) -> float:
    """p_fact，用来给没过闸的候选排序。模型不可用时返回 1.0（等于全放行）。"""
    try:
        from src import claim_clf as CC
        got = CC.score(text) or {}
        return float(got.get("p_fact") or 0.0)
    except Exception:  # noqa: BLE001
        return 1.0


def _clf_keep(text: str) -> bool:
    """调用句级分类器；模型缺失或异常时放行（不能因为模型没训练就整条线停摆）。"""
    try:
        from src import claim_clf as CC
        return CC.keep(text)
    except Exception:  # noqa: BLE001
        return True

_SENT_SPLIT = re.compile(r"(?<=[。！？!?；;])|\n+")
# 自述/攻略/提问开头：不是「在陈述一件可核查的事」
_NARRATIVE = re.compile(
    r"^(我|我们|本人|昨天|今天|刚才|话说|记(录|得)|分享|推荐|安利|想问|请问|"
    r"有没有|怎么|如何|为什么|为啥|求|蹲|谁知道)")
_EMO = re.compile(r"(哈{2,}|233+|笑死|无语|离谱|服了|真的会谢|绝了|栓Q|家人们)")
# 表态/建议的虚词：出现这些，说明作者在讲态度或给建议，不是在陈述可核查的事。
_OPINION = re.compile(
    r"该.{0,6}(了|吧|才|早点|尽早)|应该|不如|宁愿|要是|哪怕|何必|凭什么|说白了|讲真|"
    r"吧|啊|呢|嘛|呗|太.{0,4}了|挺.{0,4}的|才.{0,4}吧")
# 可核查的锚点：时间/数字/金额/机构/转述来源
_ANCHOR = re.compile(
    r"\d{4}\s*年|\d{1,2}\s*月\s*\d{1,2}\s*日|\d+\s*(万|亿|元|块|人|岁|天|小时|%|％)"
    r"|据.{0,8}(报道|通报|消息|调查|称)|官方|警方|法院|通报|公司|医院|学校|政府")


def has_anchor(text: str) -> bool:
    """这句话有没有「可核查的锚点」。

    和 `claim_sentence` 的判定保持一致：时间/金额/机构/转述来源算锚点；
    **一句里出现两个数字也算**（「标290实际只有250」本身就是可核查的对比）。
    2026-11-27 抽这一层，是因为 tier 里要按锚点数分档，两处判定必须同源（R4）。
    """
    t = text or ""
    if _ANCHOR.search(t):
        return True
    return len(re.findall(r"\d+(?:\.\d+)?", t)) >= 2


RE_VERIFIABLE = re.compile(
    r"辟谣|通报|公告|声明|据[^，。]{0,6}(报道|悉|了解)|法院|检察院|警方|公安|医院|学校"
    r"|公司|集团|部门|机构|协会|官方|回应|宣布|发布|规定|要求|禁止|处罚|判"
)


def claim_sentence_weak(body: str) -> str:
    """宽松版断言抽取：不要求锚点，只要**像一句陈述**。

    为什么需要它（2026-11-27）：`sentence` 模式下，锚点够不上阈值 3 的帖一律不进
    候选，实测把未核实率压到 3.9%（设计区间 5~12%），11-27 有 30 个议题停在
    「需核查」。可核查的说法并不都带数字——「某乳业公司用皮革水解蛋白冒充奶粉」
    这类改写式断言正是谣言最常见的形态。

    所以这里退一档：长度 10~60、不是问句、不是纯情绪、不是网文/自述，
    就当成「弱断言」收进来，**是否升到 `未核实` 交给簇级判**（tier 里要求
    断言句 ≥2 且其中至少 1 条带锚点）。单条弱断言永远不会单独成案。
    """
    best = ""
    for s in _SENT_SPLIT.split(body or ""):
        s = (s or "").strip(" 　	，,、")
        if not (10 <= len(s) <= 60):
            continue
        if s.endswith(("?", "？")) or _NARRATIVE.match(s) or _OPINION.search(s):
            continue
        if re.sub(r"#[^#]{1,40}#", "", s).strip() and len(re.sub(r"#[^#]{1,40}#", "", s).strip()) < 8:
            continue
        if len(s) > len(best):
            best = s
    return best


def claim_sentence(body: str) -> str:
    """从一段自评里挑一句「最像可核查事实陈述」的句子；挑不到返回空串。

    打分靠三个弱特征（锚点 +2、含数字 +1、有其/了 +1），阈值 3 —— 光有数字
    不够（「94片」「28.8元」是商品参数），必须同时带时间/机构/转述来源之类的锚点。

    兜底：整段本身就是一句 12~60 字的陈述（没有标点切分、也不像自述/情绪）时，
    直接当断言。否则「某乳业公司用皮革水解蛋白冒充奶粉」这种最典型的短谣言
    会因为「没写数字」被判“没有断言”而漏掉。
    """
    best, best_score = "", 0
    for s in _SENT_SPLIT.split(body or ""):
        s = (s or "").strip(" \u3000\t，,、")
        if not (12 <= len(s) <= 60):
            continue
        anchored = bool(_ANCHOR.search(s))
        # 「标290实际只有250」这种一句里两个数字，本身就是可核查的对比，
        # 即使没有单位也该当锚点。
        if len(re.findall(r"\d+(?:\.\d+)?", s)) >= 2:
            anchored = True
        # 情绪词只有在「这句本来就没有可核查锚点」时才把它判掉。
        # 「卫生巾标290实际只有250，太离谱了」是带数字的断言 + 一句吐槽，
        # 因为「离谱」就整条丢掉，等于把最该抓的那种话漏掉。
        if _NARRATIVE.match(s) or (not anchored and _EMO.search(s)) or s.endswith(("?", "？")):
            continue
        score = 0
        if anchored:
            score += 2
        if re.search(r"\d", s):
            score += 1
        if "的" in s or "了" in s:
            score += 1
        if score > best_score:
            best, best_score = s, score
    if best_score >= 3:
        return best

    # 兜底：没有锚点的短句也要区分「陈述」和「表态」。
    # 最初写的是「没锚点但不像情绪也算」，结果「儿子的话没什么大毛病，做父母的
    # 哪怕不给彩礼，也该尽早给个确定的答复」这种议论整段通过（LLM 扩标时判为观点
    # 的 80%，才把洞暴露出来）；但一刀切只认锚点，又会漏「那个牌子奶粉是用皮鞋做的」
    # 这类改写式断言 —— 谣言正是靠改写传播的。折中：再挡一层「表态/建议」的虚词。
    whole = (body or "").strip(" \u3000\t")
    # 下限取 8 而不是 12：「奶粉里掺工业明胶」这种短句才是谣言最常见的形态，
    # 逐句循环里的 12 是给「挑一句最像断言的」用的，兜底这一层放宽。
    if not (8 <= len(whole) <= 60 and not _NARRATIVE.match(whole)):
        return ""
    if _ANCHOR.search(whole) or len(re.findall(r"\d+(?:\.\d+)?", whole)) >= 2:
        return whole
    # 只拿第一个分句去判「像不像表态」：整段常常是「陈述 + 一句感叹」
    # （「皮革下脚料做成蛋白粉掺进奶粉里，太缺德了」），拿整段判会被后半句的
    # 「太…了」整条否掉，而前半句正是要抓的断言。
    head = re.split(r"[，,。！!；;]", whole)[0].strip()
    if len(head) >= 6 and not _EMO.search(head) and not _OPINION.search(head):
        # 只剩话题标签的碎片不算断言：「#吐槽月经气味大广告运营方被罚45万#」会把
        # 「被罚45万」的数字带进模型，实测被判 fact 0.95 —— 标签是分类器，不是陈述。
        if len(re.sub(r"#[^#]{1,40}#", "", head).strip()) < 6:
            return ""
        return head
    return ""


def judge(posts: list[dict], min_accounts: int = MIN_CLUSTER) -> Verdict:
    """跑一遍。没东西可比时 score = -1（不是 0 —— 0 会被读成「测了，不是谣言」）。"""
    rows = [p for p in posts if (p.get("text") or p.get("x") or "").strip()]
    if len(rows) < min_accounts:
        return Verdict(score=-1.0, verdict="样本不足", n_posts=len(rows))

    gate: dict = {}
    cs = [c for c in clusters(rows, gate_out=gate) if not _is_story(c.claim)]
    if not cs:
        return Verdict(score=-1.0, verdict="没有可比的断言", n_posts=len(rows))

    top = cs[0]
    best = top.score
    if best <= 0:
        return Verdict(score=0.0, verdict="正常讨论", clusters=cs,
                       n_posts=len(rows), n_claims=len(cs), gate=gate)

    v, _alert = tier(top, len(rows))
    # 2026-12-07 人工验证结论：这个判定在「议题桶」这个单位上不成立。
    # 30 条分层抽样人判（data/rumor/labels.jsonl）：真正「可核查说法在传」只有 9/30
    # = P 0.30，且正负例在 material/center/spread 上不可分（负例里材料比最高 0.68 反而是
    # 游戏活动汇总）。所以议题线不再出「未核实说法」这个结论 —— 保留统计量、去掉判定，
    # 由卡上以中性事实呈现（N 号 / M 帖 / 其中 K 帖给了出处）。RUMOR_ALARM=1 可临时开回。
    if not RUMOR_ALARM and v == VERDICT_HIT:
        v = "表述扩散（未判真伪）"
    return Verdict(score=best, verdict=v, clusters=cs,
                   n_posts=len(rows), n_claims=len(cs), gate=gate)


def note(posts: list[dict], min_score: float = 0.40) -> str:
    """给 L2 用的一句话。不够格返回空串。"""
    v = judge(posts)
    if not v.ok or v.score < min_score or not v.clusters:
        return ""
    t = v.top
    parts = [f"谣言 {v.score:.2f}（{v.verdict}）", t.headline()]
    if t.names:
        parts.append("发的人：" + "、".join(n for n in t.names[:3] if n))
    return " · ".join(p for p in parts if p)


# 给 `Verdict.ok` 补上，和别的地方保持一个形状
def _ok(self) -> bool:
    return self.score >= 0


Verdict.ok = property(_ok)   # type: ignore[attr-defined]


from src.spread import facts as spread_facts  # 兼容旧调用；实现见 src/spread.py
