"""抓一批议题的微博，喂给 src/whistle.py 做狗哨检测。

三种采集模式 —— 这个脚本存在的唯一理由就是把它们的差别摆出来：

  keyword   按自由词搜。**关键词自身的出现率必然被放大**：实测「女司机」
            搜出来的语料里「女司机」占预设名词的 65%，剔掉议题词后只剩
            21%，结论从「疑似狗哨」掉到「单一信号」。它的真正价值是给
            另外两种模式提供种子，不是自己出结论。

  hashtag   走进微博话题页（containerid=231522type=1）。拿到的是「主动挂
            这个标签发言的人」。标签不是正文词，说话人不必在句子里重复它
            —— 这一条正好堵住 keyword 模式的偏差。

  thread    从种子帖抓转发链 + 评论。**这是唯一能保证「围绕同一个源头说话」
            的采集方式** —— 狗哨就是「向某群喊话」，同一源头下的回复天然
            共享那套框架，不需要靠统计去猜。

用法：
    "$PY" -u scripts/fetch_topic.py --topic 女司机 --pages 8
    "$PY" -u scripts/fetch_topic.py --topic 女司机 --mode hashtag --pages 8
    "$PY" -u scripts/fetch_topic.py --topic 女司机 --mode thread --seeds 4 --pages 6
    "$PY" -u scripts/fetch_topic.py --batch --mode hashtag
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

import argparse
import json
import re
import time
from urllib.parse import quote

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "whistle"
SLEEP = 2.5            # 每页之间歇，单号不宜快
REFERER = (E.base.m + '/')

# 狗哨候选议题 + 一个中性对照。
# 对照的作用是给出「无狗哨」的基线值 —— 没有基线，任何绝对值都读不出来。
DEFAULT_TOPICS = [
    "女司机",        # 性别刻板：技术差是「天生的」
    "彩礼",          # 性别对立：婚姻被量化成交易
    "全职妈妈",      # 劳动不被计价
    "留学生",        # 「镀金」「不爱国」
    "考公",          # 「躺平」「没出息」
    "今天吃什么",     # 中性对照：纯生活，不该有共同靶子
]

RE_HAN = re.compile(r"[\u4e00-\u9fa5]")


def make_client() -> WeiboClient:
    cfg = load(ROOT / "config.yaml")
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    act = store.active()
    if not act:
        raise SystemExit("没有可用账号，先跑 scripts/login.py")
    st = act[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return WeiboClient(sess)


def _sess(client: WeiboClient):
    """拿底层的 Session —— 话题页和转发链接口没有包在 WeiboClient 里。"""
    for name in ("s", "sess", "session", "_sess"):
        s = getattr(client, name, None)
        if s is not None and hasattr(s, "get_json"):
            return s
    raise RuntimeError("WeiboClient 上没有可用的 Session")


def _post(r: dict, src: str) -> dict:
    """把微博原始 JSON 压成 whistle 要用的形状。三种模式共用，字段必须一致。"""
    u = r.get("user") or {}
    return {
        "mid": str(r.get("mid") or r.get("id") or ""),
        "text": r.get("text") or "",
        "uid": str(u.get("id") or ""),
        "name": u.get("screen_name") or "",
        "when": r.get("created_at") or "",
        "reposts": r.get("reposts_count") or 0,
        "comments": r.get("comments_count") or 0,
        "likes": r.get("attitudes_count") or 0,
        # 账号属性：判断「这议题是被什么人参与」的唯一依据。
        # verified_type 微博的口径：0 普通 / 1 个人认证 / 2 企业 / 3 媒体 / 7 政府 / 220 达人。
        # 不取的话，库里只剩一个 uid，看不出是吃瓜群众在传还是官媒在推。
        "verified_type": int(u.get("verified_type") or 0),
        "followers": int(u.get("followers_count") or 0),
        "src": src,
    }


def search_topic(client: WeiboClient, kw: str, pages: int) -> list[dict]:
    """按关键词搜微博。按 mid 去重 —— 同一帖在不同页会重复出现。"""
    seen: dict[str, dict] = {}
    for pg in range(1, pages + 1):
        try:
            rows = client.search(kw, page=pg)
        except Exception as e:
            print(f"    第 {pg} 页失败 {type(e).__name__}: {e}")
            break
        if not rows:
            break
        new = 0
        for r in rows:
            row = _post(r, "keyword")
            if not row["mid"] or row["mid"] in seen:
                continue
            # 搜出来的帖里混着纯图/纯视频，正文是空的。留给 whistle 也判不了，
            # 但保留计数能让「可判/总帖」这个比值有意义。
            seen[row["mid"]] = row
            new += 1
        print(f"    第 {pg} 页 {len(rows)} 条（新增 {new}）· 累计 {len(seen)}")
        if new == 0:
            break
        time.sleep(SLEEP)
    return list(seen.values())


def search_hashtag(client: WeiboClient, kw: str, pages: int) -> list[dict]:
    """走话题页而不是自由词搜索。

    containerid 是微博话题页的固定入口：231522type=1&t=10&q=#关键词#。
    和 client.search() 的区别不只是换个 URL —— 它返回的是**挂了这个标签
    的帖**，正文里可以完全不出现关键词。这正是 keyword 模式缺的东西。
    """
    seen: dict[str, dict] = {}
    cid = "231522type=1&t=10&q=" + quote("#" + kw + "#")
    sess = _sess(client)
    for pg in range(1, pages + 1):
        try:
            j = sess.get_json(
                (E.base.m + '/api/container/getIndex'),
                params={"containerid": cid, "page_type": "searchall", "page": pg},
                referer=REFERER,
            )
        except Exception as e:
            print(f"    第 {pg} 页失败 {type(e).__name__}: {e}")
            break
        if not j or j.get("ok") != 1:
            print(f"    第 {pg} 页 ok != 1")
            break
        cards = (j.get("data") or {}).get("cards") or []
        new = 0
        for c in cards:
            m = c.get("mblog")
            if not m:
                continue
            row = _post(m, "hashtag")
            if not row["mid"] or row["mid"] in seen:
                continue
            seen[row["mid"]] = row
            new += 1
        print(f"    第 {pg} 页 {len(cards)} 卡（新增 {new}）· 累计 {len(seen)}")
        if new == 0:
            break
        time.sleep(SLEEP)
    return list(seen.values())


def seed_posts(rows: list[dict], n: int) -> list[dict]:
    """从 keyword 搜的结果里挑互动最高的几条当「源头帖」。

    用互动量而不是时间：狗哨的源头通常是那条被转得最多的，转发链里才
    聚得住一批共享框架的人。
    """
    def heat(r: dict) -> int:
        return (r.get("reposts") or 0) * 3 + (r.get("comments") or 0) * 2 + (r.get("likes") or 0)
    return sorted(rows, key=heat, reverse=True)[:max(1, n)]


def fetch_thread(client: WeiboClient, seeds: list[dict], pages: int) -> list[dict]:
    """抓种子帖的转发链 + 热门评论。

    转发链的意义：这些人是**针对同一句话**发言的。一句话里藏着的前提，
    回复的人必须接受或反对 —— 无论哪种，都在那套框架里。
    """
    seen: dict[str, dict] = {}
    sess = _sess(client)
    for i, sd in enumerate(seeds, 1):
        mid = sd["mid"]
        seen[mid] = dict(sd, src="seed")
        print(f"  种子 {i}/{len(seeds)} mid={mid} 转发{sd.get('reposts')} 评论{sd.get('comments')}")
        for pg in range(1, pages + 1):
            try:
                j = sess.get_json(
                    (E.base.m + '/api/statuses/repostTimeline'),
                    params={"id": mid, "page": pg}, referer=REFERER,
                )
            except Exception as e:
                print(f"    转发第 {pg} 页失败 {type(e).__name__}: {e}")
                break
            d = (j or {}).get("data") or {}
            rows = d.get("data") or []
            if not rows:
                break
            new = 0
            for r in rows:
                row = _post(r, "thread")
                if not row["mid"] or row["mid"] in seen:
                    continue
                seen[row["mid"]] = row
                new += 1
            print(f"    转发第 {pg} 页 {len(rows)} 条（新增 {new}）· 累计 {len(seen)}")
            if new == 0:
                break
            time.sleep(SLEEP)
        # 评论也抓一遍 —— 转发里大半是空文「转发微博」，评论里才有真话
        try:
            j = sess.get_json(
                (E.base.m + '/comments/hotflow'),
                params={"id": mid, "mid": mid, "max_id_type": 0}, referer=REFERER,
            )
            rows = ((j or {}).get("data") or {}).get("data") or []
            new = 0
            for r in rows:
                row = _post(r, "comment")
                if not row["mid"] or row["mid"] in seen:
                    continue
                seen[row["mid"]] = row
                new += 1
            print(f"    评论 {len(rows)} 条（新增 {new}）· 累计 {len(seen)}")
            time.sleep(SLEEP)
        except Exception as e:
            print(f"    评论失败 {type(e).__name__}: {e}")
    return list(seen.values())


def run_topic(client: WeiboClient, kw: str, pages: int,
              mode: str = "keyword", seeds: int = 4) -> Path:
    print(f"\n=== {kw} [{mode}] ===")
    if mode == "hashtag":
        rows = search_hashtag(client, kw, pages)
    elif mode == "thread":
        base = search_topic(client, kw, min(pages, 3))
        picks = seed_posts(base, seeds)
        print(f"  从 {len(base)} 条里挑 {len(picks)} 条当种子")
        rows = fetch_thread(client, picks, pages)
    else:
        rows = search_topic(client, kw, pages)

    OUT.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w\u4e00-\u9fa5]+", "_", kw)[:40]
    suffix = "" if mode == "keyword" else "_" + mode
    p = OUT / f"{safe}{suffix}.jsonl"
    with p.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with_text = sum(1 for r in rows if len(RE_HAN.findall(r["text"])) >= 6)
    by_src: dict[str, int] = {}
    for r in rows:
        by_src[r.get("src") or "?"] = by_src.get(r.get("src") or "?", 0) + 1
    print(f"  → {len(rows)} 条 · 有正文 {with_text} · 来源 {by_src} · {p}")
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default="")
    ap.add_argument("--pages", type=int, default=8)
    ap.add_argument("--mode", default="keyword", choices=("keyword", "hashtag", "thread"))
    ap.add_argument("--seeds", type=int, default=4, help="thread 模式用几条源头帖")
    ap.add_argument("--batch", action="store_true")
    a = ap.parse_args()

    client = make_client()
    topics = [a.topic] if a.topic else (DEFAULT_TOPICS if a.batch else [])
    if not topics:
        raise SystemExit("给 --topic 或 --batch")
    for kw in topics:
        run_topic(client, kw, a.pages, a.mode, a.seeds)
    print("\n抓取完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
