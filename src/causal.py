"""因果假设账本（ACH 的极简版）。

**不是什么**：不推断因果。我们没有反事实、没有对照组，且样本按结果选择
（只有"上了热搜"的事才进库），任何"X 导致 Y"的估计都不可识别。

**是什么**：把语料里**已经有人在说的**因果说法抽出来，按假设分组，
逐条给支持 / 反对 / 归因方（官方文件 / 主流媒体 / 自媒体 / 个人），
并把"官方有没有给原因"当成**结构性事实**单列——这一条是可以当场核实的。

设计参照：政治学的 process tracing（机制的可观察含义）+ 情报分析的 ACH
（竞争性假设分析：不选真相，只比假设间的证据一致度）。

规则而非模型：每条结论都能点回原帖，跑一次零请求。
"""

from __future__ import annotations

import re

# ── 连接词：一句话里出现这些，说明它在讲"因为/所以"
CONN = re.compile(
    r"因为|由于|导致|背后是|联系到|涉及|涉嫌|缘由|起因|为此|于是|所以"
    r"|未说明原因|没说原因|没有说明|不能推断|未必|并非|不是因为"
    r"|另有任用|健康原因|到龄|正常调整|例行调整|届满"
)

# ── 否定 / 反向：出现在同一句里就记"反对这条假设"
DOUBT = re.compile(r"不能推断|未必|没有证据|无从判断|谈不上|无关|不存在|纯属")
NEG_LOCAL = re.compile(r"(没有|没|不|未|非|并非)$")   # 只看 cue 词前 8 字

# ── 官方口径：文号、「据…消息」、政府/通报 等
R_DOCNO = re.compile(r"[〔\[［(（]\s*20\d{2}\s*[〕\]］)）]\s*\d+\s*号|苏政发|政发")
R_OFFICIAL = re.compile(r"省政府|人民政府|通报|公告|任免|任命|免去|决定|办公厅|纪委|监察")

# ── 假设族：cue 词命中就归到这条假设（顺序敏感：先具体后泛化）
SPLIT = re.compile("(?<=[。！？!?；;"
                   + chr(10) + "])")

HYPS = (
    ("h_incident", "文物流失案（捐赠古画被定赝品后流出）",
     re.compile(r"文物|古画|画作|藏品|捐赠|赝品|流失|南博|博物院"),
     # 可观察含义：若因这桩案子被免，语料里应能看到「调查/追责/立案/审计/追回」之类动作
     re.compile(r"调查|核查|追责|立案|审计|追回|追缴|处理结果|问责")),
    ("h_discipline", "违纪违规（被查处）",
     re.compile(r"违纪|违法|被查|查处|调查|通报|严重违反"),
     re.compile(r"纪委|监委|留置|双开|处分|通报批评")),
    ("h_transfer", "另有任用 / 组织调整",
     re.compile(r"另有任用|组织调整|工作需要|交流任职|调任"),
     re.compile(r"任命|履新|新任|党委书记|接任")),
    ("h_age", "年龄 / 健康 / 退休",
     re.compile(r"到龄|退休|年龄|健康|身体|生病|病"),
     re.compile(r"\d{2,4}\s*年\s*\d{1,2}\s*月生|\d{2}\s*岁|到龄|退休")),
    ("h_resign", "本人请辞 / 主动辞职",
     re.compile(r"请辞|辞职|主动|本人提出"),
     re.compile(r"辞去|辞职申请|本人表示")),
)

# 句子长度下限：太短的片段（「因为。」「由于」）没有分析价值
MIN_CHARS = 8


def _sents(text: str) -> list[str]:
    out = []
    for s in SPLIT.split(text or ""):
        s = s.strip().strip("\u3000 ")
        if len(s) >= MIN_CHARS:
            out.append(s)
    return out


def _kind_of(name: str, text: str) -> str:
    """归因方：官方 / 媒体 / 自媒体 / 个人。

    只看名字与是否带文号，不猜动机（那需要主页核验，这里零请求）。
    """
    try:
        from src.account_kind import kind_of as _k
        k = _k(name or "")
    except Exception:
        k = "person"
    if R_DOCNO.search(text) or k in ("gov",):
        return "官方"
    if k in ("media", "org"):
        return "媒体"
    if (name or "").endswith(("新闻", "日报", "晚报", "时报", "观察", "融媒", "发布")):
        return "媒体"
    return "个人"


def polarity(sent: str, pat) -> int:
    """这句对这个假设是 支持(+1) / 反对(-1) / 无关(0)。

    只看 cue 词**前面 8 个字**有没有否定词（「没有到龄」→ 反对「年龄」假设），
    整句有明确怀疑词（不能推断/未必）也算反对。不用全局 NEG 表——
    第一版就是这么错的，把「要么健康原因，要么另有任用」判成了反对。
    """
    if not pat.search(sent):
        return 0
    if DOUBT.search(sent):
        return -1
    for m in pat.finditer(sent):
        head = sent[max(0, m.start() - 8):m.start()]
        if NEG_LOCAL.search(head):
            return -1
    return 1


def scan(rows, limit: int = 400) -> list[dict]:
    """抽出所有"在讲因果"的句子。

    每项：`{mid, name, kind, sent, neg, hyps}`；`kind` 是归因方。
    """
    out: list[dict] = []
    for r in (rows or [])[:limit]:
        text = (r.get("text") or r.get("title") or "").strip()
        if not text:
            continue
        name = r.get("name") or ""
        for s in _sents(text):
            if not CONN.search(s):
                continue
            hyps = [h[0] for h in HYPS if h[2].search(s)]
            out.append({
                "mid": r.get("mid") or r.get("note_id") or "",
                "name": name,
                "kind": _kind_of(name, s),
                "sent": s[:160],
                "hyps": hyps, "_row": r,
            })
    return out


def official(rows, limit: int = 400) -> dict:
    """官方口径：条数、是否给出原因、样本。

    "有没有给原因"是结构事实：只写"免去职务/任命"而不写原因 = 没给。
    """
    hits, no_reason = [], 0
    for r in (rows or [])[:limit]:
        text = (r.get("text") or r.get("title") or "").strip()
        if not text or not R_OFFICIAL.search(text):
            continue
        if _kind_of(r.get("name") or "", text) not in ("官方", "媒体"):
            continue
        hits.append({"mid": r.get("mid") or "", "name": r.get("name") or "",
                     "sent": text[:140], "docno": bool(R_DOCNO.search(text))})
        if not re.search(r"因为|由于|鉴于|因[^为]|系因|原因是", text):
            no_reason += 1
    return {"n": len(hits), "no_reason": no_reason, "samples": hits[:3]}


def ledger(rows, limit: int = 400) -> dict:
    """事件族级的因果假设账本。

    返回 `{hyp: [{key, name, support, against, ev_for[], ev_against[]}],
    official, unclassified, note}`；`unclassified` 是有连接词但没归到任何假设的条数。
    """
    items = scan(rows, limit=limit)
    by = {}
    _PAT = {h[0]: h[2] for h in HYPS}
    for it in items:
        for h in it["hyps"]:
            by.setdefault(h, {"support": 0, "against": 0, "ev_for": [], "ev_against": []})
            side = "support" if polarity(it["sent"], _PAT[h]) > 0 else "against"
            if it["sent"] in by[h].get("_seen_" + side, set()):
                continue
            by[h].setdefault("_seen_" + side, set()).add(it["sent"])
            by[h][side] += 1
            box = by[h]["ev_for" if side == "support" else "ev_against"]
            if it["sent"] in {x["sent"] for x in box}:      # 同一段话被两个集合各收一次
                continue
            if len(box) < 3:
                box.append({"name": it["name"], "kind": it["kind"],
                            "sent": it["sent"], "mid": it["mid"]})
    hyp = []
    for key, desc, _pat, _imply in HYPS:
        d = by.get(key)
        if not d:
            continue
        hyp.append({"key": key, "name": desc,
                    "support": d["support"], "against": d["against"],
                    "ev_for": d["ev_for"], "ev_against": d["ev_against"]})
    hyp.sort(key=lambda x: (-(x["support"] + x["against"]), x["key"]))
    return {
        "hyp": hyp,
        "presence": presence(rows, limit=limit),
        "mined": mined(rows, limit=limit),
        "missing": missing(rows, limit=limit),
        "order": order(rows, limit=limit),
        "imply": implications(rows, limit=limit),
        "official": official(rows, limit=limit),
        "unclassified": sum(1 for i in items if not i["hyps"]),
        "unclassified_samples": [
            {"name": i.get("name") or "", "kind": i.get("kind") or "",
             "sent": (i.get("sent") or "")[:110]}
            for i in items if not i["hyps"]][:3],
        "n_conn": len(items),
        "note": ("这是**报道中的因果说法分布**，不是本卡的因果判断："
                 "我们没有反事实、没有对照组，样本还按「上了热搜」选择，"
                 "任何「X 导致 Y」的估计都不可识别。"),
    }


# ── 2026-12-05 三项补充：缺失证据 / 解释的传播顺序 / 假设的可观察含义 ─────────
R_UNIT_ITEM = re.compile(r"文号|编号|通知|文件|公告|任免|党组|党委会")
R_RESPOND = re.compile(r"本人|当事(人)?(回应|表示)|接受采访|表示(将|会)")


def missing(rows, limit: int = 400) -> dict:
    """**我们没看到什么**：把"缺失"当事实写出来，而不是留在空白里。

    与 official() 的区别：official 只问"给没给原因"，这里问"该有的要件有没有"。
    参照法证的「要件事实」：一个免职公告通常应有 原因/文号/生效时间/分管范围。
    """
    off = [r for r in (rows or [])[:limit]
           if R_OFFICIAL.search((r.get("text") or "")) and
           _kind_of(r.get("name") or "", r.get("text") or "") in ("官方", "媒体")]
    joined = " ".join((r.get("text") or "")[:400] for r in off)
    n = len(off)
    return {
        "n_official": n,
        "no_reason": sum(1 for r in off
                         if not re.search(r"因为|由于|鉴于|因[^为]|系因|原因是", r.get("text") or "")),
        "no_docno": (not R_DOCNO.search(joined)) and n > 0,
        "no_unit_item": (not R_UNIT_ITEM.search(joined)) and n > 0,
        "no_response": (not R_RESPOND.search(joined)) and n > 0,
    }


def order(rows, limit: int = 400) -> dict:
    """**解释的传播顺序**：谁第一个给出解释、随后是谁在放大。

    只用发布时间（没有发布时间的不参与排序，R6）——不拿抓取时间冒充。
    """
    from src.times import pub_ts
    it = [i for i in scan(rows, limit=limit) if not i.get("hyps") is None]
    stamped = []
    for i in it:
        r = i.get("_row") or {}
        t = pub_ts(r) if r else None
        if t:
            stamped.append((t, i))
    stamped.sort(key=lambda x: x[0])
    if not stamped:
        return {}
    t0, first = stamped[0]
    after = {}
    for t, i in stamped[1:]:
        if t - t0 <= 3600:           # 首个解释出现后 1 小时内的跟进
            after[i["kind"]] = after.get(i["kind"], 0) + 1
    return {"t_first": t0, "name_first": first.get("name") or "",
            "kind_first": first.get("kind") or "",
            "first_sent": (first.get("sent") or "")[:100],
            "after_1h": after, "n_conn": len(stamped)}


def implications(rows, limit: int = 400) -> list[dict]:
    """**假设的可观察含义**：若 H 成立，语料里应还能看到 X；X 有没有。

    这是把"假设"变成"可检验"的最低成本做法 —— 不需要反事实，只需要数据里找痕迹。
    """
    text = " ".join(((r.get("text") or "")[:400]) for r in (rows or [])[:limit])
    out = []
    for key, desc, _pat, imply in HYPS:
        hit = imply.search(text) if imply else None
        out.append({"key": key, "name": desc,
                    "seen": bool(hit), "ev": (hit.group(0) if hit else "")})
    return out


# ── C：解释的有无（任何事件类型都成立，永不空白）────────────────────────────
def presence(rows, limit: int = 400) -> dict:
    """只回答"有没有人给原因、谁给的、分歧几条"，不列假设。

    这是 B 的兜底：换任何议题都能出声，读者至少知道"做了分析、结论是没人解释"。
    """
    items = scan(rows, limit=limit)
    by_kind, sents = {}, set()
    for it in items:
        k = it.get("kind") or "个人"
        by_kind[k] = by_kind.get(k, 0) + 1
        sents.add((it.get("sent") or "")[:60])
    off = bool(by_kind.get("官方"))
    return {"n_expl": len(items), "by_kind": by_kind, "official_explains": off,
            "n_distinct": len(sents)}


# ── B：从语料里挖解释（不预设假设，让解释从数据长出来）──────────────────────
R_CAUSE_TAIL = re.compile(r"(?:因为|由于|原因是|缘由是|起因是|考虑到|鉴于)(.{4,40})")


def _norm_clause(x: str) -> str:
    x = re.sub(r"[\s，。、；：!？,.;:!?\"'“”‘’()（）\[\]【】]", "", x or "")
    x = re.sub(r"^(的|是|了|在|这|那|就|都|也|很|太)+", "", x)
    return x[:40]


def _similar(a: str, b: str, min_shared: int = 6) -> bool:
    """共享 ≥6 字连续片段，或 4-gram Jaccard ≥0.45 —— 判两个解释是不是同一类。"""
    if not a or not b:
        return False
    n = min(len(a), len(b))
    for L in range(n, min_shared - 1, -1):
        for i in range(0, len(a) - L + 1):
            if a[i:i + L] in b:
                return True
    ga = {a[i:i + 4] for i in range(max(0, len(a) - 3))}
    gb = {b[i:i + 4] for i in range(max(0, len(b) - 3))}
    if not ga or not gb:
        return False
    return len(ga & gb) / len(ga | gb) >= 0.45


def mined(rows, limit: int = 400, top: int = 5) -> list[dict]:
    """把「因为/由于…」后面的短语抽出来聚类，得到**语料自己的解释族**。

    与 HYPS 的区别：HYPS 是人写的五条（只适配人事任免）；这里是数据长的，
    换议题照样有输出。样本里出现 ≥2 次的才算一类，避免单个帖的私人说法上榜。
    """
    from src.times import pub_ts
    buckets: list[dict] = []
    for r in (rows or [])[:limit]:
        text = (r.get("text") or "").strip()
        if not text:
            continue
        t = pub_ts(r) or 0
        for sent in _sents(text):
            m = R_CAUSE_TAIL.search(sent)
            if not m:
                continue
            cl = _norm_clause(m.group(1))
            if len(cl) < 4:
                continue
            kind = _kind_of(r.get("name") or "", sent)
            for b in buckets:
                if _similar(cl, b["key"]):
                    b["n"] += 1
                    if t and (not b["first"] or t < b["first"]):
                        b["first"], b["first_name"], b["first_kind"] = t, r.get("name") or "", kind
                    if len(b["samples"]) < 2 and sent[:80] not in b["samples"]:
                        b["samples"].append(sent[:80])
                    break
            else:
                buckets.append({"key": cl, "n": 1, "first": t,
                                "first_name": r.get("name") or "", "first_kind": kind,
                                "samples": [sent[:80]]})
    out = [b for b in buckets if b["n"] >= 2]
    out.sort(key=lambda b: (-b["n"], b["key"]))
    return out[:top]


def lines(led: dict, cap: int = 3) -> list[str]:
    """渲染成卡上的 markdown 行（无数据时返回空表）。"""
    if not led:
        return []
    _HEAD: list[str] = []
    pre = led.get("presence") or {}
    if pre.get("n_expl") is not None:
        _out = ["### 因果账本（报道里的说法，不是本卡的因果判断）", ""]
        kinds = "、".join("%s %d 条" % (k, v) for k, v in (pre.get("by_kind") or {}).items())
        _out.append("**有没有人给原因**：样本里 %d 条带因果说法（%s）；"
                    "官方解释：%s。"
                    % (pre.get("n_expl") or 0, kinds or "-",
                       "**有**" if pre.get("official_explains") else "**没有**"))
        if not pre.get("n_expl"):
            _out += ["", "这些帖只在描述现象，没有解释原因 —— 这本身是结论。"]
        _out.append("")
        _md = led.get("mined") or []
        if _md:
            from src.times import fmt as _f
            _out.append("**语料里长出来的解释**（出现 ≥2 次的才列）：")
            _out.append("")
            _out.append("| 解释 | 出现 | 最早 | 谁先说 |")
            _out.append("|---|---|---|---|")
            for b in _md:
                _out.append("| %s | %d | %s | %s |"
                            % (b["key"][:24], b["n"],
                               _f(b["first"]) if b.get("first") else "-",
                               "%s（%s）" % (b.get("first_name") or "-", b.get("first_kind") or "-")))
            _out.append("")
            for b in _md[:2]:
                if b.get("samples"):
                    _out.append("> %s" % b["samples"][0])
                    _out.append("")
        _HEAD = _out
    if not (led.get("hyp") or led.get("official", {}).get("n")):
        # 有因果说法但一条都没归到假设族 —— 这本身是信息（假设族是为「人事任免」写的），
        # 不能让卡上直接消失：读者会以为"没做"。
        if not led.get("n_conn"):
            return _HEAD
        out2 = ["#### 预设假设族（人工写的，只适配人事任免 / 文物流失这类事件）", "",
                "**样本里 %d 条带因果连接词，但一条也没落进这五条**"
                "（当前的假设族是为「人事任免 / 文物流失」这类事件写的："
                "文物流失、违纪被查、另有任用、到龄、请辞）。" % led["n_conn"], ""]
        for smp in (led.get("unclassified_samples") or [])[:3]:
            out2.append("  - [%s] %s" % (smp.get("kind") or "-", smp.get("sent") or ""))
        off2 = led.get("official") or {}
        out2 += ["", "官方/媒体口径：**%d 条**。" % (off2.get("n") or 0), ""]
        out2.append("> 口径：%s" % (led.get("note") or ""))
        return _HEAD + out2
    out = _HEAD + ["**预设假设族**（人工写的，只适配人事任免 / 文物流失这类事件）：", ""]
    off = led.get("official") or {}
    if off.get("n"):
        tag = ("**未给出原因**" if off.get("no_reason") == off["n"]
               else ("**给出了原因**" if off.get("no_reason") == 0 else "部分给出原因"))
        out.append("**结构性事实**：官方/媒体口径 %d 条，其中 %d 条%s。"
                   % (off["n"], off["no_reason"], tag))
        s0 = (off.get("samples") or [{}])[0]
        if s0.get("sent"):
            out.append("")
            out.append("> %s —— %s" % (s0.get("name") or "-", s0["sent"]))
        out.append("")
    for h in led.get("hyp") or []:
        out.append("**%s** · 支持 %d · 反对 %d" % (h["name"], h["support"], h["against"]))
        for e in (h.get("ev_for") or [])[:cap]:
            out.append("  - 支持 [%s] %s" % (e["kind"], e["sent"][:80]))
        for e in (h.get("ev_against") or [])[:cap]:
            out.append("  - 反对 [%s] %s" % (e["kind"], e["sent"][:80]))
        out.append("")
    # ── 缺失证据（我们没看到什么）
    mi = led.get("missing") or {}
    if mi.get("n_official"):
        gaps = []
        if mi.get("no_docno"):
            gaps.append("免职文号/通知编号")
        if mi.get("no_unit_item"):
            gaps.append("任免文件或党组会记录")
        if mi.get("no_response"):
            gaps.append("当事本人回应")
        if gaps:
            out.append("**缺失的证据**：官方/媒体 %d 条里，没有出现 %s。"
                       % (mi["n_official"], "、".join(gaps)))
            out.append("")

    # ── 解释的传播顺序（谁先解释、谁跟进）
    od = led.get("order") or {}
    if od.get("t_first"):
        from src.times import fmt as _fmt
        out.append("**解释的出现顺序**：最早的解释是 %s（%s），%s"
                   % (_fmt(od["t_first"]), od.get("kind_first") or "-",
                      ("随后 1 小时内跟进：%s" % "、".join(
                          "%s %d 条" % (k, v) for k, v in (od.get("after_1h") or {}).items()))
                      if od.get("after_1h") else "1 小时内没有跟进"))
        if od.get("first_sent"):
            out.append("")
            out.append("> %s —— %s" % (od.get("name_first") or "-", od["first_sent"]))
        out.append("")

    # ── 假设的可观察含义（若成立，还该看到什么）
    im = led.get("imply") or []
    if im:
        rows_im = []
        for it in im:
            rows_im.append("| %s | %s | %s |"
                           % (it["name"][:22], "有" if it["seen"] else "**没有**",
                              it.get("ev") or "-"))
        out.append("**若这条假设成立，语料里该还能看到**（找不到 = 这条假设缺乏支撑）：")
        out.append("")
        out.append("| 假设 | 可观察痕迹 | 找到的原文 |")
        out.append("|---|---|---|")
        out.extend(rows_im)
        out.append("")
    if led.get("unclassified"):
        out.append("另有 %d 条带因果词但归不进以上假设（多为泛泛而谈）。" % led["unclassified"])
    out.append("")
    out.append("> 口径：%s" % (led.get("note") or ""))
    return out
