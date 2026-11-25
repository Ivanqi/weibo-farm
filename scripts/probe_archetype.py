"""用 10013 条语料实测泛水军类型学。

三个问题：
1. 四类各占多少？多标签多少？未归类多少？
2. 未归类的那批，行为异常吗（低 CV / 全转发）？
3. 能不能反过来验证：被判成「异常」的号里，有多少本来就是我需要排除的泛水军？

问题 3 是这个类型学的目的 —— 如果「异常」里 90% 都归进了这四类，
那水军检测的误报率就从「看起来很高」变成「其实大部分是已知形态」。
"""
from __future__ import annotations

import json
import re
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import archetype as A

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "corpus"
OUT = CORPUS / "archetype.json"


def ts_of(v) -> float:
    """微博时间 → epoch。三种格式都认。"""
    from datetime import datetime
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v or "").strip()
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).timestamp()
        except ValueError:
            continue
    return 0.0


def norm(text: str) -> str:
    """正文归一化：剥标签、剥 HTML、剥 URL、只留汉字。"""
    s = re.sub(r"#[^#]{1,60}#", "", text or "")
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"https?://\S+", "", s)
    return re.sub(r"[^\u4e00-\u9fa5]", "", s)


def load_accounts() -> dict[str, dict]:
    """uid → {texts, times, cv, repost_ratio}"""
    out = {}
    p = CORPUS / "accounts.jsonl"
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        uid = str(d.get("uid") or "")
        texts = [t for t in (d.get("texts") or []) if isinstance(t, str)]
        times = [ts_of(t) for t in (d.get("times") or [])]
        times = [t for t in times if t > 0]
        cv = 0.0
        if len(times) >= 3:
            s = sorted(times)
            gaps = [b - a for a, b in zip(s, s[1:]) if b > a]
            if len(gaps) >= 2:
                m = st.mean(gaps)
                if m > 0:
                    cv = st.pstdev(gaps) / m
        out[uid] = {"texts": texts, "times": times, "cv": cv, "n": len(texts)}
    return out


def load_verified() -> dict[str, tuple[int, int]]:
    """uid → (verified_type, followers)（从语料帖子 join）"""
    from src.profile import parse_count
    out = {}
    p = CORPUS / "posts.jsonl"
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        uid = str(d.get("uid") or "")
        if uid and uid not in out:
            vt = d.get("verified_type")
            out[uid] = (int(vt) if vt is not None else -1, parse_count(d.get("followers")))
    return out


def overlap_map(accts: dict[str, dict], n: int = 4, min_peers: int = 3):
    """每个账号的 4-gram 里，有多少比例被 >= min_peers 个其他账号用过。"""
    grams: dict[str, set[str]] = {}
    df: Counter = Counter()
    for uid, a in accts.items():
        body = norm("".join(a["texts"]))
        if len(body) < n * 3:
            continue
        gs = {body[i:i + n] for i in range(len(body) - n + 1)}
        grams[uid] = gs
        for g in gs:
            df[g] += 1
    shared = {g for g, c in df.items() if c >= min_peers}
    out = {}
    for uid, gs in grams.items():
        if not gs:
            continue
        hit = len(gs & shared)
        out[uid] = (hit / len(gs), df)
    # 返回 ratio + df（df 用来数「有几个同伴」）
    res = {}
    for uid, (r, d) in out.items():
        gs = grams[uid]
        peers = max((d[g] for g in gs if g in shared), default=0)
        res[uid] = (r, max(0, peers - 1))
    return res


def main() -> None:
    accts = load_accounts()
    verified = load_verified()
    ov = overlap_map(accts)
    print(f"账号 {len(accts)} 个（有 verified_type 的 {len(verified)} 个）\n")

    verdicts: list[A.Verdict] = []
    for uid, a in accts.items():
        r, peers = ov.get(uid, (0.0, 0))
        vt, fo = verified.get(uid, (-1, 0))
        v = A.classify(uid, a["texts"], vt, followers=fo,
                       overlap=r, peers=peers, mean_refs=2.5)  # 均指称暂用占位
        v.hits["_cv"] = [f"{a['cv']:.2f}"]
        v.hits["_n"] = [str(a["n"])]
        v.hits["_fo"] = [str(fo)]
        verdicts.append(v)

    print(A.report(verdicts))
    print()

    # 交叉表：类别 × 低 CV
    print("=" * 74)
    print("异常（CV<1.3）在这些类别里的分布")
    print("=" * 74)
    low = [v for v in verdicts if (cv := float(v.hits["_cv"][0])) > 0 and cv < 1.3]
    base = [v for v in verdicts if float(v.hits["_cv"][0]) > 0]
    print(f"低 CV 账号 {len(low)} 个 / 可算 CV {len(base)} 个（{len(low)/max(1,len(base)):.1%}）\n")

    cnt_low = Counter()
    for v in low:
        if not v.kinds:
            cnt_low["未归类"] += 1
        for k in v.kinds:
            cnt_low[A.ARCHETYPES[k].name] += 1
    print(f"{'类别':<14}{'低CV中':>7}{'全部中':>7}{'低CV占比':>10}")
    for name in ["粉丝打投", "抽卡签到", "机构排期", "通稿转载", "职业自媒体", "未归类"]:
        a = cnt_low.get(name, 0)
        b = sum(1 for v in base if (not v.kinds and name == "未归类")
                or (name != "未归类" and any(A.ARCHETYPES[k].name == name for k in v.kinds)))
        print(f"{name:<14}{a:>7}{b:>7}{a / max(1, b):>9.0%}")

    labelled_low = sum(1 for v in low if v.kinds)
    print(f"\n低 CV 里可归类的 {labelled_low} 个（{labelled_low/max(1,len(low)):.1%}）")
    print(f"低 CV 里未归类的 {len(low)-labelled_low} 个")

    # 未归类中最异常的
    print("\n" + "=" * 74)
    print("未归类 · CV 最低的 15 个（这批才是真正要看的）")
    print("=" * 74)
    unlab = [v for v in verdicts if not v.kinds and float(v.hits["_cv"][0]) > 0]
    unlab.sort(key=lambda v: float(v.hits["_cv"][0]))
    for v in unlab[:15]:
        cv = float(v.hits["_cv"][0])
        n = v.hits["_n"][0]
        print(f"  CV {cv:>5.2f}  {n:>2} 条  uid {v.uid}")

    # 保存
    data = []
    for v in verdicts:
        data.append({
            "uid": v.uid,
            "kinds": sorted(v.kinds),
            "label": v.label,
            "cv": float(v.hits["_cv"][0]),
            "n": int(v.hits["_n"][0]),
            "hits": {k: hh for k, hh in v.hits.items() if not k.startswith("_")},
        })
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
