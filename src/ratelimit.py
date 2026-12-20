"""跨进程请求预算——一个文件里的令牌桶，所有采集进程共用。

## 为什么需要

以前每个进程各睡各的：monitor 一轮 167 个请求（0.10 qps）、cascade 每 5 分钟 45 个
（0.15 qps）、hot_watch / hot_stream / 养号各一套。**它们互不知情**，某一路卡住时
另外几路会挤在同一分钟里打——403 从「偶发」变「常态」，而每一发 403 都要退避 20 秒。

这里把「总配额」放到一个共享状态里：

- 总量 `WF_QPS`（默认 0.35 次/秒，实测安全水位 0.4 以内）
- 按车道分权重：`monitor` / `cascade` / `hot` / `act`（养号） / `other`
- 每车道一个令牌桶，桶容量 = 速率 × 30 秒（允许一次小爆发，不至于把一轮采集拖死）
- 任何一路吃到 403 → 该车道冷却 `COOL_S` 秒，冷却期内速率减半

## 车道怎么定

进程启动时设 `WF_LANE`（各入口已经设好）；没设就是 `other`。一次请求从哪条车道
扣配额，看的是**发起它的进程**，不是 URL。

## 跨进程锁

Windows 上没有可靠的 `flock`，用「独占创建 + 过期抢占」：
`data/.ratelimit.lock` 由 `O_CREAT|O_EXCL` 建，超过 5 秒视为死锁残留直接抢。

## 看现状

    bash mongo.sh 之外： python -m src.ratelimit
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 2026-11-25 由 0.35 抬到 0.40：七个常驻 + 证据卡补料同时跑时，monitor 排队
# 占一轮 60~80%（实测 15.3 秒/请求）。0.40 是「再高就该怀疑风控」的界线。
TOTAL_QPS = float(os.environ.get("WF_QPS", "0.40"))
COOL_S = float(os.environ.get("WF_RL_COOL", "60"))
COOL_FACTOR = float(os.environ.get("WF_RL_COOL_FACTOR", "0.5"))
BURST_S = float(os.environ.get("WF_RL_BURST", "30"))     # 桶容量 = 速率 × 30 秒
# 但桶容量不能小于这个数：一次性脚本（日报、证据卡、回填）车道速率只有 0.017/s，
# 桶容量若按 0.5 算，**每个请求都要等 60 秒**——2026-11-23 日报因此直接超时 300 秒
# （3 条评论 × 3 页 = 9 个请求）。给个最小爆发额度，短任务不必排队。
BURST_MIN = float(os.environ.get("WF_RL_BURST_MIN", "12"))
LOCK_STALE_S = 5.0

# 权重按实测用量分：monitor 16 议题约 167 请求/轮，cascade 45/5 分钟，
# hot 每 5 分钟 1 个快照 + 少量词条，养号一天几条评论。
#
# 2026-11-24 按用户定的方向改配比：**采集预算 60% 跟榜、40% 守议题**。
# 采集侧只有两条车道（monitor=守议题、hot=跟榜），它们在采集预算里占
# monitor 0.20 : hot 0.30 = 40% : 60%；cascade（级联采样）与养号不参与这个配比，
# 各自保留 0.30 / 0.10，other 0.10。合计 1.00。
# 2026-11-26：card 0.12 → 0.25（0.048 → 0.10 qps）。
# 让出的配额：cascade 0.26→0.20（它正在 3 天观察期，n=90 一轮本来就要 14.5 分钟）、
# hot 0.28→0.26、monitor 0.18→0.17、other 0.08→0.06、act 0.08→0.06。
# 采集侧配比从 60:40 变成 hot 0.26 : monitor 0.17 = 60 : 40，比例没变，只是总量少了。
# 2026-11-27：card 0.25 → 0.34（0.10 → 0.136 qps，一天 11,700 请求）。
# 起因：证据卡是唯一「直接产出给人看的东西」的车道，却是最堵的一条 —— 一张说法卡
# 60~90 个请求要 10~15 分钟，词条卡 40~80 个请求要 6~13 分钟，而 cards_watch
# 每轮要塞 5~6 个子任务（回填 / 核验 / 说法卡 / 词条卡 / 年轻链 / 画像），
# 实测出现过 card 桶长期 39/40 的积压。
# 让出的配额：cascade 0.20→0.11（2026-11-27 起改「窄而深」：只跟 8 条，
# 一轮 8 个请求 / 2 分钟，等于 0.067 qps 的需求），monitor / hot / act / other 不动。
# 采集侧配比 hot 0.26 : monitor 0.17 仍是 60 : 40。
# 2026-12-20：非热搜采集单开 ``nonhot`` 车道。白名单时间线 + 监测词轮转 +
# Hashtag 搜索不能只在热搜榜后面排队；从 monitor 0.19→0.17、hot 0.27→0.24
# 各让出一部分，新增 nonhot 0.05。总和仍 1.00，总配额不变。
WEIGHTS = {
    "monitor": float(os.environ.get("WF_W_MONITOR", "0.17")),
    # cascade 只做「采样」不做「预测」（Hawkes 三次实证都输给线性外推：
    # MAE 1.542 vs 0.720、Spearman 0.608 vs 0.709、n 在 0.69~1.00 漂），
    # 权重 0.11 → 0.05，省下的 0.06 给 monitor —— 缺的是采集覆盖，不是模型。
    "cascade": float(os.environ.get("WF_W_CASCADE", "0.05")),
    "hot": float(os.environ.get("WF_W_HOT", "0.24")),
    # 非热搜定时采集（scripts/nonhot_watch）：只做白名单/监测词/Hashtag，
    # 让没上热搜、没有关键词的话题也能持续有样本。
    "nonhot": float(os.environ.get("WF_W_NONHOT", "0.05")),
    # 2026-12-10：实体层采集（scripts.entity_stream）。它原来继承 hot 车道，
    # 与抓帖/哨点抢同一个桶 → 一轮 300 秒只有 36 个请求，实体永远排到超时。
    # 单开一条窄车道（0.05 → 0.02 qps），让它慢慢排，不拖死 hot。
    # 这 0.05 从 hot 匀出（0.30→0.27），总配额不变。
    "entity": float(os.environ.get("WF_W_ENTITY", "0.05")),
    # card 是「证据卡补料」专用车道：转发链 + 评论 + 主页属性 + 注册日，
    # 一次出卡 40~80 个请求。放在 other 车道（0.035/s）时每个请求等 28 秒，
    # 一张卡要 30 分钟，命令超时后卡片永远停在「只有发帖层有样本」。
    "card": float(os.environ.get("WF_W_CARD", "0.34")),
    "act": float(os.environ.get("WF_W_ACT", "0.04")),
    "other": float(os.environ.get("WF_W_OTHER", "0.06")),
}

# 每车道的最小爆发额度（不足则用 BURST_MIN）。card 一次要发 40~80 个请求，
# 桶容按速率×30 秒只有 4~5 个，等于每个请求都排队。
LANE_BURST = {
    "card": float(os.environ.get("WF_RL_BURST_CARD", "40")),
}

# burst 抬起来的桶容保持多久（秒）。交互式补一张卡的 30 个号 ≈ 90 个请求，
# 90 × 7.35 秒 = 11 分钟全在排队（2026-12-11 实测 `card` 车道 34 个请求等了 379 秒）。
# 抬升必须能跨请求存活，且到期自动回落，否则后台常驻会永久占着巨大的桶。
BOOST_HOLD_S = float(os.environ.get("WF_RL_BOOST_HOLD", "900"))

# boost 窗口内把**补充速率**也抬高几倍。理由：车道状态存在 `data/.ratelimit.json`，
# 是所有进程共享的 —— 交互式补进来的令牌会被 `cards_watch`/`words` 这些常驻吃掉，
# 只抬桶容的话仍然会撞到单请求 120 秒的 `take()` 超时（2026-12-11 实测 9 个号 614 秒）。
# 4× 只在交互补料的 15 分钟内有效，到期自动回落。
BOOST_RATE_X = float(os.environ.get("WF_RL_BOOST_X", "4"))


def _path() -> Path:
    return Path(os.environ.get("WF_RL_FILE") or (ROOT / "data" / ".ratelimit.json"))


def _lock_path() -> Path:
    return _path().with_suffix(".lock")


def lane() -> str:
    """当前进程的车道（由入口脚本设 WF_LANE，没设就是 other）。"""
    return (os.environ.get("WF_LANE") or "other").strip() or "other"


def rate_of(name: str) -> float:
    """车道速率（次/秒）：总配额 × 归一化权重。"""
    total_w = sum(w for w in WEIGHTS.values() if w > 0) or 1.0
    return TOTAL_QPS * max(0.0, WEIGHTS.get(name, WEIGHTS["other"])) / total_w


def effective_rate(name: str, state: dict, now: float | None = None) -> float:
    """冷却期内速率减半——403 说明我们打快了，先降速而不是继续撞。"""
    now = time.time() if now is None else now
    cool = float((state.get("cool") or {}).get(name, 0.0))
    return rate_of(name) * (COOL_FACTOR if now < cool else 1.0)


# ---------------- 状态读写 ----------------

def _load() -> dict:
    p = _path()
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"v": 1, "lanes": {}, "cool": {}, "n": {}}


def _save(state: dict) -> None:
    """原地重写，不做 tmp+replace。

    为什么要改：Windows 上 `os.replace()` 在目标文件被任何进程打开时抛
    `PermissionError`（共享冲突）。并发采集时 `.ratelimit.json` 几乎一直在被读写，
    实测把请求路径直接打崩（报错伪装成「没有可用采集号」）。锁柄常开 + 原地写就没这步。
    """
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(json.dumps(state, ensure_ascii=False))
        f.flush()
        os.fsync(f.fileno())


class _Lock:
    """跨进程互斥 —— 实现搬到 `src/filelock.py`（账号状态也用同一把锁，R4 一处实现）。

    这里保留类名与 `with _Lock():` 的调用形态，行为不变：
    拿不到锁最多等 `LOCK_STALE_S` 秒，然后放行（宁可这一次可能超发，也不堵死采集）。
    """

    def __enter__(self):
        from src.filelock import FileLock
        self._lk = FileLock(_lock_path(), stale_s=LOCK_STALE_S)
        self._lk.__enter__()
        return self

    def __exit__(self, *exc) -> None:
        self._lk.__exit__(*exc)


def _base_cap(name: str, rate: float) -> float:
    """车道常态桶容（不含 burst 抬升的那部分）。"""
    return max(BURST_MIN, LANE_BURST.get(name, 0.0), rate * BURST_S)


def _refill(slot: dict, name: str, state: dict, now: float) -> dict:
    """按时间补令牌。**必须原样保留 slot 里的其它字段**（boost_*）。

    2026-12-11 修：原来这里 `return {"tokens":…, "ts":…, "rate":…, "cap":…}`，
    把 `burst()` 写进 slot 的其余字段全丢了 —— 但更致命的是 `cap` 每次都被重算成
    常态桶容，于是 `burst("card", 120)` 顶上去的令牌在下一次 `take()` 的 `_refill`
    里立刻被夹回 40（实测 `card cap=40.0`，交互式补 30 个号仍按 7~15 秒/请求排队）。
    2026-12-11 第二轮：光抬桶容不够 —— 车道状态是**跨进程共享**的，
    `cards_watch`/`words` 这些常驻会把补进来的令牌吃掉，交互进程照样排到
    单个请求 120 秒的超时上限（实测 9 个号跑了 614 秒）。所以在 boost 窗口内
    同时抬**补充速率**（`boost_rate`，默认 4×），窗口到期一起回落。
    """
    rate = effective_rate(name, state, now)
    boost_until = float(slot.get("boost_until") or 0.0)
    in_boost = now < boost_until
    base = _base_cap(name, rate)
    boost_cap = float(slot.get("boost_cap") or 0.0)
    boosted = in_boost and boost_cap > base
    cap = boost_cap if boosted else base
    if in_boost:
        rate = max(rate, float(slot.get("boost_rate") or 0.0))
    out = dict(slot)
    tokens = float(slot.get("tokens", cap))
    ts = float(slot.get("ts", now))
    out.update({"tokens": min(cap, tokens + max(0.0, now - ts) * rate),
                "ts": now, "rate": rate, "cap": cap})
    if not in_boost:
        out.pop("boost_cap", None)
        out.pop("boost_until", None)
        out.pop("boost_rate", None)
    return out


# 进程内累计：这个进程为了令牌一共等了多久、取了多少个。
# 复盘时「一轮 20 分钟」里八成是站着排队，但历史上没有一行日志记过它
# （2026-11-25 复盘：86.8% 的时间落在无标记的「其他」里）。
STATS = {"wait": 0.0, "taken": 0, "calls": 0}


def take(name: str | None = None, n: int = 1, timeout: float = 120.0) -> float:
    """扣 n 个令牌；不够就等。返回实际等待秒数（供日志用），并计入 STATS。"""
    waited = _take(name, n, timeout)
    STATS["wait"] += waited
    STATS["taken"] += n
    STATS["calls"] += 1
    return waited



def burst(name: str | None = None, n: int = 20, why: str = "") -> float:
    """一次性给某车道补 n 个令牌（并把桶容临时抬到 n），返回补了多少。

    存在的理由（2026-12-02）：交互式出一张卡要 4 个请求，而 card 车道
    0.136 qps（≈7 秒/令牌）、后台 `cards_watch` 又长年占着桶 ——
    实测一张卡的 83 秒里，**117 秒是等令牌**（cProfile 里 `_take` 累计）。
    交互式是「人等着看结果」的场景，不该和后台批量抢同一份节奏。
    只在明确要求时调用，后台常驻一律不调。

    2026-12-11 修：抬升必须**持久化**（`boost_cap` + `boost_until`，保持
    `BOOST_HOLD_S`），否则下一次 `_refill` 会把桶容夹回常态、令牌一起夹走，
    补了等于没补（实测 `card cap=40.0`，34 个请求仍等 379 秒）。
    同时抬 `boost_rate`（`BOOST_RATE_X` 倍）：车道状态跨进程共享，常驻进程会
    把补进来的令牌吃掉，只抬桶容的话交互进程仍会撞到单请求 120 秒超时。
    """
    name = name or lane()
    now = time.time()
    got = 0.0
    with _Lock():
        state = _load()
        slot = _refill((state.get("lanes") or {}).get(name) or {}, name, state, now)
        before = slot["tokens"]
        want = max(before, float(n))
        slot["tokens"] = want
        slot["cap"] = max(slot["cap"], want)
        slot["boost_cap"] = max(float(slot.get("boost_cap") or 0.0), want)
        slot["boost_rate"] = max(float(slot.get("boost_rate") or 0.0),
                                 effective_rate(name, state, now) * BOOST_RATE_X)
        slot["boost_until"] = now + BOOST_HOLD_S
        got = want - before
        state.setdefault("lanes", {})[name] = slot
        _save(state)
    if os.environ.get("WF_RL_DEBUG"):
        print("  ↯ 补令牌 %s +%.0f（%s，桶容抬到 %.0f 保持 %.0f 秒）"
              % (name, got, why or "interactive", slot["cap"], BOOST_HOLD_S))
    return got

def snapshot() -> dict:
    """本进程的配额账：等待总秒数 / 取出令牌数 / 调用次数。"""
    return dict(STATS)


def _take(name: str | None, n: int, timeout: float) -> float:
    name = name or lane()
    waited = 0.0
    t0 = time.time()
    while True:
        now = time.time()
        with _Lock():
            state = _load()
            slot = _refill((state.get("lanes") or {}).get(name) or {}, name, state, now)
            if slot["tokens"] >= n:
                slot["tokens"] -= n
                state.setdefault("lanes", {})[name] = slot
                counts = state.setdefault("n", {})
                counts[name] = int(counts.get(name, 0)) + n
                _save(state)
                return waited
            need = (n - slot["tokens"]) / max(1e-9, slot["rate"])
            state.setdefault("lanes", {})[name] = slot
            _save(state)
        if time.time() - t0 > timeout:
            return waited
        nap = max(0.02, min(need, 0.5))
        time.sleep(nap)
        waited += nap


def note_403(name: str | None = None) -> float:
    """吃到 403：该车道进入冷却（速率减半）。返回冷却截止时间戳。"""
    name = name or lane()
    until = time.time() + COOL_S
    with _Lock():
        state = _load()
        state.setdefault("cool", {})[name] = until
        _save(state)
    return until


def usage() -> dict:
    """当前各车道的状态（速率、令牌、是否冷却、累计请求数）。"""
    state = _load()
    now = time.time()
    out = {}
    for name in WEIGHTS:
        slot = _refill((state.get("lanes") or {}).get(name) or {}, name, state, now)
        cool = float((state.get("cool") or {}).get(name, 0.0))
        out[name] = {
            "rate": round(rate_of(name), 4),
            "eff_rate": round(slot["rate"], 4),
            "tokens": round(slot["tokens"], 2),
            "cap": round(slot["cap"], 2),
            "cooling_s": max(0.0, round(cool - now, 1)),
            "total": int((state.get("n") or {}).get(name, 0)),
        }
    return {"total_qps": TOTAL_QPS, "lane": lane(), "lanes": out}


def main() -> int:
    u = usage()
    print("总配额 %.2f 次/秒 · 当前进程车道 %s" % (u["total_qps"], u["lane"]))
    print("%-9s %7s %7s %8s %7s %9s %8s" % ("车道", "速率", "生效", "令牌", "桶容", "冷却(s)", "累计"))
    for name, s in u["lanes"].items():
        print("%-9s %7.3f %7.3f %8.2f %7.1f %9.1f %8d" % (
            name, s["rate"], s["eff_rate"], s["tokens"], s["cap"], s["cooling_s"], s["total"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
