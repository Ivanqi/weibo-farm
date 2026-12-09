"""一个词条的账号矩阵底稿：抓 4 页 ≈ 60 帖，看谁在首发、谁在跟、谁在复制。

## 这不是检测器，是**取材**

判据线（`det_spam` / `batch` / 战役）回答「有没有人在组织」；
这个脚本回答「这个事件的传播长什么样」，输出的是能直接贴进文章的东西：
时间序、账号档位、同稿分组、大V 与粉丝号的时间差。

## 为什么单独抓而不是读库

库里的 `hot_posts` 每轮只收 4 个词 × 15 帖（`hot_watch --collect 4`），
覆盖面够看趋势，不够做证据 —— 写一条「某明星买热搜」需要该词条下
**尽可能多的**首屏帖，才能说清「粉 4 的号先发、粉 476 万的大V 三小时后跟」。

## 抓哪两条通道

- `hot`（type=1）：该词条下被推得最猛的帖（往往是买的那一批）
- `realtime`（type=2）：此刻新发的帖（能看出「谁先发」）

两条都要，因为「买」的证据恰恰在两者之差里：实时流里低粉号密集首发，
综合流里大V 高热帖压在上面。

用法：
    python -m scripts.hot_probe "两京十五日"
    python -m scripts.hot_probe "两京十五日" --pages 5 --json out.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore                       # noqa: E402
from src.client import WeiboClient                         # noqa: E402
from src.session import Session                            # noqa: E402
from src.cohort import (SHILL_MIN_ACCOUNTS, SHILL_WINDOW_S,  # noqa: E402
                        shill_scan)
from src import vetting as V                               # noqa: E402

CFG_PATH = ROOT / "config.yaml"
OUT = ROOT / "data" / "probe"
TAG_RE = re.compile(r"#([^#\s]{2,30})#")

# 样本只看最近 N 天：搜索会混进几年前的老爆款，跨年比较「谁先发」没有意义
MAX_AGE_DAYS = float(__import__("os").environ.get("PROBE_MAX_AGE_DAYS", "3"))


def _cfg():
    import yaml
    return yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))


def _client(cfg) -> WeiboClient:
    """用采集号（crawl=True）建 client：它不该发帖，只读。

    `ensure_m_weibo()` 不能省：m.weibo.cn 的搜索要求先过 H5 端会话，
    少了这一步接口会返回 `Sina Visitor System` 的 HTML（HTTP 200，不是 JSON），
    看起来像「搜索没结果」，其实是被当成游客拦了。
    """
    store = AccountStore(ROOT / cfg.get("storage", {}).get("accounts_file", "data/accounts.json"))
    cands = [st for st in store.active() if getattr(st, "crawl", False)] + list(store.active())
    for st in cands:
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        sess.ensure_m_weibo()
        c = WeiboClient(sess)
        try:
            if (c.api_config().get("data") or {}).get("login"):
                return c
        except Exception:                              # noqa: BLE001
            continue
    raise SystemExit("没有可用登录态：先跑 bash mongo.sh … 或 src.cli login-qr")


def _int(v) -> int:
    return V._int(v)


def _fans(post: dict) -> int | None:
    u = post.get("user") or {}
    return _int(u.get("followers_count"))


def _when(post: dict) -> float:
    from src.mongo_store import parse_when
    w = parse_when(post.get("created_at") or "")
    return w.timestamp() if w else 0.0


def _body(post: dict) -> str:
    from src.mongo_store import plain_text
    t = plain_text(post.get("text") or "")
    return t.split("//@")[0].strip()


def _bucket(fans: int | None) -> str:
    if fans is None:
        return "未知"
    if fans < 100:
        return "<100"
    if fans < 500:
        return "100-499"
    if fans < 5000:
        return "500-5k"
    if fans < 50000:
        return "5k-50k"
    return "≥50k"


def _shingles(text: str, n: int = 4) -> frozenset:
    t = re.sub(r"\s+", "", text)
    return frozenset(t[i:i + n] for i in range(max(0, len(t) - n + 1)))


def _dup_groups(rows: list[dict], contain: float = 0.5) -> list[list[dict]]:
    """同稿分组：4-gram 包含率 ≥ contain 视为同一段话。"""
    groups: list[list[dict]] = []
    for r in rows:
        sh = r["_sh"]
        if not sh:
            continue
        placed = False
        for g in groups:
            base = g[0]["_sh"]
            inter = len(sh & base)
            if inter and inter / min(len(sh), len(base)) >= contain:
                g.append(r)
                placed = True
                break
        if not placed:
            groups.append([r])
    return [g for g in groups if len(g) >= 2]


def probe(kw: str, pages: int = 4) -> dict:
    cfg = _cfg()
    c = _client(cfg)
    posts: list[dict] = []
    seen = set()
    for sort in ("hot", "realtime"):
        for page in range(1, pages + 1):
            try:
                got = c.search(kw, page=page, sort=sort)
            except Exception as e:                       # noqa: BLE001
                print(f"  {sort} p{page} 失败 {type(e).__name__}: {e}")
                break
            if not got:
                break
            new = 0
            for p in got:
                mid = str(p.get("id") or "")
                if not mid or mid in seen:
                    continue
                seen.add(mid)
                new += 1
                posts.append({
                    "mid": mid, "sort": sort,
                    "uid": str((p.get("user") or {}).get("id") or ""),
                    "name": (p.get("user") or {}).get("screen_name") or "",
                    "followers": _fans(p),
                    "likes": _int(p.get("attitudes_count")),
                    "reposts": _int(p.get("reposts_count")),
                    "comments": _int(p.get("comments_count")),
                    "when": _when(p),
                    "text": _body(p),
                    "tags": TAG_RE.findall(p.get("text") or ""),
                    "is_repost": "//@" in (p.get("text") or ""),
                })
            time.sleep(1.2)
            if new == 0:
                break

    # 样本窗口：微博搜索会混进几年前的爆款贴（实测「大V 比最小号早 19860 小时」= 825 天，
    # 那个数字不是错的，是样本跨了两年——对「这条热搜谁先发」毫无意义）。
    # 统一按发布时间留最近 MAX_AGE_DAYS 天，并把丢掉多少条记下来，卡上要写。
    _cut = time.time() - MAX_AGE_DAYS * 86400
    _n0 = len(posts)
    posts = [r for r in posts if (r.get("when") or 0) >= _cut]
    dropped_old = _n0 - len(posts)

    bots = V.known_bots()
    for r in posts:
        r["_sh"] = _shingles(r["text"])
        r["fan_bucket"] = _bucket(r["followers"])
        r["known_bot"] = r["uid"] in bots
        r["zero_like"] = (r["likes"] or 0) == 0
    posts.sort(key=lambda r: r["when"])

    groups = _dup_groups([r for r in posts if len(r["text"]) >= 10])
    bigv = [r for r in posts if (r["followers"] or 0) >= 10000]
    small = [r for r in posts if (r["followers"] or 0) < 500]
    return {
        "kw": kw, "at": time.time(), "n": len(posts),
        "posts": posts,
        "buckets": Counter(r["fan_bucket"] for r in posts),
        "tags": Counter(t for r in posts for t in r["tags"]),
        "dup_groups": groups,
        "t_bigv": bigv[0]["when"] if bigv else 0,
        "t_small": small[0]["when"] if small else 0,
        "n_bigv": len(bigv), "n_small": len(small),
        "n_bot": sum(1 for r in posts if r["known_bot"]),
        "dropped_old": dropped_old,
        "span_h": round((posts[-1]["when"] - posts[0]["when"]) / 3600, 1) if len(posts) >= 2 else 0.0,
        "n_zero": sum(1 for r in posts if r["zero_like"]),
    }


def report(d: dict) -> str:
    try:
        d["shill"] = shill_scan(d.get("posts") or [])
    except Exception as e:                                        # noqa: BLE001
        d["shill"] = {"hit": False, "why": str(e)}
    L = []
    w = L.append
    n = max(1, d["n"])
    w(f"# 词条探测 · {d['kw']}")
    w("")
    w(f"抓取时间 {time.strftime('%Y-%m-%d %H:%M', time.localtime(d['at']))} · "
      f"去重后 **{d['n']} 帖**（综合页 + 实时页）")
    w("")
    w("## 1. 账号档位")
    w("")
    w("| 粉档 | 帖数 | 占比 |")
    w("|---|---|---|")
    for k in ("<100", "100-499", "500-5k", "5k-50k", "≥50k", "未知"):
        if d["buckets"].get(k):
            w(f"| {k} | {d['buckets'][k]} | {100*d['buckets'][k]/n:.0f}% |")
    w("")
    w(f"- 零赞帖 **{d['n_zero']}** 条（{100*d['n_zero']/n:.0f}%）—— 粉丝号占位时常见")
    w(f"- 已核验的自动化搬运号 **{d['n_bot']}** 条")
    w(f"- 粉丝 <500 的号首发于 第 0 分钟时，大V（≥1万粉）最早出现在 "
      f"{_delta(d['t_small'], d['t_bigv'])}")
    w("")
    w("## 2. 话题标签")
    w("")
    if d["tags"]:
        for tag, c in d["tags"].most_common(6):
            w(f"- `#{tag}#` × {c}")
    else:
        w("（这条搜索下的帖子没有带话题标签）")
    w("")
    w("## 3. 同稿分组（4-gram 包含率 ≥0.5）")
    w("")
    groups = [g for g in d["dup_groups"] if len(g) >= 2][:6]
    if not groups:
        w("没有两组以上同稿 —— 这一波是各写各的（**不是复制粘贴式投放**）。")
    for i, g in enumerate(groups, 1):
        g = sorted(g, key=lambda r: r["when"])
        w(f"**第 {i} 组 · {len(g)} 个号**：")
        w("")
        for r in g[:8]:
            w(f"- {_t(r['when'])} · **{r['name']}** · 粉 {_f(r['followers'])} · "
              f"赞 {r['likes']} · {r['text'][:50]}")
        w("")
    w("## 4. 首发时间序（前 25 条）")
    w("")
    w("| 时间 | 账号 | 粉 | 赞 | 通道 | 正文 |")
    w("|---|---|---|---|---|---|")
    for r in d["posts"][:25]:
        w(f"| {_t(r['when'])} | {r['name']} | {_f(r['followers'])} | {r['likes']} | "
          f"{'实时' if r['sort']=='realtime' else '综合'} | {r['text'][:36] or '（纯转发）'} |")
    w("")
    w("## 5. 打榜/控评信号（买榜看不到，这个看得见）")
    w("")
    sh = d.get("shill") or {}
    if sh.get("hit"):
        w("**命中：%d 个号在同一个 %d 分钟窗里发了同一套标签栈**" % (
            sh["n_accounts"], int(SHILL_WINDOW_S // 60) or 1))
        w("")
        w("- 标签栈：%s" % " → ".join("`#%s#" % t for t in (sh.get("tags") or [])))
        w("- 这些帖的赞：合计 %s" % sh.get("likes"))
        w("- 账号：%s" % "、".join(sh.get("names") or []))
        w("")
        w("这是「上榜之后把话题页铺满正向内容」的形态：号没粉、赞为零、标签一模一样。")
    else:
        if sh.get("why"):
            w("（计算失败：%s）" % sh["why"])
        w("未命中（这个样本里没有 ≥%d 个号在同 %d 分钟内发同一套标签栈）。" % (
            SHILL_MIN_ACCOUNTS, int(SHILL_WINDOW_S // 60) or 1))
    w("")
    w("## 6. 怎么读这份东西")
    w("")
    w("- **谁先发**：看第 4 段前几行。低粉号密集首发、内容各不相同 → 组织化概率低；")
    w("  低粉号首发且同稿 → 才像投放。")
    w("- **大V 什么时候来**：第 1 段最后一行。<500 粉的号比大V 早几小时，是「先铺后推」的形态；")
    w("  大V 先发、小号跟着转，是自然扩散。")
    w("- **零赞占比**：粉丝号占位时赞不起来（没人看），所以零赞比例高不代表假，")
    w("  但「同标签 + 零赞 + 粉<100 + 同一小时」四条同时成立时要看同稿。")
    w("- 这份输出**不是结论**，是素材。要不要写、怎么写，看第一节和第三节的组合。")
    return "\n".join(L)


def _f(v) -> str:
    if v is None:
        return "未知"
    if v >= 10000:
        return f"{v/10000:.1f}万"
    return str(v)


def _t(ts: float) -> str:
    if not ts:
        return "?"
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


def _delta(t0: float, t1: float) -> str:
    if not t0 or not t1:
        return "（样本不足）"
    d = (t1 - t0) / 60
    return f"{d:+.0f} 分钟"


def main() -> int:
    ap = argparse.ArgumentParser(description="词条账号矩阵探测")
    ap.add_argument("keyword")
    ap.add_argument("--pages", type=int, default=4)
    ap.add_argument("--json", help="另存一份 JSON")
    args = ap.parse_args()
    d = probe(args.keyword, pages=args.pages)
    text = report(d)
    print(text)
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{re.sub(r'[^\w一-鿿]+', '_', args.keyword)[:30]}-{time.strftime('%Y%m%d-%H%M')}.md"
    p.write_text(text, encoding="utf-8")
    print(f"\n→ {p}")
    if args.json:
        slim = {k: v for k, v in d.items() if k != "posts"}
        slim["posts"] = [{k: v for k, v in r.items() if k != "_sh"} for r in d["posts"]]
        Path(args.json).write_text(json.dumps(slim, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
