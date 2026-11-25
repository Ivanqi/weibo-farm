"""锁住 `scan_rare_phrases.py` 那个「含 × 非 ×」的反转错误。

## 这个 bug 长什么样

```python
RE_CJK = re.compile(r"[^\u4e00-\u9fa5]")   # 匹配的是**非**中文
words = [w for w in jb.lcut(seg) if w and RE_CJK.match(w)]
```

`RE_CJK.match("速度")` → None（因为「速度」全中文，没有任何「非中文」字符）
→ 列表推导把所有词都滤掉 → `phrases_of()` 恒返回空集
→ 30 个号 / 112,172 条帖，输出「独立说法 0」，一条都没抓到。

**它不抛异常。** 不报错、不 warning、不退出非零，
只是安静地把整个脚本变成空转。跑完还得看输出才知道。

修法 `not RE_CJK.fullmatch(w)`。

## 这个测试管什么

不管业务逻辑（那是 `test_imperative` 的事），只管**「中文判定」这件事本身没被写反**：

- 纯中文 → 算中文
- 含字母/数字/标点 → 不算
- `phrases_of()` 在真实句子上必须**非空**

第三条是关键：只要 `phrases_of("求扩散一下")` 返回空，就说明又写反了。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.scan_rare_phrases import RE_CJK, phrases_of  # noqa: E402


def test_re_cjk_semantics() -> None:
    """`RE_CJK` 匹配「非中文」—— 中文词上必须不匹配。

    注意 `[^\\u4e00-\\u9fa5]` 是**单字符**字符类，所以只能用 `search`/`fullmatch`：
    `fullmatch("abc")` 是 None（一个字符类不吃三个字符），`search("abc")` 才命中。
    """
    assert RE_CJK.search("速度") is None, "「速度」是全中文，不该被 RE_CJK 命中"
    assert RE_CJK.search("abc") is not None, "「abc」不是中文，该被命中"
    assert RE_CJK.search("速a") is not None, "「速a」含非中文，该被命中"
    assert RE_CJK.fullmatch("速度") is None, "全中文 fullmatch 必失败"
    assert RE_CJK.fullmatch("a") is not None, "单字符非中文 fullmatch 命中"


def test_phrases_not_empty() -> None:
    """这条是当初那个 bug 的直接探针：写反了它恒为空。"""
    for s in ("求扩散一下", "请大家帮忙转发", "紧急扩散", "互相转告"):
        got = phrases_of(s)
        assert got, f"phrases_of({s!r}) 返回空 —— 中文判定写反了"


def test_phrases_contains_expected() -> None:
    """命中的词必须真的在句子里，而且要含号召字开头的那段。"""
    got = phrases_of("求扩散一下这条消息")
    assert "求扩散" in got, f"「求扩散」没抓到，实际抓到：{sorted(got)[:10]}"


def test_empty_input() -> None:
    assert phrases_of("") == set()
    assert phrases_of("   ") == set()
    assert phrases_of("!!!???") == set()


def test_no_pure_ascii_words() -> None:
    """英文/数字片段不该出现在结果里 —— 它们没有中文，`not fullmatch` 会滤掉。"""
    got = phrases_of("求扩散 iPhone 15 Pro")
    assert got
    for g in got:
        assert all("\u4e00" <= ch <= "\u9fa5" for ch in g), f"结果里混了非中文：{g}"


def main() -> None:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = fail = 0
    for t in tests:
        try:
            t()
            ok += 1
            print(f"  ✓ {t.__name__}")
        except AssertionError as exc:
            fail += 1
            print(f"  ✗ {t.__name__}  {exc}")
        except Exception as exc:  # noqa: BLE001
            fail += 1
            print(f"  ✗ {t.__name__}  {type(exc).__name__}: {exc}")
    print(f"\n通过 {ok}，失败 {fail}")
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
