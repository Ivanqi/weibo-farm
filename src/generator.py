"""生成器指纹：抓「文案是被同一个工具生成的」，而不是「同一批号又来了」。

为什么需要这一层（2026-11-26，用户给出的水军方法论之后）：
- 底层水军号是**一次性消耗品**：做完一轮就封存/废弃，下一轮换全新面孔。所以任何
  「找同一批号复现」的判据（阵型、协同簇、跨帖号、跨词条同文号）都必然空手——
  我上一轮把主键换成 uid，等于去抓水军刻意避免的东西。
- 但**工具不会年年换**：同一套文案生成器产出的东西，换号、换事件、换年份，
  骨架是同一套 —— 固定开场（「近日，」「有网友爆料」）、固定转折（「不得不说」「说白了」）、
  固定收尾（「你怎么看？」）、固定标点与 emoji 序列、固定句长节奏。
- 所以这一层把文本**去实体化**成骨架再比：数字→⟨N⟩、地名/机构名→⟨E⟩、@昵称→⟨U⟩、
  话题→⟨T⟩、URL→⟨L⟩，标点归一，然后比 4-gram 骨架的 Jaccard。
  两个号写「重庆张先生 20 万」和「河南李女士 18 万」在文本相似度上是 0.3，
  在骨架相似度上是 0.9 —— 这才叫同一条产线。

刻意不做的：
- 不打「是不是水军」的分。这一层只回答「这几段话是不是同一条产线出来的」，
  定性要靠批次（注册段）+ 调度（同分钟）+ 战役（同一叙事目标）三项另加。
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

N = 4                      # 骨架 4-gram
SAME = 0.55                # 骨架 Jaccard 阈值（比文本同稿的 0.80 宽：实体被抹掉了）
MIN_UIDS = 3               # 至少 3 个不同账号
MIN_CHARS = 20

RE_URL = re.compile(r"https?://\S+|m\.weibo\.cn/\S+")
RE_AT = re.compile(r"@[\w\-\u4e00-\u9fa5]{1,20}")
RE_TOPIC = re.compile(r"#[^#]{1,30}#")
RE_NUM = re.compile(r"\d+(?:\.\d+)?[万亿千百十]?")
# 地名/机构：常见省级 + 「市/县/区/镇/村/公司/大学/医院/法院/警方/学校」后缀
RE_ORG = re.compile(
    r"[\u4e00-\u9fa5]{2,4}(?:省|市|县|区|镇|村|街道|公司|集团|大学|学院|医院|法院|检察院|公安|警方|学校|中学|小学)")
RE_PUNCT = re.compile(r"[，。！？；：、,.!?;:~～…\-\s]+")
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def skeleton(text: str) -> str:
    """把一段话抹成「产线骨架」。"""
    t = text or ""
    t = RE_URL.sub(" ⟨L⟩ ", t)
    t = RE_AT.sub(" ⟨U⟩ ", t)
    t = RE_TOPIC.sub(" ⟨T⟩ ", t)
    t = RE_ORG.sub(" ⟨E⟩ ", t)
    t = RE_NUM.sub(" ⟨N⟩ ", t)
    t = RE_PUNCT.sub(" ", t)
    return " ".join(t.split())


def emoji_run(text: str) -> str:
    """emoji 序列（连在一起算一组）—— 生成器最爱在这里留指纹。"""
    return "".join(EMOJI.findall(text or ""))[:20]


def punct_seq(text: str) -> str:
    """标点序列（只留标点）—— 中英标点混用、连续感叹号都是产线习惯。"""
    return "".join(ch for ch in (text or "") if ch in "，。！？；：、,.!?;:~～…")[:40]


def grams(s: str, n: int = N) -> set:
    s = s.replace(" ", "")
    if len(s) < n:
        return {s} if s else set()
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def jac(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def fingerprint(text: str) -> dict:
    sk = skeleton(text)
    return {"sk": sk, "g": grams(sk), "emoji": emoji_run(text),
            "punct": punct_seq(text), "n": len(sk)}


def similar(a: dict, b: dict) -> float:
    """骨架相似度；两条都短于阈值时直接判否，避免「三个字的帖全都一样」。"""
    if a["n"] < MIN_CHARS or b["n"] < MIN_CHARS:
        return 0.0
    return jac(a["g"], b["g"])


def cluster(posts: list[dict], same: float = SAME, min_uids: int = MIN_UIDS,
            key_text: str = "text", key_time: str = "t_pub") -> list[dict]:
    """按骨架聚类。返回按「账号数」降序的簇。

    用倒排索引取候选（骨架 4-gram → 帖），避免 O(n²)：与 `src/claims.py` 同一套手法，
    但这里比的是**骨架**，所以「换地名换金额」的同一模板能聚到一起。
    """
    rows, fps = [], []
    for p in posts:
        txt = p.get(key_text) or ""
        if len(txt) < MIN_CHARS:
            continue
        f = fingerprint(txt)
        if len(f["g"]) < 4:
            continue
        rows.append(p)
        fps.append(f)
    idx: dict[str, list[int]] = defaultdict(list)
    for i, f in enumerate(fps):
        for g in f["g"]:
            idx[g].append(i)
    parent = list(range(len(rows)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for g, ids in idx.items():
        if len(ids) < 2 or len(ids) > 400:      # 太常见的 gram 没有区分度
            continue
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                i, j = ids[a], ids[b]
                if find(i) == find(j):
                    continue
                if similar(fps[i], fps[j]) >= same:
                    union(i, j)

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(rows)):
        groups[find(i)].append(i)

    out = []
    for root, ids in groups.items():
        uids = {str(rows[i].get("uid") or "") for i in ids}
        uids.discard("")
        if len(uids) < min_uids:
            continue
        rep = max(ids, key=lambda i: len(fps[i]["sk"]))
        ts = [rows[i].get(key_time) or 0 for i in ids if rows[i].get(key_time)]
        out.append({
            "sk": fps[rep]["sk"][:120], "n_posts": len(ids), "n_uids": len(uids),
            "posts": [rows[i] for i in ids],
            "t_min": min(ts) if ts else 0.0, "t_max": max(ts) if ts else 0.0,
            "emoji": Counter(fps[i]["emoji"] for i in ids if fps[i]["emoji"]).most_common(3),
            "punct": Counter(fps[i]["punct"] for i in ids if len(fps[i]["punct"]) >= 3).most_common(3),
        })
    out.sort(key=lambda c: (-c["n_uids"], -c["n_posts"]))
    return out


def line_of(c: dict) -> str:
    span = (c["t_max"] - c["t_min"]) / 60.0 if c["t_min"] else 0.0
    return ("%d 号 · %d 帖 · 跨度 %.0f 分钟" % (c["n_uids"], c["n_posts"], span))


def triage(c: dict, cache: dict | None = None, burst_s: float = 300.0) -> dict:
    """给一个骨架簇分档：这是「分发网」还是「疑似投放」。

    三项信号（缺一项就降级，任何单项都不足以定性）：
    1. **生成器**：同骨架（本簇的存在前提）；
    2. **调度器**：齐发窗口 —— 相邻发帖间隔中位 ≤ `burst_s` 秒；
    3. **批次**：同注册日的号 ≥2 个（主页核验过才可算，缓存里没有就算没拿到）。
    外加一档「谁在发」：政务/媒体占比 ≥0.6 → 分发网（几乎必然如此，因为热搜原帖层是媒体地盘）。
    """
    from src import account_kind as AK

    names = [p.get("name") or "" for p in c["posts"]]
    sh = AK.shares(names)
    ts = sorted(p.get("t_pub") or 0 for p in c["posts"] if p.get("t_pub"))
    gaps = [b - a for a, b in zip(ts, ts[1:])] if len(ts) >= 2 else []
    gaps = [g for g in gaps if g >= 0]
    gap_med = (sorted(gaps)[len(gaps) // 2] if gaps else 0.0)
    burst = bool(gaps) and gap_med <= burst_s

    days = []
    for p in c["posts"]:
        if not cache:
            continue
        d = cache.get("d:" + str(p.get("uid") or "")) or {}
        ca = str(d.get("created_at") or "")[:10]
        if ca:
            days.append(ca)
    same_day = len(days) - len(set(days))

    org_share = sh["gov"] + sh["media"] + sh["org"]
    if org_share >= 0.6:
        label, why = "分发网（政务/媒体）", "这批号 %d/%d 是机构号，同稿多半是多端发布" % (
            int(round(org_share * sh["n"])), sh["n"])
    elif burst and same_day >= 2:
        label, why = "疑似投放（齐发 + 同批注册）", "间隔中位 %.0f 秒，且 %d 个号同一天注册" % (
            gap_med, same_day)
    elif burst:
        label, why = "待核（齐发，但没拿到注册日）", "间隔中位 %.0f 秒；补主页核验才能定" % gap_med
    else:
        label, why = "待核（散点）", "间隔中位 %.0f 秒，不像同一时刻唤起" % gap_med

    return {"label": label, "why": why, "gap_med_s": round(gap_med, 1), "burst": burst,
            "same_reg_day": same_day, "org_share": round(org_share, 3),
            "gov_share": round(sh["gov"], 3), "media_share": round(sh["media"], 3)}
