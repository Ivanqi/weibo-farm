"""按「在库里的行为量」分层量属性覆盖率。

上一轮报的是「注册时间 3.6%、粉丝数 0.1%」，看着像没补。分层一拆就露馅：

    转发 0 条        80,640 个   覆盖  0.1%
    转发 1 条         1,613 个   覆盖 96.8%
    转发 2~4 条         456 个   覆盖 94.5%
    转发 5~19 条        220 个   覆盖 96.4%
    转发 20+ 条         790 个   覆盖 95.7%

3.6% 是**分母虚高**：8 万多个号只被 @ 过、或只是别人的转发原帖作者，
它们在库里只有一行 uid，没有任何行为。判据全建立在行为上，给它们补属性
也用不上。真正在动的 3,079 个号，属性已经齐了。

用法：
    python -m scripts.probe_attr_coverage
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402

TIERS = ((0, 0, "转发 0 条（只有 id）"), (1, 1, "转发 1 条"),
         (2, 4, "转发 2~4 条"), (5, 19, "转发 5~19 条"),
         (20, 10 ** 9, "转发 20 条以上"))


def main() -> int:
    cfg = load()
    db = GraphDB(cfg.path("data/graph.kuzu"))
    print(f"{db.stats()}\n")

    print(f"{'分层':<22} {'账号数':>8} {'有注册':>8} {'覆盖率':>8} {'有粉丝':>8}")
    tot = reg_tot = 0
    for lo, hi, label in TIERS:
        r = db.q(
            "MATCH (a:Account) "
            "OPTIONAL MATCH (a)-[e:REPOSTED]->(:Post) "
            "WITH a, count(e) AS deg "
            f"WHERE deg >= {lo} AND deg <= {hi} "
            "RETURN count(*) AS n, "
            "       count(CASE WHEN a.first_seen > 0 THEN 1 END) AS reg, "
            "       count(CASE WHEN a.followers > 0 THEN 1 END) AS fol"
        )[0]
        n, reg, fol = int(r[0]), int(r[1]), int(r[2])
        tot += n
        reg_tot += reg
        print(f"{label:<22} {n:>8,} {reg:>8,} {reg / max(n, 1) * 100:>7.1f}% {fol:>8,}")

    print(f"\n合计 {tot:,} 个账号，{reg_tot:,} 个有注册时间 = {reg_tot / max(tot, 1) * 100:.1f}%")

    moved = db.q(
        "MATCH (a:Account)-[e:REPOSTED]->(:Post) "
        "WITH a.uid AS u, count(e) AS deg WHERE deg >= 1 "
        "WITH count(DISTINCT u) AS n RETURN n"
    )[0][0]
    print(f"其中真正动过的（转发 >=1 条）{int(moved):,} 个 = "
          f"{int(moved) / max(tot, 1) * 100:.1f}%")
    print("\n结论：覆盖率的分母是「库里所有 id」，分子是「有行为的 id」。"
          "\n      按「有行为的 id」算，属性覆盖 95%+。剩下的 8 万个补了也用不上。")
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
