"""探查：水军能不能靠「间隔规律性 + 账号新鲜度 + 文案指纹」认出来。

用户（m04017）提的四个特征，先看数据层面能不能拿到：

| 特征 | 能不能拿 | 拿不到用什么替 |
|---|---|---|
| 账号注册时间 | **拿不到**，微博 user 对象里没有 created_at | urank（等级）+ statuses_count + followers/follow_count 组合 |
| 发布间隔规律性 | 能，`created_at` 精确到秒 | — |
| 文案错字/标点一致性 | 能，有全文 | — |
| 历史互动关系 | 要额外抓转发链，成本高 | 本轮不做 |

微博 user 对象实测字段（m.weibo.cn 搜索接口返回）：
    urank(48) mbrank(4) mbtype(12) statuses_count(270072)
    follow_count(9344) followers_count("3422万") verified_type(3)
    —— 没有 created_at

`urank` 是微博等级，随注册时长和活跃度上涨，是注册时间的可用代理。
`statuses_count` 极少 + `urank` 低 = 新号。

跑法：
    "$PY" -u scripts/probe_astroturf_features.py
"""
from __future__ import annotations

import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore      # noqa: E402
from src.client import WeiboClient        # noqa: E402
from src.config import load               # noqa: E402
from src.rumor import parse_count, strip_topics   # noqa: E402
from src.session import Session           # noqa: E402

QUERIES = ["袁成杰 老赖", "袁成杰 失信", "袁成杰 1210万"]
PAGES = 3


def build_client(cfg):
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "nickname": st.nickname,
                         "cookies": st.cookies, "fingerprint": st.fingerprint})
    return WeiboClient(sess)


def fp(text: str) -> str:
    """文案指纹：去掉所有非汉字，取前 40 字。同一份稿子 -> 同一个指纹。"""
    t = re.sub(r"[^\u4e00-\u9fa5]", "", strip_topics(text))
    return t[:40]


def punct_seq(text: str) -> str:
    """标点序列。同一份稿子连标点都一样。"""
    return "".join(ch for ch in (text or "") if not ch.isalnum() and ch.strip())


def main():
    cfg = load()
    client = build_client(cfg)

    rows = []
    for q in QUERIES:
        for page in range(1, PAGES + 1):
            try:
                got = client.search(q, page)
            except Exception as e:  # noqa: BLE001
                print(f"  {q} p{page} 失败 {type(e).__name__}")
                break
            if not got:
                break
            rows.extend(got)
            time.sleep(1.2)

    # 搜索接口会返回重复（同一条被多个查询命中、分页重叠），按 mid 去重
    seen_mid = set()
    uniq = []
    for mb in rows:
        mid = str(mb.get("mid") or mb.get("id") or "")
        if mid and mid not in seen_mid:
            seen_mid.add(mid)
            uniq.append(mb)
    print(f"抓到 {len(rows)} 条，按 mid 去重后 {len(uniq)} 条\n")

    groups: dict[str, list[dict]] = defaultdict(list)
    seen_uid_fp = set()          # 同一账号的同一段文案只算一次 —— 我们要的是多账号
    for mb in uniq:
        u = mb.get("user") or {}
        text = WeiboClient.strip_html(mb.get("text") or "")
        if len(text) < 30:
            continue
        k_uid = (str(u.get("id")), fp(text))
        if k_uid in seen_uid_fp:
            continue
        seen_uid_fp.add(k_uid)
        groups[fp(text)].append({
            "text": text,
            "name": u.get("screen_name"),
            "uid": str(u.get("id")),
            "urank": u.get("urank"),
            "mbrank": u.get("mbrank"),
            "statuses": u.get("statuses_count"),
            "followers": parse_count(u.get("followers_count")),
            "follow": u.get("follow_count"),
            "vtype": u.get("verified_type"),
            "created": mb.get("created_at"),
            "punct": punct_seq(text),
        })

    sizes = sorted(((k, len(v)) for k, v in groups.items()), key=lambda x: -x[1])
    print("== 同文案分组（指纹=去掉标点后的前 40 字）==")
    for k, n in sizes[:6]:
        print(f"  {n:2d} 条 · {k[:46]}")

    print("\n== 最大的那组，逐条看时间与账号 ==")
    if not sizes:
        print("  没抓到")
        return
    key = sizes[0][0]
    grp = groups[key]
    # 按时间排序
    def to_ts(s):
        try:
            return time.mktime(time.strptime(s, "%a %b %d %H:%M:%S %z %Y"))
        except Exception:  # noqa: BLE001
            return 0.0

    grp.sort(key=lambda x: to_ts(x["created"] or ""))
    print(f"  {len(grp)} 条")
    for g in grp:
        print(f"    {g['created']}  urank={g['urank']:>2} mbrank={g['mbrank']:>2} "
              f"微博数={g['statuses']:>6} 粉丝={g['followers']:>7} "
              f"关注={g['follow']:>5} v={g['vtype']:>2} @{g['name']}")

    # 间隔规律性
    tss = [to_ts(g["created"] or "") for g in grp]
    gaps = [round(b - a, 0) for a, b in zip(tss, tss[1:]) if b > a]
    if len(gaps) >= 2:
        mean = statistics.mean(gaps)
        sd = statistics.pstdev(gaps)
        cv = sd / mean if mean else 0
        print(f"\n  相邻间隔（秒）：{gaps}")
        print(f"  均值 {mean:.0f}s · 标准差 {sd:.0f}s · 变异系数 {cv:.2f} "
              f"（机器调度通常 < 0.3，自然传播 > 0.8）")

    # 秒数分布：机器调度常落在整 5 秒 / 整 10 秒
    secs = [int((t % 60)) for t in tss if t]
    print(f"  秒数分布：{sorted(secs)}")
    round5 = sum(1 for s in secs if s % 5 == 0)
    print(f"  落在整 5 秒的：{round5}/{len(secs)} = {round5/max(1,len(secs)):.0%} "
          f"（随机应约 20%）")

    # 标点一致性
    puncts = Counter(g["punct"] for g in grp)
    print(f"\n  标点序列去重后 {len(puncts)} 种：")
    for p, c in puncts.most_common(3):
        print(f"    {c} 条 · {p[:50]!r}")


if __name__ == "__main__":
    main()
