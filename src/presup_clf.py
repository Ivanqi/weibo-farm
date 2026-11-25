"""预设句级分类器的推理（本地，不联网）。

模型：`models/presup_clf6k`（chinese-roberta-wwm-ext 二分类）
  真实盲测（六份事件 152 条 · LLM gold）：P 87.7% R 79.2% F1 83.2%
  `models/presup_clf` 是 4,000 条训的旧版，同批盲测 F1 78.7% —— 补 2,000 条短句值 4.5 点
数据：`data/presup/labels_6k.jsonl`（LLM 标 5,851 条 · 35.8% 正例，正例长度中位 58）

和 `src/presup.py`（规则版）的分工：
  规则版   触发语表 + 投射性，覆盖率 5.5% / 准确率 40% —— 接在 L2 里当兜底
  这个     句级二分类，覆盖率就是模型判正率，慢 20 倍但准得多
  LLM 版   要联网，0.13s/条，最准但要钱

用法：
    from src import presup_clf as PC
    PC.judge("卫生巾终于要塌了")      # -> Verdict(score=0.97, hit=True)
    PC.has_presup("今天天气不错")     # -> 0.02
    PC.flag(texts)                    # -> [True, False, ...] 批量
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

MODEL = os.environ.get("PRESUP_MODEL", "models/presup_clf6k")
# 0.30 不是 0.50。留出集扫阈值 0.10~0.90，F1 在 78.6%~79.0% 之间几乎不动
# （模型输出极化，大部分分数要么 <0.1 要么 >0.9），但 0.30 比 0.50 多给 1.4 点召回。
# L2 是「一批帖聚合」，召回比精确率重要 —— 数量不够 top_share 顶不上去。
THR = float(os.environ.get("PRESUP_THR", "0.30"))
MAX_LEN = int(os.environ.get("PRESUP_MAXLEN", "160"))
# 6 不是 8：「黄仁勋承认出轨」只有 7 字，8 会把它判成「测不了」
MIN_CHARS = 6

RE_EMPTY = re.compile(r"^(转发微博|轉發微博|转发|轉發|Repost|//\s*@[^:：]{1,20}[:：]\s*)$")
RE_HTML = re.compile(r"<[^<>]{0,400}>")
RE_HTML_TAIL = re.compile(r"<[^<>]{0,400}$")
RE_URL = re.compile(r"https?://\S+")
RE_CHAIN = re.compile(r"(?:/{1,2}\s*@[^\s:：]{1,20}\s*[:：]\s*)")
RE_ATTR = re.compile(r"(?:href|src|alt|class|style|data-[a-z-]+)\s*=\s*[\"'][^\"']{0,300}[\"']")
RE_HOST = re.compile(r"(?:[a-z0-9-]+\.)*(?:weibo\.cn|weibo\.com|sina\.com\.cn|sinaimg\.cn|t\.cn)[^\s]*")
RE_QPARAM = re.compile(r"[a-z]+%[0-9A-Z]{2}[\w%\-=]*")
RE_HALF_TAG = re.compile(r"<[^<>]*$|^[^<>]*>")
# `<a href=" data-hide="">` 这种：href 的值是个空串，RE_ATTR 里 `[^"']{0,300}` 匹配到空
# 就只剩 `<a href="" data-hide="">` 又落回 RE_HTML 的 `<[^<>]*>`。多剥一轮纯标签字面。
RE_LONE_TAG = re.compile(r"</?[a-zA-Z][a-zA-Z0-9]{0,10}(?:\s[^<>]{0,200})?/?>")
RE_HAN = re.compile(r"[一-龥]")
RE_BOILER = re.compile(r"(展开全文|全文|查看详情|详情|网页链接|O网页链接|秒拍视频|微博视频|微博音频|发布了头条文章|点击观看|点击查看|查看更多)")

_cache: dict = {}


def plain(text: str) -> str:
    t = text or ""
    while True:
        t2 = RE_CHAIN.sub(" ", t)
        if t2 == t:
            break
        t = t2
    # 微博原文里大量 <a href="..."> 是被截断的（没有闭合 >），只剥 <[^<>]*> 会残留成
    # "m.weibo.cn/search?containerid=231522type%3D1..." 这种 URL 碎片。
    # 实测：日常 300 条判有预设的 12 条里 4 条内容是纯 URL 碎片，模型给 1.00。
    t = RE_HTML.sub(" ", t)
    t = RE_HTML_TAIL.sub(" ", t)
    t = RE_ATTR.sub(" ", t)
    t = RE_HOST.sub(" ", t)
    t = RE_QPARAM.sub(" ", t)
    t = RE_URL.sub(" ", t)
    t = RE_HALF_TAG.sub(" ", t)
    t = RE_LONE_TAG.sub(" ", t)
    t = re.sub(r"#([^#]{1,60})#", r" \g<1> ", t)
    # 微博模板文字必须剥 —— 「展开全文」被模型判成有预设后，jieba 会把它当名词
    # 抽出「全文×11」，让日常帖的 top_share 冲到 39%（假阳性）。
    t = RE_BOILER.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def _load():
    """进程级单例。第一次调用约 6 秒（加载权重），之后 8~12 ms/条。"""
    if "m" in _cache:
        return _cache["tok"], _cache["m"], _cache["dev"]
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    p = Path(MODEL)
    if not p.exists():
        raise FileNotFoundError(
            f"没有预设模型 {MODEL}。先跑 scripts/train_presup.py（WSL + tf_env）。")
    tok = AutoTokenizer.from_pretrained(str(p))
    m = AutoModelForSequenceClassification.from_pretrained(str(p))
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    m.to(dev).eval()
    _cache.update(tok=tok, m=m, dev=dev)
    return tok, m, dev


@dataclass
class Verdict:
    text: str
    score: float = -1.0     # -1 = 测不了（太短 / 空转发）
    hit: bool = False

    @property
    def ok(self) -> bool:
        return self.score >= 0

    def headline(self) -> str:
        if not self.ok:
            return "（测不了）"
        return f"预设 {self.score:.2f}{' ⚠' if self.hit else ''}"


def score(text: str) -> float:
    """单条打分。返回 -1 表示测不了（不是 0 —— 0 会被读成「测了，没有预设」）。"""
    t = plain(text)
    # 汉字数而不是字符数 —— 剥完剩一堆 URL 碎片/符号时 len(t) 可能还有 20 字，
    # 但一个字都没内容。这类帖模型会给 1.00，必须在这里挡掉。
    if len(RE_HAN.findall(t)) < MIN_CHARS or RE_EMPTY.match(t):
        return -1.0
    tok, m, dev = _load()
    import torch
    with torch.no_grad():
        e = tok(t[:800], truncation=True, max_length=MAX_LEN,
                padding="max_length", return_tensors="pt").to(dev)
        logits = m(**e).logits[0]
        p = torch.softmax(logits, -1)[1].item()
    return float(p)


def judge(text: str, thr: float = 0) -> Verdict:
    s = score(text)
    th = thr or THR
    return Verdict(text=(text or "")[:60], score=s,
                   hit=bool(s >= 0 and s >= th))


def flag(posts, thr: float = 0) -> list[bool]:
    """批量判。返回每条的命中情况；测不了的当 False（不给假阳性）。"""
    d = [judge(t, thr) for t in posts]
    return [x.hit for x in d]


def count(posts, thr: float = 0) -> tuple[int, int]:
    """(命中数, 有结论的条数)。"""
    d = [judge(t, thr) for t in posts]
    ok = [x for x in d if x.ok]
    return sum(1 for x in ok if x.hit), len(ok)


def note(posts, min_hits: int = 3, thr: float = 0) -> str:
    """一批帖里有几条带预设。少于 min_hits 不报。"""
    hit, ok = count(posts, thr)
    if hit < min_hits or ok < 8:
        return ""
    return f"预设句 {hit}/{ok} 条（{hit/ok:.0%}）"
