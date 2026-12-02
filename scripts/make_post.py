"""从「抽象博文」里选一条，生成点评，画出卡片图（不发布）。

流水线三段分开，是因为三段的失败原因完全不同，混在一起就没法单独重跑：
1. 选帖（本地库 + 打分，零请求）
2. 写点评（DeepSeek，会失败/超时/不合格）
3. 画图（Pillow，纯本地）

用法：
    bash article.sh make                 # 选一条 + 写点评 + 出图
    bash article.sh make --topic 彩礼 --dry   # 只看选谁，不调模型
    bash article.sh make --mid 5368064142475801

产物：
    article/publish/<日期>/<mid>.png    卡片图
    article/publish/<日期>/<mid>.json   文案 + 元信息
    monitor.talk_queue                  去重与状态（ready / posted / skipped）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import envfile                                        # noqa: E402
from src import generator as GEN                                # noqa: E402
from src import material as M                                   # noqa: E402
from src import material as MT                                  # noqa: E402  （candidates 用 MT.ad_like）
from src import risktags                                         # noqa: E402
from src import talk as T                                       # noqa: E402
from src import topictags as TT                                 # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

COLL = "talk_queue"
MIN_LIKES = 0          # 0 赞的帖子也可能是好素材（发布早期），不按赞卡
MAX_TEXT = 600         # 超过 600 字的帖子做成图太长，读者不会看
HOT_DOMAINS = ("金融", "商业")   # 热搜里抽象话语最密的两域（实测 7.0% / 3.0%）
HOT_MIN_CHARS = 30     # 热搜帖普遍短，60 字以上的整活很少，30 字起
HOT_MIN_OWN = 15       # 剥掉 #话题# 之后至少还得有这么多自己的话
RE_TAG = re.compile(r"#[^#\s]{1,24}#")


def _db():
    return MongoStore(default_uri(), default_db()).db


def used_mids(db) -> set[str]:
    return {str(d.get("mid")) for d in db[COLL].find({}, {"mid": 1})}


def _dup_text(db, text: str, thr: float = 0.60) -> bool:
    """和已用过的原文比 4-gram Jaccard，防止同一段话换个号再发一遍。"""
    from src.claims import norm as _norm
    sh = GEN.grams(_norm(text))
    if not sh:
        return False
    for d in db[COLL].find({}, {"text_orig": 1}):
        other = GEN.grams(_norm(d.get("text_orig") or ""))
        if other and GEN.jac(sh, other) >= thr:
            return True
    return False


def risky(text: str) -> str:
    """命中高危词就返回命中的那个词（空串表示安全）。词表在 `src/risktags.py`。"""
    return risktags.risky(text)


def candidates(db, days: float, topic: str = "") -> list[dict]:
    q: dict = {"abstract_hit": True, "when_ts": {"$gte": time.time() - days * 86400}}
    if topic:
        q["topic"] = topic
    used = used_mids(db)
    out = []
    for p in db["posts"].find(q):
        mid = str(p.get("mid") or "")
        txt = (p.get("text") or "").strip()
        if not mid or mid in used or not txt:
            continue
        if len(txt) < 20 or len(txt) > MAX_TEXT:
            continue
        if int(p.get("likes") or 0) < MIN_LIKES:
            continue
        if risky(txt):
            continue
        if MT.ad_like(txt)[0] >= 2:      # 广告/带货：不进二创池（不是分低，是不该出现）
            continue
        if _dup_text(db, txt):
            continue
        out.append(p)
    return out


def _when_ts(s: str) -> float:
    """微博的 when 形如 `Tue Nov 24 14:42:53 +0800 2026`，转成时间戳（失败返回 0）。"""
    if not s:
        return 0.0
    try:
        return time.mktime(time.strptime(s, "%a %b %d %H:%M:%S %z %Y"))
    except (ValueError, TypeError):
        return 0.0


def _bigrams(s: str) -> set[str]:
    s = re.sub(r"[\s#·]+", "", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)}


def same_event(a: str, b: str, thr: float = 0.5) -> bool:
    """两个热搜词是不是同一件事（按字符二元组重叠判）。

    实测的必要性：`天霸 体坛` / `体坛天霸离谱操作` / `白小纯 体坛` 是同一波事件被
    拆成的多个词条，按「词相等」去重挡不住，连发三天就是同一个瓜炒三遍。
    """
    A, B = _bigrams(a), _bigrams(b)
    if not A or not B:
        return (a or "").strip() == (b or "").strip()
    return len(A & B) / min(len(A), len(B)) >= thr


def recent_words(db, n: int = 3) -> set[str]:
    """最近几条已用过的热搜词。

    热搜素材池的风险是「同一件事换个词条继续推」：体坛天霸那一波有 6 个词条
    （`天霸 体坛`/`体坛天霸离谱操作`/`白小纯 体坛`…），按词去重根本挡不住。
    所以按「已发过的词」黑名单挡，宁可少几条候选，不要连着三天写同一个瓜。
    """
    out: set[str] = set()
    for d in db[COLL].find({"status": {"$in": ["ready", "posted"]}},
                           {"topic": 1}).sort("created_at", -1).limit(n):
        t = str(d.get("topic") or "").strip()
        if t:
            out.add(t)
    return out


def hot_candidates(db, days: float, domains: tuple[str, ...] = HOT_DOMAINS) -> list[dict]:
    """热搜素材池：`hot_posts` 里按域判过抽象的帖。

    为什么要接这一路：狗哨那 16 个议题一周才出几十条可用素材，而热搜里
    金融 7.0% / 商业 3.0% 的抽象率是议题池的 2~7 倍（A 股吐槽、直播带货互撕）。
    代价是热搜帖普遍很短（p50 只有几十字）、赞少，所以门槛放宽到 30 字。

    返回的记录会补上 `when_ts` 与 `topic`（热搜词），下游 `rank()` / `build()`
    不用区分来源。
    """
    used = used_mids(db)
    skip_words = recent_words(db)
    cut = time.time() - days * 86400
    q = {"abstract_hot": True, "abstract_domain": {"$in": list(domains)},
         "ts": {"$gte": cut}}
    out = []
    seen_mid: set[str] = set()
    for p in db["hot_posts"].find(q):
        mid = str(p.get("mid") or "")
        txt = (p.get("text") or "").strip()
        if not mid or mid in used or mid in seen_mid or not txt:
            continue
        if len(txt) < HOT_MIN_CHARS or len(txt) > MAX_TEXT:
            continue
        # 只挂五六个话题、自己一个字没写的，做出来是「标签墙」而不是「观点」
        if len(RE_TAG.sub("", txt).strip()) < HOT_MIN_OWN:
            continue
        if risky(txt) or _dup_text(db, txt):
            continue
        p = dict(p)
        p["when_ts"] = _when_ts(p.get("when") or "") or float(p.get("ts") or 0)
        p["topic"] = str(p.get("word") or p.get("abstract_domain") or "")
        if p["topic"] in skip_words or any(same_event(p["topic"], w) for w in skip_words):
            continue
        seen_mid.add(mid)
        p["source"] = "hot"
        out.append(p)
    return out


def rank(posts: list[dict], days: float = 7) -> list[dict]:
    """按「能吐槽 + 素材完整 + 够新」排序。

    三个硬过滤都是踩过才加的：
    - `text_truncated`：图里会出现「…全文」，读者一眼看出是半截截图；
    - 正文 < 40 字：接不住话，写出来只能复述；
    - `tags` 含「推广/汇总」：那类帖满是数字与产品名，roast 分会虚高，
      实际写出来是给广告做注解（第一条试跑就选到一条卫生巾推广贴）。
    新鲜度权重 0.20：三周前的热帖再翻出来写，观众早忘光了。
    """
    now = time.time()
    keep = []
    for p in posts:
        if p.get("text_truncated"):
            continue
        floor = HOT_MIN_CHARS if p.get("source") == "hot" else 40
        if len((p.get("text") or "").strip()) < floor:
            continue
        keep.append(p)
    out = []
    for r in M.rank(keep, {}, top=0):
        tags = " ".join(str(t) for t in (r.get("tags") or []))
        if "推广" in tags or "汇总" in tags:
            continue
        age = max(0.0, now - float(r["post"].get("when_ts") or now)) / 86400.0
        fresh = max(0.0, 1.0 - age / max(days, 0.5))
        r = dict(r)
        r["rank"] = round(0.50 * r["roast"] + 0.30 * r["material"] + 0.20 * fresh, 3)
        r["fresh"] = round(fresh, 2)
        out.append(r)
    out.sort(key=lambda r: (-r["rank"], -int(r["post"].get("likes") or 0)))
    return out


def build(db, post: dict, key: str = "", dry: bool = False,
          status: str = "ready") -> dict:
    mid = str(post.get("mid"))
    text = (post.get("text") or "").strip()
    name = (post.get("name") or "微博用户").strip()
    ts = float(post.get("when_ts") or time.time())
    day = time.strftime("%Y%m%d", time.localtime(ts))
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))

    meta = f"议题：{post.get('topic') or '未知'}｜作者：{name}｜赞 {int(post.get('likes') or 0)}"
    if dry:
        return {"mid": mid, "text_orig": text, "name": name, "when": when, "dry": True}

    if not key:
        key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    out, err = T.generate(text, key, meta=meta)
    if err:
        return {"mid": mid, "error": err}

    from src import cardimg as CI
    outdir = ROOT / "article" / "publish" / day
    outdir.mkdir(parents=True, exist_ok=True)
    png = CI.render(text, name=name, when=when,
                    footer="图源微博 · 原文截图 · 侵删",
                    out=outdir / f"{mid}.png")
    final, tags = TT.attach(out["text"], post.get("topic") or "")
    rec = {"mid": mid, "topic": post.get("topic") or "", "name": name,
           "when": when, "text_orig": text, "talk": out["text"],
           "text_final": final, "tags": tags,
           "style": out["style"], "stance": out["stance"],
           "risk": out["risk"], "risk_why": out["risk_why"],
           "card": str(png.relative_to(ROOT)), "status": status,
           "created_at": time.time(), "day": day}
    db[COLL].update_one({"mid": mid}, {"$set": rec}, upsert=True)
    (outdir / f"{mid}.json").write_text(
        json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return rec


def diversify(rows: list[dict], per_event: int = 2) -> list[dict]:
    """同一件事最多保留 `per_event` 条（按词条二元组重叠判同一件事）。

    没有这一步，前 10 名会全是同一件事的不同人（实测：体坛天霸那一波占 7 条）——
    连续几天发同一个事件，观众会以为账号只会盯一个话题。
    """
    picked: list[str] = []
    picked_txt: list[str] = []
    out = []
    from src import claims as CL
    for r in rows:
        w = str(r["post"].get("topic") or "")
        txt = str(r["post"].get("text") or "")
        if w and sum(1 for pw in picked if same_event(w, pw)) >= per_event:
            continue
        # 词条不同但正文几乎一样，也算同一件事（实测「天霸 体坛」「天霸体坛直播间被指配货」
        # 被 two-gram 判成两件事，于是一天三条全是同一波舆情）。
        if txt:
            sh = CL.shingles(CL.norm(w + txt))     # 词条也一起算：标签刷屏贴靠正文判不出来
            if any(len(sh & o) / max(1, len(sh | o)) >= 0.35 for o in picked_txt):
                continue
            picked_txt.append(sh)
        picked.append(w)
        out.append(r)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="抽象博文 → 点评 + 卡片图")
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--topic", default="")
    ap.add_argument("--mid", default="", help="指定帖子，跳过选帖")
    ap.add_argument("--hot", default="", help="热搜素材域（逗号分隔；传空串 = 只要议题池）")
    ap.add_argument("-n", type=int, default=5, help="候选条数（dry 时全列）")
    ap.add_argument("--dry", action="store_true", help="只选帖不调模型")
    ap.add_argument("--draft", action="store_true",
                    help="存成草稿（status=draft），人工过目后 bash article.sh ok <mid>")
    args = ap.parse_args(argv)

    db = _db()
    if args.mid:
        post = db["posts"].find_one({"mid": str(args.mid)})
        # if not post:
        #     post = db["hot_posts"].find_one({"mid": str(args.mid)})
        #     if post:
        #         post = dict(post)
        #         post["when_ts"] = _when_ts(post.get("when") or "") or float(post.get("ts") or 0)
        #         post["topic"] = str(post.get("word") or "")
        if not post:
            print(f"库里没有 mid={args.mid}")
            return 1
        rows = [{"post": post}]
    else:
        posts = candidates(db, args.days, args.topic)
        domains = tuple(d.strip() for d in (args.hot or "").split(",") if d.strip())
        if domains:
            posts += hot_candidates(db, args.days, domains)
        if not posts:
            print("没有可用素材（都发过了 / 都不够长 / 都不够抽象）")
            return 1
        # 草稿模式一次要三条，必须三件不同的事：一个事件只留一条
        rows = diversify(rank(posts), per_event=1 if args.draft else 2)

    if args.dry:
        print(f"候选 {len(rows)} 条（前 {args.n}）：")
        for r in rows[: args.n]:
            p = r["post"]
            print(f"  {str(p.get('mid'))[-10:]}  {p.get('topic','')[:6]:<6} "
                  f"roast {r['roast']:.2f} mat {r['material']:.2f} "
                  f"赞{int(p.get('likes') or 0):<5} {str(p.get('text'))[:46]}")
        return 0

    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    made = 0
    for r in rows[: max(1, args.n)]:
        rec = build(db, r["post"], key=key,
                    status="draft" if args.draft else "ready")
        if rec.get("error"):
            print(f"× {rec['mid']} 生成失败：{rec['error']}")
            continue
        print(f"√ {rec['mid']}  [{rec.get('style')}·风险{rec.get('risk')}]")
        print(f"   原文：{rec['text_orig'][:60]}")
        print(f"   点评：{rec['talk']}")
        print(f"   图：{rec['card']}")
        made += 1
        if not args.draft:
            break                      # 正式模式：一条就够（定时任务一次只发一条）
    if made:
        print(f"共 {made} 条" + ("（草稿，bash article.sh ok <mid> 通过）" if args.draft else ""))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
