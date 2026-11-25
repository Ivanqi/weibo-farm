"""探查：转发链上能不能认出刷量。

为什么换到转发链：上一轮 `probe_astroturf_features.py` 在**搜索结果**里找同文案，
85 条去重样本里最大同文案组只有 2 条、间隔 1 小时 37 分。原因是搜索被反作弊洗过 ——
能被搜到的都是有正常传播路径的内容。**在搜索流里观测水军，样本本身就是有偏的。**

转发链不一样：`/api/statuses/repostTimeline?id=MID&page=N` 返回的是原始转发事件，
带 `created_at`（精确到秒）和 `user`。刷量在这个接口里藏不住。

四个特征里能测的三个：
  1. 注册时间 —— **拿不到**。微博 user 对象没有 created_at（实测字段见上个脚本）。
     代理：statuses_count（发过多少条）+ followers/follow_count 比例。
     新号通常 statuses_count 小、关注多粉丝少。
  2. 发布间隔规律性 —— 能测，算相邻转发的秒差，看变异系数和秒数分布。
  3. 文案一致性 —— 能测，转发时的评论去重后有几类。
  4. 历史互动关系 —— 需要抓多个账号的互动史，成本高，本轮不做。

跑法：
    "$PY" -u scripts/probe_repost_chain.py
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore          # noqa: E402
from src.client import WeiboClient            # noqa: E402
from src.config import load                   # noqa: E402
from src.rumor import parse_count, strip_topics          # noqa: E402
from src.session import M_WEIBO, Session      # noqa: E402

PAGES = 4


def build_client(cfg):
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "nickname": st.nickname,
                         "cookies": st.cookies, "fingerprint": st.fingerprint})
    return WeiboClient(sess)


def to_ts(s: str) -> float:
    try:
        return time.mktime(time.strptime(s, "%a %b %d %H:%M:%S %z %Y"))
    except Exception:  # noqa: BLE001
        return 0.0


def pick_targets() -> list[tuple[str, str, int]]:
    """从已落盘样本里挑传播量最大的几条。"""
    out = []
    for slug in ("yuan_chengjie_laolai", "wang_zixuan_yuzhi", "jiuzhaigou_qiandui"):
        p = ROOT / "data" / "rumors" / slug / "posts.jsonl"
        if not p.exists():
            p = ROOT / "data" / "rumors_early" / slug / "posts.jsonl"
        if not p.exists():
            continue
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        rows.sort(key=lambda r: -(r.get("reposts") or 0))
        if rows:
            r = rows[0]
            out.append((slug, r["mid"], r.get("reposts") or 0))
    return out


def main():
    cfg = load()
    client = build_client(cfg)

    for slug, mid, reposts in pick_targets():
        print("=" * 78)
        print(f"【{slug}】mid={mid} 转发数={reposts}")
        rows = []
        for page in range(1, PAGES + 1):
            try:
                j = client.s.get_json(
                    f"{M_WEIBO}/api/statuses/repostTimeline",
                    params={"id": mid, "page": page},
                    referer=f"{M_WEIBO}/detail/{mid}")
            except Exception as e:  # noqa: BLE001
                print(f"  p{page} 失败 {type(e).__name__}")
                break
            got = ((j.get("data") or {}).get("data") or [])
            if not got:
                break
            rows.extend(got)
            time.sleep(1.2)

        print(f"  抓到 {len(rows)} 条转发")
        if not rows:
            continue

        items = []
        for r in rows:
            u = r.get("user") or {}
            items.append({
                "ts": to_ts(r.get("created_at") or ""),
                "created": r.get("created_at"),
                "name": u.get("screen_name"),
                "statuses": u.get("statuses_count") or 0,
                "followers": parse_count(u.get("followers_count")),
                "follow": u.get("follow_count") or 0,
                "urank": u.get("urank"),
                "vtype": u.get("verified_type"),
                "text": strip_topics(WeiboClient.strip_html(r.get("text") or "")),
            })
        items = [x for x in items if x["ts"] > 0]
        items.sort(key=lambda x: x["ts"])
        if len(items) < 3:
            print("  有效样本不足")
            continue

        span = items[-1]["ts"] - items[0]["ts"]
        print(f"  时间跨度 {span/60:.0f} 分钟，从 {items[0]['created']} 到 {items[-1]['created']}")

        gaps = [round(b["ts"] - a["ts"], 0) for a, b in zip(items, items[1:])]
        gaps = [g for g in gaps if g >= 0]
        if len(gaps) >= 2:
            mean = statistics.mean(gaps)
            sd = statistics.pstdev(gaps)
            cv = sd / mean if mean else 0
            print(f"  间隔 均值 {mean:.0f}s · 标准差 {sd:.0f}s · 变异系数 {cv:.2f}")
            print(f"  间隔样本（前 24 个）：{gaps[:24]}")
            tight = sum(1 for g in gaps if g <= 5)
            print(f"  <=5 秒的间隔：{tight}/{len(gaps)} = {tight/len(gaps):.0%}")

        secs = [int(x["ts"] % 60) for x in items]
        r5 = sum(1 for s in secs if s % 5 == 0)
        print(f"  秒数落在整 5 秒：{r5}/{len(secs)} = {r5/len(secs):.0%}（随机约 20%）")
        print(f"  秒数分布：{sorted(Counter(secs).items())[:12]}")

        st_cnt = [x["statuses"] for x in items]
        fo = [x["followers"] for x in items]
        print(f"  微博数 中位 {statistics.median(st_cnt):.0f} · "
              f"<100 条的 {sum(1 for s in st_cnt if s < 100)} 个")
        print(f"  粉丝数 中位 {statistics.median(fo):.0f} · "
              f"<100 粉丝的 {sum(1 for v in fo if v < 100)} 个")
        print(f"  认证类型：{dict(Counter(x['vtype'] for x in items))}")

        texts = Counter(x["text"] for x in items if x["text"])
        print(f"  转发语去重后 {len(texts)} 种（共 {sum(texts.values())} 条）")
        for t, c in texts.most_common(3):
            print(f"    {c} 次 · {t[:40]!r}")


if __name__ == "__main__":
    main()
