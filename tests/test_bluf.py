"""§0 的「判断三行」与「基线对照」是纯函数，直接测文本，不必跑整张卡（15 分钟）。"""

from src.evidence import baseline_words as BW
from src.evidence.sources import buzz


def _c(**kw):
    base = {"n": 22, "kw": "曝红果被约谈了", "verdict": "未发现协同",
            "small_share": 0.33, "zero_share": 0.42, "dup_share": 0.11,
            "sig": {"hit": False, "why": ""}}
    base.update(kw)
    return base


def test_bluf_has_three_parts():
    lines = buzz.bluf_lines(_c())
    txt = "\n".join(lines)
    assert "**一句话**" in txt
    assert "**置信度：低**" in txt and "六信号未过闸" in txt
    assert "如果我错了" in txt
    # 门槛与口径必须写在卡上，否则「未发现协同」会被读成「干净」
    assert "≥8 帖" in txt and "不代表平台全量" in txt


def test_bluf_upgrades_confidence_when_gate_passes():
    lines = buzz.bluf_lines(_c(n=42, dup_share=0.6, sig={"hit": True, "why": "批次证据（uid_segment）"}))
    txt = "\n".join(lines)
    assert "置信度：高" in txt, txt
    assert "uid_segment" in txt


def test_bluf_flags_small_sample():
    txt = "\n".join(buzz.bluf_lines(_c(n=5)))
    assert "样本只有 5 帖" in txt


def test_baseline_lines_use_percentile_language():
    # 基线文件在 data/vet/baseline_words.json；没有就跳过（不能让出卡依赖它存在）
    if not BW.load():
        return
    lines = buzz.baseline_lines(_c())
    txt = "\n".join(lines)
    assert "对照基线" in txt
    assert "%" in txt or "分位" in txt
    assert "不代表平台全量" not in txt  # 这段只讲分位，不重复口径


def test_pct_handles_missing_baseline():
    BW.PATH = BW.PATH.with_name("__not_exist__.json")
    try:
        assert BW.pct("small_share", 0.5) == ""
        assert BW.line("small_share", 0.5) != ""   # 没基线也要给出「小号率 50%」
    finally:
        BW.PATH = BW.PATH.with_name("baseline_words.json")
