"""解释框架份额（buzz 卡用，2026-12-10 用户「B 执行」）。

## 这一格回答什么

「为什么会有这个热搜」不可观测（平台排序权重 + 运营干预），但**大家拿什么框架
解释这件事**是可测的：把每条帖的「因为 X 所以 Y」里的 X 归到六类之一，报份额。
份额本身就是信息——同一个事件，如果是「交易/履约」占多数，说明公众在用「拿了就该还」
的道德账本读它；如果「个人自由」占多数，说明这场争论在打「该不该要求表态」。

## 口径三条（写进卡面，不留在代码里）

1. **判定是规则版，准确率 71%**（200 条人工验收集，`scripts/framework_eval.py`）。
   卡上一律写「规则判定 · 未经人工核验」，并且只报份额不名单条结论。
2. **只判作者自己写的部分**：`//@` 之前的转发语才算，引用链的内容属于别人（R1 同理）。
3. **剥话题标签再判**：`#谷爱凌为亚裔群体发声#` 里的「亚裔」是平台给的话题名，
   不是作者写的框架（实测 200 条里至少 8 条因此被误判成 identity）。

## 与「情绪结构」的分工

情绪结构答「这批人站哪边、多激烈」，框架份额答「他们用哪套因果把自己站的位置
说成有道理的」。两段挨着读才有意义，所以都插在同一个位置。
"""

from __future__ import annotations

from src import framework as FW
from src import mongo_store as MT

MIN_N = 12          # 少于这个数不给份额（一份份额至少要让 4 个类有机会出现）
EXAMPLE_MAX = 60    # 例子截断：卡面只给一句能看懂的话


def _own(text: str) -> str:
    """只取作者自己写的那部分（`//@` 引用链之前）。"""
    s = MT.plain_text(text or "")
    return s.split("//@")[0].strip()


def analyze(posts: list[dict] | None) -> dict:
    """把一批帖按框架归类，返回 `{n, share, top, rule}`。

    `top` 只给前 3 类，每类附 1 条例子（人判错时能立刻看出错在哪）。
    """
    rows = []
    for p in posts or []:
        s = _own(p.get("text") or "")
        if len(s) < 8:
            continue
        rows.append((FW.predict(s), s))
    n = len(rows)
    if n < MIN_N:
        return {"n": n, "share": {}, "top": [], "rule": "rule-v2"}
    cnt: dict[str, int] = {}
    ex: dict[str, str] = {}
    for pred, s in rows:
        lab = pred["label"]
        cnt[lab] = cnt.get(lab, 0) + 1
        if lab != "none" and lab not in ex:
            ex[lab] = s[:EXAMPLE_MAX]
    share = {k: round(v / float(n), 3) for k, v in
             sorted(cnt.items(), key=lambda kv: -kv[1])}
    top = [{"label": k, "cn": FW.CN.get(k, k), "n": cnt[k],
            "pct": round(100.0 * cnt[k] / n, 1), "ex": ex.get(k, "")}
           for k in share if k != "none"][:3]
    return {"n": n, "share": share, "top": top, "rule": "rule-v2"}


def section(fr: dict | None) -> str:
    """渲染卡面段。样本不足时返回一句说明（真空着读者会以为「没有框架」）。"""
    if not fr:
        return ""
    n = int(fr.get("n") or 0)
    if n < MIN_N:
        return ("## 解释框架（样本不足）\n\n"
                "> 这批帖里只有 %d 条能判（门槛 %d 条）—— 不是「没有人给原因」，"
                "是样本不够，不给份额。" % (n, MIN_N))
    top = fr.get("top") or []
    if not top:
        return ""
    lines = ["## 解释框架（规则判定 · 未经人工核验）", ""]
    lines.append("> 判据：把每条帖「因为 X 所以 Y」里的 X 归到六类之一，报份额。"
                 "**判定准确率 71%%**（200 条人工验收集），所以只看份额、不看单条结论；"
                 "「没有框架」占 %s 是纯骂/纯转述/纯提问，不代表这些人没立场。"
                 % ("%.0f%%" % (100 * (fr.get("share") or {}).get("none", 0))))
    lines.append("")
    lines.append("| 框架 | 帖子数 | 占比 | 一句话例子 |")
    lines.append("|---|---|---|---|")
    for t in top:
        ex = str(t.get("ex") or "").replace("|", "/").replace("\n", " ")
        lines.append("| %s | %d | %.0f%% | %s |" % (t["cn"], t["n"], t["pct"], ex))
    return "\n".join(lines)
