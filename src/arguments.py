"""论点对（B 项，2026-12-10）。

要回答的是用户在谷爱凌那条上的原始问法：**「凭什么要她发声」和「她凭什么不发声」
这两边各自拿什么理由打**。

原来卡上只有「解释框架」的六类份额 —— 那回答的是「用了哪套因果」，
回答不了「谁在要求、谁在辩护、论证链长什么样」。这一个模块补后一半：

    demands   要求侧：谁在要求、要求什么（`该/应该/有责任/吃了红利就该`）
    defenses  辩护侧：谁在挡、拿什么挡（`别道德绑架/没义务/她只是运动员`）
    pairs     论证链：前提 → 结论（`因为吃了红利 → 所以该发声`）

判定全部是**句式**，不做语义理解；每条都带原文，读者可当场复核（R8）。
"""
from __future__ import annotations

import re

# ── 要求侧 ───────────────────────────────────────────────────────────────
# 「该发声」这类要求有两种写法：直接祈使（她应该表态）和条件义务（吃了红利就该）。
# 验收集（150 条人工）抓出来的四类误报：估计（应该热量很高）、疑问（应该听谁的、
# 到底应不应该）、解释（应该指的是）、通稿（应该注意什么吗）。这些不是「要求」。
RE_SPECUL = re.compile(r"应该是|应该会|应该能|应该指|应该不|应该是|估计|大概|可能|也许")
RE_ASK = re.compile(r"应不应该|该不该|应该听谁|应该怎么|要不要")
RE_TAIL_Q = re.compile(r"[吧呢吗？?]\s*$")

RE_DEMAND = re.compile(
    r"(?<![没无])(?:应该|应当|理应|就该|必须|有必要|有责任|有义务|责无旁贷|"
    r"好歹|总得|至少得|凭什么不|为什么不|怎么不)"
    r"[^。！？!?\n]{0,24}")
# 条件义务：拿了 X 就要 Y / 吃了红利还不表态
RE_COND_OBLIGE = re.compile(
    r"(?:吃了|拿了|享有|靠着|借着|仰仗)[^。！？!?\n]{0,18}?"
    r"(?:红利|好处|资源|标签|光环|国籍|身份)[^。！？!?\n]{0,18}?"
    r"(?:就该|就要|还不|却|反倒|至少|理应)")

# ── 辩护侧 ───────────────────────────────────────────────────────────────
RE_DEFENSE = re.compile(
    r"(?:道德绑架|别绑架|不要绑架|少来这套|管得着|关你什么事|关她什么事|"
    r"没(?:有)?义务|不欠(?:谁|你们)|凭什么要求|你算老几|你谁啊|"
    r"她只是(?:运动员|个运动员|运动员而已)|专注(?:自己|事业)|"
    r"别(?:人)?要求|自愿|强求|逼着)")

# ── 论证链 ───────────────────────────────────────────────────────────────
RE_PAIR = re.compile(
    r"(?P<prem>[^，。！？!?\n]{4,42}?)\s*(?:所以|因此|故而|这才|就该|就应该|"
    r"那就|才会|才该|才能|于是)\s*"
    r"(?P<claim>[^，。！？!?\n]{4,42})")
# `因为 X，所以 Y`：X 里可能带逗号，RE_PAIR 的 prem 不允许逗号所以漏掉这类，
# 单列一条（2026-12-10 测试抓出来的漏配）。
RE_BECAUSE_SO = re.compile(
    r"因为(?P<prem>[^。！？!?\n]{2,42})[，,]?\s*(?:所以|因此|故而|这才|才|就)"
    r"(?P<claim>[^，。！？!?\n]{2,42})")
RE_BECAUSE = re.compile(r"因为(?P<prem>[^，。！？!?\n]{4,42})")
RE_SINCE = re.compile(r"既然(?P<prem>[^，。！？!?\n]{4,42})")

_SPLIT = re.compile(r"[。！？!?\n；;]+")
_TAG = re.compile(r"#[^#]{1,40}#")


def _sents(text: str) -> list[str]:
    t = _TAG.sub(" ", text or "")
    return [s.strip() for s in _SPLIT.split(t) if s.strip()]


def _cut(s: str, n: int = 44) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip())
    return s[:n]


def demand_ok(s: str) -> bool:
    """一句话能不能算「要求」。句式判定 + 一条反例闸门（2026-12-11 验收集）。"""
    if not s or len(s) < 6:
        return False
    if RE_ASK.search(s) or RE_TAIL_Q.search(s):
        return False
    if RE_SPECUL.search(s) and not re.search(r"(该|应当|必须|有责任|有义务)[^，。]{0,6}(做|去|给|为|为|站|表态|发声)", s):
        return False
    return True


def pairs(text: str) -> list[dict]:
    """一句话里同时有前提和结论时，抽成 {prem, claim, kind}。

    kind:
      `cond`  条件义务（吃了红利 → 就该发声）
      `cause` 因果（因为 X → 所以 Y / 因为 X）
      `since` 既然 X（→ 那 Y）
    """
    out: list[dict] = []
    for s in _sents(text):
        m = RE_BECAUSE_SO.search(s)
        if m:
            out.append({"prem": _cut(m.group("prem")), "claim": _cut(m.group("claim")),
                        "kind": "cause", "sentence": _cut(s, 80)})
            continue
        m = RE_PAIR.search(s)
        if m and len(m.group("prem")) >= 4 and len(m.group("claim")) >= 4:
            out.append({"prem": _cut(m.group("prem")), "claim": _cut(m.group("claim")),
                        "kind": "cond" if RE_COND_OBLIGE.search(s) else "cause",
                        "sentence": _cut(s, 80)})
            continue
        m = RE_BECAUSE.search(s)
        if m:
            out.append({"prem": _cut(m.group("prem")), "claim": "",
                        "kind": "cause", "sentence": _cut(s, 80)})
            continue
        m = RE_SINCE.search(s)
        if m:
            out.append({"prem": _cut(m.group("prem")), "claim": "",
                        "kind": "since", "sentence": _cut(s, 80)})
    return out


def digest(rows, cap: int = 6) -> dict:
    """把一批帖压成「要求 / 辩护 / 论证链」三张清单（带说话人）。

    去重按**归一化后的句子**：同一句话被转 20 次只算一条，但计数保留（`n`），
    因为它说明这句话在扩散。
    """
    dem: dict[str, dict] = {}
    dfn: dict[str, dict] = {}
    prs: dict[str, dict] = {}
    # 先收全句再一次性过模型：逐句调用要走 100+ 次前向，一张卡能多花十几秒。
    from src import debate_clf as _DC
    _use_clf = _DC.available()
    _sents_all: list[str] = []
    if _use_clf:
        for r in rows or []:
            _sents_all.extend(_sents(r.get("text") or ""))
        _lab = dict(zip(_sents_all, _DC.labels(_sents_all)))

    def _side(s: str) -> str:
        """`要求` / `辩护` / ``（都不算）。模型优先，模型不可用时回退句式规则。"""
        if _use_clf:
            return _lab.get(s, "无")
        if (RE_DEMAND.search(s) or RE_COND_OBLIGE.search(s)) and demand_ok(s):
            return "要求"
        return "辩护" if RE_DEFENSE.search(s) else ""

    for r in rows or []:
        text = r.get("text") or ""
        who = r.get("name") or ""
        uid = str(r.get("uid") or "")
        for s in _sents(text):
            _sd = _side(s)
            if _sd == "要求":
                key = re.sub(r"[\s，。！？!?、]", "", _cut(s, 60))[:30]
                d = dem.setdefault(key, {"text": _cut(s, 60), "name": who,
                                         "uid": uid, "n": 0})
                d["n"] += 1
            if _sd == "辩护":
                key = re.sub(r"[\s，。！？!?、]", "", _cut(s, 60))[:30]
                d = dfn.setdefault(key, {"text": _cut(s, 60), "name": who,
                                         "uid": uid, "n": 0})
                d["n"] += 1
        for p in pairs(text):
            key = re.sub(r"[\s，。！？!?、]", "", p["prem"] + "→" + p["claim"])[:36]
            d = prs.setdefault(key, dict(p, name=who, uid=uid, n=0))
            d["n"] += 1

    def _top(m: dict, n: int) -> list[dict]:
        # pairs 的条目没有 `text`（只有 prem/claim/sentence），排序键要兜住
        return sorted(m.values(),
                      key=lambda d: (-d["n"], d.get("text") or d.get("prem") or ""))[:n]

    return {"n": len(rows or []),
            "demands": _top(dem, cap), "defenses": _top(dfn, cap),
            "pairs": _top(prs, cap),
            "n_demands": len(dem), "n_defenses": len(dfn), "n_pairs": len(prs)}
