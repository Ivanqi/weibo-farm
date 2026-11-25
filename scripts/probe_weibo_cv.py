"""在微博上验证 Cresci-2017 测出来的 CV 阈值会不会误伤。

Cresci-2017 的结论（`scripts/probe_botrhythm.py`）：

    组       n     CV p25  CV 中位  CV p75   IQR
    human  1082    2.25     3.03     4.40   2.14
    bot     991    1.52     1.57     1.64   0.12     <- 分布比真人窄 18 倍

    阈值 CV < 1.7 → 召回 79.7% · 误伤 5.4% · 精确率 93.2%
    落在 1.4~1.8 窄带：真人 6.5%，水军 80.8%

但这个阈值是在 Twitter 上量的。微博上会不会一路误伤？这个脚本做一件能做的
事：拿一批**确定是真人**的微博账号（我们自己 + 八个案子里引用过权威源、
以及转发链上的普通用户），量它们的发博节奏 CV，看落在哪。

如果这批真人的 CV 也大面积落在 1.5~1.7，说明微博的发博节奏天然更规整
（比如很多人只用手机随手发、内容跟着话题走），那这个阈值在微博上就
不能用，得整体上移。

如果这批真人的 CV 落在 2 以上，那阈值可以搬过来。

**注意这里有个方法论限制**：微博的转发链上每个账号只出现一次，拿不到
「同一账号的多次转发」，所以链内间隔 CV 和账号级 CV 不是一回事。这个
脚本量的是**账号级**（同一账号历史发博的间隔），也就是 Cresci 那个口径。
"""
from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore          # noqa: E402
from src.client import WeiboClient            # noqa: E402
from src.config import load                   # noqa: E402
from src.session import Session               # noqa: E402
from src.rumor import parse_time              # noqa: E402

# 八个案子里出现过的账号（uid, 说明）—— 这些是真人：媒体、个人认证、普通用户
TARGETS = [
    ("1894260514", "柒凌飒（自己的号）"),
    ("5935873209", "一个憨憨fd（池内，粉丝72）"),
    ("3733882815", "好看又可爱687（池内，王子璇案发源）"),
    ("6301288881", "小黄鱼好香（池内）"),
    ("1644114654", "媒体号样本"),
    ("2181594227", "个人认证样本"),
]


def collect_ts(client: WeiboClient, uid: str, pages: int = 3) -> list[float]:
    """抓一个账号最近几页博文的时间戳。"""
    out: list[float] = []
    for page in range(1, pages + 1):
        try:
            res = client.user_timeline(uid, page)
        except Exception as e:  # noqa: BLE001
            print(f"    p{page} 失败 {type(e).__name__}: {e}")
            break
        rows = res if isinstance(res, list) else (res.get("data") or {}).get("cards") or []
        if not rows:
            break
        got = 0
        for it in rows:
            mb = it.get("mblog") or it
            ca = mb.get("created_at") or ""
            t = parse_time(ca)
            if t:
                # parse_time 返回 datetime，转成 epoch 再做算术
                out.append(t.timestamp() if hasattr(t, "timestamp") else float(t))
                got += 1
        if not got:
            break
        time.sleep(1.2)
    return sorted(set(out))


def cv_of(ts: list[float]) -> float | None:
    if len(ts) < 4:
        return None
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    if len(gaps) < 3:
        return None
    m = statistics.mean(gaps)
    return statistics.pstdev(gaps) / m if m > 0 else None


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "nickname": st.nickname,
                         "cookies": st.cookies, "fingerprint": st.fingerprint})
    c = WeiboClient(sess)

    print(f"{'账号':<34}{'条数':>6}{'跨度天':>8}{'CV':>8}  判定")
    print("-" * 78)
    cvs: list[float] = []
    for uid, label in TARGETS:
        ts = collect_ts(c, uid, pages=3)
        v = cv_of(ts)
        span = (ts[-1] - ts[0]) / 86400 if len(ts) > 1 else 0
        if v is None:
            print(f"{label:<34}{len(ts):>6}{span:>8.1f}{'—':>8}  样本不足")
            continue
        cvs.append(v)
        flag = "落在水军带(<1.7)" if v < 1.7 else "真人带"
        print(f"{label:<34}{len(ts):>6}{span:>8.1f}{v:>8.2f}  {flag}")

    print()
    if cvs:
        s = sorted(cvs)
        q = lambda p: s[min(len(s) - 1, int(p * len(s)))]  # noqa: E731
        print(f"汇总 n={len(s)}  p25 {q(.25):.2f}  中位 {q(.5):.2f}  p75 {q(.75):.2f}  "
              f"最小 {s[0]:.2f}  最大 {s[-1]:.2f}")
        n_bot = sum(1 for v in cvs if v < 1.7)
        print(f"落在 CV<1.7 的: {n_bot}/{len(cvs)} = {n_bot/len(cvs):.0%}"
              f"（Cresci 上被这条线判成水军的是 5.4% 的真人）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
