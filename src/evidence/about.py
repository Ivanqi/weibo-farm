"""「这条帖是不是真在说这件事」—— 剥掉话题标签后的主体判定。

## 为什么要单独一个模块（2026-12-13）

同一个判定原来只写在 `src/evidence/sources/buzz.py::_own_about`（R4：一个概念一处实现）。
当天用户问「观察窗 15:48 → 15:48，可首发时序最早是 10:00」时才暴露：曝光段想算「帖子比上榜早多久」，
它拿的是**样本里全部帖**的最早时间（12-12 21:15，一条把话题挂进标签、正文说别的事的帖），
而首发时序算的是**过滤后的**最早时间（12-13 10:00）。同一张卡上两个「最早」差 18 小时，
读者只会认为其中一个坏了。

判定本身没变，只是从 buzz.py 搬到这里，让两处都调同一份：

- 剥掉 `#…#` 之后正文里还要出现词条的核心片段（长度 ≥2 的连续 3 字片段任意一个命中）；
- 词条太短（≤3 字）时放宽为「出现过任意 2 字片段」；
- 词条为空 → True（没有可判的东西，不能凭这个把帖全丢掉）。
"""

from __future__ import annotations

import re as _re

RE_TAG_FULL = _re.compile(r"#[^#\s]{1,30}#")


def own_about(word: str, text: str) -> bool:
    """这条帖是不是**真的在说这件事**（剥掉话题标签后，正文还提不提）。"""
    body = RE_TAG_FULL.sub(" ", text or "")
    body = " ".join(body.split())
    if not body:
        return False
    w = "".join((word or "").split())
    if not w:
        return True
    if len(w) <= 8 and w in body:
        return True
    grams = {w[i:i + 3] for i in range(max(1, len(w) - 2))}
    return any(g in body for g in grams if len(g) >= 2)
