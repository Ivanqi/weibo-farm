"""锚点（anchor）的最小测试：一条批次判定必须指出「这批号转的是哪一条」。

背景（2026-11-27 留学生卡事故）：卡上三处证据各说一件事 ——
战役写「董明珠谈留学生招聘」、同骨架簇写「南京韩国英烈」、批次证据点开是中剧。
根因是判定只聚合到「话题 × 7 天」，没有主键。修法是把「这批号共同转发的 seed」
记成 anchor，其它证据必须落在它下面。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import cohort as C  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, ok: bool, extra: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name}  {extra}")


def _row(uid: str, seed: str, when: str, text: str = "转发微博") -> dict:
    return {"uid": uid, "seed": seed, "when": when, "text": text,
            "fetched_at": 1795687879.0, "name": "n" + uid[-3:], "followers": 10,
            "likes": 0, "mid": "m" + uid[-3:]}


def test_top_seed() -> None:
    print("\n[top_seed]")
    # 4 个连号、同一条 seed、分钟级
    rows = [_row(str(7879776860 + i), "5369478755388749",
                 "Thu Nov 26 18:1%d:19 +0800 2026" % i) for i in range(8)]
    r = C.batch_signal(rows, min_posts=3, min_coverage=0.0)
    check("命中", bool(r.get("hit")), str(r.get("verdict")))
    check("锚点 = 那条 seed", r.get("top_seed") == "5369478755388749", str(r.get("top_seed")))
    check("锚点号数 = 8", int(r.get("top_seed_n") or 0) == 8, str(r.get("top_seed_n")))


def test_seed_majority() -> None:
    print("\n[seed 多数]")
    rows = []
    for i in range(5):
        rows.append(_row(str(7879776860 + i), "AAA", "Thu Nov 26 18:1%d:19 +0800 2026" % i))
    for i in range(3):
        rows.append(_row(str(7879849890 + i), "BBB", "Thu Nov 26 18:1%d:19 +0800 2026" % i))
    r = C.batch_signal(rows, min_posts=3, min_coverage=0.0)
    check("取被转最多的那条", r.get("top_seed") == "AAA", str(r.get("top_seed")))
    check("号数 = 5", int(r.get("top_seed_n") or 0) == 5, str(r.get("top_seed_n")))


def test_no_seed() -> None:
    print("\n[没有 seed]")
    rows = [_row(str(7879776860 + i), "", "Thu Nov 26 18:1%d:19 +0800 2026" % i)
            for i in range(8)]
    r = C.batch_signal(rows, min_posts=3, min_coverage=0.0)
    check("没有 seed 时锚点为空", not r.get("top_seed"), str(r.get("top_seed")))


if __name__ == "__main__":
    for fn in (test_top_seed, test_seed_majority, test_no_seed):
        fn()
    print(f"\n{'=' * 50}\n通过 {PASS}，失败 {FAIL}")
    sys.exit(1 if FAIL else 0)


def test_account_kind_english_suffix():
    """英文后缀的媒体号（梨视频系那批「XXVideo」）必须算媒体，否则整簇被当成个人号。

    2026-11-28 实测：8 个号 4 分钟同发同一段，其中 5 个是「XXVideo/XX视频」，
    但中文词表认不出英文后缀，簇内媒体占比算成 38% → 判成「疑似投放」。
    """
    from src import account_kind as AK
    assert AK.kind_of("朝九晚五Video") == "media"
    assert AK.kind_of("一手Video") == "media"
    assert AK.kind_of("全球拍视频") == "media"
    # 读书号里有 "Alive"，不能因为曾把 live 当后缀就算媒体
    assert AK.kind_of("一见读书BooksAlive") == "person"
