"""预设抽取 + 语篇级框架植入的测试。

两件事分开钉：
  presup_frame（L2）  —— 纯函数，能构造数据钉边界
  llm_presup（L1）    —— 只钉 prompt 契约和解析，不发请求
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import presup_frame as F          # noqa: E402


# ---------------------------------------------------------------- L2 判据
def test_nouns_drops_single_chars():
    """单字名词必须丢 —— 「人」「集」「度」这类是主语抽取碎片的来源。"""
    ns = F.nouns_of("卫生巾的集和度都很大")
    assert "卫生巾" in ns
    assert "集" not in ns, "单字没丢"
    assert "度" not in ns


def test_nouns_drops_stopwords():
    ns = F.nouns_of("问题确实存在")
    assert not (ns & F.STOP), f"停用词漏了 {ns & F.STOP}"


def test_frame_needs_min_presups():
    """少于 MIN_PRESUP 不下结论，share 必须是 -1 不是 0。"""
    r = F.frame(["卫生巾有问题"] * 5)
    assert r["enough"] is False
    assert r["share"] == -1.0, "不够量时必须 -1，0 会被读成「测了很分散」"
    assert r["framed"] is False


def test_frame_concentrated_is_framed():
    ps = ["卫生巾长度不足", "卫生巾缩水", "卫生巾偷工减料", "卫生巾质量差",
          "卫生巾标准低", "卫生巾监管缺失", "卫生巾原料可疑", "卫生巾标注不实",
          "卫生巾吸水差", "卫生巾检测缺位", "卫生巾价格虚高", "卫生巾厂商敷衍",
          "卫生巾新国标拖延", "卫生巾行业混乱", "卫生巾棉长造假", "卫生巾品控差",
          "卫生巾执行标准旧", "卫生巾用回收料", "卫生巾质检形同虚设", "卫生巾监管不力"]
    r = F.frame(ps)
    assert r["enough"] is True
    assert r["framed"] is True, f"应该判集中，实际 share={r['share']} top={r['top_share']}"
    assert r["top"][0][0] == "卫生巾"
    assert r["top_share"] >= 0.9


def test_frame_scattered_is_not_framed():
    ps = ["大学的标准很严", "姑娘的说法有道理", "游客行为不妥", "项目标准很高",
          "今天天气不错", "这家店的菜新鲜", "他的观点值得商榷", "书的内容扎实",
          "电影特效不错", "方案成本偏高", "球队战术有问题", "公司流程繁琐",
          "手机续航一般", "学校规定太严", "小区物业不作为", "路况比预想好",
          "机票涨价了", "考试题目很难", "会议时间改了", "进度落后了",
          "预算超支了", "天气转凉了"]
    r = F.frame(ps)
    assert r["enough"] is True
    assert r["framed"] is False, f"不该判集中，实际 share={r['share']}"


def test_frame_share_vs_top_share_distinction():
    """五个词各占 8% 也能凑出 40% 覆盖，必须靠 top_share 挡住。"""
    ps = []
    # 用双字词：「棉」是单字会被 nouns_of 丢掉，那组 5 条就不覆盖了（第一版这么错的）
    for w in ("卫生巾", "监管", "品牌", "长度", "棉花"):
        for i in range(5):
            ps.append(f"{w}这个问题{i}")
    r = F.frame(ps)
    assert r["share"] >= 0.9, f"覆盖应该很高，实际 {r['share']}"
    assert r["top_share"] < F.FRAME_MIN_TOP + 0.01, f"单词语占比应该很低，实际 {r['top_share']}"
    assert r["framed"] is False, "分散的五个词不该判集中"


def test_frame_note_empty_when_not_framed():
    assert F.frame_note(["卫生巾有问题"] * 3) == ""


def test_frame_note_has_words_when_framed():
    ps = [f"卫生巾问题{i}" for i in range(25)]
    note = F.frame_note(ps)
    assert note, "应该有话"
    assert "卫生巾" in note


def test_report_short_batch():
    assert "预设太少" in F.report(["卫生巾有问题"])


def test_min_presup_value():
    # 12 是实测扫出来的：20 只能判出六份事件里 1 份，8 会让日常 20 组小样本假阳 2 组。
    assert F.MIN_PRESUP == 12
    assert 0 < F.FRAME_MIN_SHARE <= 1
    assert 0 < F.FRAME_MIN_TOP <= 1


# ---------------------------------------------------------------- L1 契约
def test_llm_presup_has_rules():
    from scripts import llm_presup as L
    s = L.SYS
    # 六条规则 + 两条硬标准必须在 prompt 里
    assert "规则 1" in s and "规则 6" in s
    assert "否定" in s, "规则 2（否定不取消）是判断预设的唯一硬标准，不能删"
    assert "断言" in s, "规则 2b（陈述句是断言不是预设）必须有，否则 37% 全变 43%"


def test_llm_presup_kinds():
    from scripts import llm_presup as L
    for k in ("change", "factive", "eval", "other"):
        assert k in L.SYS, f"kind {k} 不在 prompt 里"


def test_llm_clean_strips_chain():
    from scripts import llm_presup as L
    t = L.clean("// @A :// @B :正确的// @C :同意 卫生巾终于要塌了")
    assert "@A" not in t and "@B" not in t and "@C" not in t
    assert "卫生巾" in t


def test_llm_max_chars():
    from scripts import llm_presup as L
    assert 200 <= L.MAX_CHARS <= 2000


# ---------------------------------------------------------------- 规则版
def test_rule_projection_survives_negation():
    """规则版的核心能力：否定、疑问都不取消预设。"""
    from src import presup as P
    a = P.presup_of("卫生巾终于要塌了")
    b = P.presup_of("卫生巾终于没塌")
    c = P.presup_of("卫生巾终于塌了吗？")
    for r in (a, b, c):
        assert r, "投射性质：三种句式都该抽到同一个预设"
        assert r[0].trigger == "终于"


def test_rule_factive_subject_is_after():
    """factive 的预设内容是补足语（在后面），不是施动者。"""
    from src import presup as P
    r = P.presup_of("黄仁勋承认出轨")
    assert r and r[0].kind == "factive"
    assert "出轨" in r[0].subject, f"该抽补足语，实际 {r[0].subject!r}"


def test_rule_no_presup_on_plain():
    from src import presup as P
    for t in ("今天天气不错", "卫生巾新国标起草进度", "据@新京报报道，事故造成3人受伤"):
        assert P.presup_of(t) == [], f"{t} 不该有预设"


def test_rule_min_chars():
    """MIN_CHARS 必须 <= 7 ——「卫生巾终于塌了」只有 7 字。"""
    from src import presup as P
    assert P.MIN_CHARS <= 7
    assert P.presup_of("卫生巾终于塌了"), "7 字的典型预设句不能被门槛挡掉"


def test_rule_chain_stripped():
    from src import presup as P
    t = P.clean("// @A :// @B :正确的 卫生巾终于要塌了")
    assert "@A" not in t and "@B" not in t


def test_rule_html_stripped():
    from src import presup as P
    t = P.clean('<a href="https://m.weibo.cn/x">卫生巾</a> 终于塌了')
    assert "<" not in t and "href" not in t
    assert "卫生巾" in t
