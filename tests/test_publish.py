"""二创发布线的本地测试：点评硬检查、卡片图、发布闸门、选帖过滤。

这些测试都不联网：DeepSeek 与微博接口在别处，这里只钉住「本地能判对的东西」。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 2026-11-27：`lint` 开始拦「开头把方法论念出来」的开场白（用户：「这也太 AI 了」），
# 所以这条正面样本改成直接从内容进——它原来以「顺着这个逻辑推一下」开头。
GOOD = ("既然价格能分级，那身高也该分档，"
        "以后相亲先量一下，不够一米八的连自我介绍都省了。")


def test_lint_rejects_too_long():
    from src import talk
    bad = talk.lint("字" * 400)
    assert bad and any("长度" in b for b in bad)


def test_lint_rejects_at_and_links():
    from src import talk
    assert any("@" in b for b in talk.lint("我觉得 @某人 说得对" + "啊" * 40))
    assert any("链接" in b for b in talk.lint("看这个 http://t.cn/abc" + "啊" * 40))


def test_lint_rejects_bad_words_and_group_attack():
    from src import talk
    hit = talk.lint("据说这事肯定是他干的" + "啊" * 40)
    assert any("禁用词" in h for h in hit), hit
    grp = talk.lint("男人都这样" + "啊" * 40)
    assert any("群体归因" in g for g in grp), grp


def test_lint_accepts_normal_comment():
    from src import talk
    assert talk.lint(GOOD) == []


def test_lint_rejects_unpaired_topic_tag():
    from src import talk
    assert any("话题" in b for b in talk.lint("#只有开头没有结尾" + "啊" * 40))


def test_cardimg_renders_png(tmp_path=None):
    from PIL import Image
    from src import cardimg
    out = (Path(tmp_path) if tmp_path else ROOT / "data" / "_scratch") / "t_card.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    p = cardimg.render("今天才知道，业内不建议买500元以下的羽绒服。我建议不要考985以下的大学，"
                       "因为毕业不太好找工作。", name="一只小咸鱼",
                       when="2026-11-27 11:42", out=out)
    assert Path(p).exists() and Path(p).stat().st_size > 5000
    im = Image.open(p)
    assert im.size[0] == cardimg.W
    assert im.size[1] > 300


def test_guard_blocks_when_daily_max_reached():
    from scripts import post_slot as PS

    class C:
        def __init__(self, n):
            self.n = n
        def find(self, *a, **k):
            return self
        def sort(self, *a, **k):
            return [{"at": time.time() - 10}] * self.n

    class D:
        def __init__(self, n):
            self.n = n
        def __getitem__(self, k):
            return C(self.n)

    assert "额度已满" in PS.guard(D(PS.DAILY_MAX), cli=None)
    assert "距上一条" in PS.guard(D(1), cli=None)
    assert PS.guard(D(0), cli=None) != ""      # 无 db 时登录态检查失败，也不该放行


def test_risky_filter_hits_and_misses():
    from scripts import make_post as MP
    assert MP.risky("把JM送进去的不是爱女姐") == "JM"
    assert MP.risky("今天才知道羽绒服要买500以上的") == ""


def test_rank_drops_truncated_and_promo():
    from scripts import make_post as MP
    now = time.time()
    posts = [
        {"mid": "1", "text": "这是一条被截断的正文" * 3, "text_truncated": True,
         "when_ts": now, "likes": 100},
        {"mid": "2", "text": "短", "when_ts": now, "likes": 100},
        {"mid": "3", "text": "我建议不要考985以下的大学，因为毕业不太好找工作。我还建议不要找一万以下的工作。",
         "when_ts": now - 300, "likes": 100},
    ]
    mids = [r["mid"] for r in MP.rank(posts, days=7)]
    assert "1" not in mids and "2" not in mids


def test_topic_tags_picks_three():
    from src import topictags as TT
    tags = TT.pick("好搞笑某些群体觉得那种女性词汇能羞辱到劳拉", "女权主义")
    assert len(tags) == 3
    assert "女性主义" in tags


def test_topic_tags_keep_original():
    from src import topictags as TT
    tags = TT.pick("#职场# 今天才知道羽绒服要买500以上的", "隐形家务")
    assert tags[0] == "职场" and len(tags) == 3


def test_topic_tags_attach_is_even_hash():
    from src import topictags as TT
    text, tags = TT.attach("顺着这个逻辑推一下：既然叫公主是羞辱，那迪士尼得连夜改名。", "彩礼")
    assert text.count("#") % 2 == 0 and len(tags) == 3
    assert text.splitlines()[-1].startswith("#")


def test_risktags_hit_and_category():
    from src import risktags as RT
    assert RT.hit("把JM送进去的不是爱女姐") == ("JM", "缩写")
    assert RT.hit("今天羽绒服要买500以上") == ("", "")
    assert "判刑" in RT.words()


def test_publish_outcomes_measure_shape():
    from src import publish_outcomes as PO

    def fake(url, **k):
        return {"data": {"reposts_count": 3, "comments_count": 4, "attitudes_count": 10}}

    m = PO.measure(fake, {"post_mid": "123", "mid": "456", "at": 0, "fans_before": 5}, fans_now=9)
    assert m["likes"] == 10 and m["reposts"] == 3 and m["fans_delta"] == 4
    assert m["score"] == 10 + 2 * 4 + 3 * 3


def test_publish_outcomes_missing_fans_is_none():
    from src import publish_outcomes as PO
    m = PO.measure(lambda u, **k: {}, {"post_mid": "1", "at": 0}, fans_now=None)
    assert m["fans_delta"] is None and m["ok"] is False
