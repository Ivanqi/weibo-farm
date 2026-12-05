"""意图模型（roberta-wwm-ext，7 类）——在规则版之上做「可交付的那三档」。

为什么只信三档（2026-12-04 人标集 178 条实测）：
    assert         P 0.72 / R 0.74   ← 可用（兜底）
    accuse         P 0.57 / R 0.65   ← 可用（宁可多报）
    flex           P 0.43 / R 1.00   ← 只能当提示（样本 n=3，指标不稳）
    promo          P 0.75 / R 0.12   ← 不可用：无券无链接的品牌贴，文本层判不了
    mock           P 0.33 / R 0.24   ← 不可用：反讽与指控字面同形
    moral_credit   P 0.18 / R 0.40   ← 样本太少
    seek_validation P 0.15 / R 0.50  ← 样本太少

所以：`intent` 字段只写 USABLE 三档且概率 ≥ THR；其余一律进 `intent_tags` 当候选，
不参与任何判定。promo 交给 `src/cohort.py`（同批号 + 同品牌 + 零赞高曝光），
mock 交给 `src/irony.py`。

模型缺失或关掉时全部退回规则版（`src/intent.py::judge`），行为与之前一致。
"""
from __future__ import annotations

import os
import threading

# 2026-12-04 人标核验（178 条）：加入结构特征前缀重训后，flex 的精确率
# 从 1.00（n=3）掉到 0.14（12 条 assert 被误判成 flex），assert/accuse 基本持平。
# 所以线上只挂这两类；flex 等样本够了再开（R28：信号必须能被证明会响）。
USABLE = ("assert", "accuse")
THR = float(os.environ.get("INTENT_THR", "0.50"))
LABELS = ("assert", "mock", "accuse", "promo", "seek_validation", "flex", "moral_credit")

_lock = threading.Lock()
_state: dict = {"model": None, "tok": None, "bad": False}


def enabled() -> bool:
    return os.environ.get("INTENT_MODEL", "1") != "0"


def _load():
    if _state["model"] is not None or _state["bad"]:
        return _state["model"]
    with _lock:
        if _state["model"] is not None or _state["bad"]:
            return _state["model"]
        try:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            from pathlib import Path

            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer

            root = Path(__file__).resolve().parents[1]
            p = os.environ.get("INTENT_MODEL_DIR", str(root / "models" / "intent_clf"))
            _state["torch"] = torch
            _state["tok"] = AutoTokenizer.from_pretrained(p)
            _state["model"] = AutoModelForSequenceClassification.from_pretrained(p)
            _state["model"].eval()
        except Exception as e:                             # noqa: BLE001
            from src import safe

            safe.skip(__file__, e)
            _state["bad"] = True
    return _state["model"]


def predict(texts: list[str]) -> list[tuple[str, float]]:
    """返回 [(label, prob)]；模型不可用时返回空表（调用方退回规则版）。"""
    m = _load()
    if m is None or not texts:
        return []
    tok = _state["tok"]
    torch = _state["torch"]
    out: list[tuple[str, float]] = []
    with torch.no_grad():
        for i in range(0, len(texts), 32):
            # 与训练同款结构特征前缀（R4：训练/推理必须同一个函数）
            from src.intent import feature_prefix as _fp
            batch = [_fp(str(t)) + str(t)[:400] for t in texts[i:i + 32]]
            enc = tok(batch, truncation=True, max_length=160, padding=True, return_tensors="pt")
            pr = m(**enc).logits.softmax(dim=-1)
            for row in pr:
                k = int(row.argmax())
                out.append((LABELS[k] if k < len(LABELS) else "", float(row[k])))
    return out


def judge(text: str) -> dict:
    """单条：{intent, score, tags, src}；intent 只在 USABLE 且 ≥THR 时给。"""
    r = predict([text])
    if not r:
        return {}
    lab, p = r[0]
    tags = ["模型:" + lab, "p=%.2f" % p]
    if lab in USABLE and p >= THR:
        return {"intent": lab, "score": round(p, 3), "tags": tags, "src": "model"}
    return {"intent": "", "score": round(p, 3), "tags": tags, "src": "model"}
