"""三个新方向的证据卡：旧素材复用 / 评论区控评 / 一人多号。

都不依赖明星词条，也不依赖性别议题。

## A. `--reuse` 旧素材复用（张冠李戴）

同一段文字或同一张图，出现在**两个不同事件**里。舆情里最常见的形态是：
某次事故的现场图，被搬到另一起事故下当「现场」。判据用可复核的锚点——
- 文字：4-gram 包含率 ≥0.6，且两条帖的 `topic` 不同（不同事件）
- 图片：**图片 URL 完全相同**（同一条微博被反复套用）。内容相同但 URL 不同的情况
  需要图像指纹，目前没做，卡片里会写明这个缺口。

## B. `--comments` 评论区控评

抓热帖前几页评论，看前排是不是**清一色同一句式**。判据：
- 评论正文（去表情去标点）4-gram 完全相同或包含率 ≥0.8 的账号 ≥3 个
- 且这些账号的赞都 ≤2（前排却没人点赞 = 不自然）
返回「模板句 + 账号 + 时间 + 赞」，读者点开帖子的评论区就能对着看。

## C. `--aliases` 一人多号

同一昵称模板（去掉尾部数字/表情/`_1` 这类后缀后完全相同）+ 号段相邻 + 发同一段话。
判据：昵称归一化后相同且 uid 前 5 位相同 → 同批注册；≥2 个这样的号 → 出卡。

## 用法

    python -m scripts.evidence_other --reuse --days 8
    python -m scripts.evidence_other --aliases --days 8
    python -m scripts.evidence_other --comments --posts 6 --pages 2
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

import yaml                                                       # noqa: E402
from src import imgmatch as _IM                                   # noqa: E402

from src.mongo_store import MongoStore, default_db, default_uri    # noqa: E402

from src.evidence.card import dbref  # 统一 MongoStore / Database

CST = datetime.timezone(datetime.timedelta(hours=8))
N = 4


def _t(ts) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(ts), CST).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"

def _own(text: str) -> str:
    t = (text or "").split("//@")[0]
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"#[^#]{1,30}#", " ", t)
    return re.sub(r"\s+", " ", t).strip()

def _sh(text: str, n: int = N) -> frozenset:
    t = re.sub(r"\s+", "", text)
    return frozenset(t[i:i + n] for i in range(max(0, len(t) - n + 1)))

def _contain(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))

def _write(name: str, md: str) -> Path:
    day = time.strftime("%Y%m%d")
    out = ROOT / "article" / "evidence" / day
    out.mkdir(parents=True, exist_ok=True)
    p = out / ("%s-%s.md" % (name, time.strftime("%H%M%S")))
    p.write_text(md, encoding="utf-8")
    print("卡片 → %s" % p.relative_to(ROOT))
    return p

# 同一张图重新上传后会重压缩/加平台水印，dHash 通常差 0~3 位
IMG_HAMMING = 4
IM_CONTAIN = 0.45        # 与 src/imgmatch.CONTAIN 保持一致（写死是故意的：卡片是快照）


def reuse(db, days: float = 8.0, min_len: int = 24) -> dict:
    since = time.time() - days * 86400
    rows = []
    for r in dbref(db)["posts"].find(
            {"fetched_at": {"$gte": since}},
            {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1, "topic": 1,
             "when": 1, "pics": 1, "likes": 1, "reposts": 1}):
        t = _own(r.get("text") or "")
        if len(t) >= min_len:
            sh = _sh(t)
            # 信息量门槛：独特 4-gram 太少、「字符种类/长度」太低的（啊啊啊啊…）不算素材复用
            if len(sh) < 6 or len(set(t)) / max(1, len(t)) < 0.25:
                continue
            r["_t"], r["_sh"] = t, sh
            rows.append(r)
    # 图片复用：先按感知哈希（同图重传也会命中），再退回 URL 完全相同。
    # 为什么不能只比 URL：换号重发会重新上传，文件名必变；实测 271 张图里 URL 复用 0 组。
    picks = [u for r in rows for u in (r.get("pics") or []) if isinstance(u, str)]
    h2, t2 = {}, {}
    if picks:
        for d in dbref(db)["pics"].find({"url": {"$in": picks}, "ok": True},
                                 {"_id": 0, "url": 1, "h": 1, "txt": 1}):
            h2[d["url"]] = d["h"]
            if d.get("txt"):
                t2[d["url"]] = set(d["txt"])
    img_reuse = {}
    if h2:
        by_h = collections.defaultdict(set)
        for r in rows:
            for u in (r.get("pics") or []):
                hh = h2.get(u) if isinstance(u, str) else None
                if hh:
                    by_h[hh].add(r["topic"])
        # 汉明距离 ≤ IMG_HAMMING 的哈希并成一族（重压缩/加水印会差 1~3 位）
        hs = list(by_h)
        parent = {h: h for h in hs}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def ham(a: str, b: str) -> int:
            return bin(int(a, 16) ^ int(b, 16)).count("1")

        for i, a in enumerate(hs):
            for b in hs[i + 1:]:
                if ham(a, b) <= IMG_HAMMING:
                    ra, rb = find(a), find(b)
                    if ra != rb:
                        parent[rb] = ra
        fam = collections.defaultdict(set)
        for h in hs:
            fam[find(h)] |= by_h[h]
        img_reuse = {k: sorted(v) for k, v in fam.items() if len(v) >= 2}
    # 第二级：OCR 文本指纹。dHash 抗不了裁剪/加框/再截图（实测差 10~41 位），
    # 但「图里的字」几乎不变（裁剪后 4-gram 包含率 0.54~0.86、嵌屏 0.75~0.97）。
    # 所以截图的复用按文字聚，纯图片（OCR 出 0 字）看不见 —— 这条边界写在卡片的局限里。
    if t2:
        us = list(t2)
        url_topics = collections.defaultdict(set)
        for r in rows:
            for u in (r.get("pics") or []):
                if isinstance(u, str):
                    url_topics[u].add(r["topic"])
        parent2 = {u: u for u in us}

        def find2(x):
            while parent2[x] != x:
                parent2[x] = parent2[parent2[x]]
                x = parent2[x]
            return x

        for i, a in enumerate(us):
            for b in us[i + 1:]:
                ok, _ = _IM.same_text(t2[a], t2[b])
                if ok:
                    ra, rb = find2(a), find2(b)
                    if ra != rb:
                        parent2[rb] = ra
        fam2 = collections.defaultdict(set)
        for u in us:
            fam2[find2(u)] |= url_topics.get(u, set())
        for k, v in fam2.items():
            if len(v) >= 2:
                img_reuse["txt:" + str(k)[-40:]] = sorted(v)

    url2 = collections.defaultdict(set)
    for r in rows:
        for u in (r.get("pics") or []):
            if isinstance(u, str):
                url2[u].add(r["topic"])
    for u, ts in url2.items():
        if len(ts) >= 2 and u not in h2:
            img_reuse[u] = sorted(ts)
    # 文字跨事件复用
    pairs = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if a["topic"] == b["topic"]:
                continue
            c = _contain(a["_sh"], b["_sh"])
            if c >= 0.6:
                pairs.append((c, a, b))
    pairs.sort(key=lambda x: -x[0])
    # 同一段话只留一条代表（A-B 与 A-C 合并）
    seen, uniq = set(), []
    for c, a, b in pairs:
        k = (a["_t"][:20], b["_t"][:20])
        if k in seen:
            continue
        seen.add(k)
        uniq.append((c, a, b))
    return {"days": days, "n": len(rows), "pairs": uniq[:20],
            "n_pairs": len(uniq), "img_reuse": img_reuse,
            "n_img_posts": sum(1 for r in rows if r.get("pics"))}

def render_reuse(d: dict) -> str:
    A, w = [], None
    w = A.append
    w("# 旧素材复用 · 证据卡")
    w("")
    w("窗口 **近 %.0f 天** · 正文 ≥24 字的自评 **%d 条** · 带图帖 **%d 条**"
      % (d["days"], d["n"], d["n_img_posts"]))
    w("")
    w("> 查的是「同一段话/同一张图出现在两个不同事件下」。这类形态在事故、灾害、"
      "冲突类舆情里最常见——旧图当新图，旧文案换个人名。")
    w("")
    w("## 0. 结论")
    w("")
    w("- 跨事件同文（4-gram 包含率 ≥0.6）**%d 对**" % d["n_pairs"])
    n_txt = sum(1 for k in d["img_reuse"] if str(k).startswith("txt:"))
    n_hash = sum(1 for k in d["img_reuse"] if not str(k).startswith("txt:") and "/" not in str(k))
    n_url = len(d["img_reuse"]) - n_txt - n_hash
    w("- 同一张图出现在 **%d 组**不同议题里（文字指纹 %d · 感知哈希 %d · 仅 URL 相同 %d）"
      % (len(d["img_reuse"]), n_txt, n_hash, n_url))
    w("")
    if d["n_pairs"]:
        w("## 1. 跨事件同文（前 10 对）")
        w("")
        w("| 相似度 | 事件A | 事件B | 正文（A 侧） |")
        w("|---|---|---|---|")
        for c, a, b in d["pairs"][:10]:
            w("| %.2f | %s | %s | %s |" % (c, a["topic"], b["topic"],
                                           a["_t"][:44].replace("|", "/")))
        w("")
        w("### 明细（前 3 对，带链接）")
        w("")
        for c, a, b in d["pairs"][:3]:
            w("**相似度 %.2f**" % c)
            w("")
            w(('- [%s](' + E.base.m + '/detail/%s) · %s · %s · 赞 %s')
              % (a.get("name") or "-", a["mid"], a["topic"], _t(a.get("when")), a.get("likes")))
            w("  > %s" % a["_t"][:120])
            w(('- [%s](' + E.base.m + '/detail/%s) · %s · %s · 赞 %s')
              % (b.get("name") or "-", b["mid"], b["topic"], _t(b.get("when")), b.get("likes")))
            w("  > %s" % b["_t"][:120])
            w("")
    if d["img_reuse"]:
        w("## 2. 同一张图跨议题出现")
        w("")
        w("| 依据 | 图片 | 出现在 |")
        w("|---|---|---|")
        for u, ts in list(d["img_reuse"].items())[:10]:
            kind = ("文字指纹（OCR 4-gram 包含率 ≥%.2f）" % IM_CONTAIN)                 if str(u).startswith("txt:") else ("感知哈希（汉明 ≤%d）" % IMG_HAMMING)
            w("| %s | %s | %s |" % (kind, str(u).split("/")[-1][:34], "、".join(ts)))
        w("")
    w("## 3. 怎么复核 + 局限")
    w("")
    w("复核：点开两条链接，比对①文字是否逐字相同 ②图片是不是同一张 ③发布时间先后。"
      "**先发的那个才是原始出处**。")
    w("")
    w("- 图比对做了两级：dHash（抗重压缩/滤镜，抗不了裁剪加框）+ OCR 文字指纹"
      "（抗裁剪/加框/嵌屏，包含率 0.54~0.97）。**纯图片没有字，这一级看不见**"
      "（照片、梗图、无字长图）—— 要覆盖得靠 SIFT/ORB + RANSAC，目前没做。")
    w("- 跨事件同文也可能是正常引用（新闻通稿、政策原文），所以卡片只列事实，"
      "「是不是造谣」要看原始出处与时间先后。")
    w("- 我们的语料是搜索页一屏，覆盖率有限；没出现在语料里不等于没有。")
    w("")
    return "\n".join(A)
