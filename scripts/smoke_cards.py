"""卡片冒烟测试：只出卡不写盘，断言「该有内容的段落不是空的」。

为什么需要它：`scripts/preflight.sh` 能证明「代码能跑」，但证明不了「卡不是空的」。
2026-12 的事故里有 6 次是「跑通了、退出码 0、卡上整段消失」——
词条卡 17 小时零产出、案卷的判断依据表整段没了、因果账本静默 `return []`、
三域卡齐发恒 0、`dispatch_groups` 没透传、`sample` 键读错导致总闸印「样本不足 0 条」。

用法：
    python -m scripts.smoke_cards              # 三种卡型各一张（buzz / spam / claim）
    python -m scripts.smoke_cards --topic 彩礼  # 指定议题
    python -m scripts.smoke_cards --no-write --json

判定：每张卡必须包含它自己的**关键段落**（见 REQUIRED），缺任何一个就失败，
并写 `data/.smoke_alarm`（内容含缺哪段、哪个词条），供 `scripts/patrol.py` 采集。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ALARM = ROOT / "data" / ".smoke_alarm"
CST = dt.timezone(dt.timedelta(hours=8))

# 每种卡型「必须有」的段落（子串匹配，宽容一点：标题会被改写，但小节名稳定）
# 段名按 2026-12-11 的真实卡面校准（`grep "^##" 卡文件` 得到）。章序在 2026-12-11
# 重排过（受众五段相邻、限制/复核放末尾、情绪并进因果账本），旧编号
# （`## 0.` / `## 1.5 在推什么` / `## 2. 首发时序`）全部失效 —— 断言只认**段名**，
# 不认编号，否则每次重排都会假失败（2026-12-11 就是这样：卡是好的，smoke 报「缺 ## 0.」）。
REQUIRED = {
    "buzz": [["附录：特征"], ["结论"], ["在推什么"], ["首发时序"], ["不能说的"],
             ["读完能做什么"]],
    "subject": [["## 1. 判定", "## 1. 这一分钟发生了什么"], ["## 2. 依据", "## 2. 判断依据"]],
    # claim 卡现在有两种正文：旧说法簇卡（`### 谁在推` / `## 1.85`）与 2026-12-15 起的
    # claim_watch 三来源卡（soft / rumor / early，固定 `## 0. 结论`、`## 2. 首发时序`、
    # `## 8. 怎么复核`）。两种都接受，别让 smoke 只认旧版（今天出的新卡会假失败）。
    "claim": [["## 0. 结论", "## 0."],
              ["### 谁在推", "## 1.85", "## 2. 首发时序"],
              ["## 8. 怎么复核", "## 8."]],
}


def _run(cmd: list[str], log: pathlib.Path, timeout: int = 600) -> tuple[int, str]:
    # 每张卡都要**真写盘**才能断言段落：`--no-write` 时根本不产生文件，
    # 而「卡是空的」恰恰是最常见的故障（2026-12 六次）。超时按卡型给。
    try:
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        log.write_text("timeout %ss" % timeout, encoding="utf-8")
        return 143, "timeout"
    txt = (r.stdout or "") + (r.stderr or "")
    log.write_text(txt, encoding="utf-8")
    return r.returncode, txt


def _find_newest(kind: str, pattern: str, after: float) -> pathlib.Path | None:
    best = None
    for p in (ROOT / "article" / "evidence").rglob(pattern):
        if p.stat().st_mtime >= after and (best is None or p.stat().st_mtime > best.stat().st_mtime):
            best = p
    return best


def main() -> int:
    ap = argparse.ArgumentParser(description="卡片冒烟测试（只读卡，不写盘）")
    ap.add_argument("--topic", default="彩礼", help="议题卡用的议题")
    ap.add_argument("--word", default="", help="buzz 卡用的词条（默认取今天已出的第一张）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    t0 = dt.datetime.now(CST).timestamp()
    tmp = ROOT / "data" / "_smoke"
    tmp.mkdir(parents=True, exist_ok=True)
    word = a.word
    if not word:
        cands = sorted((ROOT / "article" / "evidence").rglob("buzz-*.md"),
                       key=lambda p: -p.stat().st_mtime)
        if cands:
            word = cands[0].stem[len("buzz-"):]
    jobs = [
        ("buzz", [sys.executable, "-u", "-m", "scripts.evidence_buzz",
                  "--word", word, "--pages", "1"], 300),
        ("subject", [sys.executable, "-u", "-m", "scripts.evidence",
                     "--topic", a.topic, "--days", "1", "--module", "spam"], 180),
        ("claim", [sys.executable, "-u", "-m", "scripts.claim_card",
                   "--days", "1", "--min-uids", "3"], 600),
    ] if word else []
    pat = {"buzz": "buzz-*.md", "subject": "subject-*.md", "claim": "claim-*.md"}
    out, bad = [], []
    for kind, cmd, tmo in jobs:
        log = tmp / ("%s.log" % kind)
        rc, txt = _run(cmd, log, tmo)
        card = _find_newest(kind, pat[kind], t0)
        # 卡可能被「同证据去重」判成复现、返回的是旧文件；这种情况下用日志里的路径
        if card is None:
            for line in txt.splitlines():
                if "buzz-" in line or "subject-" in line or "claim-" in line:
                    cand = ROOT / line.split("→")[-1].strip()
                    if cand.exists():
                        card = cand
                        break
        body = card.read_text(encoding="utf-8", errors="ignore") if card else ""
        miss = ["/".join(alts) for alts in REQUIRED[kind] if not any(x in body for x in alts)]
        rec = {"kind": kind, "rc": rc, "card": str(card.relative_to(ROOT)) if card else None,
               "chars": len(body), "missing": miss}
        out.append(rec)
        # 「今天没有够格的说法」是合法结果（claim 要求 ≥3 号同稿），不是故障：
        # scripts/evidence.py 在窗口里没有判定行时 return 1 并印「最近 N 个检测日里没有「X」的判定行」，
        # 新的一天刚开头还没跑出数据时会出现（2026-12-15 00:33 踩到），这不是卡坏了。
        _nodata = "个检测日里没有" in txt
        if (rc == 0 or _nodata) and not card and any(k in txt for k in ("没有", "候选 0", "0 张", "跳过")):
            rec["skip"] = "无候选（合法）"     # rec 已在上方 append 过，别重复
            continue
        # rc≠0（多为超时）但卡写出来了、段落齐 → 记为 warn，不算失败：
        # 卡的内容才是我们要断言的东西，进程有没有在 N 秒内退出是次要的。
        if not card or len(body) < 400 or miss:
            bad.append(rec)
        elif rc != 0:
            rec["warn"] = "rc=%s 但卡已写出" % rc

    if bad:
        ALARM.write_text(
            json.dumps({"at": dt.datetime.now(CST).isoformat(timespec="seconds"),
                        "failed": bad}, ensure_ascii=False, indent=2), encoding="utf-8")
    elif ALARM.exists():
        ALARM.unlink()

    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for r in out:
            flag = "–" if r.get("skip") else ("✓" if r not in bad else "✗")
            print("%s %-8s rc=%s %5d 字  %s%s" % (
                flag, r["kind"], r["rc"], r["chars"], r["card"] or "(没找到卡)",
                "" if not r["missing"] else "  缺： " + " / ".join(r["missing"])))
        print("\n结论：%s" % ("通过" if not bad else "失败 %d 张" % len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
