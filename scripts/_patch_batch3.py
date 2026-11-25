"""把 cohort.batch_signal 接进 det_spam 的 judge/detail（一次性补丁）。

为什么放在「无阵型/痕迹很弱」才升级：批次投放与阵型是互斥的两种形态——
阵型要「多个号共推同一组商业话题」，批次要「一批号发同一份稿」。
同时命中时说明已经够确信了，不该互相覆盖。
"""
import pathlib
import sys

P = pathlib.Path("src/det_spam.py")
s = P.read_text(encoding="utf-8")


def rep(old: str, new: str, why: str) -> None:
    global s
    if old not in s:
        print(f"[FAIL] 找不到锚点：{why}")
        sys.exit(1)
    s = s.replace(old, new, 1)
    print(f"[ok] {why}")


# 1) Verdict 加字段
rep("""    coord: dict = field(default_factory=dict)""",
    """    coord: dict = field(default_factory=dict)
    batch: dict = field(default_factory=dict)""",
    "Verdict 加 batch 字段")

# 2) detail 输出 batch
rep("""            "coordination": {""",
    """            "batch": {
                "hit": bool(self.batch.get("hit")),
                "hit_by": self.batch.get("hit_by", ""),
                "verdict": self.batch.get("verdict", ""),
                "coverage": self.batch.get("coverage", 0.0),
                "segments": (self.batch.get("segments") or [])[:3],
                "dup_accounts": self.batch.get("dup_accounts", 0),
                "dup_share": self.batch.get("dup_share", 0.0),
                "dup_groups": (self.batch.get("dup_groups") or [])[:2],
                "batch_names": (self.batch.get("batch_names") or [])[:8],
                "kinds": self.batch.get("kinds") or {},
            },
            "coordination": {""",
    "detail 输出 batch")

# 3) judge 里算 batch 并参与结论
rep("""    v_coord = coordination(posts)""",
    """    v_coord = coordination(posts)
    # 批次投放：追「生成器 + 买号批次」，不追身份 —— 这是唯一在对方
    # 每年换一批号之后仍然成立的那一层（连号段 + 跨号同源文案 + 零粉号）。
    bt: dict = {}
    try:
        from . import cohort as _C
        bt = _C.batch_signal(rows)
    except Exception:                                 # noqa: BLE001
        bt = {}""",
    "judge 里算 batch")

rep("""    if cross_signal(coord)[2] and v in ("无阵型", "痕迹很弱"):
        v = "疑似跨帖号协同"
        best = max(best, 0.45)""",
    """    if cross_signal(coord)[2] and v in ("无阵型", "痕迹很弱"):
        v = "疑似跨帖号协同"
        best = max(best, 0.45)
    if bt.get("hit") and v in ("无阵型", "痕迹很弱"):
        v = "疑似批次投放"
        best = max(best, 0.50)""",
    "judge 结论加批次投放")

rep("""                   coord=coord)""",
    """                   coord=coord, batch=bt)""",
    "Verdict 带上 batch")

P.write_text(s, encoding="utf-8")
print("done")
