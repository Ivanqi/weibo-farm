"""领域哨点词表：不依赖热搜榜，按固定名单直搜。

## 为什么要有它

热搜榜只给「前 60 名 + 分类榜」，而我们需要盯的七个方向（游戏/影视/金融/
商业/科技/文化/历史）的词条，实测近 24h 在榜 121 个，其中 `hot_posts` 有行的
只有 **28 个（23%）** —— 因为 `_hot_words()` 只切前 12 名，排名 35~50 的
游戏词条（恋与深空最高 36 名、剑网3 最高 35 名）从来没被采到。

但**搜索接口是按词直搜的**，跟它上不上榜毫无关系。热搜只是「不知道该搜什么」
时的替代品；对这七个方向我们**知道该搜什么**。

## 类比

流行病学的哨点监测（sentinel surveillance）：不等全量病例上报，固定一批哨点
定期采样，用最小成本保住时间分辨率。SOC 的 threat hunting（假设驱动的固定
查询）同理。

## 成本

每词 1 页 ≈ 1 请求。每轮 8 个哨点 = 8 请求 ≈ 192 秒（hot 车道 0.0416 qps），
占该车道 5%，不动 `STREAM_TOP`。

## 轮转

按「半小时槽位」轮转，同一槽位内所有进程算出同一批词（确定性，便于对账）：
`idx = (slot * n) % len(WORDS)`。一天 48 个槽 × 8 = 384 个哨点位。
"""
from __future__ import annotations

import time

from src.buckets import GAME_NAMES

# 每个方向的种子词。**这是会腐烂的手工名单**（第 4 张，前 3 张是 DOMAIN_MARKERS、
# GAME_NAMES、SCAM 词表），所以：①只放「长期有效」的词，不放当天的剧名；
# ②`--sentinel-report` 要能看出哪些词长期零命中，人工轮换。
SENTINELS: dict[str, tuple[str, ...]] = {
    "游戏营销": GAME_NAMES + ("游戏版号", "手游流水", "二次元手游"),
    "影视娱乐": ("票房", "定档", "路演", "首映礼", "豆瓣评分", "超前点映"),
    "金融": ("A股", "涨停", "北向资金", "减持", "回购", "年报预告", "退市"),
    "商业": ("直播间", "带货", "百亿补贴", "代言", "新品发布", "加盟"),
    "科技": ("发布会", "芯片", "大模型", "鸿蒙", "开源", "供应链"),
    "文化": ("非遗", "博物馆", "考古", "文旅", "地方志"),
    # 2026-12-05：补文博实体词。起因：卡片「南京博物院院长王奇志被免职」（25 帖）
    # 本该接「庞家捐赠 137 件古画、仇英《江南春图卷》被标赝品 6800 元处理」那条事件，
    # 而我们 60 天内一帖都没采到——它没上热搜，哨点词里也没有文博实体。
    "历史": ("史料", "档案解密", "口述史", "抗战", "民国",
             "南京博物院", "南博", "庞家", "江南春图卷", "仇英", "古画", "赝品", "捐赠"),
}

# 扁平化时**按域轮流取**（不是按域顺序拼接）：否则一个半小时槽位里 8 个哨点
# 可能全是同一个方向（实测第一版某一槽拿到「档案解密/口述史/抗战/民国 + 四个
# 游戏名」）。轮流取之后每槽至少覆盖 3~4 个方向。
def _interleave(groups: list[list[str]]) -> list[str]:
    out: list[str] = []
    i = 0
    while True:
        added = False
        for ws in groups:
            if i < len(ws):
                out.append(ws[i])
                added = True
        if not added:
            return out
        i += 1


WORDS: tuple[str, ...] = tuple(dict.fromkeys(
    _interleave([list(ws) for ws in SENTINELS.values()])))

SLOT_S = 1800.0        # 半小时一个槽位
DEFAULT_N = 8          # 每轮取几个哨点词


def slot_of(ts: float | None = None) -> int:
    return int((ts if ts is not None else time.time()) // SLOT_S)


def db_words(db) -> list[list[str]]:
    """从 `monitor.watchwords` 读哨点词，按域分组。

    2026-12-01：哨点词表以前只写 `data/sentinel_auto.json`，用户问「不是说存到
    数据里好管理吗」。现在主数据在库里（`WW.seed` 写入，kind=sentinel），
    这个函数负责读；读不到（库空/表没建）时退回文件里的静态 `SENTINELS`。
    """
    from src import watchwords as WW
    groups: dict[str, list[str]] = {}
    try:
        for doc in WW._coll(db).find({"kind": "sentinel"}):
            w = doc.get("_id") or ""
            d = doc.get("domain") or ""
            # 意图词/品类词（代言、百亿补贴、直播间…）是「筛子」，不单独当哨点：
            # 它们一天几百帖却没有具体对象，搜回来的是混合桶（见 watchwords.role_of）。
            if not w or not d or (doc.get("role") == "filter"):
                continue
            groups.setdefault(d, []).append(w)
    except Exception:                                   # noqa: BLE001
        return []
    return [sorted(v) for _, v in sorted(groups.items())]


def pick(n: int = DEFAULT_N, ts: float | None = None, db=None) -> list[str]:
    """返回本槽位该采的 n 个哨点词（确定性轮转）。

    `db` 给了就走库里的词表（可增删、带 half_life），否则用文件里的静态表。
    """
    # 库里的词是**叠加**不是替换：库里只有几条（还没跑过 refresh）时
    # 不能把静态 70 词全丢掉——第一次接库就踩了这个，pick 只返回 7 个词。
    groups = db_words(db) if db is not None else []
    words = _interleave(groups) if groups else []
    seen = set(words)
    words += [w for w in WORDS if w not in seen]
    if n <= 0 or not words:
        return []
    n = min(n, len(words))
    start = (slot_of(ts) * n) % len(words)
    return [words[(start + i) % len(words)] for i in range(n)]


def domain_of(word: str) -> str:
    for d, ws in SENTINELS.items():
        if word in ws:
            return d
    return ""


def coverage() -> dict[str, int]:
    """每个方向有多少种子词（自查用）。"""
    return {d: len(ws) for d, ws in SENTINELS.items()}
