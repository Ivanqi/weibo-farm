"""图片 / 视频核验：不判「这张图是假的」，判「这张图被挪用了吗」。

为什么只做挪用检测 —— 判断一张图是不是 AI 生成需要视觉模型，本机没有；
而**判断一张图在别处出现过、当时配的是另一件事**只需要哈希和索引，现在就能做。

谣言里图片的功能从来不是「展示现场」，是「提供不存在的证据」。所以最有用的问题
不是「这图真不真」，是这四个：

    1. 这张图以前出现过吗          感知哈希反查自己的图库
    2. 出现时说的是同一件事吗      匹配到旧帖 → 比对两次的正文主体
    3. 原图有多老                 EXIF DateTimeOriginal / 文件名里的日期
    4. 图里有几处拼接痕迹          EXIF Software（PS/美图/剪映）+ 尺寸异常

第 4 条只能给出弱提示：手机厂商的相机 App 也会写 Software，剪过的图也可能被
平台重新编码抹掉 EXIF。它单独不作为证据，只用来决定「要不要人去看一眼」。

**不做的事**（写在这里，省得以后有人以为它做了）：
    - 不识别图里的人是谁
    - 不判断画面是否符合物理
    - 不做反向图片搜索（微博没有公开的以图搜图接口，第三方要商用 key）
"""
from __future__ import annotations
from src.endpoints import E

import hashlib
import io
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from src import safe

# numpy 只用来把「159 万条 pHash 逐个算汉明距离」向量化。
# 没有它也能跑，退回纯 Python 线性扫描（几千条时没差别，上百万条会卡死）。
try:
    import numpy as _np
except Exception:                                    # pragma: no cover
    _np = None

# 感知哈希：把图缩到 32×32 灰度，做二维 DCT，取左上 8×8 低频块（去掉 DC 分量）
# 与中位数比较，得到 64 bit。DCT 低频对压缩、缩放、轻度调色稳健，这正是「同一张
# 图被转发多次、每次被重新压过」的场景需要的。
PHASH_SIZE = 8
PHASH_SCALE = 32

# 两张图 pHash 的汉明距离 <= 这个值就算同一张图。
# 实测同一张图经微博二次压缩后距离 0~4；不同图普遍 > 20。
# 实测（scripts/probe_media.py，真实微博图 43 张）：
#   同图缩放/重编码/亮度+25%/上下黑边 → 0~10
#   裁边 12%                          → 10~18   ← 移花接木最常见的手法
#   真实不同新闻图                    → 24~34
# 所以判「同一张图」不能只用一个阈值：8 以内是同一张，18 以内是同一张被裁过。
SAME_IMAGE_DIST = 8       # 同一张图（含重编码、缩放、水印、亮度）
CROP_IMAGE_DIST = 18      # 同一张图但被裁过边（移花接木）


def safe_crop_dist(n: int) -> int:
    """库里有多少条，才敢把「裁边」阈值放到多大。

    汉明距离有「球体积」问题：64 bit 空间里 r=18 的邻域占约 9e-5，
    135 万条库上**任意**一张图（包括随机假 hash）都会命中上千条 ——
    `CROP_IMAGE_DIST=18` 这个值只在几千条的库上是对的。

    实测 `data/media/index.jsonl`（135 万条，40 张真实在库图 + 40 个随机假 hash）：

        阈值   真图中位  真图max   假图中位  假图min
          8        1       40        0        0
         10        1       76        0        0
         12        5      185        0        0
         14     36.5      506      2.5        0
         16      267     2064     33.5        2
         18     1547     7090      346       49

    分界线在 12 和 14 之间，所以本库上用 12；库小的时候可以放宽。
    """
    if n <= 50_000:
        return CROP_IMAGE_DIST          # 几千条时 18 是对的（43 张实测标定的）
    if n <= 500_000:
        return 14
    return 12

# 正文里能抽到的图片地址形态。微博正文是 HTML，图在 <img src> 或 <a href> 里。
RE_IMG = re.compile(r'(?:src|href)="(https?://[^"]+?\.(?:jpg|jpeg|png|gif|webp)[^"]*)"', re.I)
RE_IMG_PLAIN = re.compile(r"(https?://[^\s\"'<>]+?\.(?:jpg|jpeg|png|gif|webp)(?:\?[^\s\"'<>]*)?)", re.I)

# EXIF 里值得看的三样。
EXIF_TAGS = {
    271: "make",              # 厂商
    272: "model",             # 机型
    305: "software",          # 处理软件 ← 最有用的一条
    306: "datetime",          # 修改时间
    36867: "datetime_original",   # 拍摄时间 ← 比修改时间可信
}

# 出现这些说明图被编辑过。只是提示，不是证据 —— 相册自带的滤镜也会写。
EDIT_SOFTWARE = ("photoshop", "lightroom", "美图", "snapseed", "picsart",
                 "剪映", "capcut", "premiere", "after effects", "canva",
                 "facetune", "vsco", "醒图", "光影魔术手", "画图")

# 文件名/路径里的日期。微博图床是 hash 命名，但很多原图来自公众号或图库，
# URL 里带着发布日期。
RE_URL_DATE = re.compile(r"(20\d{2})[-_/]?(\d{2})[-_/]?(\d{2})")


@dataclass
class MediaRef:
    """一条帖子里引用的一个媒体文件。"""
    url: str
    kind: str = "image"          # image / video
    phash: str = ""              # 16 位十六进制，64 bit
    width: int = 0
    height: int = 0
    size: int = 0
    exif: dict = field(default_factory=dict)
    url_date: str = ""           # 从 URL 里抠出来的日期 YYYY-MM-DD
    error: str = ""

    @property
    def edited(self) -> bool:
        sw = (self.exif.get("software") or "").lower()
        return any(e in sw for e in EDIT_SOFTWARE)

    @property
    def shot_at(self) -> str:
        return self.exif.get("datetime_original") or self.exif.get("datetime") or ""

    @property
    def aspect_ok(self) -> bool:
        """长宽比是否适合算 pHash。

        pHash 把图缩到 32×32 再取 DCT，超长图（888×9752 的微博长截图、
        1080×14400 的聊天记录拼接）压扁后低频分量只剩内容排版，
        **两张不同的长截图距离会很小**。这类图不该进库，否则图库自己制造误报。
        """
        if not (self.width and self.height):
            return False
        r = self.height / max(self.width, 1)
        return 1 / 3.5 <= r <= 3.5

    @property
    def screenshot(self) -> bool:
        """这张图是不是一张手机截图。

        pHash 对**截图**基本无效 —— 截图里 90% 的面积是 UI 框架、正文排版、
        状态栏，主体内容只占中间一块。两张内容完全不同的截图缩到 32×32 之后
        低频分量几乎一样。

        实测（`@止谣君` 的 539 条命中）：
            1320×2107 推文截图 ↔ 83×180 微博截图  → 距离 6，内容毫无关系
            1318×1166 关掉「英特尔崩盘」截图 ↔ 148×180 推特讨论截图 → 距离 4，也无关

        所以截图要**单独标一类**（不是排除 —— 一张截图被多个号转发本身是有效信号，
        只是不能跟照片比距离）。
        """
        return screenshot_size(self.width, self.height)


def screenshot_size(w: int, h: int) -> bool:
    """竖屏比例、够高 —— 大概是手机截图。纯函数，给 `MediaRef.screenshot` 和灌库脚本共用。

    **这是个粗判据，只当描述字段用，不参与距离判定。** 理由是实测过：
    `@止谣君` 732 张有尺寸的图里 384 张（52%）命中 1.6/1200 这条线，
    但两张**内容完全无关**的截图 pHash 距离会是 4~6（1320×2107 推文截图
    和 83×180 微博截图），而**同一张图和它的缩略图**宽高比也能差 18%
    （400×563 的老照片 vs 151×180 的缩略图）。用宽高比既拦不住假阳性，
    也会误伤真阳性。

    所以这里只回答「这张图像不像截图」，判断要不要拿它比距离是调用方的事。
    """
    if not (w and h):
        return False
    return h / max(w, 1) >= 1.5 and h >= 1000


@dataclass
class MediaHit:
    """一张图在旧帖里出现过。"""
    url: str
    phash: str
    distance: int
    old_url: str
    old_mid: str
    old_when: str
    old_text: str
    old_claim: str = ""


# ── 哈希 ──────────────────────────────────────────────────────────────────
def _dct_matrix(n: int):
    """n×n 的 DCT-II 变换矩阵。直接算矩阵比调 scipy 省一个依赖。"""
    import math
    m = []
    for k in range(n):
        row = []
        c = math.sqrt(1.0 / n) if k == 0 else math.sqrt(2.0 / n)
        for x in range(n):
            row.append(c * math.cos(math.pi * (2 * x + 1) * k / (2.0 * n)))
        m.append(row)
    return m


_DCT = _dct_matrix(PHASH_SCALE)


def phash_bytes(raw: bytes) -> tuple[str, int, int]:
    """从图片字节算 pHash。返回 (hex, w, h)。失败返回 ("", 0, 0)。"""
    try:
        from PIL import Image
    except ImportError:
        return "", 0, 0
    try:
        im = Image.open(io.BytesIO(raw))
        w, h = im.size
        im = im.convert("L").resize((PHASH_SCALE, PHASH_SCALE), Image.Resampling.LANCZOS)
    except Exception:      # noqa: BLE001
        return "", 0, 0
    px = list(im.getdata())
    n = PHASH_SCALE
    # 行 DCT
    tmp = []
    for y in range(n):
        row = px[y * n:(y + 1) * n]
        for k in range(n):
            s = 0.0
            m = _DCT[k]
            for x in range(n):
                s += row[x] * m[x]
            tmp.append(s)
    # 列 DCT
    coef = []
    for k in range(PHASH_SIZE):
        for j in range(PHASH_SIZE):
            s = 0.0
            mk = _DCT[k]
            for y in range(n):
                s += tmp[y * n + j] * mk[y]
            coef.append(s)
    # 去掉 DC（coef[0]），用剩下的中位数做阈值
    rest = coef[1:]
    med = sorted(rest)[len(rest) // 2]
    bits = "".join("1" if c > med else "0" for c in coef)
    val = int(bits, 2)
    return f"{val:016x}", w, h


def hamming(a: str, b: str) -> int:
    if not a or not b or len(a) != len(b):
        return 999
    return bin(int(a, 16) ^ int(b, 16)).count("1")


# ── 抽取与下载 ────────────────────────────────────────────────────────────
def extract_urls(html_or_text: str) -> list[str]:
    """从正文里抽图片/视频地址，去重保序。"""
    if not html_or_text:
        return []
    urls = RE_IMG.findall(html_or_text) or []
    urls += RE_IMG_PLAIN.findall(html_or_text)
    out, seen = [], set()
    for u in urls:
        u = u.replace("&amp;", "&")
        # 微博的缩略图和大图路径不同（/wap180/ vs /large/），统一成 large 才能比
        u = re.sub(r"/(?:wap\d+|thumb\d+|orj\d+)/", "/large/", u)
        if u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out


def pics_of(mblog: dict) -> list[str]:
    """从 m.weibo.cn 的 mblog 对象里取大图地址。

    正文 `text` 里只有表情包（`face.t.sinajs.cn`），新闻图在 `pics` 数组里，
    这是两套完全不同的地址来源 —— 第一版只从 text 抽，抽到的全是表情，
    真实新闻图一个都没有。
    """
    out, seen = [], set()
    for p in (mblog.get("pics") or []):
        if isinstance(p, str):
            u = p
        else:
            u = ((p.get("large") or {}).get("url")
                 or (p.get("bmiddle") or {}).get("url")
                 or p.get("url") or "")
        if not u:
            continue
        u = re.sub(r"/(?:wap\d+|thumb\d+|orj\d+|mw\d+|thumbnail)/", "/large/", u)
        if u in seen:
            continue
        seen.add(u)
        out.append(u)
    pi = mblog.get("page_info") or {}
    if pi.get("type") == "video":
        for key in ("page_pic", "page_url"):
            v = pi.get(key)
            if isinstance(v, dict):
                v = v.get("url")
            if v and v not in seen:
                seen.add(v)
                out.append(v)
    return out


def date_from_url(url: str) -> str:
    m = RE_URL_DATE.search(url or "")
    if not m:
        return ""
    y, mo, d = m.groups()
    if not (2000 <= int(y) <= 2100 and 1 <= int(mo) <= 12 and 1 <= int(d) <= 31):
        return ""
    return f"{y}-{mo}-{d}"


def fetch_one(session, url: str, timeout: int = 15) -> MediaRef:
    """下一条媒体并算好全部特征。失败不抛，记在 error 里。"""
    ref = MediaRef(url=url, url_date=date_from_url(url))
    if re.search(r"\.(?:mp4|m3u8|mov)(?:\?|$)", url, re.I):
        ref.kind = "video"
        return ref            # 视频不下载，只留地址（下载体积不可控）
    try:
        # 图床看 Referer：只有 UA 会 403 170B，必须带上 m.weibo.cn。
        # Session 没有 requests 那套 .get()，要走自己的 request()；
        # allow_retry=False —— 图床 403 不该触发 4~25 秒退避，那是给写接口用的。
        r = (session.request("GET", url, referer=(E.base.m + '/'), allow_retry=False)
             if hasattr(session, "request") else
             session.get(url, timeout=timeout, allow_redirects=True,
                         headers={"Referer": (E.base.m + '/')}))
        if r.status_code != 200:
            ref.error = f"HTTP {r.status_code}"
            return ref
        raw = r.content
        ref.size = len(raw)
        ref.phash, ref.width, ref.height = phash_bytes(raw)
        ref.exif = read_exif(raw)
    except Exception as e:      # noqa: BLE001
        ref.error = f"{type(e).__name__}: {e}"
    return ref


def read_exif(raw: bytes) -> dict:
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        ex = im.getexif() or {}
    except Exception:      # noqa: BLE001
        return {}
    out = {}
    for tag_id, name in EXIF_TAGS.items():
        try:
            v = ex.get(tag_id)
        except Exception:      # noqa: BLE001
            v = None
        if v:
            out[name] = str(v).strip()
    return out


# ── 图库 ──────────────────────────────────────────────────────────────────
class MediaStore:
    """自己攒的图库。没有第三方反查接口，所以只能靠「见过的图」比对。

    这不是替代反向图片搜索 —— 是补它缺的那一块：反向搜索能告诉你「这图网上
    还有」，但告诉不了你「这图上周出现在另一个案子里，当时配的是完全不同的说法」。
    后者恰恰是移花接木的定义。
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.items: dict[str, dict] = {}      # phash -> record
        self._keys: list[str] = []            # phash，与 _arr 同序
        self._arr = None                      # uint64 数组，向量化汉明距离用
        self._dirty = True
        self.load()

    # ── 索引 ────────────────────────────────────────────────────────────

    def _build_index(self) -> None:
        """把 phash 转成 uint64 数组。159 万条约 12.7 MB，一次扫描 5~10ms。

        为什么不建多索引哈希（切 8 段、查 9 个桶）：那种做法要维护
        8 × N 个字典条目，159 万条就是 1200 万个引用，光索引就比数据大；
        而 numpy 全表扫描一次只要 5ms，够用。
        """
        self._dirty = False
        if _np is None or not self.items:
            self._arr = None
            self._keys = []
            return
        keys = list(self.items)
        arr = _np.empty(len(keys), dtype=_np.uint64)
        ok = []
        for i, h in enumerate(keys):
            try:
                arr[i] = int(h, 16)
                ok.append(i)
            except Exception:
                arr[i] = 0
        self._keys = [keys[i] for i in ok]
        self._arr = arr[ok] if len(ok) != len(keys) else arr

    def _ensure_index(self) -> None:
        if self._dirty:
            self._build_index()

    def load(self) -> None:
        """读 jsonl。

        同一 phash 出现多次时**合并进 `uids`**，而不是覆盖 ——
        这张图被哪几个账号用过，本身就是「这几个号是一伙的」的证据，
        灌库时按 phash 去重会把这个信息丢掉（踩过：135 万条算出来 0 组共享）。
        """
        if not self.path.exists():
            return
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as e:
                    safe.skip(__file__, e)
                    continue
                ph = rec.get("phash")
                if not ph:
                    continue
                uid = rec.get("uid") or ""
                old = self.items.get(ph)
                if old is None:
                    rec["uids"] = [uid] if uid else list(rec.get("uids") or [])
                    self.items[ph] = rec
                else:
                    us = old.setdefault("uids", [])
                    if uid and uid not in us:
                        us.append(uid)

    def add(self, ref: MediaRef, mid: str, when: str, text: str,
            subject: str = "", claim: str = "") -> None:
        if not ref.phash:
            return
        self.items[ref.phash] = {
            "phash": ref.phash, "url": ref.url, "mid": mid, "when": when,
            "text": text[:300], "subject": subject, "claim": claim,
            "w": ref.width, "h": ref.height, "shot_at": ref.shot_at,
            "edited": ref.edited, "shot": ref.screenshot, "ts": time.time(),
        }
        self._dirty = True

    def lookup(self, phash: str, max_dist: int = SAME_IMAGE_DIST,
               limit: int = 0) -> list[tuple[int, dict]]:
        """按汉明距离找同一张图的旧记录，距离升序。

        有 numpy 时走整表向量化（135 万条 ~8ms），否则退回线性扫描。
        `limit` 只保留最近的若干条 —— 百万级库上 `max_dist` 稍微放宽就会
        命中几百条，全返回没有意义还会拖慢调用方。
        """
        if not phash:
            return []
        self._ensure_index()
        if self._arr is None:
            out = []
            for h, rec in self.items.items():
                d = hamming(phash, h)
                if d <= max_dist:
                    out.append((d, rec))
            out.sort(key=lambda x: x[0])
            return out[:limit] if limit else out
        try:
            q = _np.uint64(int(phash, 16))
        except Exception:
            return []
        x = self._arr ^ q
        # numpy 2.0 有 bitwise_count；更早的版本用查表
        if hasattr(_np, "bitwise_count"):
            dist = _np.bitwise_count(x)
        else:                                    # pragma: no cover
            lut = _np.array([bin(i).count("1") for i in range(256)], dtype=_np.uint8)
            dist = _np.zeros(len(x), dtype=_np.uint16)
            for sh in range(0, 64, 8):
                dist += lut[((x >> _np.uint64(sh)) & _np.uint64(0xFF)).astype(_np.uint8)]
        idx = _np.flatnonzero(dist <= max_dist)
        if limit and len(idx) > limit:
            idx = idx[_np.argsort(dist[idx])[:limit]]
        got = sorted(((int(dist[i]), self._keys[int(i)]) for i in idx), key=lambda t: t[0])
        return [(d, self.items[h]) for d, h in got]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as f:
            for rec in self.items.values():
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def __len__(self) -> int:
        return len(self.items)


# ── 核验 ──────────────────────────────────────────────────────────────────
def check_post(session, post, store: MediaStore, mid: str = "",
               max_images: int = 4, pace: float = 0.8,
               pic_urls: list[str] | None = None,
               log=lambda *a, **k: None) -> tuple[list[MediaRef], list[MediaHit], str]:
    """核验一条帖子里的图片。返回 (媒体特征, 图库命中, 一句话结论)。

    结论不叫「这是假图」，叫「这张图此前出现在别的说法里」—— 后者是可以指出来
    给人复核的事实，前者是判断。
    """
    html = getattr(post, "text", "") or ""
    # 新闻图不在正文里：`post` 若有 pics（mblog 原始对象）优先用它，
    # 其次用调用方传进来的 pic_urls，最后才从正文 HTML 抽（那只抽得到表情）。
    urls = list(pic_urls or [])
    if not urls:
        raw = getattr(post, "pics", None) or (post.get("pics") if isinstance(post, dict) else None)
        if raw:
            urls = pics_of({"pics": raw})
    if not urls:
        urls = extract_urls(html)
    urls = urls[:max_images]
    refs: list[MediaRef] = []
    hits: list[MediaHit] = []
    for u in urls:
        ref = fetch_one(session, u)
        refs.append(ref)
        if ref.phash:
            # 阈值随库大小收缩：百万级库上 18 会命中上千条（含随机假 hash）
            crop = safe_crop_dist(len(store))
            for dist, rec in store.lookup(ref.phash, max_dist=crop, limit=8):
                if rec.get("mid") == mid:
                    continue        # 自己的记录不算
                hits.append(MediaHit(
                    url=ref.url, phash=ref.phash, distance=dist,
                    old_url=rec.get("url", ""), old_mid=rec.get("mid", ""),
                    old_when=rec.get("when", ""), old_text=rec.get("text", ""),
                    old_claim=rec.get("claim", ""),
                ))
            # 先查后加：查的是「此前的记录」，加的是「这一条以后也进库」。
            # 漏了这一步，图库永远是空的，命中率恒为 0。
            # 超长截图不进库（见 MediaRef.aspect_ok）—— 它们会自己制造误报。
            if ref.aspect_ok:
                store.add(ref, mid=mid, when=getattr(post, "when", "") or "",
                          text=html, subject=getattr(post, "query", "") or "", claim="")
        time.sleep(pace)

    notes = []
    if not urls:
        notes.append("帖子里没有图片")
    if hits:
        best = hits[0]
        notes.append(f"这张图此前出现过（{best.old_when}，汉明距离 {best.distance}）")
        if best.old_claim:
            notes.append(f"当时的说法是「{best.old_claim[:30]}」")
    old = [r for r in refs if r.shot_at or r.url_date]
    if old:
        earliest = min([r.shot_at or r.url_date for r in old])
        notes.append(f"最早可考的拍摄/发布线索 {earliest}")
    edited = [r for r in refs if r.edited]
    if edited:
        notes.append(f"{len(edited)} 张图带编辑软件标记（{edited[0].exif.get('software','')}）")
    skipped = [r for r in refs if r.phash and not r.aspect_ok]
    if skipped:
        r0 = skipped[0]
        notes.append(f"{len(skipped)} 张图长宽比超出可比值域未入库"
                     f"（{r0.width}×{r0.height}，pHash 会把长截图压扁成排版相似）")
    return refs, hits, "；".join(notes) if notes else ""


def report(refs: list[MediaRef], hits: list[MediaHit], note: str) -> str:
    lines = []
    if note:
        lines.append(f"  {note}")
    for r in refs:
        bits = [f"{r.width}×{r.height}" if r.width else "?",
                f"{r.size} B" if r.size else r.error or "?"]
        if r.phash:
            bits.append(f"phash {r.phash}")
        if r.shot_at:
            bits.append(f"拍摄 {r.shot_at}")
        if r.url_date:
            bits.append(f"URL 日期 {r.url_date}")
        if r.edited:
            bits.append(f"编辑过（{r.exif.get('software')}）")
        lines.append("  " + " ｜ ".join(bits))
    for h in hits:
        lines.append(f"  ↺ 与 {h.old_when} 的图相同（距离 {h.distance}）：{(h.old_text or '')[:50]}")
    return "\n".join(lines)
