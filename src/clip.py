"""Chinese-CLIP 图文匹配：判断一条微博配的图是「梗图 / 截图 / 照片」还是「其他」。

## 为什么需要它

微博上大量内容是**别人平台的截图**（小红书、抖音评论、微信群聊）和**表情包/梗图**。
这两类用文本规则永远抓不到：正文可能只有「哈哈哈」或者干脆没有字。

## 做法：零样本分类

CLIP 是图文对齐模型：把图编码成一个向量，把若干句「描述这张图是什么」的文本
也编码成向量，取余弦相似度最高的那条。不需要为「梗图」标注训练集。

    图片  →  image_features
    候选文本 → text_features（"一张表情包"/"一张手机截图"/"一张新闻照片"…）
    相似度 argmax → 标签

阈值：top1 相似度低于 `MIN_SIM` 就判「其他」——宁可漏，不要瞎猜。

## 成本

- 模型 600 MB，进程内缓存一次
- 一张图（bmiddle 档）下载 ~50 KB，前向 ~30 ms（GPU）/ ~120 ms（CPU）
- 结果按图片 URL 的 sha1 缓存在 `data/clip_cache.json`，同一张图只算一次
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from src import safe

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

MODEL = "OFA-Sys/chinese-clip-vit-base-patch16"
CACHE = ROOT / "data" / "clip_cache.json"
MIN_SIM = 0.20            # top1 低于这个就当「其他」

# 候选描述。**每条都要像人在描述图**，不要写抽象名词（CLIP 对短语更敏感）
LABELS = {
    "梗图": ["一张搞笑的网络表情包", "一张配了文字的搞笑图片", "一张猫咪或动物的搞笑图片",
             "一张梗图，图上有大字", "一张漫画或线条搞笑的图"],
    "截图": ["一张手机屏幕截图，上面是文字", "一张聊天记录截图", "一张社交平台的评论截图",
             "一张新闻报道或文章的截图"],
    "照片": ["一张新闻现场照片", "一张人物照片", "一张风景或食物照片", "一张自拍或合影"],
}

_cache: dict = {}
_mem: dict = {}


def _load_cache() -> dict:
    if not _cache:
        if CACHE.exists():
            try:
                _cache.update(json.loads(CACHE.read_text(encoding="utf-8")))
            except Exception as e:
                safe.skip(__file__, e)
                pass
        _cache.setdefault("_v", 1)
    return _cache


def save_cache() -> None:
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        safe.skip(__file__, e)
        pass


def available() -> bool:
    try:
        import torch  # noqa: F401
        from transformers import ChineseCLIPModel  # noqa: F401
        return True
    except Exception:                               # noqa: BLE001
        return False


def _load():
    if _mem.get("model") is not None:
        return _mem["model"], _mem["proc"], _mem["torch"]
    # **必须离线加载**：权重已经在本地缓存里（pytorch_model.bin），
    # 但 `from_pretrained` 默认会去 huggingface.co 逐个文件 HEAD 探测
    # （找 safetensors / index.json），在没有外网的环境里每次要等 5 轮退避 ×10s，
    # 看起来像「模型加载卡住」。
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    import torch
    from transformers import ChineseCLIPModel, ChineseCLIPProcessor

    model = ChineseCLIPModel.from_pretrained(MODEL, local_files_only=True)
    proc = ChineseCLIPProcessor.from_pretrained(MODEL, local_files_only=True)
    if torch.cuda.is_available():
        model = model.to("cuda")
    model.eval()
    _mem.update({"model": model, "proc": proc, "torch": torch})
    return model, proc, torch


def _fetch(url: str, timeout: int = 15) -> bytes | None:
    import requests

    for u in (url, url.replace("/bmiddle/", "/thumbnail/")):
        try:
            r = requests.get(u, timeout=timeout, headers={
                "User-Agent": "Mozilla/5.0",
                # 微博图床要求 referer，不带会 403
                "Referer": (E.base.m + '/'),
            })
            if r.status_code == 200 and r.content:
                return r.content
        except Exception as e:
            safe.skip(__file__, e)
            continue
    return None


def classify(url: str, force: bool = False) -> dict:
    """一张图 → {"kind": 梗图|截图|照片|其他, "sim": float, "all": {标签: 相似度}}"""
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    cache = _load_cache()
    if not force and key in cache:
        return cache[key]
    out = {"kind": "其他", "sim": 0.0, "all": {}}
    blob = _fetch(url)
    if not blob:
        cache[key] = out
        return out
    try:
        import io

        import torch
        from PIL import Image

        model, proc, _ = _load()
        img = Image.open(io.BytesIO(blob)).convert("RGB")
        texts = [t for v in LABELS.values() for t in v]
        owner = [k for k, v in LABELS.items() for _ in v]
        with torch.no_grad():
            inp = proc(text=texts, images=img, return_tensors="pt",
                       padding=True, truncation=True)
            dev = next(model.parameters()).device
            inp = {k: v.to(dev) for k, v in inp.items()}
            logits = model(**inp).logits_per_image[0]
            probs = logits.softmax(-1).tolist()
        best = max(range(len(probs)), key=lambda i: probs[i])
        grouped: dict[str, float] = {}
        for i, p in enumerate(probs):
            k = owner[i]
            grouped[k] = max(grouped.get(k, 0.0), p)
        kind = owner[best]
        sim = float(grouped[kind])
        out = {"kind": kind if sim >= MIN_SIM else "其他",
               "sim": round(sim, 3),
               "all": {k: round(v, 3) for k, v in sorted(grouped.items(),
                                                         key=lambda kv: -kv[1])}}
    except Exception as e:                          # noqa: BLE001
        out = {"kind": "其他", "sim": 0.0, "all": {}, "err": "%s: %s" % (
            type(e).__name__, str(e)[:60])}
    cache[key] = out
    return out


def classify_post(pics: list[str]) -> dict:
    """一条帖的多张图 → 汇总标签（取第一张的标签，其余用作投票）。"""
    if not pics:
        return {"kind": "", "sim": 0.0, "all": {}}
    votes: dict[str, int] = {}
    best = {"kind": "", "sim": 0.0}
    for u in pics[:2]:
        r = classify(u)
        votes[r["kind"]] = votes.get(r["kind"], 0) + 1
        if r["sim"] > best["sim"]:
            best = r
    kind = max(votes, key=lambda k: votes[k]) if votes else ""
    return {"kind": kind, "sim": best.get("sim", 0.0),
            "all": best.get("all", {}), "votes": votes}
