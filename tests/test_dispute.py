"""`src/dispute.py` 的测试。

这个判据的价值全在**「同向剔除」**那一步 —— 没有它，49 条配对断言能捞出
37 组「对辩」，人工看 3 组里 2 组的「传方」其实也是辟谣（转述警方通报）。
所以下面一半用例是在钉「不该报的别报」。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import dispute as D  # noqa: E402
from src.rumor import Post  # noqa: E402

FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global N
    N += 1
    if not cond:
        FAILS.append(f"{name} {detail}")


def P(mid: str, uid: str, text: str) -> Post:
    return Post(mid=mid, uid=uid, name="", verified_type=-1,
                text=text, raw_time="", ts=0.0)


CLAIM = "多地禁用电动车挡风被，最高罚500元"
DEBUNK = '【#今日辟谣#】"多地禁用电动车挡风被，最高罚500元"系谣言，多地交警已回应未发此类通知。'
RUMOR = "多地禁用电动车挡风被，最高罚500元，转发提醒家里人，别被罚了还不知道。"
RELAY = "警方通报：周某编造“某河域多名游泳者死亡”的谣言信息，已被依法采取刑事强制措施。"


def test_claims_of_extracts() -> None:
    got = D._claims_of(DEBUNK)
    check("抽出一条引文", len(got) >= 1, str(got))
    check("引文是断言", got and "挡风被" in got[0], str(got[:1]))


def test_claims_of_short_ignored() -> None:
    check("太短的不算引文", D._claims_of('他说"好的"然后就走了') == [])


def test_is_refuting_normal_order() -> None:
    check("正常语序命中", D._is_refuting(DEBUNK), DEBUNK[:30])


def test_is_refuting_quote_then_neg() -> None:
    check("引文后否定命中", D._is_refuting(RELAY), RELAY[:30])


def test_is_refuting_plain_rumor() -> None:
    check("纯传谣不算", not D._is_refuting(RUMOR), RUMOR[:30])


def test_relay_detected() -> None:
    check("转述通报要剔", D._looks_like_relay(RELAY), RELAY[:30])


def test_relay_not_for_plain_rumor() -> None:
    check("传谣帖不是转述", not D._looks_like_relay(RUMOR), RUMOR[:30])


def test_scan_finds_pair() -> None:
    posts = [P("1", "u1", RUMOR), P("2", "u2", DEBUNK)]
    ds = D.scan(posts)
    check("成对能捞出来", len(ds) >= 1, f"n={len(ds)}")
    if ds:
        check("引文对得上", "挡风被" in ds[0].claim, ds[0].claim)
        check("关联合格", ds[0].link >= D.MIN_LINK, str(ds[0].link))
        check("传方记得住", ds[0].n >= 1, str(ds[0].n))


def test_scan_no_pair_when_same_side() -> None:
    """两边都在辟 —— 没有对辩。这是那一步剔除的直接后果。"""
    other_debunk = '多地交警回应："多地禁用电动车挡风被，最高罚500元"不实，未发此类通知。'
    posts = [P("1", "u1", DEBUNK), P("2", "u2", other_debunk)]
    ds = D.scan(posts)
    check("同向不报", len(ds) == 0, f"n={len(ds)}")


def test_scan_ignores_unrelated() -> None:
    other = "今天天气不错，出门散步去了，顺便买了两斤苹果回来。"
    ds = D.scan([P("1", "u1", other), P("2", "u2", DEBUNK)])
    check("无关帖配不上", len(ds) == 0, f"n={len(ds)}")


def test_scan_dispersion() -> None:
    posts = [P("1", "u1", RUMOR), P("2", "u2", RUMOR), P("3", "u3", RUMOR),
             P("9", "u9", DEBUNK)]
    ds = D.scan(posts)
    if ds:
        check("三个不同号", ds[0].dispersion == 3, str(ds[0].dispersion))
    else:
        check("三个不同号（未成对）", False, "n=0")


def test_scan_empty() -> None:
    check("空输入", D.scan([]) == [])


def test_headline() -> None:
    d = D.Dispute(claim="某说法", refute_mid="r", refute_uid="ur", refute_text="",
                  rumor_mids=["a", "b"], rumor_uids=["u1", "u2"], link=0.8)
    h = d.headline()
    check("标题含数量", "2 条帖" in h, h)
    check("标题含号数", "2 个号" in h, h)
    check("detail 含重合", "80%" in d.detail(), d.detail())


def main() -> None:
    for fn in (
        test_claims_of_extracts, test_claims_of_short_ignored,
        test_is_refuting_normal_order, test_is_refuting_quote_then_neg,
        test_is_refuting_plain_rumor, test_relay_detected,
        test_relay_not_for_plain_rumor, test_scan_finds_pair,
        test_scan_no_pair_when_same_side, test_scan_ignores_unrelated,
        test_scan_dispersion, test_scan_empty, test_headline,
    ):
        fn()
    if FAILS:
        print(f"[dispute] 通过 {N - len(FAILS)}，失败 {len(FAILS)}")
        for f in FAILS:
            print("  ✗", f)
        sys.exit(1)
    print(f"[dispute] 通过 {N}，失败 0")


if __name__ == "__main__":
    main()
