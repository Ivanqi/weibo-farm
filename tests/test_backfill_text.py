"""清洗两条路径必须同源：raw 重算 与 就地重洗 输出相等（且清洗幂等）。"""
from src.mongo_store import plain_text

RAW = [
    '<a href=/n/王子璇 usercard="name=@王子璇">@王子璇</a> 一起选择',
    '好恶心[允悲]<img alt="[允悲',
    'a<br>b<br/>c',
    '纯文本 &quot;引号&quot; &nbsp; 尾',
]


def test_raw_path_equals_inplace_path():
    for raw in RAW:
        from_raw = plain_text(raw)          # = 从 text_raw 重算
        in_place = plain_text(plain_text(raw))  # = 就地重洗（在已清洗文本上再洗一次）
        assert from_raw == in_place, raw


def test_cleaning_is_idempotent():
    for raw in RAW:
        once = plain_text(raw)
        assert plain_text(once) == once, raw


def test_no_tags_left():
    for raw in RAW:
        assert "<" not in plain_text(raw), raw


def test_text_pair_only_stores_raw_when_changed():
    """只有真被改过才存 text_raw —— 95% 的帖没有 HTML，不该白加字段。"""
    import sys
    sys.path.insert(0, ".")
    from src.mongo_store import text_pair
    dirty = text_pair('<a href="/n/x">@x</a> 你好')
    clean = text_pair("你好")
    assert dirty["text"] == "@x 你好" and dirty.get("text_raw")
    assert clean["text"] == "你好" and "text_raw" not in clean
