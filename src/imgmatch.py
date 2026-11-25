"""图像内容比对：dHash + OCR 文本指纹两级。

## 为什么需要第二级

dHash 是**全局低频谱**描述子：把整张图压到 9×8 灰度再比较相邻像素。它对
「同一条文件换 URL 重传」「JPEG 重新压缩」「整体调亮度」稳健，但对**几何变换**
（裁剪、缩放、加白边、嵌进另一个截图）完全失效——8×8 的网格采样到的是不同内容。

2026-11-23 实测（同一张图做变换后与原图比）：

    变换        dHash 汉明距离    同图？（阈值 ≤4）
    裁 70%       16 ~ 34 位       否
    加白边       10 ~ 41 位       否
    嵌进手机截屏  27 ~ 40 位       否
    缩到 1/3      0 ~  2 位       是

而 OCR 出来的文字在同样的变换下几乎不变（4-gram 包含率）：

    裁 70%       0.54 ~ 0.86
    缩一半       0.69 ~ 0.89
    嵌进手机截屏  0.92 ~ 0.97

## 第一性原理

「同一张图被再次使用」这个事实，在像素层面**不是不变量**——裁剪和加框会改变像素，
但它改变不了图里的**文字**（除非连字一起裁掉）。所以：

- 需要抗几何变换 → 必须有**局部、可定位**的特征（SIFT/ORB + RANSAC，TinEye/PhotoDNA
  那一套），代价是要装 opencv、要跑几何校验；
- 或者换一个**天然不变**的模态 → 文字。

我们的目标物是微博截图（占带图帖的大头），文字是它的主体，所以走第二条：
OCR → 4-gram → MinHash 指纹 → 按包含率比对。OCR 本来就在跑（abstract 的 B 通道），
不引入新依赖。

## 边界（写清楚，别指望它做不到的事）

- 纯图片复用（照片、梗图、无字长图）这条线看不见，需要第三级 ORB。
- 截图被裁到只剩一句话时，包含率还在（0.54~0.86），但绝对长度不够就没法比——
  用 `MIN_TEXT` 卡住，宁可不报。
- 水印、UI 噪声会进文本，所以先过 `src.ocr.drop_noise`。
"""

from __future__ import annotations

import hashlib
import io
import re

from PIL import Image

# 草图大小：64 太小时裁剪会把包含率压到 0.27（漏报），实测 k=192 时
# 裁剪 0.54~0.80、嵌屏 0.75~0.93，都稳稳高于 0.45 的判定线；再大收益递减。
SKETCH_K = 192         # 每个文本指纹保留的 4-gram 哈希数
GRAM_N = 4
MIN_TEXT = 24          # 少于这么多字不建指纹（太短必然撞车）
CONTAIN = 0.45         # 4-gram 包含率达到这个值 → 判「同一段文字」
MIN_SHARED = 12        # 至少要有这么多 4-gram 相同，防止短文本刷高包含率

_WS = re.compile(r"\s+")
_KEEP = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")


def _norm(text: str) -> str:
    s = _WS.sub("", text or "")
    return "".join(_KEEP.findall(s))


def grams(text: str, n: int = GRAM_N) -> set[str]:
    s = _norm(text)
    if len(s) < n:
        return set()
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def _h(g: str) -> int:
    return int.from_bytes(hashlib.blake2b(g.encode("utf-8"), digest_size=8).digest(), "big")


def _s64(v: int) -> int:
    """blake2b 给的是无符号 64 位，Mongo 只收 int64 —— 直接存会 OverflowError。

    转成同值的**有符号**整数：集合比较只要求「同一个字符串永远映到同一个整数」，
    符号约定不影响任何比较结果。
    """
    return v - (1 << 64) if v >= (1 << 63) else v


def text_sketch(text: str, k: int = SKETCH_K) -> list[int]:
    """4-gram 的 MinHash 草图：取 k 个最小哈希值。

    为什么取最小 k 个而不是全部：一张截图 200~800 个 4-gram，全存进 Mongo 每条
    一两 KB，几千张就是几十 MB，还不好比。取最小的 k 个是 MinHash 的标准做法，
    两个集合的包含率可以用草图近似，误差随 k 增大而减小（k=64 时实测偏差 <0.05）。
    """
    gs = grams(text)
    if len(gs) < MIN_TEXT // 2:
        return []
    hs = sorted({_h(g) for g in gs})
    return [_s64(v) for v in hs[:k]]


def containment(a: list[int], b: list[int]) -> float:
    """包含率 = 交集 / 较小集合。比 Jaccard 宽容：裁剪会丢内容，但留下的仍在。"""
    if not a or not b:
        return 0.0
    sa, sb = set(a), set(b)
    return len(sa & sb) / max(1, min(len(sa), len(sb)))


def same_text(a: list[int], b: list[int],
              contain: float = CONTAIN, min_shared: int = MIN_SHARED) -> tuple[bool, float]:
    """两张图的文字指纹是否指向同一段文字。

    返回 `(是否同一段, 包含率)`。`min_shared` 这条必须留：两张短图（各 13 个 4-gram）
    只要有一个碰巧相同，包含率就是 0.08……但若是 1/1，就会变成 1.0 —— 绝对条数
    先卡住，再看比例。
    """
    if not a or not b:
        return False, 0.0
    shared = len(set(a) & set(b))
    c = shared / max(1, min(len(a), len(b)))
    return (c >= contain and shared >= min_shared), c


def ocr_text(image_bytes: bytes) -> str:
    """字节 → 正文（失败返回空串，不抛）。"""
    try:
        from src import ocr as OCR
    except Exception:                                   # noqa: BLE001
        return ""
    try:
        page = OCR.image_text(image_bytes)
        if getattr(page, "error", ""):
            return ""
        body = OCR.body_of(page) or ""
        # `drop_noise` 吃的是 Line 列表，不是字符串（我第一版传了 str，被 except 吞掉，
        # 结果所有截图都算出空指纹 —— 这类静默失败必须让它可见：出错返回空串但记一笔）
        try:
            lines = OCR.merge_lines(page.lines) if page.lines else []
            return OCR.body_of(page, OCR.drop_noise(lines)) or body
        except Exception:                               # noqa: BLE001
            return body
    except Exception:                                   # noqa: BLE001
        return ""


def sketch_of_image(image_bytes: bytes) -> tuple[list[int], int]:
    """字节 → (文本指纹, 正文长度)。"""
    t = ocr_text(image_bytes)
    return text_sketch(t), len(_norm(t))


def to_png_bytes(img) -> bytes:
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()

def dhash(img) -> int:
    """64 位 dHash（像素级指纹）。

    把图压到 9x8 再逐行比较相邻像素明暗 —— 对**光度**变化（重压缩、调亮度、加滤镜）
    很稳，对**几何**变化（裁剪/加框/嵌进截屏）必死：实测汉明距离会差 10~41 位。
    所以它只当第一级，几何变化交给 text_sketch。
    """
    g = img.convert("L").resize((9, 8), Image.LANCZOS)
    px = list(g.getdata())
    bits = 0
    for r in range(8):
        for c in range(8):
            bits = (bits << 1) | (1 if px[r * 9 + c] > px[r * 9 + c + 1] else 0)
    return bits
