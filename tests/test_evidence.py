"""证据卡包的边界：dbref 解包、卡头卡尾、哈希、词表。

为什么要钉这几条（2026-11-23 的真事故）：
monitor 手里拿的是 `MongoStore`，而证据包内部写的是 `db["posts"]`。收敛成包那天
卡片静默失败了两小时，日志只有一行「证据卡生成失败 TypeError: 'MongoStore'
object is not subscriptable」——线上没人看日志尾部，等于断了一条对外交付线。
"""

import datetime
import hashlib

from src.evidence import card as C
from src.evidence import verdicts as V


class _FakeColl:
    def __init__(self, rows=None):
        self.rows = rows or []

    def find(self, q, proj=None):
        return self.rows


class _FakeDB:
    def __init__(self, rows=None):
        self._c = _FakeColl(rows)

    def __getitem__(self, name):
        return self._c


class _FakeStore:
    """形状和 MongoStore 一样：有 .db，自己不可下标。"""

    def __init__(self, rows=None):
        self.db = _FakeDB(rows)


def test_dbref_accepts_store_and_database():
    db = _FakeDB()
    assert C.dbref(db) is db
    assert C.dbref(_FakeStore()) is not db


def test_post_hash_is_stable_and_order_free():
    rows = [
        {"mid": "2", "uid": "u2", "likes": 1, "reposts": 0, "comments": 3, "followers": 10},
        {"mid": "1", "uid": "u1", "likes": 9, "reposts": 2, "comments": 0, "followers": 20},
    ]
    h1 = C.post_hash(_FakeStore(rows), ["1", "2"], extra="x")
    h2 = C.post_hash(_FakeStore(list(reversed(rows))), ["1", "2"], extra="x")
    assert h1 == h2 and len(h1) == 16
    # 内容变了，指纹必须变（卡片引用的数字被人核对时能对不上号）
    rows2 = [dict(r) for r in rows]
    rows2[0]["likes"] = 999
    assert C.post_hash(_FakeStore(rows2), ["1", "2"], extra="x") != h1


def test_post_hash_empty_mentions_extra():
    h = C.post_hash(None, [], extra="彩礼")
    assert h == hashlib.sha1("empty:彩礼".encode("utf-8")).hexdigest()[:16]


def test_card_header_carries_verdict_and_caveat():
    card = C.Card(kind="subject", subject="彩礼", verdict="自动化搬运矩阵", scale="3 号 · 0.07 小时")
    head = card.header()
    # 判决词 2026-12-06 改过名（「自动化搬运矩阵」→「同步行为·搬运…」）；
    # 头部应印归一后的标准标签，旧词只作为别名能查到同一份解释
    assert "彩礼" in head and V.label("自动化搬运矩阵") in head
    assert V.caveat("matrix")[:6] in head          # 头部必须写清「最容易被反驳的点」
    assert "3 号" in head


def test_verdict_vocabulary_normalizes_old_text():
    assert V.normalize("疑似跨帖号协同") in V.V
    assert V.normalize("自动化搬运矩阵") == "matrix"
    assert V.normalize("完全不认识的结论") == "none"
    assert V.label("matrix") == V.V["matrix"][0]


def test_slug_keeps_chinese_and_drops_punct():
    s = C._slug("彩礼（含转发链）·3 号")
    assert "彩礼" in s and "3" in s and "（" not in s and " " not in s
