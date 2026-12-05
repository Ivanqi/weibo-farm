"""「道德资产」叙事的**高精度规则判定**（不做模型）。

为什么是规则而不是模型：微博议题线+热搜线近 14 天 331,345 条里，「受损+他人承担+索取」
三件全中的 **0 条**，两件全中的 191 条几乎全是新闻通稿（见 `scripts/mine_moral.py`）。
样本量注定不够训练，所以这一格只做「你手工丢一段文本进来、我给可解释判定」。

三件套（来自 `2-女频文娱作品里，道德是一种资产.md`）：
    ① 受损      我（或我方）蒙受损失：被骗 / 欠款 / 破产 / 亏光
    ② 他人承担  第三方为我兜底：他替我还 / 把债背在身上 / 一起扛
    ③ 索取正当化 据此认为理所当然：他应该上辈子欠我的 / 值得 / 凭什么

高精度门槛（三条同时成立才判 moral_credit）：
    a. 第一人称主体（我 / 我老公 / 我男朋友 / 我们家）
    b. 至少 2 件命中，且**必须含 ③**（没有正当化就只是「记一笔恩情」，不叫资产）
    c. 没有自救动作（我去还 / 我自己挣 / 我打工）—— 有自救就降级为普通叙事

用法：
    python -m scripts.moral_check --file note.txt
    python -m scripts.moral_check --text "被诈骗+损失200w 我老公问我能不能一起扛"
    python -m scripts.moral_check --file note.txt --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys

# ① 受损
RE_LOSS = re.compile(
    r"(被骗|被诈骗|诈骗|亏了|亏光|亏损|损失|赔了|赔光|欠了|欠款|欠债|债务|负债|"
    r"血本无归|破产|被裁|失业|被坑|被割|套牢|爆仓)")
# ② 他人承担（必须带「为我」的方向，否则「他欠款」只是新闻）
RE_BEAR = re.compile(
    r"(替我还|替我扛|替我背|帮我扛|帮我顶着|一起扛|扛下|扛着|背在身上|背了债|"
    r"兜底|擦屁股|还债|替我还债|把钱都给我|省下来给我|让给我|为我借|去借钱)")
# ③ 索取正当化（这一件是「资产」与「恩情」的分界）
RE_CLAIM = re.compile(
    r"(他应该|他就该|他乐意|他愿意|应该的|理所当然|值得|我值得|不亏|我心安理得|"
    r"上辈子欠|欠我的|补偿我|对我好是|图什么|凭什么|我没逼他|我不会还|不用还)")
# 第一人称主体
RE_SELF = re.compile(r"(我|咱|俺)(?!们?的?朋友)")
# 自救动作（有它就不是「资产」，是普通困境）
RE_SELF_RESCUE = re.compile(
    r"(我去还|我自己还|我还款|我打工|我挣钱|我努力|我在还|我搬砖|我兼职|我卖房|我退货|我报警|我起诉)")

MIN_CHARS = 12


def judge(text: str) -> dict:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    tags: list[str] = []
    ev: dict[str, str] = {}

    m_loss = RE_LOSS.search(t)
    m_bear = RE_BEAR.search(t)
    m_claim = RE_CLAIM.search(t)
    m_self = RE_SELF.search(t)
    m_rescue = RE_SELF_RESCUE.search(t)
    m_money = re.search(r"(\d+(?:\.\d+)?)\s*(万|w|W|亿|千|k|K)", t)

    if m_loss:
        tags.append("受损")
        ev["受损"] = m_loss.group(0)
    if m_bear:
        tags.append("他人承担")
        ev["他人承担"] = m_bear.group(0)
    if m_claim:
        tags.append("索取正当化")
        ev["索取正当化"] = m_claim.group(0)
    if m_self:
        tags.append("第一人称")
        ev["第一人称"] = m_self.group(0)
    if m_rescue:
        ev["自救"] = m_rescue.group(0)
    if m_money:
        ev["金额"] = m_money.group(0)

    n = sum(1 for k in ("受损", "他人承担", "索取正当化") if k in ev)
    ok = (n >= 2 and "索取正当化" in ev and bool(m_self) and not m_rescue
          and len(t) >= MIN_CHARS)

    # 分档：0 不是 / 1 形似（缺正当化或缺第一人称）/ 2 是（严格三条）
    if ok:
        label, score = "moral_credit", round(0.60 + 0.12 * n, 2)
    elif (n >= 2 or (n >= 1 and "索取正当化" in ev)) and len(t) >= MIN_CHARS:
        label, score = "victim_narrative", round(0.30 + 0.08 * n, 2)
    else:
        label, score = "none", 0.0

    kinds = []
    if "self" in t or "自己" in t and "我" in t:
        kinds.append("self_moralize")
    if label == "moral_credit":
        kinds.append("victim_credit")
    if "?" in t or "？" in t or "吗" in t:
        kinds.append("seek_validation")

    why = []
    if label == "moral_credit":
        why.append("三件齐（受损/他人承担/索取正当化）+ 第一人称 + 无自救动作")
    elif label == "victim_narrative":
        miss = [k for k in ("受损", "他人承担", "索取正当化") if k not in ev]
        why.append("形似但缺：" + "、".join(miss) if miss else "形似但缺第一人称")
    else:
        why.append("三件不足，按普通叙述处理")
    if "自救" in ev:
        why.append("有自救动作（%s）→ 不计为道德资产" % ev["自救"])

    return {"label": label, "score": score, "n": n, "tags": tags,
            "ev": ev, "kinds": kinds, "why": "；".join(why), "text_len": len(t)}


def line(r: dict) -> str:
    head = {"moral_credit": "是（道德资产叙事）",
            "victim_narrative": "形似（够不上）",
            "none": "不是"}[r["label"]]
    s = "判定：**%s** · 分 %.2f · 命中 %d/3 件%s\n" % (
        head, r["score"], r["n"], ("（" + "、".join(r["tags"]) + "）") if r["tags"] else "")
    if r["ev"]:
        s += "证据：" + " · ".join("%s「%s」" % (k, v) for k, v in r["ev"].items()) + "\n"
    s += "理由：" + r["why"] + "\n"
    if r["kinds"]:
        s += "对应标签：" + " / ".join(r["kinds"]) + "\n"
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--text")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.file:
        with open(a.file, encoding="utf-8") as f:
            text = f.read()
    elif a.text:
        text = a.text
    else:
        text = sys.stdin.read()
    r = judge(text)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(line(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
