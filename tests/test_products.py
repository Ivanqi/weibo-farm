"""商品维度抽词与分组（券帖按「同一款商品」重排）。"""

from src import products as PD


def test_extract_quoted_and_suffix():
    t = "淘工厂【花王乐而雅 卫生巾组合】任选3件，领券后56元"
    got = PD.extract(t)
    assert any("乐而雅" in x or "花王" in x for x in got), got


def test_extract_latin_brand():
    assert "Columbia" in PD.extract("Columbia 冬季卫衣 5 折")


def test_extract_skips_stopwords():
    got = PD.extract("今天这个价格真的可以")
    assert all(x not in ("今天", "这个", "价格", "真的", "可以") for x in got)


def test_group_needs_two_uids():
    rows = [{"uid": "1", "text": "牛约堡3件套", "when_ts": 1000},
            {"uid": "1", "text": "牛约堡3件套", "when_ts": 1060}]
    assert PD.group(rows, min_posts=1) == []          # 只有一个号 → 不成组


def test_group_burst_same_minute():
    # _ts 只认真实的 epoch 秒（>1e9），所以这里用 1.7e9 起算，别用 1000 这种小数字
    base = 1_700_000_000
    rows = [{"uid": str(i), "text": "牛约堡3件套 领券", "when_ts": base + i}
            for i in range(4)]
    rows.append({"uid": "9", "text": "牛约堡3件套 领券", "when_ts": base + 4000})
    g = PD.group(rows, min_posts=2)[0]
    assert g["n_uids"] == 5 and g["burst"] >= 4       # 同一分钟内 4 个号


def test_verdict_matrix_vs_media():
    g = {"n_uids": 5, "burst": 4, "n": 6}
    assert PD.verdict_of(g, skel_share=0.6) == "商品矩阵"
    assert PD.verdict_of(g, skel_share=0.6, media_share=0.8) == "媒体分发"
    assert PD.verdict_of({"n_uids": 1, "burst": 1, "n": 3}) == "单号"
