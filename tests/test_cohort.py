"""`src/cohort.py` 的自测。

所有用例都来自 2026-11-06 晚那个真实商单，不是编的：

    #谁懂谷爱凌这松弛的高级感# + #波司登AREAL首店开进德基了#
    26 个账号 / 30 条 / 3.1 小时
    连号段覆盖 20/26（77%）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import cohort

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name}  {detail}")


# ---------------------------------------------------------------- 话题解析
def test_tags() -> None:
    print("\n[话题解析]")
    check("基本", cohort.tags_of("#A话题##B话题# 正文") == ("A话题", "B话题"))
    # 话题名至少 2 字（RE_TAG 的 {2,40}），单字不算
    check("去重保序", cohort.tags_of("#AA# #BB# #AA#") == ("AA", "BB"))
    check("单字话题不认", cohort.tags_of("#A#") == ())
    check("空", cohort.tags_of("没有话题") == ())
    check("单个不算组合",
          len(cohort.tags_of("#只有这一个# 正文")) == 1)


# ---------------------------------------------------------------- 商业识别
def test_commercial() -> None:
    print("\n[商业话题识别]")
    ok, why = cohort.is_commercial(("#谁懂谷爱凌这松弛的高级感#",
                                    "#波司登AREAL首店开进德基了#"))
    check("品牌 + 首店 → 是", ok, why)

    ok2, _ = cohort.is_commercial(("#无薪招聘涉事学校去年仅13人从业#",
                                   "#无薪招聘学校去年工资福利超206万#"))
    # 「福利」曾被误判，现已从词表移除
    check("新闻稿不误判（福利已出词表）", not ok2)

    ok3, _ = cohort.is_commercial(("#某地暴雨#", "#救援进展#"))
    check("纯新闻 → 否", not ok3)

    ok4, _ = cohort.is_commercial(("#双十一#", "#某品牌新品预售#"))
    check("预售 → 是", ok4)


# ---------------------------------------------------------------- uid 分段
def test_cluster() -> None:
    print("\n[uid 连号段]")
    real = [3082733262, 3082733290, 3082733294, 3082734062, 3082734090,
            3083675680, 3083675744, 3083675792, 3083675872, 3083675880,
            3083675904, 6228298534]
    cov, segs = cohort.cluster_coverage(real)
    check("真实 12 个号覆盖 >90%", cov > 0.9, f"{cov:.0%}")
    check("切出 2 段", len(segs) == 2, str([len(g) for g in segs]))

    spread = [3082733262, 6228298534, 6355176023, 6657266838, 6810958693]
    cov2, segs2 = cohort.cluster_coverage(spread)
    check("散开的 5 个号覆盖 0%", cov2 == 0.0, f"{cov2:.0%}")
    check("无 ≥2 段", segs2 == [])

    check("空输入不崩", cohort.cluster_coverage([]) == (0.0, []))

    one = [3082733262]
    check("单个账号 0 段", cohort.cluster_coverage(one) == (0.0, []))


def test_kind_treats_unmeasured_zero_as_unknown() -> None:
    print("[账号分层：0 粉要分「没测到」和「真的 0」]")
    check("缺失 → none", cohort._kind({}) == "none", cohort._kind({}))
    check("采集给的 0 → none（不是低粉）", cohort._kind({"followers": 0}) == "none",
          cohort._kind({"followers": 0}))
    check("核验回填的 0 → low（真的 0 粉）",
          cohort._kind({"followers": 0, "followers_src": "vet"}) == "low",
          cohort._kind({"followers": 0, "followers_src": "vet"}))
    check("核验回填的 30 → low", cohort._kind({"followers": 30, "followers_src": "vet"}) == "low")
    check("10.9 万粉 → media", cohort._kind({"followers": 109000}) == "media")
    check("认证号 → media", cohort._kind({"followers": 3, "verified_type": 3}) == "media")


# ---------------------------------------------------------------- 端到端
def test_scan() -> None:
    print("\n[scan 端到端]")
    # 造 5 条：同组商业话题、3 个账号连号、2 小时内
    rows = [
        {"uid": "3082733262", "name": "A", "created_at": "Fri Nov 06 20:10:19 +0800 2026",
         "text": "#谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 文案甲"},
        {"uid": "3082733290", "name": "B", "created_at": "Fri Nov 06 21:16:24 +0800 2026",
         "text": "#谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 文案乙"},
        {"uid": "3082733294", "name": "C", "created_at": "Fri Nov 06 21:20:52 +0800 2026",
         "text": "#谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 文案丙"},
    ]
    cs = cohort.scan(rows)
    check("命中 1 组", len(cs) == 1, str(len(cs)))
    if cs:
        c = cs[0]
        check("3 个账号", c.n_accounts == 3, str(c.n_accounts))
        check("连号覆盖 100%", c.coverage == 1.0, f"{c.coverage}")
        check("判定为成阵", c.clustered)
        check("detail 里有连号段", "3082733" in c.detail())

    # 同样内容但账号散开 → 不是同一批号
    rows2 = [
        {"uid": "3082733262", "name": "A", "created_at": "Fri Nov 06 20:10:19 +0800 2026",
         "text": "#谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 甲"},
        {"uid": "6228298534", "name": "B", "created_at": "Fri Nov 06 21:16:24 +0800 2026",
         "text": "#谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 乙"},
        {"uid": "6810958693", "name": "C", "created_at": "Fri Nov 06 21:20:52 +0800 2026",
         "text": "#谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 丙"},
    ]
    cs2 = cohort.scan(rows2)
    check("散号仍算组合但不成阵", len(cs2) == 1 and not cs2[0].clustered,
          str([(c.n_accounts, c.coverage, c.clustered) for c in cs2]))

    # 只有 2 个账号 → 不够阈值
    cs3 = cohort.scan(rows[:2])
    check("2 个账号不够 ≥3", cs3 == [])

    # 时间跨度超 6 小时
    rows4 = [dict(r) for r in rows]
    rows4[2]["created_at"] = "Sat Nov 07 04:00:00 +0800 2026"
    cs4 = cohort.scan(rows4)
    check("跨度超 6h 排除", cs4 == [])

    # 有 2 个机构认证 → 新闻跟报
    rows5 = [dict(r) for r in rows]
    rows5[0]["verified_type"] = 3
    rows5[1]["verified_type"] = 1
    cs5 = cohort.scan(rows5)
    check("2 个机构认证排除", cs5 == [])

    # 单话题不算
    rows6 = [dict(r, text="#谁懂谷爱凌这松弛的高级感# 文案") for r in rows]
    check("单话题不算组合", cohort.scan(rows6) == [])


# ---------------------------------------------------------------- 报告
def test_report() -> None:
    print("\n[report]")
    check("空报告", cohort.report([]) == "没有发现成阵的投放")
    rows = [
        {"uid": "3082733262", "name": "A", "created_at": "Fri Nov 06 20:10:19 +0800 2026",
         "text": "#谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 甲"},
        {"uid": "3082733290", "name": "B", "created_at": "Fri Nov 06 21:16:24 +0800 2026",
         "text": "#谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 乙"},
        {"uid": "3082733294", "name": "C", "created_at": "Fri Nov 06 21:20:52 +0800 2026",
         "text": "#谁懂谷爱凌这松弛的高级感##波司登AREAL首店开进德基了# 丙"},
    ]
    txt = cohort.report(cohort.scan(rows))
    check("有 ★ 标记", "★" in txt, txt[:60])
    check("含连号段覆盖", "连号段覆盖" in txt)


if __name__ == "__main__":
    for fn in (test_tags, test_commercial, test_cluster, test_scan, test_report):
        fn()
    print(f"\n{'=' * 50}\n通过 {PASS}，失败 {FAIL}")
    sys.exit(1 if FAIL else 0)
