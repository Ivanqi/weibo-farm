"""「帖 + 它在争什么」：把要求句和挡回句按**同一个对象**配成对子。

上一轮的教训写在这里，免得再退回句子级：
  单句分类器判不出「辩护」，因为辩护是**一对**属性 —— 有人被指摘、有人在挡回。
  句子级模型只能抓「别/不必/凭什么」的字面，把温和表态全收进来（实测 311 句里
  判出的「辩护」是「爱钱很正常」「彩礼不好评」）。

所以单位换成**对象**：
  1. 从句子抽对象（`subject_extract` 的主体 + 人名/机构/@/书名号/话题标签）；
  2. 句子分两档：`要求`（该/应该/必须/有义务…）、`挡回`（别绑架/没义务/凭什么要求…）；
  3. 同一对象下两档都出现 → 记一个**争夺点**（`duel`），带上两边原句与先后。

这不是判对错，是回答「这件事上，大家在争的是谁、各自拿什么理由」。
"""
from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import arguments as AR          # noqa: E402
from src import subject_extract as SE    # noqa: E402

RE_PERSON = re.compile(r"@([\u4e00-\u9fa5A-Za-z0-9_]{1,12})")
RE_TOPIC = re.compile(r"#([^#\s]{2,20})#")
RE_BOOK = re.compile(r"《([^》]{2,20})》")
# 挡回：比上卡用的 `RE_DEFENSE` 宽（这里只用来配对，不上卡）
RE_BLOCK = re.compile(
    r"(道德绑架|没义务|没有义务|凭什么要求|轮不到|你行你上|双标|别上升|不要上升"
    r"|无权要求|不能要求|不该被要求|她有权利|她有权|个人自由|管得着|关你什么|少来)")
MIN_SIDE = 1          # 每侧至少 1 句才配对（样本少时也出，但会在卡上标注）


def _sents(text: str) -> list[str]:
    t = re.sub(r"<[^>]+>", " ", text or "")
    t = re.sub(r"[\r\u2028\u2029]", " ", t)
    t = re.sub(r"[ \t\u3000]+", " ", t)
    return [s.strip() for s in re.split(r"[。！？!?\n；;]+", t) if 8 <= len(s.strip()) <= 80]


def objects(sentence: str, hints: tuple[str, ...] = ()) -> list[str]:
    """句子里「被指摘/被提及」的对象。`hints` 是词条本身、议题名等上下文对象。"""
    out: list[str] = []
    for rx in (RE_PERSON, RE_TOPIC, RE_BOOK):
        out.extend(m.group(1).strip() for m in rx.finditer(sentence))
    # `subject_extract` 是给**词条**用的（输入 hashtag 名，输出主体），不是给句子用的：
    # 拿句子喂 `subjects_of` 一律返回 []。所以对象只能来自上下文（下面的 `hints`）与显式标记。
    out = list(out)
    for h in hints:
        if h and h in sentence:
            out.append(h)
    # 归一 + 去碎片：长度 2~12、不是纯数字、不是泛词
    seen: set[str] = set()
    res: list[str] = []
    for o in out:
        o = re.sub(r"\s+", "", str(o))
        if not (2 <= len(o) <= 12) or o.isdigit() or o in SE.NOT_SUBJECT:
            continue
        if o in seen:
            continue
        seen.add(o)
        res.append(o)
    return res


def _side(s: str) -> str:
    """`要求` / `挡回` / ``。"""
    if AR.RE_DEFENSE.search(s) or RE_BLOCK.search(s):
        return "挡回"
    if (AR.RE_DEMAND.search(s) or AR.RE_COND_OBLIGE.search(s)) and AR.demand_ok(s):
        return "要求"
    return ""


def duels(rows: list[dict], hints: tuple[str, ...] = (), min_side: int = MIN_SIDE) -> list[dict]:
    """→ [{obj, demands:[{text,name,uid,n}], blocks:[...], n_dem, n_dfn}]，按争点强度排序。"""
    dem: dict[str, dict[str, dict]] = defaultdict(dict)
    blk: dict[str, dict[str, dict]] = defaultdict(dict)
    first: dict[tuple[str, str], str] = {}
    for r in rows or []:
        who = r.get("name") or ""
        uid = str(r.get("uid") or "")
        text = r.get("text") or ""
        # 整条帖里出现过的对象：句子里只写「她」也算在说这个对象（指代归一）
        row_objs = [h for h in hints if h and h in text]
        # 评论里很少点名（「她该不该」「这不就是」），按**议题级对象**兜底：
        # 我们分析的就是这一个词条，句子里没有第二个对象时归它。
        if not row_objs and hints:
            row_objs = [hints[0]]
        for s in _sents(text):
            sd = _side(s)
            if not sd:
                continue
            objs = objects(s, tuple(row_objs))
            if not objs and row_objs:
                objs = row_objs[:1]
            for o in objs:
                key = re.sub(r"[\s，。！？!?、]", "", s)[:30]
                tgt = dem if sd == "要求" else blk
                d = tgt[o].setdefault(key, {"text": s[:60], "name": who, "uid": uid, "n": 0})
                d["n"] += 1
                first.setdefault((o, sd), who)
    out: list[dict] = []
    for o in set(dem) & set(blk):
        ds = sorted(dem[o].values(), key=lambda d: -d["n"])
        bs = sorted(blk[o].values(), key=lambda d: -d["n"])
        if len(ds) < min_side or len(bs) < min_side:
            continue
        out.append({"obj": o, "demands": ds[:3], "blocks": bs[:3],
                    "n_dem": len(ds), "n_dfn": len(bs),
                    "first_dem": first.get((o, "要求"), ""),
                    "first_blk": first.get((o, "挡回"), "")})
    out.sort(key=lambda d: (-(d["n_dem"] + d["n_dfn"]), d["obj"]))
    return out


def section(ds: list[dict], cap: int = 4) -> str:
    if not ds:
        return ("### 争夺点\n\n> 没有找到「有人要求 × 有人挡回」的同一个对象 —— "
                "这段现在只认**同一对象下两种相反说法**，不是「没人吵」。\n")
    out = ["### 争夺点（谁被要求做什么 × 谁在挡回）", "",
           "> 按对象配对，两边都是原句；只表示「在这件事上争的是它」，不判对错。", "",
           "| 争的是谁 | 有人要求 | 有人挡回 | 谁先说 |", "|---|---|---|---|"]
    for d in ds[:cap]:
        out.append("| %s | %s（%d 种） | %s（%d 种） | %s |" % (
            d["obj"], (d["demands"][0]["text"] or "")[:34], d["n_dem"],
            (d["blocks"][0]["text"] or "")[:34], d["n_dfn"],
            ("要求：" + d["first_dem"]) if d["first_dem"] else "—"))
    return "\n".join(out) + "\n"


def analyze(rows: list[dict], hints: tuple[str, ...] = ()) -> dict:
    ds = duels(rows, hints)
    return {"duels": ds, "n": len(ds), "n_rows": len(rows or [])}


def rows_from_comments(db, word: str, limit: int = 800) -> list[dict]:
    """把**评论**当成争吵发生的场地。

    两次踩空都记在这里：`comments` 的字段是 `mid` + `topic`（**没有** `seed`），
    而 `hot_posts` 里也**没有** `mid` —— 所以 join 不成立，直接按 `comments.topic` 取。
    """
    from src.mongo_store import as_db
    d = as_db(db)
    out: list[dict] = []
    cur = d["comments"].find({"topic": {"$regex": word}},
                             {"text": 1, "name": 1, "uid": 1}).limit(limit)
    for c in cur:
        out.append({"text": c.get("text"), "name": c.get("name"), "uid": c.get("uid")})
    return out
