"""截图里的文字。

**为什么需要这个模块**：`src/media.py` 的 pHash 在截图上失效 —— 一张手机截图
90% 的面积是 UI 框架、正文排版、状态栏，主体内容只占中间一块。实测 `@止谣君`
的 44 个命中 phash 里 29 个（66%）是截图，人眼核对 4 对只有 1 对真的
（详见 README「辟谣配图 ↔ 传谣原图」那节）。

而辟谣帖的配图本来绝大多数就是截图 —— 把传谣帖截下来打红框，这是辟谣的
固定手法。所以要比「这张图和那张图是不是同一张」，必须先穿过截图这层壳。

**文字是内容，不是构图**：截图里那行「10月13日根本没有公布过」是真信息，
而它的字号、位置、颜色在不同截图里全不一样。所以这条路绕开了 pHash 的失效点。

依赖：`rapidocr-onnxruntime`（CPU 上跑，模型 ~15 MB，首次加载 2 秒）。
没装时 `available()` 返回 False，调用方跳过 OCR 而不是崩。
"""
from __future__ import annotations

import io
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from src import safe


# 单个 OCR 引擎实例（模型加载 ~2s，不能每张图新建）
_ENGINE: Any = None
_ENGINE_FAILED = False

# 微博/推文/行情图上的 UI 噪声。**短行 + 高数字占比**是主要特征，
# 但它们太短，单靠长度会误删「29%」这种真信息，所以按整串匹配常见的那几个。
UI_NOISE = {
    "显示更多", "收起", "查看图片", "网页链接", "全文", "关注", "已关注", "发帖",
    "回复", "转发", "评论", "赞", "分享", "收藏", "举报", "翻译", "显示原文",
    "发布你的回复", "说点什么", "关注TA", "取消", "确定", "返回", "首页",
    "USD", "CNY", "EUR", "ALT", "GIF", "LIVE",
}
# 纯坐标轴刻度 / 价格 / 时间：`68,00` `55.00` `00'09` `2025 01:34`
RE_TICK = re.compile(r"^[\d\s,.'\":：\-+%()]+$")
RE_SHORT_NUM = re.compile(r"^\d{1,4}([.,]\d{1,3})?$")
# 行情图 / 网页截图的水印：`ado enTradingView.com,Mar04,202501:34UTC-3`
RE_WATERMARK = re.compile(
    r"(tradingview\.com|\.com,|UTC[+-]\d|https?://|www\.)", re.I)


def available() -> bool:
    """OCR 引擎是否能用。第一次调用会尝试 import，失败后记住不再试。"""
    global _ENGINE_FAILED
    if _ENGINE_FAILED:
        return False
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except ImportError:
        _ENGINE_FAILED = True
        return False


def engine():
    """懒加载单例。没装返回 None。"""
    global _ENGINE, _ENGINE_FAILED
    if _ENGINE is not None:
        return _ENGINE
    if _ENGINE_FAILED:
        return None
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        _ENGINE_FAILED = True
        return None
    _ENGINE = RapidOCR()
    return _ENGINE


@dataclass
class Line:
    """OCR 的一行（合并折行之后的）。"""
    text: str
    score: float = 0.0
    y: float = 0.0            # 顶边中位数，用来排序
    x: float = 0.0


@dataclass
class Page:
    """一张图的 OCR 结果。"""
    lines: list[Line] = field(default_factory=list)
    raw_n: int = 0            # 合并前的行数
    width: int = 0
    height: int = 0
    ms: float = 0.0
    error: str = ""

    @property
    def text(self) -> str:
        return "\n".join(l.text for l in self.lines)

    @property
    def flat(self) -> str:
        """连成一段，去掉所有空白 —— 给 4-gram 重叠用。"""
        return re.sub(r"\s+", "", self.text)

    @property
    def ok(self) -> bool:
        return bool(self.lines) and not self.error


def _box_ymin(box) -> float:
    return min(p[1] for p in box)


def _box_xmin(box) -> float:
    return min(p[0] for p in box)


def _box_h(box) -> float:
    ys = [p[1] for p in box]
    return max(ys) - min(ys)


def merge_lines(raw, y_ratio: float = 0.35, min_width_ratio: float = 0.45,
                page_w: int = 0) -> list[Line]:
    """把 OCR 的碎片按 y 坐标合并成整行。

    引擎按「视觉行」输出，长句会被按宽度折断成两段（实测
    `单日暴跌近29%，创下1974年以来最大单日跌` + `幅！`）。

    **判据是「紧挨着」不是「y 差小」**：折行的下一段顶边几乎等于上一段底边，
    间隙接近 0；而相邻的两个正常行之间一定有行距。第一版用
    `abs(ymin - cur_y) <= h*0.55`，因为 cur_y 记的是顶边，两行顶边差恒等于行高，
    永远合并不上 —— 实测 `幅！` 就孤零零留在下一行。

    另外两个约束避免误合并：
    - `min_width_ratio`：只有上一段占满了图宽 45% 以上才可能是被折断的
    - 上一段以句末标点结尾时绝不合并

    `page_w` 要传**图片宽度**。不传时退回「所有 box 里最大的 xmax」，
    但那个值在只有两列窄文字时会等于列宽，`wide` 恒为真 ——
    这是 `test_merge_narrow_no_join` 抓出来的。

    `raw` 是 `RapidOCR()` 的返回：`[[box, text, score], ...]`，box 是四点多边形。
    """
    if not raw:
        return []
    # 幂等：喂进来的是**已经解析过的 `Line`**（调用方把 merge_lines 的输出又传回来，
    # 或把 `page.lines` 当 raw 传入）时原样返回。
    # 2026-12-12 复盘：`.safe_skips.jsonl` 里 14,102 条
    # `'Line' object is not subscriptable` 就是这个函数被喂了自己的输出 ——
    # 每次「跳过一条 → 返回空」，OCR 合并结果一直为空，而没人发现。
    _pre = [x for x in raw if isinstance(x, Line)]
    if _pre:
        return [x for x in _pre if (x.text or "").strip()]
    items = []
    for it in raw:
        try:
            box, text, score = it[0], it[1], it[2]
        except (IndexError, TypeError) as e:
            safe.skip(__file__, e)
            continue
        text = (text or "").strip()
        if not text:
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append({
            "ymin": min(ys), "ymax": max(ys), "xmin": min(xs), "xmax": max(xs),
            "h": (max(ys) - min(ys)) or 1.0, "text": text, "score": float(score or 0.0),
        })
    if not items:
        return []
    items.sort(key=lambda d: (d["ymin"], d["xmin"]))
    width = float(page_w) if page_w else max(d["xmax"] for d in items) or 1.0

    out: list[Line] = []
    cur = None
    for d in items:
        join = False
        if cur is not None:
            gap = d["ymin"] - cur["ymax"]
            wide = (cur["xmax"] - cur["xmin"]) >= width * min_width_ratio
            open_end = cur["text"][-1:] not in "。！？；：.!?;:"
            join = gap <= cur["h"] * y_ratio and wide and open_end
        if join:
            prev = cur["text"]
            joiner = "" if (_is_cjk(prev[-1:]) or _is_cjk(d["text"][:1])) else " "
            cur["text"] = prev + joiner + d["text"]
            cur["score"] = min(cur["score"], d["score"])
            cur["ymax"] = max(cur["ymax"], d["ymax"])
            cur["xmax"] = max(cur["xmax"], d["xmax"])
        else:
            if cur is not None:
                out.append(Line(**{k: cur[k] for k in ("text", "score", "y", "x")}))
            cur = {"text": d["text"], "score": d["score"], "y": d["ymin"],
                   "x": d["xmin"], "ymin": d["ymin"], "ymax": d["ymax"],
                   "xmin": d["xmin"], "xmax": d["xmax"], "h": d["h"]}
    if cur is not None:
        out.append(Line(**{k: cur[k] for k in ("text", "score", "y", "x")}))
    return out


def _is_cjk(s: str) -> bool:
    return bool(s) and "\u4e00" <= s[0] <= "\u9fa5"


def drop_noise(lines: list[Line]) -> list[Line]:
    """剔掉 UI 文字。

    四类：
    1. 整行在 `UI_NOISE` 里
    2. 整行是纯刻度（`68,00` / `00'09` / `2025 01:34`）
    3. 整行是短数字（`54`）
    4. **行内混着 UI 词** —— 实测 `显示更多54%，` 被 OCR 合成了一行，
       整行删会把「54%」这个真信息一起删掉，所以先剥词再判空

    最后一个不能用「字母多就删」：`ado enTradingView.com,Mar04,202501:34UTC-3`
    是行情图水印，但英文正文也是字母。用「无汉字 + 含 `.com`/时间码」这个组合。
    """
    out = []
    for l in lines:
        t = l.text.strip()
        if not t:
            continue
        if t in UI_NOISE:
            continue
        if len(t) <= 20 and RE_TICK.match(t):
            continue
        if RE_SHORT_NUM.match(t):
            continue
        if RE_WATERMARK.search(t):
            continue
        # 行内 UI 词
        for w in UI_NOISE:
            if w and w in t:
                t = t.replace(w, "")
        t = t.strip()
        if not t:
            continue
        out.append(Line(text=t, score=l.score, y=l.y, x=l.x))
    return out


def image_text(path_or_bytes, merge: bool = True) -> Page:
    """对一张图跑 OCR。失败返回带 `error` 的 Page，不抛。"""
    eng = engine()
    if eng is None:
        return Page(error="no_engine")
    t0 = time.time()
    src = None
    try:
        if isinstance(path_or_bytes, (bytes, bytearray)):
            # **不能包成 BytesIO**：RapidOCR 的 LoadImage 只认
            # str / numpy.ndarray / bytes / pathlib.Path / PIL.Image，
            # 传 BytesIO 抛 `LoadImageError: The img type <class '_io.BytesIO'> does not in (...)`
            src = bytes(path_or_bytes)
            size = _size_of(io.BytesIO(src))
        else:
            p = Path(path_or_bytes)
            src = str(p)
            size = _size_of(p)
        res = eng(src)
    except Exception as e:  # noqa: BLE001 - OCR 引擎的失败模式很多，统一兜住
        return Page(error=f"{type(e).__name__}: {e}")
    ms = (time.time() - t0) * 1000
    raw = res[0] if isinstance(res, tuple) else res
    raw = raw or []
    w, h = size
    lines = merge_lines(raw, page_w=w) if merge else [
        Line(text=str(it[1]), score=float(it[2] or 0)) for it in raw if it[1]
    ]
    return Page(lines=drop_noise(lines), raw_n=len(raw), width=w, height=h, ms=ms)


def _size_of(src) -> tuple[int, int]:
    try:
        from PIL import Image
        with Image.open(src) as im:
            return im.width, im.height
    except Exception:  # noqa: BLE001
        return 0, 0


def body_of(page: Page) -> str:
    """给「这段 OCR 文字像不像某条帖的正文」用：去空白、去标点、只留汉字和字母数字。"""
    return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", page.text)


# ---------------------------------------------------------------- 截图文字库
MIN_DUP_LEN = 40
MIN_DUP_OVERLAP = 0.30


@dataclass
class TextHit:
    """一张新截图和库里某条旧截图文字对上了。"""
    url: str
    mid: str
    overlap: float
    old_url: str
    old_mid: str
    old_when: str
    old_text: str


class TextIndex:
    """截图文字的 jsonl 索引 —— `MediaStore` 的文字版。

    **它解决的是 pHash 解决不了的那一半。** pHash 比的是构图（对截图无效，
    见 `README` 里那节「辟谣配图 ↔ 传谣原图」），这里比的是**截图里的字**。

    实测 `@止谣君` 的 33 张可用截图里，有 4 对重叠 >= 0.30，最高 0.98 ——
    同一篇「福山认错」的新华社稿被截了两次，两份 316 字逐字相同。
    而这两张图的 pHash 完全不沾边。

    `find()` 用 4-gram 集合的交集 / 较短者（不是 Jaccard）：截图会带不同的
    UI 外壳（`微博正文` / `发布于山东` / `来自iPhone`），用并集会把真重复压到
    0.1 以下。
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.items: dict[str, dict] = {}   # url -> rec
        self._grams: dict[str, frozenset[str]] = {}
        self._dirty = False
        self.load()

    # -- 持久化
    def load(self) -> int:
        if not self.path.exists():
            return 0
        with self.path.open(encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except json.JSONDecodeError as e:
                    safe.skip(__file__, e)
                    continue
                u = o.get("url")
                if u:
                    self.items[u] = o
        self._dirty = True
        return len(self.items)

    def save(self) -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            for rec in self.items.values():
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        tmp.replace(self.path)
        self._dirty = False
        return len(self.items)

    # -- 写入
    def add(self, url: str, mid: str, body: str, when: str = "",
            text: str = "", subject: str = "") -> None:
        if not url or len(body or "") < MIN_DUP_LEN:
            return
        self.items[url] = {
            "url": url, "mid": mid, "body": body, "when": when,
            "text": (text or "")[:300], "subject": subject,
            "n": len(body), "ts": time.time(),
        }
        self._grams.pop(url, None)
        self._dirty = True

    # -- 查询
    def _grams_of(self, url: str) -> frozenset[str]:
        g = self._grams.get(url)
        if g is None:
            body = self.items[url].get("body") or ""
            g = frozenset(body[i:i + 4] for i in range(max(len(body) - 3, 0)))
            self._grams[url] = g
        return g

    def find(self, body: str, min_overlap: float = MIN_DUP_OVERLAP,
             skip_url: str = "", limit: int = 8) -> list[TextHit]:
        if len(body or "") < MIN_DUP_LEN:
            return []
        q = frozenset(body[i:i + 4] for i in range(max(len(body) - 3, 0)))
        if not q:
            return []
        out: list[TextHit] = []
        for url, rec in self.items.items():
            if url == skip_url:
                continue
            g = self._grams_of(url)
            if not g:
                continue
            inter = len(q & g)
            if not inter:
                continue
            v = inter / min(len(q), len(g))
            if v >= min_overlap:
                out.append(TextHit(
                    url=url, mid=rec.get("mid", ""), overlap=round(v, 3),
                    old_url=url, old_mid=rec.get("mid", ""),
                    old_when=rec.get("when", ""), old_text=rec.get("text", ""),
                ))
        out.sort(key=lambda h: -h.overlap)
        return out[:limit] if limit else out

    def __len__(self) -> int:
        return len(self.items)


def dup_note(hits: list[TextHit]) -> str:
    """把命中写成一句证据。**medium 不给 strong** —— 同一段文字出现两次
    可能只是辟谣号自己把同一张截图贴了两遍，说明不了内容为假。
    """
    if not hits:
        return ""
    h = hits[0]
    where = f"，那条发于 {h.old_when[:16]}" if h.old_when else ""
    return (f"截图文字重复：和 {h.old_mid or '另一条帖'} 的截图文字重叠 "
            f"{h.overlap:.0%}{where}")


# ---------------------------------------------------------------- 自检
def _selftest() -> None:
    # 第 1、2 段是同一句被折断（底边紧贴顶边、第 1 段占满宽度）
    fake = [
        [[[0, 10], [100, 10], [100, 40], [0, 40]], "单日暴跌近29%，创下1974年以来最大单日跌", 0.98],
        [[[0, 41], [60, 41], [60, 70], [0, 70]], "幅！", 0.95],
        [[[0, 120], [100, 120], [100, 150], [0, 150]], "财报不及预期", 0.96],
        [[[0, 200], [50, 200], [50, 220], [0, 220]], "显示更多", 0.99],
        [[[0, 300], [50, 300], [50, 320], [0, 320]], "68,00", 0.90],
        [[[0, 400], [50, 400], [50, 420], [0, 420]], "2025 01:34", 0.90],
        [[[0, 500], [100, 500], [100, 520], [0, 520]], "显示更多54%，", 0.99],
        [[[0, 600], [100, 600], [100, 620], [0, 620]], "ado enTradingView.com,Mar04", 0.90],
    ]
    lines = merge_lines(fake)
    assert len(lines) == 7, f"合并后应 7 行（8 段里 2 段拼一起），实得 {len(lines)}"
    assert lines[0].text.startswith("单日暴跌近29%"), lines[0].text
    assert "幅！" in lines[0].text, "折行没合并"
    # 不相邻的两段不能被合并（第 3 段与第 2 段间隙 50 > 行高 30*0.35）
    assert any("财报不及预期" == l.text for l in lines), "相邻行被误合并"

    kept = [l.text for l in drop_noise(lines)]
    assert "显示更多" not in kept, "整行 UI 噪声没删"
    assert "68,00" not in kept, "刻度没删"
    assert "2025 01:34" not in kept, "时间刻度没删"
    assert any("54%" in t for t in kept), "行内 UI 词剥完应保留 54%"
    assert not any("TradingView" in t for t in kept), "水印没删"
    assert any("暴跌" in t for t in kept), "正文被误删"
    print(f"[ocr] 自检通过：合并 {len(fake)}→{len(lines)} 行，去噪后 {len(kept)} 行")


if __name__ == "__main__":
    _selftest()
