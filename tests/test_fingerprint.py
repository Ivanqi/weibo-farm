"""四维账号指纹。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import src.fingerprint as fp

OK = FAIL = 0


def ck(cond: bool, msg: str) -> None:
    global OK, FAIL
    if cond:
        OK += 1
    else:
        FAIL += 1
        print(f"  ✗ {msg}")


def sig(uid, day="", region="", client="", name=""):
    import datetime as dt
    ts = 0.0
    if day:
        ts = dt.datetime.strptime(day, "%Y-%m-%d").timestamp()
    return fp.AccountSig(uid=str(uid), reg_ts=ts, region=region,
                         client=client, name=name or str(uid))


def test_region_norm() -> None:
    ck(fp.norm_region("发布于 江苏") == "江苏", "发布于 前缀")
    ck(fp.norm_region("IP属地：湖南") == "湖南", "IP属地 前缀")
    ck(fp.norm_region("IP 属地: 北京") == "北京", "IP 属地 带空格全角冒号")
    ck(fp.norm_region("") == "", "空")


def test_custom_client() -> None:
    ck(fp.is_custom_client("肖战顺顺利利"), "纯中文自定义名")
    ck(fp.is_custom_client("守宠若鲸iPhone 14 Pro Max(暗紫色)"), "带设备的自定义名")
    ck(not fp.is_custom_client("iPhone客户端"), "默认 iPhone")
    ck(not fp.is_custom_client("微博网页版"), "默认网页版")
    ck(not fp.is_custom_client(""), "空")
    ck(not fp.is_custom_client("足球超话"), "超话不是终端 ← 实测踩过")
    ck(not fp.is_custom_client("微博品牌活动"), "品牌活动不是终端")


def test_scores() -> None:
    a = sig(3082733290, "2012-12-14", "安徽", "肖战顺顺利利")
    b = sig(3082733294, "2012-12-14", "安徽", "肖战顺顺利利")
    p = fp.compare(a, b)
    ck(p.n == 4, f"四维全同 n={p.n}")
    ck(p.score == 6, f"四维全同 score={p.score}")
    ck(p.verdict == "铁证", f"四维全同 verdict={p.verdict}")

    # 实测矩阵里最常见的一种：同日注册 + 连号段，属地不同
    c = sig(3083675680, "2012-12-14", "北京")
    d = sig(3083675744, "2012-12-14", "广东")
    p2 = fp.compare(c, d)
    ck("reg" in p2.dims and "uid" in p2.dims, f"reg+uid dims={p2.dims}")
    ck(p2.score == 4, f"reg+uid score={p2.score}")
    ck(p2.verdict == "铁证", f"reg+uid verdict={p2.verdict}")

    # 只有属地相同 —— 对照组的常态
    e = sig(1000001, "2011-01-01", "北京")
    f = sig(9000000, "2020-01-01", "北京")
    p3 = fp.compare(e, f)
    ck(p3.score == 1, f"只有属地 score={p3.score}")
    ck(p3.verdict == "散", f"只有属地 verdict={p3.verdict}")

    # 只有注册时间相同
    g = sig(1000002, "2015-05-05", "江苏")
    h = sig(9000001, "2015-05-05", "浙江")
    p4 = fp.compare(g, h)
    ck(p4.score == 2, f"只有 reg score={p4.score}")
    ck(p4.verdict == "同批", f"只有 reg verdict={p4.verdict}")


def test_uid_gap() -> None:
    a = sig(3082733262, region="北京")
    b = sig(3082734090, region="北京")
    ck(fp.compare(a, b).score >= 2, "号段差 828 → uid+region 成团")
    far = sig(5000000000, region="北京")
    p = fp.compare(a, far)
    ck("uid" not in p.dims, f"差 19 亿不算同号段 dims={p.dims}")
    ck(p.score == 1, "只剩 region 1 分")


def test_groups() -> None:
    # 实测那 6 个团里的第一组（2012-12-14 那 11 个）
    day = "2012-12-14"
    batch = [sig(u, day) for u in
             (3082733262, 3082733290, 3082733294, 3082734062, 3082734090,
              3083675680, 3083675744, 3083675792, 3083675872, 3083675880, 3083675904)]
    gs = fp.groups(batch)
    ck(len(gs) == 1, f"11 个同日号并成 1 团，实际 {len(gs)}")
    ck(len(gs[0]) == 11, f"团大小 {len(gs[0]) if gs else 0}")

    # 散号（实测对照组 10 个全是散号）
    loose = [sig(u, d, r) for u, d, r in
             ((6579318142, "2018-06-19", "江西"), (7579678033, "2021-03-23", "江苏"),
              (7846824043, "2023-06-19", "江西"), (6252445133, "2017-06-13", "浙江"),
              (2219081602, "2011-07-06", "安徽"), (5043726331, "2014-02-20", "甘肃"),
              (2001627641, "2011-03-02", "北京"), (7997934807, "2025-05-09", "陕西"),
              (6482386565, "2018-02-16", "山东"), (6526335045, "2018-04-13", "韩国"))]
    ck(len(fp.groups(loose)) == 0, "对照 10 个号不该成团")

    # 单号
    ck(len(fp.groups([sig(1, "2020-01-01")])) == 0, "单号")
    ck(len(fp.groups([])) == 0, "空")


def test_describe() -> None:
    day = "2012-12-14"
    batch = [sig(u, day) for u in (3082733262, 3082733290, 3082733294)]
    s = fp.describe(batch)
    ck("3 个号" in s, f"describe 含数量：{s}")
    ck("2012-12-14" in s, f"describe 含日期：{s}")
    ck("reg" in s, f"describe 含维度：{s}")


def main() -> int:
    for fn in (test_region_norm, test_custom_client, test_scores, test_uid_gap,
               test_groups, test_describe):
        print(f"[{fn.__name__}]")
        fn()
    print(f"\n通过 {OK}，失败 {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
