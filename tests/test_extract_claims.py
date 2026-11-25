"""断言抽取的测试。

`scripts/extract_claims.py` 有两个容易写错的地方：

1. **抽出来的东西本身可能是辟谣声明。** `RE_CLAIM` 只要前面有「称/说」，
   辟谣帖里「公司称："纯属虚构，系恶意造谣"」就会被当成断言抽出来。
   第一版 925 条里有 287 条是这类噪声。

2. **标题式那条路会把话题当成断言。** `#多地店老板带伤摆拍被顾客殴打#`
   是新闻标题，不是假说法 —— 假说法是「多地店老板带伤摆拍」。

这两条都是「不报错只降级」，所以必须有测试钉住。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import extract_claims as EC  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if not cond:
        FAILS.append(f"{name}{'  ' + detail if detail else ''}")


def claims_of(text: str, min_len: int = 8) -> list[str]:
    return [c for c, _ in EC.from_text(text, min_len)]


# ── 两条路各抽得出来 ─────────────────────────────────────────────────────

def test_claim_path() -> None:
    """引述式：「大V 声称："XXX"」→ 抽 XXX。"""
    t = '大V@董藩 以"询问式"发帖，声称："王虹是绩点末位勉强毕业"'
    got = claims_of(t)
    check("test_claim_path", any("绩点末位" in c for c in got), str(got))


def test_title_path() -> None:
    """标题式：「【网传"XXX"系误读】」→ 抽 XXX 并剥掉「网传」「系误读」。"""
    t = '【网传"禁止教师用AI备课"系误读（2026·10·14）】详情见链接'
    got = claims_of(t)
    check("test_title_path", any("禁止教师用AI备课" == c for c in got), str(got))


def test_title_strip_prefix() -> None:
    """「网传」「辟谣」「求证」这类前缀要剥掉，否则断言以元词开头。"""
    t = "【辟谣：某地发生7.8级地震】"
    got = claims_of(t)
    for c in got:
        check("test_title_strip_prefix", not c.startswith(("辟谣", "网传", "求证")), c)
    check("test_title_strip_prefix_nonempty", bool(got), "一条都没抽出来")


# ── 四个过滤条件 ────────────────────────────────────────────────────────

def test_filter_debunk_claim() -> None:
    """**最关键的一条**：抽出来的东西本身是辟谣声明，必须丢。

    「公司称："纯属虚构，系恶意造谣"」—— 前面有「称」，会被 RE_CLAIM 抽中，
    但它明明是辟谣。
    """
    t = '关于创始人信息，公司称："纯属虚构，系恶意造谣，我们已向公安机关报案"'
    got = claims_of(t)
    bad = [c for c in got if "恶意造谣" in c]
    check("test_filter_debunk_claim", not bad, f"噪声没被过滤: {bad}")


def test_filter_too_long() -> None:
    """超过 90 字的是文章不是断言。"""
    long = "某" * 200
    t = f'某人称："{long}"'
    check("test_filter_too_long", claims_of(t) == [], str(claims_of(t))[:80])


def test_filter_question() -> None:
    """问号结尾是设问，不是断言。"""
    t = "【静脉曲张袜可以当瘦腿神器？】不能"
    got = claims_of(t)
    check("test_filter_question", not any(c.endswith("？") for c in got), str(got))


def test_filter_ascii_only() -> None:
    """汉字占比不到一半的是编号或链接残渣。"""
    t = '详见 https://example.com/abc123def456'
    check("test_filter_ascii_only", claims_of(t) == [], str(claims_of(t))[:60])


def test_filter_multi_sentence() -> None:
    """超过两个句号的是段落，不是断言。"""
    t = '他说："这是第一句。这是第二句。这是第三句。"'
    got = claims_of(t)
    check("test_filter_multi_sentence", not any(c.count("。") > 1 for c in got), str(got))


# ── 边界 ────────────────────────────────────────────────────────────────

def test_empty() -> None:
    check("test_empty", EC.from_text("", 8) == [])
    check("test_empty_none", EC.from_text(None, 8) == [])  # type: ignore[arg-type]


def test_min_len_respected() -> None:
    """`min_len` 只管 `_ok()`，`RE_CLAIM` 自己硬编码了 8 字下限。

    所以传 `--min-len 2` 抽不出「短句」—— 这是两层门槛，不是一层。
    """
    t = '他称："短句"'
    check("test_min_len_respected", claims_of(t, 8) == [])
    # RE_CLAIM 要求引号内 8~120 字，2 字的「短句」在正则层就被挡了
    check("test_min_len_respected_2", claims_of(t, 2) == [], str(claims_of(t, 2)))

    # 8 字以上能过正则、也能过 _ok()
    t2 = '他称："某地发生了大地震"'
    check("test_min_len_respected_3", claims_of(t2, 6) != [], str(claims_of(t2, 6)))


def test_dedup_in_main() -> None:
    """同一条断言在一条帖里出现两次，`from_text` 会返回两条，
    去重是 `main()` 的职责 —— 这里只确认 `from_text` 不自己去重。"""
    t = '他称："某地发生8.5级地震" 又说："某地发生8.5级地震"'
    got = claims_of(t)
    check("test_dedup_in_main", got.count("某地发生8.5级地震") == 2, str(got))


def main() -> int:
    n = 0
    for fn in list(globals().values()):
        if callable(fn) and getattr(fn, "__name__", "").startswith("test_"):
            n += fn.__code__.co_consts.count(None) and 0 or 0
            fn()
    total = len([k for k in globals() if k.startswith("test_")])
    # 每个 test 函数里有 1~3 个 check，用 FAILS 长度反推通过数不准，
    # 所以只报「函数数」和「失败数」
    print(f"[断言抽取] 函数 {total}，失败 {len(FAILS)}")
    for f in FAILS:
        print("  ✗", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
