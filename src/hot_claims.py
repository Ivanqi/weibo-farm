"""热词说法线索（claim lead）——不是谣言判定。

为什么要有这一层
----------------
热搜词不仅会进入固定议题，也会出现「36 岁文科状元被妈妈催婚」这类一次性的
复合说法：里面既有采访，也有身份归属、年份、分数、学校等可对照的字段。
固定议题检测读的是 `monitor.posts`，`hot_stream` 写的是另一张表
`monitor.hot_posts`；于是热词帖可能已经看到，却从来没有进入「说法」这一层。

这里做的是**线索分诊**，不是给真假下结论：
- 从热词帖里找「纠正/异议帖」；
- 抽年份、省份、分数、学校、年龄等可对照字段，给出语料内的分歧；
- 复用 `src.claims.cluster()` / `src.rebut.pairs()` 找说法簇和对抗对；
- 产出一张待核线索卡（含原帖链接与核查清单），任何结论都留给人工复核。

边界：只读库内文本；热词词族按字符串相近自动扩展；正则字段抽取会漏、
会把无关说法拉进来；没有外部检索或事实核查能力。`lead` 只表示值得先看，
不表示该说法为真或为假。
"""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

from src import claims as CL
from src import rebut as RB
from src import times as T
from src.endpoints import E

# 中文省级行政区简称：用来抽「陕西文科状元」「江西人」这类属地线索。
PROVINCES = (
    "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江",
    "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南",
    "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州",
    "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆", "香港",
    "澳门", "台湾",
)
FACET_LABELS = {
    "year": "年份",
    "province": "省份",
    "score": "分数",
    "school": "学校",
    "age": "年龄",
    "exam": "考试/称号",
}
RE_YEAR = re.compile(r"(?:19|20)\d{2}\s*年")
RE_SCORE = re.compile(r"\d{3}\s*分")
RE_AGE = re.compile(r"\d{1,2}\s*岁")
RE_SCHOOL = re.compile(r"[\u4e00-\u9fa5A-Za-z]{2,12}(?:大学|学院|中学|小学|附中)")
RE_EXAM = re.compile(r"(?:文科|理科|高考|中考)状元")
RE_PROVINCE = re.compile("(" + "|".join(PROVINCES) + ")(?:省|市|自治区|特别行政区)?")
# 「不是状元」可以，「是不是状元」不可以；否定词后面要贴近被否定的对象。
RE_NEG = re.compile(r"(?<!是)(?:并不是|并非|不是)")
NEG_TARGETS = ("状元", "本人", "当事人", "同一人", "同一个人", "同名", "北大")
# 这些词单独出现时太弱（例如「造谣不行」谈的是另一件事），要跟身份/学历线索
# 一起出现才算纠正；「同名同姓」「查无此人」足够强，单独出现即可。
CORRECTION_WORDS = ("同名同姓", "查无此人")
WEAK_CORRECTION_WORDS = ("辟谣", "不实", "澄清", "假的")
IDENTITY_WORDS = ("状元", "同名", "身份", "分数", "学校", "学历", "北大", "本人",
                  "当事人", "高考", "采访")
# 只有谈到身份/学历/考试语境时，年份、年龄、属地等字段才当作身份组合；
# 否则「2027 年北京 / 2027 年四川」这类普通新闻年份/地名会造出假分歧。
IDENTITY_ANCHOR_WORDS = (
    "状元", "高考", "中考", "考生", "学霸", "录取", "毕业", "学历", "学位",
    "专业", "学校", "同名", "本人", "当事人", "采访", "母校", "简历", "履历",
    "成绩", "分数", "名校",
)


def is_identity_text(text: str) -> bool:
    t = str(text or "")
    return any(w in t for w in IDENTITY_ANCHOR_WORDS)
NEG_CONTEXT = ("网传", "那位", "北大的", "北大", "高考状元", "本人", "当事人",
               "同名", "同一人", "同一个人")
SCHOOL_STOP = ("的", "自己", "那时候", "几年", "仗着", "好像", "什么", "这种", "那些", "这个")
SCHOOL_PREFIXES = (
    "毕业于", "就读于", "读的是", "上的是", "考上了", "考入", "考上", "考进",
    "来自", "网传", "一位", "一个", "的是", "毕业", "就读", "大学是", "严查",
    "分进", "进了", "从", "的", "是", "在", "于", "读", "上",
)


def clip(s, n: int = 120) -> str:
    t = " ".join(str(s or "").split())
    return (t[:n] + "…") if len(t) > n else t


def norm_word(s) -> str:
    return str(s or "").strip().strip("#").strip()


def word_link(mid, uid="") -> str:
    """原帖链接；URL 前缀只从 endpoints 配置取（R64）。"""
    m = str(mid or "")
    if not m:
        return ""
    u = str(uid or "")
    if u:
        return (E.base.w + "/%s/%s") % (u, m)
    return (E.base.m + "/detail/") + m


def _row_pub_ts(row: dict) -> float:
    t = T.pub_ts(row)
    return t if t > 0 else T.seen_ts(row)


def hot_words(db, since_hours: float = 24.0, top: int | None = None,
              now: float | None = None) -> list[dict]:
    """从 `hot_items` 按 `query` 聚合窗口内热词，按最好名次/快照数排序。

    返回每个词一条：
    `{query, word, best_rank, snapshots, hot_first_ts, hot_last_ts, boards}`。
    没有快照时返回 []——调用方必须把它和「查询失败」分开（读取异常直接上抛）。
    """
    now = T.now() if now is None else float(now)
    cut = now - max(0.0, float(since_hours)) * 3600.0
    cur = db["hot_items"].find(
        {"ts": {"$gte": cut}},
        {"ts": 1, "word": 1, "query": 1, "rank": 1, "board": 1},
    ).limit(50000)
    groups: dict[str, dict] = {}
    for r in cur:
        q = norm_word(r.get("query")) or norm_word(r.get("word"))
        if not q:
            continue
        ts = T.ts_of(r.get("ts")) or 0.0
        try:
            rank = int(r.get("rank") or 0) or 9999
        except (TypeError, ValueError):
            rank = 9999
        g = groups.get(q)
        if g is None:
            g = {
                "query": q,
                "word": norm_word(r.get("word")) or q,
                "best_rank": rank,
                "snapshots": 0,
                "hot_first_ts": ts,
                "hot_last_ts": ts,
                "boards": set(),
            }
            groups[q] = g
        else:
            g["best_rank"] = min(g["best_rank"], rank)
            if ts:
                g["hot_first_ts"] = min(g["hot_first_ts"] or ts, ts)
                g["hot_last_ts"] = max(g["hot_last_ts"], ts)
        g["snapshots"] += 1
        if r.get("board"):
            g["boards"].add(str(r.get("board")))
    out = []
    for g in groups.values():
        g["boards"] = sorted(g["boards"])
        out.append(g)
    out.sort(key=lambda x: (x["best_rank"], -x["snapshots"], x["query"]))
    if top is not None and top > 0:
        out = out[:top]
    return out


def recent_words(db, since_hours: float = 24.0,
                 now: float | None = None) -> list[str]:
    """`hot_posts` 窗口内出现过的词。热词表只保留榜上词，但邻居词可能已经下榜，
    例如主热词「…被妈妈催婚」与下榜词「…无房无车靠贷款」是同一条采访。"""
    now = T.now() if now is None else float(now)
    cut = now - max(0.0, float(since_hours)) * 3600.0
    out = []
    for w in db["hot_posts"].distinct("word", {"ts": {"$gte": cut}}):
        nw = norm_word(w)
        if nw and nw not in out:
            out.append(nw)
    return out


def neighbor_words(word: str, all_words: list[str], k: int = 2,
                   min_common: int = 4, min_ratio: float = 0.35) -> list[str]:
    """找同一事件的其他热词：共享一段较长连续文字，且占较短词的比例够大。

    例：36岁文科状元被妈妈催婚 ↔ 36岁文科状元无房无车靠贷款（共享「36岁文科状元」）。
    只取少量邻居，避免把「文科状元」这类泛词把其他年份的故事一并拉进来。
    """
    a = CL.norm(norm_word(word))
    if len(a) < min_common:
        return []
    seen = {a}
    scored = []
    for raw in all_words or []:
        w = norm_word(raw)
        b = CL.norm(w)
        if not b or b in seen:
            continue
        seen.add(b)
        m = SequenceMatcher(None, a, b).find_longest_match(0, len(a), 0, len(b))
        common = m.size
        ratio = common / float(max(1, min(len(a), len(b))))
        if common >= min_common and ratio >= min_ratio:
            scored.append((ratio, common, w))
    scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
    return [w for _r, _c, w in scored[:max(0, k)]]


def collect_rows(db, word: str, neighbors: list[str] | None = None,
                 max_rows: int = 400) -> list[dict]:
    """收热词及邻居词的热帖，外加 `posts` 里同 topic 的帖，按 mid 去重。

    多个热词可能写同一条帖；先到先得，但保留 `word` 字段供报告标注。
    """
    words = []
    for w in [word] + list(neighbors or []):
        w = norm_word(w)
        if w and w not in words:
            words.append(w)
    max_rows = max(1, int(max_rows or 1))
    per = max(50, max_rows // max(1, len(words)))
    out: dict[str, dict] = {}
    proj = {
        "mid": 1, "id": 1, "uid": 1, "name": 1, "text": 1, "word": 1,
        "topic": 1, "ts": 1, "when_ts": 1, "when": 1, "likes": 1,
        "reposts": 1, "comments": 1, "followers": 1, "src": 1,
    }
    hp = db["hot_posts"]
    for w in words:
        for r in hp.find({"word": w}, proj).limit(per):
            mid = str(r.get("mid") or r.get("id") or "")
            if not mid or mid in out:
                continue
            row = dict(r)
            row["word"] = r.get("word") or w
            row["pub_ts"] = _row_pub_ts(row)
            row["_src"] = "hot_posts"
            out[mid] = row
            if len(out) >= max_rows:
                break
        if len(out) >= max_rows:
            break
    if len(out) < max_rows:
        for r in db["posts"].find({"topic": norm_word(word)}, proj).limit(
                min(per, max_rows - len(out))):
            mid = str(r.get("mid") or r.get("id") or "")
            if not mid or mid in out:
                continue
            row = dict(r)
            row["pub_ts"] = _row_pub_ts(row)
            row["_src"] = "posts"
            out[mid] = row
            if len(out) >= max_rows:
                break
    rows = list(out.values())
    rows.sort(key=lambda r: (r.get("pub_ts") or 0), reverse=True)
    return rows


def _clean_school(v: str) -> str:
    s = " ".join(str(v or "").split()).strip(" 的")
    changed = True
    while changed:
        changed = False
        for pre in SCHOOL_PREFIXES:
            if s.startswith(pre) and len(s) > len(pre) + 3:
                s = s[len(pre):]
                changed = True
                break
    return s


def extract_facets(text: str) -> dict[str, list[str]]:
    """抽可对照字段（不是命名实体识别，只做保守正则）。

    返回 `{year/province/score/school/age/exam: [归一化值]}`，每类去重。
    省份会在学校名里去掉后再匹配，避免「江西师范大学」误当属地。
    """
    t = " ".join(str(text or "").split())
    out: dict[str, set[str]] = defaultdict(set)
    for m in RE_YEAR.finditer(t):
        out["year"].add(m.group(0).replace("年", "").replace(" ", ""))
    for m in RE_SCORE.finditer(t):
        out["score"].add(m.group(0).replace("分", "").strip())
    for m in RE_AGE.finditer(t):
        out["age"].add(m.group(0).replace("岁", "").strip())
    for m in RE_EXAM.finditer(t):
        out["exam"].add(m.group(0))
    schools = set()
    for m in RE_SCHOOL.finditer(t):
        s = _clean_school(m.group(0))
        if len(s) >= 4 and not any(stop in s for stop in SCHOOL_STOP):
            schools.add(s)
    out["school"].update(schools)
    t_prov = t
    for s in sorted(schools, key=len, reverse=True):
        t_prov = t_prov.replace(s, " ")
    for m in RE_PROVINCE.finditer(t_prov):
        out["province"].add(m.group(1))
    return {k: sorted(v) for k, v in out.items() if v}


def is_correction(text: str) -> bool:
    """文本里是否有明确的纠正/否认/同名线索。保守，不把普通「不是」当纠正。"""
    t = " ".join(str(text or "").split())
    if not t:
        return False
    if any(w in t for w in CORRECTION_WORDS):
        return True
    if any(w in t for w in WEAK_CORRECTION_WORDS) and any(w in t for w in IDENTITY_WORDS):
        return True
    for m in RE_NEG.finditer(t):
        # 否定只作用于同一小句：「她不是脱离人群，是2009年陕西文科状元」
        # 不能因为后文同句提到「状元」就当成纠正帖。
        tail = re.split(r"[，。；！？,;!?\n]", t[m.end(): m.end() + 40], 1)[0]
        hit = any(w in tail for w in NEG_TARGETS)
        if "状元" in tail and not tail.strip() in ("文科状元", "理科状元", "状元"):
            # 只认「不是那位/网传/北大的状元」这类指向身份的说法，
            # 不把「不是理科状元」当成身份纠正。
            hit = hit and (any(w in tail for w in NEG_CONTEXT) or
                           any(w in t for w in CORRECTION_WORDS))
        elif tail.strip() in ("文科状元", "理科状元", "状元"):
            hit = False
        if hit:
            return True
    return False


def _correction_rows(rows: list[dict], limit: int = 8) -> list[dict]:
    out = []
    for r in rows:
        text = str(r.get("text") or "")
        if not is_correction(text):
            continue
        out.append({
            "mid": str(r.get("mid") or r.get("id") or ""),
            "uid": str(r.get("uid") or ""),
            "name": str(r.get("name") or ""),
            "word": str(r.get("word") or ""),
            "text": clip(text, 280),
            "pub_ts": float(r.get("pub_ts") or 0),
            "likes": int(r.get("likes") or 0),
            "link": word_link(r.get("mid") or r.get("id"), r.get("uid")),
        })
    out.sort(key=lambda x: (-x["likes"], -(x["pub_ts"] or 0)))
    return out[:limit]


def facet_divergence(rows: list[dict], keep_mids: set[str] | None = None) -> list[dict]:
    """统计同一热词语料里的字段取值分布；有 ≥2 个值才算「分歧」。

    默认丢弃只出现一次的取值，避免旁观帖里的「18 岁」「吉林」制造假分歧；
    纠正帖里的单次取值用 `keep_mids` 保留（例如 550 分、江西师范大学）。
    """
    keep = {str(x) for x in (keep_mids or set())}
    by: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in rows:
        text = str(r.get("text") or "")
        uid = str(r.get("uid") or "")
        mid = str(r.get("mid") or r.get("id") or "")
        if mid not in keep and not is_identity_text(text):
            continue
        for kind, vals in extract_facets(text).items():
            for v in vals:
                rec = by[kind].get(v)
                if rec is None:
                    rec = {"value": v, "n": 0, "uids": set(), "mids": [],
                           "sample": clip(text, 140)}
                    by[kind][v] = rec
                rec["n"] += 1
                if uid:
                    rec["uids"].add(uid)
                if mid and len(rec["mids"]) < 4:
                    rec["mids"].append(mid)
    out = []
    for kind, vals in by.items():
        if len(vals) < 2:
            continue
        all_v = []
        for rec in vals.values():
            all_v.append({
                "value": rec["value"],
                "n": rec["n"],
                "n_uids": len(rec["uids"]),
                "mids": rec["mids"],
                "sample": rec["sample"],
            })
        all_v.sort(key=lambda x: (-x["n"], x["value"]))
        rows_v = [v for v in all_v if v["n"] >= 2 or (set(v["mids"]) & keep)]
        if len(rows_v) < 2:
            # 小语料里每个值都只出现一次：保留出现最多的两个值，仍让分歧可见。
            # 但若已经有一个 ≥2 帖的高频值、其余只是零散单帖，不把噪声拉进来。
            if len(rows_v) == 1 and rows_v[0]["n"] >= 2:
                continue
            rows_v = all_v[:2]
        out.append({
            "facet": kind,
            "label": FACET_LABELS.get(kind, kind),
            "n_values": len(rows_v),
            "values": rows_v[:8],
        })
    out.sort(key=lambda x: (-x["n_values"], x["facet"]))
    return out


IDENTITY_FACETS = ("year", "province", "score", "school", "age", "exam")
STRONG_IDENTITY_FACETS = ("year", "score", "school", "exam")


def identity_conflict(rows: list[dict]) -> dict:
    """把可对照字段按帖拼成「身份组合」，判断语料内是否像在说不同的人。

    这是**身份线索**，不是实体解析结论：只要年份/分数/学校（或省份/年龄/称号）
    的组合出现两组以上，就标记 ``ambiguous``；到底是不是同名同姓，要人工核查。
    只有一条帖、或只有一个身份组合时不硬凑冲突。
    """
    profiles: dict[tuple, dict] = {}
    strong_values: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        text = str(r.get("text") or "")
        if not is_identity_text(text):
            continue
        f = extract_facets(text)
        for k in STRONG_IDENTITY_FACETS:
            strong_values[k].update(f.get(k) or [])
        f = {k: tuple(v) for k, v in f.items() if k in IDENTITY_FACETS and v}
        if not (set(f) & set(STRONG_IDENTITY_FACETS)):
            continue
        if len(f) < 2:
            continue
        key = tuple((k, f[k]) for k in sorted(f))
        rec = profiles.get(key)
        mid = str(r.get("mid") or r.get("id") or "")
        if rec is None:
            rec = {
                "fields": {k: list(v) for k, v in sorted(f.items())},
                "n_posts": 0,
                "uids": set(),
                "mids": [],
                "sample": clip(text, 140),
            }
            profiles[key] = rec
        rec["n_posts"] += 1
        uid = str(r.get("uid") or "")
        if uid:
            rec["uids"].add(uid)
        if mid and len(rec["mids"]) < 4:
            rec["mids"].append(mid)
    out = []
    for rec in profiles.values():
        out.append({
            "fields": rec["fields"],
            "n_posts": rec["n_posts"],
            "n_uids": len(rec["uids"]),
            "mids": rec["mids"],
            "sample": rec["sample"],
        })
    out.sort(key=lambda p: (-p["n_posts"], str(p["fields"])))
    within = any(len(v) >= 2 for v in strong_values.values())
    # 两组以上完整组合，或同一篇里就并列了两个强身份字段值（如 668 / 550）。
    ambiguous = len(out) >= 2 or within
    return {
        "ambiguous": ambiguous,
        "n_profiles": len(out),
        "profiles": out[:6],
    }


def analyze_word(item: dict, neighbors: list[str], rows: list[dict],
                 min_posts: int = 3, min_uids: int = 2,
                 max_pairs: int = 3) -> dict:
    """把一个热词的帖语料变成一条线索文档（纯计算，不写库）。"""
    word = norm_word(item.get("query")) or norm_word(item.get("word"))
    n_posts = len(rows)
    uids = {str(r.get("uid")) for r in rows if r.get("uid")}
    n_uids = len(uids)
    clusters = CL.cluster(rows, key_text="text", key_time="pub_ts") if rows else []
    pairs = RB.pairs(clusters, max_pairs=max_pairs) if clusters else []
    loose = RB.pairs_loose(clusters, max_pairs=max_pairs) if clusters else []
    corrections = _correction_rows(rows)
    keep_mids = {c["mid"] for c in corrections if c.get("mid")}
    facets = facet_divergence(rows, keep_mids=keep_mids)
    identity = identity_conflict(rows)
    reasons = []
    if corrections:
        reasons.append("correction_posts")
    if identity.get("ambiguous"):
        reasons.append("identity_profiles")
    if pairs:
        reasons.append("strict_conflict_pairs")
    if loose:
        reasons.append("loose_conflict_pairs")
    strong_facets = [f for f in facets if f.get("n_values", 0) >= 2]
    if len(strong_facets) >= 2 and n_posts >= max(2, min_posts) and n_uids >= min_uids:
        reasons.append("multi_facet_divergence")
    elif strong_facets and corrections and n_posts >= 2:
        reasons.append("correction_and_facet")

    lead = bool(reasons) and (n_posts >= 2 or bool(corrections))
    if lead:
        status, drop = "lead", ""
    elif n_posts == 0:
        status, drop = "dropped", "no_posts"
    elif n_posts < min_posts:
        status, drop = "dropped", "few_posts"
    elif n_uids < min_uids:
        status, drop = "dropped", "few_uids"
    else:
        status, drop = "dropped", "no_conflict_evidence"

    c_out = []
    for c in clusters[:8]:
        ps = c.get("posts") or []
        sample = ps[0] if ps else {}
        c_out.append({
            "cid": c.get("cid") or "",
            "rep": clip(c.get("rep") or "", 180),
            "n_posts": int(c.get("n_posts") or 0),
            "n_uids": int(c.get("n_uids") or 0),
            "variants": int(c.get("variants") or 0),
            "first": float(c.get("first") or 0),
            "last": float(c.get("last") or 0),
            "words": list(c.get("words") or []),
            "sample_mid": str(sample.get("mid") or sample.get("id") or ""),
            "sample_link": word_link(sample.get("mid") or sample.get("id"),
                                     sample.get("uid")),
        })

    def _pairs_out(ps: list[dict]) -> list[dict]:
        res = []
        for p in ps:
            res.append({
                "why": str(p.get("why") or ""),
                "overlap": float(p.get("overlap") or 0),
                "anchors": list(p.get("anchors") or []),
                "pos": p.get("pos") or {},
                "neg": p.get("neg") or {},
            })
        return res

    return {
        "query": word,
        "word": str(item.get("word") or word),
        "best_rank": item.get("best_rank"),
        "snapshots": int(item.get("snapshots") or 0),
        "hot_first_ts": float(item.get("hot_first_ts") or 0),
        "hot_last_ts": float(item.get("hot_last_ts") or 0),
        "boards": list(item.get("boards") or []),
        "neighbors": list(neighbors or []),
        "n_posts": n_posts,
        "n_uids": n_uids,
        "n_clusters": len(clusters),
        "n_corrections": len(corrections),
        "n_pairs": len(pairs),
        "n_loose_pairs": len(loose),
        "status": status,
        "drop_reason": drop,
        "lead": lead,
        "lead_reasons": reasons,
        "clusters": c_out,
        "identity": identity,
        "facets": facets[:6],
        "pairs": _pairs_out(pairs),
        "loose_pairs": _pairs_out(loose),
        "corrections": corrections,
    }


def _status_text(doc: dict) -> str:
    if doc.get("lead"):
        return "有待核线索（不是真假结论）"
    return "未形成线索（%s）" % (doc.get("drop_reason") or "unknown")


def _reason_text(doc: dict) -> str:
    labels = {
        "correction_posts": "语料里出现纠正/澄清/同名线索",
        "strict_conflict_pairs": "说法簇出现严格否定对",
        "loose_conflict_pairs": "说法簇出现弱否定对",
        "multi_facet_divergence": "年份/分数/学校/省份等字段出现多处分歧",
        "correction_and_facet": "既有纠正帖，也有字段分歧",
        "identity_profiles": "身份字段组合不一致，不能确认是同一人",
    }
    rs = [labels.get(x, x) for x in (doc.get("lead_reasons") or [])]
    return "；".join(rs) if rs else "未命中对抗性线索"


def render_lead(doc: dict) -> str:
    """把线索文档渲染为 markdown；不写任何真伪结论。"""
    q = doc.get("query") or doc.get("word") or ""
    L = ["# 热词说法线索｜%s" % q, ""]
    L.append("> 线索卡，不是真伪结论。仅基于库内可及文本；外部事实核查尚未进行。")
    L.append("")
    L.append("- 状态：**%s**" % _status_text(doc))
    L.append("- 触发：%s" % _reason_text(doc))
    if doc.get("generated_at"):
        L.append("- 生成：%s" % T.fmt(float(doc.get("generated_at"))))
    if doc.get("hot_first_ts") or doc.get("hot_last_ts"):
        L.append("- 热榜窗口：%s ~ %s；快照 %d 个；最好名次 %s" % (
            T.fmt(float(doc.get("hot_first_ts") or 0)),
            T.fmt(float(doc.get("hot_last_ts") or 0)),
            int(doc.get("snapshots") or 0),
            doc.get("best_rank") if doc.get("best_rank") is not None else "?"))
    L.append("- 语料：%d 条帖 / %d 个账号 / %d 个说法簇；邻居热词：%s" % (
        int(doc.get("n_posts") or 0), int(doc.get("n_uids") or 0),
        int(doc.get("n_clusters") or 0),
        "、".join(doc.get("neighbors") or []) or "无"))
    L.append("")
    L.append("## 0. 先看什么")
    L.append("")
    if doc.get("corrections"):
        L.append("- 有 **%d 条纠正/澄清/同名线索**，见第 2 节；先核对它否定的是哪一句、"
                 "指的是不是同一个人。" % len(doc["corrections"]))
    for f in doc.get("facets") or []:
        vals = "、".join("%s（%d 帖）" % (v["value"], v["n"]) for v in f.get("values") or [])
        L.append("- 语料里「%s」出现多个值：%s。" % (f.get("label", f.get("facet")), vals))
    if not doc.get("lead"):
        L.append("- 当前未命中纠正帖、对抗对或多字段分歧；下列材料只作留档，"
                 "不代表没有异见。")
    L.append("")
    L.append("## 1. 身份是否指向同一人")
    L.append("")
    idt = doc.get("identity") or {}
    if idt.get("ambiguous"):
        L.append("- 语料里出现 **%d 组身份字段组合**；年份/省份/分数/学校等不一致，"
                 "**不能确认这些说法指的是同一个人**。" % int(idt.get("n_profiles") or 0))
        for p in idt.get("profiles") or []:
            kv = "；".join("%s=%s" % (k, "/".join(v))
                           for k, v in (p.get("fields") or {}).items())
            L.append("  - %d 帖 / %d 号：%s（例：%s）" % (
                int(p.get("n_posts") or 0), int(p.get("n_uids") or 0),
                kv, clip(p.get("sample"), 80)))
    else:
        L.append("- 未发现足够的身份字段组合冲突；这只说明语料内可对照字段没有拉开，"
                 "不代表身份已经确认。")
    L.append("")
    L.append("### 竞争假设对照（待核，不下结论）")
    L.append("")
    L.append("| 假设 | 现有支持 | 还缺什么 |")
    L.append("|---|---|---|")
    L.append("| 同一人：这些字段都在描述采访对象 | 主说法簇 %d 个；字段组合 %d 组 | 姓名+年份+省份+考试类别+分数+学校能对上同一人 |" % (
        int(doc.get("n_clusters") or 0), int(idt.get("n_profiles") or 0)))
    L.append("| 同名不同人：热词把两套身份混在一起 | 纠正/同名线索 %d 条；字段组合 %d 组 | 官方/学校/考试院记录，或完整访谈与最早原帖 |" % (
        int(doc.get("n_corrections") or 0), int(idt.get("n_profiles") or 0)))
    L.append("")
    L.append("## 2. 事实字段对照")
    L.append("")
    facets = doc.get("facets") or []
    if facets:
        L.append("| 字段 | 语料内的值（帖数/账号数） | 代表帖 |")
        L.append("|---|---|---|")
        for f in facets:
            vals = "；".join("%s（%d/%d）" % (
                v["value"], v["n"], v["n_uids"]) for v in f.get("values") or [])
            sample = (f.get("values") or [{}])[0].get("sample") or ""
            L.append("| %s | %s | %s |" % (f.get("label", f.get("facet")),
                                           vals or "未取到", clip(sample, 90) or "未取到"))
    else:
        L.append("- 未抽到可对照的年份/分数/学校/省份等字段（不等于事实一致）。")
    L.append("")
    L.append("## 3. 纠正 / 异议原帖")
    L.append("")
    if doc.get("corrections"):
        for c in doc["corrections"]:
            L.append("- **%s** `%s` %s %s" % (
                T.fmt(c.get("pub_ts") or 0, "%m-%d %H:%M"),
                c.get("name") or c.get("uid") or "未知账号",
                ("（%s）" % c.get("word")) if c.get("word") else "",
                ("[原帖](%s)" % c.get("link")) if c.get("link") else ""))
            L.append("  - %s" % (c.get("text") or ""))
    else:
        L.append("- 语料内未看到明确的纠正/澄清字面；这只说明这些字面没命中，"
                 "不代表没有异见。")
    L.append("")
    L.append("## 4. 主要说法簇")
    L.append("")
    if doc.get("clusters"):
        for c in doc["clusters"][:6]:
            L.append("- %d 帖 / %d 号（%d 个变体）%s：%s %s" % (
                int(c.get("n_posts") or 0), int(c.get("n_uids") or 0),
                int(c.get("variants") or 0),
                (" [原帖](%s)" % c.get("sample_link")) if c.get("sample_link") else "",
                clip(c.get("rep"), 200), ("（%s）" % "、".join(c.get("words") or []))
                if c.get("words") else ""))
    else:
        L.append("- 没有可聚类的文本（帖子太短或为空）。")
    L.append("")
    L.append("## 5. 对抗性配对")
    L.append("")
    strict = doc.get("pairs") or []
    loose = doc.get("loose_pairs") or []
    if strict:
        for p in strict:
            L.append("- 严格：否方「%s」 vs 正方「%s」（锚点：%s）" % (
                clip(p.get("neg", {}).get("rep"), 80),
                clip(p.get("pos", {}).get("rep"), 80),
                "、".join(p.get("anchors") or [])))
    if loose:
        for p in loose:
            L.append("- 弱证据（只认句首直接否定）：否方「%s」 vs 正方「%s」" % (
                clip(p.get("neg", {}).get("rep"), 80),
                clip(p.get("pos", {}).get("rep"), 80)))
    if not strict and not loose:
        L.append("- 严格/弱配对都未命中；字段分歧与纠正帖是独立线索，见上文。")
    L.append("")
    L.append("## 6. 待核清单（怎么排除）")
    L.append("")
    L.append("- [ ] 找完整采访/原视频：发布账号、发布时间、是否裁剪或添加字幕。")
    L.append("- [ ] 核对可对照字段：年份、省份、分数、学校、专业、年龄、姓名是否指向同一人。")
    L.append("- [ ] 查官方/学校/考试院记录或当事人公开回应；同名同姓要分开核对。")
    L.append("- [ ] 找回最早原帖与传播链（首发账号、是否搬运/改写）。")
    L.append("- [ ] 若仍无法排除，保留「待核」而不是写成真/假结论。")
    L.append("")
    L.append("## 7. 局限")
    L.append("")
    L.append("- 仅读库内 `hot_posts` / `posts`；热词词族按连续文字相近扩展，可能漏邻词或带入旁支。")
    L.append("- 字段抽取是正则，不是实体识别；把地区、分数或学校值并列只表示语料里有不同写法。")
    L.append("- 聚类与否定对只描述文本关系，不等于事实判断；本卡没有外部检索结论。")
    L.append("")
    return "\n".join(L) + "\n"


def assemble_coverage(hot: list[dict], hot_counts: dict[str, int],
                      post_topics: dict[str, int], verdict_topics: dict[str, int],
                      lead_queries: set[str],
                      selected: set[str] | None = None) -> list[dict]:
    """把「热词 → 已有哪些队列/表覆盖」拼成覆盖行（纯计算）。

    `hot_counts` 是窗口内 `hot_posts` 条数，`post_topics`/`verdict_topics`
    是 `posts.topic`/`verdicts.topic` 的条数，`lead_queries` 是已有线索的 query。
    """
    selected = {str(x) for x in (selected or set())}
    leads = {str(x) for x in (lead_queries or set())}
    out = []
    for h in hot or []:
        q = str(h.get("query") or "")
        if not q:
            continue
        hn = int(hot_counts.get(q, 0) or 0)
        pn = int(post_topics.get(q, 0) or 0)
        vn = int(verdict_topics.get(q, 0) or 0)
        in_claim = q in leads
        if in_claim:
            status = "claim_lead"
        elif pn or vn:
            status = "covered"
        elif hn:
            status = "uncovered"
        else:
            status = "no_hot_posts"
        out.append({
            "query": q,
            "best_rank": h.get("best_rank"),
            "snapshots": int(h.get("snapshots") or 0),
            "boards": list(h.get("boards") or []),
            "hot_posts_n": hn,
            "posts_n": pn,
            "verdicts_n": vn,
            "claim_lead": in_claim,
            "selected": q in selected,
            "status": status,
        })
    out.sort(key=lambda r: (
        r.get("best_rank") if isinstance(r.get("best_rank"), int) else 9999,
        -r["snapshots"], r["query"]))
    return out


def coverage_of_db(db, hot: list[dict], current_leads: set[str],
                   selected: set[str] | None, since_hours: float,
                   now: float | None = None) -> list[dict]:
    """用聚合查询给所有热词做覆盖审计；查询失败直接上抛（空 != 失败）。"""
    qs = [h["query"] for h in hot if h.get("query")]
    if not qs:
        return []
    now = T.now() if now is None else float(now)
    cut = now - max(0.0, float(since_hours)) * 3600.0
    hot_counts = {
        str(r.get("_id")): int(r.get("n") or 0)
        for r in db["hot_posts"].aggregate([
            {"$match": {"word": {"$in": qs}, "ts": {"$gte": cut}}},
            {"$group": {"_id": "$word", "n": {"$sum": 1}}},
        ])
    }
    post_topics = {
        str(r.get("_id")): int(r.get("n") or 0)
        for r in db["posts"].aggregate([
            {"$match": {"topic": {"$in": qs}}},
            {"$group": {"_id": "$topic", "n": {"$sum": 1}}},
        ])
    }
    verdict_topics = {
        str(r.get("_id")): int(r.get("n") or 0)
        for r in db["verdicts"].aggregate([
            {"$match": {"topic": {"$in": qs}}},
            {"$group": {"_id": "$topic", "n": {"$sum": 1}}},
        ])
    }
    lead_queries = set(str(x) for x in (current_leads or set()))
    for d in db["hot_claim_leads"].find(
            {"lead": True, "generated_at": {"$gte": cut}},
            {"query": 1, "_id": 0}).limit(10000):
        q = str(d.get("query") or "")
        if q:
            lead_queries.add(q)
    return assemble_coverage(hot, hot_counts, post_topics, verdict_topics,
                             lead_queries, selected)


def render_coverage(day: str, docs: list[dict], stats: dict,
                    coverage: list[dict] | None = None) -> str:
    L = ["# 热词说法线索覆盖表｜%s" % day, ""]
    L.append("> 每个选中的热词一行；`dropped` 是未形成线索及原因，不是「没有谣言」。")
    L.append("")
    L.append("- 热词命中 %d 个；选中 %d 个；线索 %d；未形成线索 %d" % (
        int(stats.get("hot_total") or 0), int(stats.get("selected") or 0),
        int(stats.get("leads") or 0), int(stats.get("dropped") or 0)))
    reasons = ", ".join(
        "%s=%d" % (k, v) for k, v in sorted((stats.get("drop_reasons") or {}).items()))
    L.append("- 丢弃原因：%s" % (reasons or "无"))
    if coverage is not None:
        cov = stats.get("coverage") or {}
        L.append("")
        L.append("## 全热词覆盖（P0）")
        L.append("")
        L.append("- 有热帖 %d；进入 posts 议题 %d；进入 verdicts %d；已有 claim 线索 %d；"
                 "**未覆盖 %d**；无热帖 %d" % (
                     int(cov.get("with_hot_posts") or 0),
                     int(cov.get("in_posts") or 0),
                     int(cov.get("in_verdicts") or 0),
                     int(cov.get("claim_leads") or 0),
                     int(cov.get("uncovered") or 0),
                     int(cov.get("no_hot_posts") or 0)))
        L.append("")
        L.append("| 热词 | 最好名次 | 快照 | 热帖 | posts | verdicts | claim | 状态 | 本轮选中 |")
        L.append("|---|---:|---:|---:|---:|---:|---|---|---|")
        for r in coverage:
            L.append("| %s | %s | %d | %d | %d | %d | %s | %s | %s |" % (
                str(r.get("query") or "").replace("|", "｜"),
                r.get("best_rank") if r.get("best_rank") is not None else "-",
                int(r.get("snapshots") or 0), int(r.get("hot_posts_n") or 0),
                int(r.get("posts_n") or 0), int(r.get("verdicts_n") or 0),
                "是" if r.get("claim_lead") else "-",
                r.get("status") or "", "是" if r.get("selected") else "-"))
        L.append("")
        unc = [r for r in coverage if r.get("status") == "uncovered"]
        L.append("## 未覆盖热词（有热帖、但不在 posts/verdicts/claim）")
        L.append("")
        if unc:
            L.append("、".join(str(r.get("query")) for r in unc[:300]))
            if len(unc) > 300:
                L.append("（仅列前 300 个，完整表见上方）")
        else:
            L.append("无")
        L.append("")
    L.append("## 本轮分析结果")
    L.append("")
    L.append("| 热词 | 状态 | 原因 | 帖/账号 | 线索触发 | 报告 |")
    L.append("|---|---|---|---|---|---|")
    for d in docs:
        L.append("| %s | %s | %s | %d/%d | %s | %s |" % (
            str(d.get("query") or "").replace("|", "｜"),
            d.get("status") or "",
            d.get("drop_reason") or "",
            int(d.get("n_posts") or 0), int(d.get("n_uids") or 0),
            ",".join(d.get("lead_reasons") or []) or "-",
            d.get("report_path") or "-"))
    L.append("")
    return "\n".join(L) + "\n"
