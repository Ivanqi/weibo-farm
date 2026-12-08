"""谣言 / 早期谣言 / 水军三个检测器的测试。

钉住的都是**跑错时会静默给出错误数字**的地方：

    - 纯转发不算独立来源（否则四个号转同一条评论 = 「四个号独立说同一件事」）
    - 有材料的断言不是谣言（否则每条新闻都是谣言）
    - 太少的样本给 -1 不是 0（0 会被读成「测了，很干净」）
    - 一个号刷屏不该因为「不到 3 个账号」被判样本不足
    - 跨帖窗口必须吃历史，不能只吃本轮新帖（否则每轮都「没有可比对象」）
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import det_rumor as R          # noqa: E402

# 这些用例测的是「判据本身能不能认出复读」的能力，不是「默认是否报警」。
# 2026-12-07 起议题线默认不再出「未核实说法」结论（人工 30 条 P=0.30），
# 所以在这里把开关打开；默认值由 test_rumor_default_alarm_off 单独钉住。
R.RUMOR_ALARM = True
from src import det_spam as S           # noqa: E402
from src import det_early as E          # noqa: E402


def mk(uid, text, name="", when=None, mid=None):
    if when is None:
        when = _recent("2026-11-13 10:00:00")
    return {"mid": mid or f"{uid}-{abs(hash(text)) % 99999}", "uid": str(uid),
            "name": name or f"u{uid}", "text": text, "when": when,
            "reposts": 0, "comments": 0, "likes": 0}



def _recent(base: str, days: float = 0.0) -> str:
    """把固定日期换成「相对现在」的时间（保持原有 HH:MM:SS，便于断言跨度）。

    fixture 里的 2026-11-13 会随时间推移变旧；`det_spam.MAX_AGE_H=168` 之后
    写死日期会让用例自己过期（2026-12-02 就是这么挂了 4 个）。
    """
    import datetime as _dt
    t = _dt.datetime.strptime(base, "%Y-%m-%d %H:%M:%S")
    today = _dt.datetime.now().replace(hour=t.hour, minute=t.minute, second=t.second,
                                       microsecond=0)
    return (today - _dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


CLAIM = "某乳业公司用皮革水解蛋白冒充奶粉，已经有孩子住院了"


# ---------------------------------------------------------------- 谣言
def test_rumor_detects_shared_claim():
    """五个号各写各的、都没材料 → 抓。"""
    posts = [
        mk(1, CLAIM),
        mk(2, CLAIM + " 太可怕了"),
        mk(3, "听说" + CLAIM[:24]),
        mk(4, CLAIM.replace("住院", "进医院")),
        mk(5, "刚看到有人说" + CLAIM[6:28]),
    ]
    v = R.judge(posts)
    assert v.spread >= 3 if hasattr(v, "spread") else True
    assert v.hit, f"应该判命中，实际 score={v.score} verdict={v.verdict}"
    assert v.score >= 0.5
    assert v.clusters and v.clusters[0].spread >= 3


def test_rumor_material_is_not_rumor():
    """同一件事但每条都给了来源 → 不判谣言。

    这是整个模块最关键的一条：有材料的是「待核新闻」，没材料的才是「谣言」。
    判错的代价是每条正常报道都被报成谣言。
    """
    posts = [
        mk(1, CLAIM + " 来源：@某电视台 报道 https://weibo.com/123"),
        mk(2, CLAIM + " 详见官网通报 https://example.com/notice"),
        mk(3, CLAIM + " 记者获悉 https://news.example.com/a"),
    ]
    v = R.judge(posts)
    assert not v.hit
    assert v.score == 0.0, f"给了材料的应判 0，实际 {v.score}"


def test_rumor_pure_repost_not_independent():
    """四个号纯转同一条评论 → 不算四个独立来源。

    微博的转发链形如 `//@A:内容`，剥掉链子之后剩下的是**作者的话**。
    第一版把这四条当成「四个账号独立说同一件事」，score 冲到 0.75。
    """
    body = "她该感谢新中国，不然这种早就被一梭子了"
    posts = [mk(i, f"//@专业戳轮胎熊律师:{body}") for i in range(4)]
    v = R.judge(posts)
    assert v.clusters, "应该有簇"
    top = v.clusters[0]
    assert top.spread == 0, f"纯转发不该算独立账号，实际 spread={top.spread}"
    assert top.n_reposts == 4
    assert not v.hit


def test_rumor_too_few_posts_is_minus_one():
    v = R.judge([mk(1, CLAIM)])
    assert v.score == -1.0, "样本不足必须给 -1，0 会被读成「测了，不是谣言」"
    assert not v.ok


def test_rumor_html_stripped():
    """断言必须是中文句子，不是 URL 碎片。

    微博原文里 `<a href="...">` 大量被截断（没有闭合 `>`），
    `re.sub(r"<[^<>]*>")` 剥不掉，会残留成 `m.weibo.cn/search?containerid=...`。
    而且 `RE_MATERIAL` 会把残留的 `https://` 当成「有材料」→ 整批数据全判 0。
    """
    junk = "<a href=\"https://m.weibo.cn/search?containerid=231522type%3D1\" data-hide=\"\">"
    posts = [mk(i, junk + CLAIM) for i in range(4)]
    v = R.judge(posts)
    if v.clusters:
        assert "containerid" not in v.clusters[0].claim
        assert "m.weibo.cn" not in v.clusters[0].claim


def test_rumor_hedge_lowers_score():
    """自己说「据说」「网传」的，分数要低 —— 那不是谣言，是转述。"""
    plain = [mk(i, CLAIM) for i in range(1, 6)]
    hedged = [mk(i, "据说" + CLAIM) for i in range(1, 6)]
    a, b = R.judge(plain), R.judge(hedged)
    assert b.score < a.score, f"打了折扣的应该更低：{b.score} vs {a.score}"


def test_rumor_different_claims_not_merged():
    """各说各的不该被合成一簇。"""
    posts = [
        mk(1, "今天天气不错适合出门散步遛狗"),
        mk(2, "这电影节奏太慢看到一半睡着了"),
        mk(3, "地铁早高峰挤得连扶手都抓不到"),
        mk(4, "午饭吃的面条味道还可以价格公道"),
    ]
    v = R.judge(posts)
    assert not v.hit
    if v.clusters:
        assert all(c.spread <= 1 for c in v.clusters)


def test_rumor_paraphrase_not_just_copy():
    """换人重写的同一谣言也要抓。

    这是整个模块第二轮返工的原因。第一版用 4-gram Jaccard（门槛 0.45）
    判「同一断言」，在五种真人说法上最大只有 0.075 —— 一条都进不来。
    而合成场景能到 0.9，只因为那是「同一句 + 后缀」。真实谣言是换人写的：
    某乳业公司用皮革水解蛋白冒充奶粉 / 那个牌子奶粉是用皮鞋做的 /
    皮革下脚料做成蛋白粉掺进奶粉 / 奶粉里掺工业明胶。
    它们的共同点不是字面，是共享具体名词（奶粉、皮革）。
    """
    posts = [
        mk(1, "某乳业公司用皮革水解蛋白冒充奶粉，已经有孩子住院了"),
        mk(2, "听说那个牌子奶粉是用皮鞋做的，小孩喝了进医院"),
        mk(3, "皮革下脚料做成蛋白粉掺进奶粉里，太缺德了"),
        mk(4, "那个牌子的奶粉检测出皮革水解蛋白，好多孩子肾结石"),
        mk(5, "奶粉里掺工业明胶，孩子已经住院了"),
    ]
    v = R.judge(posts)
    assert v.clusters, "应该至少有一个簇"
    assert v.clusters[0].spread >= 3, (
        f"五种说法至少要合进三条，实际 spread={v.clusters[0].spread}")
    assert v.hit


def test_rumor_no_cross_topic_merge():
    """三件不相干的事不能合成一簇。

    名词这个口径的风险是过度合并：微博里任意两条社会议题帖都共享
    「中国」「女人」「孩子」，A~B、B~C 一路连下去能把几十条连成一坨。
    """
    posts = [
        mk(1, "某乳业公司用皮革水解蛋白冒充奶粉，已经有孩子住院了"),
        mk(2, "皮革下脚料做成蛋白粉掺进奶粉里，太缺德了"),
        mk(3, "皮革下脚料做成蛋白粉掺进奶粉里，实在缺德"),
        mk(4, "卫生巾长度普遍缩水，标称290实际只有250"),
        mk(5, "买回来的卫生巾量了一下短了好几厘米"),
        mk(6, "卫生巾偷工减料，说好的长度根本不够"),
        mk(7, "某地化工厂半夜偷排，河水都变色了"),
        mk(8, "化工厂晚上偷偷排污，附近河全黑了"),
        mk(9, "昨晚化工厂排放，河面上全是泡沫"),
    ]
    v = R.judge(posts)
    assert len(v.clusters) >= 3, (
        f"三件事该有三簇，实际 {len(v.clusters)}："
        f"{[(c.spread, c.claim[:16]) for c in v.clusters]}")
    for c in v.clusters:
        assert c.spread <= 4, f"单簇不该超过 4 条（三族各 3 条 + 零碎）：{c.spread}"


def test_rumor_loose_cluster_not_hit():
    """簇内各说各的（cohesion 低）不算谣言。

    并查集能把 70 多条谈同一议题的帖连成一簇：spread 很高、材料很少，
    看起来正是谣言。但那时 cohesion 只有 0.2~0.3 —— 他们说的是同一个话题，
    不是同一条断言。实测真簇 0.35~0.83，链式传染的假簇 0.21~0.32。
    """
    assert R.COH_MIN >= 0.30, "cohesion 门槛不能低于 0.30"
    # 一批只共享「女人」这种泛化词的帖，彼此之间没有共同的具体名词
    posts = [mk(i, t) for i, t in enumerate([
        "这个女人在公司加班到半夜才回家真的很辛苦",
        "那个女人在菜市场买菜的时候把钱包弄丢了",
        "这个女人带孩子去公园玩结果下雨了没带伞",
        "那个女人在健身房练了三个月瘦了十斤",
    ])]
    v = R.judge(posts)
    assert not v.hit, "只共享泛化词的不该判谣言"


# ---------------------------------------------------------------- 水军
def test_spam_repeater_single_account():
    """一个号复制同一句 8 遍 → 必须抓。

    第一版 `judge()` 用「至少 3 个账号」当门槛，正好把最朴素的水军形态
    挡在门外：8 条同号复制被判成「样本不足」。
    """
    same = "这是今天的推荐好物，快来看看吧，链接在评论区，数量有限先到先得"
    posts = [mk(99, same, "刷屏号") for _ in range(8)]
    v = S.judge(posts)
    assert v.ok, "不该判样本不足"
    assert v.hit
    assert v.repeaters and v.repeaters[0].overlap >= 0.9


def test_spam_formation_detected():
    """多账号共推同一组话题 → 阵型。"""
    posts = [
        mk(1000 + i, f"#谁懂谷爱凌这松弛的高级感# #波司登AREAL首店开进德基了# 看到了{i}",
           f"营销号{i}", _recent("2026-11-13 21:0%d:00" % i))
        for i in range(6)
    ]
    posts.append(mk(2000, "今天天气转凉了，多穿点"))
    posts.append(mk(2001, "午饭吃了牛肉面"))
    v = S.judge(posts)
    assert v.ok
    assert v.formations, "应该识别出阵型"
    assert v.formations[0].n_accounts >= 5


def test_spam_normal_posts_not_flagged():
    """各说各的六条 → 不抓。"""
    texts = ["今天天气不错", "午饭吃了面", "地铁好挤", "这电影一般",
             "球赛输了", "加班到十点"]
    posts = [mk(3000 + i, t) for i, t in enumerate(texts)]
    v = S.judge(posts)
    assert not v.hit


def test_spam_too_few_is_minus_one():
    v = S.judge([mk(1, "一句话")])
    assert v.score == -1.0


# ---------------------------------------------------------------- 早期谣言
def test_early_non_claim_skipped():
    """不是断言的帖直接跳过，不进 early 那套判据。"""
    v = E.check(mk(1, "彩礼问题，男朋友这么说怎么办"), _cfg())
    assert not v.ok
    assert "断言" in v.why or "太短" in v.why


def test_early_not_available_returns_minus_one():
    """检测器加载失败时给 -1，不是 0。"""
    saved = E._det, E._err
    E._det, E._err = None, "假装加载失败"
    try:
        v = E.check(mk(1, CLAIM), _cfg())
        assert v.score == -1.0
        assert "不可用" in v.why
    finally:
        E._det, E._err = saved


def test_early_referent_field_is_text():
    """`Referent` 的字段是 (kind, text, how) —— 不是 value。

    猜字段名踩过一次：AttributeError 在 check() 里被兜成 score=-1，
    表现出来是「每条帖都测不了」，看起来像检测器坏了，其实是拼错一个字段。
    """
    from src.early import Referent
    r = Referent(kind="金额", text="3000 万", how="查执行信息公开网")
    assert r.text == "3000 万"
    assert not hasattr(r, "value")


# ---------------------------------------------------------------- 跨帖窗口
def test_batch_detectors_declared():
    """三个跨帖检测器的 kind 必须是 batch —— 否则会被喂「本轮新帖」而不是历史窗口。"""
    from src import detectors as D
    D.build()
    for n in ("rumor", "spam", "whistle"):
        d = D.get(n)
        assert d.kind == "batch", f"{n} 应该吃历史窗口，kind={d.kind}"


def test_post_detectors_declared():
    from src import detectors as D
    D.build()
    for n in ("presup", "irony", "attitude", "early"):
        d = D.get(n)
        assert d.kind == "post", f"{n} 应该逐帖，kind={d.kind}"


# ---------------------------------------------------------------- 辅助
def _cfg():
    from src.config import load
    return load(ROOT / "config.yaml")


# ---------------------------------------------------------------- 告警门槛
def test_verdict_hit_needs_score_not_one_cluster():
    """一个簇像谣言不等于整批告警。

    「全职妈妈好辛苦」三条不同账号的共鸣能过簇级判据（三个账号、没给来源、
    说得像），但整批数据只有 0.3 分。如果 hit 用 any(c.hit)，监控每轮都会
    为这种事响一次，两天就没人看了。
    """
    posts = [mk(i, t) for i, t in enumerate([
        "全职妈妈真的值得所有人尊重",
        "全职妈妈的付出常常被忽视，24小时待命全年无休",
        "这段话说出了多少女人的心酸，所有人都觉得全职妈妈在家就是享福",
    ])]
    v = R.judge(posts)
    assert v.score < 0.60, f"三条共鸣不该到 0.60，实际 {v.score:.3f}"
    assert not v.hit, f"整批只有 {v.score:.3f} 却告警了"


def test_rumor_real_families_still_alarm():
    """把 hit 提到 verdict 级之后，真谣言必须还响。

    这一条是上一条的配重 —— 只有上一条的话，把 hit 改成 return False 也能过。
    """
    cases = {
        "皮革": [
            "某乳业公司用皮革水解蛋白冒充奶粉，已经有孩子住院了",
            "听说那个牌子奶粉是用皮鞋做的，小孩喝了进医院",
            "皮革下脚料做成蛋白粉掺进奶粉里，太缺德了",
            "那个牌子的奶粉检测出皮革水解蛋白，好多孩子肾结石",
            "奶粉里掺工业明胶，孩子已经住院了",
        ],
        # 补到 5 条：3 个账号裸传的谣言只有 0.500 分（breadth=(3-1)/4=0.5），
        # 到不了告警线。这是有意的 —— MIN_CLUSTER=3 是「够格聚类」的下限，
        # 不是「够格告警」的下限。三个号说同一件事在微博上太常见。
        "卫生巾": [
            "卫生巾长度普遍缩水，标称290实际只有250",
            "买回来的卫生巾量了一下短了好几厘米",
            "卫生巾偷工减料，说好的长度根本不够",
            "拆开卫生巾一量，短了四厘米，这不是骗人吗",
            "卫生巾标290实际只有250，太离谱了",
        ],
    }
    for name, texts in cases.items():
        v = R.judge([mk(i, t) for i, t in enumerate(texts)])
        assert v.hit, f"{name}族是该报的谣言，却 hit=False（score {v.score:.3f}）"


def test_gold_clusters_never_alarm():
    """人工判读过的 31 个真实候选簇，正例 0 个 —— 一个都不许报警。

    数据在 data/rumor/tasks_clusters.tsv（c1/c2/c3 是簇里前三条原文）。
    判读结论：三件事被 coh 挡住的 14 个、有来源的同一件事 3 个、复读表态 5 个、
    两三条无关 6 个、关键词搜来的假命中 3 个。没有一个是「在传同一件未经核实的事」。

    这条测试的价值不在 31 这个数字，在它钉住了「真实语料不许因为这些形状响」。
    换参数后跑一遍，就能立刻看出是不是在往过拟合的方向拧。
    """
    f = ROOT / "data" / "rumor" / "tasks_clusters.tsv"
    if not f.exists():
        return
    raw = f.read_text(encoding="utf-8")
    raw = raw.replace(chr(13) + chr(10), chr(10))
    lines = raw.splitlines()
    TAB = chr(9)
    head = lines[0].split(TAB)
    ix = {k: i for i, k in enumerate(head)}
    assert "label" in ix and "c1" in ix, f"表头不认识：{head}"
    n = 0
    alarms = []
    for line in lines[1:]:
        cells = line.split(TAB)
        if len(cells) < len(head):
            continue
        if cells[ix["label"]].strip() not in ("0", "", "0.0"):
            continue
        texts = [cells[ix[k]].strip() for k in ("c1", "c2", "c3") if k in ix]
        texts = [t for t in texts if len(t) >= 12]
        if len(texts) < 2:
            continue
        n += 1
        v = R.judge([mk(i, t, name=cells[ix["topic"]]) for i, t in enumerate(texts)])
        if v.hit:
            alarms.append((cells[ix["id"]], round(v.score, 3)))
    assert n >= 20, f"只读到 {n} 个簇，数据可能坏了"
    assert not alarms, f"{len(alarms)} 个真实负例报警了：{alarms}"


def test_rumor_default_alarm_off():
    """默认配置下，谣言判据不再对议题线下结论（人工验证 P=0.30，见 docs/rules.md R40）。

    这条钉住的是「默认值」：如果哪天有人把 RUMOR_ALARM 的默认改成 True，
    必须同时给出新的验证集，否则就是绕过 R5 直接改阈值。
    """
    import os, importlib
    assert os.environ.get("RUMOR_ALARM") != "1"
    mod = importlib.reload(importlib.import_module("src.det_rumor"))
    assert mod.RUMOR_ALARM is False
    mod.RUMOR_ALARM = True          # 还原，避免影响同进程其他用例


def test_spread_facts_counts_without_verdict():
    """表述扩散只报事实（账号数/帖数/带出处数），不带真伪判断。

    这条钉住 R40 的做法：判定停用后，事实必须还能被算出来并印在卡上；
    如果哪天有人把 spread_facts 改回去「顺手给个 verdict」，
    就等于把没有验证的结论重新塞回来了。
    """
    posts = [{"mid": str(1000 + i), "uid": str(2000 + i), "name": "u%d" % i,
              "text": "某乳业公司用皮革水解蛋白冒充奶粉，已经有人喝出问题了",
              "when_ts": 1765000000 + i * 60} for i in range(6)]
    f = R.spread_facts(posts)
    assert f["n_accounts"] == 6 and f["n_posts"] == 6
    assert set(f) == {"n_accounts", "n_posts", "n_material", "center", "claim"}
