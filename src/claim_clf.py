"""句级断言分类器（谣言判据第二道）：这句是不是「可核查的事实主张」。

为什么要有它：规则版 `claim_sentence()` 能挡长文/情绪/自述，挡不住「偏方/带货/新闻」
——2026-11-24 实测句级抽取后仍有「经期前3-5天每天喝一次」这种偏方、电商文案被当断言。

模型：`models/rumor_sent`（hfl/chinese-roberta-wwm-ext 微调，五分类
fact/opinion/fiction/ad/unsure，889 条训练样本，按议题切分的验证集
五分类准确率 0.720、fact 精确率 0.710 / 召回 0.880 / F1 0.786）。

用法：
    from src import claim_clf as CC
    if CC.available():                 # 模型存在才启用，不存在退回纯规则
        ok = CC.keep(sentence, thr=0.5)

边界：
- 只在**句级**用，不判整帖；整帖层面还有 clusters/扩散面那一套。
- 判的是「能不能核查」，不是「是不是假的」——真伪永远要外部权威源。
- 阈值调低 → 召回高、噪音多；调高 → 只留最像断言的，漏掉口语化的短谣言。
  默认 0.50 是在 100 条按议题切分的验证集上取的平衡点。
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from src import safe

ROOT = Path(__file__).resolve().parents[1]
CKPT = ROOT / "models" / "rumor_sent"
MAX_LEN = 96
LABELS = ("fact", "opinion", "fiction", "ad", "unsure")

_lock = threading.Lock()
_state: dict = {"loaded": False, "tok": None, "model": None, "dev": "cpu"}


def available() -> bool:
    return CKPT.exists() and (CKPT / "config.json").exists()


def _load() -> bool:
    with _lock:
        if _state["loaded"]:
            return _state["model"] is not None
        _state["loaded"] = True
        if not available():
            return False
        try:
            import torch  # noqa: F401
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
            _state["tok"] = AutoTokenizer.from_pretrained(str(CKPT), local_files_only=True)
            _state["model"] = AutoModelForSequenceClassification.from_pretrained(
                str(CKPT), local_files_only=True).eval()
            try:
                import torch as _t
                if _t.cuda.is_available():
                    _state["model"].to("cuda")
                    _state["dev"] = "cuda"
            except Exception as e:
                safe.skip(__file__, e)
                pass
            return True
        except Exception:  # noqa: BLE001
            _state["model"] = None
            return False


def score(text: str) -> dict:
    """-> {"label": 五类之一, "p_fact": 0~1, "ok": 是否加载成功}"""
    if not text or not _load():
        return {"label": "", "p_fact": 0.0, "ok": False}
    import torch
    tok, model = _state["tok"], _state["model"]
    enc = tok(text[:200], truncation=True, max_length=MAX_LEN, return_tensors="pt")
    if _state["dev"] == "cuda":
        enc = {k: v.to("cuda") for k, v in enc.items()}
    with torch.no_grad():
        logit = model(**enc).logits[0]
        probs = torch.softmax(logit, dim=-1).cpu().tolist()
    i = int(max(range(len(probs)), key=lambda k: probs[k]))
    return {"label": LABELS[i], "p_fact": float(probs[0]), "ok": True}


def keep(text: str, thr: float | None = None) -> bool:
    """这句该不该进谣言线（只留 fact 且概率过阈值）。模型不可用时一律放行。"""
    if not _load():
        return True
    if thr is None:
        thr = float(os.environ.get("RUMOR_SENT_THR", "0.50"))
    r = score(text)
    return r["p_fact"] >= thr
