"""罕见号召措辞。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import src.imperative as im

OK = FAIL = 0


def ck(cond: bool, msg: str) -> None:
    global OK, FAIL
    if cond:
        OK += 1
    else:
        FAIL += 1
        print(f"  ✗ {msg}")


# 假基线：频率按实测抽样那批数量级造
def fake_base() -> dict[str, im.Hit]:
    rows = [
        ("紧急扩散", "扩散", 12, 12 / 5_000_000),      # 2.4e-6  极稀有
        ("求转发", "扩散", 1, 1 / 5_000_000),          # 2e-7    极稀有
        ("转发周知", "扩散", 207, 207 / 586_461),       # 3.5e-4  稀有
        ("求扩散", "扩散", 300, 3e-4),                  # 稀有
        ("扩散", "扩散", 519, 519 / 586_461),           # 8.8e-4  不稀有
        ("一定", "断言", 7626, 0.013),                  # 高频
        ("注意", "警示", 4906, 0.0084),                 # 高频
        ("据说", "含糊源", 668, 668 / 586_461),         # 1.1e-3 不稀有
        ("求证", "求证", 44, 44 / 586_461),             # 7.5e-5  稀有
        ("紧急", "紧急", 1200, 2e-3),                    # 不稀有
    ]
    return {w: im.Hit(word=w, group=g, n=n, rate=r) for w, g, n, r in rows}


def test_rare() -> None:
    b = fake_base()
    ck(b["紧急扩散"].rare, "紧急扩散该算稀有")
    ck(not b["一定"].rare, "一定不该算稀有")
    ck(not b["注意"].rare, "注意不该算稀有")
    ck(b["转发周知"].rare, "转发周知该算稀有")
    ck(b["求证"].rare, "求证该算稀有")


def test_lift() -> None:
    b = fake_base()
    ck(b["求转发"].lift > b["紧急扩散"].lift, "更罕见的 lift 更高")
    # rate=0 不返回 inf
    z = im.Hit("没人说过的话", "扩散", 0, 0.0)
    ck(z.lift == 1e7, f"rate=0 按 1e-7 算：{z.lift}")
    ck(z.rare, "rate=0 是稀有")


def test_scored_groups_only() -> None:
    b = fake_base()
    ck(b["紧急扩散"].scored, "扩散组 + 稀有 → 打分")
    # 「求证」在 SCORED_EXCLUDE 里 —— 真人是日常用法（「记者求证」），
    # 10,016 条真实热搜里它误报最多，所以不进分数。
    ck(not b["求证"].scored, "「求证」被排除，不打分")
    ck(b["求扩散"].scored, "「求扩散」该打分")
    ck(not b["一定"].scored, "断言组不打分")
    ck(not b["注意"].scored, "警示组不打分")
    # 含糊源即使稀有也不打分
    ck(not b["据说"].scored, "含糊源不打分")


def test_scan() -> None:
    b = fake_base()
    hits = im.scan("紧急扩散！这个事情一定要看，据说有三个人", b)
    names = [h.word for h in hits]
    ck(len(hits) == 3, f"命中 3 个词（子串已去重），实际 {len(hits)}: {names}")
    ck(hits[0].word == "紧急扩散", f"最罕见的排第一：{hits[0].word}")
    ck("扩散" not in names, f"「扩散」被「紧急扩散」包含，应去掉：{names}")
    ck("紧急" not in names, f"「紧急」被「紧急扩散」包含，应去掉：{names}")
    ck(im.scan("", b) == [], "空文本")
    ck(im.scan("紧急扩散", {}) == [], "空基线不命中")


def test_score() -> None:
    b = fake_base()
    s1, h1 = im.score("紧急扩散！孩子走丢了", b)
    ck(s1 > 0.5, f"极稀有词分数该高：{s1:.3f}")
    s2, _ = im.score("一定要注意安全", b)
    ck(s2 == 0.0, f"高频词不产生分数：{s2}")
    s3, _ = im.score("据说今天下雨", b)
    ck(s3 == 0.0, f"含糊源不打分：{s3}")
    # 正常帖
    s4, h4 = im.score("今天去公园散步了，天气很好", b)
    ck(s4 == 0.0 and h4 == [], "正常帖零分")
    # 只取最罕见那个，不累加
    s5, h5 = im.score("紧急扩散 求转发 转发周知", b)
    s6, _ = im.score("求转发", b)
    ck(abs(s5 - s6) < 1e-9, f"多个词不累加（{s5:.3f} vs {s6:.3f}）")
    ck(len(h5) == 3, f"但 hit 列表保留全部：{len(h5)}")


def test_evidence() -> None:
    b = fake_base()
    _, h = im.score("紧急扩散！", b)
    e = im.evidence(h)
    ck("紧急扩散" in e, f"evidence 带词：{e}")
    ck("倍" in e, f"evidence 带倍数：{e}")
    ck(im.evidence([]) == "", "空 hit 返回空串")
    _, h2 = im.score("一定要注意", b)
    ck(im.evidence(h2) == "", "只有非打分词时返回空串")


def test_load_missing() -> None:
    ck(im.load("nope/not/here.json") == {}, "文件不存在返回空 dict")


def test_load_real() -> None:
    b = im.load()
    if not b:
        print("  （基线还没生成，跳过真实加载检查）")
        return
    ck(len(b) > 30, f"基线词数 {len(b)}")
    ck(any(h.rare for h in b.values()), "至少有一个稀有词")
    print(f"  基线 {len(b)} 个词，最罕见的：{min(b.values(), key=lambda h: h.rate).word}")


def main() -> int:
    for fn in (test_rare, test_lift, test_scored_groups_only, test_scan,
               test_score, test_evidence, test_load_missing, test_load_real):
        print(f"[{fn.__name__}]")
        fn()
    print(f"\n通过 {OK}，失败 {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
