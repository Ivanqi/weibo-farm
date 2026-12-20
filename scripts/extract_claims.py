"""从辟谣帖里抽断言，把事实库从 8 个事件扩到几百条。

## 为什么需要这个

`data/facts.yaml` 是 `EarlyDetector` 唯一能单独定罪的信号来源（`fact_conflict`
权重 0.55，其余信号最高 0.20）。但它只有 **8 个事件**。

实测后果：`tests/golden.jsonl` 46 条人工谣言里，34 条集中在 `yuan_chengjie_laolai`
一个事件，另外 3 个有正例的事件（九寨沟、贝索斯、王紫璇）**召回 0/8、0/2、0/1**。
早期引擎的成绩不是 73.9%，是「库里有 97%，库里没有 0%」。

而手上已经有 4,338 条辟谣帖（`debunkers` 2,492 + `zyj` 1,846），每条里面都写着
「某说法 + 它是假的」。这是现成的事实库原料，一直没接。

## 抽什么

两条路，因为辟谣帖有两种写法：

    1. 「大V 声称："XXX"」        → `RE_CLAIM` 抽引号里的 XXX
    2. 「【网传"XXX"系误读】」    → `RE_TITLE` 抽方括号里的标题，再剥掉「网传」「系误读」

第一条路是 `src/negation.py` 的 `RE_CLAIM`，已经在用。
第二条路是新加的 —— 政务号和媒体号的标准写法是标题式，没有「声称」这种引述动词。

## 抽出来的东西不能直接当 wrong_patterns

`facts.yaml` 的 `wrong_patterns` 是**正则**，是人工从法条里提炼的（「被执行人 ≠ 失信
被执行人」这种）。自动抽的断言是**字符串**，两者语义不同：

    wrong_patterns  匹配「这句话在说那个错的说法」      → 用于 fact_conflict 定罪
    claim           一个具体的假说法                     → 用于去搜索「谁在传它」

所以这个脚本的输出 **不写进 `facts.yaml`**，而是写成 `claims_auto.jsonl`，
给 `scripts/pair_sources.py --source auto` 用 —— 断言池从 133 条扩到几百条，
`pair_sources` 就能反查出更多传谣帖，那些传谣帖才是标注的原料。

要真正提高 `fact_conflict` 的召回，得等标注出来之后人工从里面提炼
`wrong_patterns` —— 那是下一步，不能自动化。

用法：
    python -m scripts.extract_claims --min-len 8
    python -m scripts.extract_claims --only zyj
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import negation as N  # noqa: E402

OUT = ROOT / "data" / "factlib" / "claims_auto.jsonl"

# 「【网传"XXX"系误读】」「#辟谣# 网传XXX不实」这类标题式
RE_TITLE = re.compile(r"[【\[]([^】\]]{6,90})[】\]]")
RE_TITLE_STRIP = re.compile(
    r"^(?:网传|传闻|谣言|辟谣|求证|真相|关注|提醒|注意|紧急|官方|回应)[:：\s]*")
RE_TAIL_STRIP = re.compile(
    r"(?:系误读|系误传|系谣言|系虚构|为不实信息|为虚假信息|不属实|不实|是假的|"
    r"已辟谣|千万别信|别再传了)[。！？\s]*$")


def _clean(s: str) -> str:
    t = (s or "").strip()
    t = RE_TITLE_STRIP.sub("", t)
    t = RE_TAIL_STRIP.sub("", t)
    t = t.strip(" 　\"'“”「」『』[]【】()（）#＃")
    return t


def _ok(claim: str, min_len: int) -> bool:
    if len(claim) < min_len or len(claim) > 90:
        return False
    # 至少要有一半是汉字 —— 纯数字/英文的多半是编号或链接残渣
    cjk = sum(1 for ch in claim if "\u4e00" <= ch <= "\u9fa5")
    if cjk < len(claim) * 0.5:
        return False
    # 疑问句不是断言（「静脉曲张袜可以当瘦腿神器？」是设问，答案是「不能」）
    if claim.endswith(("？", "?")):
        return False
    # **抽出来的东西本身是辟谣声明** —— 这一条挡掉最多的一类噪声。
    # `RE_CLAIM` 只要前面有「称/说」，辟谣帖里「公司称："纯属虚构，系恶意造谣"」
    # 就会被当成断言抽出来。而它明明是辟谣。
    if N.is_debunk(claim) or N.is_debunk_report(claim) or N.is_refute_post(claim):
        return False
    # 一个句号以内 —— 断言是一个说法，不是一段文章。超过两句的一律丢。
    if claim.count("。") > 1:
        return False
    return True


def from_text(text: str, min_len: int) -> list[tuple[str, str]]:
    """从一条辟谣帖里抽断言，返回 [(claim, how)]。"""
    out: list[tuple[str, str]] = []
    body = N.RE_CHAIN_TAIL.sub("", (text or "")[:500])

    # 路一：引述动词 + 引号
    for m in N.RE_CLAIM.finditer(body):
        c = _clean(m.group(1))
        if _ok(c, min_len):
            out.append((c, "claim"))

    # 路二：标题式
    for m in RE_TITLE.finditer(body):
        c = _clean(m.group(1))
        if not _ok(c, min_len):
            continue
        out.append((c, "title"))

    return out


def load_posts(paths: list[Path]) -> list[dict]:
    rows: list[dict] = []
    for p in paths:
        if not p.exists():
            print(f"[skip] {p} 不存在")
            continue
        n = 0
        with p.open(encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                text = r.get("text") or ""
                if not text:
                    continue
                # 只留确实在辟的帖 —— 预告、榜单、纯转发没有断言
                if not (N.is_debunk(text) or N.is_debunk_report(text)
                        or N.is_refute_post(text)):
                    continue
                rows.append(r)
                n += 1
        print(f"[load] {p.name}: {n:,} 条判为辟谣")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["all", "debunkers", "zyj"], default="all")
    ap.add_argument("--min-len", type=int, default=8)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    paths: list[Path] = []
    if args.only in ("all", "debunkers"):
        paths.append(ROOT / "data" / "debunkers" / "posts.jsonl")
    if args.only in ("all", "zyj"):
        paths.append(ROOT / "data" / "zyj" / "posts.jsonl")

    posts = load_posts(paths)
    print(f"辟谣帖合计 {len(posts):,}")

    seen: set[str] = set()
    out: list[dict] = []
    how_stat = {"claim": 0, "title": 0}
    for r in posts:
        for claim, how in from_text(r.get("text") or "", args.min_len):
            k = claim[:24]
            if k in seen:
                continue
            seen.add(k)
            how_stat[how] += 1
            out.append({
                "claim": claim,
                "src": "auto",
                "how": how,
                "id": str(r.get("mid") or ""),
                "uid": str(r.get("src_uid") or r.get("uid") or ""),
                "name": r.get("src_name") or r.get("name") or "",
                "when": r.get("when") or r.get("created_at") or "",
                "url": f"{E.base.m}/detail/{r.get('mid')}",
            })

    out.sort(key=lambda x: -len(x["claim"]))
    p = Path(args.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"\n=== 结果 ===")
    print(f"辟谣帖 {len(posts):,} → 断言 {len(out):,} 条（引述式 {how_stat['claim']} · 标题式 {how_stat['title']}）")
    if out:
        lens = sorted(len(r["claim"]) for r in out)
        print(f"长度 中位 {lens[len(lens)//2]} · p90 {lens[int(len(lens)*0.9)]} · max {lens[-1]}")
        print("\n样例：")
        for r in out[:6]:
            print(f"  [{r['how']:5}] {r['claim'][:70]}")
    print(f"→ {p}")


if __name__ == "__main__":
    main()
