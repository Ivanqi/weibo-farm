"""说法卡（claim card）：谁在推、用哪些号、推什么。

## 与 buzz / matrix 的分工（不是降级，是视角不同）

- `buzz`：一个**词条**下面的人长什么样（发帖层为主，转发/评论现抓）；
- `matrix`：一段**文字**被哪些号发过（同文簇 + 主页身份）；
- `claim`：**一个说法**从出现到扩散的全程——首发是谁、谁在放大、分几层、谁被触达。

claim 卡要能替代另外两张回答问题的部分：它按说法取帖（比词条准），
按转发链取边（比同文簇能说明扩散），并且**所有数字都来自落库的边**，可复算。

## 八段，一段一个问题

0 结论（谁在推）· 1 说法与变体 · 2 首发时序 · 3 扩散分层 ·
4 转发者画像 · 5 互动者画像 · 6 触达层画像 · 7 放大器与源头 · 8 复核与局限
"""
from __future__ import annotations

import time


def _t(ts) -> str:
    if not ts:
        return "?"
    return time.strftime("%m-%d %H:%M", time.gmtime(float(ts) + 8 * 3600))


def _n(v) -> str:
    v = int(v or 0)
    return f"{v/10000:.1f}万" if v >= 10000 else str(v)


def _cut(s: str, n: int = 70) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n] + "…"


def verdict(c: dict) -> tuple[str, str]:
    """结论与强度。**只看结构，不猜动机。**"""
    d = c.get("diff") or {}
    n = d.get("n") or 0
    small = d.get("small_share") or 0
    bigv = d.get("bigv_share") or 0
    rep = d.get("repeat_share") or 0
    if not n:
        return "还没有转发链数据", "无"
    if small >= 0.6 and bigv <= 0.05 and rep < 0.15:
        return "低粉号为主扩散（转发层小号 %.0f%%，无账号重复转发）" % (small * 100), "强"
    if rep >= 0.15:
        return "少数号重复转发（%.0f%% 的边来自重复号）" % (rep * 100), "中"
    if bigv >= 0.4:
        return "大V/机构先发、逐层扩散", "无"
    return "转发层结构未见异常", "弱"


def render(c: dict) -> str:
    d = c.get("diff") or {}
    claim = c.get("claim") or {}
    A = []
    add = A.append
    vd, level = verdict(c)

    add("# 说法卡 · %s" % _cut(claim.get("rep") or c.get("word") or "", 24))
    add("")
    add("说法 `%s` · 帖子 **%d** 条（**%d** 个账号）· 变体 **%d** 种 · "
        "首次出现 **%s** · 抓取 **%s**"
        % (claim.get("cid") or "?", claim.get("n_posts") or 0, claim.get("n_uids") or 0,
           claim.get("variants") or 0, _t(claim.get("first")), _t(c.get("at"))))
    add("")

    add("## 0. 结论：谁在推")
    add("")
    add("- **结构**：%s（强度 **%s**）" % (vd, level))
    first3 = d.get("first3") or []
    if first3:
        tag = "首发" if c.get("complete") else "可及最早"
        add("- **%s**：%s —— %s（原帖发布后 **%s** 分钟%s）" % (tag, _t(first3[0].get("at")),
                                                       first3[0].get("name") or first3[0].get("uid"),
                                                       "%.0f" % d["delay_min"] if d.get("delay_min") is not None else "?",
                                                       "" if c.get("complete") else "，转发链未取全")
            )
    amps = d.get("amplifiers") or []
    if amps:
        add("- **放大**：%s" % "、".join("%s（%d 次）" % (a["name"] or a["uid"], a["n"])
                                        for a in amps[:3]))
    add("- **账号结构（转发层）**：<500 粉 **%.0f%%** · ≥5 万粉 **%.0f%%** · 粉丝中位 **%s**"
        % (d.get("small_share", 0) * 100, d.get("bigv_share", 0) * 100,
           _n(d.get("fans_median"))))
    _tot = c.get("total") or 0
    if c.get("complete"):
        add("- **采集完整性**：完整（%s 页 / %s 条，接口共 %s 条）"
            % (c.get("pages") or 0, d.get("n") or 0, _n(_tot)))
    else:
        _rch = c.get("reachable") or 0
        add("- **采集完整性**：**未取全** —— %s 页 / %s 条，接口共 **%s** 条（覆盖 %.1f%%）%s"
            % (c.get("pages") or 0, d.get("n") or 0, _n(_tot),
               (d.get("n") or 0) * 100.0 / max(1, _tot),
               ("；%d 页返回空（第 %s 页，接口分页有空洞/截断）"
                % (len(c.get("empty_pages") or [c["blocked_at"]]),
                   ", ".join(_n(x) for x in (c.get("empty_pages") or [c["blocked_at"]])[:4])))
               if (c.get("blocked_at") or c.get("empty_pages")) else ""))
        if _rch > 1:
            add("  → 接口最深只能翻到第 **%s** 页（约前 %s 条 = 时间上最近的一段），"
                "更早的转发我们**够不到**；所以上面的「可及最早」只能当"
                "「我们能看到的这批里谁最早」，不能当「这条帖是谁先转的」。"
                % (_n(_rch), _n(_rch * 20)))
        else:
            add("  → 因此上面的「可及最早」只说明**在我们取到的这批边里谁最早**，"
                "不能当「这条帖是谁先转的」。")
    add("")

    os_ = c.get("orig_stats") or {}
    if os_.get("burst"):
        add("- **起量时刻（按 post_stats 反推）**：%s —— 当时 **%.1f** 转/分，"
            "基线 %.2f（阈值 %.1f）；此后 %s"
            % (_t(os_["burst"]["at"]), os_["burst"]["rate_per_min"], os_.get("base_rate") or 0,
               os_.get("thr") or 0,
               "采点稀（间隔中位 %s 分钟），只当参考" % os_.get("gap_med_min")
               if os_.get("thin") else "间隔中位 %s 分钟" % os_.get("gap_med_min")))
    elif os_.get("n"):
        add("- **起量时刻**：暂不可判（只有 %d 个采点 / 间隔中位 %s 分钟，<3 点或没出现 4 倍基线）"
            % (os_.get("n") or 0, os_.get("gap_med_min")))
    add("")

    add("## 1. 说法与变体")
    add("")
    add("> %s" % _cut(claim.get("rep") or "", 160))
    add("")
    add("| 项 | 值 |")
    add("|---|---|")
    add("| 说法 ID | `%s` |" % (claim.get("cid") or "?"))
    add("| 帖数 / 账号数 | %d / %d |" % (claim.get("n_posts") or 0, claim.get("n_uids") or 0))
    add("| 变体数 | %d |" % (claim.get("variants") or 0))
    add("| 涉及词条 | %s |" % (" / ".join("`%s`" % w for w in (claim.get("words") or [])[:4]) or "—"))
    add("| 时间跨度 | %s → %s |" % (_t(claim.get("first")), _t(claim.get("last"))))
    add("")

    add("## 2. 首发时序（最早 10 条转发）")
    add("")
    add("| # | 时间 | 账号 | 粉丝 | 距原帖 |")
    add("|---|---|---|---|---|")
    origin = c.get("origin") or 0
    for i, e in enumerate((d.get("first") or [])[:10], 1):
        gap = ("%.0f 分" % ((e["at"] - origin) / 60.0)) if (origin and e.get("at")) else "?"
        add("| %d | %s | %s | %s | %s |" % (i, _t(e.get("at")), _cut(e.get("name") or "", 14),
                                           _n(e.get("fans")), gap))
    add("")

    add("## 3. 扩散分层（按距原帖发布多久）")
    add("")
    add("| 层 | 条数 | 小号占比 | 大V占比 | 粉丝中位 |")
    add("|---|---|---|---|---|")
    for L in (d.get("layers") or []):
        add("| %s | %d | %.0f%% | %.0f%% | %s |"
            % (L["label"], L["n"], L["small"] * 100, L["bigv"] * 100, _n(L.get("fans_median"))))
    if not d.get("layers"):
        add("| — | 0 | — | — | — |")
    add("")

    add("## 4. 转发者画像")
    add("")
    tiers = d.get("tiers") or {}
    add("| 粉丝档 | 条数 | 占比 |")
    add("|---|---|---|")
    nn = max(1, d.get("n") or 1)
    for k in ("<100", "100-499", "500-5k", "5k-50k", "≥50k", "未知"):
        add("| %s | %d | %.0f%% |" % (k, tiers.get(k, 0), (tiers.get(k, 0) / nn) * 100))
    add("")
    dm = c.get("demog") or {}
    if dm.get("lines"):
        add("**性别 / 年龄 / 属地**（主页 detail，样本 %d）" % (dm.get("n") or 0))
        add("")
        for ln in dm["lines"]:
            add("- %s" % ln.lstrip("- ")) if ln.startswith("- ") else add("- %s" % ln)
        add("")
    elif not dm:
        add("> 这张卡没核主页（`--demog N` 才核）。转发者画像只有粉丝档——"
            "性别/年龄/属地要花 N 次 `profile/detail` 请求。")
        add("")

    add("## 5. 互动者画像（评论区）")
    add("")
    dem = c.get("demand") or {}
    pool = (dem.get("content") or {}) if (dem.get("content") or {}).get("n") else (dem.get("commerce") or {})
    _cm = [c for c in (dem.get("commenters") or []) if c.get("uid")]
    if pool.get("n"):
        add("- 评论样本 **%d** 条 / **%d** 个账号" % (pool.get("n"), len(_cm)))
        if pool.get("kinds"):
            add("- 评论类型：" + " / ".join("%s %d" % (k, v) for k, v in pool["kinds"].items()))
        if pool.get("transact_share") is not None:
            add("- 交易词 **%.1f%%** · 意愿词 **%.1f%%**（交易词=已在掏钱边缘，意愿词=只是种草）"
                % (pool["transact_share"] * 100, pool["desire_share"] * 100))
        if _cm:
            fans = sorted([c["fans"] for c in _cm if c.get("fans")])
            add("- 评论者粉丝中位 **%s**（<500 粉占 %.0f%%）"
                % (_n(fans[len(fans) // 2]) if fans else "?",
                   (sum(1 for f in fans if f < 500) / max(1, len(fans))) * 100))
        if dm.get("comment_lines"):
            for ln in dm["comment_lines"]:
                add("- %s" % ln.lstrip("- "))
    else:
        add("- 没抓到评论（样本 0）—— 这一节空着，不要当成「没人评论」。")
    add("")

    add("## 6. 触达层画像（发帖 / 转发 / 评论 三层）")
    add("")
    rc = c.get("reach") or {}
    tiers = rc.get("tiers") or {}
    if tiers:
        add("| 层 | 账号数 | 粉丝中位 | <500 粉 | ≥5 万粉 | 高峰时段 |")
        add("|---|---|---|---|---|---|")
        for name in ("发帖", "转发", "评论"):
            t = tiers.get(name) or {}
            if not t.get("n_uids"):
                continue
            b = t.get("buckets") or {}
            m = max(1, t.get("measured") or 1)
            add("| %s | %d | %s | %.0f%% | %.0f%% | %s |"
                % (name, t["n_uids"], _n(t.get("fans_median")),
                   b.get("<500", 0) / m * 100, b.get("≥5万", 0) / m * 100,
                   "/".join("%02d 点" % h for h in (t.get("top_hours") or [])[:2]) or "—"))
        add("")
        if rc.get("verdict"):
            add("- %s" % rc["verdict"])
            add("")
        jc = rc.get("jaccard") or {}
        if jc:
            add("- 三层重合度（Jaccard）：" + " · ".join(
                "%s %s" % (k, v) for k, v in jc.items() if v is not None))
            add("")
    else:
        add("- 三层画像缺样本（转发/评论未取到）。")
        add("")

    add("## 7. 放大器与源头")
    add("")
    if amps:
        add("| 账号 | 转发次数 | 粉丝 |")
        add("|---|---|---|")
        for a in amps:
            add("| %s | %d | %s |" % (_cut(a["name"] or a["uid"], 16), a["n"], _n(a.get("fans"))))
        add("")
        add("同一账号在同一条链里转多次 = 手动顶帖 / 账号被复用；正常读者转一次就够。")
        add("")
    else:
        add("- 没有账号重复转发（每条边来自不同账号）。")
        add("")

    add("## 8. 怎么复核 + 局限")
    add("")
    add("- 边表：`monitor.diffusion_edges`，字段 `seed_mid / uid / at / text`，查说法：`--claim %s`"
        % (claim.get("cid") or "?"))
    add("- 说法合并规则：4-gram 相似度 ≥0.55 或短文本被长文本 80% 包含（`src/claims.py`）")
    add("- **局限**：只能看到接口返回的转发（去重后）；删帖、仅粉丝可见、被折叠的都看不到；"
        "转发时间取微博返回的 `created_at`，与本地时区无关但精度到分钟。")
    add("")
    return "\n".join(A)
