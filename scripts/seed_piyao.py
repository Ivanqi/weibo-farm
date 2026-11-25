"""从辟谣库里反向挖种子账号。

探测结论（`scripts/probe_piyao.py`，2026-11-06）：

    @微博辟谣（uid 1866405545）的博文 88% 是转发，而转发的全是辟谣官方号矩阵
    ——@北京网络举报、@喀什辟谣、@全国教育辟谣、@湖北网络辟谣、@央视一套……
    也就是说：**从辟谣帖里拿不到造谣者的 uid**。

所以换一条路：辟谣帖给出的是「被辟的说法」，拿这个说法去搜原帖，找在辟谣之前
就在传它的人。那些人就是种子。

    辟谣帖：网传"禁止教师用AI备课"？政策鼓励用，但划了边界
      ↓ 抽出说法
    搜索「禁止教师用AI备课」
      ↓ 筛掉官方号、筛掉辟谣之后的讨论
    发过这条说法的个人账号 → 进种子池

这个方法慢（一条说法一次搜索），但拿到的是**真正在传的人**，而不是「发过可疑
断言的人」。前者有前科属性，后者只是一个瞬间。

评分：某账号在 N 个辟谣事件里都是早期传播者 → 0.15×N，上限 0.45。
一个事件可能是冤枉，三个事件就不是了。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import livefact
from src import sources as S
from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.rumor import parse_count
from src.session import Session

# 辟谣源：官方主号 + 几个高频转发的矩阵号
SEED_UIDS = {
    "1866405545": "微博辟谣",
    "7753228982": "北京网络举报",
    "6525943125": "全国网络辟谣",
    "7754806583": "湖北网络辟谣",
    "8211679460": "全国教育辟谣",
}

# 抽「被辟的说法」
RE_TOPIC = re.compile(r"#([^#\s]{2,30})#")
RE_QUOTED = re.compile(r"[“\"「《]([^”\"」》]{6,60})[”\"」》]")
# 这些话题是辟谣方的标签，不是被辟的说法
TAG_STOP = re.compile(
    r"(辟谣|谣言|网络举报|联合辟谣|社区公约|治理公告|清朗|网络安全|不实信息|"
    r"提醒|警惕|小课堂|合集|榜单|声明|通报)")
# 不像「可搜的断言」——这些抽出来搜也是白搜
CLAIM_STOP = re.compile(
    r"(漫画|合集|课堂|榜单|公告|声明|公约|提醒|倡议|科普|直播|预告|视频|"
    r"^\d+月$|^第.+期$)")

OFFICIAL = {1, 2, 3}      # 政府/企业/媒体，不当种子
SEED_BONUS = 0.15         # 每个辟谣事件的加成
SEED_CAP = 0.45

# 辟谣者也会**完整引用**谣言原文 —— 这是辟谣写作的标准做法，所以「正文含该说法」
# 完全不能证明是在传播它。实测第一轮踩得很惨：
#   @狮子头萌萌「怎么在这样的新闻里面都有谣郎的身影啊：网传"受害者被当场打死"」
#   @天元小师妹「受害者被当场打死？警方通报：因行车纠纷发生冲突」
#   @李干观世界「#美中期选举多条传言被证伪#」
# 三条都是辟谣方。必须用语气反向过滤。
RE_DEBUNK_CTX = re.compile(
    r"(警方通报|官方通报|情况通报|辟谣|不实|系谣言|谣言|证实|澄清|回应|记者|"
    r"据.{0,6}报道|编辑|来源|责编|实习生|转发微博|谣言治理|谣郎|"
    r"提醒|谨防|别信|勿信|不信谣|求证)")


def claims_from(client, uids: dict[str, str], pages: int, log=print) -> list[dict]:
    """从辟谣号的时间线里抽「被辟的说法」，带上辟谣帖自己的时间戳。"""
    out: list[dict] = []
    seen: set[str] = set()
    for uid, name in uids.items():
        got = 0
        for page in range(1, pages + 1):
            try:
                mbs = client.user_timeline(uid, page)
            except Exception as e:  # noqa: BLE001
                log(f"  @{name} page{page} 失败 {type(e).__name__}")
                break
            if not mbs:
                break
            for mb in mbs:
                raw = mb.get("text") or ""
                clean = re.sub(r"<[^>]+>", "", raw)
                when = mb.get("created_at") or ""
                ts = _ts(when)
                # 优先看转发的原文（主号正文常常只有一句摘要）
                rt = mb.get("retweeted_status") or {}
                body = re.sub(r"<[^>]+>", "", rt.get("text") or "") or clean
                for cand in _candidates(body):
                    k = cand.replace(" ", "")
                    if k in seen:
                        continue
                    seen.add(k)
                    out.append({"claim": cand, "src": name, "mid": str(mb.get("id")),
                                "ts": ts, "when": when[:19]})
                    got += 1
            time.sleep(1.5)
        log(f"  @{name}: 抽出 {got} 条说法")
    return out


def _candidates(text: str) -> list[str]:
    """从一段辟谣正文里抽可搜的说法。"""
    out: list[str] = []
    for m in RE_QUOTED.finditer(text):
        c = m.group(1).strip()
        if _usable(c):
            out.append(c)
    for m in RE_TOPIC.finditer(text):
        c = m.group(1).strip()
        if _usable(c) and not TAG_STOP.search(c):
            out.append(c)
    # 去掉互相包含的（长的信息量大，优先）
    out.sort(key=len, reverse=True)
    keep: list[str] = []
    for c in out:
        if not any(c in k for k in keep):
            keep.append(c)
    return keep[:3]


def _usable(c: str) -> bool:
    if not (6 <= len(c) <= 40):
        return False
    if TAG_STOP.search(c) or CLAIM_STOP.search(c):
        return False
    # 至少有一个「具体指称」，否则搜出来全是泛泛讨论
    return bool(re.search(r"[\u4e00-\u9fa5]{3,}|\d", c))


def _ts(s: str) -> float:
    if not s:
        return 0.0
    from datetime import datetime
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).timestamp()
        except (ValueError, TypeError):
            continue
    return 0.0


def hunters_of(client, claim: str, before_ts: float, exclude: set[str],
               log=print) -> list[dict]:
    """搜这条说法，返回在辟谣之前就在传它的个人账号。"""
    try:
        mbs = client.search(claim, 1)
    except Exception as e:  # noqa: BLE001
        log(f"    搜索失败 {type(e).__name__}")
        return []
    out: list[dict] = []
    key = claim.replace(" ", "")[:20]
    for mb in mbs:
        u = mb.get("user") or {}
        uid = str(u.get("id") or "")
        if not uid or uid in exclude:
            continue
        vt = int(u.get("verified_type") if u.get("verified_type") is not None else -1)
        if vt in OFFICIAL:
            continue                       # 官方/媒体/企业，不当种子
        clean = re.sub(r"<[^>]+>", "", mb.get("text") or "")
        if key not in clean.replace(" ", ""):
            continue                       # 正文里没提这条说法，是别的话题
        # 语气反向过滤：辟谣者也会完整引用谣言原文
        if livefact._is_negation(clean)[0]:
            continue                       # 有否定词，是在辟谣不是传播
        if RE_DEBUNK_CTX.search(clean):
            continue                       # 警方通报/记者/辟谣语境，是报道不是传谣
        ts = _ts(mb.get("created_at") or "")
        if before_ts and ts and ts > before_ts:
            continue                       # 辟谣之后才发的，是讨论不是传播
        out.append({
            "uid": uid, "name": u.get("screen_name") or "", "verified_type": vt,
            # followers_count 可能是 "27万" 这种字符串，必须走 parse_count
            "followers": parse_count(u.get("followers_count")),
            "text": clean[:120], "ts": ts,
            "when": time.strftime("%m-%d %H:%M", time.localtime(ts)) if ts else "",
            "claim": claim,
            "spread": int(mb.get("reposts_count") or 0) + int(mb.get("comments_count") or 0)
                      + int(mb.get("attitudes_count") or 0),
        })
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="从辟谣库反向挖种子账号")
    ap.add_argument("--pages", type=int, default=2, help="每个辟谣号拉几页")
    ap.add_argument("--max-claims", type=int, default=10, help="最多搜几条说法")
    ap.add_argument("--min-events", type=int, default=1,
                    help="至少在几个辟谣事件里出现过才入池")
    args = ap.parse_args(argv)

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    print("=" * 70)
    print("1. 从辟谣号抽「被辟的说法」")
    print("=" * 70)
    claims = claims_from(client, SEED_UIDS, args.pages)
    print(f"\n共 {len(claims)} 条说法，取前 {args.max_claims} 条去搜\n")

    print("=" * 70)
    print("2. 逐条搜原帖，找辟谣之前的传播者")
    print("=" * 70)
    exclude = set(SEED_UIDS) | {st.uid}
    hits: dict[str, dict] = {}
    for i, c in enumerate(claims[: args.max_claims], 1):
        print(f"\n[{i}] 「{c['claim']}」 ← @{c['src']} {c['when']}")
        rows = hunters_of(client, c["claim"], c["ts"], exclude)
        if not rows:
            print("     没有找到辟谣之前的个人传播者")
            time.sleep(1.5)
            continue
        rows.sort(key=lambda r: -r["spread"])
        print(f"     找到 {len(rows)} 个，Top3：")
        for r in rows[:3]:
            print(f"       {r['spread']:>6} 互动 @{r['name'][:12]:<12} "
                  f"粉丝{r['followers']:>7}  {r['when']}  {r['text'][:36]}")
        for r in rows:
            h = hits.setdefault(r["uid"], {**r, "claims": []})
            if c["claim"] not in h["claims"]:
                h["claims"].append(c["claim"])
            h["spread"] = max(h["spread"], r["spread"])
        time.sleep(1.5)

    print()
    print("=" * 70)
    print("3. 入池")
    print("=" * 70)
    pool = S.SourcePool(cfg.path("data/sources.json"))
    added = 0
    for uid, h in sorted(hits.items(), key=lambda kv: -len(kv[1]["claims"])):
        n = len(h["claims"])
        if n < args.min_events:
            continue
        s = S.Source(
            uid=uid, name=h["name"], verified_type=h["verified_type"],
            followers=h["followers"], posts=n, last_seen=h["when"],
        )
        s.score = round(min(1.0, SEED_BONUS * n), 2)
        s.reasons.append(f"在 {n} 个辟谣事件里是辟谣前的传播者")
        s.seen_in = [f"辟谣:{c[:18]}" for c in h["claims"][:4]]
        if h["spread"] > 1000 and h["followers"] < 1000:
            s.score = round(min(1.0, s.score + 0.15), 2)
            s.reasons.append(f"粉丝 {h['followers']} 但互动 {h['spread']}（异常爆发）")
        if s.score >= S.POOL_SCORE:
            pool.upsert(s)
            added += 1
            print(f"  + {s.score:.2f} @{s.name[:14]:<14} {n} 事件  "
                  f"{'、'.join(h['claims'][:2])[:40]}")
        else:
            print(f"  · {s.score:.2f} @{h['name'][:14]:<14} {n} 事件（未达 {S.POOL_SCORE}）")

    if added:
        pool.save()
    print(f"\n新增 {added} 个，池子现有 {len(pool.items)} 个")

    out = cfg.path("data/seed_hits.json")
    out.write_text(json.dumps(
        [{"uid": u, **{k: v for k, v in h.items()}} for u, h in hits.items()],
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
