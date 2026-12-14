"""相关线索（2026-12-14 起；2026-12-15 拆成「内容相近」+「账号重合」两小节）。

用户问：「buzz 卡能不能像推荐系统那样加个猜你喜欢？」
答复：不做「猜你喜欢」，做**可解释的关联线索**。第一版只做了「这批低粉号也在别的
词条下发帖」（账号重合），结果地震词条的候选是体育/财经/明星 —— 用户问「怎么一点
都不相关、没有推荐关联的感觉」。根因：判据只有账号重合，**没有内容相关这一维**。

所以现在一节两小节，分开命名、分开说清它答的是什么：
- `相关词条（内容相近）`：`related()` —— 本族全部帖子的中文双字片段 TF-IDF 向量
  vs 别的词条自己帖子的向量，余弦 ≥ `REL_MIN_COS`；候选按「标题与本族词条共享
  双字片段」阻塞（省掉 ~10 倍计算）。这是「内容相关」，**不是**同一件事（另一场
  地震也会上榜），也不是账号行为判定。
- `跨事件账号重合`：`clue()` —— 同一批低粉号也在别的词条下出现。它回答的是
  「这批号碰过哪些不相干的事」，**与主题是否相关无关**；卡上表格标题写明了这点。

账号重合口径与阈值（全库分布见 `docs/thresholds.md`「相关线索」一节）：
- 池子：近 7 天 `hot_posts` 里粉丝 < 1000 且数得出来的号（低粉池）。
  媒体/资讯大号（数万粉）不进池 —— 实测不滤的话头几名全是「同一批媒体都发」。
- 目标池 A：本**事件族**所有词条的低粉号并集（一个族 = 一条事件；
  单张卡没有族时就是这个词条自己的低粉号）。
- 候选：别的词条（**同族词条排除**），它自己也有 ≥ MIN_B 个低粉号。
- 重合：shared ≥ MIN_SHARED，且 lift = shared / E ≥ MIN_LIFT，
  其中 E = |A|·|B|·S2/E_total²（按账号活跃度校正的期望，
  否则被刷屏号占满），p = 泊松尾 P(X≥shared | E) 只做展示、不设门槛。
- 印 top-3，带样本账号（名字 + 粉丝数）。
- **这是重合线索，不是「同一批人在推两件事」的判定** —— 普通同好/转发党也会
  同时出现在几个词条下。它回答「值不值得再看」，不回答「是不是水军」。
- 没有候选也照印（R2/R7）：说清看过多少词条、门槛是什么、为什么没留下。
"""
from __future__ import annotations

import math
import re
import time
from collections import Counter, defaultdict

from src import safe as _safe

DAYS = 7.0              # 池子窗口（天）
LOW_FANS = 1000         # 低粉号定义：粉丝 < 1000 且数得出来
MIN_A = 5               # 本族低粉号 < 5 个 → 不比对（池子太薄）
MIN_B = 5               # 对方词条低粉号 < 5 个 → 不进候选
MIN_SHARED = 3          # 至少共享 3 个低粉号
MIN_LIFT = 2.0          # 观测 / 期望 至少 2 倍
TOP = 3                 # 卡上列前几个候选
SAMPLE = 3              # 每个候选列几个样本号

# 相关词条（内容相近）：TF-IDF 余弦
REL_TOP = 5             # 卡上列前几个相关词条
REL_MIN_COS = 0.12      # 余弦门槛（全库零分布 max 0.045）
REL_MIN_POSTS = 3       # 候选词条自己的帖子 < 3 条不评（向量太薄）
REL_MIN_GRAMS = 3       # 片段在一边的帖子里出现 < 3 次不算（降噪）

_POOL_CACHE: dict = {}
_IDF_CACHE: dict = {}
_REL_CACHE: dict = {}
_CJK = re.compile(r"[\u4e00-\u9fff]+")


def _grams(s: str) -> set:
    """中文双字片段集合（只取连续汉字段，标点/数字切段）。"""
    out: set = set()
    for seg in _CJK.findall(s or ""):
        for i in range(len(seg) - 1):
            out.add(seg[i:i + 2])
    return out


def _corpus(db, days: float = DAYS) -> dict:
    """近 N 天全部 hot_posts 的片段逆文档频率（按小时缓存）。

    返回 {idf, word_posts, n_docs}。全库 16 万条一次，实测 ~10 秒；
    缓存键与 `pool()` 同一套小时键。
    """
    key = (round(days, 2), int(time.time() // 3600))
    hit = _IDF_CACHE.get(key)
    if hit is not None:
        return hit
    from src.coord import _coll
    hp = _coll(db, "hot_posts")
    cut = time.time() - days * 86400.0
    df: Counter = Counter()
    word_posts: Counter = Counter()
    n = 0
    for r in hp.find({"when_ts": {"$gte": cut}},
                     {"word": 1, "text": 1, "tags": 1}).batch_size(20000):
        n += 1
        t = (r.get("text") or "") + " " + " ".join(r.get("tags") or [])
        df.update(_grams(t))
        w = str(r.get("word") or "").strip()
        if w:
            word_posts[w] += 1
    idf = {g: math.log((n + 1.0) / (c + 1.0)) for g, c in df.items()}
    res = {"idf": idf, "word_posts": dict(word_posts), "n_docs": n}
    _IDF_CACHE.clear()
    _IDF_CACHE[key] = res
    return res


def _profile(texts, idf: dict) -> dict:
    """一组帖子的 TF-IDF 向量（片段 → 词频 × idf；出现 < REL_MIN_GRAMS 次的片段丢掉）。"""
    c: Counter = Counter()
    for t in texts:
        c.update(_grams(t))
    return {g: n * idf.get(g, 1.0) for g, n in c.items() if n >= REL_MIN_GRAMS}


def _norm(v: dict) -> float:
    return math.sqrt(sum(x * x for x in v.values()))


def _cosine(fv: dict, fn: float, cv: dict, cn: float) -> float:
    """两份 TF-IDF 向量的余弦（唯一实现，R4：`_related_from` 与审计脚本同吃）。"""
    if fn <= 0 or cn <= 0:
        return 0.0
    dot = sum(x * cv[g] for g, x in fv.items() if g in cv)
    return dot / (fn * cn)


def _related_from(by_word: dict, fws: list, idf: dict, *,
                  top: int = REL_TOP, min_cos: float = REL_MIN_COS,
                  min_posts: int = REL_MIN_POSTS) -> dict:
    """纯函数：{词条: [帖子文本]} + 本族词条 → 相关词条。

    候选 = 自己的帖子 ≥ min_posts 条、标题与本族词条共享一个双字片段（阻塞键），
    且与本族词条不是同一个；分数 = 两边 TF-IDF 向量的余弦。
    """
    fset = set(fws)
    fg: set = set()
    for w in fws:
        fg |= _grams(w)
    ftexts = [t for w in fws for t in (by_word.get(w) or [])]
    fv = _profile(ftexts, idf)
    fn = _norm(fv)
    items = []
    scanned = 0
    for w, ts in by_word.items():
        if w in fset or len(ts) < min_posts:
            continue
        if not (_grams(w) & fg):
            continue
        scanned += 1
        cv = _profile(ts, idf)
        cn = _norm(cv)
        cos = _cosine(fv, fn, cv, cn)
        if cos < min_cos:
            continue
        why = sorted((g for g in cv if g in fv),
                     key=lambda g: -(fv[g] * cv[g]))[:3]
        items.append({"word": w, "cos": round(cos, 3), "n": len(ts), "why": why})
    items.sort(key=lambda x: (-x["cos"], x["word"]))
    return {"items": items[:top], "above": len(items), "scanned": scanned,
            "n_posts": len(ftexts)}


def related(db, fws, *, days: float = DAYS) -> dict:
    """本事件族的词条 → 帖子用词最像的其他热搜词条（内容相关，不是账号重合）。"""
    fws = [str(w) for w in (fws or []) if str(w or "").strip()]
    if not fws:
        return {"status": "err", "why": "没有词条名", "items": []}
    try:
        C = _corpus(db, days)
    except Exception as e:                      # noqa: BLE001
        _safe.skip("xevent.corpus", e)
        return {"status": "err", "items": [],
                "why": "帖子词频读不出来（%s）" % type(e).__name__}
    fset = set(fws)
    fg: set = set()
    for w in fws:
        fg |= _grams(w)
    cand = [w for w, n in C["word_posts"].items()
            if w not in fset and n >= REL_MIN_POSTS and (_grams(w) & fg)]
    from src.coord import _coll
    hp = _coll(db, "hot_posts")
    cut = time.time() - days * 86400.0
    need = sorted(fset | set(cand))
    by_word: dict = {}
    try:
        for r in hp.find({"word": {"$in": need}, "when_ts": {"$gte": cut}},
                         {"word": 1, "text": 1, "tags": 1}).batch_size(5000):
            w = str(r.get("word") or "").strip()
            by_word.setdefault(w, []).append(
                (r.get("text") or "") + " " + " ".join(r.get("tags") or []))
    except Exception as e:                      # noqa: BLE001
        _safe.skip("xevent.related_docs", e)
        return {"status": "err", "items": [],
                "why": "相关词条的帖子读不出来（%s）" % type(e).__name__}
    res = _related_from(by_word, fws, C["idf"])
    res.update(status="ok", n_docs=C["n_docs"], cand=len(cand), cos_min=REL_MIN_COS)
    return res


def _poisson_tail(k: int, lam: float) -> float:
    """P(X >= k)，X ~ Poisson(lam)。k 小直接累加。"""
    if lam <= 0:
        return 1.0
    term = math.exp(-lam)
    cdf = term
    for i in range(1, int(k)):
        term *= lam / i
        cdf += term
        if term < 1e-18:
            break
    return max(0.0, min(1.0, 1.0 - cdf))


def pool(db, days: float = DAYS) -> dict:
    """低粉号池（按小时缓存）：{w2u, meta, edges, s2, n_words, n_uids}。

    只取 `when_ts` 在窗口内的行（`when_ts` = 发帖时刻，已回填；见 R55）。
    """
    key = (round(days, 2), int(time.time() // 3600))
    hit = _POOL_CACHE.get(key)
    if hit is not None:
        return hit
    from src.coord import _coll
    from src.vetting import _int
    hp = _coll(db, "hot_posts")
    cut = time.time() - days * 86400.0
    w2u: dict[str, set] = defaultdict(set)
    meta: dict[str, tuple] = {}
    for r in hp.find({"when_ts": {"$gte": cut}},
                     {"word": 1, "uid": 1, "name": 1, "followers": 1}).batch_size(5000):
        w = str(r.get("word") or "").strip()
        u = str(r.get("uid") or "").strip()
        if not w or not u:
            continue
        f = _int(r.get("followers"))
        if f is None or f < 0 or f >= LOW_FANS:
            continue
        w2u[w].add(u)
        if u not in meta:
            meta[u] = (str(r.get("name") or ""), f)
    deg: dict[str, int] = defaultdict(int)
    for us in w2u.values():
        for u in us:
            deg[u] += 1
    edges = sum(len(us) for us in w2u.values())
    s2 = sum(d * d for d in deg.values())
    res = {"w2u": dict(w2u), "meta": meta, "edges": edges, "s2": s2,
           "n_words": len(w2u), "n_uids": len(deg)}
    _POOL_CACHE.clear()
    _POOL_CACHE[key] = res
    return res


def expect(a_n: int, b_n: int, s2: float, e_tot: float) -> float:
    """度校正期望 E = |A|·|B|·Σd²/E_total²（两个低粉号集合重合数的期望）。

    唯一实现（R4）：`clue()` 与 `scripts/xevent_audit.py` 都调这里。
    """
    if not e_tot:
        return 0.0
    return a_n * b_n * s2 / float(e_tot * e_tot)


def _family(word: str, fam_key: str | None, fams: dict | None) -> tuple[str | None, list[str]]:
    """词条 → (族键, 族内词条名列表)。fams 为空或找不到时退化成 [word]。"""
    if fams:
        if fam_key is None:
            for k, rows in fams.items():
                if any(str(r.get("word") or "") == word for r in (rows or [])):
                    fam_key = k
                    break
            if fam_key is None and word.startswith("回采·"):
                parts = word.split("·")
                if len(parts) >= 3:
                    fam_key = parts[1]
        ws = [str(r.get("word") or "") for r in (fams.get(fam_key) or [])] if fam_key else []
        if word not in ws:
            ws = ws + [word]
        return fam_key, ws
    return fam_key, [word]


def clue(db, word: str, *, fam_key: str | None = None, fams: dict | None = None,
         days: float = DAYS) -> dict:
    """一个词条（或它所在的事件族）的两类线索：内容相近的相关词条 + 低粉号重合。

    返回 dict（进 buzz 卡 `xevent` 键）：
      status: ok / thin / err（账号重合这一半）
      items: [{word, shared, b, e, lift, p, samples:[{uid,name,fans}]}]
      related: {status, items:[{word, cos, n, why}], scanned, n_posts, ...}
      a / fam_key / fam_words / scanned / above / pool{...}
    """
    word = str(word or "").strip()
    if not word:
        return {"status": "err", "why": "没有词条名", "items": []}
    try:
        P = pool(db, days)
    except Exception as e:                      # noqa: BLE001
        _safe.skip("xevent.pool", e)
        return {"status": "err", "why": "低粉号池读不出来（%s）" % type(e).__name__,
                "items": []}
    if fams is None:
        try:
            from src import eventfamily as EF
            fams = EF.mine(db, days, 4)
        except Exception as e:                  # noqa: BLE001
            _safe.skip("xevent.fams", e)
            fams = {}
    fam_key, fws = _family(word, fam_key, fams)
    # 相关词条（内容相近）：与低粉池无关，先算，池子薄也照样印这一小节
    rkey = ("rel", fam_key or word, round(days, 2), int(time.time() // 3600))
    rel = _REL_CACHE.get(rkey)
    if rel is None:
        if db is None:
            rel = {"status": "err", "items": [], "why": "没有库连接"}
        else:
            try:
                rel = related(db, fws, days=days)
            except Exception as e:              # noqa: BLE001
                _safe.skip("xevent.related", e)
                rel = {"status": "err", "items": [],
                       "why": "相关词条算不出来（%s）" % type(e).__name__}
        if len(_REL_CACHE) > 200:
            _REL_CACHE.clear()
        _REL_CACHE[rkey] = rel
    w2u = P["w2u"]
    A: set = set()
    for w in fws:
        A |= w2u.get(w) or set()
    pref = ("回采·%s·" % fam_key) if fam_key else ""
    if pref:
        for w, us in w2u.items():
            if w.startswith(pref):
                A |= us
    base = {"word": word, "fam_key": fam_key, "fam_words": len(fws), "a": len(A),
            "pool": {"n_words": P["n_words"], "n_uids": P["n_uids"], "edges": P["edges"]},
            "related": rel,
            "items": [], "scanned": 0, "above": 0, "top_shared": 0}
    if len(A) < MIN_A:
        base.update(status="thin", fam_names=fws[:6])
        return base
    e_tot, s2 = P["edges"], P["s2"]
    fam_set = set(fws)
    scanned = above = top_shared = 0
    items = []
    for w, us in w2u.items():
        if w in fam_set or (pref and w.startswith(pref)):
            continue
        nb = len(us)
        if nb < MIN_B:
            continue
        scanned += 1
        inter = A & us
        sh = len(inter)
        if sh > top_shared:
            top_shared = sh
        if sh < MIN_SHARED:
            continue
        E = expect(len(A), nb, s2, e_tot)
        if E <= 0:
            continue
        lift = sh / E
        if lift < MIN_LIFT:
            continue
        above += 1
        samples = []
        for u in sorted(inter)[:SAMPLE]:
            nm, f = P["meta"].get(u, ("", None))
            samples.append({"uid": u, "name": nm, "fans": f})
        items.append({"word": w, "shared": sh, "b": nb, "e": round(E, 3),
                      "lift": round(lift, 1), "p": _poisson_tail(sh, E),
                      "samples": samples})
    items.sort(key=lambda x: (-x["lift"], -x["shared"], x["word"]))
    base.update(status="ok", items=items[:TOP], above=above, scanned=scanned,
                top_shared=top_shared)
    return base


def _related_lines(rel: dict) -> list[str]:
    """渲染「相关词条（内容相近）」这一小节。"""
    rel = rel or {}
    st = rel.get("status")
    out = ["### 相关词条（帖子用词最像的其他热搜）", ""]
    if st == "err":
        out.append("> 算不出来：%s。这行缺失不代表没有相关词条。"
                   % (rel.get("why") or "未知"))
        return out
    items = rel.get("items") or []
    if st != "ok":
        return out
    if not items:
        out.append("> **没有达到门槛的相关词条**：看过 %s 个候选词条（标题与本族词条"
                   "共享双字片段、自己的帖子 ≥%d 条），最高相似度不到 %.2f。"
                   % (_n(rel.get("scanned")), REL_MIN_POSTS, REL_MIN_COS))
        return out
    out.append("| 相关词条 | 内容相似度 | 共同在说的词 |")
    out.append("|---|---|---|")
    for it in items:
        out.append("| %s | %.2f | %s |"
                   % (it["word"], float(it.get("cos") or 0),
                      " · ".join(it.get("why") or []) or "-"))
    out.append("")
    out.append("> 口径：本族 %s 条帖子 vs 候选词条自己的帖子，中文双字片段 TF-IDF 余弦；"
               "候选只取标题与本族词条共享双字片段的 %s 个词条，门槛 %.2f"
               "（无关词零分布 max 0.045）。**相关 ≠ 同一件事** —— 另一场地震也会上榜。"
               % (_n(rel.get("n_posts")), _n(rel.get("scanned")), REL_MIN_COS))
    return out


def section(x: dict) -> str:
    """渲染成 H2 段正文（不含编号 —— reorder 会按章序重排）。"""
    x = x or {}
    out = ["## 相关线索（内容相近 · 同一批号）", ""]
    st = x.get("status")
    if st == "err":
        out.append("> 算不出来：%s。这一节缺失，不代表别的词条下没有同一批号。"
                   % (x.get("why") or "未知"))
        return "\n".join(out)
    out.append("> 两类线索分开看：**相关词条**来自内容——帖子用词最像的其他热搜；"
               "**账号重合**来自同一批低粉号也碰过，与这件事是否相关无关。"
               "两类都只是线索，不是判定。")
    out.append("")
    out.extend(_related_lines(x.get("related") or {}))
    out.append("")
    out.append("### 跨事件账号重合（与这件事无关，只是同一批低粉号碰过）")
    out.append("")
    p = x.get("pool") or {}
    out.append("> 线索，不是判定：只看**低粉号**（粉丝 <1000 且数得出来）"
               "在哪些词条下重复出现。普通同好/转发党也会出现在几个词条下 —— "
               "这里只说明「值得再看一眼」，不是「同一批水军」的证据。"
               "同族词条已排除；但族本身会漏，个别候选其实是同一件事的另一标题。")
    out.append("")
    if st == "thin":
        out.append("> 本事件族只有 **%d** 个低粉号（门槛 %d 个），池子太薄，"
                   "这一节不做账号比对。低粉池：近 7 天 %s 个词条 · %s 个号。"
                   % (int(x.get("a") or 0), MIN_A,
                      _n(p.get("n_words")), _n(p.get("n_uids"))))
        return "\n".join(out)
    items = x.get("items") or []
    if not items:
        out.append("> **没有达到门槛的跨事件账号重合**：本族 %d 个低粉号，"
                   "看过 %s 个别的词条（对方也有 ≥%d 个低粉号），最高共享 **%d** 个"
                   "（门槛 %d 个）。低粉池：近 7 天 %s 个词条 · %s 个号。"
                   % (int(x.get("a") or 0), _n(x.get("scanned")), MIN_B,
                      int(x.get("top_shared") or 0), MIN_SHARED,
                      _n(p.get("n_words")), _n(p.get("n_uids"))))
        return "\n".join(out)
    out.append("| 别的词条 | 共享低粉号 | 该词条低粉号 | 期望 | 倍数 |")
    out.append("|---|---|---|---|---|")
    for it in items:
        out.append("| %s | %d | %d | %.1f | ×%.1f |"
                   % (it["word"], it["shared"], it["b"], it["e"], it["lift"]))
    out.append("")
    seen = []
    for it in items:
        for s in (it.get("samples") or []):
            nm = s.get("name") or s.get("uid") or "?"
            fs = s.get("fans")
            seen.append("%s（%s）" % (nm, "粉 ?" if fs is None else "粉 %s" % _n(fs)))
    if seen:
        out.append("> 样本号：%s" % "、".join(seen[:SAMPLE]))
    out.append("> 门槛：本族低粉号 ≥%d、对方词条低粉号 ≥%d、共享 ≥%d、倍数 ≥%.0f×；"
               "看过 %s 个别的词条，过门槛 %d 个，列前 %d 个。"
               "期望 E = |A|·|B|·Σd²/E_total²，倍数 = 共享 / E（按账号活跃度校正）。"
               % (MIN_A, MIN_B, MIN_SHARED, MIN_LIFT, _n(x.get("scanned")),
                  int(x.get("above") or 0), TOP))
    return "\n".join(out)


def _n(v) -> str:
    if v is None:
        return "?"
    try:
        return format(int(v), ",")
    except (TypeError, ValueError):
        return str(v)
