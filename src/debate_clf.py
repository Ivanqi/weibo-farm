"""「要求 / 辩护 / 无」句子分类器（`models/debate_clf`，WSL 训的 roberta-wwm-ext）。

为什么要有模型：
  规则版在 141 条人工验收集上「要求」62%、「辩护」75%、「论证链」27% —— 论证链整段
  被关掉，要求/辩护勉强能用。换成模型后（同一批人工 gold，只评一次）：

    要求 P 0.964 · R 0.900
    辩护 P 0.882 · R 0.938
    无   P 0.969 · R 0.979

  所以现在 `arguments.digest` 走模型，规则只在模型加载失败时兜底（`DEBATE_CLF=0` 可强制关）。

注意（写在代码里，免得以后误读）：
  * 训练集是**弱标注**（规则打的 1,715 句），所以模型上限受规则定义影响 —— 它学的是
    「什么样的话在要求/辩护」，不是「谁对谁错」。
  * gold 141 条被看过 3 次用于调类别权重，真实水平可能比上表低几个点；要更硬结论需
    再标一批 200 条只用一次的验收集。
"""
from __future__ import annotations

import os
from pathlib import Path

LABELS = ["要求", "辩护", "无"]
MAXLEN = 72
_MODEL = None
_TOK = None
_FAILED = False


def _dir() -> Path:
    return Path(__file__).resolve().parents[1] / "models" / "debate_clf"


def available() -> bool:
    """**默认关**，要显式 `DEBATE_CLF_MODEL=1` 才用。

    为什么关：模型在人工 gold（141 条）上过关（要求 P .93/R .90、辩护 P .92/R .75），但
    拿真实语料做交叉验证时**一句辩护都认不出**（规则版同一批 40 帖出 13 种辩护）——
    gold 里辩护只有 16 条、训练集里 52 条，模型学到的是「要求句长什么样」，
    不是「什么话在为谁挡回」。按 R5，没在**自然分布**上验证过的判据不上卡。

    * 2026-12-11 第二轮：辩护样本从 52 扩到 **736**（宽召回 + soft 档）后重训，gold 上
      辩护 P 0.682 / R 0.938，但自然分布（谷爱凌+彩礼+女权 311 句）判出的「辩护」
      是「爱钱很正常」「彩礼不好评」「不必抱歉」这类**立场陈述**，判出的「要求」是
      「之后得好好注意了」这类**评论** —— 扩样本也没救回来。
      结论：**判停**。辩认不是「一个句子」的属性，它是一对（谁被指摘 + 谁在挡回），
      单句分类器缺这个对象，天花板在单位上，不在样本量上。要再做，得把输入换成
      「帖 + 它在争什么」的对子，而不是句子。
    """
    if os.environ.get("DEBATE_CLF_MODEL") != "1":
        return False
    return _dir().is_dir()


def _load():
    global _MODEL, _TOK, _FAILED
    if _MODEL is not None or _FAILED:
        return _MODEL
    try:
        import torch  # noqa: F401
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        d = str(_dir())
        _TOK = AutoTokenizer.from_pretrained(d)
        _MODEL = AutoModelForSequenceClassification.from_pretrained(d)
        _MODEL.eval()
    except Exception as e:                        # noqa: BLE001
        _FAILED = True
        print("争议模型加载失败，回退规则：%s: %s" % (type(e).__name__, e))
        return None
    return _MODEL


def labels(sentences: list[str], bs: int = 32) -> list[str]:
    """→ 与输入等长的标签列表（`要求` / `辩护` / `无`）。模型不可用时返回全 `无`，
    调用方据此回退规则。"""
    if not sentences:
        return []
    m = _load()
    if m is None:
        return ["无"] * len(sentences)
    import torch
    out: list[str] = []
    with torch.no_grad():
        for i in range(0, len(sentences), bs):
            e = _TOK(sentences[i:i + bs], truncation=True, max_length=MAXLEN,
                     padding=True, return_tensors="pt")
            p = torch.softmax(m(**e).logits, -1).argmax(-1).tolist()
            out.extend(LABELS[k] for k in p)
    return out
