"""`scripts/pair_sources.py` 的分流逻辑测试。

只测纯函数（`_grams` / `mentions_claim`），不联网。这三个坑是真踩出来的：

1. `client.search` 的字段名是 `user.id` 和 `reposts_count`，不是 `uid` / `reposts`
   —— 取错的话 418 条帖全算成同一个作者、零转发
2. 搜索结果**不是精确匹配**，搜「西安 7.8 级地震」第一条是「济南高校艾滋病」
   —— 不加 `mentions_claim` 的话每条断言都配上同一批无关辟谣帖
3. 正文是 HTML，`@昵称` 在 `<a href>` 里

第 1、3 条要联网才能测，这里只钉住第 2 条的判据边界。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.pair_sources import _grams, mentions_claim  # noqa: E402

FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global N
    N += 1
    if not cond:
        FAILS.append(f"{name} {detail}")


CLAIM = "多地-32℃，一天内温差近50℃？实为iPhone数据异常，气象部门权威回应"


def test_grams_keeps_only_cjk() -> None:
    g = _grams("iPhone天气异常")
    check("只留中文", all(all("\u4e00" <= c <= "\u9fa5" for c in x) for x in g))
    check("长度 4", all(len(x) == 4 for x in g), str(list(g)[:2]))


def test_grams_short_text() -> None:
    check("短于 n 返回空", _grams("天气") == set())
    check("空串", _grams("") == set())


def test_mentions_claim_true() -> None:
    body = "辟谣：网传多地-32℃，一天内温差近50℃，实为iPhone数据异常，气象部门已回应"
    check("相关帖命中", mentions_claim(body, CLAIM), body)


def test_mentions_claim_unrelated() -> None:
    # 真实误报样例：搜地震返回艾滋病辟谣
    body = "辟谣 网传「外地患者来济南高校恶意传播艾滋病」不实详情：近日有网民在群聊中发布信息"
    check("无关帖必须拦住", not mentions_claim(body, CLAIM), body)


def test_mentions_claim_partial() -> None:
    # 只重叠了几个字（「多地」「温度」），没有 4 字以上的连续片段 —— 门槛拦住。
    # **这是有意的**：门槛要的是「至少有半句话是照抄的」，不是「有几个词一样」，
    # 否则「多地」这两个字能把全国新闻全串起来。
    body = "iPhone 天气出现异常，多地温度显示错误"
    check("零散同词不算命中", not mentions_claim(body, CLAIM), body)


def test_mentions_claim_half_sentence() -> None:
    # 真有一整句照抄（>15% 的 4-gram）才算
    body = "辟谣：实为iPhone数据异常，气象部门权威回应已发布"
    check("整句照抄算命中", mentions_claim(body, CLAIM), body)


def test_mentions_claim_empty() -> None:
    check("空正文", not mentions_claim("", CLAIM))
    check("空断言", not mentions_claim("随便一句话", ""))


def test_mentions_claim_threshold_param() -> None:
    body = "iPhone 天气出现异常，多地温度显示错误"
    check("门槛 0.99 拦得住", not mentions_claim(body, CLAIM, min_overlap=0.99))


def main() -> None:
    for fn in (
        test_grams_keeps_only_cjk, test_grams_short_text,
        test_mentions_claim_true, test_mentions_claim_unrelated,
        test_mentions_claim_partial, test_mentions_claim_half_sentence, test_mentions_claim_empty,
        test_mentions_claim_threshold_param,
    ):
        fn()
    if FAILS:
        print(f"[pair_sources] 通过 {N - len(FAILS)}，失败 {len(FAILS)}")
        for f in FAILS:
            print("  ✗", f)
        sys.exit(1)
    print(f"[pair_sources] 通过 {N}，失败 0")


if __name__ == "__main__":
    main()
