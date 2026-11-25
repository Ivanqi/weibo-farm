"""src/expert.py 的测试。

每个测试都在钉一条「如果这里改错会静默降级」的假设 —— 不报错、不崩、只是
判据失效。所以断言写的是**具体数值和文案**，不是「有返回值就算过」。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import expert as E  # noqa: E402

FAILS: list[str] = []
CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        FAILS.append(msg)


AUTO = [
    "小偏置碰撞和电池度数是这车的两个关键，AT胎在雪地上表现更好。",
    "小偏置碰撞测试里，电池度数决定了重量分布，AT胎也有影响。",
    "这次试驾我重点看小偏置碰撞，还有电池度数和AT胎。",
    "关于电池度数，小偏置碰撞之后整车溃缩区变了，AT胎抓地力也重要。",
    "小偏置碰撞、电池度数、AT胎，这三项是我每次试车必看的。",
    "这车的小偏置碰撞成绩不错，电池度数也合理，AT胎是选装。",
    "小偏置碰撞没能满分，电池度数偏大，AT胎更适合雪地。",
    "小偏置碰撞 + 电池度数 + AT胎，今天一次说清。",
    "关于小偏置碰撞，我还要补一句电池度数和AT胎的匹配问题。",
    "小偏置碰撞拿了 G，电池度数合理，AT胎抓地够用。",
    "这次赛道实测，小偏置碰撞之后我最关心电池度数的散热曲线，AT胎在湿地上的抓地力也测了。",
    "很多人不知道小偏置碰撞和电池度数为什么互相影响，其实重量分布变了，溃缩区就得重新算。",
    "补一个数据：小偏置碰撞满分里，电池度数的位置比容量更关键，AT胎只是加分项。",
    "关于AT胎，我要补充一点，它在雪地的抓地力和电池度数的低温衰减是两件事。",
    "有朋友问小偏置碰撞的评分细则，我看了下，电池度数占的权重比大家想的高。",
    "最后说一句小偏置碰撞，这条测试线明年会加严，电池度数和AT胎的匹配要求会更高。",
    "今天试驾的重点是小偏置碰撞、电池度数、AT胎三项，其他都是次要的。",
    "小偏置碰撞我讲了三遍了，电池度数和AT胎的配合还是有人问，我再写一次。",
    "这台车的小偏置碰撞成绩、电池度数、AT胎规格，我列个表给大家。",
    "小偏置碰撞和电池度数是硬指标，AT胎属于选装，不影响评分。",
    "关于小偏置碰撞的实测数据，我放在文末，电池度数和AT胎的对比也在那里。",
    "小偏置碰撞这一项，我一直认为比电池度数更值得关注，AT胎只是辅助。",
    "试驾报告的最后一部分：小偏置碰撞、电池度数、AT胎，逐项打分。",
    "再说续航：这台车的续航标称和实际差得不多，轴距也够，底盘调校偏舒适。",
    "悬架的软硬直接影响续航表现，轴距长的车底盘更稳，这是我反复强调的。",
    "续航、轴距、底盘三件事必须一起看，单看续航会误判，悬架也是一样。",
    "底盘的衬套老化会影响续航感知，轴距和悬架的匹配我上个月讲过。",
    "最后聊悬架：轴距不变的前提下，底盘高度调整对续航影响有限。",
]

ORDINARY = [
    "今天天气不错，出去走了走，心情好了很多。",
    "中午吃了一碗面，味道还行，就是有点咸。",
    "看到一条新闻，感觉现在的年轻人都挺不容易的。",
    "周末打算在家躺着，什么都不想干。",
    "朋友推荐了一部电影，说是很好看，准备找时间看。",
    "地铁上人真多，站了一路，腿都酸了。",
    "这个季节的水果挺甜的，买了两斤。",
    "晚上早点睡，明天还要早起。",
]


def test_terms_of_basic():
    """术语是 2~4 字连续片段，`小偏置碰撞` 应该切出多个。"""
    t = E.terms_of("小偏置碰撞测试")
    check("小偏" in t, "2 字片段应包含「小偏」")
    check("小偏置" in t, "3 字片段应包含「小偏置」")
    check("小偏置碰" in t, "4 字片段应包含「小偏置碰」")
    check("置碰撞测" in t, "4 字片段应包含「置碰撞测」")


def test_terms_of_filter_stop():
    """通用词要滤掉，否则每个号的术语集都是同一批功能词。"""
    t = E.terms_of("我们觉得这个事情就是这样")
    check("我们" not in t, "「我们」在 STOP 里")
    check("觉得" not in t, "「觉得」在 STOP 里")
    check("事情" not in t, "「事情」在 STOP 里")


def test_terms_of_strip_url_and_tag():
    """URL 和话题标签不进术语 —— 它们是模板不是内容。"""
    t = E.terms_of("小偏置碰撞 https://t.cn/abc123 #试驾报告# 电池度数")
    check("https" not in t, "URL 应被剥掉")
    check("tcn" not in t, "URL 残留应被剥掉")
    check("试驾" not in t, "话题标签应被剥掉")
    check("电池度" in t, "正常术语应保留")


def test_hit_rate_basic():
    """命中率 = 命中词的字数 / 正文汉字数，按词匹配（jieba 词性标注）。"""
    vocab = frozenset({"偏置", "碰撞", "电池", "度数", "影响"})
    h = E.hit_rate("小偏置碰撞测试里，电池度数决定了重量分布", vocab)
    check(h > 0, f"应命中，实际 {h}")
    check(h <= 1.0, f"不能超过 1.0（旧版曾算出 2.36），实际 {h}")
    # 偏置+碰撞+电池+度数 = 8 字 / 约 20 字
    check(0.2 < h < 0.7, f"应该在 0.2~0.7 之间，实际 {h}")


def test_hit_rate_short_returns_neg():
    """太短的帖返回 -1（不是 0）—— 0 会被当成「术语完全没出现」而误报越界。"""
    vocab = frozenset({"偏置", "碰撞"})
    check(E.hit_rate("短", vocab) == -1.0, "短于 CROSS_MIN_LEN 应返回 -1.0")
    check(E.hit_rate("小偏置碰撞测试拿了G电池度数合理AT胎抓地不错", vocab) >= 0,
          "够长应返回非负")


def test_hit_rate_no_hit():
    """完全不含术语返回 0（不是 -1）。"""
    vocab = frozenset({"偏置", "碰撞"})
    h = E.hit_rate("房价必涨，通胀一定会推高一线城市楼价，这是经济规律", vocab)
    check(h == 0.0, f"不含术语应为 0.0，实际 {h}")


def test_build_profile_expert():
    """术语集建得起来、p90 明显高于门槛。"""
    p = E.build_profile("1192966660", AUTO, name="韩路", followers=500000)
    check(len(p.terms) >= 3, f"术语数 {len(p.terms)} 太少")
    check(p.self_p90 > E.EXPERT_P90, f"p90 {p.self_p90} 应超过门槛")
    check(p.is_expert, "应判为领域号")
    check(p.n_posts == len(AUTO), f"n_posts {p.n_posts}")
    check("碰撞" in p.terms or "偏置" in p.terms, f"「碰撞」或「偏置」应在术语集里，实际 {sorted(p.terms)}")


def test_build_profile_ordinary():
    """泛内容号的 p90 到不了门槛。"""
    p = E.build_profile("999", ORDINARY, name="路人")
    check(not p.is_expert, f"p90 {p.self_p90} 不该判为领域号")


def test_build_profile_too_few():
    """少于 4 条建不出画像，返回空 terms 且 is_expert=False。"""
    p = E.build_profile("1", ["一条帖"], name="x")
    check(p.terms == frozenset(), "术语集应为空")
    check(not p.is_expert, "不该判为领域号")
    check(p.n_posts == 0, "有效帖数应为 0")


def test_is_expert_needs_terms():
    """p90 够但术语太少也不算 —— 否则「反复说同一句话两次」就能骗过门槛。"""
    p = E.ExpertProfile(uid="1", terms=frozenset({"ab"}), self_p90=0.9)
    check(not p.is_expert, "术语 < 30 个不该判为领域号")


def test_reach():
    """影响力 = log10(粉丝+10)。"""
    check(E.ExpertProfile(uid="1", followers=10).reach == 1.3,
          f"10 粉应约 1.3，实际 {E.ExpertProfile(uid='1', followers=10).reach}")
    check(E.ExpertProfile(uid="1", followers=500000).reach == 5.7,
          f"50 万粉应约 5.7，实际 {E.ExpertProfile(uid='1', followers=500000).reach}")
    check(E.ExpertProfile(uid="1", followers=0).reach == 1.0,
          "0 粉 log10(10) = 1.0")


def test_check_in_domain():
    """在本行帖上不报越界。"""
    p = E.build_profile("1192966660", AUTO, name="韩路", followers=500000)
    c = E.check("小偏置碰撞测试拿了G，电池度数合理，AT胎抓地不错", p)
    check(not c.crossed, f"本行帖不该越界，hit={c.hit} drop={c.drop}")
    check(c.hit > 0, "应命中术语")
    check(c.priority == 0.0, "没越界时优先级必须是 0")


def test_check_crossed():
    """越界帖：术语 0 + 数字 + 绝对化 -> crossed，且 alerts 齐。"""
    p = E.build_profile("1192966660", AUTO, name="韩路", followers=500000)
    c = E.check("房价必涨，通胀一定会推高一线城市楼价，有内部人士透露今年必涨30%", p)
    check(c.crossed, f"应判越界，hit={c.hit} drop={c.drop} alerts={c.alerts}")
    check(c.hit == 0.0, f"术语应为 0，实际 {c.hit}")
    check(c.drop == 1.0, f"应全掉，实际 {c.drop}")
    check("数字" in c.alerts, "「30%」应命中数字")
    check("绝对化" in c.alerts, "「一定」应命中绝对化")
    check("模糊归因" in c.alerts, "「内部人士」应命中模糊归因")
    check(c.priority > 0, "越界后优先级应大于 0")


def test_check_short_post_quiet():
    """太短的帖不下结论 —— 不能因为「一条 10 字的帖没术语」就报越界。"""
    p = E.build_profile("1192966660", AUTO, name="韩路", followers=500000)
    c = E.check("涨了", p)
    check(not c.crossed, "短帖不该越界")
    check(c.hit == -1.0, f"短帖 hit 应为 -1.0，实际 {c.hit}")


def test_check_no_alert_not_crossed():
    """术语掉到 0 但没有断言信号 -> 不报。

    这是设计意图：达人发一句「今天心情不好」不该被当成越界发言。
    """
    p = E.build_profile("1192966660", AUTO, name="韩路", followers=500000)
    c = E.check("今天心情不太好，出去散了散步，回来睡了一觉，感觉好多了", p)
    check(c.hit < E.CROSS_HIT, f"术语应很低，实际 {c.hit}")
    check(c.drop > E.CROSS_DROP, f"应掉超过 60%，实际 {c.drop}")
    check(c.alerts == [], f"不该有 alerts，实际 {c.alerts}")
    check(not c.crossed, "没有断言信号不该报越界")


def test_strength_cap():
    """四个信号全中，strength 封顶 1.0（0.45+0.25+0.20+0.10 = 1.00）。"""
    c = E.Crossing(uid="1", alerts=["数字", "绝对化", "模糊归因", "自报资质"])
    check(c.strength == 1.0, f"全中应封顶 1.0，实际 {c.strength}")


def test_suspects_sorted():
    """按优先级倒序，且非领域号不参与。"""
    big = E.build_profile("big", AUTO, name="大V", followers=5000000)
    small = E.build_profile("small", AUTO, name="小号", followers=100)
    junk = E.build_profile("junk", ORDINARY, name="路人", followers=9999999)
    text = "房价必涨，通胀一定会推高一线城市楼价，有内部人士透露今年必涨30%"
    out = E.suspects([(text, small), (text, big), (text, junk)])
    check(len(out) == 2, f"应只留两个领域号，实际 {len(out)}")
    check(out[0].uid == "big", f"粉多的应排前面，实际 {out[0].uid}")
    check(out[0].priority > out[1].priority, "优先级应递减")


def test_suspects_min_priority():
    """min_priority 能过滤低优先级条目。"""
    p = E.build_profile("1", AUTO, name="x", followers=10)
    text = "房价必涨，通胀一定会推高一线城市楼价，现在不买就晚了"
    check(len(E.suspects([(text, p)])) == 1, "不过滤时应命中")
    check(E.suspects([(text, p)], min_priority=99) == [], "门槛 99 应全滤掉")


def test_note():
    n = E.note([])
    check(n == "", "空清单应返回空串")
    p = E.build_profile("1", AUTO, name="韩路", followers=500000)
    c = E.check("房价必涨，通胀一定会推高一线城市楼价，有内部人士透露今年必涨30%", p)
    n = E.note([c])
    check(n.startswith("领域达人越界发言："), f"文案应以「领域达人越界发言：」开头，实际 {n[:20]}")
    check("韩路" in n, "应带名字")
    check("越界" in n, "文案要有「越界」二字")


def test_note_more_count():
    """超过 top 条要带「等 N 个」。"""
    p = E.build_profile("1", AUTO, name="x", followers=100000)
    text = "房价必涨，通胀一定会推高一线城市楼价，有内部人士透露今年必涨30%"
    items = [E.check(text, p), E.check(text, p), E.check(text, p), E.check(text, p)]
    n = E.note(items, top=2)
    check("等 4 个" in n, f"应带「等 4 个」，实际 {n}")


def test_report():
    big = E.build_profile("b", AUTO, name="大V", followers=5000000)
    junk = E.build_profile("j", ORDINARY, name="路人")
    r = E.report([big, junk])
    check("领域号 1" in r, f"应报领域号 1 个，实际：{r[:80]}")
    check("泛内容号 1" in r, "应报泛内容号 1 个")
    check("被排除的" in r, "应列出被排除的")


def test_headline_both_branches():
    """headline 两条分支的文案都要对 —— report 里靠它区分。"""
    p = E.build_profile("1", AUTO, name="韩路", followers=500000)
    check("p90 命中" in p.headline(), f"领域号文案，实际 {p.headline()}")
    q = E.build_profile("2", ORDINARY, name="路人")
    check("不算领域号" in q.headline(), f"泛内容号文案，实际 {q.headline()}")


def main():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            FAILS.append(f"{fn.__name__} 抛异常: {type(exc).__name__}: {exc}")
    print(f"expert 通过 {CHECKS[0] - len(FAILS)}，失败 {len(FAILS)}")
    for f in FAILS:
        print(f"  ✗ {f}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
