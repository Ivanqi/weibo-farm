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
