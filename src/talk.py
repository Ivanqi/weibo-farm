"""把一条「抽象博文」变成一段有观点有态度的点评/吐槽。

目标不是骂人，是**接住对方的逻辑再推一步**——样本（用户给的）：
    原文：#业内不建议买 500 元以下羽绒服#
    点评：我建议不要考 985 以下的大学，因为毕业不太好找工作。我还建议不要找 1 万块钱以下的
          工作，不太好找对象。我还建议不要找长得丑的对象，因为孩子有可能会丑。

它好笑的地方不在情绪，在**结构**：把「按价格给人分级」这个隐含前提推到荒谬处，
自己一句判断都没下，读者自己就得出结论了。所以生成时给的是手法清单，不是情绪词表。

硬约束（任何一条不满足就重写）：
- 不复述原文（图里已经有原文），只写我们的那句
- 不点名、不@、不带地域/性别/职业/民族群体归因
- 不引用未核实的事实当论据（「据说/网传」一律不用）
- 不骂人、不涉及具体可识别的当事人
- 长度 40~140 字（微博正文一屏能读完，超过就没人看）
"""
from __future__ import annotations
from src.endpoints import E

import json
import random
import time
from typing import Any

import requests

API_URL = (E.base.deepseek_api + '/v1/chat/completions')
MODEL = "deepseek-chat"
MAX_CHARS = 900

SYSTEM = """你在给一个中文社交账号写**点评**：配图是别人的微博原文，你只写自己那一句。

手法清单（优先用前三种，它们最不容易翻车也最好笑）：
1. 顺着推演：接受对方的隐含前提，把它用到别的领域，推到明显荒谬 —— 自己不下结论。
2. 排比递进：同一句式重复三次，每次把程度加一档，最后一句收在反常识的地方。
3. 换算：把对方的说法换算成钱/时间/概率，让数字自己说话。
4. 反问：只问不答，问题本身指向逻辑漏洞。
5. 归谬：把对方的规则原样用到他自己身上。

禁止：
- **用「按这逻辑 / 顺着这个逻辑 / 按这个思路往下推 / 顺着推一下」这类开场**。
  这是把提示词当正文写出来了，读者一眼看出是 AI。直接进内容，第一句就是素材里那个说法。
- 复述原文（图里已经有了）
- 骂人、人身攻击、群体归因（男的都/某地人/这类职业）
- 拿「据说/网传/听说」当论据
- 涉及具体可识别的人、案件结论、未成年人、疾病、自杀
- 说教腔（「我们应该」「希望大家」）

长度 40~140 字。可以有 1 个话题标签，也可以没有。

输出严格 JSON：
{"text": "要发的正文，40~140 字，不要引号不要换行",
 "style": "顺推|排比|换算|反问|归谬",
 "stance": "一句话：我们站什么（例如：反对用消费能力给人分级）",
 "risk": "低|中|高",
 "risk_why": "一句话，为什么这个风险等级"}
"""

FEWSHOT = """参考（三条已判过的做法，注意它们都**不评判原文作者**，只推逻辑）：

素材：「业内不建议买 500 元以下的羽绒服」
{"text": "我建议不要考 985 以下的大学，因为毕业不太好找工作。我还建议不要找 1 万块钱以下的工作，不太好找对象。我还建议不要找长得丑的对象，因为孩子有可能会丑。",
 "style": "排比", "stance": "反对用价格给人分级", "risk": "低", "risk_why": "只推逻辑，不指人"}

素材：「女生就该早点结婚，35 岁以后就没人要了」
{"text": "那就 25 岁结最划算，20 岁更划算，18 岁应该直接领证。既然越早越值钱，那复读一年都是亏的 —— 这逻辑再往前一步就没法看了。",
 "style": "归谬", "stance": "反对把婚龄当折旧率", "risk": "低", "risk_why": "拿对方规则反推，不评价任何真人"}

素材：「年轻人不买房是因为不够努力」
{"text": "一套房三百万，月薪一万要不吃不喝二十五年。这二十五年里不能生病、不能失业、父母不能有事 —— 原来「努力」的意思是「别出事」。",
 "style": "换算", "stance": "指出把结构问题说成个人努力", "risk": "中", "risk_why": "触碰收入与房价，容易被对号入座，但不指具体人"}"""

BAD_PAT = ("据说", "网传", "听说", "大家都说", "肯定", "绝对", "必然",
           "傻逼", "脑残", "贱", "垃圾人", "这种人就是")
GROUP_PAT = ("男人都", "女的都", "女生都", "男的都", "某地人", "河南人", "东北人",
             "农村人", "这类人都", "他们都一个样")

# 开场白硬拦截：这些词本身没错，但出现在**开头**就是把方法论念出来了。
# 模型在 few-shot 里看到过它们，就会当成固定句式复制（2026-11-27 用户指出「这也太 AI 了」）。
OPENER_PAT = ("按这逻辑", "按这个逻辑", "顺着这个逻辑", "顺着逻辑", "按这个思路",
              "顺着这个思路", "按这样的逻辑", "照这个逻辑", "往这个思路推",
              "按同样的逻辑", "照这个说法")


def _clean(s: str) -> str:
    s = (s or "").replace("\n", " ").replace("\r", " ").strip()
    for q in ('"', "“", "”", "「", "」"):
        if s.startswith(q):
            s = s[1:]
        if s.endswith(q):
            s = s[:-1]
    return s.strip()


def lint(text: str) -> list[str]:
    """本地硬约束检查。返回问题列表（空 = 通过）。不调网络，便于测试。"""
    bad: list[str] = []
    t = text or ""
    if not (30 <= len(t) <= 160):
        bad.append(f"长度 {len(t)} 不在 30~160")
    if "@" in t:
        bad.append("含 @")
    if "http" in t:
        bad.append("含链接")
    for w in BAD_PAT:
        if w in t:
            bad.append(f"含禁用词「{w}」")
    for w in GROUP_PAT:
        if w in t:
            bad.append(f"含群体归因「{w}」")
    # 开场白只看**前 12 个字**：这些词出现在中间没问题，出现在句首就是把方法论念出来了
    # （2026-11-27 用户：「按这个思路往下推、顺着这个逻辑、按这逻辑，这也太 AI 了」）。
    head = t[:12]
    for w in OPENER_PAT:
        if w in head:
            bad.append(f"开头是方法论「{w}」，换成直接进内容")
            break
    if t.count("#") % 2:
        bad.append("话题标签不成对")
    return bad


def call(text: str, key: str, meta: str = "", retries: int = 3,
         prev: str = "") -> tuple[dict[str, Any], str]:
    """生成一条点评。prev 是上一版（不合格时带上，让它改而不是重投骰子）。"""
    user = f"{meta}\n原文：{text[:MAX_CHARS]}\n\n{FEWSHOT}\n\n只输出 JSON。"
    if prev:
        user += f"\n\n上一版不合格，请改：{prev}"
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": user}],
            "temperature": 1.0 if not prev else 0.6, "max_tokens": 500,
            "response_format": {"type": "json_object"}}
    for k in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=90,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** k + random.random())
                continue
            if r.status_code != 200:
                return {}, f"HTTP {r.status_code} {r.text[:100]}"
            raw = r.json()["choices"][0]["message"]["content"]
            i, j = raw.find("{"), raw.rfind("}")
            if i < 0 or j < 0:
                return {}, f"非 JSON {raw[:60]}"
            o = json.loads(raw[i:j + 1])
            out = {"text": _clean(str(o.get("text") or ""))[:160],
                   "style": str(o.get("style") or "").strip()[:8],
                   "stance": str(o.get("stance") or "").strip()[:80],
                   "risk": str(o.get("risk") or "中").strip()[:2],
                   "risk_why": str(o.get("risk_why") or "").strip()[:120]}
            return out, ""
        except Exception as e:  # noqa: BLE001
            if k == retries - 1:
                return {}, f"{type(e).__name__} {e}"[:80]
            time.sleep(1)
    return {}, "重试耗尽"


def generate(text: str, key: str, meta: str = "", tries: int = 3) -> tuple[dict[str, Any], str]:
    """带自检的生成：不达标就带着上一版让模型改，最多 tries 轮。"""
    prev, last = "", ""
    for _ in range(tries):
        out, err = call(text, key, meta=meta, prev=prev)
        if err:
            return {}, err
        bad = lint(out["text"])
        if not bad:
            return out, ""
        last = "；".join(bad)
        prev = f"{out['text']}\n（问题：{last}）"
    return {}, f"自检不过：{last}"
