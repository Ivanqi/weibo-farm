"""568 个标注样本上的第二组实验：粉丝数 baseline + 编号后缀特征。

## 要回答

1. 单看「粉丝数」这一个数，最优阈值能拿到多少准确率？（复现 98.84% 的来源）
2. 「正文末尾的随机编号」这个特征，两组命中率差多少？
3. 两者组合，能不能把类型学漏掉的 218 个水军捞回来？

## 为什么值得做

第一组实验发现水军 79.6% 归不进任何正常类别。如果「编号后缀」能在其中命中一大半，
那它就是一个**新的、单条帖子就能判的**信号 —— 不需要样本量，不需要正例训练，不需要图。
"""
from __future__ import annotations

import ast
import csv
import io
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import archetype as A
from src.profile import parse_count

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "botset" / "weibo_dataset.csv"

# 末尾的随机码：字母+数字（xcvb987 / b2 / i7），中文字后面接的也算（如意i7）
RE_CODE = re.compile(r"[a-zA-Z]{1,6}\d{1,3}\s*$")
# 纯数字结尾（饶美123）—— 太宽，只在中文字后接 2~4 位数字时算
RE_CODE_NUM = re.compile(r"[\u4e00-\u9fa5]{2,}\d{2,4}\s*$")
# SEO 垃圾：把「买粉/涨粉」硬塞进正文
RE_SEO = re.compile(r"(买粉|买粉丝|涨粉|买赞|刷粉|加粉|粉丝购买|微博买)")


def load() -> list[dict]:
    raw = SRC.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw)))
    out = []
    for r in rows:
        try:
            weibos = ast.literal_eval(r.get("n_weibos") or "[]")
        except (ValueError, SyntaxError):
            weibos = []
        if not isinstance(weibos, list):
            weibos = []
        out.append({
            "uid": str(r.get("uid") or "").strip(),
            "label": int(r.get("label") or 0),
            "weibos": [str(w) for w in weibos if isinstance(w, str)],
            "follow": parse_count(r.get("follow_count")),
            "followers": parse_count(r.get("followers_count")),
            "vtype": parse_count(r.get("verified_type")),
        })
    return out


def rate(data: list[dict], fn) -> tuple[float, float]:
    bots = [d for d in data if d["label"] == 1]
    humans = [d for d in data if d["label"] == 0]
    b = sum(1 for d in bots if fn(d)) / max(1, len(bots))
    h = sum(1 for d in humans if fn(d)) / max(1, len(humans))
    return b, h


def code_hit(d: dict) -> bool:
    """至少 2 条正文末尾带随机码。"""
    n = sum(1 for w in d["weibos"] if RE_CODE.search(w) or RE_CODE_NUM.search(w))
    return n >= 2


def main() -> None:
    data = load()
    bots = [d for d in data if d["label"] == 1]
    humans = [d for d in data if d["label"] == 0]
    print(f"样本 {len(data)}：水军 {len(bots)} / 真人 {len(humans)}\n")

    # ── 一、粉丝数单特征 baseline ─────────────────────────────
    print("=" * 78)
    print("一、单看粉丝数：最优阈值能到多少")
    print("=" * 78)
    best = None
    for th in (100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000,
               100000, 200000, 500000, 1000000, 2000000, 5000000):
        tp = sum(1 for d in bots if d["followers"] < th)      # 判水军
        fn = len(bots) - tp
        fp = sum(1 for d in humans if d["followers"] < th)    # 误伤
        tn = len(humans) - fp
        acc = (tp + tn) / len(data)
        prec = tp / max(1, tp + fp)
        rec = tp / max(1, tp + fn)
        f1 = 2 * prec * rec / max(1e-9, prec + rec)
        mark = ""
        if best is None or acc > best[1]:
            best = (th, acc, prec, rec, f1)
            mark = "  ←"
        print(f"  粉丝<{th:>8}  准确 {acc:.3f}  精确 {prec:.3f}  召回 {rec:.3f}  F1 {f1:.3f}{mark}")
    print(f"\n最优阈值 粉丝<{best[0]}：准确率 {best[1]:.3f} / 精确 {best[2]:.3f} / 召回 {best[3]:.3f} / F1 {best[4]:.3f}")
    print(f"（这就是 98.84% 的来源 —— 一个数字）")

    # ── 二、编号后缀 ─────────────────────────────────────────
    print("\n" + "=" * 78)
    print("二、正文末尾随机编号（≥2 条）")
    print("=" * 78)
    b, h = rate(data, code_hit)
    print(f"  水军命中 {b:.1%}   真人命中 {h:.1%}   差 {b-h:+.1%}")

    # 单条也算
    def code_any(d):
        return any(RE_CODE.search(w) or RE_CODE_NUM.search(w) for w in d["weibos"])
    b2, h2 = rate(data, code_any)
    print(f"  单条即算：水军 {b2:.1%}   真人 {h2:.1%}   差 {b2-h2:+.1%}")

    # ── 三、SEO 垃圾词 ───────────────────────────────────────
    print("\n" + "=" * 78)
    print("三、正文含「买粉/涨粉/买赞」类词")
    print("=" * 78)
    b, h = rate(data, lambda d: any(RE_SEO.search(w) for w in d["weibos"]))
    print(f"  水军命中 {b:.1%}   真人命中 {h:.1%}   差 {b-h:+.1%}")

    # ── 四、组合：粉丝 + 编号 + 类型学 ────────────────────────
    print("\n" + "=" * 78)
    print("四、三件组合")
    print("=" * 78)

    def combo(d):
        v = A.classify(d["uid"], d["weibos"], d["vtype"], followers=d["followers"])
        return code_any(d) or (d["followers"] < best[0]) or bool(v.kinds) is False and False
    # 明确三种策略
    def s_fan_only(d):
        return d["followers"] < best[0]
    def s_fan_or_code(d):
        return d["followers"] < best[0] or code_any(d)
    def s_fan_or_code_or_unlab(d):
        v = A.classify(d["uid"], d["weibos"], d["vtype"], followers=d["followers"])
        return d["followers"] < best[0] or code_any(d) or (not v.kinds and d["followers"] < 100000)

    for name, fn in [("粉丝数", s_fan_only), ("粉丝 或 编号", s_fan_or_code),
                     ("粉丝 或 编号 或 (未归类 且 粉丝<10万)", s_fan_or_code_or_unlab)]:
        tp = sum(1 for d in bots if fn(d))
        fp = sum(1 for d in humans if fn(d))
        tn = len(humans) - fp
        acc = (tp + tn) / len(data)
        prec = tp / max(1, tp + fp)
        rec = tp / len(bots)
        f1 = 2 * prec * rec / max(1e-9, prec + rec)
        print(f"  {name:<34} 准确 {acc:.3f} 精确 {prec:.3f} 召回 {rec:.3f} F1 {f1:.3f}"
              f"（误伤 {fp}）")

    # ── 五、编号命中的水军长什么样 ────────────────────────────
    print("\n" + "=" * 78)
    print("五、编号命中但类型学未归类的（真正新增的检出）")
    print("=" * 78)
    n = 0
    for d in bots:
        v = A.classify(d["uid"], d["weibos"], d["vtype"], followers=d["followers"])
        if v.kinds or not code_any(d):
            continue
        n += 1
        if n > 6:
            continue
        print(f"\nuid {d['uid']} · 粉丝 {d['followers']} · 关注 {d['follow']}")
        for w in d["weibos"][:3]:
            print(f"    · {w[:78]}")
    print(f"\n共 {n} 个（类型学漏掉、编号捞回来的）")

    # 真人侧误伤
    print("\n" + "-" * 78)
    print("真人侧被编号误伤的：")
    m = 0
    for d in humans:
        if code_any(d):
            m += 1
            if m <= 5:
                print(f"  uid {d['uid']} 粉丝 {d['followers']}：{d['weibos'][0][:60]}")
    print(f"  共 {m} 个")


if __name__ == "__main__":
    main()
