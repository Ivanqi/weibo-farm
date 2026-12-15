"""claim 卡专用：个人大号跨号同稿长文（软水军线索）。

2026-12-15 从 `src/det_spam.py` 迁出（用户：「移动到 claim 卡中吧，启动 claim 卡，
专门做软水军和谣言监测和早期谣言」）。

这里是**线索**不是结论：能证明「同一篇 ≥60 字的长文被 N 个看起来像个人、
粉丝 ≥1 万（或粉丝未知）的号发过」，不能证明「收钱 / 受组织指挥」。
「同稿长文」是内容事实；「软水军」是意图判断，卡面必须写清这条界线。

判据复用 `src.cohort._dup_text_groups(rows, min_chars=60, full=True)`：
5-gram 交集 ≥3 且包含率 ≥0.5 成组（桶内 df ≥20% 的通用短语会先剔除）。
阈值与零分布见 docs/thresholds.md「软水军（个人大号跨号同稿长文）」。
"""
from __future__ import annotations

SOFT_MIN_CHARS = 60           # 正文至少 60 字（短文案/带话题的短评不算「长文同稿」）
SOFT_MIN_UIDS = 2             # 至少 2 个个人外观账号发同一篇
SOFT_MIN_FANS = 10000         # 粉丝 ≥1 万算「大号」；粉丝缺失（-1）不排除
SOFT_ORG_SHARE = 0.50         # 组里政务/媒体/机构号占比 ≥0.50 当通稿分发，不算
SOFT_VT_PERSON = (-1, 0, 220)  # 未知 / 个人认证 / 达人（1~7 多为政务企业媒体）


def soft_account(p: dict) -> bool:
    """这条帖的号看起来像「正常的个人大号」吗（账号外观，不是身份判断）。"""
    try:
        from src.account_kind import kind_of
    except Exception:                                   # noqa: BLE001
        return False
    if kind_of(str(p.get("name") or "")) != "person":
        return False
    try:
        vt = int(p.get("verified_type"))
    except (TypeError, ValueError):
        vt = -1
    if vt not in SOFT_VT_PERSON:
        return False
    try:
        fans = int(p.get("followers"))
    except (TypeError, ValueError):
        fans = -1
    return fans < 0 or fans >= SOFT_MIN_FANS


def _plain(text) -> str:
    try:
        from src.mongo_store import plain_text
        return plain_text(str(text or ""))
    except Exception:                                   # noqa: BLE001
        return str(text or "")


def soft_groups(rows: list[dict]) -> dict:
    """找「个人外观大号跨号同稿长文」组（返回给 claim_watch / story_scan 建卡）。

    rows 是同一议题窗口的帖子；返回 dict：
    hit / min_chars / min_fans / n_groups / n_soft / n_cross_month / groups。
    每组带 `mids`（组内帖 mid，用于 claim 卡「首发时序」与索引归并）、
    `text`（前 80 字）与 `text_full`（组内最长正文，卡面引用用）。
    """
    out = {"hit": False, "min_chars": SOFT_MIN_CHARS, "min_fans": SOFT_MIN_FANS,
           "n_groups": 0, "n_soft": 0, "n_cross_month": 0, "groups": []}
    if not rows:
        return out
    try:
        from . import cohort as C
        from src.account_kind import kind_of
    except Exception:                                   # noqa: BLE001
        return out
    gs = C._dup_text_groups(rows, min_chars=SOFT_MIN_CHARS, full=True)
    if not gs:
        return out

    by_uid: dict[str, dict] = {}
    by_mid: dict[str, dict] = {}
    for p in rows:
        u = str(p.get("uid") or "")
        if u and u not in by_uid:
            by_uid[u] = p
        m = str(p.get("mid") or "")
        if m and m not in by_mid:
            by_mid[m] = p

    kept = []
    for g in gs:
        uids = [str(u) for u in (g.get("all_uids") or g.get("uids") or [])]
        accs = [by_uid[u] for u in uids if u in by_uid]
        if len(accs) < SOFT_MIN_UIDS:
            continue
        org_n = sum(1 for p in accs
                    if kind_of(str(p.get("name") or "")) in ("gov", "media", "org"))
        share = org_n / max(1, len(accs))
        if share >= SOFT_ORG_SHARE:
            continue
        soft = [p for p in accs if soft_account(p)]
        if len(soft) < SOFT_MIN_UIDS:
            continue
        mids = [m for m in (g.get("mids") or []) if m in by_mid]
        if not mids:
            mids = [str(p.get("mid") or "") for p in accs if p.get("mid")]
        texts = [_plain(p.get("text")) for p in (accs + [by_mid[m] for m in mids])]
        text_full = max((t for t in texts if t), key=len, default="")
        kept.append({
            "n_posts": int(g.get("n_posts") or 0),
            "n_uids": len(accs),
            "n_soft": len(soft),
            "org_share": round(share, 2),
            "uids": uids[:10],
            "all_uids": uids,
            "names": [str(p.get("name") or "")[:12] for p in accs[:5]],
            "soft_names": [str(p.get("name") or "")[:12] for p in soft[:5]],
            "text": str(g.get("text") or "")[:80],
            "text_full": text_full,
            "mids": mids[:50],
            "cross_month": bool(g.get("cross_month")),
            "span_h": g.get("span_h"),
            "oldest_ts": g.get("oldest_ts"),
            "newest_ts": g.get("newest_ts"),
            "n_months": g.get("n_months"),
        })
    kept.sort(key=lambda g: (-g["n_soft"], -g["n_uids"], -g["n_posts"]))
    out["groups"] = kept[:3]
    out["n_groups"] = len(kept)
    out["n_soft"] = sum(int(g.get("n_soft") or 0) for g in kept)
    out["n_cross_month"] = sum(1 for g in kept if g.get("cross_month"))
    out["hit"] = bool(kept)
    return out
