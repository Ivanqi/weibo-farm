"""`src/triad.py` 的测试：两个号同时 @ 同一个人且说法一样。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import triad as T  # noqa: E402

HTML = ('<a  href="https://m.weibo.cn/search?containerid=231522type%3D1%26q%3D%23X%23">'
        '#话题词#</a> <a href="https://m.weibo.cn/p/index?extparam=%E6%BC%94">@演员甲</a> '
        '某某工厂昨天又爆炸了')


def test_clean_strips_html():
    s = T.clean(HTML)
    assert "<" not in s and "href" not in s, s
    assert "某某工厂昨天又爆炸了" in s, s


def test_clean_empty_when_html_only():
    """只剩标签和 URL 的帖，clean 必须返回空 —— 这也是 scan 里「太短」的来源。"""
    only = ('<a href="https://m.weibo.cn/p/index?extparam=%E6%BC%94">'
            '@演员甲</a><a href="https://x.cn/y">#话题#</a>')
    assert T.clean(only) == ""


def test_ats_of():
    assert T.ats_of(HTML) == ["演员甲"]
    assert T.ats_of("@甲 @乙 @甲") == ["甲", "乙", "甲"]   # ats_of 不去重，去重在 scan 里
    assert "网页链接" not in T.ats_of("@网页链接 转发微博")


def test_is_chain():
    assert T.is_chain("//@某人: 说得对")
    assert T.is_chain("看这个 //@某人: 引用")
    assert not T.is_chain("某某工厂昨天又爆炸了")


def test_overlap_same():
    assert T.overlap(HTML, HTML) == 1.0


def test_overlap_short_in_long():
    """短句整个被长句包含 → 1.0。用 min 不用并集就是为了这个。"""
    a = "某某工厂昨天又爆炸了"
    b = "某某工厂昨天又爆炸了据说还死了人现场照片在这里"
    assert T.overlap(a, b) == 1.0


def test_overlap_unrelated():
    assert T.overlap("某某工厂昨天又爆炸了", "今天天气不错适合出门散步") == 0.0


def test_overlap_empty():
    assert T.overlap("", "任意") == 0.0
    assert T.overlap(HTML, "") == 0.0


def test_scan_hits():
    text = HTML
    t0 = 1_700_000_000
    res = T.scan([("1", text, t0), ("2", text, t0 + 3600)], verified={}, drop_org=False)
    assert len(res.triads) == 1, res.triads
    t = res.triads[0]
    assert t.c == "演员甲"
    assert t.overlap == 1.0
    assert abs(t.gap_h - 1.0) < 0.01


def test_gap_zero_ts():
    """ts=0 是「没时间」，不参与间隔计算。"""
    res = T.scan([("1", HTML, 0), ("2", HTML, 0)], verified={}, drop_org=False)
    assert res.triads and res.triads[0].gap_h == 0.0


def test_scan_same_author_skipped():
    """同一个号发两遍不算三人组 —— 那是 `detail_sync` 的事。"""
    res = T.scan([("1", HTML, 0), ("1", HTML, 60)], verified={}, drop_org=False)
    assert res.triads == []


def test_scan_popular_c_skipped():
    """C 被 20 个号 @ 就没人可疑了 —— 大 V 人人都 @。"""
    posts = [(str(i), HTML, 0) for i in range(20)]
    res = T.scan(posts, verified={}, drop_org=False, c_max=20)
    assert res.triads == []
    assert res.dropped_popular == 20


def test_scan_org_dropped():
    """媒体号被剔掉：实测最大连通块就是 9 个媒体号转同一份通稿。"""
    posts = [("1", HTML, 0), ("2", HTML, 0)]
    res = T.scan(posts, verified={"1": 3, "2": 3}, drop_org=True)
    assert res.triads == []
    assert res.n_org == 2
    res2 = T.scan(posts, verified={"1": 3, "2": 3}, drop_org=False)
    assert len(res2.triads) == 1


def test_scan_chain_dropped():
    chain = "//@某人: 某某工厂昨天又爆炸了真的假的"
    res = T.scan([("1", chain, 0), ("2", chain, 0)], verified={}, drop_org=False)
    assert res.triads == []
    assert res.dropped_chain == 2


def test_scan_short_dropped():
    """剥完只剩几个字的不算 —— 抽奖接龙、超话签到都在这。"""
    short = "@甲 @乙 好"
    res = T.scan([("1", short, 0), ("2", short, 0)], verified={}, drop_org=False)
    assert res.triads == []
    assert res.dropped_short == 2


def test_report_pairs():
    posts = [("1", HTML, 0), ("2", HTML, 0)]
    res = T.scan(posts, verified={}, drop_org=False)
    out = T.report(res, limit=3)
    assert "唯一 (A,B) 对 1" in out, out
    assert "某某工厂昨天又爆炸了" in out, out      # 用 a_body 不是原始 HTML
    assert "href" not in out.split("A:")[-1], out


def main() -> int:
    cases = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    bad = 0
    for fn in cases:
        try:
            fn()
            print(f"  ✓ {fn.__name__}")
        except AssertionError as e:
            bad += 1
            print(f"  ✗ {fn.__name__}  {e}")
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"  ✗ {fn.__name__}  {type(e).__name__}: {e}")
    print(f"\n通过 {len(cases) - bad}，失败 {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
