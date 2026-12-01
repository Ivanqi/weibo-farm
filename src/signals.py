"""水军六信号 + 一个总闸的**唯一实现**（buzz / claim / spam 共用）。

## 为什么单独一个文件

`src/det_spam.py::judge()` 只吃「一批帖」，而 `monitor` 传给它的是「议题 × 7 天」的
窗口。buzz 卡要问的是「这个词条整体有没有水军」，claim 卡要问的是「这条说法有没有」，
两边手里都是「一批帖」——形状其实一样，但过去没人调 `judge()`，各自另外写了一套
轻量口径（buzz 看同标签栈齐发、claim 看转发层小号占比），于是同一件事在三张卡里
出现三种说法（R23/E 类：「同一产物多个实现」）。

这个模块把「六信号 + 总闸」包成对任意帖子集合都能调的两件事：

    sig = signals(rows)      # 六信号各自的原始读数（不含阈值判断）
    ok, why = gate(sig)      # 总闸：够不够格叫「疑似水军」，一句话理由

`det_spam.judge()` 仍是**判定**的地方（它多了样本门槛、锚点、结论措辞）；
这里只做「同一套口径的复用」，供 buzz / claim 在卡上印一行，不再自己造词表。

六信号（与 `docs/water_army_report.md` 第 2 节一一对应）：
- `repeater`  同号复读（单账号把同一段发很多遍）
- `formation` 阵型（多个号同话术标签栈）
- `coord`     协同簇（共转同一批原帖的号团）
- `cross`     跨帖号（低粉号出现在 ≥3 个不同原帖下）
- `batch`     批次（连号段 / 跨号同稿 / 同天注册）
- `bots`      已核验的搬运号（`data/vet/bots.json` 名单命中）
"""
from __future__ import annotations

from typing import Any

# `dup_text` 采信所需的最低「低粉号占比」。0.60 的依据：议题线报警样本里，
# 真批次投放的低粉占比实测 0.8~1.0（彩礼 0.7、留学生 0.83），而新闻通稿簇
# 的低粉占比 0.0~0.3（官媒首发、媒体跟进，全是大号）。
LOW_SHARE_FOR_DUP = 0.60
# 「低粉」的门槛，与 `mongo_store.fan_bucket()` 的 <100 档一致（R4：口径只写一次；
# 这里不能 import 它，因为 store 层依赖 mongo，signals 要能在纯内存里跑）。
LOW_FANS = 100
# 算「低粉占比」至少要这么多**已知粉丝**的号，否则不给数（缺失≠0，R7）。
# 依据：`hot_posts` 里 54% 的行 `followers=0`（抓取缺失），只知道 3 个号的粉丝
# 就算占比，等于用 3 个人代表全场。
LOW_MIN_KNOWN = 5


def _fans_of(r: dict) -> float:
    """粉丝数；缺失/空串/0 一律当**未知**（0 是抓取缺失，见 `src/fans.py`）。"""
    v = r.get("followers")
    if v is None:
        return 0.0
    try:
        return float(str(v).replace(",", "")) if not isinstance(v, (int, float)) else float(v)
    except Exception:                                    # noqa: BLE001
        return 0.0


def _uids(rows: list[dict]) -> set[str]:
    return {str(r.get("uid")) for r in rows if r.get("uid")}


def signals(rows: list[dict], skip_kinds: tuple[str, ...] = ()) -> dict[str, Any]:
    """六信号 + 样本规模。任何一项算不出来都给 None，不假装是 0（R7）。

    `skip_kinds`：先按 `src/events.kind_of()` 把某些类型的帖剔掉再算。
    默认不剔（调用方自己掌握语义）；影子运行与「簇级」判定要传 `("新闻","广告")` ——
    官媒发通稿、媒体逐字转，`dup_text` 在新闻簇里**必然命中**，那是分发不是水军。
    """
    from src import cohort as CO
    from src import det_spam as SP

    rows = [r for r in rows if (r.get("text") or "").strip()]
    if skip_kinds:
        from src import events as EV

        rows = [r for r in rows if EV.kind_of(r.get("text") or "") not in skip_kinds]
    # 粉丝数先补主数据：`followers=0` 是抓取缺失（src/fans.py 有铁证），
    # 补完再算「低粉占比」才不会把新闻通稿簇也判成低粉。
    try:
        from src import fans as FS

        rows = FS.fill(rows)
    except Exception:                                    # noqa: BLE001
        pass
    uids = _uids(rows)
    out: dict[str, Any] = {"n_posts": len(rows), "n_uids": len(uids)}
    if skip_kinds:
        out["skip_kinds"] = list(skip_kinds)

    try:
        rps = SP.repeaters(rows)
        out["repeater"] = max([r.score for r in rps] + [0.0])
        out["repeater_n"] = max([r.n_posts for r in rps] + [0])
    except Exception as e:                                       # noqa: BLE001
        out["repeater"] = None
        out["repeater_err"] = repr(e)

    try:
        fms = SP._formations(rows) if len(uids) >= 3 else []
        out["formation"] = max([f.score for f in fms] + [0.0])
        out["formation_n"] = max([f.n_accounts for f in fms] + [0])
    except Exception as e:                                       # noqa: BLE001
        out["formation"] = None
        out["formation_err"] = repr(e)

    try:
        co = SP.coordination(rows)
        _cl = co.get("clusters")
        good = [c for c in (_cl or []) if isinstance(c, dict) and c.get("qualified")]
        out["coord"] = len(good)
        out["coord_seeds"] = sum(int(c.get("n_seeds") or 0) for c in good)
        out["cross"] = len((co.get("cross_low") or []))
        out["cross_share"] = co.get("cross_low_share")
        out["low_n"] = co.get("low_n")
    except Exception as e:                                       # noqa: BLE001
        out["coord"] = out["cross"] = None
        out["coord_err"] = repr(e)

    # 低粉占比：`dup_text` 要不要采信，全靠这个分母（见 gate()）。
    # 先问 coordination()（它按「低粉跨帖号」口径算），拿不到就退回自己数 followers —— 
    # 否则 coordination 一失败，`dup_text` 就永远被「低粉 —」挡掉（2026-11-30 实测）。
    try:
        low_n = out.get("low_n")
        if low_n is None and uids:
            # **分母只算「粉丝数已知」的号**：`followers=0` 是抓取缺失不是真值
            # （同一 uid 多次读数在 0 与「406.4万」之间跳，2026-11-30 实测）。
            # 把缺失当 0 会把每个词条的 low_share 都顶到 0.8 以上，
            # 于是 `dup_text` 的低粉闸门形同虚设 —— 新闻通稿全过闸。
            known = {str(r.get("uid")): r.get("followers") for r in rows
                     if r.get("uid") and _fans_of(r) > 0}
            lows = {u for u, f in known.items() if f is not None and f < LOW_FANS}
            low_n = len(lows)
            out["low_n"] = low_n
            out["low_known"] = len(known)
            out["low_share_src"] = "followers"
            if len(known) >= LOW_MIN_KNOWN:
                out["low_share"] = round(float(low_n) / len(known), 3)
            else:
                out["low_share"] = None      # 已知太少，不给数（R7：缺失≠0）
            return_share = out["low_share"]
            if return_share is None:
                out["low_share_note"] = "粉丝已知 %d < %d，占比不予计算" % (len(known), LOW_MIN_KNOWN)
        elif low_n is not None and uids:
            out["low_share"] = round(float(low_n) / max(1, len(uids)), 3)
    except Exception:                                            # noqa: BLE001
        out["low_share"] = None

    try:
        bs = CO.batch_signal(rows)
        out["batch"] = bool(bs.get("hit"))
        out["batch_by"] = bs.get("hit_by") or ""
        out["batch_seed"] = bs.get("top_seed") or ""
        out["batch_seed_n"] = int(bs.get("top_seed_n") or 0)
        out["batch_groups"] = len(bs.get("dup_groups") or [])
    except Exception as e:                                       # noqa: BLE001
        out["batch"] = None
        out["batch_err"] = repr(e)

    try:
        bots = SP.known_bot_share(rows)
        out["bots"] = bool(bots.get("hit"))
        out["bots_n"] = int(bots.get("n") or 0)
        out["bots_uids"] = int(bots.get("n_uids") or 0)
    except Exception as e:                                       # noqa: BLE001
        out["bots"] = None
        out["bots_err"] = repr(e)

    return out


def gate(sig: dict[str, Any]) -> tuple[bool, str]:
    """总闸：与 `det_spam.Verdict.alarm` 同一套判据（不另立标准）。

    只有一条差别：这里**没有**样本门槛（调用方可能只有几十条）。样本 <8 条时
    直接返回「样本不足，不下判断」，而不是给个 False 让读者以为「没问题」。
    """
    if (sig.get("n_posts") or 0) < 8:
        return False, "样本不足（%d 条，<8）不下判断" % (sig.get("n_posts") or 0)

    hits: list[str] = []
    if sig.get("bots"):
        hits.append("已核验搬运号 %d 个" % (sig.get("bots_n") or 0))
    if sig.get("batch"):
        # `dup_text`（逐字同稿）单独不足以报警：新闻通稿簇里官媒发、媒体逐字转，
        # 这个信号**必然**命中，而它恰恰不是水军（2026-11-30 影子运行：12 个词条里
        # 4 个「过闸」全是 dup_text，全部来自新闻簇）。所以要求「同稿 ∧ 转它的多是低粉号」。
        # 连号段 / 同天注册那两种不受这条约束——它们不靠文本相似。
        low = sig.get("low_share")
        if (sig.get("batch_by") or "") == "dup_text" and (low is None or low < LOW_SHARE_FOR_DUP):
            sig.setdefault("suppressed", []).append(
                "批次证据（dup_text）被忽略：低粉占比 %s < %.2f —— 更像通稿分发"
                % ("—" if low is None else "%.2f" % low, LOW_SHARE_FOR_DUP))
        else:
            hits.append("批次证据（%s）" % (sig.get("batch_by") or "同稿/连号"))
    if (sig.get("formation") or 0) >= 0.55:
        hits.append("阵型 %.2f（%d 号）" % (sig.get("formation"), sig.get("formation_n") or 0))
    if sig.get("coord"):
        hits.append("协同簇 %d 个" % (sig.get("coord") or 0))
    if (sig.get("cross") or 0) >= 3 and (sig.get("cross_share") or 0) >= 0.10:
        hits.append("跨帖号 %d 个" % (sig.get("cross") or 0))
    if (sig.get("repeater") or 0) >= 0.55:
        hits.append("同号复读 %.2f" % (sig.get("repeater"),))

    if hits:
        return True, "；".join(hits[:3])
    msg = "六信号全未命中（同号复读 %.2f / 阵型 %.2f / 协同 0 / 跨帖 %d）" % (
        sig.get("repeater") or 0.0, sig.get("formation") or 0.0, sig.get("cross") or 0)
    sup = sig.get("suppressed") or []
    if sup:
        msg += "；" + "；".join(sup[:1])
    return False, msg


def line(sig: dict[str, Any]) -> str:
    """卡上印一行（buzz / claim 用）。不改变它们自己的结构判定，只补水军总闸。"""
    ok, why = gate(sig)
    tag = "**过闸（疑似水军）**" if ok else "未过闸"
    return "水军总闸：%s —— %s（样本 %d 帖 / %d 号）" % (
        tag, why, sig.get("n_posts") or 0, sig.get("n_uids") or 0)
