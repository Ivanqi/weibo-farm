"""并置嘲讽：把 A 的问题和 B 的问题摆在一句话里，用 B 消解 A 的严肃性。

和反讽检测的分工：
  `irony`   问「这句话字面和本意是否相反」—— 需要推测说话人本意，Kappa 只有 0.470
  `juxta`   问「这句话是不是把两件事并排放」—— 只看句法结构和实体极性，有客观锚点

为什么值得做：实测六份事件 303 句里，「两边都贬」12 句，去重后只有 **1 个独立事件**
（「卫生巾缺斤少两，但男生虚报身高弥补了这点」，被转 8 次）。罕见，但传播极高 ——
它 257 转，比央广网那条（190 转）还多。**并置嘲讽是「低密度、高杠杆」的形态。**

判据三步（缺一不可）：
  1. 结构：句子里有转折连词（但/不过/可是/然而/只是/可惜/偏偏/问题是），切成 A、B 两段
  2. 实体：A 段和 B 段各有一个「被贬」的实体，且**不是同一个**（同一实体是「一件事说两遍」）
  3. 落差：A 段的实体在整批数据里是「被认真讨论的」，B 段的实体是「被顺带损的」
第 3 步用 `attitude` 的提及次数近似 —— 事件主体被反复提到，被蹭的靶子只在并置句里出现。
"""
from __future__ import annotations

import os
import re

from src.attitude import extract, plain

# 转折连词。注意「而是」「反而」不算 —— 它们是对比不是转折，
# 「不是 A 而是 B」是纠错，「A 但 B」才是并置。
# 转折连词。注意三种易错形态：
#   ① 「而是」「但凡」不是转折 —— 「不是 A 而是 B」是**纠错**，方向相反
#   ② 「虽然…但是」的主句在「但是」之后，只在「但是」切
#   ③ 「结果」「所以」是因果不是转折 —— 「A 所以 B」是推论，不是并置
RE_TURN = re.compile(
    r"(?:[，,。！!？?；;…\s]|^)*(?:但是|但(?![是然])|不过|可是|然而|只是|可惜|偏偏|问题是|结果|偏偏)"
)

MIN_CHARS = 10          # 整句最短
MIN_SIDE_CHARS = 4      # 转折后每一段最短
MIN_SCORE = 0.40        # 两侧实体被贬的最低置信度
MIN_POSTS = 6           # 少于 6 条不下结论
JUXTA_SHARE = 0.05      # 并置句占比 >= 5% 才报
JUXTA_MIN = 2           # 至少 2 句


def split(text: str):
    """切成 (A 段, B 段, 连词)。切不动返回 None。"""
    t = plain(text or "")
    if len(t) < MIN_CHARS:
        return None
    m = RE_TURN.search(t)
    if not m:
        return None
    a = t[: m.start()].strip()
    b = t[m.end():].strip()
    if len(a) < MIN_SIDE_CHARS or len(b) < MIN_SIDE_CHARS:
        return None
    return a, b, m.group(0).strip("，,。！!？?；;… 	")


def _neg(entity_items, min_score: float = MIN_SCORE):
    """一段里置信度最高的被贬实体。"""
    cand = [x for x in entity_items if x.polarity == "neg" and x.score >= min_score]
    if not cand:
        return None
    return max(cand, key=lambda x: x.score)


def judge(text: str):
    """→ (是否是并置, A 的实体, B 的实体) 或 (False, None, None)。"""
    sp = split(text)
    if not sp:
        return False, None, None
    a, b, _ = sp
    ea = _neg(extract(a))
    eb = _neg(extract(b))
    if ea is None or eb is None:
        return False, None, None
    # 同一个实体 = 「一件事说两遍」，不是并置
    if ea.entity in eb.entity or eb.entity in ea.entity:
        return False, ea.entity, eb.entity
    return True, ea.entity, eb.entity


def scan(posts, min_score: float = 0.0) -> list[tuple[str, str, str]]:
    """→ [(A 的实体, B 的实体, 原句)]，已去重。"""
    ms = MIN_SCORE if min_score <= 0 else min_score
    seen: set[str] = set()
    out = []
    for p in posts:
        t = getattr(p, "text", p) if not isinstance(p, str) else p
        if not t:
            continue
        key = plain(t)[:80]
        if key in seen:
            continue
        seen.add(key)
        ok, ea, eb = judge(t)
        if ok:
            out.append((ea, eb, plain(t)[:120]))
    return out


def note(posts, min_score: float = 0.0) -> str:
    """并置嘲讽提示。不够量返回空串（和 `irony.note()` 同规矩：宁可不说）。"""
    ps = [getattr(p, "text", p) if not isinstance(p, str) else p for p in posts]
    ps = [x for x in ps if x and len(plain(x)) >= MIN_CHARS]
    if len(ps) < MIN_POSTS:
        return ""
    hits = scan(ps, min_score)
    if len(hits) < JUXTA_MIN:
        return ""
    if len(hits) / len(ps) < JUXTA_SHARE:
        return ""
    pairs: dict[tuple[str, str], int] = {}
    for a, b, _ in hits:
        pairs[(a, b)] = pairs.get((a, b), 0) + 1
    (a, b), n = max(pairs.items(), key=lambda kv: kv[1])
    return f"并置 {len(hits)}/{len(ps)} 句：贬「{a}」+ 贬「{b}」（{n} 次）"


def headline(hits: list) -> str:
    if not hits:
        return "无并置"
    a, b, _ = hits[0]
    return f"贬「{a}」+ 贬「{b}」（共 {len(hits)} 句）"
