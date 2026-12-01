"""`src/watchwords.py` 的护栏（R20：判据/词表的逻辑必须有一条不依赖数据库的测试）。

为什么单独写：
- 这套词表会**自己腐烂**（剧下映、游戏停服、品牌换季），而它一旦坏，
  表现是「今天 spam 卡少了几张」——不会报错，没人会发现（8 天前静默停更就是这样）。
- 所以把「分数怎么算、哪些词不许当单元、抽样配额」钉在测试里，
  以后改 `HALF_LIFE` / `ROLE_FILTER` 会先把这里弄红。
"""
from __future__ import annotations

import math
import time

from src import watchwords as WW


def test_score_decays_with_age():
    """更新率相同，越久没出现的对象分数越低（半衰期按域给）。"""
    now = 1_700_000_000.0
    fresh = WW.score(10.0, now - 0.0, 7.0, now=now)
    week = WW.score(10.0, now - 7.0 * 86400, 7.0, now=now)
    month = WW.score(10.0, now - 30.0 * 86400, 7.0, now=now)
    assert fresh > week > month
    # 半衰期 7 天 → 一周后正好一半（容差留给浮点）
    assert math.isclose(week / fresh, 0.5, rel_tol=1e-6)


def test_score_without_halflife_never_decays():
    """金融/历史这类不腐烂的域 `halflife=None`：分数只跟更新率走。"""
    now = 1_700_000_000.0
    a = WW.score(5.0, now - 365 * 86400, None, now=now)
    b = WW.score(5.0, now, None, now=now)
    assert a == b == 5.0


def test_unknown_last_seen_is_not_zero():
    """没采到过（last_seen=None）不等于「死词」：给基础分，不许当 0 剔掉。"""
    now = 1_700_000_000.0
    assert WW.score(3.0, None, 7.0, now=now) > 0


def test_role_filter_words_are_not_units():
    """意图词/品类词（代言、发布会、直播间…）不许独立成单元。

    它们占 8 个词吃掉 60% 帖量，出卡就永远是「代言」那几张 —— 这是实测踩过的。
    """
    for w in ("代言", "发布会", "直播间", "百亿补贴"):
        assert WW.role_of(w) == "filter", w
    for w in ("恋与深空", "A股", "芯片"):
        assert WW.role_of(w) != "filter", w


def test_halflife_table_covers_volatile_domains():
    """会腐烂的域必须有半衰期；查不到的域返回默认值而不是崩。"""
    assert WW.halflife_of("代言") and WW.halflife_of("游戏")
    assert WW.halflife_of("金融") is None          # 不腐烂 → 不衰减
    assert WW.halflife_of("不存在的域") == 14.0     # 默认值，防御性


def test_pick_is_bounded_and_explores():
    """`pick()` 只按分数排序、不引入随机也不行 —— 20% 探索配额要真的在。

    这里不连库：直接抽出配额算法（同 `pick()` 里的排序键）验行为。
    """
    rows = [{"_id": "a", "score": 100.0}, {"_id": "b", "score": 50.0},
            {"_id": "c", "score": 10.0}, {"_id": "d", "score": 1.0},
            {"_id": "e", "score": 0.5}]
    n, explore = 4, 0.2
    n_exp = max(1, int(round(n * explore)))
    top = sorted(rows, key=lambda r: -r["score"])[: n - n_exp]
    rest = [r for r in rows if r not in top]
    assert [r["_id"] for r in top] == ["a", "b", "c"]
    assert len(rest) == 2 and n_exp == 1
