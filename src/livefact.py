"""现场检索：不查本地事实库，当场去微博搜「有没有人已经辟过这条」。

为什么需要它 —— 消融实验的数字：

    完整事实库       贝索斯 0.66 高危 / 九寨沟 0.63 高危
    删掉对应那一条   贝索斯 0.36 关注 / 九寨沟 0.33 低风险

一条事实命中就是全部判别力。而事实库要靠人手工写，新谣言 99% 不在库里，
于是真实场景的分数永远卡在 0.36 的结构天花板，够不到 0.55。

这个模块把「查表」换成「现场搜」：拿断言里的主体，去搜它有没有被辟过。
搜到了就当场造一条 FactHit，权重和库里的条目一样算 —— 库从唯一来源降级成缓存。

时间诚实性照旧：辟谣帖的发布时间必须早于被判定帖子的发布时间，
否则那是拿后来的结论判当时的人。
"""
from __future__ import annotations
from src.endpoints import E

import re
import time
from dataclasses import dataclass


# 辟谣语言的特征词。
#
# 分两档不是洁癖 —— 实测「贝索斯 植发 辟谣」这个 query 搜回来的头两条，
# 一条是传播谣言的（「据说是因为媳妇受够了他的秃头」），它含"假的/AI"这类
# 弱词，却是在**讲**这个谣言。把这种算成辟谣，等于用谣言本身给自己定罪。
#
# 强否定词分两档，区别在于**要不要有否定对象**。
#
# 直接否定档：「A 并非 B」「专家驳斥」—— 否定词自己就带否定结构，说完整了。
# 否定判定整套搬到 src/negation.py 了 —— early.FactBase 也要用同一套判据，
# 留在这里会有循环依赖（livefact 反过来 import 了 early.FactHit）。
# 这里保留原有名字，别处的 import 不用改。
from .negation import (  # noqa: E402
    NEG_DIRECT, STRONG_NEG, WEAK_NEG, RUMOR_MARK, ANTI_NEG,
    RE_SIMILE, RE_CONDITIONAL, RE_SEEK, RE_OBJECT, RE_SOURCE,
    UNCONDITIONAL, RE_NOT_SHI_TAIL, RE_RHETORICAL, RE_NEG_CLAIM,
    is_negation as _is_negation,
    real_neg as _real_neg,
    claim_is_negative,
)

# 搜什么样的 query 最容易撞到辟谣帖
QUERY_SUFFIXES = ("辟谣", "假的", "不实", "回应")


@dataclass
class LiveHit:
    """现场搜到的一条辟谣帖。"""
    subject: str
    query: str
    when: str
    ts: float
    name: str
    uid: str
    text: str
    url: str
    neg: str          # 命中的否定词
    strength: str     # strong / weak
    spread: int






def build_queries(subject: str, claim: str = "") -> list[str]:
    """由主体词 + 断言谓词拼出检索式。

    只搜「主体 + 辟谣」是会出事的 —— 实测「贝索斯 辟谣」搜回来 9 条，
    全是辟别的谣（老谣言、别的话题），主体对了谓词全错。
    所以谓词必须进检索式，也必须进结果过滤。
    """
    sub = (subject or "").strip()
    if not sub:
        return []
    preds = _predicates(claim)
    out: list[str] = []
    for p in preds[:2]:
        out += [f"{sub} {p} 辟谣", f"{sub} {p} 假的", f"{sub} {p} AI"]
    # 谓词缺失时退回主体级检索（此时 must_include 那一关同样为空，结果会更脏，
    # 但至少不至于完全没有输入）
    out += [f"{sub} {s}" for s in QUERY_SUFFIXES]
    return out


def _predicates(claim: str) -> list[str]:
    """从断言里抠出可检验的谓词，用于检索与结果过滤。

    这张表原本只有「植发/离婚/去世/住院/出轨…」这类硬词，2026-11-06 实测发现
    「李鹤来恋情爆料无实锤」一个谓词都抽不到 —— **「恋情」不在表里**。谓词为空
    时 `live_check` 的谓词过滤整段失效（`if preds and ...`），于是搜回来的全是
    主体对了、事情全错的帖子：一条讲韩国粉丝圈「原帖主并非韩国人」的澄清被当成
    李鹤来恋情的辟谣证据，直接给了 refuted。

    补了情感/关系、身体状况、违法违纪、公共事件四类。宁可多抽，抽错了由
    `PRED_FAMILY` 的同义词过滤兜住。
    """
    found = re.findall(
        r"(植发|整容|离婚|结婚|婚变|分手|复合|怀孕|生子|私生|出轨|劈腿|小三|"
        r"恋情|恋爱|绯闻|约会|同居|闪婚|退圈|封杀|雪藏|"
        r"去世|病逝|身亡|自杀|住院|重病|患癌|"
        r"吸毒|嫖娼|被捕|判刑|入狱|逃税|偷税|老赖|失信|破产|欠债|诈骗|"
        r"抄袭|代笔|学术造假|"
        r"插队|打人|殴打|围殴|掌掴|霸凌|车祸|坠楼|坠亡|溺亡|失联|走失|拐卖|"
        r"涨价|降价|裁员|倒闭|跑路|暴雷|"
        r"取消|叫停|推迟|延期|故障|泄漏|起火|爆炸|坠毁|试飞|发射|停飞|停运)", claim or "")
    seen, out = set(), []
    for w in found:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


# 谓词的同义词族：检索式用主词（短、命中率高），结果过滤用整族。
#
# 不加这层会两头堵：断言写「恋情」，辟谣帖写「恋爱传闻均为不实猜测」，严格的
# 单字过滤会把它判成「不是同一件事」扔掉；反过来完全不过滤，就会像上面那条一样
# 把无关澄清收进来。
PRED_FAMILY: dict[str, tuple[str, ...]] = {
    "恋情": ("恋情", "恋爱", "绯闻", "约会", "同框", "关系"),
    "离婚": ("离婚", "婚变", "分手", "散伙"),
    "结婚": ("结婚", "闪婚", "领证", "婚礼", "登记"),
    "复合": ("复合", "和好", "旧情"),
    "怀孕": ("怀孕", "有孕", "待产", "预产"),
    "生子": ("生子", "生女", "产子", "生了"),
    "私生": ("私生", "非婚生", "私生子"),
    "出轨": ("出轨", "劈腿", "小三", "偷情", "第三者"),
    "去世": ("去世", "病逝", "身亡", "离世", "过世", "走了"),
    "重病": ("重病", "患癌", "癌症", "病危"),
    "植发": ("植发", "种发", "生发"),
    "老赖": ("老赖", "失信", "被执行", "限高", "限制高消费"),
    "逃税": ("逃税", "偷税", "漏税", "补税"),
    "吸毒": ("吸毒", "涉毒", "毒品"),
    "被捕": ("被捕", "拘留", "刑拘", "抓了", "带走"),
    "判刑": ("判刑", "判决", "获刑", "入狱"),
    "抄袭": ("抄袭", "洗稿", "搬运", "代笔"),
    "插队": ("插队", "加塞", "排队"),
    "打人": ("打人", "殴打", "动手", "施暴"),
    "围殴": ("围殴", "群殴", "多人打"),
    "霸凌": ("霸凌", "欺凌", "校园暴力"),
    "车祸": ("车祸", "撞车", "追尾"),
    "坠楼": ("坠楼", "坠亡", "跳楼"),
    "失联": ("失联", "失踪", "走失"),
    "涨价": ("涨价", "提价", "上调"),
    "裁员": ("裁员", "优化", "辞退"),
    "倒闭": ("倒闭", "破产", "关停", "跑路"),
    "取消": ("取消", "叫停", "中止", "暂停"),
    "叫停": ("叫停", "取消", "中止", "暂停"),
    "推迟": ("推迟", "延期", "延后"),
    "故障": ("故障", "泄漏", "泄露", "问题"),
    "泄漏": ("泄漏", "泄露"),
    "试飞": ("试飞", "发射", "飞行"),
}


def _family(p: str) -> tuple[str, ...]:
    return PRED_FAMILY.get(p, (p,))




def live_check(client, subject: str, claim: str = "", before_ts: float | None = None,
               exclude_uid: str = "", pages: int = 1, per_query: int = 12,
               pace: float = 1.2, log=print) -> list[LiveHit]:
    """现场搜辟谣帖。

    before_ts: 只接受发布时间 <= 这个时间戳的辟谣帖（时间诚实性）。
               None 表示不限（用于事后复盘）。
    exclude_uid: 自己的 uid。不排除的话会检索到自己发的辟谣微博，
               形成"自己给自己作证"的循环。
    """
    hits: list[LiveHit] = []
    seen: set[str] = set()
    preds = _predicates(claim)
    # 否定式断言的辟谣帖是同向证据，不是反证 —— 见 RE_NEG_CLAIM 上方的注释。
    # 直接放弃现场检索比"搜到了但不敢用"更干净，也省掉几轮请求。
    if claim_is_negative(claim):
        log(f"    [live] 断言本身是否定式（如「无实锤」「不实」），"
            f"辟谣帖与它同向，不构成反证 —— 跳过现场检索")
        return []
    for q in build_queries(subject, claim):
        try:
            mbs = client.search(q, 1)
        except Exception as e:  # noqa: BLE001
            log(f"    [live] 检索失败 {q}: {e}")
            continue
        n = 0
        for mb in (mbs or [])[:per_query]:
            mid = str(mb.get("id") or mb.get("mid") or "")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            u = mb.get("user") or {}
            if exclude_uid and str(u.get("id") or "") == str(exclude_uid):
                continue
            text = re.sub(r"<[^>]+>", "", mb.get("text") or "")
            # 主体对了谓词全错的情形很常见：搜「贝索斯 辟谣」回来的是辟别的谣。
            # 谓词不在正文里，就说明这条帖说的不是同一件事，不能拿它当证据。
            # 用同义词族比，避免「断言写恋情、辟谣写恋爱传闻」被误扔。
            if preds and not any(a in text for p in preds for a in _family(p)):
                continue
            if subject and subject not in text:
                continue
            strength, neg = _is_negation(text)
            if not strength:
                continue
            ts = float(mb.get("created_at_ts") or 0)
            if before_ts is not None and ts and ts > before_ts:
                continue
            hits.append(LiveHit(
                subject=subject, query=q,
                when=time.strftime("%m-%d %H:%M", time.localtime(ts)) if ts else "",
                ts=ts, name=u.get("screen_name") or "", uid=str(u.get("id") or ""),
                text=text.replace("\n", " ")[:200],
                url=f'{E.base.m}/detail/{mid}',
                neg=neg, strength=strength,
                spread=sum(int(mb.get(k) or 0) for k in
                           ("reposts_count", "comments_count", "attitudes_count")),
            ))
            n += 1
        log(f"    [live] 「{q}」→ 辟谣帖 {n} 条")
        time.sleep(pace)
    # 强否定优先，其次看传播量
    hits.sort(key=lambda h: (h.strength != "strong", -h.spread))
    return hits


def to_fact_hit(hits: list[LiveHit], subject: str):
    """把现场检索结果转成 early.FactHit，供打分用。

    只认强否定。弱否定（"假的/AI合成"但没在转述）另计 —— 它仍然可能是
    辟谣，但证据强度不够单条定罪，交给调用方决定要不要降权使用。
    """
    from .early import FactHit

    strong = [h for h in hits if h.strength == "strong"]
    if not strong:
        return None
    top = strong[0]
    return FactHit(
        fact_id=f"live:{subject}",
        subject=f"{subject}（现场检索到 {len(strong)} 条强辟谣帖）",
        correct=top.text,
        source=f"{top.name} {top.when} {top.url}",
        matched=f"@{top.name} 用「{top.neg}」直接否定了这条说法",
        known_at=top.when,
    )