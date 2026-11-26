"""词条卡候选的领域轮转 + buckets 的词级分类（2026-11-26）。

起因：用户问「为什么没看到时政/经济/金融/文化/历史的水军卡」。
根因有三层，这三条测试各钉一层：
1. `buckets.BUCKETS` 里本来没有经济/金融/文化/历史四个域 → 全落「其他」；
2. `bucket_of` 有 6 字下限，而热搜词只有 4~6 字 → 连时政词都归不了类；
3. 候选入口要求「小号率 ≥50% **且** 零赞率 ≥80%」，时政词天然过不了 → 进不了池。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.buckets import bucket_of          # noqa: E402
from scripts import evidence_words as EW   # noqa: E402


class _Cur:
    def __init__(self, rows):
        self._rows = rows

    def find(self, *a, **k):
        return iter(self._rows)


class _DB:
    def __init__(self, rows):
        self._rows = rows

    def __getitem__(self, name):
        return _Cur(self._rows)


def _row(word, low_fan=0.0, zero_like=0.0, shill=False, n=10):
    return {"meta": {"word": word}, "low_fan": low_fan, "zero_like": zero_like,
            "shill_hit": shill, "shill_accounts": 0, "n_posts": n, "at": 0}


def test_bucket_word_level():
    # 热搜词短于 6 字也必须能分类（`min_len=2`）；默认按帖仍是 6 字门槛
    assert bucket_of("陈吉宁被查", min_len=2) == "时政"
    assert bucket_of("陈吉宁被查") == ""
    assert bucket_of("股市暴涨", min_len=2) == "金融"
    assert bucket_of("非遗里的中国", min_len=2) == "文化"


def test_soft_domain_enters_pool():
    # 时政词小号率 0、零赞 50%：老口径进不来，新口径靠 SOFT_DOMAINS 入池
    rows = [_row("朝鲜驱逐瑞士外交办事处代表", low_fan=0.0, zero_like=0.5, n=10)]
    got = EW.candidates(_DB(rows), 24, 3)
    assert [c["word"] for c in got] == ["朝鲜驱逐瑞士外交办事处代表"]
    # 帖数不够（< SOFT_MIN_POSTS）时仍不进池，避免为一条帖出卡
    rows2 = [_row("朝鲜驱逐瑞士外交办事处代表", low_fan=0.0, zero_like=0.5, n=2)]
    assert EW.candidates(_DB(rows2), 24, 3) == []


def test_domain_rotation():
    # 娱乐词分数最高，但不能独占名额：每个域先出一个
    rows = [
        _row("肖战参加小城良方研讨会路透", low_fan=0.9, zero_like=0.9, shill=True),
        _row("我开会遇到肖战就这样", low_fan=1.0, zero_like=0.9, shill=True),
        _row("一张网背后的中国经济底气", low_fan=0.0, zero_like=0.9, shill=True),
        _row("陈吉宁被查", low_fan=0.0, zero_like=0.0, n=10),
    ]
    got = EW.candidates(_DB(rows), 24, 3)
    doms = [c["domain"] for c in got]
    assert "经济" in doms and "时政" in doms, doms
    assert len(got) == 3
