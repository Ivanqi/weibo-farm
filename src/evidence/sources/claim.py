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
from src import safe as _safe

import time
from src import safe
from src import signals as SG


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

def _pct(d) -> str:
    return "—" if not d or d.get("p") is None else "%.0f%%" % (100 * d["p"])


REASON = {
    "ok": "取全了（最后一条边就是接口里的最后一条）",
    "blocked": "接口返回空页（重试一次仍空）—— 平台分页截断，不是配额用完",
    "sampled": "为省配额只抽了部分页（等距抽样），覆盖=抽样比例",
    "page_cap": "接口最深只翻到第 {reach} 页，更早的边够不到",
    "max_edges": "达到单帖边数上限 MAX_EDGES，主动停止",
    "no_data": "第 1 页就没有数据（帖子已删/受限/无转发）",
    "unknown": "未识别的截断原因",
}

def _sample_truth_section(A, c):
    """§0 样本真相：本卡可判多少帖 / 这条说法一共多少帖（用户 2026-12-06）。"""
    sm = c.get("sample_truth") or {}
    n, m, d = int(sm.get("n") or 0), int(sm.get("m") or 0), sm.get("days") or 3
    if not n:
        return
    A.append("## 0. 这张卡的样本是多少（先看这个）")
    A.append("")
    A.append("- 本卡可判 **%d** 帖；这条说法近 **%g** 天共聚出 **%d** 帖（含同一句话的重复转发）"
             % (n, d, m))
    if m:
        # 原来这里是 `n / m`（可判帖 ÷ 簇内帖），3 帖簇 + 35 帖样本就印出「覆盖率 1167%」。
        # 方向是反的：我们**不知道**这条说法在全平台有多少帖（没抓全站），
        # 能算的只有「这条说法在本卡样本里占多少」。真覆盖率不可知，就别造一个数。
        _share = 100.0 * m / max(1, n)
        A.append("- 这条说法占本卡样本 **%.0f%%**（%d / %d 帖）" % (_share, m, n))
        A.append("- 全平台覆盖率：**不可知** —— 我们只抓了这批帖，没有「这条说法一共多少帖」的分母")
    A.append("- 读法：想看更大样本只能放宽聚类阈值或加长窗口；说法的真实扩散规模这张卡答不了。")
    A.append("")


def _peer_section(A, c):
    """0.0 同日同类中的位置 —— 免费的分母，用来说明「大还是小」。"""
    pr = c.get("peer") or {}
    if not pr.get("n"):
        return
    A.append("## 0.0 这条说法在同一天里算大吗（免费分母，零请求）")
    A.append("")
    A.append("当天共 **%d** 个说法簇（同词条 %d 个）。本卡的位置："
             % (pr["n"], pr.get("n_word") or 0))
    A.append("")
    A.append("| 指标 | 本卡 | 同日百分位 |")
    A.append("|---|---|---|")
    for label, key in (("账号数", "uids"), ("帖数", "posts"),
                       ("变体数", "variants"), ("时间跨度(小时)", "span")):
        d = pr.get(key) or {}
        if d.get("x") is None:
            continue
        pc = d.get("pct")
        A.append("| %s | %s | %s |" % (label, _n(d["x"]),
                                       "—" if pc is None else "**p%.0f**" % pc))
    msh = pr.get("media_share")
    if msh is not None:
        A.append("| 媒体名占比 | %.0f%% | %s |"
                 % (100 * msh, "≥60% = 通稿形态" if msh >= 0.6 else "低于通稿阈值"))
    A.append("")
    A.append("- **分档：%s** —— %s" % (pr.get("band") or "—", pr.get("why") or ""))
    _p50 = (pr.get("uids") or {}).get("p50")
    _p90 = (pr.get("uids") or {}).get("p90")
    if _p90 is not None and _p90 <= 2:
        A.append("- 当日账号数中位 **%s** / p90 **%s** —— 说法分布是**极端长尾**"
                 "（绝大多数说法只有 1~2 个号在发）。所以「号多」本身在这个语料里就是强信号："
                 "本卡 %s 个号已进当日最头部。" % (_n(_p50), _n(_p90), _n(pr["uids"]["x"])))
    else:
        A.append("- 当日账号数中位 **%s** / p90 **%s**：号数低于 p90 的说法，"
                 "单看「低粉占比」没有区分度（微博本来就长这样）。" % (_n(_p50), _n(_p90)))
    A.append("")


def _hist_section(A, c):
    """同类卡的历史兑现率 —— 让定性带「兑现记录」，而不是只有判断。"""
    h = c.get("hist") or {}
    if not h.get("n"):
        return
    A.append("## 0.05 同类卡的历史兑现率（判据准过多少次）")
    A.append("")
    A.append("- 近 %g 天回填 **%d** 张说法卡：其中 **%d** 张（%.0f%%）在 24 小时内转发有增长，"
             "**%d** 张（%.0f%%）上了热榜；转增量中位 **%d**。"
             % (h.get("days") or 90, h["n"], h.get("grew") or 0,
                100.0 * (h.get("grew") or 0) / max(1, h["n"]),
                h.get("hot") or 0, 100.0 * (h.get("hot") or 0) / max(1, h["n"]),
                h.get("d_median") or 0))
    A.append("- 这行数字是**回填出来的**（`monitor.card_outcomes`），不是估计："
             "卡片写出的 24 小时后抓一次现值，比基线算增量。")
    A.append("")


def _sample_section(A, c):
    """0.1 分母、抽样与不确定性 —— 用户 2026-11-26 要求：先把分母补上。"""
    smp = c.get("sample") or {}
    if not smp.get("n"):
        return
    from src import statsx as SX
    n = smp["n"]
    tot = smp.get("total_api") or 0
    A.append("## 0.1 分母、抽样与不确定性")
    A.append("")
    cov = smp.get("coverage")
    A.append("| 项 | 值 |")
    A.append("|---|---|")
    A.append("| 接口声明的转发总数 | **%s** 条（各原帖求和）|" % _n(tot))
    A.append("| 实际拿到（去重后） | **%d** 条 · 覆盖率 **%s** |"
             % (n, "—" if cov is None else "%.2f%%" % (100 * cov)))
    A.append("| 抓取方式 | 每页 %s 条；用页 %s；覆盖到第 **%s** 页（接口最深可翻 %s 页）|"
             % (smp.get("psize") or "?", ", ".join(str(p) for p in (smp.get("plan") or [])[:8]) or "—",
                _n(max(smp.get("plan") or [0])), _n(smp.get("reachable"))))
    rs = smp.get("reasons") or {}
    A.append("| 截断原因 | %s |" % ("；".join(
        (REASON.get(k, k).format(reach=_n(smp.get("reachable"))) + "（%d 条链）" % v)
        for k, v in rs.items()) or "—"))
    A.append("")
    # 抽样偏差：页是按时间倒序的，等距抽页 = 在时间上等距抽人，但**抽不到深页之前的历史**
    A.append("**抽样偏差（必须写在结论旁边）**")
    A.append("")
    A.append("- 转发列表按**时间倒序**分页，我们按页等距抽样 → 时间上是**等距抽样**，"
             "不是「只取最新」；但深页一旦被接口截断，**早期转发整段缺失**，"
             "缺的那一段恰好最可能藏着「首发」。")
    if cov is not None and cov < 0.01:
        A.append("- 覆盖率 **%.2f%%** 低于 1%%：这张卡的所有比例都只代表"
                 "**我们抽到的那批边**，不能外推成「这条帖的转发生态」。"
                 % (100 * cov))
    A.append("- 删帖/仅粉丝可见/被折叠的转发在这里**不可见**，"
             "所以「没有大V参与」这类断言不能用本卡支持。")
    A.append("")
    A.append("**置信区间（按页折设计效应后的 95% CI）**")
    A.append("")
    dv = smp.get("deff") or 1.0
    A.append("| 指标 | 值（95% CI） |")
    A.append("|---|---|")
    A.append("| <500 粉占比 | %s |" % SX.fmt_ci(smp.get("small") or {}))
    A.append("| ≥5 万粉占比 | %s |" % SX.fmt_ci(smp.get("bigv") or {}))
    A.append("| 重复转发号占比 | %s |" % SX.fmt_ci(smp.get("repeat") or {}))
    A.append("")
    if dv and dv > 1.05:
        A.append("> 设计效应 **%.1f**：同一页里的边往往是同一分钟的一次刷屏，彼此相关；"
                 "折掉之后有效样本只有 **%.0f** 条。区间按这个口径给的，比「n=%d」宽。"
                 % (dv, n / dv, n))
    else:
        A.append("> 设计效应 ≈1.0（页内相关没测出来，簇少于 3 页时也按 1.0 处理），"
                 "区间按独立样本给 —— 这是**偏乐观**的下限。")
    A.append("")
    # 时间基准
    sp = smp.get("seed_pub") or {}
    origin = smp.get("origin") or c.get("origin") or 0
    A.append("**时间基准**")
    A.append("")
    A.append("- 原帖发布时间 **%s**（+08:00，取 `posts.when`/`hot_posts.when`，不是抓取时间）"
             % _t(origin))
    if sp:
        A.append("- 种子帖：%s" % "；".join(
            "`%s` 发布 %s" % (str(k)[-6:], _t(v)) for k, v in list(sp.items())[:3]))
    A.append("- 抓取时刻 **%s** → 本卡描述的是「原帖发布后 %.1f 小时」这个切面"
             % (_t(smp.get("at")), ((smp.get("at") or 0) - origin) / 3600.0 if origin else 0))
    fspan = smp.get("first_span_s")
    if fspan:
        _mins = fspan / 60.0
        A.append("- **首发区间**：最早那条边来自第 %s 页，该页时间跨度 **%.0f 分钟** → "
                 "真实首发只可能落在「%s 前后 %.0f 分钟」内，精确到页不精确到条。"
                 % (_n(smp.get("first_page")), _mins,
                    _t((c.get("diff") or {}).get("t_first")), _mins))
    A.append("")


def _joint_section(A, c):
    """0.2 联合特征 vs 基线 —— 「低粉」单独看没有意义。"""
    jt = c.get("joints") or {}
    if not jt.get("n"):
        return
    from src import statsx as SX
    A.append("## 0.2 联合特征（低粉 × 新号 × 无头像 × 同质文本）")
    A.append("")
    A.append("单看「低粉占比高」没有意义 —— 微博本来就长这样。要问的是："
             "这批号是不是**同时**又是新号、又没头像、又没写自己的话。")
    A.append("")
    A.append("| 特征 | 转发层（本卡，n=%d / %d 号） | 同议题发帖层基线 | 差值检验 |"
             % (jt["n"], jt.get("n_uids") or 0))
    A.append("|---|---|---|---|")
    rows = [("低粉 <100", "low", "low_vs"), ("新号 ≤180 天", "new", "new_vs"),
            ("默认/无头像", "noavatar", "noavatar_vs")]
    ba = jt.get("base") or {}
    for label, k1, k2 in rows:
        # 基线里的 n 可能是 None（没采到基线），%d 会直接抛 TypeError。
        b = ("%s（n=%s）" % (SX.fmt_ci(ba.get(k1) or {}), _n(ba.get("n"))))
        vs = ba.get(k2)
        diff = ("z=%.1f，p=%s" % (vs["z"], ("%.3f" % vs["p"]) if vs["p"] >= 0.001 else "<0.001")
                if vs else "—")
        A.append("| %s | %s | %s | %s |" % (label, SX.fmt_ci(jt.get(k1) or {}), b if ba else "未采基线", diff))
    A.append("| **四项同时命中** | %s | — | — |" % SX.fmt_ci(jt.get("all4") or {}))
    A.append("| 低粉 且 无头像 | %s | — | — |" % SX.fmt_ci(jt.get("low_noavatar") or {}))
    A.append("")
    if jt.get("age_median") is not None:
        A.append("- 这批号的账号龄中位 **%s 天**（注册日来自 `profile/detail`）" % _n(jt["age_median"]))
    A.append("- 口径：「同质文本」＝转发正文与说法代表文本 4-gram 相似度 ≥0.55（等于没写自己的话）；"
             "「无头像」＝`userInfo.profile_image_url` 含 default 或为空；"
             "「新号」＝注册 ≤180 天（没取到注册日的号**不进分母**，也不当新号）。")
    if not ba:
        A.append("- 基线未采（`--baseline N` 才采，花 N 组请求）：没有基线时上面的比例**只能当描述**，"
                 "不能当「高于常态」。")
    A.append("")



def _trail_section(add, c: dict):
    """同一说法的轨迹：换过几个词条、跨了几天。

    buzz 卡以「词条」为单元，答不了这个；claim 以「说法」为单元，只有它能答。
    """
    tr = c.get("trail") or []
    for _ln in _rebut_section(c):
        add(_ln)
    add("## 1.5 同一说法的轨迹（跨天 / 跨词条）")
    add("")
    if not tr:
        add("> 近 7 天其它词条里没找到这段文字（含改写）——它是**只在这一条热搜里出现过**的说法。")
        add("")
        return
    add("| 日期 | 词条 | 帖 | 号 |")
    add("|---|---|---|---|")
    for r in tr[:12]:
        add("| %s | %s | %d | %d |" % (r["day"], (r["word"] or "—")[:18], r["n"], r["n_uids"]))
    add("")
    words = {r["word"] for r in tr if r["word"]}
    add("> 共 %d 段出现、涉及 %d 个词条。**换词条不等于换人**——这是「同一段文案被搬到新热点上」"
        "最直接的证据，也是 buzz 卡（按词条切）结构上看不见的一层。" % (len(tr), len(words)))
    add("")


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


def _rebut_section(c: dict) -> list[str]:
    """辟谣报道声量（2026-12-03 改口径）。

    旧版叫「有没有人反驳」，判据是「与本说法 4-gram 重叠 ≥0.25 且含否认词」——
    实测 2 天 5 万帖里 0 对：被否认的说法只有十几个字、说法簇代表句是整段帖文，
    字面重合永远够不着；改用实体锚点又配出 9 对全假（Love / SpaceX / 专案组）。

    人的标注把根因说清楚了：正例池 34 条里 33 条被判「不是否认」，其中包含
    「中国篮协发声明辟谣…均不属实」——那不是当事人否认，是**媒体在报道一次辟谣**。
    语料里绝大多数辟谣都以「报道」形态出现，所以这段改成统计「显式辟谣报道」，
    并按发帖号分档（政务/媒体/个人），口径写在卡上。不做配对、不做定性。
    """
    d = c.get("rebut") or {}
    items = d.get("items") or []
    n = int(d.get("n") or 0)
    head = ["", "## 1.9 辟谣报道声量（显式字样）", ""]
    # 2026-12-03 实测撞到的退化情形：说法词条本身就叫「…含致癌物**不实**」，
    # 于是「样本里的每一条帖都含辟谣字样」（35/35 = 100%），这一段失去区分度。
    # 这种情况要说清楚「本条说法本身就是辟谣句」，而不是印一个 100%。
    _rep = str((c.get("claim") or {}).get("rep") or c.get("rep") or "")
    if any(w in _rep for w in ("辟谣", "不实", "造谣", "谣言")) and n >= max(3, int(0.8 * max(1, int(d.get("a") or 0)))):
        return head + [
            "> 本条说法**本身就是一句辟谣**（说法里就带「辟谣/不实/造谣」），",
            "> 所以「样本里有多少条在辟谣」恒等于样本量（%s 条），这一段对它没有区分度。"
            % (d.get("a") or n),
            "",
            "要问的是另一件事：**被它否定的那条说法，传了多远**。",
            "那需要按「否定前的说法」再聚一次类，属于下一步（尚未实现）。",
        ]
    if not n:
        return head + [
            "- 本词条近 7 天：**0 条**帖含「辟谣/不实/造谣」字样。",
            "- 这只说明**我们采到的样本里没有辟谣报道**；官方辟谣常单发、量小、排在搜索后面，"
            "不代表这件事没有被辟谣。",
        ]
    out = head + ["| 项 | 值 |", "|---|---|",
                  "| 本说法规模 | %s 帖 |" % (d.get("a") or "—"),
                  "| 含辟谣字样的帖 | **%d 条** |" % n,
                  "| 其中政务号 / 媒体号 / 个人号 | %s / %s / %s |"
                  % (d.get("n_gov", 0), d.get("n_media", 0), d.get("n_other", 0))]
    for it in items[:5]:
        out.append("")
        out.append("- [%s] %s %s「%s」" % (it.get("kind") or "?", it.get("day") or "",
                                          it.get("name") or "", str(it.get("text") or "")[:60]))
    out += ["", "> 口径：这是**报道里的辟谣**（谁发的、说了什么），不是当事人原话；"
            "只统计显式出现「辟谣/不实/造谣」字样的帖，不做语义分类。"
            "「报道了辟谣」与「当事人否认」是两件事，这一段只回答前者。"]
    return out


def _spread_section(A, c) -> None:
    """把「同一表述在扩散」当**事实**印出来：几个账号、几帖、几条给了出处。

    为什么不写「谣言」：2026-12-07 人工 30 条分层抽样，这个判定 P=0.30，且正负例在
    材料比/center/spread 上不可分（见 docs/rules.md R40）—— 议题线的判定已停用。
    但「N 个账号在说同一句、其中 K 条给了出处」是能点回原帖核对的事实，
    用户拿它自己判断算不算在传，不需要我们替他下结论。
    """
    sp = c.get("spread") or {}
    n = int(sp.get("n_accounts") or 0)
    m = int(sp.get("n_posts") or 0)
    if n <= 0 or m <= 0:
        return
    k = int(sp.get("n_material") or 0)
    A("## 表述扩散（事实，不是结论）")
    A("")
    A("同一句表述出现在 **%d 个账号**、**%d 条帖**里；其中 **%d 条**给了出处或材料（%.0f%%）。"
      % (n, m, k, 100.0 * k / max(1, m)))
    if k == 0:
        A("**没有人给出处** —— 这只说明这句话在扩散，不能说明它是真的还是假的。")
    else:
        A("给了出处的帖可以在「原始材料」里点开核对；出处本身可不可信，不在这张卡的判断范围内。")
    A("")


def render(c: dict, contrast: str = "") -> str:
    d = c.get("diff") or {}
    claim = c.get("claim") or {}
    A = []
    add = A.append
    vd, level = verdict(c)
    _sample_truth_section(A, c)

    add("# 说法卡 · %s" % _cut(claim.get("rep") or c.get("word") or "", 24))
    add("")
    add("说法 `%s` · 帖子 **%d** 条（**%d** 个账号）· 变体 **%d** 种 · "
        "首次出现 **%s** · 抓取 **%s**"
        % (claim.get("cid") or "?", claim.get("n_posts") or 0, claim.get("n_uids") or 0,
           claim.get("variants") or 0, _t(claim.get("first")), _t(c.get("at"))))
    add("")

    add("## 这张卡和 buzz 卡的分工（先读这段）")
    add("")
    add("- **buzz 卡以「词条」为单元**：这一屏是谁在发、有没有买榜、同稿几组。")
    add("- **这张卡以「说法」为单元**：这一句话从哪出来、被改成多少个版本、现在谁还在搬。")
    add("- 重叠的那两段（传播分层、转发者画像）这里只给结论行，展开看 buzz 卡。")
    add("")
    _spread_section(add, c)

    add("## 0. 结论：谁在推")
    # 水军总闸（六信号 + 一个总闸，与 spam / buzz 同一份实现）
    try:
        if c.get("sig"):
            add("")
            add("> %s" % SG.line(c["sig"]))
    except Exception as e:                                   # noqa: BLE001
        print("  [claim] 水军总闸渲染失败：%r" % (e,))
        _safe.skip('claim.py:394', e)
    # 说法传记（用户 2026-12-05：卡太单调，要有「变化」与「对立面」）
    try:
        from src.evidence import biography as BG
        A.extend(BG.lines(c.get("bio") or {}))
        from src.evidence import pushers as PU
        A.append("")
        A.append("### 谁在推（可点开复核）")
        A.append("")
        A.extend(PU.lines(c.get("pushers") or {}))
    except Exception as e:                                   # noqa: BLE001
        print("  [claim] 传记渲染失败：%r" % (e,))
        _safe.skip('claim.py:405', e)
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
    smp = c.get("sample") or {}
    if smp.get("small") and smp["small"].get("p") is not None:
        add("- **账号结构（转发层）**：<500 粉 **%.0f%%**（95%%CI %.0f~%.0f%%，n=%d）· "
            "≥5 万粉 **%.0f%%** · 粉丝中位 **%s**"
            % (smp["small"]["p"] * 100, smp["small"]["lo"] * 100, smp["small"]["hi"] * 100,
               smp["small"]["n"], (smp.get("bigv") or {}).get("p", 0) * 100,
               _n(d.get("fans_median"))))
    else:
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

    _peer_section(A, c)
    _hist_section(A, c)
    _sample_section(A, c)
    _joint_section(A, c)
    if contrast:
        A.append(contrast)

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

    _trail_section(add, c)

    add("## 2. 首发时序（最早 10 条转发）")
    add("")
    _anc = c.get("anchor") or {}
    _su = [str(x) for x in (c.get("seeds_used") or [])]
    if _anc.get("mid"):
        if _su and str(_anc["mid"]) in _su:
            add("- 时间线基于**案卷同一条原帖** %s（两边看的是同一件事）。" % _anc["mid"])
        elif _su:
            add("- ⚠ 时间线基于原帖 **%s**，不是案卷锚点 %s —— 锚点那条没有可抓的转发"
                "（常见于带货券帖：各自发帖、不转同一条）。" % (_su[0], _anc["mid"]))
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
        # 领域画像（评论区这些人平时发什么）：只读缓存，不发请求。
        # 点赞列表拿不到（接口不公开），所以是「发博领域」不是「关注领域」。
        try:
            from src.evidence import domains as DMS
            _dl = DMS.lines(DMS.combine(DMS.load(), [c.get("uid") for c in _cm], cap=60),
                            label="评论者")
            for _b in _dl:
                add(_b)
        except Exception as e:
            safe.skip(__file__, e)
            pass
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
    _cov = (c.get("sample") or {}).get("coverage")
    if _cov is not None:
        add("- **这张卡能支持什么**：在覆盖率 %.2f%% 的抽样下，能说的是「我们看到的这批边里，"
            "低粉/重复转发的结构如何」；不能说的是「这条帖整体是谁在推」。"
            "把覆盖率补到 10%% 以上，结论才配写进决策。"
            % (100 * _cov))
    add("- **局限**：只能看到接口返回的转发（去重后）；删帖、仅粉丝可见、被折叠的都看不到；"
        "转发时间取微博返回的 `created_at`，与本地时区无关但精度到分钟。")
    add("")
    return "\n".join(A)
