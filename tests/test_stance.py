"""stance 的测试。重点钉三件事：

1. `overlap` 按较短者归一不是 Jaccard（两组长短悬殊时不能用并集）
2. `camp_of` 两边等量命中时算中立（否则任何帖都会被强行分边）
3. `polarization` 在样本不足时必须是 0（不能拿 3 条帖报「对立」）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import stance as S

CHECKS = 0
FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(msg)


def test_enemy_people():
    check(S.enemy_of("你们这些人就是不懂") == ["你们这些人".replace("人", "人")] or
          "你们这些" in S.enemy_of("你们这些人就是不懂"), "该认出「你们这些」")
    check(S.enemy_of("这帮人真行") != [], "该认出「这帮人」")
    check(S.enemy_of("今天天气不错") == [], "普通句不该有假想敌")


def test_enemy_motive():
    check("打拳" in S.enemy_of("又在打拳了"), "该认出打拳")
    check("带节奏" in S.enemy_of("你就是带节奏"), "该认出带节奏")
    check("境外势力" in S.enemy_of("背后是境外势力"), "该认出境外势力")


def test_enemy_irony():
    check("反讽" in S.enemy_of("真是好啊，又是这一套"), "该认出反讽")
    check("反讽" in S.enemy_of("呵呵，说得对"), "呵呵也算反讽")


def test_hostile_needs_both():
    """有假想敌 + 有人身攻击才算 hostile。"""
    check(S.is_hostile("你们这些人真是脑残") is True, "两个都有该判 hostile")
    check(S.is_hostile("你们这些人怎么想的") is False, "只有假想敌不算")
    check(S.is_hostile("这个方案真是脑残") is False, "只有攻击不算")


def test_camp_of_clear():
    keys = {"A": ["免税", "月经贫困"], "B": ["市场行为", "税基"]}
    check(S.camp_of("卫生巾应该免税", keys) == "A", "该分到 A")
    check(S.camp_of("这是市场行为，不能动税基", keys) == "B", "该分到 B")
    check(S.camp_of("今天天气不错", keys) == "", "都不中该返回空")


def test_camp_of_tie_is_neutral():
    """两边等量命中时必须返回空 —— 否则任何帖都会被强行分边。"""
    keys = {"A": ["免税"], "B": ["税基"]}
    check(S.camp_of("免税和税基都要考虑", keys) == "", "等量命中等中立")


def test_overlap_short_normalized():
    """按较短者归一：B 的每个 gram 都在 A 里时必须是 1.0，不是 0.2。"""
    a = ["这是一个很长很长的句子用来测试重合度的计算方式是否正确"]
    b = ["这是一个很长很长的句子"]
    v = S.overlap(a, b)
    check(v == 1.0, f"B 是 A 的子集时该是 1.0，实际 {v}")


def test_overlap_disjoint():
    check(S.overlap(["今天天气不错"], ["完全无关的另一件事"]) == 0.0, "无关该是 0")


def test_overlap_empty():
    check(S.overlap([], ["abc"]) == 0.0, "空侧返回 0")


def test_cross_cite():
    a = ["提到了免税", "没提到的", "又说免税"]
    check(abs(S.cross_cite(a, ["免税"]) - 2 / 3) < 1e-9, "2/3 命中")
    check(S.cross_cite(a, []) == 0.0, "空 keys 返回 0")
    check(S.cross_cite([], ["x"]) == 0.0, "空帖返回 0")


def test_not_enough_is_zero():
    """每边不足 MIN_SIDE 时对立度必须是 0，不能报「对立」。"""
    st = S.Stance(label="t", n_a=3, n_b=3, overlap=0.0, enemy_all=1.0)
    check(st.enough is False, "3 条不该够")
    check(st.polarization == 0.0, "不够样本时对立度该是 0")
    check(st.polarized is False, "不够样本时不该判对立")


def test_polarization_formula():
    st = S.Stance(label="t", n_a=30, n_b=30, overlap=0.0, enemy_all=0.5, cross_ab=0.0, cross_ba=0.0)
    check(st.enough is True, "30 条该够")
    check(abs(st.polarization - 0.5) < 1e-9, f"公式应是 1*0.5*1=0.5，实际 {st.polarization}")
    check(st.polarized is True, "0.5 >= 0.35 该判对立")


def test_polarization_none():
    """说法完全重合 + 没有假想敌 = 不是对立。"""
    st = S.Stance(label="t", n_a=30, n_b=30, overlap=1.0, enemy_all=0.0, cross_ab=0.9, cross_ba=0.9)
    check(st.polarization == 0.0, "重合度高且无敌意时该是 0")
    check(st.polarized is False, "不该判对立")


def test_measure_end_to_end():
    keys = {"A": ["厌女", "物化"], "B": ["打拳", "拳师"]}
    posts = (
        ["这部电影很厌女 女性被物化了"] * 25
        + ["你们这些打拳的真是脑残"] * 25
    )
    st = S.measure("测试", posts, keys)
    check(st.n_a == 25 and st.n_b == 25, f"分边该是 25/25，实际 {st.n_a}/{st.n_b}")
    check(st.enemy_b > st.enemy_a, f"B 边假想敌该更高，实际 {st.enemy_a}/{st.enemy_b}")
    check(st.polarized is True, "该判对立")


def test_note_only_when_polarized():
    calm = S.Stance(label="t", n_a=30, n_b=30, overlap=1.0, enemy_all=0.0)
    check(S.note(calm) == "", "不对立时 note 该返回空串")
    hot = S.Stance(label="t", n_a=30, n_b=30, overlap=0.0, enemy_all=0.6)
    check(S.note(hot) != "", "对立时 note 该有内容")


def test_clean_strips_markup():
    t = S.clean('看看这个 https://t.co/abc #话题# @某人 正文内容')
    check("https" not in t, "该去掉链接")
    check("#话题#" not in t, "该去掉话题")
    check("@某人" not in t, "该去掉 at")
    check("正文内容" in t, "该保留正文")


def run_all() -> None:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()


def main() -> int:
    run_all()
    if not FAILS:
        print(f"stance 全过 ({CHECKS} 项)")
        return 0
    print(f"stance 失败 {len(FAILS)}/{CHECKS}")
    for f in FAILS:
        print("  ✗", f)
    return 1



HOSTILE = [
    "你们这些拳师真是无耻 消防员救人都不管",
    "现在拳师已经无耻到这个程度了吗",
    "电影拍得不错 节奏还行 值得一看",
    "那些打拳的人就是境外势力 收钱办事",
    "今天天气不错 出去走走看看",
    "这帮人就是典型的水军 收钱带节奏",
    "女主角演得挺好 台词也自然",
    "这个双标真是绝了 没救了",
    "剧情有点拖 前半小时太慢",
    "我就说一句 打拳的滚",
]
NEUTRAL = [
    "电影拍得不错 节奏还行 值得一看",
    "今天天气不错 出去走走看看",
    "女主角演得挺好 台词也自然",
    "剧情有点拖 前半小时太慢",
    "配乐比第一部好 结尾有惊喜",
    "朱一龙这次演得挺稳 没有过火",
    "我买了周六的票 准备二刷",
    "这部片的摄影是真的好 海底那段",
]


def test_enemy_density_mixed():
    """10 条里 6 条在打假想敌 → 0.6。"""
    check(abs(S.enemy_density(HOSTILE) - 0.6) < 0.001,
          f"该是 0.6，实际 {S.enemy_density(HOSTILE)}")


def test_enemy_density_neutral_is_zero():
    """全是正常讨论 → 0.0，不是 -1（-1 只表示样本不够）。"""
    check(S.enemy_density(NEUTRAL) == 0.0, f"该是 0.0，实际 {S.enemy_density(NEUTRAL)}")


def test_enemy_density_empty_is_minus_one():
    """空批 / 太少返回 -1，不能返回 0 —— 0 会被读成「一条都没有」。"""
    check(S.enemy_density([]) == -1.0, "空批该是 -1")
    check(S.enemy_density(HOSTILE[:3]) == -1.0, "3 条该是 -1")


def test_enemy_density_short_posts_ignored():
    """<10 字的帖不计入分母（「好」「+1」没有判断价值）。"""
    ps = NEUTRAL + ["好", "+1", "顶", "哈哈哈"]
    check(S.enemy_density(ps) == 0.0, "短帖不该拉低密度")


def test_top_enemies_counts():
    tops = dict(S.top_enemies(HOSTILE))
    check(tops.get("拳师") == 2, f"拳师该出现 2 次，实际 {tops.get('拳师')}")
    check(tops.get("打拳") == 2, f"打拳该出现 2 次，实际 {tops.get('打拳')}")


def test_crowd_note_threshold():
    """密度到门槛才报；不到返回空串（不报噪音）。"""
    n = S.crowd_note(HOSTILE)
    check("假想敌密度 60%" in n, f"该报 60%，实际 {n}")
    check("拳师" in n, f"该带出最常见词，实际 {n}")
    check(S.crowd_note(NEUTRAL) == "", "中性批不该报")
    check(S.crowd_note(HOSTILE[:5]) == "", "样本不够不该报")


def test_crowd_note_min_density_param():
    """门槛可调 —— 0.5 时 0.6 过，0.9 时不过。"""
    check(S.crowd_note(HOSTILE, min_density=0.5) != "", "0.6 该过 0.5")
    check(S.crowd_note(HOSTILE, min_density=0.9) == "", "0.6 不该过 0.9")


if __name__ == "__main__":
    raise SystemExit(main())
