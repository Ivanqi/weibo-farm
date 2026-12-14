"""相关线索的门槛自证：全库分布（R5）。

零请求（只读 monitor.hot_posts）。数字写进 `docs/thresholds.md`「相关线索」一节；
改阈值或改池子口径后重跑，数字变了写回 docs。

    "$PY" -u -m scripts.xevent_audit                 # 账号重合（低粉号）分布
    "$PY" -u -m scripts.xevent_audit --days 7
    "$PY" -u -m scripts.xevent_audit --related       # 相关词条的无关词余弦零分布

口径与 `src/evidence/xevent.py` 一致：低粉池 `xevent.pool()`，事件族 `eventfamily.mine()`，
候选按「观测共享 / 度校正期望」排序（这里要的是分布，所以 shared≥2 起算、不设 lift 门槛）。
`--related` 用同一份 `_corpus`/`_profile`/`_cosine`：随机抽 400 个**不与本族词条共享双字
片段**的无关词，看余弦长什么样（`REL_MIN_COS` 的依据）。
"""
import argparse
import random
import time

from src import eventfamily as EF
from src.evidence import xevent as XE
from src.mongo_store import MongoStore, default_db, default_uri


def _pct(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


def related_zero(db, fams: dict, days: float, *, k: int = 400,
                 seed: int = 0, word: str | None = None) -> int:
    """无关词余弦的零分布（R5）。默认取帖数最多的族 / 或 `word` 所在族。"""
    if word:
        fws = []
        for rows in fams.values():
            if any(str(r.get("word") or "") == word for r in rows):
                fws = [str(r.get("word") or "") for r in rows]
                break
        if not fws:
            fws = [word]
    else:
        rows = max(fams.values(), key=lambda rs: len(rs)) if fams else []
        fws = [str(r.get("word") or "") for r in rows]
    if not fws:
        print("没有事件族，不算相关词零分布")
        return 1
    C = XE._corpus(db, days)
    wp = C["word_posts"]
    fset = set(fws)
    fg: set = set()
    for w in fws:
        fg |= XE._grams(w)
    pool = [w for w, n in wp.items()
            if w not in fset and n >= XE.REL_MIN_POSTS and not (XE._grams(w) & fg)]
    random.Random(seed).shuffle(pool)
    pick = pool[:k]
    from src.coord import _coll
    hp = _coll(db, "hot_posts")
    cut = time.time() - days * 86400.0
    need = sorted(fset | set(pick))
    by_word: dict = {}
    for r in hp.find({"word": {"$in": need}, "when_ts": {"$gte": cut}},
                     {"word": 1, "text": 1, "tags": 1}).batch_size(5000):
        w = str(r.get("word") or "").strip()
        by_word.setdefault(w, []).append(
            (r.get("text") or "") + " " + " ".join(r.get("tags") or []))
    ftexts = [t for w in fws for t in (by_word.get(w) or [])]
    fv = XE._profile(ftexts, C["idf"])
    fn = XE._norm(fv)
    xs: list[float] = []
    for w in pick:
        cv = XE._profile(by_word.get(w) or [], C["idf"])
        cn = XE._norm(cv)
        if cn <= 0:
            continue
        xs.append(XE._cosine(fv, fn, cv, cn))
    xs.sort()
    print("无关词余弦（族 %d 词条 / 抽样 %d / 有效 %d，seed=%d）"
          % (len(fws), len(pick), len(xs), seed))
    print("  p50=%.3f  p90=%.3f  p99=%.3f  max=%.3f"
          % (_pct(xs, 0.5), _pct(xs, 0.9), _pct(xs, 0.99),
             xs[-1] if xs else 0.0))
    print("  >0.05 的 %d 个 · 现行门槛 REL_MIN_COS=%.2f"
          % (sum(1 for x in xs if x > 0.05), XE.REL_MIN_COS))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--days", type=float, default=XE.DAYS)
    ap.add_argument("--min-posts", type=int, default=4)
    ap.add_argument("--related", action="store_true", help="只算相关词条的无关词余弦零分布")
    ap.add_argument("--word", help="--related 时指定以哪个词条的族为基准")
    a = ap.parse_args(argv)
    db = MongoStore(default_uri(), default_db()).db
    if a.related:
        fams = EF.mine(db, a.days, a.min_posts)
        return related_zero(db, fams, a.days, word=a.word)
    P = XE.pool(db, a.days)
    w2u, e_tot, s2 = P["w2u"], P["edges"], P["s2"]
    print("低粉池（%.0f 天）：词条 %s · 账号 %s · 边 %s · S2 %s"
          % (a.days, format(P["n_words"], ","), format(P["n_uids"], ","),
             format(e_tot, ","), format(s2, ",")))
    fams = EF.mine(db, a.days, a.min_posts)
    print("事件族：%d 个" % len(fams))
    lifts: list[float] = []
    shs: list[int] = []
    n_big = 0
    for k, rows in fams.items():
        words = [str(r.get("word") or "") for r in (rows or [])]
        A: set = set()
        for w in words:
            A |= w2u.get(w) or set()
        if len(A) < XE.MIN_A:
            continue
        n_big += 1
        best = None
        for w, us in w2u.items():
            if w in words:
                continue
            nb = len(us)
            if nb < XE.MIN_B:
                continue
            sh = len(A & us)
            if sh < 2:
                continue
            E = XE.expect(len(A), nb, s2, e_tot)
            lift = sh / E if E else 0.0
            if best is None or lift > best[0]:
                best = (lift, sh)
        if best is not None:
            lifts.append(best[0])
            shs.append(best[1])
    print("低粉号 ≥%d 的族：%d 个" % (XE.MIN_A, n_big))
    print("拿到候选（shared≥2 且对方低粉号 ≥%d）的族：%d 个" % (XE.MIN_B, len(lifts)))
    for p in (0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99):
        print("  lift p%02d = %.1f" % (int(p * 100), _pct(lifts, p)))
    for thr in (2, 3, 5, 8, 10, 15, 20):
        print("  lift>=%g 的族：%d" % (thr, sum(1 for x in lifts if x >= thr)))
    for thr in (2, 3, 5, 8):
        print("  最佳候选 shared>=%d 的族：%d" % (thr, sum(1 for x in shs if x >= thr)))
    ship = sum(1 for i in range(len(lifts))
               if shs[i] >= XE.MIN_SHARED and lifts[i] >= XE.MIN_LIFT)
    print("过现行门槛（shared>=%d 且 lift>=%.1f）的族：%d"
          % (XE.MIN_SHARED, XE.MIN_LIFT, ship))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
