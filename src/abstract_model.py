"""抽象度模型（roberta-wwm-ext 二分类）的进程内缓存。

训练见 `scripts/train_abstract.py`，权重在 `models/abstract_clf`（leave-topic-out F1 0.627）。

## 为什么要这一层

`target_infer` 踩过的坑：每次调用都 `from_pretrained()` 的话，一条帖 1.5 秒里
有 1.4 秒在加载权重。这里按进程缓存一次，之后只剩前向。

## 不可用时的行为

返回空列表 + 记下原因（`error()`）。调用方（`AbstractDetector`）要能**降级到纯词表**，
不能因为模型加载失败就把整条判据判成 0 —— 那会被读成「这个议题没人整活」。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PLAIN_DIR = ROOT / "models" / "abstract_clf"
CTX_DIR = ROOT / "models" / "abstract_clf_ctx"
# v5：用 1,000 条人工标注重训的版本（235 条人工验证集上 F1 53%）。
# 它比 v2 差在「对 LLM 的复述度」，但**和人的标准更对齐** —— 线上应该用它。
V5_DIR = ROOT / "models" / "abstract_clf_v5"
# v6：换成 roberta-large（冻结底部 12 层 + fp16 才塞得进 4GB 卡）。
# 235 条人工验证集上 F1 56%（v5 是 53%），召回从 60% 提到 69%。
V6_DIR = ROOT / "models" / "abstract_clf_v6"
# v7：在 v5 基础上加了两批人工标注（1,000 条训练集 + 109 条用户抽检的误判）。
# 人工验证集 F1 57%（v5 53%、v6 56%）。
V7_DIR = ROOT / "models" / "abstract_clf_v7"
# 默认用「带上下文」那份：训练时拼了同题近旁说法（leave-topic-out F1 0.667 vs 0.627）。
# 环境变量 `ABSTRACT_MODEL=plain` 可以切回不带上下文的那份（对照/排障用）。
import os as _os
WANT_CTX = _os.environ.get("ABSTRACT_MODEL", "ctx").lower() != "plain"
if (V7_DIR / "config.json").exists():
    MODEL_DIR = V7_DIR
elif (V6_DIR / "config.json").exists():
    MODEL_DIR = V6_DIR
elif (V5_DIR / "config.json").exists():
    MODEL_DIR = V5_DIR
elif WANT_CTX and (CTX_DIR / "config.json").exists():
    MODEL_DIR = CTX_DIR
else:
    MODEL_DIR = PLAIN_DIR
# 阈值有两个口径，**默认取「对齐先验」那个**：
#   0.30  留出集上 F1 最优点，但会让真实语料的命中率虚高到 31%
#         （训练集正例率 31.8% 高于自然分布的 24.2%，模型系统性偏高）
#   0.70  在 12 个议题 2252 条真实语料上命中率 25.3%，和 LLM 判出的 24.2% 对齐
# 用 F1 最优点会让每个议题都「抽象浓度高」，指标失去区分度；对齐先验后
# RATIO_THR=0.25 才是一个有意义的门槛。
# 0.25 是**对着 235 条人工标注扫出来的 F1 最优点**（F1 65% · P 53% · R 83%）。
# 之前用 0.70（对齐 LLM 先验 24%）是错的：人标的正例率是 30.6%，
# 0.70 把召回压到 64%、F1 只剩 57%。这条阈值现在有人的依据，不再是猜的。
# 0.20 是 v5 在人工验证集上的 F1 最优点（F1 53% · P 48% · R 60%）。
THR = float(_os.environ.get("ABSTRACT_THR", "0.20"))
MAX_LEN = 96          # v6 训练用的长度（large + 4GB 卡）

_cache: dict = {}
_err: str = ""


def available() -> bool:
    """模型能不能用（权重在、依赖装了）。"""
    if _cache.get("model") is not None:
        return True
    return MODEL_DIR.is_dir() and (MODEL_DIR / "config.json").exists()


def error() -> str:
    return _err


def _load():
    global _err
    if _cache.get("model") is not None:
        return _cache["tok"], _cache["model"]
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    try:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        tok = AutoTokenizer.from_pretrained(str(MODEL_DIR), local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(
            str(MODEL_DIR), local_files_only=True)
        if torch.cuda.is_available():
            model = model.to("cuda")
        model.eval()
        _cache["torch"] = torch
        _cache["tok"] = tok
        _cache["model"] = model
        return tok, model
    except Exception as e:                            # noqa: BLE001
        _err = "%s: %s" % (type(e).__name__, str(e)[:120])
        return None, None


def predict(texts: list[str], contexts: list[str] | None = None,
            batch: int = 16) -> list[float]:
    """返回每条文本「是整活」的概率；模型不可用时返回 []。

    `contexts` 是每条对应的「同题近旁说法」。带上下文那份模型必须拼，
    不拼就是换了输入分布；不带上下文那份拼了也无害（它没见过这个前缀，
    但影响小于分布错配）。
    """
    if not texts:
        return []
    tok, model = _load()
    if model is None:
        return []
    if contexts and len(contexts) == len(texts):
        inputs = [(("[同题]" + c + " ") if c else "") + "[本帖]" + t
                  for t, c in zip(texts, contexts)]
    else:
        inputs = list(texts)
    torch = _cache["torch"]
    dev = next(model.parameters()).device
    out: list[float] = []
    with torch.no_grad():
        for i in range(0, len(texts), batch):
            enc = tok(inputs[i:i + batch], truncation=True, max_length=MAX_LEN,
                      padding=True, return_tensors="pt").to(dev)
            out.extend(torch.softmax(model(**enc).logits, -1)[:, 1].tolist())
    return out
