"""这条帖到底属不属于这个议题（2026-11-28 治根）。

## 为什么需要它

`posts.topic` 不是「内容分类」，是「用哪个搜索词抓到的」。
抓取链路会把它污染成三种来源：

- `keyword`  搜索命中的原帖（最干净）
- `realtime` 实时通道推来的（基本相关）
- `repost` / `deep_repost` 转发链里带出来的**父帖正文**（一半以上跑题）

实测（2026-11-28，topic=留学生，共 1,728 条）：
正文里出现「留学 / 海归 / 出国」的只有 **707 条（41%）**。
也就是说，按话题算出来的所有比例（狗哨 5.1%、谣言 3.9%、抽象率、水军阵型）
**分母里有一多半不是这个议题的帖**。

## 判据（三条，任一成立即算相关）

1. 正文（剥掉 `//@` 引用链后的自己的话 + 被引用的原文）出现该议题的任一关键词；
2. 正文里带了该议题的话题标签（`#彩礼#` / `#留学生#`）；
3. 转发链的 `seed` 指向的原帖是相关的 —— 单贴判断时看不到 seed 原帖，
   所以这一条只在调用方传入 `seed_text`（父帖正文）时生效。

判不出来（关键词表为空）时一律视为相关 —— **宁可漏，不可冤**：
把相关帖判成跑题，会让议题级的命中率突然归零，那种「静默归零」比脏数据更难查。
"""

from __future__ import annotations

import re

RE_TOPIC_TAG = re.compile(r"#([^#\s]{1,24})#")
RE_AT = re.compile(r"@[\w\-\u4e00-\u9fa5]{1,20}")
RE_URL = re.compile(r"https?://\S+")


def _clean(text: str) -> str:
    """去掉 @、URL，保留话题标签（标签本身是相关性证据之一）。"""
    s = RE_URL.sub(" ", text or "")
    s = RE_AT.sub(" ", s)
    return s


def tags_of(text: str) -> list[str]:
    return RE_TOPIC_TAG.findall(text or "")


def score(text: str, keywords: list[str] | tuple[str, ...],
          tags: list[str] | None = None,
          seed_text: str = "") -> tuple[bool, str]:
    """返回 `(是否相关, 依据)`。依据是给人看的短句，写进 `rel_why` 便于回查。"""
    kws = [k for k in (keywords or []) if k]
    if not kws:
        return True, "无关键词表，默认相关"
    body = (_clean(text or "")).lower()
    for k in kws:
        if k.lower() in body:
            return True, "正文含「%s」" % k
    ts = tags if tags is not None else tags_of(text or "")
    for t in ts:
        for k in kws:
            if k in t:
                return True, "话题标签「%s」" % t
    if seed_text:
        seed_body = (_clean(seed_text)).lower()
        for k in kws:
            if k.lower() in seed_body:
                return True, "转发的原帖含「%s」" % k
    return False, "正文/标签/父帖都没有这些词：%s" % "、".join(kws[:4])


def apply(posts: list[dict], topic: str, keywords: list[str] | tuple[str, ...],
          key_text: str = "text", key_tags: str = "tags") -> list[dict]:
    """给一批帖打上 `topic_rel` / `rel_why` 两个字段（原地改，返回同一个列表）。

    不删数据：跑题的帖照样留着（`off_topic` 视图还能看），
    只是判据默认不把它算进分母 —— 删了就再也查不出「为什么当时得出那个结论」。
    """
    for p in posts:
        ok, why = score(p.get(key_text) or "", keywords, p.get(key_tags))
        p["topic_rel"] = ok
        p["rel_why"] = why
    return posts
