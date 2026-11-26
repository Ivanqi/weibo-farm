"""账号矩阵卡：一个簇里到底是「一批号被同一只手操作」还是「媒体通稿」。

## 为什么这张卡的主键是「簇」而不是「词条」

词条是**搜索结果**，一个词条底下天然混着：官媒首发、媒体跟进、MCN 分发、网友围观。
按词条出一张卡，只能得出「这个词有热度」——那是榜单信息，不是证据。
真正有判据意义的最小单位是**同一段文字 + 同一批账号**：谁在发、什么时候发、注册在哪儿。

## 三个身份痕迹，硬度递增

| 痕迹 | 说明 | 假阳性来源 |
|---|---|---|
| 名字像机构 | 新闻/日报/融媒/Video | 真正的媒体也这么起名 |
| 注册日聚在同一天 | 一批买来的号常同批注册 | 平台早期批量放号（2009~2011 的媒体号） |
| 属地/公司一致 | 同一机构运营 | 同一家 MCN 也会一致 |

所以卡片不给「是/不是水军」的二分，只摊开这三行让读者自己看：
**名字像媒体的 56 个号发同一段话** 和 **56 个没有任何身份信息的号发同一段话**，
是完全不同的两件事，而两者的「同文」数字一模一样。
"""
from __future__ import annotations

import time


def _t(s: str, n: int = 60) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n] + "…"


BRANDS = ("新浪", "头条", "网易", "腾讯", "搜狐", "凤凰", "央视", "人民", "新华",
          "Video", "视频", "融媒", "日报", "晚报", "新闻")


def brand_of(names: list[str]) -> tuple[str, int]:
    """簇里最集中的那个机构名，以及它覆盖了几个号。

    「新浪新闻 / 新浪新闻客户端 / 新浪看点 / 手机上的新浪」发同一段通稿，
    那不是水军，是一家机构自己的分发矩阵——两者同文数字完全一样，只有名字能分开。
    """
    best, n_best = "", 0
    for b in BRANDS:
        n = sum(1 for x in names if b.lower() in (x or "").lower())
        if n > n_best:
            best, n_best = b, n
    return best, n_best


def verdict_of(cl: dict, vet: dict | None) -> tuple[str, str]:
    """返回 (verdict_key, 规模说明)。**不下「是水军」的结论**，只分三种形态。"""
    share = cl.get("media_share") or 0.0
    n = len(cl.get("uids") or ())
    names = [str(r.get("name") or "") for r in (cl.get("rows") or ())]
    brand, nb = brand_of(names)
    if nb >= 3 and nb >= 0.4 * max(1, n):
        return "none", "同文 %d 号 · 其中 %d 个名字含「%s」= 同一机构分发" % (n, nb, brand)
    if share >= 0.6:
        return "none", "同文 %d 号 · 其中 %.0f%% 名字含媒体词" % (n, share * 100)
    same = int((vet or {}).get("same_day") or 0)
    if vet and same >= 3:
        return "batch", "同文 %d 号 · 同日注册 %d 个（%s）" % (
            n, same, (vet.get("same_day_date") or "")[:10])
    if share < 0.3 and n >= 8:
        return "matrix", "同文 %d 号 · 媒体名仅 %.0f%%" % (n, share * 100)
    return "ambient", "同文 %d 号 · 媒体名 %.0f%%" % (n, share * 100)


def render(cl: dict, vet: dict | None = None) -> str:
    """一个簇 → 卡片正文（不含外壳）。"""
    uids = list(cl.get("uids") or ())
    rows = list(cl.get("rows") or ())
    out = ["## 1. 这个簇是什么", ""]
    out.append(
        "同一段文字被 **%d 个不同账号**发出，其中名字含媒体词（新闻/日报/融媒/发布/"
        "Video…）的占 **%.0f%%**。词条：%s。" % (
            len(uids), (cl.get("media_share") or 0) * 100,
            " / ".join("`%s`" % w for w in (cl.get("words") or [])[:4]) or "—"))
    out.append("")
    out.append("| 指标 | 值 |")
    out.append("|---|---|")
    out.append("| 账号数 | %d |" % len(uids))
    out.append("| 媒体名占比 | %.0f%% |" % ((cl.get("media_share") or 0) * 100))
    out.append("| 首发→末发跨度 | %s |" % _span(cl))
    out.append("| 文本长度 | %d 字 |" % len(cl.get("text") or ""))
    cw = cl.get("cross_words") or {}
    if cw:
        out.append("| 这批号覆盖的词条数 | 中位 %s / 最多 %s / ≥3 个的有 %s 个 |"
                   % (cw.get("median"), cw.get("max"), cw.get("ge3")))
    out.append("")

    out += ["## 2. 同文原文", "", "> %s" % _t(cl.get("text"), 200), ""]
    out += ["## 3. 谁在发（按发布时间）", "",
            "| 账号 | uid | 时间 | 点赞 |", "|---|---|---|---|"]
    for r in sorted(rows, key=lambda x: x.get("ts") or 0)[:12]:
        t = time.strftime("%m-%d %H:%M", time.gmtime((r.get("ts") or 0) + 8 * 3600))
        out.append("| %s | `%s` | %s | %s |" % (
            _t(r.get("name") or "", 14), r.get("uid"), t, r.get("likes") or 0))
    if len(rows) > 12:
        out.append("| … | 共 %d 行 | | |" % len(rows))
    out.append("")

    if vet:
        out += ["## 4. 身份核验（主页 detail）", "",
                "| uid | 名字 | 注册日 | 属地 |", "|---|---|---|---|"]
        for r in (vet.get("rows") or [])[:10]:
            out.append("| `%s` | %s | %s | %s |" % (
                r.get("uid"), _t(r.get("name") or "", 14),
                (r.get("reg_day") or "")[:10] or "?", r.get("ip") or "?"))
        out.append("")
        days = sorted((vet.get("days") or {}).items(), key=lambda kv: -kv[1])
        if days:
            out.append("注册日分布：" + " / ".join(
                "%s %d 个" % (d[:10], c) for d, c in days[:4]))
            out.append("")
        ips = sorted((vet.get("ips") or {}).items(), key=lambda kv: -kv[1])
        if ips:
            out.append("属地分布：" + " / ".join("%s %d" % (k, v) for k, v in ips[:4]))
            out.append("")

    out += ["## 5. 这张卡说明什么、不说明什么", "",
            "- **说明**：这段话是被 ≥%d 个账号在同一时间段发出的，账号身份见上表。" % max(2, len(uids)),
            "- **不说明**：这些账号是不是「被同一只手操作」——同文也可能来自媒体通稿、MCN 统一分发、"
            "或网友复制粘贴。判断要看第 4 段的注册日与属地，以及这些号是否还在别的词条里重复出现。",
            "- **下一步**：把同一批 uid 拿去 `bash mongo.sh matrix` 反查，看它们跨几个词条、跨几天。",
            ""]
    return "\n".join(out)


def _span(cl: dict) -> str:
    at = [float(r.get("ts") or 0) for r in (cl.get("rows") or []) if r.get("ts")]
    if not at:
        return "?"
    d = (max(at) - min(at)) / 60.0
    return "%.0f 分钟" % d if d < 180 else "%.1f 小时" % (d / 60.0)
