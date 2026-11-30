"""图库池查询：把「这批号在库里一起出现过吗」包成一句话。

`src/spampool.py` 做的是离线全量建团（读 154 万行 jsonl + 91 万条图库边），
放在 L2 里跑不起。这里只做单次查验：拿到一批 uid，问库两个问题。

    ① 这批号之间有共同转发吗（`GraphDB.internal_coact`，一次 MATCH）
    ② 这批号各自在库里转过多少帖（`hot_accounts` 的轻量版）

① 命中就是证据：两人以上在两条以上不同帖子里同时出现，且这些帖子不是同一作者。
   同作者的多条帖子会被滤掉——粉丝围着同一个人转是常态，不是协同。
"""
from __future__ import annotations

from collections import Counter

from . import buckets as BK
from .graphdb import GraphDB
from src import safe

# 共同转发 >= 2 条帖子才算「一起出现过」
MIN_SHARED = 2
# 低于这个数的账号在库里等于没有记录，别让它污染结论
MIN_DEGREE = 2


def degrees(db: GraphDB, uids: list[str]) -> dict[str, int]:
    """每个 uid 在库里转发了多少条不同的帖子。"""
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    if not ids:
        return {}
    q = ("MATCH (a:Account)-[:REPOSTED]->(p:Post) WHERE a.uid IN $ids "
         "RETURN a.uid AS uid, count(DISTINCT p.mid) AS n")
    try:
        r = db.conn.execute(q, {"ids": ids})
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, int] = {}
    while r.has_next():
        u, n = r.get_next()
        out[str(u)] = int(n)
    return out


def author_buckets(db: GraphDB | None, uids: list[str]) -> dict[str, Counter]:
    """每个号**自己发过**的帖落在哪几个事件类型上。uid -> Counter({类型: 帖数})。

    一次查询把所有人的正文拉回来（`p.author_uid IN [...]`），在内存里分桶——
    分桶是纯 Python 的字符串包含判断，比在 Cypher 里写 60 个 `contains` 快得多。

    为什么要这个：`coact_note` 只能说「这两个号一起出现过 N 次」，
    说不出「他们是不是同一批粉丝」。加上类型分布才能补一句「同质」或「跨域」，
    见 `src/buckets.py` 的 `homog_note` / `spread_note`。

    ⚠️ 这份数据里**大部分号自己发的帖是 0**（`normal/` 只灌了「被转发的帖」，
    一个号的原创帖只有它自己是作者时才进库）。所以判「同质/跨域」要走
    `activity_buckets`，那个把「转发过的帖」也算上。
    """
    out: dict[str, Counter] = {}
    if db is None:
        return out
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    if not ids:
        return out
    lit = ", ".join(f"'{u}'" for u in ids)
    try:
        rows = db.q(
            "MATCH (p:Post) WHERE p.author_uid IN [" + lit + "] "
            "AND p.text IS NOT NULL AND p.text <> '' "
            "RETURN p.author_uid AS uid, p.text AS text"
        )
    except Exception:  # noqa: BLE001
        return out
    for uid, text in rows:
        b = BK.bucket_of(str(text))
        if not b:
            continue
        out.setdefault(str(uid), Counter())[b] += 1
    return out


def activity_buckets(db: GraphDB | None, uids: list[str]) -> dict[str, Counter]:
    """每个号**参与过**的帖（自己发的 + 转发别人的）落在哪几个类型上。

    这才是一个人「在关心什么」的实际度量。`author_buckets` 只看原创，
    可这份数据里大号原创极少、转发极多（`@周深_星轨记录仪` 库里 19,427 条边
    全是转发），只看原创会得出「样本不足」。
    """
    out: dict[str, Counter] = {}
    if db is None:
        return out
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    if not ids:
        return out
    lit = ", ".join(f"'{u}'" for u in ids)
    try:
        rows = db.q(
            "MATCH (a:Account)-[:REPOSTED]->(p:Post) "
            "WHERE a.uid IN [" + lit + "] AND p.text IS NOT NULL AND p.text <> '' "
            "RETURN a.uid AS uid, p.text AS text"
        )
    except Exception:  # noqa: BLE001
        return out
    for uid, text in rows:
        b = BK.bucket_of(str(text))
        if not b:
            continue
        out.setdefault(str(uid), Counter())[b] += 1
    return out


CROWD_MIN = 3        # 少于 3 个号不谈形状
CROWD_RATIO = 0.60   # 六成以上落在同一个单类，才算「一个口径的群」


def crowd_note(db: GraphDB | None, uids: list[str]) -> str:
    """这批人整体是什么形状 —— 不给证据，给**读证据的人**一个坐标。

    `coact_note` 回答「谁和谁一起动过」，那是**两两**的；
    这个回答「这批人是不是同一个口径的群」，那是**整体**的。

    实现：先算每个人自己的类型分布，再用 `buckets.single_of` 判他是不是
    单类型号，最后看这批里有多大比例集中在同一个类上。

    为什么需要它：`normal/` 是从明星超话抓的，任何一次共现都可能是粉丝团。
    但如果是**跨源配对采集**进来的那批（`data/source_pair/`），参与者来自
    热搜，形状会散得多——两个数字放在一起才有意义。
    """
    if db is None:
        return ""
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    if len(ids) < CROWD_MIN:
        return ""
    bk = activity_buckets(db, ids)
    if len(bk) < CROWD_MIN:
        return ""
    singles: Counter = Counter()
    for c in bk.values():
        s = BK.single_of(c)
        if s:
            singles[s] += 1
    if not singles:
        return f"人群形状：{len(bk)} 个号里没有一个单类型（都在跨领域转发）"
    top, k = singles.most_common(1)[0]
    if k / len(bk) < CROWD_RATIO:
        return f"人群形状：{len(bk)} 个号里单类型的 {sum(singles.values())} 个，分散在 {len(singles)} 类"
    return (f"人群形状：{len(bk)} 个号里 {k} 个只看「{top}」（{k / len(bk):.0%}）"
            f" —— 这是粉丝团轮廓，不是矩阵")


def coact_note(db: GraphDB | None, uids: list[str],
               min_shared: int = MIN_SHARED, min_degree: int = MIN_DEGREE) -> str:
    """这批号在库里有没有一起出现过。有就返回一句证据，没有返回空串。

    `internal_coact` 返回 [(uid_a, uid_b, 共同帖数)]，已按共同数降序。

    命中时会**额外**附一句类型判断：两边都只在同一个类里 → 「同质」；
    两边各覆盖 ≥3 类且共同 ≥3 类 → 「跨域」。这是目前唯一能把
    「一批粉丝」和「一批矩阵号」分开的维度——两者的共现边上完全同构。
    """
    if db is None:
        return ""
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    if len(ids) < 2:
        return ""
    deg = degrees(db, ids)
    # 库里没记录的号不参与判断（normal 数据集之外的新号永远是 0）
    live = [u for u in ids if deg.get(u, 0) >= min_degree]
    if len(live) < 2:
        return ""
    try:
        pairs = db.internal_coact(live, min_shared=min_shared, limit=5)
    except Exception:  # noqa: BLE001
        return ""
    if not pairs:
        return ""
    a, b, k = pairs[0]
    head = (f"库内共转：{len(live)} 个号里 {len(pairs)} 对在 {k} 条不同帖子上"
            f"同时出现（如 {a} ↔ {b}）")
    try:
        bk = activity_buckets(db, [a, b])
        extra = BK.homog_note(bk.get(a, Counter()), bk.get(b, Counter())) \
            or BK.spread_note(bk.get(a, Counter()), bk.get(b, Counter()))
    except Exception:  # noqa: BLE001
        extra = ""
    return head + ("；" + extra if extra else "")


def report(db: GraphDB, uids: list[str]) -> str:
    """调试用：把度数和成对结果都打出来。"""
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    deg = degrees(db, ids)
    lines = [f"账号 {len(ids)} 个 · 库内有记录 {sum(1 for u in ids if deg.get(u, 0) >= MIN_DEGREE)} 个"]
    for u in sorted(ids, key=lambda x: -deg.get(x, 0))[:10]:
        lines.append(f"  {u}  {deg.get(u, 0)} 帖")
    live = [u for u in ids if deg.get(u, 0) >= MIN_DEGREE]
    if len(live) >= 2:
        for a, b, k in db.internal_coact(live, min_shared=MIN_SHARED, limit=10):
            lines.append(f"  {a} ↔ {b}  共 {k} 帖")
    else:
        lines.append("  （库里记录的号不足 2 个，无法判共转）")
    return "\n".join(lines)


# ── 注册批次：图库里已经有 first_seen，不用再发请求 ──────────────────

# 同一天注册的账号占比超过这个就提示（随机分布下 969 个号落在 845 个日期上，
# 单日最多 1~2 个是常态；实测 4 组 5~6 个营销号同日的，占了 845 个日期里的 4 个）
BATCH_RATIO = 0.30
BATCH_MIN = 3


def birth_ts(db: GraphDB, uids: list[str]) -> dict[str, tuple[float, str, float]]:
    """uid -> (注册时间戳, 昵称, 粉丝数)。库里没有 first_seen 的号不返回。

    与 `birth_days` 的区别只在精度：那个给日期，这个给秒。
    秒级才能看出「同一秒建了 14 个号」—— 按天聚合把这 86,400 倍的信息压成一位。
    """
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    if not ids:
        return {}
    q = ("MATCH (a:Account) WHERE a.uid IN $ids AND a.first_seen > 0 "
         "RETURN a.uid AS uid, a.first_seen AS fs, a.name AS nm, a.followers AS fo")
    try:
        r = db.conn.execute(q, {"ids": ids})
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, tuple[float, str, float]] = {}
    while r.has_next():
        u, fs, nm, fo = r.get_next()
        try:
            out[str(u)] = (float(fs), str(nm or ""), float(fo or 0))
        except Exception as e:
            safe.skip(__file__, e)
            continue
    return out


def birth_days(db: GraphDB, uids: list[str]) -> dict[str, str]:
    """uid -> 注册日期（YYYY-MM-DD）。库里没有 first_seen 的号不返回。"""
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    if not ids:
        return {}
    q = ("MATCH (a:Account) WHERE a.uid IN $ids AND a.first_seen > 0 "
         "RETURN a.uid AS uid, a.first_seen AS fs")
    try:
        r = db.conn.execute(q, {"ids": ids})
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, str] = {}
    while r.has_next():
        u, fs = r.get_next()
        try:
            out[str(u)] = _day(int(fs))
        except Exception as e:
            safe.skip(__file__, e)
            continue
    return out


def _day(ts: int) -> str:
    import datetime as _dt
    return _dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def batch_note(db: GraphDB | None, uids: list[str],
               min_ratio: float = BATCH_RATIO, min_n: int = BATCH_MIN) -> str:
    """这批号的注册时间是否集中在同一天。命中返回一句证据，否则空串。

    零请求——图库里 1,019 个账号的 `first_seen` 已经在 `graph_fill_profile` 灌好了。
    """
    if db is None:
        return ""
    days = birth_days(db, uids)
    if len(days) < min_n:
        return ""
    from collections import Counter
    c = Counter(days.values())
    top_day, top_n = c.most_common(1)[0]
    ratio = top_n / len(days)
    if ratio < min_ratio or top_n < min_n:
        return ""
    names = [u for u, d in days.items() if d == top_day]
    return (f"同批注册：{len(days)} 个号里 {top_n} 个（{ratio*100:.0f}%）"
            f"注册于 {top_day}（如 {', '.join(names[:4])}）")


# ── 共转对的内容形状：是「一起搬运」还是「一起追星」 ──────────────────
#
# 实测 24 对共同转发 >= 20 的账号（`scripts/probe_coact_shape.py`）：
#
#   粉丝对   共享 1,556~16,908 · 共同帖作者 54~737 个 · 作者率 0.024~0.151
#            主作者是明星本人（1537790411 鹿晗 占 64%），但作者总数上百
#   搬运对   共享 1,145 · 共同帖作者 **4** 个 · 作者率 0.003
#            （6416687437 动漫新番社 ↔ 6856585079 漫漫资源社，同图 2,506 张）
#
# 判别点不是「作者集中度」——粉丝对主作者占比同样能到 64%。
# 是**作者总数的绝对量**：只在 4 个内容源之间搬运，和围着一个人转几百个人，是两回事。
SRC_MAX_AUTHOR = 10        # 共同帖作者 <= 10 个
SRC_MIN_SHARED = 100       # 且共同帖 >= 100 条

Q_SHAPE = """
MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account)
WHERE a.uid = $ua AND b.uid = $ub
RETURN p.author_uid AS au, p.ts AS ts
"""

Q_OUT = """
MATCH (a:Account)-[r:REPOSTED]->(p:Post)
WHERE a.uid = $u
RETURN p.mid AS mid, r.ts AS ts
"""


def _day(ts) -> str:
    import datetime as _dt
    try:
        return _dt.datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return ""


def outgoing(db: GraphDB | None, uid: str) -> dict[str, str]:
    """mid -> 日期。这个号什么时候转过什么。"""
    if db is None:
        return {}
    try:
        rows = db.q(Q_OUT, {"u": str(uid)})
    except Exception:  # noqa: BLE001
        return {}
    return {str(m): _day(t) for m, t in rows if t}


def pair_shape(db: GraphDB | None, ua: str, ub: str) -> dict:
    """两个号的共同帖：作者分布 + 时间分布。库外或无共同帖返回空 dict。

    时间部分量的是「共同日期占各自活跃日期的比例」（`day_ratio`）。
    实测 20 对共同转发 >=20 的账号（`scripts/probe_pair_time.py`）：

        粉丝对   A日 971~2436 · B日 971~2104 · 共同日期 361~1649 · 日比 0.376~0.98
        搬运对   6416687437 ↔ 6856585079：A日 182 · B日 140 · 共同日期 **140** · 日比 **1.000**

    搬运对的日比是 1.0（两边只在同一批日期搬同一批源），但粉丝对也能到 0.98。
    **这个维度分不开，只能当描述，不能当判据** —— 所以它只出现在 `detail()` 里，
    不参与 `shape_note()` 的判断。
    """
    if db is None:
        return {}
    try:
        rows = db.q(Q_SHAPE, {"ua": str(ua), "ub": str(ub)})
    except Exception:  # noqa: BLE001
        return {}
    if not rows:
        return {}
    authors = {r[0] for r in rows}
    ts = sorted(float(r[1]) for r in rows if r[1])
    n_cluster = 1 if ts else 0
    for x, y in zip(ts, ts[1:]):
        if y - x > 6 * 3600:
            n_cluster += 1
    top = max(authors, key=lambda a: sum(1 for r in rows if r[0] == a)) if authors else ""
    top_n = sum(1 for r in rows if r[0] == top) if authors else 0

    # 时间分布：共同日期 / 各自活跃日期
    a = outgoing(db, ua)
    b = outgoing(db, ub)
    shared_mids = set(a) & set(b)
    a_days = {d for d in a.values() if d}
    b_days = {d for d in b.values() if d}
    from collections import Counter as _C
    sh_days = _C(a[m] for m in shared_mids)
    base = min(len(a_days), len(b_days)) or 1
    peak_day, peak_n = sh_days.most_common(1)[0] if sh_days else ("", 0)
    return {
        "shared": len(rows),
        "n_author": len(authors),
        "top_author": top,
        "top_share": round(top_n / len(rows), 3),
        "n_cluster": n_cluster,
        "a_days": len(a_days),
        "b_days": len(b_days),
        "shared_days": len(sh_days),
        "day_ratio": round(len(sh_days) / base, 3),
        "peak_day": peak_day,
        "peak_share": round(peak_n / len(shared_mids), 3) if shared_mids else 0.0,
    }


def shape_note(db: GraphDB | None, uids: list[str]) -> str:
    """这批号里最强的一对，共同帖是不是「只在少数几个源之间搬运」。"""
    if db is None:
        return ""
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    if len(ids) < 2:
        return ""
    try:
        pairs = db.internal_coact(ids, min_shared=MIN_SHARED, limit=3)
    except Exception:  # noqa: BLE001
        return ""
    for a, b, _ in pairs:
        s = pair_shape(db, a, b)
        if not s:
            continue
        if s["n_author"] <= SRC_MAX_AUTHOR and s["shared"] >= SRC_MIN_SHARED:
            days = (f"；活动日 {s['a_days']}/{s['b_days']} 天，"
                    f"共同 {s['shared_days']} 天（{s['day_ratio']*100:.0f}%）"
                    if s.get("shared_days") else "")
            return (f"同源搬运：{a} ↔ {b} 共同转发 {s['shared']} 条，"
                    f"但只来自 {s['n_author']} 个作者"
                    f"（{s['top_author']} 占 {s['top_share']*100:.0f}%）{days}")
    return ""


def pool_note(db: GraphDB | None, uids: list[str]) -> str:
    """共转 + 同批 + 同源搬运 + @ 方向 + 人群形状，五条一起看。"""
    parts = [p for p in (coact_note(db, uids), batch_note(db, uids),
                         shape_note(db, uids), mention_note(db, uids),
                         crowd_note(db, uids)) if p]
    return "；".join(parts)


# --------------------------------------------------------------------- @ 方向
#
# `MENTIONED` 表灌了 982,872 条边（`scripts/extract_mentions.py` 从 502 万条
# `text_raw` 抽 `@昵称` 再按昵称表映射回 uid），有向对 121,578 个。
#
# 灌完发现两件事：
#   ① 方向极度不对称 —— 939 个发帖方平均 @ 1,120 次，27,554 个被 @ 方平均 35 次。
#      入度前五都在 2 万次以上（`2060419113` 70,062 次），出度全是 0。
#      这是「一坨号围着几个大 V 转」，不是网络。
#   ② **双向对只有 211 个（0.2%）** —— 用户那条链里的「互撕」在这份数据里不存在，
#      因为 `normal/` 是明星超话的抓取，不是争议现场。
#
# 所以这里只做描述，不判定：告诉人「这批号里有人被集中 @」或「出度全砸在一个人身上」。

Q_MENTION_IN = """
MATCH (a:Account)-[r:MENTIONED]->(b:Account)
WHERE b.uid = $u
RETURN count(*) AS n
"""

Q_MENTION_OUT = """
MATCH (a:Account)-[r:MENTIONED]->(b:Account)
WHERE a.uid = $u
RETURN count(*) AS n
"""

Q_MENTION_TO = """
MATCH (a:Account)-[r:MENTIONED]->(b:Account)
WHERE a.uid = $u
RETURN b.uid AS to, count(*) AS n
ORDER BY n DESC
LIMIT 3
"""

# 星形判据：出度前 3 个目标占 >= 一半。
#
# 实测（`scripts/probe_mention_graph.py` 的原始数据）：
#   2835724503 段子楼       出 39,934 · 前3占  12.6%   分散 @ 路人
#   1878335471 新浪综艺      出 29,019 · 前3占   4.0%   最分散
#   6466290670 周深_星轨记录仪 出 27,713 · 前3占  63.9%   集中
#   7731943888 爱毅满满0411   出 23,020 · 前3占  89.2%   星形（16,988 次指向 2060419113）
#   3171949584 胖瓶酸奶酱     出 16,157 · 前3占  43.0%   中等
#
# 50% 这条线把「星形」和「分散」分在 43% / 64% 之间。
STAR_SHARE = 0.5


def mention_deg(db: GraphDB | None, uid: str) -> tuple[int, int]:
    """(出度, 入度)。库外返回 (0, 0)。"""
    if db is None:
        return 0, 0
    try:
        out = db.q(Q_MENTION_OUT, {"u": str(uid)})
        inn = db.q(Q_MENTION_IN, {"u": str(uid)})
    except Exception:  # noqa: BLE001
        return 0, 0
    return (int(out[0][0]) if out else 0), (int(inn[0][0]) if inn else 0)


def mention_note(db: GraphDB | None, uids: list[str]) -> str:
    """这批号在 @ 图里的形状：被集中 @，还是出度大部分砸在一个人身上。"""
    if db is None:
        return ""
    ids = [str(u) for u in uids if u and str(u).isdigit()]
    if not ids:
        return ""
    notes = []
    for u in ids[:8]:
        out, inn = mention_deg(db, u)
        if inn >= 50 and out * 10 < inn:
            notes.append(f"{u} 被 @ {inn} 次、自己 @ 人 {out} 次（向心）")
            continue
        if out < 50:
            continue
        try:
            tops = db.q(Q_MENTION_TO, {"u": u})
        except Exception:  # noqa: BLE001
            tops = []
        if not tops:
            continue
        to, n = str(tops[0][0]), int(tops[0][1])
        top3 = sum(int(r[1]) for r in tops)
        share = top3 / max(out, 1)
        if share >= STAR_SHARE:
            notes.append(f"{u} @ 了 {out} 次，前 3 个目标占 {share*100:.0f}%"
                         f"（{n} 次指向 {to}）")
    return "；".join(notes[:3])


# ── 属性回写 ─────────────────────────────────────────────────────────────
# 图库 83,717 个账号里只有 3,031 个有注册时间（3.6%）、83 个有粉丝数（0.1%）。
# 根因不是抓不到，是 `normal/` 的 `retweeted_status.user` 只有 19 个字段——
# 没有 followers_count、没有 created_at。那些属性必须走 `profile/detail`
# 一个个拉，所以每一份拉到的都该落回库，下次就不用再拉。

FIELDS_UPDATE = "a.name = $n, a.region = $g, a.client = $c"


def save_sigs(db: GraphDB | None, sigs) -> int:
    """把账号属性写回图库，返回更新条数。

    接受任何有 `uid/reg_ts/region/client/name/followers` 属性的对象
    （`fingerprint.AccountSig`、`profile.Profile` 都行），不 import 它们，
    免得 `fingerprint -> graphpool -> fingerprint` 成环。

    Kùzu 的 `SET` 三个坑都在这儿躲开：
      ① 数字参数会被推成弱类型（首次 `{"t":60}` 钉成 INT8），epoch 秒数
         进去抛 `Overflow exception` → 数字一律内联，字符串才走参数
      ② `ON MATCH SET` 会把没提到的字段写成默认值 → 先 MATCH 探存在
      ③ 号不在库里就跳过，**不 CREATE**——L2 只补属性，不建空壳
    """
    if db is None or not sigs:
        return 0
    ok = 0
    for s in sigs or []:
        uid = str(getattr(s, "uid", "") or "")
        if not uid.isdigit():
            continue
        reg = int(getattr(s, "reg_ts", 0) or 0)
        fol = int(getattr(s, "followers", 0) or 0)
        name = str(getattr(s, "name", "") or "").replace('"', "'")[:40]
        region = str(getattr(s, "region", "") or "")
        client = str(getattr(s, "client", "") or "")
        region = "" if region in ("-", "None") else region
        client = "" if client in ("-", "None") else client
        if not any((reg, fol, name, region, client)):
            continue
        try:
            cur = db.conn.execute("MATCH (a:Account {uid: $u}) RETURN a.uid", {"u": uid})
            if not cur.has_next():
                continue
            # 只写拿到的字段：0 / 空串不覆盖已有的值
            sets = []
            params = {"u": uid}
            if name:
                sets.append("a.name = $n")
                params["n"] = name
            if region:
                sets.append("a.region = $g")
                params["g"] = region
            if client:
                sets.append("a.client = $c")
                params["c"] = client
            if fol:
                sets.append(f"a.followers = {fol}")
            if reg:
                sets.append(f"a.first_seen = {reg}")
            if not sets:
                continue
            db.conn.execute(f"MATCH (a:Account {{uid: $u}}) SET {', '.join(sets)}", params)
            ok += 1
        except Exception as e:
            safe.skip(__file__, e)
            continue
    return ok


def coverage(db: GraphDB | None) -> dict[str, tuple[int, int]]:
    """图库账号属性的覆盖率：`{字段: (有值的数, 总数)}`。"""
    if db is None:
        return {}
    try:
        r = db.q(
            "MATCH (a:Account) RETURN count(*) AS n,"
            " count(CASE WHEN a.first_seen > 0 THEN 1 END),"
            " count(CASE WHEN a.region IS NOT NULL AND a.region <> '' THEN 1 END),"
            " count(CASE WHEN a.name IS NOT NULL AND a.name <> '' THEN 1 END),"
            " count(CASE WHEN a.followers > 0 THEN 1 END),"
            " count(CASE WHEN a.verified_type >= 0 THEN 1 END)"
        )[0]
    except Exception:  # noqa: BLE001
        return {}
    tot = int(r[0] or 0)
    keys = ("注册时间", "属地", "昵称", "粉丝数", "认证类型")
    return {k: (int(v or 0), tot) for k, v in zip(keys, r[1:])}
