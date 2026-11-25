"""早期谣言检测器：一层很薄的包装，把 `src/early.py` 接进监控服务。

**为什么是包装而不是重写**：`src/early.py` 有 1378 行，判据设计得很细
（可检验指称、断言结构、责任转移、事实库对撞、权威源基线），重写一遍只会更差。
但它原来的调用方式是一次性跑一份报告，不适合「15 分钟一轮、逐帖打分」。
这里只解决接线问题：

    - 进程级单例。`EarlyDetector.__init__` 要读 facts.yaml + 号召词基线，慢。
    - 单帖入口。`scan([post])` 本来就支持 1 条（docstring 写了「1 条也能跑」）。
    - 节流。事实库逐条正则匹配，一条帖几十毫秒；一轮几百条帖就是十几秒。
      所以只对**看起来像断言**的帖跑，其余直接跳过（`claimspot` 先筛一遍）。
    - 失败隔离。任何异常都收成 score=-1，不让它掀翻整轮。

## 分数怎么来

`EarlyVerdict` 给的是 `stance`（unverified / conflicting / consistent ...）+ `priority`。
这里直接用 `priority`（0~1），因为它是给「排队去查」用的，正好对应监控的
「今天哪些帖值得看」。`stance` 塞进 verdict 文字。

**`risk` 不用**。`risk` 是加权和，`early.py` 自己的注释说得很清楚：
「结论由拿到了什么证据决定，不由加权和决定」。拿加权和当分数等于把它修过的
那个 bug 又引回来。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

log = logging.getLogger("wf.det_early")

_det = None          # EarlyDetector 单例
_err = ""            # 加载失败原因，只记一次
_claimspot = None


def _load(cfg):
    """懒加载。返回 EarlyDetector 或 None。"""
    global _det, _err, _claimspot
    if _det is not None:
        return _det
    if _err:
        return None
    try:
        from .early import EarlyDetector
        _det = EarlyDetector(cfg)
        from . import claimspot
        _claimspot = claimspot
    except Exception as e:      # 事实库缺失、yaml 坏了、依赖没装
        _err = f"{type(e).__name__}: {e}"
        log.warning("早期谣言检测器不可用：%s", _err)
        return None
    return _det


def available(cfg) -> bool:
    return _load(cfg) is not None


def error() -> str:
    return _err


def _to_post(row: dict):
    """monitor_db 的行 → `rumor.Post`。缺的字段给默认值，不让它因为少一个字段就炸。"""
    from .rumor import Post
    return Post(
        mid=str(row.get("mid") or ""),
        uid=str(row.get("uid") or ""),
        name=str(row.get("name") or ""),
        verified_type=int(row.get("verified_type") or -1),
        text=str(row.get("text") or ""),
        raw_time=str(row.get("when_raw") or ""),
        ts=float(row.get("ts") or 0.0),
        reposts=int(row.get("reposts") or 0),
        comments=int(row.get("comments") or 0),
        likes=int(row.get("likes") or 0),
        source=str(row.get("src") or ""),
    )


@dataclass
class Verdict:
    score: float = -1.0
    verdict: str = ""
    stance: str = ""
    risk: float = -1.0
    referents: list[str] = field(default_factory=list)
    todo: list[str] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    why: str = ""

    @property
    def ok(self) -> bool:
        return self.score >= 0

    @property
    def hit(self) -> bool:
        # 早期识别的输出不是「这是谣言」，是「这条需要核查」。
        # 所以命中门槛按「排队的优先级」定，0.55 对应 early.LEVELS 的「高危」。
        return self.score >= 0.55

    def headline(self) -> str:
        if not self.ok:
            return f"早期谣言：{self.why or '测不了'}"
        bits = [f"早期 {self.score:.2f}"]
        if self.stance:
            bits.append(self.stance)
        if self.referents:
            bits.append("可查：" + "、".join(self.referents[:3]))
        return " · ".join(bits)


def _looks_like_claim(text: str) -> bool:
    """先用 claimspot 粗筛。不是断言就不进 early —— 它那套判据对感慨和广告都是噪声。"""
    if _claimspot is None:
        return len(text or "") >= 20
    try:
        c = _claimspot.spot_one(_to_post({"text": text}))
        return bool(c.score >= 0.30 or c.worthy)
    except Exception:
        return len(text or "") >= 20


def check(row: dict, cfg, gate: bool = True) -> Verdict:
    """一条帖的早期谣言判定。row 是 monitor_db 里的行（dict）。"""
    text = str(row.get("text") or "")
    det = _load(cfg)
    if det is None:
        return Verdict(score=-1.0, why=("检测器不可用：" + _err) if _err else "未加载")
    if len(text) < 12:
        return Verdict(score=-1.0, why="太短")
    if gate and not _looks_like_claim(text):
        return Verdict(score=-1.0, why="不是断言")

    try:
        post = _to_post(row)
        v = det.scan([post], slug=str(row.get("topic") or ""),
                     claim=det.claim_of(text), subject="")
    except Exception as e:
        return Verdict(score=-1.0, why=f"{type(e).__name__}: {e}")

    # `Referent` 的字段是 (kind, text, how) —— 不是 value。
    # 猜字段名踩过一次：AttributeError 会在 check() 里被兜成 score=-1，
    # 表现出来是「每条帖都测不了」，看起来像检测器坏了。
    refs = [f"{r.kind}:{r.text}" for r in (getattr(v, "referents", None) or [])][:5]
    facts = []
    for h in (getattr(v, "fact_hits", None) or [])[:3]:
        sid = str(getattr(h, "fact_id", "") or "")
        m = str(getattr(h, "matched", "") or "")
        right = str(getattr(h, "correct", "") or "")
        facts.append(f"{sid}｜原文「{m[:24]}」→ 事实：{right[:40]}")
    todo = [str(x)[:60] for x in (getattr(v, "verify_todo", None) or [])[:3]]
    stance = str(getattr(v, "stance", "") or "")
    prio = float(getattr(v, "priority", 0.0) or 0.0)
    risk = float(getattr(v, "risk", -1.0) or -1.0)

    verdict = {
        "conflicting": "与已核事实冲突",
        "consistent": "与已核事实一致",
        "unverified": "无法对撞",
    }.get(stance, stance or "未定")

    return Verdict(
        score=round(prio, 3), verdict=verdict, stance=stance, risk=round(risk, 3),
        referents=refs, todo=todo, facts=facts,
        why=str(getattr(v, "level", "") or ""),
    )


def note(rows: list[dict], cfg, min_score: float = 0.55, limit: int = 8) -> str:
    """给 L2 的一句话：这一批里有几条需要核查。"""
    hits = []
    for r in rows[:limit]:
        v = check(r, cfg)
        if v.ok and v.score >= min_score:
            hits.append((v.score, str(r.get("text") or "")[:40], v))
    if not hits:
        return ""
    hits.sort(key=lambda x: -x[0])
    top = hits[0][2]
    parts = [f"早期谣言 {top.score:.2f}（{top.verdict}）"]
    if top.referents:
        parts.append("可查：" + "、".join(top.referents[:3]))
    if len(hits) > 1:
        parts.append(f"共 {len(hits)} 条需核查")
    return " · ".join(parts)
