"""本地靶子分类器的测试。

## 它测的是一条线：候选生成 → 分类器 → 靶子

规则版 `src/target.py` 在 13 条上只对 4 条，LLM 版对 10/10 但要花钱。
这里测第三条路：**本地 BERT 给候选打分**。

    src/cand.py      候选召回上限 63.8%
    models/target_clf  在 5,229 对上 F1 69.7%（P 64.3% / R 76.1%）

## 为什么阈值是 0.5

留出集上四档对比：

    thr 0.3  P 60.4%  R 77.5%  F1 67.9%
    thr 0.5  P 64.3%  R 76.1%  F1 69.7%   ←
    thr 0.7  P 65.4%  R 71.8%  F1 68.5%
    thr 0.9  P 64.6%  R 59.2%  F1 61.8%

往高推只涨 1 个点精确率，召回掉 4 个点。靶子抽取是「先找出来再人工看」的活，
召回比精确重要。
"""
from __future__ import annotations

import os

from src import cand

MODEL_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "models", "target_clf")

# 五条真实样本，覆盖「该抽出来」和「不该抽出来」两类
POSITIVE = (
    ("我把话撂在这里。这次如果有自媒体出来洗地，出来一个，我点名一个。", "自媒体"),
    ("现在拳师已经无耻到这个程度了吗？", "拳师"),
    ("卫生巾的缺斤少两会造成误差，但某些人男生虚报的身高又刚好弥补了这点", "男生"),
)
NEGATIVE = (
    "今天天气不错，去公园走了一圈",
)

CHECKS: list[str] = []
FAILS: list[str] = []


def check(name: str, cond: bool, note: str = "") -> None:
    CHECKS.append(name)
    if not cond:
        FAILS.append(f"{name}: {note}")


# ── 候选层（不需要模型） ──────────────────────────────────────────

def test_candidates_at_mention() -> None:
    cs = [c[0] for c in cand.candidates("@围脖侠 你们监管的好啊")]
    check("at 昵称进候选", "围脖侠" in cs, cs)


def test_candidates_pronoun_noun_merge() -> None:
    """「这些媒体」要合成一个候选，不是「这些」+「媒体」。"""
    cs = [c[0] for c in cand.candidates("这些媒体又开始统一口径了")]
    check("代词+名词合并", any("媒体" in c for c in cs), cs)


def test_candidates_group_tail() -> None:
    cs = [c[0] for c in cand.candidates("娱乐圈的人别说作假，就算做鸡做鸭也会有人洗地")]
    check("群体标记", any("娱乐圈" in c for c in cs), cs)


def test_candidates_strips_links() -> None:
    cs = [c[0] for c in cand.candidates("看这个 https://t.cn/abc 网页链接 自媒体真行")]
    check("链接不进候选", all("t.cn" not in c for c in cs), cs)


def test_candidates_not_target_filtered() -> None:
    """NOT_TARGET 里的词（我/你/他/这/那…）不能当靶子。"""
    cs = [c[0] for c in cand.candidates("我觉得他说得对")]
    check("代词不进候选", not any(c in ("我", "你", "他") for c in cs), cs)


def test_candidates_empty() -> None:
    check("空串返回空", cand.candidates("") == [])


def test_candidates_short_skipped() -> None:
    """单字候选不要 —— 靶子最短也是 2 字。"""
    cs = [c[0] for c in cand.candidates("今天好")]
    check("单字剔除", all(len(c) >= 2 for c in cs), cs)


# ── 打分层（规则，不需要模型） ────────────────────────────────────

def test_score_at_bonus() -> None:
    """@ 出来的候选分数要高 —— 它是显式指认，几乎不会错。"""
    cs = {(c["entity"]): c for c in cand.score_candidates(
        "@某人 滚吧", cand.candidates("@某人 滚吧"))}
    check("@ 得分 >=2", cs.get("某人", {}).get("score", 0) >= 2.0, cs)


def test_score_hostile_flag() -> None:
    out = cand.score_candidates("这些媒体又开始带节奏", cand.candidates("这些媒体又开始带节奏"))
    check("敌对标记", any(c["hostile"] for c in out), out)


def test_score_neutral_not_hostile() -> None:
    out = cand.score_candidates("今天去了公园", cand.candidates("今天去了公园"))
    check("无敌对标记", not any(c["hostile"] for c in out), out)


# ── 模型层（需要模型目录，没有就跳过） ────────────────────────────

def _model_ready() -> bool:
    return os.path.isfile(os.path.join(MODEL_DIR, "config.json"))


def test_model_dir_exists() -> None:
    check("模型目录存在", os.path.isdir(MODEL_DIR), MODEL_DIR)
    check("有 config.json", os.path.isfile(os.path.join(MODEL_DIR, "config.json")))
    check("有权重", any(f.startswith("model") for f in
                        (os.listdir(MODEL_DIR) if os.path.isdir(MODEL_DIR) else [])))


def test_model_predicts_targets() -> None:
    if not _model_ready():
        check("模型未训练，跳过预测", True)
        return
    from scripts.train_target import predict
    for text, want in POSITIVE:
        got = [d["entity"] for d in predict(text, threshold=0.5)]
        check(f"抽出「{want}」", any(want in g or g in want for g in got), got)


def test_model_resists_noise() -> None:
    if not _model_ready():
        check("模型未训练，跳过噪声", True)
        return
    from scripts.train_target import predict
    for text in NEGATIVE:
        got = predict(text, threshold=0.5)
        check("日常帖不报靶子", got == [], got)


def test_model_prob_range() -> None:
    if not _model_ready():
        check("模型未训练，跳过分值", True)
        return
    from scripts.train_target import predict
    got = predict("这些媒体又开始统一口径了", threshold=0.0, max_n=99)
    check("概率在 0~1", all(0.0 <= d["prob"] <= 1.0 for d in got), got)
    check("按概率降序", all(got[i]["prob"] >= got[i + 1]["prob"]
                          for i in range(len(got) - 1)), got)


def test_model_threshold_monotone() -> None:
    """阈值越高，返回的条目越少（或相等）。"""
    if not _model_ready():
        check("模型未训练，跳过门槛", True)
        return
    from scripts.train_target import predict
    t = "现在拳师已经无耻到这个程度了吗"
    n = [len(predict(t, threshold=x, max_n=99)) for x in (0.1, 0.5, 0.9)]
    check("门槛单调", n[0] >= n[1] >= n[2], n)


def main() -> int:
    for fn in sorted(k for k in globals() if k.startswith("test_")):
        try:
            globals()[fn]()
        except Exception as e:  # noqa: BLE001
            FAILS.append(f"{fn}: {type(e).__name__}: {e}")
    for name in CHECKS:
        pass
    if FAILS:
        print(f"失败 {len(FAILS)}")
        for f in FAILS:
            print("  ✗", f)
        return 1
    print(f"全部通过（{len(CHECKS)} 项）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
