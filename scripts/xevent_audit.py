"""跨事件账号线索的门槛自证：全库分布（R5）。

零请求（只读 monitor.hot_posts）。数字写进 `docs/thresholds.md`「跨事件账号线索」一节；
改阈值或改池子口径后重跑，数字变了写回 docs。

    "$PY" -u -m scripts.xevent_audit
    "$PY" -u -m scripts.xevent_audit --days 7

口径与 `src/evidence/xevent.py` 一致：低粉池 `xevent.pool()`，事件族 `eventfamily.mine()`，
候选按「观测共享 / 度校正期望」排序（这里要的是分布，所以 shared≥2 起算、不设 lift 门槛）。
"""
import argparse

from src import eventfamily as EF
from src.evidence import xevent as XE
from src.mongo_store import MongoStore, default_db, default_uri


def _pct(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--days", type=float, default=XE.DAYS)
    ap.add_argument("--min-posts", type=int, default=4)
    a = ap.parse_args(argv)
    db = MongoStore(default_uri(), default_db()).db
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
