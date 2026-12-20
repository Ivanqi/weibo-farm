#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按卡尾记录的生成参数**重跑一遍**，把结果写到旁边做对比（不覆盖原卡）。

为什么不是「快照 + 重渲染」（2026-12-08 红队结论）：
  快照要复制 94 KB/张的数据（gzip 33 KB，一天 10~30 张 = 0.4~1 GB/年），
  而且会把「当时的判断」一起冻住 —— 但本仓的返工史里，数据层错误远多于渲染层，
  快照分不清「数据错」和「渲染错」；schema 每三天长新键，旧快照重渲染只会静默空段。
  所以卡尾只记 **生成参数**（rv/ba/args），复核时按参数重跑，让数据层面的变化
  **如实体现**在 diff 里，而不是拿旧数据假装重算。

用法：
    python -m scripts.card_recheck --path article/evidence/20261208/spam/xxx.md
    python -m scripts.card_recheck --day 20261208 --dry      # 只列出哪些卡是旧渲染器产物

subject（台账/案卷）能全自动重建；buzz/claim 的重建要整条采集链（分钟级 + 网络），
这里只打印「用哪些参数跑哪个命令」，不代跑 —— 免得一个复核动作把 card 车道抽干。
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RE_ARGS = re.compile(r"<!--\s*rv:(\d+)\s+ba:([0-9a-f]+)\s+args:(\{.*?\})\s*-->")
RE_SEC = re.compile(r"^(#{2,3})\s+(.+)$", re.M)


def parse_args_mark(text: str) -> dict:
    """从卡尾读出 rv/ba/args；老卡没有这个标记就返回 {}。"""
    m = RE_ARGS.search(text)
    if not m:
        return {}
    try:
        a = json.loads(m.group(3))
    except json.JSONDecodeError:
        return {}
    a["_rv"] = int(m.group(1))
    a["_ba"] = m.group(2)
    return a


def sections(md: str) -> dict:
    """按 `##`/`###` 切段（标题 → 正文），用于对比「哪一段变了」。"""
    out: dict[str, str] = {}
    parts = RE_SEC.split(md)
    # parts = [前言, "##", "标题", 正文, "##", "标题", 正文, ...]
    for i in range(1, len(parts) - 2, 3):
        title = parts[i + 1].strip()
        out[title] = parts[i + 2].strip()
    return out


def diff_sections(old: str, new: str) -> list[str]:
    a, b = sections(old), sections(new)
    lines: list[str] = []
    for t in b:
        if t not in a:
            lines.append("+ 新增段：%s（%d 字）" % (t, len(b[t])))
        elif a[t] != b[t]:
            lines.append("~ 改变段：%s（%d → %d 字）" % (t, len(a[t]), len(b[t])))
    for t in a:
        if t not in b:
            lines.append("- 删掉段：%s（%d 字）" % (t, len(a[t])))
    return lines or ["（无差异）"]


def rebuild(day: str, args: dict) -> str:
    """subject 走「重建 + 重渲染」；其余卡型返回空串（改由调用方打印命令）。"""
    if args.get("kind") != "subject":
        return ""
    from src.mongo_store import MongoStore, default_db, default_uri
    import src.evidence.subject as S
    import src.evidence.pipeline as PL

    st = MongoStore(default_uri(), default_db())
    try:
        d = S.build(st.db, args.get("day") or day, args["topic"], args.get("module") or "spam")
        return PL.render("subject", d)
    finally:
        try:
            st.close()
        except Exception:  # noqa: silent-except —— 关连接失败不影响结论
            pass


def hint(kind: str, args: dict) -> str:
    # 卡尾 args 里若记了 env（R42），把当时的配置一起回放 —— 否则照着命令跑一遍，
    # 会因为默认值变了得到不同结果，看起来像「数据变了」。
    _back = {"top": "BUZZ_DD_TOP", "kinds": "CARD_KINDS", "mood": "MOOD_ENABLED",
             "polarity": "POLARITY_RULE", "rumor": "RUMOR_ALARM", "abs_thr": "ABSTRACT_THR"}
    prep = " ".join("%s=%s" % (_back[k], v) for k, v in (args.get("env") or {}).items()
                    if k in _back)
    if prep:
        prep += " "
    w = args.get("word") or args.get("subject") or ""
    if kind == "buzz":
        return ("%spython -u -m scripts.evidence_words --word %r --limit 1 --no-write"
                % (prep, w))
    if kind == "claim":
        return ("%spython -u -m scripts.claim_card --word %r --days 3 --write" % (prep, w))
    return "（这个卡型没有登记重建命令）"


def light(path: Path) -> int:
    """轻复核：只重做**渲染层**（文本修整），判断与取证不动。

    为什么需要它：buzz / claim 的重建要整条采集链（分钟级 + 几十次请求），
    复核时不能代跑；但它们的坏文本（dict 残片、未闭合表格）是渲染层的病，
    用 `card_lint.fix_dict_frag()` 就能治。代价是**判定不会重算** ——
    所以旁路文件名带 `.light.md`，并在文件头写死「判断未重算」，
    免得将来有人把它当「复核通过」的证据。
    """
    from scripts.card_lint import fix_dict_frag
    text = path.read_text(encoding="utf-8")
    fixed, n = fix_dict_frag(text)
    out = path.with_name(path.stem + ".light.md")
    head = ("> 轻复核（%s）：**只修了渲染层的坏文本（%d 处），判定与取证没有重算**。\n"
            "> 要重算判定，buzz/claim 得跑整条采集链；subject 卡用 `--path` 直接复核。\n\n"
            % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), n))
    out.write_text(head + fixed, encoding="utf-8")
    try:
        _rel = out.resolve().relative_to(ROOT)
    except ValueError:      # 传的是相对路径时 resolve() 才在 ROOT 下，兜底显示全路径
        _rel = out
    print("%s：轻复核写入 %s（修 %d 处，判断未重算）" % (path.name, _rel, n))
    return 0


def one(path: Path, dry: bool = False) -> int:
    text = path.read_text(encoding="utf-8")
    args = parse_args_mark(text)
    if not args:
        print("%s：没有 rv/args 标记（旧渲染器产物，无法按参数重跑）" % path.name)
        return 2
    from src.evidence.card import RENDER_VER

    stale = args.get("_rv") != RENDER_VER
    print("%s：rv=%s%s · args=%s"
          % (path.name, args.get("_rv"),
             "" if not stale else "（当前 RENDER_VER=%d，是旧渲染器产物）" % RENDER_VER,
             json.dumps({k: v for k, v in args.items() if not k.startswith("_")},
                        ensure_ascii=False)))
    if dry:
        return 0
    # 判据常量指纹（R42）：不一样说明阈值改过 —— 那么这次 diff 里混着「配置变了」，
    # 不能全算到「数据变了」头上。只提醒，不拦（改了阈值本来就该复核）。
    _cfg = (args or {}).get("cfg")
    if _cfg:
        from src.evidence import pipeline as _PL
        _now = _PL._cfg_fp()
        if _now and _now != _cfg:
            print("  ⚠ 判据常量变了（卡里 %s → 现在 %s）：本次 diff 里混着阈值变化" % (_cfg, _now))
    day = args.get("day") or path.parent.parent.name
    body = rebuild(day, args)
    if not body:
        print("  手动复核：%s" % hint(args.get("kind", ""), args))
        return 0
    out = path.with_name(path.stem + ".recheck.md")
    out.write_text(body.rstrip() + "\n", encoding="utf-8")
    print("  已写旁路：%s" % out.relative_to(ROOT))
    for line in diff_sections(text, body):
        print("  " + line)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", help="单张卡")
    ap.add_argument("--day", help="这一天目录下的全部卡")
    ap.add_argument("--dry", action="store_true", help="只报「是不是旧渲染器产物」")
    ap.add_argument("--light", action="store_true",
                    help="轻复核：只修渲染层坏文本，不重算判定（buzz/claim 用）")
    a = ap.parse_args()
    if a.path and a.light:
        return light(Path(a.path))
    if a.path:
        return one(Path(a.path), a.dry)
    if a.day:
        base = ROOT / "article" / "evidence" / a.day
        from src.evidence.card import is_claim_lead_report
        cards = sorted(p for p in base.rglob("*.md")
                       if ".recheck" not in p.name and p.name != "index.md"
                       and not is_claim_lead_report(p))
        stale, fresh, none = 0, 0, 0
        for p in cards:
            args = parse_args_mark(p.read_text(encoding="utf-8"))
            if not args:
                none += 1
                continue
            from src.evidence.card import RENDER_VER
            if args.get("_rv") != RENDER_VER:
                stale += 1
                print("旧：%s（rv=%s）" % (p.name, args.get("_rv")))
            else:
                fresh += 1
        print("\n合计 %d 张：当前版本 %d · 旧渲染器 %d · 无标记 %d"
              % (len(cards), fresh, stale, none))
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
