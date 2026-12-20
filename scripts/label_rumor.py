"""谣言判据的人工验证：逐条判断「这簇是不是一条可核查的说法在没有出处在传」。

为什么要标这个（2026-12-07）：
    议题线上「未核实说法」命中率 12.6%~27%，远高于设计区间 5~12%。我先后试过三个
    假设，全部被数据否掉：断言级去重（比例纹丝不动）、同稿闸门（命中清零）、
    可核查信号闸门（65→60）。最后一个抽了 30 条人工看，只有 2 条含可核查信号，
    但那份抽样是按 spread 排的前 30——**不能代表全体**。
    所以这里做一件最朴素的事：抽一批、人判、算 P。判完才允许动阈值（R5）。

判的是什么（口径）：
    1 = 这簇里确实有一条**可核查的说法**（时间/金额/机构/事件，能被证实或证伪），
        并且它在被**多个不同的人**各自表述或转述；
    0 = 不是。典型形态：新闻通稿（照抄媒体）、广告带货（价格/优惠券）、
        日记/情绪（我月经来了、感恩日记）、招募交易（代送/互换/接单）、
        游戏机制说明、以及「同一句话被转发链刷了很多次但没人独立说过」；
    s = 这条我判断不了（缺上下文，留在未标）；
    u = 撤销上一条；q = 保存退出。

用法：
    python -m scripts.label_rumor --build 30     # 生成 30 条任务（写 data/rumor/tasks.tsv）
    python -m scripts.label_rumor                # 交互标注（每 5 条落盘一次）
    python -m scripts.label_rumor --stat         # 看进度与 1 的比例 + 区间判断
    python -m scripts.label_rumor --show 1       # 只看第 1 条长什么样（不落盘）
"""

from __future__ import annotations
from src.endpoints import E

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "data" / "rumor" / "tasks.tsv"
LABELS = ROOT / "data" / "rumor" / "labels.jsonl"
DAYS = ("20261206", "20261207")
MIN_SPREAD = 8

FIELDS = ("idx", "day", "topic", "spread", "posts", "center", "material", "claim", "mids")
HEADER = "\t".join(FIELDS)


def _key(day: str, topic: str, claim: str) -> str:
    h = hashlib.sha1(("%s|%s|%s" % (day, topic, claim[:80])).encode("utf-8")).hexdigest()
    return h[:12]


def _db():
    from src.mongo_store import MongoStore, default_db, default_uri

    return MongoStore(default_uri(), default_db()).client


def collect(n: int = 30) -> list[dict]:
    """从库里的判定明细抽任务：只取「未核实说法」的命中簇，按 spread 分层取（不是全取头部）。"""
    db = _db()
    rows: list[dict] = []
    seen: set[str] = set()          # 同一簇会在多轮/多议题的行里重复出现，必须按断言去重
    for day in DAYS:
        for r in db["rumor"][day].find({"module": "rumor"}):
            if "未核实说法" not in str(r.get("verdict") or ""):
                continue
            for cl in (r.get("detail") or {}).get("clusters") or []:
                sp = int(cl.get("spread") or 0)
                if sp < MIN_SPREAD:
                    continue
                claim = " ".join(str(cl.get("claim") or "").split())
                if not claim or claim[:60] in seen:
                    continue
                seen.add(claim[:60])
                rows.append(
                    {
                        "day": day,
                        "topic": str(r.get("topic") or ""),
                        "spread": sp,
                        "posts": int(cl.get("posts") or 0),
                        "center": round(float(cl.get("center") or 0), 2),
                        "material": int(cl.get("material") or 0),
                        "claim": claim,
                        "mids": list(cl.get("mids") or [])[:3],
                    }
                )
    # 分层：先每个议题取前 2（保证覆盖多个议题），再用余下的按 spread 补齐。
    # 只按 spread 排头取会得到「全是游戏交易簇」的一批 —— 那样算出的 P 只代表那一类。
    by_topic: dict[str, list[dict]] = {}
    for r in rows:
        by_topic.setdefault(r["topic"], []).append(r)
    picked: list[dict] = []
    for t, lst in by_topic.items():
        lst.sort(key=lambda x: -x["spread"])
        picked.extend(lst[:] if False else lst[:2])
    taken = {id(x) for x in picked}
    rest = sorted([r for r in rows if id(r) not in taken], key=lambda x: -x["spread"])
    picked.extend(rest[: max(0, n - len(picked))])
    if len(picked) > n:                      # 议题多时按 spread 截断，保证仍是 30 条
        picked.sort(key=lambda x: -x["spread"])
        picked = picked[:n]
    for i, r in enumerate(picked, 1):
        r["idx"] = i
    return picked


def build(n: int = 30) -> int:
    picked = collect(n)
    TASKS.parent.mkdir(parents=True, exist_ok=True)
    with TASKS.open("w", encoding="utf-8", newline="") as fh:
        fh.write(HEADER + "\n")
        for r in picked:
            fh.write(
                "\t".join(
                    [
                        str(r["idx"]),
                        r["day"],
                        r["topic"],
                        str(r["spread"]),
                        str(r["posts"]),
                        "%.2f" % r["center"],
                        str(r["material"]),
                        r["claim"],
                        ",".join(r["mids"]),
                    ]
                )
                + "\n"
            )
    print("写入 %s（%d 条）" % (TASKS, len(picked)))
    print("提示：spread 是「不同账号数」，material 是「给了出处/材料的帖数」")
    return len(picked)


def load_tasks() -> list[dict]:
    if not TASKS.exists():
        return []
    lines = TASKS.read_text(encoding="utf-8").splitlines()
    if not lines:
        return []
    out = []
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) < len(FIELDS):
            continue
        d = dict(zip(FIELDS, parts))
        d["idx"] = int(d["idx"])
        d["spread"] = int(d["spread"])
        d["posts"] = int(d["posts"])
        d["material"] = int(d["material"])
        d["mids"] = [m for m in (d.get("mids") or "").split(",") if m]
        out.append(d)
    return out


def load_labels() -> dict[str, dict]:
    got: dict[str, dict] = {}
    if not LABELS.exists():
        return got
    for line in LABELS.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if d.get("key"):
            got[d["key"]] = d
    return got


def _append(rec: dict) -> None:
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    with LABELS.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _wrap(text: str, width: int = 46) -> list[str]:
    out, cur = [], ""
    for ch in text:
        cur += ch
        if len(cur) >= width:
            out.append(cur)
            cur = ""
    if cur:
        out.append(cur)
    return out or [""]


def show(r: dict) -> None:
    print("\n" + "─" * 62)
    print("#%d  %s · %s · spread %d 号 / %d 帖 · 材料 %d · center %.2f"
          % (r["idx"], r["day"], r["topic"], r["spread"], r["posts"], r["material"], float(r["center"])))
    for line in _wrap(r["claim"]):
        print("   " + line)
    for m in r["mids"]:
        print(('   ' + E.base.m + '/detail/%s') % m)


def interact(limit: int = 0) -> None:
    tasks = load_tasks()
    if not tasks:
        print("还没有任务：先跑 python -m scripts.label_rumor --build 30")
        return
    done = load_labels()
    todo = [t for t in tasks if _key(t["day"], t["topic"], t["claim"]) not in done]
    if limit:
        todo = todo[:limit]
    if not todo:
        print("全部标完了（%d/%d）。看统计：--stat" % (len(done), len(tasks)))
        return
    print("待标 %d 条（已标 %d）。1=真在传的说法 0=不是 s=跳过 u=撤销 q=退出"
          % (len(todo), len(tasks) - len(todo)))
    last: dict | None = None
    n = 0
    for t in todo:
        show(t)
        try:
            ans = input("  判定 [1/0/s/u/q]: ").strip().lower()
        except EOFError:
            print("（非交互环境，退出）")
            return
        if ans in ("q", "quit", "退出"):
            print("已保存，退出。")
            return
        if ans in ("u", "u ", "撤销"):
            if last:
                LABELS.write_text(
                    "".join(
                        json.dumps(d, ensure_ascii=False) + "\n"
                        for d in load_labels().values()
                        if d.get("key") != last["key"]
                    ),
                    encoding="utf-8",
                )
                print("  已撤销 #%s" % last.get("idx"))
            continue
        if ans not in ("1", "0", "s"):
            print("  只认 1/0/s/u/q，跳过这条")
            continue
        rec = {
            "key": _key(t["day"], t["topic"], t["claim"]),
            "idx": t["idx"],
            "day": t["day"],
            "topic": t["topic"],
            "spread": t["spread"],
            "material": t["material"],
            "label": ans,
            "claim": t["claim"][:120],
            "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        _append(rec)
        last = rec
        n += 1
        if n % 5 == 0:
            print("  （已落盘 %d 条）" % n)
    print("\n完成本轮。统计：python -m scripts.label_rumor --stat")


def stat() -> None:
    tasks = load_tasks()
    done = load_labels()
    if not tasks:
        print("没有任务文件")
        return
    have = [(t, done[_key(t["day"], t["topic"], t["claim"])]) for t in tasks
            if _key(t["day"], t["topic"], t["claim"]) in done]
    yes = sum(1 for _, d in have if d["label"] == "1")
    no = sum(1 for _, d in have if d["label"] == "0")
    skip = sum(1 for _, d in have if d["label"] == "s")
    print("已标 %d / %d（1 真在传 %d · 0 不是 %d · s 跳过 %d）" % (len(have), len(tasks), yes, no, skip))
    if yes + no == 0:
        return
    p = yes / float(yes + no)
    print("P（真在传）= %d/%d = %.2f" % (yes, yes + no, p))
    if p >= 0.70:
        print("→ 判据基本对：改措辞（「同一表述在扩散」）+ 扣掉纯转发，阈值不动")
    elif p >= 0.40:
        print("→ 半对：扣纯转发 + 无材料簇降级为「同稿分发」分流给 spam 线")
    else:
        print("→ 判据不成立：议题线停用，只在事件线跑")
    # 分组看一眼：1 集中在哪些议题
    by_topic: dict[str, list[int]] = {}
    for t, d in have:
        if d["label"] in ("1", "0"):
            by_topic.setdefault(t["topic"], []).append(int(d["label"]))
    top = sorted(by_topic.items(), key=lambda kv: -len(kv[1]))[:6]
    print("按议题：" + " · ".join("%s %d/%d" % (k, sum(v), len(v)) for k, v in top))


def main() -> int:
    ap = argparse.ArgumentParser(description="谣言判据人工验证（1=真在传 0=不是）")
    ap.add_argument("--build", type=int, default=0, help="生成 N 条任务（默认文件 data/rumor/tasks.tsv）")
    ap.add_argument("--limit", type=int, default=0, help="本次最多标几条")
    ap.add_argument("--stat", action="store_true", help="看进度与 P")
    ap.add_argument("--show", type=int, default=0, help="只打印第 N 条（不落盘）")
    a = ap.parse_args()
    if a.build:
        build(a.build)
    elif a.stat:
        stat()
    elif a.show:
        for t in load_tasks():
            if t["idx"] == a.show:
                show(t)
                break
    else:
        interact(a.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
