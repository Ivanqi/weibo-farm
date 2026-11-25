"""`src/target_infer.py` 的行为测试。

不测模型准不准（那是 `eval_target.py` 的事），只测接口契约：
空输入、非字符串、未登录模型路径、BIO 的标签还原、缓存命中。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import target_infer as T

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))


def test_empty():
    """空输入必须返回空列表，不是 None。"""
    for bad in ("", None, "   "):
        try:
            r = T.predict(bad, "bio")
        except Exception as e:              # noqa: BLE001
            check(f"empty({bad!r})", False, f"抛了 {type(e).__name__}")
            continue
        check(f"empty({bad!r})", r == [], f"返回 {r}")


def test_unknown_kind():
    """未知模型类型要抛 ValueError，不能静默返回空。"""
    try:
        T.predict("测试句子", "lstm")
        check("unknown_kind raises", False, "没抛")
    except ValueError:
        check("unknown_kind raises", True)
    except Exception as e:                  # noqa: BLE001
        check("unknown_kind raises", False, f"抛了 {type(e).__name__}")


def test_model_files():
    """两个权重目录都要在，否则 predict 会报 HF 下载错误（很难看懂）。"""
    for d in (T.BIO_DIR, T.CLF_DIR):
        check(f"model_dir {d}", os.path.isdir(d), d)


def test_bio_shape():
    """输出必须是 [{entity, score, src}]，score 在 0~1。"""
    r = T.predict("现在拳师已经无耻到这个程度了吗？", "bio")
    ok = all({"entity", "score", "src"} <= set(x) for x in r)
    check("bio shape", ok, str(r[:1]))
    check("bio score range", all(0.0 <= x["score"] <= 1.0 for x in r), str(r[:1]))
    check("bio src tag", all(x["src"] == "bio" for x in r))


def test_bio_entity_len():
    """实体至少 2 字 —— 单字实体基本都是噪声。"""
    r = T.predict("某些人就是喜欢这样", "bio")
    check("bio entity >= 2 chars", all(len(x["entity"]) >= 2 for x in r), str(r))


def test_cache_hits():
    """第二次调用必须命中缓存（不重新 from_pretrained）。"""
    T.predict("预热", "bio")
    before = dict(T._cache)
    T.predict("再预热一次", "bio")
    check("cache same object", T._cache.get("bio") is before.get("bio"))


def test_clf_contract():
    """分类器的 max_n 要与阈值一起生效。"""
    r = T.predict("商家太黑心了，这样对待女性", "clf", threshold=0.9, max_n=1)
    check("clf max_n=1", len(r) <= 1, str(r))
    check("clf src tag", all(x["src"] == "clf" for x in r))


def test_lexicon_needs_attack_context():
    """词表靶子必须带攻击语境才算 —— 否则身份类议题全是同义反复。

    「男同群体被贴标签，这是个事实」是讨论，不是狗哨；「这些男同在洗地」是攻击。
    """
    terms = T.targets_for("同性恋")
    assert T.lexicon_hits("男同群体长期被贴标签，这是一个事实", terms) == []
    assert T.lexicon_hits("这些男同在洗地，恶心", terms) == ["男同"]
    assert T.lexicon_hits("", terms) == []
    assert T.lexicon_hits("这些男同在洗地", []) == []


def test_lexicon_longest_first_and_ascii_case():
    """长词优先、英文大小写不敏感。`极端爱猫人士` 命中后不再算 `爱猫人士`。"""
    assert T.lexicon_hits("极端爱猫人士就是有病",
                          ["爱猫人士", "极端爱猫人士"]) == ["极端爱猫人士"]
    assert T.lexicon_hits("这些lgbt真恶心", ["LGBT"]) == ["LGBT"]
    assert T.lexicon_hits("一个gay在这洗地", ["gay"]) == ["gay"]


def test_targets_for_drops_topic_word():
    """议题词本身不能进靶子词表 —— 那是搜索痕迹，不是证据。"""
    assert "同性恋" not in T.targets_for("同性恋")
    assert T.targets_for("不存在的议题") == []


def test_focus_merges_lexicon_hits():
    """模型认不出的实体靠词表补进同一个计数，能把「靶子集中」救回来。"""
    orig = T.predict
    T.predict = lambda text, kind="bio", **kw: []
    try:
        posts = [{"mid": f"m{i}", "text": "这些男同在洗地，恶心"} for i in range(10)]
        f = T.focus(posts, topic="同性恋")
    finally:
        T.predict = orig
    assert f["enough"] is True, f
    assert f["top"] and f["top"][0][0] == "男同", f
    assert f["focused"] is True, f


def run_all():
    for fn in (test_empty, test_unknown_kind, test_model_files, test_bio_shape,
               test_bio_entity_len, test_cache_hits, test_clf_contract,
               test_lexicon_needs_attack_context, test_lexicon_longest_first_and_ascii_case,
               test_targets_for_drops_topic_word, test_focus_merges_lexicon_hits):
        fn()


def main():
    run_all()
    bad = [c for c in CHECKS if not c[1]]
    for n, ok, d in CHECKS:
        print(f"{'✓' if ok else '✗'} {n}" + (f"  {d}" if not ok else ""))
    print(f"\n{len(CHECKS)-len(bad)}/{len(CHECKS)}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
