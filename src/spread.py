"""表述扩散的**事实**统计（不判真伪）。

为什么单独一个模块：2026-12-07 议题线的「未核实说法」判定已按规定停用（R40，
人工 30 条 P=0.30，正负例在 material/center/spread 上完全重叠），但
「同一句表述出现在 N 个账号、其中 K 条给了出处」这件事本身是可核对的，
仍然要印在卡上给用户自己判断。

把这段逻辑留在 `det_rumor` 里有真实风险：哪天有人清理那条停用的判据，
会把这几个函数当死代码一起删掉——它长得就像判据的一部分。
所以实现放在这里，`det_rumor.spread_facts` 只剩一行转发（兼容旧调用）。
"""
from __future__ import annotations

FIELDS = ("n_accounts", "n_posts", "n_material", "center", "claim")


def facts(posts: list[dict]) -> dict:
    """把「同一表述在扩散」算成事实：账号数 / 帖数 / 带出处数 / 中心句。"""
    if not posts:
        return {"n_accounts": 0, "n_posts": 0, "n_material": 0,
                "center": 0.0, "claim": ""}
    from src import det_rumor as DR          # 懒加载：只借它的相似度聚类

    cs = DR.clusters(posts)
    if not cs:
        return {"n_accounts": 0, "n_posts": 0, "n_material": 0,
                "center": 0.0, "claim": ""}
    top = max(cs, key=lambda c: c.spread)
    return {
        "n_accounts": int(top.spread),
        "n_posts": int(top.n_posts),
        "n_material": int(top.n_material),
        "center": round(float(top.center), 2),
        "claim": (top.claim or "")[:60],
    }
