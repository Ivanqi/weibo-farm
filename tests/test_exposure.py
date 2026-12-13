"""曝光强度（§1）的口径（2026-12-12）。

这一节的问题都不是「算错」，而是**拿错口径去比**：
  1. 卡上写「每 5 分钟一张」—— 5 分钟是抓帖节奏，拍榜是 15 分钟（实测中位 18.7 分钟）；
  2. 「在榜时间」首末相接，中间掉榜的空档被算成在榜；
  3. 仍在榜的词条时长被右截断，却拿去和已经走完生命的词条比中位数；
  4. 拿本词的**中位位次**去比别人家的**最好位次**。
这里把四条都钉住，防止以后再退回去。
"""
import time

from src.evidence import impact as IM

T0 = time.time() - 4 * 3600.0      # 贴近此刻：rank_curve 只取近 48 小时
GAP = 1140.0          # 19 分钟


class _Coll:
    """够用的假集合：`find` 按 word 过滤，`aggregate` 只支持本模块两种分组。"""

    def __init__(self, rows):
        self.rows = rows

    def find(self, q, proj=None):
        return [r for r in self.rows if r.get("word") == q.get("word")
                and r.get("ts", 0) >= q["ts"]["$gte"]]

    def aggregate(self, pipe):
        group = pipe[1]["$group"]
        key = group["_id"]
        buckets = {}
        for r in self.rows:
            k = r["ts"] if key == "$ts" else r["word"]
            buckets.setdefault(k, []).append(r)
        out = []
        for k, rs in buckets.items():
            if key == "$ts":
                out.append({"_id": k, "n": len(rs)})
            else:
                out.append({"_id": k, "ranks": [r["rank"] for r in rs],
                            "t0": min(r["ts"] for r in rs),
                            "t1": max(r["ts"] for r in rs), "n": len(rs)})
        return sorted(out, key=lambda x: x["_id"])


class _DB:
    def __init__(self, rows):
        self.coll = _Coll(rows)

    def __getitem__(self, _name):
        return self.coll


def _rows(word="词条", ts0=T0, ranks=(40, 30, 20, 10, 8), gap=GAP):
    return [{"word": word, "ts": ts0 + i * gap, "rank": r, "board": "realtimehot"}
            for i, r in enumerate(ranks)]


def _with_grid(rows, extra_words=6):
    """补一批同期词条，让 grid 与参照池都有东西。"""
    out = list(rows)
    for i in range(extra_words):
        for j in range(8):
            out.append({"word": "别家%d" % i, "ts": rows[0]["ts"] + j * GAP,
                        "rank": 20 + i, "board": "realtimehot"})
    return out


def _run(rows, word="词条"):
    """临时替换 `dbref`，跑完立刻还原 —— 假 collection 泄漏到别的用例里会制造假绿。"""
    _orig = IM.dbref
    IM.dbref = lambda _db: _DB(rows)
    try:
        db = _DB(rows)
        c = IM.rank_curve(db, word, 48)
        return c, IM.refs(db, c, 48)
    finally:
        IM.dbref = _orig


def test_snapshot_gap_is_measured_not_assumed():
    """拍榜节奏取实测中位，不是写死的 5 分钟。"""
    c, _ = _run(_with_grid(_rows()))
    assert c["gap_min"] == 19.0, c["gap_min"]


def test_drop_splits_into_two_segments():
    """中间断档超过 2.5 个拍榜周期就切成两段，不能合并成「一直在榜」。"""
    rows = _rows(ranks=(40, 30, 20))
    rows += [{"word": "词条", "ts": T0 + 7200.0 + i * GAP, "rank": 15,
              "board": "realtimehot"} for i in range(3)]
    c, _ = _run(_with_grid(rows))
    assert c["n_seg"] == 2, c["segs"]


def test_presence_is_own_snapshots_over_grid():
    """在榜率 = 自己出现张数 / 窗口内总张数（不是「小时数/小时数」）。"""
    c, _ = _run(_with_grid(_rows()))
    assert c["n"] == 5
    assert abs(c["presence"] - 5.0 / 8.0) < 1e-6, c["presence"]


def test_on_board_flag_marks_censoring():
    """最后一帧就是最近一张快照 → 在榜（时长被截断）；差得远 → 已掉榜。"""
    full = _rows(ranks=(40, 30, 25, 20, 15, 10, 8, 6))   # 覆盖整条网格 → 仍在线
    c1, _ = _run(_with_grid(full))
    assert c1["on_board"] is True, (c1["t1"], c1["asof"])
    stale = [dict(r, ts=r["ts"] - 3600.0) for r in _rows()]
    grid = [{"word": "别家%d" % i, "ts": T0 + 3 * GAP + j * GAP, "rank": 9,
             "board": "realtimehot"} for i in range(8) for j in range(1)]
    c2, _ = _run(stale + grid)
    assert c2["on_board"] is False, (c2["t1"], c2["asof"])


def test_cohort_compares_same_age_not_best_rank():
    """同龄池按「首次被拍到距今」分桶：早上榜的旧词条不能被拉进来当参照。"""
    rows = _rows(ranks=(40, 30, 20, 10, 8))
    _c1, r1 = _run(_with_grid(rows))
    old_word = [{"word": "十小时前的", "ts": T0 - 10 * 3600.0 + i * GAP,
                 "rank": 2, "board": "realtimehot"} for i in range(3)]
    _c2, r2 = _run(_with_grid(rows + old_word))
    assert r1.get("coh_n"), r1
    assert r2["coh_n"] == r1["coh_n"], (r1["coh_n"], r2["coh_n"])


def test_single_snapshot_prints_not_computable_instead_of_zero():
    """只被拍到 1 张时，跨度/爬升/段数一律「不可算」。

    2026-12-13 用户的原话：「观察窗 15:48 → 15:48 是不是有问题」。那一版把
    `t1-t0=0`、`ascend_min=0`、`n_seg=1`、`span=0.0 小时` 直接印成读数，
    读者只能理解成「它只存在了一瞬间」—— 事实是我们只看了它一眼。
    """
    rows = _rows(ranks=(9,))                     # 只有 1 张快照
    _orig = IM.dbref
    IM.dbref = lambda _db: _DB(_with_grid(rows, extra_words=6))
    try:
        out = IM.render(None, "词条", [], hours=48, skip_ben=True)
    finally:
        IM.dbref = _orig
    assert "只被拍到 **1 张**" in out, out[:600]
    assert out.count("不可算") >= 3, out[:1200]
    # 两个窗口必须分开说：它自己几张 vs 同期共拍几张
    assert "我们看它的频率" in out
    assert "0.0 小时" not in out.split("### 位置")[1].split("### 参照")[0]


def test_first_post_judgement_is_shared_with_timeline():
    """「这条帖是不是在说这件事」只许一处实现（R4）。

    曝光段要说「帖子早于上榜」，首发时序要剔除借标签的帖 —— 两份实现会让同一张卡上
    两个「最早一条」差 18 小时（2026-12-13 实测：12-12 21:15 vs 12-13 10:00）。
    """
    from src.evidence import about
    from src.evidence.sources import buzz
    assert buzz._own_about is about.own_about
    w = "医保惠民政策落地见效"
    assert about.own_about(w, "#医保惠民政策落地见效# 医保惠民政策落地见效，生育保险覆盖面扩大") is True
    assert about.own_about(w, "#医保惠民政策落地见效# 今天股市又跌了") is False
