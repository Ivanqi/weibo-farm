"""主体与利益方：这条热搜到底在推什么、谁获益。

## 卡片平淡的真原因

原卡片只回答「我们看到了什么」（粉丝档位、首发时差），没回答「谁在卖」。
读者看完不知道这条热搜背后是什么生意，于是觉得「平淡」。

## 怎么抽（全部来自同一批帖的正文与作者，不新增请求）

1. **作品/产品**：书名号 `《…》` —— 影视、游戏、剧集几乎都这么写。
2. **机构**：昵称或正文里带 `影业|影视|传媒|娱乐|票务|院线|发行|官方微博|新闻|日报|电视台`；
   蓝V 也算（`verified_type` 非 -1/0）。
3. **商业动作**：正文命中 `预售|票房|定档|上映|首映|票|黄牛|溢价|炒至|盛典|周边|联名|代言|开售`，
   这些词出现 = 有人在做买卖，不是纯讨论。
4. **主体**：词条本身（去掉 `#` 和版次词）。

输出不是结论而是**线索表**：谁出现得多、谁最早发、带不带商业词、原句是什么。
判断留给读者，但把「票务/盛典预热」这种链条摆出来之后，读者自己就能看出来。
"""
from __future__ import annotations
from src.endpoints import E

import re

RE_WORK = re.compile(r"《([^》]{2,24})》")
RE_ORG = re.compile(
    r"(影业|影视|传媒|娱乐|文化|票务|院线|发行|官方微博|新闻|日报|晚报|电视台|广播|融媒)")
COMMERCE = (
    "预售", "票房", "定档", "上映", "首映", "首排", "门票", "抢票", "黄牛", "溢价", "炒至",
    "盛典", "周边", "联名", "代言", "带货", "开售", "发布会", "预告片", "点映", "上座率",
)
KIND_OF = {
    "work": "作品/产品", "org": "机构/媒体", "brand": "品牌/商业",
    "person": "人物", "topic": "词条本身",
}


def _cnt(counter: dict, key: str, row: dict) -> None:
    cur = counter.get(key)
    if cur is None:
        counter[key] = {"name": key, "n": 0, "likes": 0, "first": row.get("when") or 0,
                        "sample": (row.get("text") or "")[:80]}
        cur = counter[key]
    cur["n"] += 1
    cur["likes"] += int(row.get("likes") or 0)
    t = row.get("when") or 0
    if t and (not cur["first"] or t < cur["first"]):
        cur["first"] = t
        cur["sample"] = (row.get("text") or "")[:80]


def actors(posts: list[dict], kw: str) -> dict:
    """抽出「在推什么」。返回 works / orgs / commerce / verdict。"""
    works: dict[str, dict] = {}
    orgs: dict[str, dict] = {}
    commerce: dict[str, dict] = {}
    n = max(1, len(posts))

    for p in posts:
        text = p.get("text") or ""
        name = p.get("name") or ""
        for m in RE_WORK.findall(text):
            _cnt(works, m.strip(), p)
        if RE_ORG.search(name) or (int(p.get("verified_type") or -1) not in (-1, 0)):
            if name and RE_ORG.search(name):
                _cnt(orgs, name, p)
        for w in COMMERCE:
            if w in text:
                _cnt(commerce, w, p)

    def top(d: dict, k: int = 6) -> list[dict]:
        return sorted(d.values(), key=lambda r: (-r["n"], -r["likes"]))[:k]

    works_l, orgs_l, comm_l = top(works), top(orgs), top(commerce)
    comm_share = round(len({str(p.get("mid") or i) for i, p in enumerate(posts) if any(w in (p.get("text") or "")
                                                            for w in COMMERCE)}) / n, 3)
    # 判定：只描述「有没有商业动作」，不替读者下「这是广告」的结论。
    if comm_share >= 0.5:
        verdict = "超过一半的帖带商业动作（预售/票房/票务/盛典/周边），这是一次**售卖前的预热**"
    elif comm_share >= 0.2:
        verdict = "部分帖带商业动作，营销与讨论混在一起"
    else:
        verdict = "基本是内容讨论，没有明显的售卖动作"

    return {
        "kw": kw, "works": works_l, "orgs": orgs_l, "commerce": comm_l,
        "commerce_share": comm_share, "verdict": verdict, "n": len(posts),
    }


def render_lines(a: dict, fmt_time) -> list[str]:
    """把 actors() 的结果渲染成卡片行（Markdown）。"""
    out: list[str] = []
    if not a or not a.get("n"):
        return out
    out.append("**在推什么**：%s。" % a["verdict"])
    out.append("")
    rows: list[tuple[str, str, int, int, str, str]] = []
    for w in a.get("works") or []:
        rows.append((KIND_OF["work"], w["name"], w["n"], w["likes"],
                     fmt_time(w["first"]), w["sample"]))
    for o in a.get("orgs") or []:
        rows.append((KIND_OF["org"], o["name"], o["n"], o["likes"],
                     fmt_time(o["first"]), o["sample"]))
    if rows:
        out.append("| 类型 | 主体 | 帖数 | 赞合计 | 最早出现 | 原句 |")
        out.append("|---|---|---|---|---|---|")
        for k, nm, nn, lk, t, smp in rows[:10]:
            out.append("| %s | %s | %d | %d | %s | %s |" % (
                k, str(nm)[:22], nn, lk, t, " ".join(str(smp).split())[:40]))
        out.append("")
    if a.get("commerce"):
        out.append("商业动作词：%s" % "、".join(
            "%s(%d)" % (c["name"], c["n"]) for c in a["commerce"][:8]))
        out.append("")
    out.append("> 这张表回答的是「在卖什么」，不是「谁付了钱」。商业词多说明有人在做买卖，"
               "不代表平台收了推广费。")
    out.append("")
    return out


# ── 谁在受益（按发帖人类型分组） ─────────────────────────────────────────
# 用户 2026-12-01 的批注：「这张卡是满意的数据报表，但不能给事件定性」。
# 定性要靠「这批帖子里，谁有动机说这句话」。这里不猜付款方，只按
# 发帖人类型 × 有没有商业动作 分组，把「对某个品牌有利的帖子占多少」摆出来。

BENEFIT_KINDS = (
    ("brand", "品牌自宣（官微/旗舰店/店铺号）"),
    ("media", "媒体通稿（政务/新闻/融媒）"),
    ("mcn", "MCN 与营销号（带商业动作的个人号）"),
    ("fan", "粉丝团做数据"),
    ("person", "个人讨论（无商业动作）"),
)
RE_BRAND = re.compile(r"(官方微博|官微|旗舰店|专卖店|官方|店铺|自营|品牌)")
RE_FAN = re.compile(r"(粉丝|打投|应援|控评|超话|后援会|数据组)")


def _benefit_kind(row: dict) -> str:
    """给一条帖归一个「谁受益」的类。只读正文与昵称，不发请求。"""
    name = row.get("name") or ""
    text = row.get("text") or ""
    rec = (name + " " + text[:40])
    if RE_BRAND.search(name) or RE_FAN.search(name):
        return "brand" if RE_BRAND.search(name) else "fan"
    if RE_FAN.search(text):
        return "fan"
    try:
        from src.account_kind import kind_of as _kind
        k = _kind(name)
    except Exception:                                   # noqa: BLE001
        k = "person"
    if k in ("gov", "media"):
        return "media"
    if any(w in text for w in COMMERCE):
        return "mcn"
    return "person"


def benefit(posts: list[dict]) -> dict:
    """按「谁受益」分组统计。返回 {rows, n, commerce_share}。"""
    agg: dict[str, dict] = {}
    for p in posts:
        k = _benefit_kind(p)
        cur = agg.setdefault(k, {"n": 0, "likes": 0, "commerce": 0})
        cur["n"] += 1
        cur["likes"] += int(p.get("likes") or 0)
        if any(w in (p.get("text") or "") for w in COMMERCE):
            cur["commerce"] += 1
    n = max(1, len(posts))
    rows = []
    for key, label in BENEFIT_KINDS:
        v = agg.get(key)
        if not v:
            continue
        rows.append({"kind": key, "label": label, "n": v["n"],
                     "share": v["n"] / n, "likes": v["likes"],
                     "commerce_share": v["commerce"] / max(1, v["n"])})
    return {"rows": rows, "n": len(posts)}


def benefit_lines(posts: list[dict]) -> list[str]:
    b = benefit(posts)
    if not b["rows"]:
        return []
    out = ["**谁受益（按发帖人类型）**：这条词条里的帖子，分成这几拨人 ——", ""]
    out.append("| 发帖人类型 | 帖数 | 占比 | 赞合计 | 带商业动作 |")
    out.append("|---|---|---|---|---|")
    for r in b["rows"]:
        out.append("| %s | %d | %.0f%% | %d | %.0f%% |" % (
            r["label"], r["n"], r["share"] * 100, r["likes"], r["commerce_share"] * 100))
    out.append("")
    top = max(b["rows"], key=lambda r: r["n"])
    out.append("> 读法：占比最高的是「%s」（%.0f%%，%d 条）。"
               "它回答的是「这波讨论主要由谁在说话」，不是「谁付了钱」——"
               "付款方在我们能看到的数据里仍然不可判定。"
               % (top["label"], top["share"] * 100, top["n"]))
    return out


# ── 可点开复核的号 ────────────────────────────────────────────────────
def account_lines(posts: list[dict], cap: int = 8) -> list[str]:
    """列出「点开就能自己核」的号：粉丝、注册日（有缓存才写）、主页链接。"""
    seen: dict[str, dict] = {}
    for p in posts:
        uid = str(p.get("uid") or "")
        if not uid or uid in seen:
            continue
        seen[uid] = p
    if not seen:
        return []
    try:
        from src.evidence import demog as DG
        cache = DG.load_cache()
    except Exception:                                   # noqa: BLE001
        cache = {}
    rows = []
    for uid, p in seen.items():
        # 资料卡在 `u:<uid>`（性别/昵称/认证），属性明细在 `d:<uid>`（注册日/属地）。
        # 2026-12-11 之前资料卡也用裸 uid，只读裸 uid 会让注册日那一列永远空着。
        rec = dict(cache.get("u:" + uid) or {})
        rec.update(cache.get("d:" + uid) or {})
        fans = int(p.get("followers") or 0) or None
        rows.append({
            "uid": uid, "name": (p.get("name") or "")[:20], "fans": fans,
            "created": (rec.get("created_at") or "")[:10],
            "text": (p.get("text") or "")[:40],
        })
    rows.sort(key=lambda r: (r["fans"] is None, r["fans"] or 0))
    out = ["**可点开复核的号**（按粉丝从少到多，前 %d 个）：" % min(cap, len(rows)), ""]
    # 2026-12-08：这里原来是 5 列表格。表格的列宽在手机上会把正文挤成一条，而且
    # 「单元格里不能换行」这条约束被踩过两次（一次 9 张卡破版）。改成列表块：
    # 一个号两行，正文单独一行不限列宽，换行天然合法 —— 约束从「靠清洗规避」变成「结构上不存在」。
    from src.evidence import md as MD
    for r in rows[:cap]:
        _meta = "粉丝 %s · 注册 %s" % (r["fans"] if r["fans"] else "未知",
                                      r["created"] or "未知")
        out.append(('· **%s**（%s） · [点开主页](' + E.base.w + '/u/%s)')
                   % (MD.plain(r["name"] or r["uid"]), _meta, r["uid"]))
        if r["text"]:
            out.append("  > %s" % MD.plain(r["text"], 60))
    out.append("")
    out.append("> 这一节是可复核性：上面任何一行都能点开核对，"
               "不用相信我们的分类，自己去主页看他平时发什么。")
    return out
