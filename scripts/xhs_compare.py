"""微博 vs 小红书：同一主体在两边各有多少人在说（第 3 步：站外对照）。

**为什么需要它**：只看微博，"很多人聊却没上热搜"无法区分「平台压了」和「我们没看见」。
需要一个**独立来源**做分母。小红书是现成的第二来源（链路已通，登录态在
`tools/chrome-xhs` profile 里）。

**它不是精度工具，是数量级工具。** 小红书 `--count` 只数搜索结果页第一屏卡片
（滚两屏 ≈ 上限 30 张），所以：
  · 微博 40 帖 / 小红书 30 卡片 —— 这两个数的**单位不同**（帖 vs 笔记卡片），
    只能比数量级，不能算比例意义下的"覆盖率"。
  · 小红书搜索是**关键词全文匹配**，不是事件聚类；一个词搜不到不代表没人发。

判读只能用三档：微博更多 / 两边相当 / 小红书更多（后两档才是「可能被压」的候选）。

用法：
    python -m scripts.xhs_compare 拼豆 木薯 昆仑山
    python -m scripts.xhs_compare --days 3 --from-offlist 12     # 直接读榜外榜 JSON
    python -m scripts.xhs_compare 拼豆 --write                   # 落 data/xhs/compare-<day>.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

NODE = os.environ.get("XHS_NODE") or r"D:\代码\talk\tools\node\node-v20.18.1-win-x64\node.exe"
MJS = Path(r"D:\代码\talk\tools\xhs\xhs_notes.mjs")
OUT_DIR = ROOT / "data" / "xhs"
RE_COUNT = re.compile(r"^COUNT\t(\{.*\})\s*$")


def wb_count(db, term: str, days: float) -> dict:
    """微博侧：近 N 天帖量（hot_posts + posts，按正文包含该词）。"""
    cut = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(days=days)
    out = {}
    for name in ("hot_posts", "posts"):
        coll = db.client["monitor"][name]
        n = coll.count_documents({"text": {"$regex": re.escape(term)}, "ts": {"$gte": cut.timestamp()}}
                                 if name == "hot_posts" else
                                 {"text": {"$regex": re.escape(term)}})
        out[name] = int(n)
    out["total"] = out["hot_posts"] + out["posts"]
    return out


def xhs_count(terms: list[str], timeout: float = 60.0) -> dict:
    """小红书侧：每个词一张搜索结果页，数卡片（不打开详情）。"""
    cmd = [NODE, str(MJS), "--count", "--per", "1",
           "--out", str(OUT_DIR / "_compare_count.jsonl")]
    for t in terms:
        cmd += ["--kw", t]
    env = dict(os.environ, PATH=str(Path(NODE).parent) + os.pathsep + os.environ.get("PATH", ""))
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout * len(terms) + 60, env=env)
    out: dict[str, dict] = {}
    for line in (p.stdout or "").splitlines():
        m = RE_COUNT.match(line.strip())
        if m:
            d = json.loads(m.group(1))
            out[d["kw"]] = d
    if p.returncode != 0 and not out:
        print("小红书取数失败：%s" % (p.stderr or "")[-300:], file=sys.stderr)
    return out


def verdict(wb: int, xhs: int, wall: bool) -> tuple[str, str]:
    """只给二值判读（2026-12-10 实测：小红书搜索页在登录态下也只渲染 30 张卡片，
    滚动不加载更多 —— 存量指标恒为 30，没有分辨力，不能拿来算比例或判「被压」）。

    因此这里只回答一个问题：**小红书有没有人发这个词**。
    「有」说明该事件不是微博特有；「无」才是值得查的信号（可能是微博独有，
    也可能是两个平台叫法不同）。
    """
    if wall:
        return "取不到", "搜索页被登录墙挡住（先扫码）"
    if xhs == 0:
        return "小红书无", ("小红书零结果 —— 要么真是微博特有，要么这个词在小红书叫别的名")
    return "两边都有", "两边都有人发（卡片数不可比，别用来看量级）"


def main() -> int:
    ap = argparse.ArgumentParser(description="微博 vs 小红书 同主体对照")
    ap.add_argument("terms", nargs="*", help="要对照的主体（如 拼豆 木薯）")
    ap.add_argument("--days", type=float, default=3.0, help="微博侧时间窗（天）")
    ap.add_argument("--from-offlist", type=int, default=0,
                    help="读最近一次榜外榜 JSON 的前 N 个事件当主体")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    terms = list(a.terms)
    if a.from_offlist:
        files = sorted(OUT_DIR.parent.glob("**/offlist-*.json"))
        files = [f for f in files if f.parent.name == "_out"] or files
        if not files:
            print("没有找到榜外榜 JSON（先跑 scripts.discover_offlist --json）", file=sys.stderr)
            return 2
        latest = max(files, key=lambda p: p.stat().st_mtime)
        rows = json.loads(latest.read_text(encoding="utf-8")).get("rows", [])
        rows = [r for r in rows if r.get("kind") == "事件"]
        terms += [r["term"] for r in rows[:a.from_offlist] if r["term"] not in terms]
        print("（从 %s 取 %d 个事件）" % (latest.name, len(terms)))

    if not terms:
        print("给几个主体，或用 --from-offlist N", file=sys.stderr)
        return 2

    db = MongoStore(default_uri(), default_db())
    xs = xhs_count(terms)

    print("\n%-16s %6s %6s %-10s %s"
          % ("主体", "微博帖", "小红书", "判读", "说明"))
    print("（小红书列只表示「有没有结果」，卡片数不可比 —— 见 verdict() 注释）")
    rows = []
    for t in terms:
        w = wb_count(db, t, a.days)
        x = xs.get(t) or {}
        v, why = verdict(w["total"], int(x.get("cards") or 0), bool(x.get("wall")))
        rows.append({"term": t, "wb": w["total"], "xhs": int(x.get("cards") or 0),
                     "verdict": v, "why": why})
        _xc = int(x.get("cards") or 0)
        print("%-16s %6d %6s %-10s %s" % (t[:16], w["total"],
                                          ("有" if _xc else "无"), v, why))

    print("\n口径：微博 = 近 %.0f 天正文含该词的帖数（hot_posts + posts）；"
          "小红书 = 搜索结果页滚两屏的卡片数（上限 30）。" % a.days)
    print("两个数**单位不同**（帖 vs 笔记卡片），只能比数量级；「小红书更多」才是"
          "「可能被压」的候选，不是结论。")

    if a.write:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        p = OUT_DIR / ("compare-%s.json" % dt.datetime.now().strftime("%Y%m%d"))
        p.write_text(json.dumps({"days": a.days, "rows": rows},
                                ensure_ascii=False, indent=1), encoding="utf-8")
        print("\n落盘：%s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
