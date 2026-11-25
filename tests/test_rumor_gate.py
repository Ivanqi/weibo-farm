"""句级分类器的「每议题过闸下限」。

背景：2026-11-24 卫生巾议题 60 句过闸 0 句 —— 那个议题 88% 是电商文案，
分类器全挡掉了。整议题一句不剩会被读成「这个议题没有说法在传」，所以加了
CLAIM_FLOOR：判据挡光时，按 p_fact 从高到低补回若干句，并在 gate 里记 n_refill。

这里测的是兜底逻辑本身，不加载模型（把 `_clf_keep` / `_clf_score` 换掉）。
"""

from src import det_rumor as DR

TEXTS = [
    "2026年11月20日官方通报某公司用工业明胶生产奶粉，涉及金额1200万元",
    "2026年11月20日官方通报某公司用工业明胶生产奶粉，涉及金额1200万元",
    "2026年11月21日警方通报该厂用皮革下脚料做蛋白粉，涉案800万元",
    "2026年11月21日警方通报该厂用皮革下脚料做蛋白粉，涉案800万元",
    "据新京报报道，医院接诊中毒患者13人，其中3人重症",
    "据新京报报道，医院接诊中毒患者13人，其中3人重症",
]


def _posts(n: int = 6):
    return [{"uid": str(i + 1), "name": f"u{i+1}", "mid": str(1000 + i),
             "text": TEXTS[i % len(TEXTS)]} for i in range(n)]


class _Patch:
    """临时改模块属性，退出还原。"""

    def __init__(self, **kw):
        self.kw = kw
        self.old = {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = getattr(DR, k)
            setattr(DR, k, v)
        return self

    def __exit__(self, *exc):
        for k, v in self.old.items():
            setattr(DR, k, v)
        return False


def test_floor_refills_when_classifier_kills_everything():
    """过闸 0 句时按下限补回，并且 gate 里记下补了几条。"""
    gate: dict = {}
    with _Patch(RUMOR_SENT_CLF=True, CLAIM_FLOOR=4,
                _clf_keep=lambda t: False, _clf_score=lambda t: 0.9):
        cs = DR.clusters(_posts(6), gate_out=gate)
    assert cs, "补回后应该有簇，实际一个都没有"
    assert gate["n_kept"] >= 4, gate
    assert gate["n_refill"] >= 1, gate
    assert gate["n_dropped"] == 6, gate


def test_no_floor_means_empty_when_all_gated_out():
    """下限设 0（关掉兜底）时，全挡光就是空 —— 证明兜底是它带来的。"""
    gate: dict = {}
    with _Patch(RUMOR_SENT_CLF=True, CLAIM_FLOOR=0,
                _clf_keep=lambda t: False, _clf_score=lambda t: 0.9):
        cs = DR.clusters(_posts(6), gate_out=gate)
    assert cs == [], f"下限 0 不该补回，实际 {len(cs)} 个簇"
    assert gate["n_refill"] == 0, gate


def test_floor_not_triggered_when_enough_pass():
    """过闸够多时不补：n_refill 必须是 0，别把没过闸的句子混进来。"""
    gate: dict = {}
    with _Patch(RUMOR_SENT_CLF=True, CLAIM_FLOOR=2,
                _clf_keep=lambda t: True, _clf_score=lambda t: 0.1):
        cs = DR.clusters(_posts(6), gate_out=gate)
    assert cs, "全放行时应该有簇"
    assert gate["n_refill"] == 0, gate
    assert gate["n_kept"] == 6, gate


def test_gate_off_counts_candidates_but_drops_nothing():
    """不开分类器时 considered 仍记候选句数，但 dropped/refill 必须为 0。

    considered 的口径是「切出多少句候选」，不是「过闸看了多少句」——
    证据卡要展示的是「155 句候选里 8 句进线」，关掉闸时它就等于 kept。
    """
    gate: dict = {}
    with _Patch(RUMOR_SENT_CLF=False):
        DR.clusters(_posts(6), gate_out=gate)
    assert gate["n_considered"] == 6, gate
    assert gate["n_dropped"] == 0, gate
    assert gate["n_refill"] == 0, gate


def test_judge_passes_gate_into_detail():
    """judge() 要把 gate 带进 Verdict，否则证据卡看不到「挡掉了多少」。"""
    with _Patch(RUMOR_SENT_CLF=True, CLAIM_FLOOR=3,
                _clf_keep=lambda t: False, _clf_score=lambda t: 0.8):
        v = DR.judge(_posts(6))
    d = v.detail()
    assert "gate" in d, d.keys()
    assert d["gate"]["n_dropped"] == 6, d["gate"]
    assert d["gate"]["floor"] == 3, d["gate"]
