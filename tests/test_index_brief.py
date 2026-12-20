"""索引里的 buzz 两列摘要（2026-12-14 用户要求）。

`rebuild_index` 不碰库，它从卡片正文读回两组数：
- 「规模 / 曝光强度」一句话取自 §曝光强度；
- 「情绪结构」读 §情绪结构（用的是哪批文字、条数、对立指数）。
这两列是正则解析渲染器的输出，渲染器改格式时这些断言会先红。
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.evidence import card as C

_BUZZ = """# 热搜 · 证据卡

对象 **测试词条** · 抓取时刻 **12-14 12:54:24**

## 3. 结论

### 情绪结构（评论/转发文字 188 条）

| 项 | 值 |
|---|---|
| 对立指数 | 0.02（0=一边倒，0.5=势均力敌） |

## 5. 曝光强度（它被放在第几排、放了多久、还在不在爬）

**统计截至 12:47**（榜单最新一张快照）。

### 位置（有多靠前）

| 项 | 值 | 这份数是怎么来的 |
|---|---|---|
| 位次中位数 | **第 2 名** | 窗口内每小时取最好那次，再取中位 |

### 持续（待了多久、还会不会待）

| 项 | 值 |
|---|---|
| 首末相接跨度 | **9.3 小时**（第一次被拍到 → 最近一次） |
| 真正在榜 | **62/160 张**（这个词出现的张数 / 同期全部快照张数）→ 折算 **38.8%** |
| 现在还在一张快照里吗 | **在**，所以上面的时长到这里被截断，会继续涨 |

### 前瞻（经验生命表，不是模型预测）

| 项 | 值 |
|---|---|
| 再过 60 分钟仍在榜 | **66%** |
"""


def test_exposure_brief_reads_one_line():
    s = C._exposure_brief(_BUZZ)
    for part in ("位次中位第 2 名", "在榜 9.3 小时", "62/160 张（38.8%）", "仍在榜", "66%"):
        assert part in s, (part, s)
    assert "已掉榜" not in s


def test_exposure_brief_single_snapshot():
    t = _BUZZ.replace("| 首末相接跨度 | **9.3 小时**（第一次被拍到 → 最近一次） |",
                      "| 首末相接跨度 | **不可算**（只有 1 张快照，跨度恒为 0，别当「只待了一瞬间」读） |")
    t = t.replace("| 现在还在一张快照里吗 | **在**，所以上面的时长到这里被截断，会继续涨 |",
                  "| 现在还在一张快照里吗 | 不在（已掉榜，时长就是最终值） |")
    s = C._exposure_brief(t)
    assert "仅 1 张快照（持续不可算）" in s, s
    assert "已掉榜" in s and "仍在榜" not in s.replace("仍在榜 66", "")


def test_exposure_brief_no_snapshot():
    t = "## 5. 曝光强度（它被放在第几排、放了多久、还在不在爬）\n\n" \
        "> 近 48 小时没有这个词的位次快照（可能不在主榜，或还没被拍到）。\n"
    assert C._exposure_brief(t) == "近 48 小时无位次快照"


def test_mood_brief_n_and_oppose():
    assert C._mood_brief(_BUZZ) == "评论/转发文字 188 条 · 对立指数 0.02"


def test_mood_brief_sample_short():
    t = "### 情绪结构（样本不足）\n\n> 只有 46 条可判文本（门槛 50 条），本节不给比例。\n"
    assert C._mood_brief(t) == "样本不足（46 条可判文本）"


def test_mood_brief_missing():
    assert C._mood_brief("# 没这段\n") == "-"


def _fam_card(subject: str, fam_name: str = "同一件事", fid: str = "f:1234abcd") -> str:
    return _BUZZ.replace(
        "对象 **测试词条**", "对象 **%s**" % subject
    ).replace(
        "## 3. 结论",
        "> 事件族【%s】（`%s`）当时第 **1 / 2** 个词条 —— 这条不算独立的事\n\n## 3. 结论"
        % (fam_name, fid))


def test_rebuild_index_groups_same_event_family():
    """同族 ≥2 张卡进「按事件分组」，单张卡的族留在「其余」表；每张卡链接恰好一次。"""
    old = C.EVID
    td = tempfile.TemporaryDirectory()
    try:
        root = Path(td.name)
        d = root / "20261214"
        (d / "buzz").mkdir(parents=True)
        (d / "buzz" / "buzz-甲.md").write_text(_fam_card("甲"), encoding="utf-8")
        (d / "buzz" / "buzz-乙.md").write_text(_fam_card("乙"), encoding="utf-8")
        (d / "buzz" / "buzz-丙.md").write_text(
            _fam_card("丙", fam_name="另件事", fid="f:deadbeef"), encoding="utf-8")
        C.EVID = root
        idx = C.rebuild_index("20261214").read_text(encoding="utf-8")
        assert "## 按事件分组" in idx
        assert "### 事件族【同一件事】（`f:1234abcd`）· 2 张卡" in idx
        assert "### 事件族【另件事】" not in idx
        assert "## 其余（单张卡的族 / 未成族）" in idx
        for name in ("buzz-甲.md", "buzz-乙.md", "buzz-丙.md"):
            assert idx.count("(buzz/%s)" % name) == 1, name
    finally:
        C.EVID = old
        td.cleanup()


def test_rebuild_index_skips_claim_lead_reports():
    """claim 下的 lead-* 热词线索不是正式卡（2026-12-21 归到 claim 目录）。"""
    old = C.EVID
    td = tempfile.TemporaryDirectory()
    try:
        root = Path(td.name)
        d = root / "20261221"
        (d / "buzz").mkdir(parents=True)
        (d / "buzz" / "buzz-甲.md").write_text(_BUZZ, encoding="utf-8")
        (d / "claim").mkdir()
        (d / "claim" / "lead-甲.md").write_text("# 热词线索\n", encoding="utf-8")
        (d / "claim" / "lead-coverage.md").write_text("# 覆盖\n", encoding="utf-8")
        C.EVID = root
        idx = C.rebuild_index("20261221").read_text(encoding="utf-8")
        assert "lead-甲.md" not in idx
        assert "lead-coverage.md" not in idx
        assert "buzz-甲.md" in idx
    finally:
        C.EVID = old
        td.cleanup()


def test_rebuild_index_has_new_columns():
    old = C.EVID
    td = tempfile.TemporaryDirectory()
    try:
        root = Path(td.name)
        d = root / "20261214"
        (d / "buzz").mkdir(parents=True)
        (d / "buzz" / "buzz-测试词条.md").write_text(_BUZZ, encoding="utf-8")
        (d / "spam").mkdir()
        (d / "spam" / "subject-彩礼-spam.md").write_text(
            "# 议题判定 · 证据卡\n\n对象 **彩礼（spam）** · 抓取时刻 **12-14 12:54:24**\n",
            encoding="utf-8")
        C.EVID = root
        idx = C.rebuild_index("20261214").read_text(encoding="utf-8")
        assert "| 时刻 | 对象 | 结论 | 规模 / 曝光强度 | 情绪结构 | 与上次相比 | 卡片 |" in idx
        assert "位次中位第 2 名" in idx and "对立指数 0.02" in idx
        assert "| 12-14 12:54:24 | 彩礼（spam） |" in idx
    finally:
        C.EVID = old
        td.cleanup()
