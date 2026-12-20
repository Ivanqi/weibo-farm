"""生成器指纹扫描：同一套文案骨架被多少个不同账号用过。

用法：
  bash mongo.sh gen --days 7                     # 近 7 天全库
  bash mongo.sh gen --topic 彩礼 --days 7
  bash mongo.sh gen --word 某热搜词 --days 7
  bash mongo.sh gen --days 7 --write 3           # 出前 3 个簇的证据卡

这一层补的是水军方法论里的第 2 条「生成器」：
换号、换事件、换年份都拦不住同一套模板 —— 因为模板是工具，不是账号。
"""

from __future__ import annotations
from src.endpoints import E

import argparse
import time

from src import generator as G

CST = 8 * 3600.0


def _parse_when(w: str) -> float:
    if not w:
        return 0.0
    try:
        return time.mktime(time.strptime(w, "%a %b %d %H:%M:%S %z %Y")) - CST
    except Exception:                              # noqa: BLE001
        return 0.0


def _own(text: str) -> str:
    """只取转发者自己写的那段（`//@` 链之前）。

    不剥的话，最大的「模板簇」永远是一条爆帖被转 20 遍 —— 那不是生成器，
    那是同一条原文，`text` 字段把引用链一起存了。见 `src/abstract.py::own_text`。
    """
    try:
        from src.abstract import own_text
        return own_text(text)
    except Exception:                              # noqa: BLE001
        return (text or "").split("//@")[0]


def load(db, days: float, topic: str = "", word: str = "") -> list[dict]:
    cut = time.time() - days * 86400
    out: list[dict] = []
    if not word:
        q = {"topic": topic} if topic else {}
        for r in db["posts"].find(q):
            t = _parse_when(r.get("when") or "")
            if t and t < cut:
                continue
            out.append({"uid": str(r.get("uid") or ""), "name": r.get("name") or "",
                        "text": _own(r.get("text") or ""), "mid": r.get("mid") or "",
                        "t_pub": t, "topic": r.get("topic") or "", "likes": r.get("likes") or 0})
    # 只在**指定词条**时才读热搜库：`--topic X` 若也去扫 hot_posts，会把 11 万行全读进来
    # （第一版就是这样，10 分钟没跑完）。议题与词条是两套标签，不要混着加载。
    if word:
        q2 = {"ts": {"$gte": cut}}
        for r in db["hot_posts"].find(q2):
            ws = r.get("word") if isinstance(r.get("word"), list) else [r.get("word")]
            if word not in (ws or []):
                continue
            out.append({"uid": str(r.get("uid") or ""), "name": r.get("name") or "",
                        "text": _own(r.get("text") or ""), "mid": r.get("mid") or "",
                        "t_pub": _parse_when(r.get("when") or "") or float(r.get("ts") or 0),
                        "topic": (ws or [""])[0], "likes": r.get("likes") or 0})
    return out


def render(cl: list[dict], days: float) -> str:
    from src.evidence.demog import load_cache
    cache = load_cache()
    L: list[str] = []
    w = L.append
    c = cl[0] if cl else None
    w("# 生成器指纹 · 同一套模板被多少个号用过")
    w("")
    w("近 %.0f 天 · 命中 %d 个模板簇（≥%d 个不同账号用同一骨架）" % (days, len(cl), G.MIN_UIDS))
    w("")
    if c:
        w("## 0. 结论")
        w("")
        w("最大的一簇：**%s**，" % G.line_of(c))
        w("模板骨架：`%s`" % c["sk"])
        w("")
        w("同一段骨架被 %d 个不同账号发过 —— 换了账号、换了数字与地名，骨架没变。"
          % c["n_uids"])
        w("")
    w("## 1. 证据（原文，按发布时间）")
    w("")
    for p in sorted(c["posts"], key=lambda x: x.get("t_pub") or 0)[:8]:
        uid = p.get("uid") or ""
        pr = cache.get(uid) or {}
        dt = cache.get("d:" + uid) or {}
        fans = pr.get("fans")
        reg = dt.get("created_at") or "?"
        t = time.strftime("%m-%d %H:%M", time.gmtime((p.get("t_pub") or 0) + CST)) if p.get("t_pub") else "?"
        w("- **%s**（uid %s · 粉 %s · 注册 %s）发布 **%s** · 赞 %s" % (
            p.get("name") or "?", uid, fans if fans is not None else "?", reg[:10], t, p.get("likes")))
        w("  - %s" % (p.get("text") or "")[:120])
        if p.get("mid"):
            w(('  - ' + E.base.m + '/detail/%s') % p["mid"])
    w("")
    if c and c["punct"]:
        w("## 2. 生成器留下的其他痕迹")
        w("")
        w("- 标点序列 top3：%s" % " / ".join("`%s`×%d" % (s or "(空)", n) for s, n in c["punct"]))
        if c["emoji"]:
            w("- emoji 序列 top3：%s" % " / ".join("`%s`×%d" % (s, n) for s, n in c["emoji"]))
        w("")
    w("## 3. 怎么复核")
    w("")
    w("```bash")
    w("bash mongo.sh gen --days %.0f --topic <议题>   # 同一簇在别处也出现" % days)
    w("bash mongo.sh report <mid>                    # 单帖完整档案")
    w("```")
    w("")
    w("## 4. 局限")
    w("")
    w("- 骨架抹掉了数字/地名/机构名，所以「同一条新闻被多家媒体改写」也会聚在一起；"
      "判投放要看这批号是不是同批注册、是不是同分钟齐发。")
    w("- 阈值 0.55 是在 7 天真实语料上定的，没有人工标签，只用于排序。")
    return "\n".join(L)


def main() -> int:
    from src.mongo_store import MongoStore, as_db, default_db, default_uri

    ap = argparse.ArgumentParser(description="生成器指纹：同一套模板被多少个号用过")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--topic", default="")
    ap.add_argument("--word", default="")
    ap.add_argument("-n", "--top", type=int, default=15)
    ap.add_argument("--min-uids", type=int, default=G.MIN_UIDS)
    ap.add_argument("--write", type=int, default=0, help="把前 N 个簇写成证据卡")
    ap.add_argument("--show", type=int, default=0, help="打印某个簇的原文")
    args = ap.parse_args()

    db = as_db(MongoStore(default_uri(), default_db()))
    posts = load(db, args.days, args.topic, args.word)
    if not posts:
        print("没有数据")
        return 0
    cl = G.cluster(posts, min_uids=args.min_uids)
    print("近 %.0f 天 · %d 条帖 · %d 个模板簇（≥%d 号同骨架）\n"
          % (args.days, len(posts), len(cl), args.min_uids))
    if not cl:
        print("没有命中：这段时间没有 ≥%d 个号用同一套骨架" % args.min_uids)
        return 0
    print("%-58s %5s %5s %8s" % ("骨架", "号", "帖", "跨度"))
    print("-" * 82)
    for c in cl[:args.top]:
        span = (c["t_max"] - c["t_min"]) / 60.0 if c["t_min"] else 0.0
        print("%-58s %5d %5d %7.0f分" % (c["sk"][:56], c["n_uids"], c["n_posts"], span))
    if args.show:
        c = cl[args.show - 1]
        print("\n=== 第 %d 簇原文 ===" % args.show)
        for p in sorted(c["posts"], key=lambda x: x.get("t_pub") or 0)[:8]:
            t = time.strftime("%m-%d %H:%M", time.gmtime((p.get("t_pub") or 0) + CST)) if p.get("t_pub") else "?"
            print("  [%s] %s（%s）赞%s" % (t, (p.get("name") or "?")[:12], p.get("uid"), p.get("likes")))
            print("      %s" % (p.get("text") or "")[:110])
    if args.write:
        from src.evidence import Card
        n = 0
        for c in cl[:args.write]:
            body = render([c], args.days)
            card = PL.raw("gen", "模板簇 · %s" % c["sk"][:24], body,
                          "同一骨架 · %d 号" % c["n_uids"],
                          "%d 号 · %d 帖" % (c["n_uids"], c["n_posts"]))
            mids = [str(p.get("mid")) for p in c["posts"] if p.get("mid")][:6]
            print("→ %s" % card.write(db, mids))
            n += 1
        print("完成 %d 张" % n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
