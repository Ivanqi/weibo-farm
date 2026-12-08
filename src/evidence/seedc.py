"""出卡前给「最热的那几条帖」补抓 1 页评论，让情绪段有分母。

## 为什么需要它

`monitor.comments` 的覆盖一直是「出卡那一下顺手抓」+ `cprobe` 常驻挑高热帖，
两者都按自己的节奏走，于是到了出卡时，卡上要用的那几条帖**恰好没有评论**：
2026-12-08 实测 buzz 卡情绪段 100% 落在「样本不足（18~21 条）」，而门槛是 50 条。
这不是阈值问题 —— 分母里压根没有受众（评论区），只有发帖层（卖方/媒体）。

## 口径

- 只抓 **1 页（20 条）**：控评与判断位置都在前排，深翻页拿的是别人的对话。
- **幂等**：`(mid, cid)` 是主键，重复抓不会重复写（走 comment_probe 的唯一实现）。
- 预算：每条帖 1 个请求。出卡给 3 条 → +3 请求 ≈ 22 秒（card 车道 0.136 qps）。
- 抓不到的帖就跳过，不重试；`seed()` 返回真实抓到的条数，调用方负责把它印进日志。

## 为什么 import scripts（分层上的例外）

「抓一页评论并入库」这件事的唯一实现是 `scripts/comment_probe.py::probe_one`，
它同时写 `monitor.comments` 与 `monitor.comment_probe`（控评形态）。
再写一份进 src 就是两套口径（R4），而且两边迟早会漂。
所以这里**延迟 import**，把分层让位给「一处实现」。
"""
from __future__ import annotations


def seed(db, cli, mids, pages: int = 1, cap: int = 3, topic: str = "") -> dict:
    """给 mids 里最热的几条各抓 1 页评论。返回 {posts, comments, failed}。"""
    out = {"posts": 0, "comments": 0, "failed": 0}
    if db is None or cli is None:
        return out
    ids = [str(m) for m in (mids or []) if m]
    ids = list(dict.fromkeys(ids))[:max(1, int(cap))]
    if not ids:
        return out
    try:
        from scripts import comment_probe as CPB
    except Exception as e:                                  # noqa: BLE001
        print("  评论种子：comment_probe 不可用 %s: %s" % (type(e).__name__, e))
        out["failed"] = len(ids)
        return out
    for mid in ids:
        try:
            r = CPB.probe_one(db, cli, {"mid": mid, "words": [topic] if topic else []},
                              pages=pages, prof=0)
            got = int((r or {}).get("n") or 0)
            out["comments"] += got
            out["posts"] += 1 if got else 0
            if not got:
                out["failed"] += 1
        except Exception as e:                              # noqa: BLE001
            out["failed"] += 1
            print("  评论种子 %s 失败 %s: %s" % (mid, type(e).__name__, e))
    return out


def pick(rows, cap: int = 3) -> list:
    """按评论数挑最热的几条 mid（评论多的帖才有可抓的前排）。"""
    rs = [r for r in (rows or []) if r.get("mid")]
    rs.sort(key=lambda r: -int(r.get("comments") or 0))
    return [str(r["mid"]) for r in rs[:max(1, int(cap))]]
