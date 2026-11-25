"""一次性补丁：cascade 窄化（A） + 配额 0.40（B） + monitor 卸掉核验/出卡（C）。

跑完即可删。所有替换都断言命中，避免「静默什么都没改」（R 系列事故里最常见的一种）。
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def patch(rel, pairs):
    p = ROOT / rel
    s = p.read_text(encoding="utf-8")
    for old, new in pairs:
        assert old in s, f"{rel}: 找不到锚点 {old[:60]!r}"
        s = s.replace(old, new, 1)
    p.write_text(s, encoding="utf-8")
    print(f"ok {rel}")


# --- A. cascade 只采发布 <=6h 的帖 -------------------------------------------------
patch("scripts/cascade_watch.py", [
    ('''def _due(db, window_h: float, min_heat: int, gap_s: float, n: int,
         young_h: float = 3.0, min_heat_fresh: int = 3,
         fresh_share: float = 0.7) -> list[dict]:''',
     '''def _due(db, window_h: float, min_heat: int, gap_s: float, n: int,
         young_h: float = 3.0, min_heat_fresh: int = 3,
         fresh_share: float = 0.7, max_age_h: float = 6.0) -> list[dict]:'''),
    ('''        age = _pub_age_h(r, now)
        heat = (int(r.get("reposts") or 0) + int(r.get("comments") or 0)''',
     '''        age = _pub_age_h(r, now)
        # 只采真级联：发布超过 max_age_h 的帖不进序列。
        # 实测（2026-11-25）发布→首次采样中位 22.6 小时，采到的全是老帖尾巴，
        # Hawkes 拟合只能给 n=1.00 的边界解、且 MAE 2.007 输给线性外推 0.969。
        if max_age_h > 0 and age > max_age_h:
            continue
        heat = (int(r.get("reposts") or 0) + int(r.get("comments") or 0)'''),
])

# --- B. 总配额 0.35 -> 0.40 -------------------------------------------------------
patch("src/ratelimit.py", [
    ('TOTAL_QPS = float(os.environ.get("WF_QPS", "0.35"))',
     '# 2026-11-25 由 0.35 抬到 0.40：七个常驻 + 证据卡补料同时跑时，monitor 排队\n'
     '# 占一轮 60~80%（实测 15.3 秒/请求）。0.40 是「再高就该怀疑风控」的界线。\n'
     'TOTAL_QPS = float(os.environ.get("WF_QPS", "0.40"))'),
])

# --- C. monitor 卸掉「账号核验」与「证据卡」 --------------------------------------
patch("scripts/monitor.py", [
    ('VET_ENABLED = os.environ.get("VET_ENABLED", "1") not in ("0", "false", "")',
     '# 核验与出卡已移到独立进程（scripts/cards_watch.py）：它们要几十个请求，\n'
     '# 塞在 monitor 主循环里会把一轮拖长、还要和采集抢令牌。这里默认关。\n'
     'VET_ENABLED = os.environ.get("VET_ENABLED", "0") not in ("0", "false", "")'),
    ('if os.environ.get("EVIDENCE_AUTO", "1") not in ("0", "false", ""):',
     'if os.environ.get("EVIDENCE_AUTO", "0") not in ("0", "false", ""):'),
])
print("done")
