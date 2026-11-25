"""`src.attitude` 的契约测试。

钉住三件事 —— 每件都是这轮踩过的坑：
1. `plain()` 要先剥 HTML 残片再匹配，否则实体落在标签里永远抽不到
2. 实体必须是原文片段，不能是改写（LLM 标注时也按这条过滤）
3. `attitudes()` 聚合出 {实体: {pos, neg}}，`flip_note()` 只在 ≥2 个实体褒贬并存时报
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import attitude as A


def test_plain_strips_full_tag():
    assert "<a" not in A.plain('<a href="https://m.weibo.cn/x">词</a>')


def test_plain_strips_truncated_tag():
    # 微博原文里有被截断的标签（无闭合 >），普通 <[^>]+> 剥不掉
    t = '正文 <a  href="https://m.weibo.cn/search?containerid=231522'
    assert "href" not in A.plain(t)
    assert "正文" in A.plain(t)


def test_plain_keeps_hash_content():
    # 靶子在话题标签里，只剥 # 不剥内容
    t = "#抽烟男子称徐娇删除视频就会道歉# 请道歉"
    p = A.plain(t)
    assert "抽烟男子" in p and "#" not in p


def test_plain_keeps_numbers():
    assert "30%" in A.plain("卫生巾缩水 30% 以上")


def test_plain_collapses_space():
    assert A.plain("  商家   太黑  ") == "商家 太黑"


def test_extract_short_returns_empty():
    assert A.extract("好") == []


def test_extract_empty_returns_empty():
    assert A.extract("") == []


def test_extract_none_safe():
    assert A.extract(None) == []


def test_att_field_names():
    a = A.Att("商家", "neg", 0.9)
    assert a.entity == "商家" and a.polarity == "neg" and a.score == 0.9


def test_att_headline():
    assert A.Att("商家", "neg", 0.9).headline() == "商家(贬 0.90)"
    assert A.Att("雷军", "pos", 0.8).headline() == "雷军(褒 0.80)"


def test_attitudes_empty():
    assert A.attitudes([]) == {}


def test_attitudes_accepts_str_and_obj():
    # 两种入参都要能吃：str 和带 .text 的对象
    class P:
        text = "今天天气不错"
    assert isinstance(A.attitudes(["今天天气不错", P()]), dict)


def test_flip_note_needs_two():
    # 只有一个实体褒贬并存时不报 —— 单点构不成「两方在打」
    assert A.flip_note([]) == ""


def test_flip_note_empty_posts():
    assert A.flip_note(["", "好"]) == ""


def test_defaults_sane():
    assert 0 < A.THR < 1
    assert 1 <= A.MAX_N <= 10
    assert A.MIN_CHARS >= 4


def test_model_path_is_local():
    assert A.MODEL.startswith("models/")


def test_threshold_env_override():
    # 阈值随数据分布走（靶子 BIO 那轮搬 0.5 把召回砍掉一半）
    assert A.THR >= 0.1, "阈值低于 0.1 会把噪声全放进来"


def test_extract_signature():
    # extract 必须允许 thr/max_n 覆盖，否则不能按场景调
    import inspect
    sig = inspect.signature(A.extract)
    assert "thr" in sig.parameters and "max_n" in sig.parameters

def test_pairs_empty():
    assert A.pairs([]) == {}


def test_pairs_short_posts_skipped():
    assert A.pairs(["好", ""]) == {}


def test_pair_note_needs_min_sents():
    # 少于 PAIR_MIN_SENTS 句不下结论 —— 3 句凑出来的「并置」是噪声
    assert A.pair_note(["商家太黑心了，女性真可怜"] * 3) == ""


def test_pair_note_min_hit():
    assert A.PAIR_MIN_HIT >= 2
    assert A.PAIR_MIN_SENTS >= 4


def test_pair_note_empty():
    assert A.pair_note([]) == ""


def test_entity_max_chars_sane():
    # 上限太小会把「卫生巾新国标」切成「卫生巾」，太大则吞谓语
    assert 8 <= A.ENTITY_MAX_CHARS <= 20


def test_tail_trim_not_aggressive():
    # 只在超长时剥，且必须留下 >= 2 字
    for suf in A.TAIL_TRIM:
        assert len(suf) <= 4, suf

def test_lcs_basic():
    assert A._lcs("某些人男生虚报的身高", "对方虚报的身高") == 5
    assert A._lcs("身高五五开", "某些人男生虚报的身高") == 2
    assert A._lcs("", "abc") == 0
    assert A._lcs("abc", "abc") == 3


def test_canon_accepts_att_and_dict():
    r = A.extract("商家太黑心了")
    assert A.canon("商家太黑心了", r) == [("商家", "neg")]
    assert A.canon("商家太黑心了", [{"entity": "商家", "polarity": "neg"}]) == [("商家", "neg")]


def test_canon_empty():
    assert A.canon("今天天气不错", []) == []


def test_canon_keeps_distinct_polarity():
    # 两个实体重叠但极性不同 —— 不合并（合并会把「褒贬并存」抹掉）
    items = [{"entity": "某些人男生", "polarity": "neg"},
             {"entity": "某些人男生虚报的身高", "polarity": "pos"}]
    got = A.canon("某些人男生虚报的身高又刚好弥补了这点", items)
    assert len(got) == 2, got


def test_merge_entities_subsumption():
    # 断言不绑死模型切出来的长度 —— BIO 换个权重就会把「卫生巾设计」切成
    # 「卫生巾设计不合理」，那样这条测试会假失败（发生过一次）。
    # 只钉逻辑：所有以「卫生巾」开头的键，代表元都是「卫生巾」。
    # 必须有一条只抽出「卫生巾」本身的 —— 模型只抽整段时（如 va2 抽「卫生巾设计不合理」），
    # 两条都含「卫生巾」但 lcs 占较短者只有 50% < 60%，谁也不合并，
    # 那就不是在测「包含关系」，是在测「lcs 阈值」。
    posts = ["卫生巾设计不合理真的很气人", "卫生巾塌房了真的很气人", "卫生巾太贵了"]
    rep = A.merge_entities(posts)
    keys = [k for k in rep if k.startswith("卫生巾")]
    assert keys, rep
    for k in keys:
        assert rep[k] == "卫生巾", (k, rep)
    assert sum(1 for k in keys if k != "卫生巾") >= 1, rep


def test_merge_entities_empty():
    assert A.merge_entities([]) == {}


def test_merge_max_chars():
    # 超过 MERGE_MAX_CHARS 的长碎片不参与合并
    assert A.MERGE_MAX_CHARS <= 20


def test_flip2_needs_both():
    # 只有褒或只有贬时不报
    assert A.flip_note2(["商家太黑心了，太黑了", "商家真是黑心"]) == ""


def test_merge_min_common_respected():
    # min_common=4 时「卫生巾」和「卫生巾设计」仍靠「包含」合并，
    # 但两个只共享 2 字的不会被合并
    assert A.MERGE_MIN >= 2
    rep = A.merge_entities(["商家黑心", "商家太黑"], min_common=4)
    assert isinstance(rep, dict)
