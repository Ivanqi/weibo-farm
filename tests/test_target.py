"""靶子抽取的测试。

两类：
- `src.target` 规则层（@某人 / 替X洗地 / 壳词 / 群体标记）
- `scripts.llm_target` 的 prompt 契约（不跑网络，只测结构）

规则层的实测命中率很低（13 条人工句里 4 中 2 错），所以测试只钉
**它确实做对的那两件**，不假装它能抽通用靶子。
"""
from src import target as T


def test_at_is_person():
    ts = T.extract("敢侮辱解放军战士，@围脖侠 你们监管的好啊")
    assert ts, "应该抽到 @ 的靶子"
    names = [t.entity for t in ts]
    assert "围脖侠" in names, names
    assert ts[0].kind == "person"


def test_at_multiple():
    ts = T.extract("@人民海军 @全国网络举报 @平安北京")
    names = [t.entity for t in ts]
    assert "人民海军" in names, names
    assert len(ts) >= 2, names


def test_for_creates_defender():
    """「替 X 洗地」的靶子是「替 X 洗地的人」，不是 X 本身。"""
    ts = T.extract("娱乐圈的人别说作假，也会有人替某明星洗地")
    ents = [t.entity for t in ts]
    assert any(e.startswith("替") and e.endswith("辩护的人") for e in ents), ents
    hit = [t for t in ts if t.entity.startswith("替")][0]
    assert hit.behavior == "替人辩护"
    assert hit.hostile is True


def test_shell_requires_strong_prefix():
    """强约束壳词（你们这些 / 这帮）才抽，普通「这些」不抽。"""
    ts = T.extract("你们这些人真的太闲了")
    assert any("人" in t.entity for t in ts), [str(t) for t in ts]


def test_people_marker_group():
    ts = T.extract("娱乐圈的人别说作假")
    assert any(t.entity == "娱乐圈的人" for t in ts), [str(t) for t in ts]


def test_behavior_marks_hostile():
    """负面行为归因本身就是指控 —— 不需要脏话。"""
    ts = T.extract("有人天天洗地，我看着都累")
    assert any(t.hostile for t in ts), [str(t) for t in ts]
    h = [t for t in ts if t.hostile][0]
    assert "负面归因" in h.why, h.why


def test_attack_word_marks_hostile():
    ts = T.extract("这帮人真是脑残")
    assert any(t.hostile and t.why == "攻击词" for t in ts), [str(t) for t in ts]


def test_irony_marks_hostile():
    """反讽要挂在靶子上 —— 没有靶子时反讽本身不成证据。

    `extract("你们监管的好啊")` 返回空不是 bug：`RE_SHELL` 里的「你们」
    只有「你们这些/这群/这帮/这种」四种形态，单独的「你们」后面接动词短语，
    不是靶子。所以必须给一个明确的靶子（这里是 @）。
    """
    ts = T.extract("@平安北京 你们监管的好啊")
    assert ts, "至少该抽到 @ 的靶子"
    assert any(t.why == "反讽" for t in ts), [str(t) for t in ts]


def test_irony_alone_no_target():
    """没有靶子时反讽不该凭空造靶子。"""
    assert T.extract("你们监管的好啊") == []


def test_neutral_fact_no_target():
    """纯事实陈述不该抽到靶子。"""
    ts = T.extract("卫生巾的实际长度和标注差了三厘米")
    assert not [t for t in ts if t.hostile], [str(t) for t in ts]


def test_clean_strips_chain_and_topic():
    """`clean()` 只去 HTML / URL / 话题；转发链是 `strip_at()` 的活。"""
    # 转发链在**中间**：`strip_at` 找第一个 `//@`，在开头就返回空串
    got = T.clean(T.strip_at("正文内容 //@某人: #话题# 剩下的 http://t.cn/x"))
    assert "//@" not in got
    assert "#话题#" not in got
    assert "http" not in got
    assert "正文内容" in got
    # 单用 clean 不会动 //@ —— 两个函数分工不同，别指望一个干两件事
    assert "//@" in T.clean("//@某人: 正文")
    # 转发链在开头时 strip_at 返回空（整条都是转发的，没有自己的话）
    assert T.strip_at("//@某人: 他说的话") == ""


def test_strip_at_keeps_own_text():
    """转发链去掉，只留自己写的那段。"""
    assert T.strip_at("我说两句//@某人:他说的话") == "我说两句"
    assert T.strip_at("没有链的正文") == "没有链的正文"


def test_summarize_counts_once_per_post():
    """一条帖只算一次敌意，不按靶子个数累加。"""
    s = T.summarize(["这帮人脑残", "这帮人脑残而且恶心", "今天天气不错"])
    assert s.n == 3
    assert s.hostile <= 2, s.hostile


def test_summary_headline_empty():
    s = T.Summary()
    assert s.headline() == ""
    assert s.ratio == 0.0


def test_kind_classification():
    assert T._kind_of("媒体") == "org"
    assert T._kind_of("娱乐圈的人") == "group"
    assert T._kind_of("@某人") == "person"
    assert T._kind_of("双标") == "concept"


def test_noun_rejects_function_words():
    """功能词、单字、纯 ASCII 都不该当靶子。"""
    assert not T._noun("人")
    assert not T._noun("这些")
    assert not T._noun("abc")
    assert not T._noun("事情")


def test_llm_prompt_allows_empty():
    """prompt 里必须明确「没有靶子就返回空数组」，否则模型会硬凑。"""
    from scripts import llm_target as L
    assert '{"targets": []}' in L.SYSTEM
    assert "没有靶子" in L.SYSTEM


def test_llm_fewshot_has_negative_cases():
    """few-shot 里必须有无靶子的反例，否则模型学不会留空。"""
    from scripts import llm_target as L
    empties = [w for _, w in L.FEWSHOT if not w["targets"]]
    assert len(empties) >= 2, len(empties)


def test_llm_call_parses_targets():
    """用假响应测解析，不跑网络。"""
    from scripts import llm_target as L
    import types

    class FakeR:
        status_code = 200

        @staticmethod
        def json():
            return {"choices": [{"message": {"content":
                '{"targets":[{"entity":"自媒体","behavior":"替人辩护",'
                '"kind":"org","hostile":true}]}'}}]}

    orig = L.requests.post
    L.requests.post = lambda *a, **k: FakeR()
    try:
        ts, note = L.call("测试", "fake-key")
    finally:
        L.requests.post = orig
    assert len(ts) == 1
    assert ts[0].entity == "自媒体"
    assert ts[0].hostile is True
    assert ts[0].source == "llm"


def test_llm_call_rejects_long_entity():
    """模型偶尔会把整句塞进 entity —— 超过 20 字的丢掉。"""
    from scripts import llm_target as L

    class FakeR:
        status_code = 200

        @staticmethod
        def json():
            long_e = "这次如果有自媒体出来洗地出来一个我点名一个"
            return {"choices": [{"message": {"content":
                '{"targets":[{"entity":"%s","hostile":true}]}' % long_e}}]}

    orig = L.requests.post
    L.requests.post = lambda *a, **k: FakeR()
    try:
        ts, _ = L.call("测试", "fake-key")
    finally:
        L.requests.post = orig
    assert ts == [], [t.entity for t in ts]


def test_llm_call_bad_json():
    from scripts import llm_target as L

    class FakeR:
        status_code = 200

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "我不知道"}}]}

    orig = L.requests.post
    L.requests.post = lambda *a, **k: FakeR()
    try:
        ts, note = L.call("测试", "fake-key")
    finally:
        L.requests.post = orig
    assert ts == []
    assert "非 JSON" in note


CHECKS = [
    test_at_is_person, test_at_multiple, test_for_creates_defender,
    test_shell_requires_strong_prefix, test_people_marker_group,
    test_behavior_marks_hostile, test_attack_word_marks_hostile,
    test_irony_marks_hostile, test_irony_alone_no_target,
    test_neutral_fact_no_target,
    test_clean_strips_chain_and_topic, test_strip_at_keeps_own_text,
    test_summarize_counts_once_per_post, test_summary_headline_empty,
    test_kind_classification, test_noun_rejects_function_words,
    test_llm_prompt_allows_empty, test_llm_fewshot_has_negative_cases,
    test_llm_call_parses_targets, test_llm_call_rejects_long_entity,
    test_llm_call_bad_json,
]


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    bad = 0
    for fn in tests:
        try:
            fn()
        except AssertionError as e:
            bad += 1
            print(f"✗ {fn.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"✗ {fn.__name__}: {type(e).__name__} {e}")
    print(f"test_target: {len(tests)} 项，失败 {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
