"""账号池 → 团伙。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import src.spampool as sp

OK = FAIL = 0


def ck(cond: bool, msg: str) -> None:
    global OK, FAIL
    if cond:
        OK += 1
    else:
        FAIL += 1
        print(f"  ✗ {msg}")


def test_pic_thresholds() -> None:
    # 实测那组：2506 张 / 覆盖 0.84 → 该判
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "index.jsonl"
        lines = []
        # A/B：池 60 张，共享 30 张（cover 0.5）
        for i in range(30):
            lines.append(f'{{"uid":"111","phash":"a{i:03d}","mid":"m"}}')
            lines.append(f'{{"uid":"222","phash":"a{i:03d}","mid":"m"}}')
        for i in range(30):
            lines.append(f'{{"uid":"111","phash":"b{i:03d}","mid":"m"}}')
            lines.append(f'{{"uid":"222","phash":"c{i:03d}","mid":"m"}}')
        # C/D：池 60 张，只共享 2 张（cover 0.03）→ 不该判
        for i in range(2):
            lines.append(f'{{"uid":"333","phash":"x{i:03d}","mid":"m"}}')
            lines.append(f'{{"uid":"444","phash":"x{i:03d}","mid":"m"}}')
        for i in range(58):
            lines.append(f'{{"uid":"333","phash":"y{i:03d}","mid":"m"}}')
            lines.append(f'{{"uid":"444","phash":"z{i:03d}","mid":"m"}}')
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")

        got = sp.pic_pairs(p)
        ck(len(got) == 1, f"只留强的一组，实际 {len(got)}")
        if got:
            ck(got[0].a in ("111", "222") and got[0].b in ("111", "222"),
               f"是 111↔222，实际 {got[0]}")
            ck("共享 30 张" in got[0].why, f"why 里带张数：{got[0].why}")

        # min_pool 让小池塘不参与
        pools = sp.load_pools(p)
        ck(len(pools) == 4, f"读到 4 个号，实际 {len(pools)}")

        # 账号池过滤
        got2 = sp.pic_pairs(p, uids=["333", "444"])
        ck(len(got2) == 0, "只给 333/444 时不该命中 111↔222")


def test_fp_pairs() -> None:
    ps = sp.fp_pairs([["1", "2", "3"]])
    ck(len(ps) == 3, f"3 个号 = 3 条边，实际 {len(ps)}")
    ck(all(p.kind == sp.FP for p in ps), "kind 都是 fp")
    ck(ps[0].weight == round(1.0 + 1.585, 2), f"权重按 log2(3)：{ps[0].weight}")
    ck(sp.fp_pairs([["1"]]) == [], "单号不成边")


def test_merge() -> None:
    pic = [sp.Pair("1", "2", sp.PIC, 2.0, "共享 100 张")]
    fp = [sp.Pair("2", "3", sp.FP, 2.0, "同团")]
    gs = sp.gangs(pic, fp)
    ck(len(gs) == 1, f"两个源连成 1 团，实际 {len(gs)}")
    g = gs[0]
    ck(g.n == 3, f"3 个成员，实际 {g.n}")
    ck(g.kinds == {"pic", "fp"}, f"两个 kind：{g.kinds}")
    ck(g.strong, "交叉源算强证据")
    ck(g.score == round(4.0 / 3, 6) or abs(g.score - 4.0 / 3) < 1e-6,
       f"score = 边权/成员：{g.score}")


def test_strong() -> None:
    only_co = sp.gangs([sp.Pair("1", "2", sp.CO, 0.5, "")])
    ck(only_co and not only_co[0].strong, "只有共转不算强")
    only_pic = sp.gangs([sp.Pair("1", "2", sp.PIC, 2.0, "")])
    ck(only_pic and only_pic[0].strong, "同图单独就算强")


def test_empty() -> None:
    ck(sp.gangs() == [], "没有边")
    ck(sp.gangs([]) == [], "空列表")
    ck(sp.union_groups([]) == [], "union 空")
    ck(sp.report([]) == "没有团。", f"report 空：{sp.report([])}")


def test_report_text() -> None:
    gs = sp.gangs([sp.Pair("1", "2", sp.PIC, 2.0, "共享 30 张")],
                  [sp.Pair("2", "3", sp.FP, 2.0, "同团")])
    s = sp.report(gs)
    ck("1 个团" in s, f"report 含团数：{s}")
    ck("同图" in s and "同批" in s, f"report 含两个源名：{s}")
    ck("强证据" in s, f"report 含强证据计数：{s}")


def main() -> int:
    for fn in (test_pic_thresholds, test_fp_pairs, test_merge, test_strong,
               test_empty, test_report_text):
        print(f"[{fn.__name__}]")
        fn()
    print(f"\n通过 {OK}，失败 {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
