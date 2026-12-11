"""把「评论 / 转发自带文字」压成三条可引用的样本（2026-12-07）。

为什么不是立场矩阵：对象识别不存在（评论里是「这判决」「他们」），规则打极性
在反讽上必翻，n=20 撑不住百分比，而且矩阵对 buzz/claim/spam 三张卡的决策都
不是最优形态（buzz 蹭事、claim 要反驳、spam 看话术）。见当天红队记录。

这里只做四件事：去重、挑代表、给四档轻标签、附原文与链接。
不宣称比例（只说「同类 N 条」），不猜对象，不输出百分比。
"""
from __future__ import annotations


def _coll(db, name):
    """MongoStore 不可下标（`db[c]` 会 TypeError），一律用 as_db 取集合。"""
    from src.mongo_store import as_db

    return as_db(db)[name]


import os

NL = chr(10)   # 与其它 evidence 模块一致：显式换行，避免被编辑工具吃掉

import re

RE_NOISE = re.compile(r"^(转发微博|转发|Repost|//@\S+[:：]?)$")
RE_AT = re.compile(r"@[\w\-\u4e00-\u9fa5]{1,20}")
RE_URL = re.compile(r"https?://\S+")
RE_IMG = re.compile(r"""<img[^>]*?alt=["']([^"']*)["'][^>]*>""", re.I)
RE_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")

POS = ("支持", "同意", "说得对", "没毛病", "合理", "有道理", "赞同", "确实该", "应该的")
NEG = ("反对", "离谱", "恶心", "荒唐", "凭什么", "不该", "错了", "不服", "活该", "看不懂")
MIN_CHARS = 6


def clean(text: str) -> str:
    """剥 @、URL、表情与多余空白 —— 去重必须在**内容**上做，不是原文。"""
    from src.mongo_store import plain_text as _pt
    s = _pt(str(text or ""))
    s = RE_AT.sub("", s)
    s = RE_URL.sub("", s)
    s = RE_EMOJI.sub("", s)
    return re.sub(r"\s+", "", s)


def usable(text: str) -> bool:
    s = clean(text)
    return len(s) >= MIN_CHARS and not RE_NOISE.match(s)


def shingles(text: str, n: int = 2) -> frozenset[str]:
    s = clean(text)
    return frozenset(s[i:i + n] for i in range(max(0, len(s) - n + 1)))


def similar(a: str, b: str, thr: float = 0.70) -> bool:
    sa, sb = shingles(a), shingles(b)
    if not sa or not sb:
        return False
    # 用**重叠系数**（交/较短）而不是 Jaccard：中文同义句常是在原句上加几个字，
    # Jaccard 会被长句的分母拖到 0.4 以下（「这判决太离谱了吧」vs「这判决真的太离谱了吧」= 0.40）。
    return len(sa & sb) / min(len(sa), len(sb)) >= 0.70


def label(text: str) -> str:
    """四档轻标签：赞成 / 反对 / 纯情绪 / 其他。故意粗 —— 细了就是在猜对象。"""
    s = clean(text)
    if any(w in s for w in NEG):
        return "反对"
    if any(w in s for w in POS):
        return "赞成"
    if len(s) <= 16 or RE_EMOJI.search(str(text or "")):
        return "纯情绪"
    return "其他"


def clusters(rows: list[dict], thr: float = 0.70) -> list[list[dict]]:
    """按内容把相似行归簇（第一条为代表）。"""
    out: list[list[dict]] = []
    for r in rows:
        if not usable(r.get("text")):
            continue
        for c in out:
            if similar(c[0]["text"], r["text"], thr):
                c.append(r)
                break
        else:
            out.append([r])
    return out


def _likes(r: dict) -> int:
    try:
        return int(r.get("likes") or 0)
    except (TypeError, ValueError):
        return 0


def pick(rows: list[dict], n: int = 3) -> list[dict]:
    """挑 n 条代表：按「簇大小 × log(赞)」排，同标签最多两条（避免三条都在骂）。"""
    cs = clusters(rows)
    if not cs:
        return []
    # 排序规则（2026-12-07 改）：**赞优先，簇大小只做平票**。
    # 旧版按「簇大小 × log(赞)」→ 刷屏模板句永远第一（实测「抓进去」24 条模板句排第一），
    # 与我们要找的「谁在刷同一句」正好相反：同一份数据，一个模块在抓刷屏，
    # 另一个模块把刷屏推成「代表声音」。
    def _score(c: list[dict]) -> float:
        top = max(_likes(x) for x in c)
        lb = label(max(c, key=_likes).get("text"))
        return top * 2.0 + min(len(c), 5) + (2.0 if lb != "其他" else 0.0)

    scored = sorted(cs, key=lambda c: -_score(c))
    out, seen_label = [], {}
    for c in scored:
        rep = max(c, key=_likes) if any(_likes(x) for x in c) else c[0]
        lb = label(rep.get("text"))
        if seen_label.get(lb, 0) >= 2:
            continue
        seen_label[lb] = seen_label.get(lb, 0) + 1
        out.append({"text": clean(rep.get("text")), "label": lb, "likes": _likes(rep),
                    "same": len(c), "mid": rep.get("mid") or rep.get("cid") or ""})
        if len(out) >= n:
            break
    return out


def section(rows: list[dict], src: str = "评论") -> str:
    """渲染成卡里的一段。样本不足 3 条时也照实说。"""
    rows = [r for r in rows or [] if usable(r.get("text"))]
    if not rows:
        return ""
    picks = pick(rows, 3)
    n_cl = len(clusters(rows))
    out = ["## 反应样本（%s %d 条，去重后 %d 种说法）" % (src, len(rows), n_cl), ""]
    for p in picks:
        tail = "同类 %d 条" % p["same"] if p["same"] > 1 else "独此一条"
        out.append("- 「%s」 · 赞 %d · %s → %s"
                   % (p["text"][:80], p["likes"], tail, p["label"]))
    if len(picks) < 3:
        out.append("- （可引用的独立说法只有 %d 条 —— 不代表没有更多人在说，"
                   "只代表去重后没有更多**不同**的说法）" % len(picks))
    return "\n".join(out)


def _mood_ver() -> str:
    """口径版本 = 词表哈希（规则版）。模型版另有 `model-v1` 标记，见 `mood()`。

    2026-12-08：原来所有卡都印 `rule-xxxxxx`，即使模型跑出的结果 —— 版本号只哈希词表、
    不区分引擎，等于口径标签说谎。现在由 `mood()` 按实际用到的引擎拼：
    `model-v1|rule:<sha>`（混合时两个都写）。
    """
    import hashlib
    from src import intent as _IT
    raw = "|".join(_IT.POS_W + _IT.NEG_W + _IT.POS_EMO + _IT.NEG_EMO)
    return "rule:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:6]


MOOD_VER = _mood_ver()   # 词表变 → 版本自动变，历史卡才可比


def own_rows(rows, min_chars: int = 8, limit: int = 400):
    """只留**作者自己写的话**（剥 `//@` 链与引述），给情绪段当样本。

    用户 2026-12-07 的原话是「转发信息（有内容的，不是『转发微博』这种）」——
    但此前样本只取发帖正文与评论，转发语从头到尾没进过任何一段。
    实测 8 字以下的多是「转发微博」「6」「支持」这类空壳，给不出立场。
    """
    out = []
    for d in list(rows or [])[:limit]:
        t = str(d.get("text") or "")
        if not t:
            continue
        own = t
        if t.startswith("//@"):
            from src.abstract import own_text as _ot
            try:
                own = _ot(t) or ""
            except Exception:  # noqa: BLE001
                own = ""
        own = " ".join(own.split())
        if len(own) < min_chars:
            continue
        out.append({"text": own, "mid": d.get("mid") or "", "cid": d.get("cid") or ""})
    return out


def mood(rows, limit: int = 400) -> dict:
    """一批帖子/评论的**情绪结构**（不是给每条打分后罗列，而是分布 + 强度 + 最激烈一条）。"""
    from src import intent as IT
    pos = neg = neu = 0
    inten = []
    top = None
    engines = set()
    for d in list(rows)[:limit]:
        t = str(d.get("text") or "")
        if not t:
            continue
        v = IT.polarity(t)
        engines.add(v.get("src") or ("model" if v.get("ev") == ["model"] else "rule"))
        if v["label"] == "pos":
            pos += 1
        elif v["label"] == "neg":
            neg += 1
        else:
            neu += 1
        inten.append(v["score"])
        if v["label"] == "neg" and (top is None or v["score"] > top[0]):
            top = (v["score"], t[:80], d.get("mid") or d.get("cid") or "", v["ev"])
    n = pos + neg + neu
    if n == 0:
        return {"n": 0}
    inten.sort()
    # 置信区间（2026-12-08）：卡上原来只给裸百分比。「66% 负面」在 n=88 时是
    # 55~76%，在 n=43 时是 51~79% —— 不给区间等于给出了兑现不了的精度。
    from src import statsx as SX
    k = pos + neg
    neg_lo = neg_hi = pos_lo = pos_hi = None
    if k > 0:
        try:
            _wn = SX.wilson(neg, k, 1.96)
            _wp = SX.wilson(pos, k, 1.96)
            neg_lo, neg_hi = _wn["lo"], _wn["hi"]
            pos_lo, pos_hi = _wp["lo"], _wp["hi"]
        except Exception:  # noqa: BLE001
            pass
    ver = ("model-v1+" if "model" in engines else "") + MOOD_VER
    return {"n": n, "pos": pos, "neg": neg, "neu": neu, "ver": ver,
            "engines": sorted(engines),
            "recognized": round((pos + neg) / float(n), 3),
            # 分母只算「有观点」的条数（2026-12-07）：neu 里混着大量「没认出来」，
            # 除以全部会把「我们没识别」稀释进「反对比例」，排序会失真。
            "pos_share": round(pos / float(max(1, pos + neg)), 3),
            "neg_share": round(neg / float(max(1, pos + neg)), 3),
            "neg_ci": [round(neg_lo, 3), round(neg_hi, 3)] if neg_lo is not None else None,
            "pos_ci": [round(pos_lo, 3), round(pos_hi, 3)] if pos_lo is not None else None,
            "neu_share": round(neu / n, 3),
            "intensity_med": round(inten[len(inten) // 2], 2),
            "oppose_index": round(min(pos, neg) / float(max(1, pos + neg)), 3),
            "top_neg": top}


MIN_MOOD_N = 50        # 2026-12-08：20 → 50。n=20 时 66% 的置信区间是 ±20 点，等于没结论
MOOD_ENABLED = os.environ.get("MOOD_ENABLED", "1") == "1"   # 2026-12-07 起默认开：模型版人工一致率 80%（规则版 42% 已降级为兜底）
MIN_RECOGNIZED = 0.20   # 低于这个识别率，本节不给比例，只说明原因（不再静默消失）
# 2026-12-09：0.30 → 0.20。实测「作者表态率」的典型值就是 20~35%
# （新闻通稿/空壳转发的占比很高），0.30 等于把正常样本也挡在门外 ——
# 卫生巾那张卡是 29%，只差 1 个点就整段不印。0.20 之下确实给不出比例，
# 但仍要把「多少条、多少条有表态」印出来（空结果≠失败）。

MOOD_HIST = "mood_hist"     # 存在 monitor 库：每张卡一条，够 3 条才能给基线
BASE_MIN = 3                # 少于 3 个历史点不给基线（两点连不成「常态」）
BASE_DAYS = 14


def remember(db, topic: str, m: dict, day: str = "") -> bool:
    """把这次算出的读数存一条，供以后算「本议题常态」。

    为什么要基线（2026-12-08）：「负面 66%」单独看无法判断——同一议题在平静期
    也可能 60%。读数只有跟**自己的过去**比才有意义（金融情绪指数 AAII 是同一做法）。
    """
    if db is None or not topic or not m or not m.get("n"):
        return False
    try:
        import datetime as dt
        _coll(db, MOOD_HIST).update_one(
            {"topic": topic, "day": day or ""},
            {"$set": {"topic": topic, "day": day or "", "at": dt.datetime.utcnow(),
                      "n": int(m.get("n") or 0), "k": int((m.get("pos") or 0) + (m.get("neg") or 0)),
                      "neg_share": float(m.get("neg_share") or 0),
                      "recognized": float(m.get("recognized") or 0),
                      "ver": str(m.get("ver") or "")}},
            upsert=True)
        return True
    except Exception:  # noqa: BLE001  观测设施失败不该挡出卡；由 safe 计数
        from src import safe as _safe
        _safe.skip('reactions.py:remember', Exception("mood_hist 写入失败"))
        return False


def baseline(db, topic: str, days: int = BASE_DAYS, min_n: int = BASE_MIN):
    """本议题近 N 天的负面占比（中位数）。够不到 min_n 个点就返回 None。

    返回 `{"neg_med", "n_points", "lo", "hi"}`；`lo/hi` 是四分位的范围，
    用来回答「66% 到底是常态还是异常」。
    """
    if db is None or not topic:
        return None
    try:
        import datetime as dt
        cut = dt.datetime.utcnow() - dt.timedelta(days=days)
        rows = list(_coll(db, MOOD_HIST).find({"topic": topic, "at": {"$gte": cut}},
                                       {"neg_share": 1, "n": 1}).limit(120))
    except Exception:  # noqa: BLE001
        return None
    vals = sorted(float(r.get("neg_share") or 0) for r in rows if int(r.get("n") or 0) >= MIN_MOOD_N)
    if len(vals) < min_n:
        return None
    mid = vals[len(vals) // 2]
    return {"neg_med": round(mid, 3), "n_points": len(vals),
            "lo": round(vals[max(0, len(vals) // 4)], 3),
            "hi": round(vals[min(len(vals) - 1, (3 * len(vals)) // 4)], 3)}


def mood_block(m: dict, label: str = "这些帖子", level: int = 2) -> str:
    """把 mood() 渲染成卡上一段（没有数据就返回空串，让上层不印）。

    `level` 决定标题层级：默认 2（独立一段）。buzz 卡把这一节**并进「因果账本」**
    （2026-12-11 用户要求：两者同源——解释族是「他们在说为什么」，情绪结构是
    「他们站哪边」，都来自评论/转发文字），并进去时用 3，成为结论下的一个小节。
    """
    H = "#" * max(2, int(level or 2))
    if not MOOD_ENABLED or not m or not m.get("n"):
        return ""
    # 识别率太低就不印（2026-12-07）：6% 识别率的段落只会让人怀疑整张卡，
    # 且它答不了「大家怎么想」——那不是信息，是噪声。
    if m.get("n", 0) < MIN_MOOD_N:
        # 注意括号：`"a" + "b" % t` 只对最后一个字符串做格式化，会抛 TypeError。
        # 2026-12-11：提示原来写 `bash mongo.sh fill` —— 那条命令只补账号画像、不抓评论，
        # 照着做也补不到样本。改成真能补到样本的那条（buzz 出卡时的 --comment-mids）。
        return (H + " 情绪结构（样本不足）" + NL + NL
                + ("> 只有 %d 条可判文本（门槛 %d 条），本节不给比例。"
                   " 补样本：`python -m scripts.evidence_buzz --word \"<词条>\" "
                   "--pages 2 --comment-mids 10`（给前 10 条帖各抓 1 页评论）。"
                   % (m["n"], MIN_MOOD_N))
                + NL
                + ("> 计数：负面 %d · 正面 %d · 未表态 %d。"
                   % (m.get("neg", 0), m.get("pos", 0), m.get("neu", 0)))
                + NL)
    if m.get("recognized", 0) < MIN_RECOGNIZED:
        # 2026-12-08：原来这里 return ""，结果 buzz 卡整段消失、没有任何提示 ——
        # 读者看到的是「这张卡没有情绪」，实际是「这张卡的文本几乎没人表态」。
        # 空结果≠失败（R2），但也≠无事发生：把原因写在卡上。
        # 2026-12-09：补上计数 —— 不给比例，也要让人看到「看过多少条、其中多少有表态」，
        # 否则读者无法判断是「没人说话」还是「我们没看懂」。
        return (H + " 情绪结构（不给比例）" + NL + NL
                + ("> 样本 %d 条，其中**作者表了态**的只有 %.0f%%（门槛 %.0f%%）——"
                   "这批文本多是新闻通稿、纯转述或空壳转发，给不出「大家怎么想」。"
                   % (m["n"], m.get("recognized", 0) * 100, MIN_RECOGNIZED * 100))
                + NL
                + ("> 计数：负面 %d · 正面 %d · 未表态 %d（负数/正数是模型判出来的，"
                   "占比不印是因为分母太小，差几条就翻倍）。"
                   % (m.get("neg", 0), m.get("pos", 0), m.get("neu", 0)))
                + NL)
    L = [H + " 情绪结构（%s %d 条）" % (label, m["n"]), ""]
    L.append("| 项 | 值 |")
    L.append("|---|---|")
    _neg_ci = m.get("neg_ci")
    _neg_txt = ("%.0f%%（95%% 区间 %.0f~%.0f%%，n=%d）"
                % (m["neg_share"] * 100, _neg_ci[0] * 100, _neg_ci[1] * 100, m["neg"] + m["pos"])
                if _neg_ci else "%.0f%%" % (m["neg_share"] * 100))
    _pos_ci = m.get("pos_ci")
    _pos_txt = ("%.0f%%（95%% 区间 %.0f~%.0f%%）"
                % (m["pos_share"] * 100, _pos_ci[0] * 100, _pos_ci[1] * 100)
                if _pos_ci else "%.0f%%" % (m["pos_share"] * 100))
    L.append("| 对主体负面 | %d 条（占**有观点**样本 %s） |" % (m["neg"], _neg_txt))
    L.append("| 对主体正面 | %d 条（占**有观点**样本 %s） |" % (m["pos"], _pos_txt))
    L.append("| 中性/**未识别** | %d 条（%.0f%%） |" % (m["neu"], m["neu_share"] * 100))
    L.append("| 识别率 | %.0f%%（**作者表了态**的条数占比；其余是没有表态——新闻通稿、种草、纯转述都算这一类，不是「情绪平稳」） |" % (m.get("recognized", 0) * 100))
    L.append("| 强度中位 | %.2f（0~1，越高越激烈） |" % m["intensity_med"])
    L.append("| 对立指数 | %.2f（0=一边倒，0.5=势均力敌） |" % m["oppose_index"])
    _bl = m.get("baseline")
    if _bl:
        _d = (m["neg_share"] - _bl["neg_med"]) * 100
        L.append("| 与本议题常态比 | 常态 %.0f%%（%d 个历史点，%s~%s）→ 本次 **%+.0f 点** |"
                 % (_bl["neg_med"] * 100, _bl["n_points"],
                    "%.0f%%" % (_bl["lo"] * 100), "%.0f%%" % (_bl["hi"] * 100), _d))
    L.append("")
    if m.get("top_neg"):
        sc, txt, mid, ev = m["top_neg"]
        L.append("> 最激烈的一条（%.2f）：%s%s" % (sc, txt, "（%s）" % " / ".join(ev) if ev else ""))
        L.append("")
    _eng = "、".join(m.get("engines") or [])
    L.append("> 口径（定义 A：只判作者有没有表态）：模型版 roberta-wwm 三档，人工一致率 80%%；"
             "规则版（褒贬词+否定翻转+反讽反转）仅作兜底。反讽为主的语料里它会偏保守（宁可判中性）。"
             " · 口径版本 %s%s" % (m.get("ver", "rule-v1"),
                                   "（本次引擎：%s）" % _eng if _eng else ""))
    return NL.join(L) + NL
