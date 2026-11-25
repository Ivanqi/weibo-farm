"""舆情序列的测试。

这个模块的价值全在「别把噪声当警报」上 —— 所以下面每条测的都是
「什么时候**不该**报警」，而不是「什么时候该报警」。
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import opinion as O                                   # noqa: E402


def _pt(at: datetime, n: int = 10, uids: int = 8, new: int = 3) -> dict:
    return {"bucket_at": at, "n_posts": n, "n_uids": uids, "n_new_uids": new}


def test_bucket_floors_to_half_hour():
    """17:47 落在 17:30 那一格 —— 否则「同一格」永远没有历史可比。"""
    ts = datetime(2026, 11, 20, 17, 47, tzinfo=O.CST).timestamp()
    b = O.bucket_of(ts)
    assert (b.hour, b.minute) == (17, 30)
    ts2 = datetime(2026, 11, 20, 17, 30, tzinfo=O.CST).timestamp()
    assert O.bucket_of(ts2).minute == 30


def test_robust_uses_poisson_when_mad_is_zero():
    """基线全是同一个值（常见：全是 0）时 MAD=0，不能除零，也不能返回 0。

    0 → 3 条在「平时一条都没有」的议题上就是异常，z 应该在 2~3 附近。
    """
    z, scale = O._robust(3.0, [0.0] * 10)
    assert scale > 0
    assert 1.5 <= z <= 5.0, z


def test_robust_ignores_single_outlier():
    """历史里有一个 300 的尖峰：均值/标准差会让「真的异常」那一刻 z 只剩 1 左右。"""
    hist = [2.0] * 20 + [300.0]
    z, _ = O._robust(25.0, hist)
    assert z > 3.0, z


def test_z_falls_back_to_global_when_slot_history_is_short():
    """同格历史不足 3 个点时必须退回全局基线，并且标 base=global。

    否则「上周某天 14:00 只有 1 个点」会被当成可靠基线，z 看着漂亮但没意义。
    """
    base = datetime(2026, 11, 20, 9, 0, tzinfo=O.CST)
    # 历史都落在 06:00~08:00，09:00 这一格从来没有过 → 只能退回全局
    pts = [_pt(base - timedelta(days=d, hours=h))
           for d in (6, 5, 4, 3, 2, 1) for h in (1, 2, 3)]
    pts.append(_pt(base, n=40, uids=30, new=25))
    O._attach_z(pts)
    last = pts[-1]
    assert last["base"]["n_posts"] == "global"
    assert last["z"]["n_posts"] is not None


def test_z_uses_slot_baseline_when_enough_history():
    """同一小时同一分钟有 3 天以上历史 → 用同格基线（日内节律被扣掉了）。"""
    base = datetime(2026, 11, 20, 9, 0, tzinfo=O.CST)
    pts = [_pt(base - timedelta(days=d), n=5) for d in (3, 2, 1)]
    pts.append(_pt(base, n=20))
    O._attach_z(pts)
    assert pts[-1]["base"]["n_posts"] == "slot"


def test_gap_detected_only_when_whole_system_was_silent():
    """间隔很长但全库一直有入库 = 这议题没新帖，不是断档。

    只看同一议题的相邻两格分不清这两件事，会让「议题安静」被读成「采集停了」。
    """
    t0 = datetime(2026, 11, 20, 9, 0, tzinfo=O.CST)
    t1 = t0 + timedelta(hours=4)
    pts = [_pt(t0), _pt(t1)]
    mid = [t0 + timedelta(minutes=30 * i) for i in range(1, 8)]
    O._attach_z(pts, act=[t0] + mid + [t1])
    assert pts[1]["gap"] is False
    # 同样的间隔，但中间全库一条都没进 → 断档
    pts2 = [_pt(t0), _pt(t1)]
    O._attach_z(pts2, act=[t0, t1])
    assert pts2[1]["gap"] is True


def test_alarm_needs_enough_posts_and_no_gap():
    """3 条帖的「翻三倍」不报警；断档后的那一格也不报警。"""
    t0 = datetime(2026, 11, 20, 9, 0, tzinfo=O.CST)
    hist = [_pt(t0 - timedelta(days=d), n=3, uids=3, new=2) for d in (4, 3, 2, 1)]
    small = hist + [_pt(t0, n=2, uids=2, new=2)]
    O._attach_z(small)
    assert small[-1]["alarm"] is False, small[-1]

    big = [_pt(t0 - timedelta(days=d), n=3, uids=3, new=2) for d in (4, 3, 2, 1)]
    big += [_pt(t0, n=40, uids=30, new=30)]
    # 给了全库活动（中间每半小时都有别的议题入库）→ 不算断档
    O._attach_z(big, act=[t0 - timedelta(hours=h) for h in range(1, 24)])
    assert big[-1]["alarm"] is True, big[-1]

    # 断档后第一次采集：帖数不够（<GAP_MIN_POSTS）就当补采，不报
    gap = [_pt(t0 - timedelta(days=d), n=3, uids=3, new=2) for d in (4, 3, 2, 1)]
    gap += [_pt(t0, n=5, uids=5, new=5)]
    O._attach_z(gap, act=[])          # 中间全库没有任何入库 = 断档
    assert gap[-1]["gap"] is True
    assert gap[-1]["alarm"] is False, gap[-1]

    # 但断档后一口气进来 40 条、z 又够高，就放行并标 after_gap
    # （我们的采集本来就稀疏，全压掉等于把真信号丢了）
    gap2 = [_pt(t0 - timedelta(days=d), n=3, uids=3, new=2) for d in (4, 3, 2, 1)]
    gap2 += [_pt(t0, n=40, uids=30, new=30)]
    O._attach_z(gap2, act=[])
    assert gap2[-1]["gap"] is True
    assert gap2[-1]["after_gap"] is True and gap2[-1]["alarm"] is True, gap2[-1]


class _FakePosts:
    def __init__(self, rows):
        self.rows = rows

    def find(self, q, proj=None):
        topic = q.get("topic")
        return [r for r in self.rows if topic is None or r.get("topic") == topic]


class _FakeStore:
    def __init__(self, rows):
        self.posts = _FakePosts(rows)
        self.db = None


def test_collect_counts_new_faces_and_shares():
    """新面孔 = 历史上第一次在这个议题下出现；首格全算新号，次格只有新号算。"""
    t0 = datetime(2026, 11, 20, 9, 0, tzinfo=O.CST).timestamp()
    rows = [
        # 同格两条同文 → dup_share 1.0（同文按正文前 60 字算，不看 dup_n）
        {"topic": "测试", "mid": "1", "uid": "a", "fetched_at": t0, "likes": 10,
         "followers": 100, "abstract_hit": True,
         "text": "现在的女权就是没事找事，一天到晚在网上骂人"},
        {"topic": "测试", "mid": "2", "uid": "b", "fetched_at": t0 + 60, "likes": 0,
         "followers": 20, "text": "现在的女权就是没事找事，一天到晚在网上骂人"},
        # 第二格：a 是老面孔，c 是新面孔
        {"topic": "测试", "mid": "3", "uid": "a", "fetched_at": t0 + 1800, "likes": 5,
         "followers": 100, "text": "全女健身房到底能不能开下去，看客流吧"},
        {"topic": "测试", "mid": "4", "uid": "c", "fetched_at": t0 + 1860, "likes": 1,
         "followers": 300, "text": "今天去看了那个全女咖啡店，人还挺多的"},
    ]
    pts = O.collect(_FakeStore(rows), "测试", days=1, with_sentiment=False)
    assert len(pts) == 2, pts
    assert pts[0]["n_posts"] == 2 and pts[0]["n_new_uids"] == 2
    assert pts[0]["new_face_ratio"] == 1.0
    assert pts[0]["abstract_share"] == 0.5
    assert pts[0]["dup_share"] == 1.0
    assert pts[1]["n_posts"] == 2 and pts[1]["n_new_uids"] == 1
    assert pts[1]["new_face_ratio"] == 0.5
    assert pts[1]["followers_median"] == 200


def test_zero_baseline_gives_no_z():
    """历史中位数是 0（多数格子没帖）→ 不给 z，标 thin。

    分母趋零时 z 是除法的幻觉：月经 19:00 17 帖对历史中位 0.5，算出 z=20.9。
    告警读「没基线」比读「涨了 20 倍」诚实。
    """
    t0 = datetime(2026, 11, 20, 9, 0, tzinfo=O.CST)
    hist = [_pt(t0 - timedelta(days=d), n=n, uids=n, new=n)
            for d, n in ((4, 0), (3, 0), (2, 1), (1, 0))]
    pts = hist + [_pt(t0, n=17, uids=17, new=17)]
    O._attach_z(pts)
    last = pts[-1]
    assert last["base"]["n_posts"] == "thin", last
    assert last["z"]["n_posts"] is None, last
    assert last["alarm"] is False, last


def test_sparse_but_nonzero_baseline_still_alarms():
    """中位 3 帖/格（够 MIN_BASE_MEDIAN）→ 真涨到 40 帖仍然要报。"""
    t0 = datetime(2026, 11, 20, 9, 0, tzinfo=O.CST)
    hist = [_pt(t0 - timedelta(days=d), n=3, uids=3, new=2) for d in (4, 3, 2, 1)]
    pts = hist + [_pt(t0, n=40, uids=30, new=30)]
    O._attach_z(pts, act=[t0 - timedelta(hours=h) for h in range(1, 24)])
    assert pts[-1]["base"]["n_posts"] in ("slot", "global"), pts[-1]
    assert pts[-1]["alarm"] is True, pts[-1]
