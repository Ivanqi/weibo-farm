"""重出前后对比报告：12 张 buzz 卡的数字变化 + 基线换版带来的判读变化。

背景（2026-12-06）：`followers` 解析修好后，`bigv_share` 基线从 p90=0.071 变成 0.429；
旧卡上「大V 率 0 / 偏高」这类判读因此全都偏了。`scripts/regen_buzz.py` 重出历史卡，
这个脚本负责把「重出前 vs 重出后」摆到一张表里，避免又是靠记忆判断。

用法：
    python -m scripts.regen_report                    # 看当前进度（未跑完的标「待重出」）
    python -m scripts.regen_report --out article/reports/regen-20261206.md
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LOG = ROOT / "data" / "daemons" / "regen_buzz.log"
BASE = ROOT / "data" / "vet" / "baseline_words.json"
EVID = ROOT / "article" / "evidence"

# 旧基线（2026-12-02 那版，`bigv_share` 因 int("8万") 全 0 而得名存实亡）
OLD = {
    "n_posts": (27, 99, 381),
    "small_share": (0.10, 0.50, 0.78),
    "bigv_share": (0.0, 0.0, 0.071),
    "zero_share": (0.42, 0.71, 0.85),
    "dup_share": (0.0, 0.17, 0.61),
}

RE_SUBJ = re.compile(r"^\[(\d+)/(\d+)\]\s+(.+?)\s{2,}", re.M)
RE_CONCL = re.compile(r"^-\s*\*\*([^*]{2,40})\*\*", re.M)
RE_SAMPLE = re.compile(r"样本口径[：:]\s*([^\n]{0,80})")
RE_ACCT = re.compile(r"账号结构[：:]\s*([^\n]{0,100})")
RE_DUP = re.compile(r"同稿[^\n]{0,60}?(\d+)\s*组")
# 卡里的写法是「粉丝 <500 的号占 **21%**」「≥5 万的号占 **59%**」「零赞占 **32%**」，
# 不是「小号 21%」——第一版三个正则全落空（2026-12-06 实测）。
RE_SMALL = re.compile(r"<\s*500[^\d]{0,10}(\d+)%")
RE_BIGV = re.compile(r"(?:≥\s*5\s*万|>=\s*50000)[^\d]{0,10}(\d+)%")
RE_ZERO = re.compile(r"零赞[^\d]{0,10}(\d+)%")
RE_NPOSTS = re.compile(r"样本口径[：:]\s*近\s*\d+\s*天\s*(\d+)\s*条")


def jobs() -> list[tuple[int, int, str]]:
    if not LOG.exists():
        return []
    seen, out = set(), []
    for i, n, s in RE_SUBJ.findall(LOG.read_text(encoding="utf-8", errors="ignore")):
        s = s.strip()
        if s in seen:
            continue
        seen.add(s)
        out.append((int(i), int(n), s))
    return out


def card_of(subj: str) -> pathlib.Path | None:
    cands = [p for p in EVID.rglob("buzz-*.md") if p.stem[len("buzz-"):] == subj]
    if not cands:
        return None
    return max(cands, key=lambda p: p.stat().st_mtime)


def band(v: float | None, p10: float, p50: float, p90: float) -> str:
    if v is None:
        return "—"
    if v <= p10:
        return "偏低"
    if v >= p90:
        return "偏高"
    return "常态"


def parse(p: pathlib.Path) -> dict:
    body = p.read_text(encoding="utf-8", errors="ignore")
    m = RE_CONCL.search(body)
    n = RE_NPOSTS.search(body)
    small = RE_SMALL.search(body)
    bigv = RE_BIGV.search(body)
    zero = RE_ZERO.search(body)
    dup = RE_DUP.search(body)
    return {
        "path": p,
        "mtime": dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%m-%d %H:%M"),
        "concl": (m.group(1).strip() if m else "")[:28],
        "n_posts": int(n.group(1)) if n else None,
        "small": int(small.group(1)) if small else None,
        "bigv": int(bigv.group(1)) if bigv else None,
        "zero": int(zero.group(1)) if zero else None,
        "dup": int(dup.group(1)) if dup else None,
        "has_family": "事件族" in body,
        "has_causal": "因果账本" in body,
        "has_progress": "事件进展" in body,
        "chars": len(body),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="重出前后对比报告")
    ap.add_argument("--out", default="", help="写到哪个 markdown（默认只打印）")
    a = ap.parse_args()

    new = json.loads(BASE.read_text(encoding="utf-8")) if BASE.exists() else {}
    nb = (new.get("bands") or {})
    rows, done, total = [], 0, 0
    for i, n, subj in jobs():
        total = max(total, n)
        p = card_of(subj)
        if p is None:
            rows.append({"i": i, "n": n, "subj": subj, "state": "待重出"})
            continue
        done += 1
        d = parse(p)
        d.update({"i": i, "n": n, "subj": subj, "state": "已重出"})
        rows.append(d)

    L: list[str] = []
    L.append("# buzz 卡重出对比报告")
    L.append("")
    L.append("生成时间：%s · 进度：**%d / %d 张已重出**" % (
        dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
        done, total or len(rows)))
    L.append("")
    L.append("## 一、每张卡现在的数字")
    L.append("")
    L.append("| # | 词条 | 状态 | 结论 | 帖 | 小号 | 大V | 零赞 | 同稿 | 段（族/因果/进展） |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        if r["state"] == "待重出":
            L.append("| %d | %s | 待重出 | — | — | — | — | — | — | — |" % (r["i"], r["subj"]))
            continue
        seg = "%s/%s/%s" % ("✓" if r["has_family"] else "—",
                            "✓" if r["has_causal"] else "—",
                            "✓" if r["has_progress"] else "—")
        L.append("| %d | %s | %s | %s | %s | %s%% | %s%% | %s%% | %s | %s |" % (
            r["i"], r["subj"][:22], r["mtime"], r["concl"] or "—",
            r["n_posts"] if r["n_posts"] is not None else "—",
            r["small"] if r["small"] is not None else "—",
            r["bigv"] if r["bigv"] is not None else "—",
            r["zero"] if r["zero"] is not None else "—",
            r["dup"] if r["dup"] is not None else "—", seg))

    L.append("")
    L.append("## 二、基线换版：同一张卡，两种判读")
    L.append("")
    L.append("旧基线的大V率是 `int(\"8万\")` 解析失败后的假象（全 0），新基线才是真的。")
    L.append("")
    L.append("| 指标 | 旧 p10/p50/p90 | 新 p10/p50/p90 | 变化 |")
    L.append("|---|---|---|---|")
    for m, old in OLD.items():
        b = nb.get(m) or {}
        nv = (b.get("p10"), b.get("p50"), b.get("p90"))
        L.append("| %s | %s | %s | %s |" % (
            m, "/".join(str(x) for x in old),
            "/".join(str(round(x, 3)) if isinstance(x, (int, float)) else "—" for x in nv),
            "大V 上界 %s → %s" % (old[2], round(nv[2], 3) if isinstance(nv[2], (int, float)) else "—")
            if m == "bigv_share" else ""))

    L.append("")
    L.append("## 三、判读会不会翻（按两种基线各算一次）")
    L.append("")
    L.append("| 词条 | 大V 率 | 旧判读 | 新判读 | 是否翻 |")
    L.append("|---|---|---|---|---|")
    for r in rows:
        if r["state"] == "待重出" or r.get("bigv") is None:
            continue
        v = r["bigv"] / 100.0
        o = band(v, *OLD["bigv_share"])
        b = nb.get("bigv_share") or {}
        n_ = band(v, b.get("p10", 0), b.get("p50", 0), b.get("p90", 1))
        L.append("| %s | %s%% | %s | %s | %s |" % (
            r["subj"][:22], r["bigv"], o, n_, "**翻**" if o != n_ else "—"))

    out = "\n".join(L) + "\n"
    print(out)
    if a.out:
        p = ROOT / a.out
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(out, encoding="utf-8")
        print("→ %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
