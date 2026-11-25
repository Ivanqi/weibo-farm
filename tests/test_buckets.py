"""`src/buckets.py` 的测试。

重点不在「分得准不准」（词表分类本来就有错），在**两个不该成立的判据不能成立**：
1. 偶尔转了一条娱乐帖的博主，不能因为「90% 在娱乐」被判成粉丝团 —— 样本量门槛
2. 两边各覆盖 3 个类但**没有交集**的，不能算「跨域重合」
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import buckets as B  # noqa: E402

FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global N
    N += 1
    if not cond:
        FAILS.append(f"{name} {detail}")


# ---------------------------------------------------------------- bucket_of
def test_bucket_entertainment() -> None:
    check("娱乐·超话", B.bucket_of("周深超话签到，今天也要打榜应援") == "娱乐")
    check("娱乐·剧集", B.bucket_of("这部剧杀青了，番位争议很大") == "娱乐")


def test_bucket_politics() -> None:
    check("时政·外交", B.bucket_of("外交部回应：坚决捍卫国家主权和领土完整") == "时政")


def test_bucket_people_livelihood() -> None:
    check("民生·医院", B.bucket_of("医院回应：患者已脱离生命危险，警方介入调查") == "民生")


def test_bucket_business() -> None:
    check("商业·发售", B.bucket_of("新款首发预售，旗舰店专柜同步上新") == "商业")


def test_bucket_tech() -> None:
    check("科技·芯片", B.bucket_of("国产芯片突破，大模型算力再翻倍") == "科技")


def test_bucket_military() -> None:
    check("军事·演习", B.bucket_of("解放军在东南沿海举行军演，航母编队参与") == "军事")


def test_bucket_too_short() -> None:
    check("太短不归类", B.bucket_of("转发微博") == "")
    check("空串", B.bucket_of("") == "")


def test_bucket_no_hit() -> None:
    # 一个词都不中，必须返回空串而不是硬塞进某个类
    got = B.bucket_of("今天天气不错，出去走了走，看到了几只鸟")
    check("不命中返回空", got == "", f"got={got!r}")


def test_bucket_takes_most_hits() -> None:
    # 娱乐词 4 个 / 科技词 1 个 → 归娱乐
    t = "超话 打榜 应援 演唱会 芯片"
    check("多命中取最多", B.bucket_of(t) == "娱乐", f"got={B.bucket_of(t)!r}")


# ---------------------------------------------------------------- single_of
def test_single_hit() -> None:
    c = Counter({"娱乐": 89, "民生": 11})
    check("89% + 8.1 倍", B.single_of(c) == "娱乐", f"got={B.single_of(c)!r}")


def test_single_ratio_too_low() -> None:
    # 55% 不够：占比门槛 70%
    c = Counter({"商业": 55, "时政": 30, "民生": 15})
    check("55% 不算单类", B.single_of(c) == "", f"got={B.single_of(c)!r}")


def test_single_gap_too_small() -> None:
    # 占比 75% 过了门槛，但次位 25% → 只有 3 倍，没到 4 倍
    c = Counter({"商业": 75, "时政": 25})
    check("3 倍不算单类", B.single_of(c) == "", f"got={B.single_of(c)!r}")


def test_single_gap_just_enough() -> None:
    c = Counter({"商业": 80, "时政": 20})
    check("4 倍算单类", B.single_of(c) == "商业", f"got={B.single_of(c)!r}")


def test_single_min_posts() -> None:
    # 4 条帖全在娱乐 —— 占比 100% 但样本太小，不能判
    c = Counter({"娱乐": 4})
    check("样本太小不判", B.single_of(c) == "", f"got={B.single_of(c)!r}")


def test_single_empty() -> None:
    check("空 Counter", B.single_of(Counter()) == "")


# ---------------------------------------------------------------- homog_note
def test_homog_true() -> None:
    a = Counter({"娱乐": 100})
    b = Counter({"娱乐": 80, "民生": 2})
    note = B.homog_note(a, b)
    check("同质成立", note.startswith("同质"), f"got={note!r}")


def test_homog_different_bucket() -> None:
    a = Counter({"娱乐": 100})
    b = Counter({"时政": 50})
    check("不同类不算同质", B.homog_note(a, b) == "")


def test_homog_one_side_spread() -> None:
    a = Counter({"娱乐": 100})
    b = Counter({"娱乐": 40, "民生": 30, "科技": 30})
    check("一边跨类就不算同质", B.homog_note(a, b) == "")


def test_homog_small_sample() -> None:
    a = Counter({"娱乐": 2})
    b = Counter({"娱乐": 2})
    check("样本太小不同质", B.homog_note(a, b) == "")


# ---------------------------------------------------------------- spread_note
def test_spread_true() -> None:
    a = Counter({"娱乐": 10, "时政": 5, "民生": 5})
    b = Counter({"娱乐": 8, "时政": 3, "民生": 4})
    note = B.spread_note(a, b)
    check("跨域成立", note.startswith("跨域"), f"got={note!r}")
    check("跨域报 3 个共同类", "共同覆盖 3 个" in note, note)


def test_spread_no_intersection() -> None:
    a = Counter({"娱乐": 10, "时政": 5, "民生": 5})
    b = Counter({"科技": 8, "商业": 3, "军事": 4})
    check("无交集不算跨域", B.spread_note(a, b) == "")


def test_spread_too_narrow() -> None:
    a = Counter({"娱乐": 10, "时政": 5})
    b = Counter({"娱乐": 8, "时政": 3, "科技": 4})
    check("一边不足 3 类不算跨域", B.spread_note(a, b) == "")


def test_vec_of_normalized():
    v = B.vec_of(Counter({"娱乐": 8, "民生": 2}))
    assert abs(sum(v.values()) - 1.0) < 1e-9
    assert abs(v["娱乐"] - 0.8) < 1e-9
    assert v["军事"] == 0


def test_vec_of_empty():
    assert B.vec_of(Counter()) == {}


def test_cosine_identical():
    a = Counter({"娱乐": 9, "民生": 1})
    assert abs(B.cosine(B.vec_of(a), B.vec_of(a)) - 1.0) < 1e-9


def test_cosine_orthogonal():
    a = B.vec_of(Counter({"娱乐": 10}))
    b = B.vec_of(Counter({"军事": 10}))
    assert B.cosine(a, b) == 0.0


def test_cosine_empty():
    assert B.cosine({}, B.vec_of(Counter({"娱乐": 3}))) == 0.0


def test_vec_note_skewed_data_always_hits():
    # 这份数据的类型分布极度偏斜（62.8% 娱乐），两个毫不相干的号余弦也有 0.83
    # 所以 vec_note 在 0.90 阈值下对任意两个高活跃号都会命中 —— 这是记录在案的行为
    a = Counter({"娱乐": 60, "民生": 20, "科技": 20})
    b = Counter({"娱乐": 62, "民生": 18, "科技": 20})
    assert B.vec_note(a, b), "偏斜数据下应当命中（这正是它不可用的原因）"


def test_vec_note_small_sample():
    assert B.vec_note(Counter({"娱乐": 5}), Counter({"娱乐": 5})) == ""


def main() -> None:
    for fn in (
        test_bucket_entertainment, test_bucket_politics, test_bucket_people_livelihood,
        test_bucket_business, test_bucket_tech, test_bucket_military,
        test_bucket_too_short, test_bucket_no_hit, test_bucket_takes_most_hits,
        test_single_hit, test_single_ratio_too_low, test_single_gap_too_small,
        test_single_gap_just_enough, test_single_min_posts, test_single_empty,
        test_homog_true, test_homog_different_bucket, test_homog_one_side_spread,
        test_homog_small_sample,
        test_spread_true, test_spread_no_intersection, test_spread_too_narrow,
        test_vec_of_normalized, test_vec_of_empty, test_cosine_identical,
        test_cosine_orthogonal, test_cosine_empty, test_vec_note_skewed_data_always_hits,
        test_vec_note_small_sample,
    ):
        fn()
    if FAILS:
        print(f"[buckets] 通过 {N - len(FAILS)}，失败 {len(FAILS)}")
        for f in FAILS:
            print("  ✗", f)
        sys.exit(1)
    print(f"[buckets] 通过 {N}，失败 0")


if __name__ == "__main__":
    main()
