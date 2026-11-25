"""单帖「奇葩榜」：从狗哨议题里挑出值得发的那几条。

## 为什么单独一个打分，不复用议题级抽象率

议题级抽象率 = 「这个议题里多少比例的帖在整活」，是**聚合值**。
聚合值和单条质量之间没有单调关系：

    议题 A：抽象率 35%，但那 35% 全是同一句复读（同文簇 11 条）→ 发出去没新鲜感
    议题 B：抽象率 12%，但其中一条是绝佳的梗图截图       → 这才是能引流的

所以：
    议题分数（靶子/褒贬/预设） → 决定**从哪些议题里挖**
    单帖奇葩分（本模块）       → 决定**挖哪一条**

## 分数构成（0~1，可解释）

    0.35  模型抽象概率（v6）           —— 「像不像整活」的主证据
    0.15  词表/梗图/OCR 命中           —— 有具体梗词或图，人和读者都能看懂
    0.25  传播力 log(1+赞)/log(1+2000) —— 已经被验证过「有人爱看」
    0.15  新鲜度 1 - min(复读簇/10,1)  —— 复读过的梗再发没人看
    0.10  正文完整度                   —— 太短的碎片读者看不懂（<12 字打折）
   -0.10  搬运号/营销号惩罚            —— 官方/资讯号发的不是「网友奇葩」，是新闻

最后按分数排序，并给出每一分的来源 —— 选题的人要知道**为什么**这条值得发。
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import abstract as A                      # noqa: E402

# 明显不是「网友奇葩发言」的账号特征：发这些号的内容会被读者当成新闻搬运
OFFICIAL_HINTS = ("官方", "新闻", "资讯", "日报", "晚报", "电视台", "融媒体",
                  "客户端", "观察者", "工作室", "MCN")


def score_post(p: dict) -> dict:
    """给一条帖打奇葩分，返回 {score, parts, why}。"""
    text = A.own_text(p.get("text") or "")
    m = A.score(text, pic_num=int(p.get("pic_num") or 0),
                img_kind=str(p.get("img_kind") or ""),
                ocr_text=str(p.get("ocr_text") or ""))
    # 双通道取大：截图帖的正文分往往很低（正文只有几个字），梗在图里
    a = float(p.get("abstract_score") or 0.0)
    b = float(p.get("ocr_score") or 0.0)
    prob = max(a, b)
    likes = int(p.get("likes") or 0)
    dup = int(p.get("dup_n") or 1)
    n_chars = len(text)

    parts = {}
    parts["模型"] = 0.35 * min(1.0, prob)
    # 有词表命中/梗图/OCR 命中 → 读者能看见「梗在哪」
    ev = 1.0 if (m.hit or p.get("img_kind") == "梗图") else 0.0
    parts["明梗"] = 0.15 * ev
    parts["传播"] = 0.25 * min(1.0, math.log1p(likes) / math.log1p(2000))
    parts["新鲜"] = 0.15 * (1.0 - min(1.0, (dup - 1) / 10.0))
    parts["完整"] = 0.10 * min(1.0, n_chars / 20.0)
    name = str(p.get("name") or "") + str(p.get("screen_name") or "")
    penal = -0.10 if any(h in name for h in OFFICIAL_HINTS) else 0.0
    parts["搬运号"] = penal

    why = []
    if prob >= 0.5:
        src = ("截图" if b > a else "正文") if (a and b) else ""
        why.append("模型 %.2f%s" % (prob, "（%s）" % src if src else ""))
    if ev:
        why.append("明梗 " + ("/".join(m.kinds[:2]) or "梗图"))
    if likes >= 100:
        why.append("%d 赞" % likes)
    if dup <= 1:
        why.append("孤本（没被搬运）")
    elif dup > 5:
        why.append("已被搬 %d 次" % (dup - 1))
    if n_chars < 12:
        why.append("碎片 %d 字" % n_chars)
    if penal:
        why.append("疑似搬运号")

    import math as _m
    total = sum(parts.values())
    total = max(0.0, min(1.0, total + 0.0))
    return {"score": round(total, 3), "parts": {k: round(v, 3) for k, v in parts.items()},
            "why": " · ".join(why) or "—", "text": text}


def rank(posts: list[dict], top: int = 10, min_likes: int = 0) -> list[dict]:
    out = []
    for p in posts:
        if int(p.get("likes") or 0) < min_likes:
            continue
        r = score_post(p)
        if not r["text"]:
            continue
        r["mid"] = str(p.get("mid") or "")
        r["topic"] = p.get("topic") or ""
        r["likes"] = p.get("likes")
        r["dup_n"] = p.get("dup_n")
        out.append(r)
    out.sort(key=lambda x: -x["score"])
    return out[:top]
