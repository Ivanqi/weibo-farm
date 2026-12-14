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
from src import safe as _safe

import datetime as _dt

import re

# ── 连接词：一句话里出现这些，说明它在讲"因为/所以"
CONN = re.compile(
    r"因为|由于|导致|背后是|联系到|涉及|涉嫌|缘由|起因|为此|于是|所以"
    r"|主要是|主要与|归因于|源于|主因|因素"          # 2026-12-15：常被漏掉的口语解释词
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


def _rel_rows(rows, word: str) -> list:
    """只看「在说这件事」的帖（2026-12-15）。

    事故：会宁地震卡的「他们在说为什么」印了「因为这边土地上的人，也在用力地活着。」
    —— 一条被 `因为` 连到上一句的抒情帖，与震因无关。原实现只按连接词抽句，
    从不问「这句在不在说这件事」。这里用仓库已有的同一条判定（R4）：
    正文/标签提到词条，或 `about.own_about` 判为真的在说它。
    word 为空 → 不过滤（老调用与单测保持旧行为）。
    """
    if not word:
        return list(rows or [])
    from src.evidence.about import own_about
    out = []
    for r in (rows or []):
        t = str(r.get("text") or r.get("title") or "")
        tags = " ".join(str(x) for x in (r.get("tags") or []))
        if word in t or word in tags or own_about(word, t):
            out.append(r)
    return out


def ledger(rows, limit: int = 400, db=None, word: str = "") -> dict:
    """事件族级的因果假设账本。

    返回 `{hyp: [{key, name, support, against, ev_for[], ev_against[]}],
    official, unclassified, note}`；`unclassified` 是有连接词但没归到任何假设的条数。
    """
    _all_rows = list(rows or [])
    rows = _rel_rows(_all_rows, word)
    _dropped = 0
    if word and len(rows) != len(_all_rows):
        try:
            _dropped = max(0, len(scan(_all_rows, limit=limit)) - len(scan(rows, limit=limit)))
        except Exception:                      # noqa: BLE001 — 计数失败不该让账本消失
            _dropped = 0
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
    try:
        _fams = families(rows, limit=limit)
    except Exception as _e:                   # noqa: BLE001
        # 抽出失败不该让整段消失（2026-12-06：一次 time 比较 TypeError 让卡上整节不见）
        print("  [causal] 解释族抽取失败 %r" % (_e,))
        _fams = []
    if db is not None and word:                # 累积池：零额外请求
        try:
            _raw = raw_causes(rows, limit=limit)
            pool_add(db, word, _raw or _fams)  # 原始短语累加（n=1 也入）
            pool_votes(db, word, _fams)        # 评论票单独累加（n 不重复计）
            _pool = pool_get(db, word)
            _fams = merge_pool(_fams, _pool)
            # 时间类型必须一致：池里是 datetime，正文抽取来的可能是 epoch float，
            # 混着排 `<=` 会 TypeError（2026-12-06 实测 lines() 整段抛错，卡上表消失）。
            for _f in _fams:
                _f["first"] = _to_dt(_f.get("first"))
                _f["last"] = _to_dt(_f.get("last"))
        except Exception as _e:               # noqa: BLE001
            _safe.skip('causal.py:204', _e)
            print("  [causal] 池合并失败 %r" % (_e,))
    return {
        "families": _fams,
        "hyp": hyp,
        "presence": presence(rows, limit=limit),
        "mined": mined(rows, limit=limit),
        # A（2026-12-10）：本样本里**没有重复**的解释也要能列（每条只说一次是常态）。
        # 只取 3 条：它们的用途是让读者看到「理由长什么样」，不是统计。
        "mined1": mined(rows, limit=limit, top=3, min_n=1),
        "missing": missing(rows, limit=limit),
        "order": order(rows, limit=limit),
        "imply": implications(rows, limit=limit),
        "official": official(rows, limit=limit),
        "unclassified": sum(1 for i in items if not i["hyps"]),
        "unclassified_samples": [
            {"name": i.get("name") or "", "kind": i.get("kind") or "",
             "sent": (i.get("sent") or "")[:110]}
            for i in items if not i["hyps"]][:3],
        "priors": bool(_priors()),
        "n_conn": len(items),
        "n_conn_dropped": _dropped,
        "n_rel_rows": len(rows),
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
        # 政策原文库只覆盖国务院层面（scripts/policy_fetch.py 抓得到的只有它）。
        # 在这里写死一句，是为了让「没查到」永远不要被读成「没有」。
        "policy_note": "政策库仅含国务院层面，未命中不代表没有",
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
    stamped.sort(key=lambda x: _ts_key(x[0]))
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
R_CAUSE_TAIL = re.compile(
    r"(?:(?:因为|由于|原因是|缘由是|起因是|考虑到|鉴于|主要是|源于|归因于)"
    r"|主要与[^，。；:：]{0,20}?有关[：:，,]?)(.{4,40})")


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


def mined(rows, limit: int = 400, top: int = 5, min_n: int = 2) -> list[dict]:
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
                    if t and (not b["first"] or _ts_key(t) < _ts_key(b["first"])):
                        b["first"], b["first_name"], b["first_kind"] = t, r.get("name") or "", kind
                    if len(b["samples"]) < 2 and sent[:80] not in b["samples"]:
                        b["samples"].append(sent[:80])
                    break
            else:
                buckets.append({"key": cl, "n": 1, "first": t,
                                "first_name": r.get("name") or "", "first_kind": kind,
                                "samples": [sent[:80]]})
    out = [b for b in buckets if b["n"] >= max(1, min_n)]
    out.sort(key=lambda b: (-b["n"], b["key"]))
    return out[:top]


def _render_fams_guard(fams):
    """把解释族列表里的脏值（None / 字符串数字 / 非 dict / 碎片）清洗掉，保证渲染不炸。

    2026-12-09：用户看卡时指出「解释族」整列是 `三名年龄分别全文` 这种碎片 ——
    它们不是「原因」，是分句切坏后的残渣。原表还带「累计/其中评论」两列，
    读者反馈「不知道这些数字在说什么」。现在两件事一起改：
    ① 碎片在这里统一丢弃（`_fam_ok`）；
    ② 表格改成「谁 | 说了什么原因」两列，计数只留「出现」。
    """
    out = []
    for b in fams or []:
        if not isinstance(b, dict):
            continue
        b = dict(b)
        b["key"] = str(b.get("key") or "-")
        for k in ("n", "n_pool", "n_comment", "n_comment_pool"):
            try:
                b[k] = int(b.get(k) or 0)
            except Exception:
                b[k] = 0
        if not _fam_ok(b["key"]):
            continue
        out.append(b)
    return out


# 明显的分词残渣（不是一句话）：出现任何一个就说明这句被切坏了
_FAM_JUNK = ("全文", "…", "...", "分别", "如图", "如下", "详情", "阅读", "点击",
             "网页链接", "展开", "收起")
# 解释语里常见的关系词 —— 一个都没有的「原因」，多半只是名词堆
_FAM_REL = ("因为", "由于", "系", "是", "为", "导致", "造成", "引发", "源于",
            "出于", "怕", "想", "要", "怕被", "所以", "才", "让")


def _fam_ok(s: str) -> bool:
    """这条「解释」够不够格当一句话。

    判据（都是被真实碎片逼出来的）：
      - 6~40 字（短于 6 字是词不是句；长于 40 字是整段，读不了）；
      - 有中文、不含「全文/分别/如图」这类模板残渣；
      - 不能是纯数字/日期；
      - 至少有一个关系词（否则是名词堆，读者看不出因果方向）。
    """
    s = (s or "").strip()
    if len(s) < 6 or len(s) > 40:
        return False
    if not re.search(r"[\u4e00-\u9fa5]", s):
        return False
    if "#" in s:
        # 2026-12-11：实卡出现 `岚图梦想家#`（话题标签被截断的尾巴）当成解释族，
        # 还标「出现 13 次」——标签不是一句解释。带 `#` 的一律不是句子。
        return False
    if any(j in s for j in _FAM_JUNK):
        return False
    if re.fullmatch(r"[\d\s\.\-年月日%]+", s):
        return False
    return any(r in s for r in _FAM_REL)


def _fmt_t(v) -> str:
    """把任意时间（datetime / epoch / str）安全打印成字符串。

    之前 `lines()` 里直接调 `times.fmt(v)`，遇到池里混进来的 epoch float 或
    None 就抛 TypeError，整段因果账本被上层吞掉（2026-12-06）。
    """
    if not v:
        return "-"
    try:
        from src.times import fmt as _f, pub_ts as _p
        return _f(_p({"when_ts": _to_dt(v)}) if not isinstance(v, str) else _to_dt(v))
    except Exception:
        try:
            return str(v)[:19]
        except Exception:
            return "-"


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
        _drop = int(led.get("n_conn_dropped") or 0)
        if not pre.get("n_expl"):
            _out += ["",
                     "样本里没有找到与本条相关、带因果连接词的句子 —— 这只说明这批样本里"
                     "没人用「因为/由于」这类词把原因说出来，不等于没人解释。"
                     + (("另有 %d 条带连接词的句子说的不是这件事，已剔除。" % _drop)
                        if _drop else "")]
        elif _drop:
            _out += ["",
                     "（另有 %d 条带连接词的句子说的不是这件事，已剔除不计。）" % _drop]
        _out.append("")
        _md = led.get("mined") or []
        # A（2026-12-10）：原来这里是 `if _md and not families` —— 而 `families`
        # 里只有跨卡池的旧说法，于是「本样本里真出现过的解释」被池子挡住了，
        # 卡上只剩一堆 12-08 的碎片。mined 才是本样本的东西，无条件印。
        if _md:
            _out.append("**语料里长出来的解释**（本样本里出现 ≥2 次的才列）：")
            _out.append("")
            _out.append("| 解释 | 出现 | 最早 | 谁先说 |")
            _out.append("|---|---|---|---|")
            for b in _md:
                _out.append("| %s | %d | %s | %s |"
                            % (b["key"][:24], b["n"],
                               _fmt_t(b.get("first")),
                               "%s（%s）" % (b.get("first_name") or "-", b.get("first_kind") or "-")))
            _out.append("")
            for b in _md[:2]:
                if b.get("samples"):
                    _out.append("> %s" % b["samples"][0])
                    _out.append("")
        elif pre.get("n_expl"):
            # 样本里有因果句，但没有任何一条说法重复出现 —— 这是常态（每条只说一次）。
            # 空着会让读者以为「没人给原因」，把 3 条原始理由印出来（A，2026-12-10）。
            _one = led.get("mined1") or []
            if _one:
                _out.append("**这批人各自给的原因**（没有一条重复出现 ≥2 次）：")
                _out.append("")
                _out.append("| 谁 | 说了什么 |")
                _out.append("|---|---|")
                for b in _one[:3]:
                    _out.append("| %s（%s） | %s |"
                                % (b.get("first_name") or "未署名",
                                   b.get("first_kind") or "未知",
                                   (b.get("samples") or [b["key"]])[0][:60]))
                _out.append("")
        _HEAD = _out
    # 解释族（数据驱动）优先于「预设假设族」：后者只在用户显式放了
    # `data/causal_priors.json` 时才印（2026-12-06 从硬编码降级为先验）。
    _fams = led.get("families") or []
    if _fams:
        _raw_n = len(_fams)
        try:
            _all = _render_fams_guard(_fams)
        except Exception:
            _all = []
        # A（2026-12-10）：`families` 里 **只有** 跨卡累积池的旧说法（`n=0, from_pool=True`），
        # 本样本里重复出现的解释在 `mined` 里。原实现「有 families 就不印 mined」，
        # 于是谷爱凌卡上 5 行全是 12-08/12-09 的残留碎片、还印「出现 0（历史）」，
        # 而真正想回答的「这批人说因为什么」一句都没有。
        # 现在：本样本（mined）优先成表；池子只留一行计数。
        _fams = [b for b in _all if not b.get("from_pool") and int(b.get("n") or 0) >= 1]
        _hist = [b for b in _all if b.get("from_pool") or int(b.get("n") or 0) < 1]
        if _fams:
            _HEAD += ["**解释族**（本样本里说「因为/由于…」的句子，≥1 次才列）：", "",
                      "| 谁 | 说了什么原因 | 出现 | 最早 |",
                      "|---|---|---|---|"]
            for b in _fams[:6]:
                _who = "%s（%s）" % (b.get("first_name") or "未署名",
                                    b.get("first_kind") or "未知")
                _HEAD.append("| %s | %s | %d | %s |" % (
                    _who, b["key"][:40], int(b.get("n") or 0),
                    ("≈" if b.get("first_approx") else "") + _fmt_t(b.get("first"))))
        if _hist:
            # 历史池只报数量与最早一条：它不是「这批人在说」，读者不该读成证据。
            _h0 = min((b.get("first_pool") or b.get("first") for b in _hist
                       if (b.get("first_pool") or b.get("first"))), default=None)
            _HEAD += ["", "> 另有 **%d 条历史说法**（跨天累积池，本样本里 0 次，最早 %s），"
                          "不参与本次判定；它们说明这类解释**过去有人说过**，不代表现在有人这么说。"
                      % (len(_hist), _fmt_t(_h0))]
        if not _all:
            # 全被判成碎片时要说出来：空表会让读者以为「没人给原因」（R2）
            _HEAD += ["", "> 解释族：抽到 %d 条说法，但没有一条是完整句子"
                          "（`三名年龄分别全文` 这类碎片直接丢弃），所以这张表为空 —— "
                          "**不是「没有人解释」**。" % _raw_n]
        _st = _fams[0] if _fams else (_all[0] if _all else {})
        if (led.get("presence") or {}).get("n_comments", 1) == 0:
            _HEAD += ["", "> 评论通道：这批帖的评论没采到（0 条）——"
                          "「评论区在支持还是反驳」这一列暂时是空的，不是「没人表态」。"]
        _HEAD.append("")

    # 结构性事实（官方/媒体有没有给原因）**永远印**：它是可当场核实的事实，
    # 与「用不用预设假设族」无关。原先它藏在预设族块里，闸门一关整段消失（2026-12-06）。
    _off = led.get("official") or {}
    if _off.get("n"):
        _tag = ("**未给出原因**" if _off.get("no_reason") == _off["n"]
                else ("**给出了原因**" if _off.get("no_reason") == 0 else "部分给出原因"))
        _HEAD += ["**结构性事实**：官方/媒体口径 %d 条，其中 %d 条%s。"
                  % (_off["n"], _off["no_reason"], _tag)]
        _s0 = (_off.get("samples") or [{}])[0]
        if _s0.get("sent"):
            _HEAD += ["", "> %s —— %s" % (_s0.get("name") or "-", _s0["sent"])]
        _HEAD.append("")

    if not led.get("priors"):
        return _HEAD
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

# ── 2026-12-06：解释族（把「预设假设族」换成数据驱动） ───────────────────────
# 为什么改：原来的 HYPS 是给「人事任免 / 文物流失」写死的五条，产品故障、食品安全
# 这类事件一条都归不上，卡上就只剩「一条也没落进已知假设族」。改成从**正文 + 评论**
# 里抽解释、聚成族，预设族降级为可选先验（`data/causal_priors.json`，默认不存在）。
PRIORS = ROOT / "data" / "causal_priors.json" if "ROOT" in dir() else None

SUPPORT = re.compile(r"我也是|一样的|确实|对的|就是这个|说得对|同意|同款|我遇到")
ATTACK = re.compile(r"不是|没有|别瞎|洗地|胡说|假的|造谣|不认同|不至于|谁信")
ASK = re.compile(r"为什么|怎么会|难道|是不是|真的假的|怎么处理")
# 评论比正文短得多，`CONN`（因为/由于/原因是…）在评论里几乎不出现：
# 实测 114 条评论命中 0（2026-12-06）。评论里的归因是口语式的，放宽一档。
COMMENT_CONN = re.compile(r"因为|就是|说白了|还不是|怪|都赖|所以|估计是|应该是|应该是说|我这也是|同款")


def _priors() -> list:
    """可选先验族（默认空）。格式：[{"key","desc","pat","imply"}]。"""
    try:
        import json
        import pathlib as _pl
        f = _pl.Path(__file__).resolve().parents[1] / "data" / "causal_priors.json"
        if not f.exists():
            return []
        return json.loads(f.read_text(encoding="utf-8")).get("hyps") or []
    except Exception:
        return []


_CUT = re.compile("[，,。！!？?；;、\\n]")


def _cause_tail(rest: str) -> str:
    """取「因为…」后面那一小段：到标点或语气词为止、去掉引导词、上限 16 字。

    两轮实测（2026-12-06）：①切 30 字 → 得到半句话（含逗号、含后半句观点）；
    ②按逗号切但不管语气词 → 仍是「远程失联被推上热搜心里挺有感触的」这种。
    所以再加一道：遇到叙述转折词就截断，并削掉尾部的「的/了/啊/吧」。
    """
    seg = _CUT.split(rest, 1)[0].strip()
    seg = re.sub(r"^[^，。；:：]{0,20}?有关[：:，,]?", "", seg)   # 「主要与三个因素有关：」→ 取后面
    seg = re.sub(r"^(是|说|说白|说白了|讲|就是|因为|由于|这|那|他|她|它|我|你)+", "", seg)
    m = _TURN.search(seg)
    if m and m.start() >= 4:
        seg = seg[:m.start()]
    seg = seg.strip("，,。！!？? 的了吧啊呢哈…")
    return seg[:16].strip()


# 叙述转折词：出现就意味着「原因」那句已经讲完了，后面是感受/评论
_TURN = re.compile(r"心里|感觉|真的|挺|所以|但是|不过|结果|后来|现在|而且|然后|其实|估计")


def from_comments(rows, limit: int = 400) -> dict:
    """从评论里抽解释 + 表态。

    `rows` 是卡自己的帖（用 mid 关联 `monitor.comments`）。评论常出现正文没有的原因
    （「就是因为断网」「我这也是同一台」），也可能带支持/反驳表态。
    """
    import collections
    mids = [str(r.get("mid")) for r in (rows or [])[:limit] if r.get("mid")]
    if not mids:
        return {"n": 0, "cands": [], "by_stance": {}}
    try:
        from src.mongo_store import default_db, default_uri, MongoStore
        db = MongoStore(default_uri(), default_db())
        col = db.client["monitor"]["comments"]
        cand = []
        for m in mids:
            cand.append(m)
            if str(m).isdigit():
                cand.append(int(m))
        docs = list(col.find({"mid": {"$in": cand}},
                             {"text": 1, "mid": 1, "at": 1, "uid": 1,
                              "likes": 1}).limit(4000))
    except Exception as e:
        return {"n": 0, "cands": [], "by_stance": {}, "err": str(e)[:80]}
    cands, stance = [], collections.Counter()
    for d in docs:
        t = " ".join((d.get("text") or "").split())
        if len(t) < 6:
            continue
        if SUPPORT.search(t):
            stance["support"] += 1
        if ATTACK.search(t):
            stance["attack"] += 1
        if ASK.search(t):
            stance["ask"] += 1
        for m in COMMENT_CONN.finditer(t):
            tail = _cause_tail(t[m.end():])
            if len(tail) < 4:
                continue
            cands.append({"key": _norm_clause(tail), "text": t[:80],
                          "at": d.get("at"), "src": "comment"})
            break
    return {"n": len(docs), "cands": cands, "by_stance": dict(stance),
            "docs": [" ".join((d.get("text") or "").split())[:120] for d in docs][:400]}


# ── 2026-12-06：解释族跨卡累积池 ────────────────────────────────────────────
# 为什么不靠加大 pages：一张卡抓 2~3 页要 2~3 倍请求，而且同一词条第二次出卡
# 往往只剩几条新帖（游标门），样本还是不够。池是零请求的：这次算出来的族直接
# 累加，下次出卡就能看到「累计出现」。

POOL_COLL = "causal_fams"


def _pool_coll(db):
    """拿 pymongo 集合；db 既可能是 MongoStore 也可能是 Database。"""
    from src.mongo_store import MongoStore
    if isinstance(db, MongoStore):
        # MongoStore.client 是 MongoClient，`client[名字]` 拿到的是**库**不是集合
        # —— 第一版就栽在这：写到库上，update_one 抛错后被 except 吞掉，池里 0 行。
        d = getattr(db, "db", None)
        if d is not None:
            return d[POOL_COLL]
        from src.mongo_store import default_db as _dd
        return db.client[_dd()][POOL_COLL]
    if hasattr(db, "client") and not hasattr(db, "find"):   # 包装器
        return db.client[POOL_COLL]
    return db[POOL_COLL] if db is not None else None


def pool_add(db, word: str, fams: list, day: str = "") -> int:
    """把这次算出的族累加进池。返回写入条数（异常吞掉，不影响出卡）。"""
    coll = _pool_coll(db)
    if coll is None or not word or not fams:
        return 0
    n = 0
    for f in fams:
        key = str(f.get("key") or "")
        if not key:
            continue
        _id = "%s|%s" % (word, key)
        try:
            first = _to_dt(f.get("first") or f.get("at"))
            approx = False
            if not first:
                # 帖子上读不出发布时间时，退成「我们首见它的时刻」并标 approx，
                # 免得池里连时间都没有（读者至少知道是这几天看到的）。
                import time as _t
                first = _dt.datetime.now(_dt.timezone.utc)
                approx = True
            last = _to_dt(f.get("at")) or first
            _inc = {"n": int(f.get("n") or 1)}
            _cm = int(f.get("n_comment") or 0)
            if _cm:
                _inc["c"] = _cm          # 评论票（支持/反驳/追问合计）
            coll.update_one(
                {"_id": _id},
                {"$inc": _inc,
                 "$min": {"first": first} if first else {},
                 "$max": {"last": last} if last else {},
                 "$set": {"word": word, "fam": key, "example": (f.get("ex") or "")[:80],
                          "day": day, "approx": approx}},
                upsert=True)
            n += 1
        except Exception as e:                # noqa: BLE001
            _safe.skip('causal.py:728', e)
            print("  [causal] 池写入失败 %r" % (e,))
    return n


def pool_votes(db, word: str, fams: list) -> int:
    """只把评论票累加进池（n 由 pool_add 负责，别重复加）。"""
    coll = _pool_coll(db)
    if coll is None or not word or not fams:
        return 0
    n = 0
    for f in fams:
        c = int(f.get("n_comment") or 0)
        key = str(f.get("key") or "")
        if not c or not key:
            continue
        try:
            coll.update_one({"_id": "%s|%s" % (word, key)}, {"$inc": {"c": c}}, upsert=True)
            n += 1
        except Exception as e:                # noqa: BLE001
            _safe.skip('causal.py:747', e)
            print("  [causal] 评论票写入失败 %r" % (e,))
    return n


def pool_get(db, word: str, top: int = 40) -> dict:
    """读回该词条的历史族：{归一化键: {n, first, last, example}}。"""
    coll = _pool_coll(db)
    if coll is None or not word:
        return {}
    out = {}
    try:
        for d in coll.find({"word": word}).sort("n", -1).limit(top):
            out[str(d.get("fam") or "")] = {
                "n": int(d.get("n") or 0), "first": d.get("first"),
                "last": d.get("last"), "example": d.get("example") or "",
                "c": int(d.get("c") or 0), "approx": bool(d.get("approx"))}
    except Exception as e:                    # noqa: BLE001
        _safe.skip('causal.py:764', e)
        print("  [causal] 池读取失败 %r" % (e,))
    return out


def merge_pool(fams: list, pool: dict) -> list:
    """纯函数：把池里的历史计数并进本次的族（同族 = 键相似）。

    - 本次族补 `n_pool` / `first_pool`
    - 只在池里、这次没出现的族，作为 `n=0` 的补充行（带 from_pool=True），
      这样读者能看到「上次有人说过的解释，这次没人再提」。
    """
    if not pool:
        return fams
    used = set()
    for f in fams:
        tot = 0
        for k, v in pool.items():
            if k and _similar(f.get("key") or "", k):
                tot += int(v.get("n") or 0)
                used.add(k)
                if v.get("first") and (not f.get("first_pool") or _to_dt(v["first"]) < _to_dt(f["first_pool"])):
                    f["first_pool"] = v["first"]
                if v.get("c"):
                    f["n_comment_pool"] = int(f.get("n_comment_pool") or 0) + int(v["c"])
                if v.get("approx"):
                    f["first_approx"] = True
        if tot:
            f["n_pool"] = tot
    for k, v in pool.items():
        if k in used:
            continue
        fams.append({"key": k, "n": 0, "n_comment": int(v.get("c") or 0),
                     "n_pool": int(v.get("n") or 0),
                     "first": v.get("first"), "last": v.get("last"),
                     "first_name": None, "first_kind": "历史", "ex": v.get("example") or "",
                     "first_approx": bool(v.get("approx")), "from_pool": True})
    for f in fams:
        f["first"] = _to_dt(f.get("first"))
        f["last"] = _to_dt(f.get("last"))
        f["first_pool"] = _to_dt(f.get("first_pool"))
    fams.sort(key=lambda x: -(int(x.get("n") or 0) + int(x.get("n_pool") or 0)))
    return fams


def _ts_key(v) -> float:
    """排序用的时间键：datetime/epoch/字符串都变 float，避免 datetime 与 int 比较。"""
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, _dt.datetime):
        return v.timestamp()
    return 0.0


def _to_dt(v):
    """把各种时间表示统一成 datetime（R7/R31）：epoch 数字 → UTC datetime。

    池里混存 epoch 与 datetime 会让 `$min` 比较与排序出错（2026-12-06 实测：
    王奇志的 9 行里，`first` 既有 `1796466800.0` 也有 `2026-12-06 01:07:31`）。
    """
    if v is None or isinstance(v, _dt.datetime):
        return v
    if isinstance(v, (int, float)) and v > 0:
        return _dt.datetime.fromtimestamp(float(v), _dt.timezone.utc)
    if isinstance(v, str):
        try:
            from src.times import pub_ts as _p
            return _p({"when": v}) or v
        except Exception:
            return v
    return v


def raw_causes(rows, limit: int = 400, with_comments: bool = True) -> list[dict]:
    """**每一次**出现的因果短语（不聚类、不设出现次数门槛）。

    入池用它而不是用 `families()` 的结果：族要出现 ≥2 次才成，而单卡往往只有 1 条，
    那样池里永远是空的（2012-12-06 小米那张卡实测）。
    """
    from src.times import pub_ts as _pt
    out: list[dict] = []
    for r in (rows or [])[:limit]:
        t = " ".join(str(r.get("text") or "").split())
        if len(t) < 6:
            continue
        m = CONN.search(t)
        if not m:
            continue
        tail = _cause_tail(t[m.end():])
        if len(tail) < 4:
            continue
        _at = _pt(r)
        if _at is None:
            # pub_ts 读不出发布时刻时退到「行上任何可用的时间」，别让整行丢时间
            for _k in ("when_ts", "ts", "at", "fetched_at"):
                _v = r.get(_k)
                if isinstance(_v, (int, float)) and _v > 0:
                    _at = float(_v)
                    break
        out.append({"key": _norm_clause(tail), "at": _to_dt(_at), "name": r.get("name"),
                    "kind": _kind_of(r.get("name") or "", t), "src": "text"})
    if with_comments:
        cm = from_comments(rows, limit=limit)
        for c in cm.get("cands") or []:
            out.append({"key": c["key"], "at": c.get("at"), "name": "-",
                        "kind": "评论", "src": "comment"})
    return out


def families(rows, limit: int = 400, with_comments: bool = True) -> list[dict]:
    """正文 + 评论里的解释 → 聚成「解释族」，带表态计数。"""
    from src.times import pub_ts as _pt
    pools: list[dict] = []
    # 注意：`scan()` 的返回体里没有 cause 字段（它只给命中假设的那些），
    # 所以这里直接扫正文——第一版复用 scan 得到 0 族（2026-12-06 实测）。
    for r in (rows or [])[:limit]:
        t = " ".join(str(r.get("text") or "").split())
        if len(t) < 6:
            continue
        m = CONN.search(t)
        if not m:
            continue
        tail = _cause_tail(t[m.end():])
        if len(tail) < 4:
            continue
        pools.append({"key": _norm_clause(tail), "at": _pt(r),
                      "name": r.get("name"), "kind": _kind_of(r.get("name") or "", t),
                      "src": "text"})
    cm = from_comments(rows, limit=limit) if with_comments else {"cands": [], "by_stance": {}}
    for c in cm.get("cands") or []:
        pools.append({"key": c["key"], "at": c.get("at"), "name": "-",
                      "kind": "评论", "src": "comment"})
    fams: list[dict] = []
    for c in pools:
        if len(c["key"]) < 4:
            continue
        hit = None
        for f in fams:
            if _similar(f["key"], c["key"]):
                hit = f
                break
        if hit:
            hit["n"] += 1
            if c["src"] == "comment":
                hit["n_comment"] += 1
            if c.get("at") and (not hit.get("first") or c["at"] < hit["first"]):
                hit["first"], hit["first_name"], hit["first_kind"] = c["at"], c["name"], c["kind"]
            continue
        fams.append({"key": c["key"], "n": 1,
                     "n_comment": 1 if c["src"] == "comment" else 0,
                     "first": c.get("at"), "first_name": c.get("name"),
                     "first_kind": c.get("kind"), "samples": [c["key"]]})
    fams = [f for f in fams if f["n"] >= 2]
    fams.sort(key=lambda f: (-f["n"], f["key"]))
    # 评论做「对已有解释族的表态」，而不是从评论里抽新解释：
    # 实测 114 条评论没有一条含「因为/由于」这类 cue（评论是口语短句：
    # 「老人当官没动力」「有失察纠正之责」），cue 抽取在评论上恒 0（2026-12-06）。
    st = cm.get("by_stance") or {}
    for f in fams:
        f.update({"support": st.get("support", 0), "attack": st.get("attack", 0),
                  "ask": st.get("ask", 0), "n_comments": cm.get("n", 0)})
    if fams and cm.get("docs"):
        for d in cm["docs"]:
            t = d
            best = None
            for f in fams:
                if _similar(f["key"], t, min_shared=4):
                    best = f
                    break
            if not best:
                continue
            if ATTACK.search(t):
                best["attack"] += 1
            elif SUPPORT.search(t):
                best["support"] += 1
            elif ASK.search(t):
                best["ask"] += 1
    return fams[:6]
