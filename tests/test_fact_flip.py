"""谓词反转 + 转述两档的测试。

这两个函数是帖级标注 551 条烧出来的：

    rumor 侧 179 条里，人眼确认「在传」只有 45 条（25.1%），
    109 条（60.9%）其实在辟谣，而三层判据全漏 109 条。

漏的是两种写法，各对应这里一个函数：

    1. 谓词反转  断言「…案未破」→ 帖子「…案告破」   ← 一个否定词都没有
    2. 转述      机构号「记者从…获悉」              ← 有立场的是信源不是作者

这两个都不能塞进 `is_debunk()`：第一个不是否定，第二个既不是否定也不是传播。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import negation as N  # noqa: E402

FAILS: list[str] = []
CHECKS = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(f"{name}{'  ' + detail if detail else ''}")


# ── fact_flip ────────────────────────────────────────────────────────────

def test_flip_case_unsolved() -> None:
    """断言「未破」+ 帖子「告破」→ 命中。

    这是 `@南方都市报` / `@扬子晚报` / `@晋城通` 三条真实帖的形状。
    """
    claim = "某抢劫杀人案件未破"
    body = "【#32年前南京抢劫杀人案告破#】两名犯罪嫌疑人被抓获归案"
    hit = N.fact_flip(body, claim)
    check("test_flip_case_unsolved", hit == "告破", f"got {hit!r}")


def test_flip_no_neg_in_claim() -> None:
    """断言是肯定式时，帖子里的「告破」不算反转。

    不然「某案告破」这条新闻配断言「某案告破」会被算成辟谣 —— 它在复述。
    """
    check("test_flip_no_neg_in_claim",
          N.fact_flip("某抢劫杀人案告破", "某抢劫杀人案告破") == "")


def test_flip_reverse_direction() -> None:
    """方向是单向的：断言「告破」+ 帖子「未破」不算。

    我们只关心「帖子在打断言的脸」，反过来是另一件事（那个断言本身可疑）。
    注意签名是 `fact_flip(body, claim)` —— 第一个参数是帖子正文，第二个是断言。
    """
    check("test_flip_reverse_direction",
          N.fact_flip("案件告破", "案件未破") != "")
    check("test_flip_reverse_direction_2",
          N.fact_flip("案件未破", "案件告破") == "")


def test_flip_ban_read_as_misread() -> None:
    """断言「禁止」+ 帖子「系误读」→ 命中。

    `@翠屏融媒`「【网传"禁止教师用AI备课"系误读】」的实际形状。
    """
    check("test_flip_ban_read_as_misread",
          N.fact_flip("网传禁止教师用AI备课系误读", "禁止教师用AI备课") == "误读")


def test_flip_empty() -> None:
    check("test_flip_empty_1", N.fact_flip("", "案件告破") == "")
    check("test_flip_empty_2", N.fact_flip("案件告破", "") == "")
    check("test_flip_empty_3", N.fact_flip("", "") == "")


def test_flip_unrelated() -> None:
    """断言和帖子各说各的，不能因为都含「案」字就命中。"""
    check("test_flip_unrelated",
          N.fact_flip("今天天气很好", "案件告破") == "")


def test_flip_multi_pair() -> None:
    """词对表有四组，各组独立。断言「取消」+ 帖子「恢复」也该命中。"""
    check("test_flip_multi_pair",
          N.fact_flip("演唱会恢复举办", "演唱会取消") == "恢复")


# ── is_mention ───────────────────────────────────────────────────────────

def test_mention_org_with_report_verb() -> None:
    """机构号 + 报道动词 → 转述。

    `@南方都市报`「4月3日，南都N视频记者从南京市公安局获悉…」的形状。
    """
    body = "记者从南京市公安局获悉，3月，南京警方在安徽省旌德县将两名犯罪嫌疑人抓获"
    check("test_mention_org_with_report_verb", N.is_mention(body, "3"))


def test_mention_org_without_verb() -> None:
    """机构号但没报道动词 → **仍然是转述**（第三条规则：不表态的机构号是通报）。

    实测依据：`pairs_v2.jsonl` 里机构号落在 rumor 侧的 38 条，逐条看下来
    几乎全既不在传也不在辟，而是官方在发布原始信息：

        @陕西省地震局  【陕西省地震局】陕西地震台网正式测定…
        @辽源发布     静脉曲张袜可以当瘦腿神器？（来源：吉林网络举报）

    它们没有否定词所以进不了 debunk；也不在传谣却算进 rumor 侧 —— 就是这个缝
    让 pairing 的 rumor 侧掺了脏数据。
    """
    body = "这种做法就是错的，必须立刻停止"
    check("test_mention_org_without_verb", N.is_mention(body, "3"))


def test_mention_org_negated_stays_debunk() -> None:
    """机构号**表了态**就不能算转述 —— 否则它的辟谣帖会被踢出 debunk。

    这是 `negated` 参数存在的唯一理由。
    """
    body = "经查证，该消息不属实"
    check("test_mention_org_negated", not N.is_mention(body, "3", negated=True))
    check("test_mention_org_negated_2", N.is_mention(body, "3", negated=False))


def test_mention_personal_with_verb() -> None:
    """个人号（verified_type=0 / -1）即使写了「获悉」也不算转述。

    判据的第一条要求机构认证，个人号的自述不构成「我在转述官方消息」。
    """
    body = "记者从朋友那获悉，这事多半是真的"
    check("test_mention_personal_with_verb", not N.is_mention(body, "-1"))
    check("test_mention_personal_with_verb_0", not N.is_mention(body, "0"))


def test_mention_various_org_types() -> None:
    """1 政府 / 2 企业 / 3 媒体 / 7 官方 都算；200（微博个人认证）不算。"""
    body = "通报称，该消息不属实"
    for vt in ("1", "2", "3", "7"):
        check(f"test_mention_vt_{vt}", N.is_mention(body, vt))
    check("test_mention_vt_200", not N.is_mention(body, "200"))


def test_mention_empty() -> None:
    check("test_mention_empty", not N.is_mention("", "3"))
    check("test_mention_no_vt", not N.is_mention("记者从现场获悉", ""))


# ── 与三层判据的关系 ──────────────────────────────────────────────────────

def test_flip_not_covered_by_negation() -> None:
    """`fact_flip` 命中的帖，三层否定判据必须仍然判不出来。

    这是这一档存在的**唯一理由**。如果哪天 `is_debunk` 也能抓到它，
    说明词表被扩过头了，`fact_flip` 就该删。
    """
    claim = "某抢劫杀人案件未破"
    body = "【#32年前南京抢劫杀人案告破#】两名犯罪嫌疑人被抓获归案"
    neg = (N.is_debunk(body) or N.is_debunk_report(body) or N.is_refute_post(body))
    check("test_flip_not_covered_by_negation", not neg,
          "三层判据已经能抓，fact_flip 是冗余的")
    check("test_flip_not_covered_by_negation_2", N.fact_flip(body, claim) != "")


def test_mention_not_counted_as_rumor() -> None:
    """转述帖不能被 `is_false_claim_post` 当成「在传谣」。

    `is_false_claim_post` 只说「没在辟」，不说「在传」—— 转述正好落在这个缝里。
    这就是 `classify` 必须有三档的原因。
    """
    body = "记者从南京市公安局获悉，该案已告破"
    check("test_mention_not_counted_as_rumor", N.is_false_claim_post(body))
    check("test_mention_not_counted_as_rumor_2", N.is_mention(body, "3"))


def main() -> int:
    for fn in list(globals().values()):
        if callable(fn) and getattr(fn, "__name__", "").startswith("test_"):
            fn()
    bad = len(FAILS)
    print(f"[谓词反转+转述] 通过 {CHECKS - bad}，失败 {bad}")
    for f in FAILS:
        print("  ✗", f)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
