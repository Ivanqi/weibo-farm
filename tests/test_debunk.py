"""否认句判定与锚点配对（2026-12-03 加）。

这组用例全部来自今天实测踩到的坑，不是假想的：

- 日期当锚点：`12月` 这种「数字」在任意两条新闻里都会重合，第一版拿它配对，
  2709 个说法簇配出 288 对，人工看全是假的。
- 小写英文当锚点：`Love`/`Reaction`/`tion` 同理，配出 23 对仍然全假。
- 通用短语当锚点：`把上市公司`/`专案组正在侦办` 也是到处都有。
- 填充词让同一起事件对不上：`哈尔滨涉事洗浴中心` vs `哈尔滨一洗浴中心`。

所以这里的断言是「哪些必须不算锚点」，而不是「哪些必须配上」——后者在没有
实体识别的条件下我们做不到，宁可不出对。
"""

from src import debunk as D


def test_date_is_not_anchor():
    a = "据当地消息，12月1日网传哈尔滨涉事洗浴中心相关警方通报为谣言"
    b = "12月1日杭州大厦银杏扶梯迎来最佳观赏期"
    r = D.match_anchored(a, b)
    assert r["ok"] is False, r
    assert not any("月" in x or "日" in x for x in r["strong"]), r["strong"]


def test_lowercase_latin_is_not_anchor():
    a = "先澄清一个关键身份，不是节目嘉宾，而是一位 reaction 博主"
    b = "我的有罪之人第8集reaction身份掉马的时机出人意料"
    r = D.match_anchored(a, b)
    assert r["ok"] is False, r


def test_generic_phrase_is_not_anchor():
    a = "之前还出来辟谣没事，如今警方已经实锤刑拘，专案组正在侦办"
    b = "长沙24岁女主播在住处遇害，专案组正在侦办"
    r = D.match_anchored(a, b)
    assert r["ok"] is False, r


def test_filler_stripped_same_event_matches():
    a = "网传哈尔滨涉事洗浴中心相关警方通报为谣言"
    b = "哈尔滨一洗浴中心多人一氧化碳中毒冲上热搜"
    r = D.match_anchored(a, b)
    assert r["ok"] is True, r


def test_roundup_slogan_dropped():
    assert D.items_of("不信谣不传谣，网络不是法外之地。", trusted=True) == []
    items = D.items_of("【网传“重庆放3天雪假”】经核实为不实信息。", trusted=True)
    assert items and "雪假" in items[0], items
