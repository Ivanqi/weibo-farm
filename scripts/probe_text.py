"""把一段文本丢进四个判据，看系统会怎么判（离线，不联网）。

用法：python -m scripts.probe_text data/_scratch/sample_text.txt [议题 ...]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import target_infer as tg          # noqa: E402
from src import presup_clf as pc            # noqa: E402
from src import irony as ir                 # noqa: E402
from src import attitude as at              # noqa: E402
from src import det_rumor as DR             # noqa: E402
from src.whistle import _plain, _texts      # noqa: E402


def main(argv):
    path = argv[0] if argv else "data/_scratch/sample_text.txt"
    raw = Path(path).read_text(encoding="utf-8")
    text = _plain(raw)
    print("原文 %d 字 → 清洗后 %d 字" % (len(raw), len(text)))
    print("前 60 字：" + text[:60].replace("\n", " "))
    print()

    # 1) 靶子：逐帖模型（whistle 里就是这一层）
    ents = tg.predict(text, "bio")
    print("① 靶子（BIO 模型）：", [(e["entity"], e["score"]) for e in ents] or "没抽出实体")
    for topic in argv[1:]:
        terms = tg.targets_for(topic)
        hits = tg.lexicon_hits(text, terms)
        print("   议题「%s」词表命中：%s（表里共 %d 个词）"
              % (topic, hits or "无", len(terms)))
    print()

    # 2) 预设
    v = pc.judge(text)
    print("② 预设：score=%.2f hit=%s" % (v.score, v.hit))
    try:
        from scripts.presup_frame import nouns_of
        print("   名词（预设词）：" + "、".join(list(nouns_of(text))[:8]))
    except Exception as e:                        # noqa: BLE001
        print("   名词抽取失败：", e)
    print()

    # 3) 反讽
    print("③ 反讽：", ir.judge(text) if hasattr(ir, "judge") else "（模块没有 judge）")
    print()

    # 4) 实体 + 褒贬
    items = at.extract(text)
    print("④ 实体 + 褒贬（%d 个）：" % len(items))
    for x in items[:10]:
        print("   %-16s %-4s 分 %.2f 指向 %s"
              % (x.entity, x.polarity, x.score, getattr(x, "opinion", "")))
    print()

    # 5) 谣言前置：是不是断言
    print("⑤ 断言性：is_assertion=%s" % (DR.is_assertion(text) if hasattr(DR, "is_assertion")
                                         else "（没有这个函数）"))
    body = DR._body(text) if hasattr(DR, "_body") else text
    print("   洗掉转发链后 %d 字；带材料=%s；模糊限定=%s"
          % (len(body), DR.has_material(text), DR.is_hedged(text)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
