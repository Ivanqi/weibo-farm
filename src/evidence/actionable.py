"""每张卡必须回答：读完之后你能做什么。

借自 SRE 的一条硬规矩：**不可行动的告警必须静音**。一张卡如果读完不能让人
做出任何一个决定（发不发、查不查、报不报），它就不该占用读者的注意力。
这不是判据，是呈现层的自检 —— 判据说「我看到了什么」，这一行说「你能拿它做什么」。

写不出这一行时返回 None，调用方应当**不落盘**（并打出原因），而不是硬凑一句。
"""
from __future__ import annotations

KIND_HINT = {
    "buzz": "如果这个形态与你直觉不符，去搜这几个号的名字看它们平时发什么",
    "claim": "把这条说法拿去搜，看有没有官方澄清或反向证据",
    "subject": "按卡里的复核命令重跑一次，或把这份卡发给懂这个领域的人挑错",
    "panic": "对照原文看它有没有指向具体商品/私域；没有的话就是科普不是营销",
    "tagstuff": "看这个号近一周的发帖节奏，判断是编辑工具默认尾巴还是人工模板",
}


def line(kind: str, data: dict) -> str | None:
    """给出一行「读完能做什么」。写不出来就返回 None（→ 不出卡）。"""
    d = (data or {}).get("detail") or {}
    note = d.get("action") or (data or {}).get("action")
    if note:
        return str(note)
    hint = KIND_HINT.get(kind)
    if not hint:
        return None
    # 只在有具体对象时才给建议，避免「空话 + 空对象」
    # 对象名在不同卡型里叫法不同：话题卡是 subject/topic，说法卡是 kw/word。
    # 只认前两个的话，claim 卡永远写不出可行动项 → 一律不落盘（2026-12-06 实测）。
    _d = data or {}
    subj = (_d.get("subject") or _d.get("topic") or _d.get("kw")
            or _d.get("word") or _d.get("claim") or "")
    if isinstance(subj, dict):
        # 说法卡的 `claim` 是整簇对象（rep/variants/posts…），直接塞进 f-string 会
        # 把 37 条帖的全文印到卡上（2026-12-08 阴阳师那张就是）。只取代表句。
        subj = subj.get("rep") or subj.get("text") or ""
    subj = str(subj).strip()
    if len(subj) > 40:
        subj = subj[:40] + "…"
    return "%s（对象：%s）" % (hint, subj) if subj else None
