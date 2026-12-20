"""同一张截图被多个号发 —— 证据卡的数据与渲染。

为什么单列一类
--------------
「截图转述」是微博上最省力的传播形态：把别人的通报/文章/评论区截一张图，
正文只写「看图」或者干脆不写。它的可核查信息全在图上，而我们所有文本判据
（狗哨/谣言/预设/反讽）读的都是正文 —— 于是一整类内容在判据里是隐形的。

这里换一个不变量来找它：**图里的字**。同一张截图被裁剪、加框、再截一次，
像素全变（dHash 实测差 10~41 位），但字几乎不变（4-gram 包含率 0.54~0.97）。

判据只有两条，刻意保守：
1. 这条图里的字 ≥ 40（少于这个的多是表情包/水印，不是「转述材料」）；
2. 同一段图内文字被 **≥2 个不同账号** 发过。
"""
from __future__ import annotations
from src.endpoints import E

import time

from src import shots as S
from src.evidence.card import dbref

SHOT_MIN_CHARS = S.SHOT_MIN_CHARS


def screenshot(db: object, days: float = 8.0) -> dict:
    """扫窗口内所有带图帖，按图内文字聚类。"""
    since = time.time() - days * 86400.0
    rows = list(dbref(db)["posts"].find(
        {"fetched_at": {"$gte": since}, "pics": {"$exists": True, "$ne": []}},
        {"_id": 0, "mid": 1, "uid": 1, "name": 1, "topic": 1, "pics": 1,
         "when": 1, "likes": 1, "text": 1}))
    gs = S.groups(db, rows, min_chars=SHOT_MIN_CHARS)
    share, n_shot, n_pic = S.ratio(db, rows, min_chars=SHOT_MIN_CHARS)
    return {"days": days, "n_posts": len(rows), "groups": gs,
            "n_groups": len(gs), "shot_share": share,
            "n_shot": n_shot, "n_pic": n_pic}


def render_screenshot(d: dict) -> str:
    A = []
    w = A.append
    w("# 截图转述 · 证据卡")
    w("")
    w("窗口 **近 %.0f 天** · 带图帖 **%d 条** · 其中图里有字（≥%d 字）**%d 条**（%.0f%%）"
      % (d["days"], d["n_pic"], SHOT_MIN_CHARS, d["n_shot"],
         100.0 * d["shot_share"] if d["n_pic"] else 0.0))
    w("")
    w("> 查的是「同一张截图被不同账号发过」。图内文字用 OCR 取，比对是 4-gram 包含率，"
      "所以裁剪、加框、再截一次都不影响识别。")
    w("")
    w("## 0. 结论")
    w("")
    w("- 同一张截图跨账号出现 **%d 组**" % d["n_groups"])
    if d["n_groups"]:
        w("- 最大一组：**%d 个号** 发同一张图（图内 %d 字）"
          % (d["groups"][0]["n_uids"], d["groups"][0]["chars"]))
    w("")
    if d["groups"]:
        w("## 1. 分组明细")
        w("")
        w("| 号数 | 帖数 | 图内字数 | 议题 | 账号（前几个） |")
        w("|---|---|---|---|---|")
        for g in d["groups"][:10]:
            w("| %d | %d | %d | %s | %s |"
              % (g["n_uids"], g["n_posts"], g["chars"],
                 "、".join(g["topics"][:3]) or "-",
                 "、".join(g["names"][:4]) or "-"))
        w("")
        w("### 明细（前 3 组，带链接）")
        w("")
        for g in d["groups"][:3]:
            w("**%d 个号 · 图内 %d 字**" % (g["n_uids"], g["chars"]))
            w("")
            for m in g["mids"][:4]:
                w(('- ' + E.base.m + '/detail/%s') % m)
            if g["urls"]:
                w("- 图：%s" % g["urls"][0])
            w("")
    w("## 2. 怎么复核 + 局限")
    w("")
    w("复核：点开两条链接，看图是不是同一张（或同一段文字的截图），再看发布先后 —— "
      "**先发的那个才是原始出处**，后面的都是转述。")
    w("")
    w("- 只认「图里有字」：纯照片、梗图、无字长图这一级看不见（OCR 出 0 字）。")
    w("- 同一张截图被两个号发，**不等于**协同：新闻机构的同一张通报图会被很多人转，"
      "要结合账号结构（粉丝、发帖节奏、是否同批连号）再判断。")
    w("- OCR 有误识：图里文字模糊、竖排、繁体时可能只认出一半，包含率会偏低（漏报）。")
    w("- 语料是搜索页一屏，覆盖率有限；没出现在语料里不等于没有。")
    w("")
    return "\n".join(A)
