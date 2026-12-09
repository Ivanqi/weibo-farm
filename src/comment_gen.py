"""按帖子正文现场生成评论 —— 替换「静态语料池随机抽」。

## 为什么换

原来的 `ContentGen.generate()` 从 203 条模板里随机抽，只把 `{keyword}` 换成正文前 6 个字。
结果是「说实话我没太看懂中间那段」「含金量挺高的，先收藏了慢慢看」这种**跟正文无关**的话
—— 谁看了都知道是机器人，更不可能有人回复。

## 第二版：第一版仍然「人机」，因为写成了书面问句

第一版产出过一句：「六个月全职主播，那后来账号是自己注销还是被机构收回了？」
信息是对的、也贴在正文上，但**一眼假**：26 个字、完整复述、双选问句、「机构」这种书面词。
真人不这么说话。

所以这一版把**语体**当成硬约束，而不是让模型自由发挥：

1. 长度 6~18 字（从 6 个热帖抓了 100 条真评论量出来的：中位 15 字，48% 在 14 字以内）
2. 不许复述正文（评论里有 ≥7 字连续片段和正文重合 → 判复述，重写）
3. 不许双选问句「是 A 还是 B？」，不许「机构/账号/现象/本质/其实/确实」这类书面词
4. 结尾可以没有标点，问句可以不写问号；允许「咋、啥、咋了、吧、呢、啊、emmm」
5. few-shot 用的是**真评论**（`data/_scratch/real_comments.json` 里挑的），不是编的

## 失败即降级

没有 key、超时、连续不合规 → 回落到模板池，绝不因为生成失败就不评论。
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import time

log = logging.getLogger("wf.comment")

API_URL = os.environ.get("LLM_API_URL", "https://api.deepseek.com/chat/completions")
MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")

MIN_LEN = int(os.environ.get("COMMENT_MIN_LEN", "8"))
MAX_LEN = int(os.environ.get("COMMENT_MAX_LEN", "40"))   # 2026-12-06 32→40：串子句式（照这么说…）常在 35~40 字
REPEAT_N = 7          # 与正文连续重合多少字算「复述」

# 真人评论的 few-shot：全部来自 data/_scratch/real_comments.json（2026-11-22 抓的 100 条）
SHOTS = [
    ("偷看别人屏幕不是更恶心吗", "反问，短，直接怼"),
    ("那必须给", "五个字，一个字都不多"),
    ("我学工科的，男的喝奶茶的一大堆", "拿自己身份接一句，摆事实"),
    ("日本男人一如既往地脆弱呢", "顺着原文的梗往下说"),
    ("这话我咋这么眼熟，你是不是也跟风了", "追问来源，口语"),
    ("真的贵，每次买都要靠打折买一堆才觉得划算", "只说自己经验，不评价对错"),
    ("bro怎么那么容易被吓到", "称呼 + 吐槽"),
    ("就爱喝咋了", "五个字，带点抬杠"),
]

SYSTEM = """你在模仿一个普通微博用户留评论。他的特点：话短、口语、经常没有句号问号、偶尔用「咋/啥/吧/呢/啊」、会拿自己的经历接一句。

下面是真实用户的评论，用来定语气（不要照抄）：
%s

硬要求：
1. **8~32 个字**（硬限制，超过 32 字整条作废）。太短没人点赞，太长没人看。
2. **必须有一个明确判断**（不是中立复述、不是「值得思考」这种废话），而且**要有点争议**——就是把大多数人不敢说的那句说出来，或者温和地反驳主流说法。目标是让人想点赞或想回一句。
3. **有条理**：判断 + 一条理由（或一个反问），理由要具体到正文里的事，不要讲大道理。
4. 不许复述正文，不许把正文换个说法再说一遍。
5. 不许写成双选问句（「是 A 还是 B？」这种一眼 AI）。
6. 不用书面词：机构、账号、现象、本质、其实、确实、值得、我认为、由此可见。
7. 结尾可以没有标点；不要每句都加标点，不要每句都带问号。
8. 底线：不骂人、不人身攻击、不涉政治、不带营销、不 @ 人、不加话题标签、不造谣编数字。争议是「观点不同」，不是「骂战」。

只输出 JSON：{"gist": "这条微博到底在说什么（一句话，20 字内）", "comment": "评论", "anchor": "你抓住的正文里的那个点（10 字内）", "stance": "你的判断（一句话）"}""" % "\n".join(
    "- %s（%s）" % (s, why) for s, why in SHOTS)

# ── 人物属性（2026-12-05：养号号加「串子」属性）──────────────────────────
# 「串子」= 用对方的逻辑一路推到荒谬处，把话递回去，让对方自己接不住；
# 不靠骂人、不靠编事实，靠归谬 + 反问 + 半真半假的认真。
# 边界：不骂人、不人身攻击、不造谣编数字、不冒充对方阵营陈述假事实、不涉政治。
PERSONAS = {
    "normal": [],
    "chuanzi": [
        "用对方的逻辑往下推一步，推到他自己也不认的地方（归谬，不点名不骂人）",
        "先顺着夸一句，紧接着把那个夸奖变成反问，让人回味过来是在戳",
        "假装认真求解，问一个对方答不上来的具体细节",
        "用一句「那照这么说」把对方观点接过去，接出一个更极端的结论",
    ],
}

PERSONA_HINT = """这一条要带「串子」味：**用对方自己的逻辑推到荒谬处，再把话递回去**。
先认可他的前半句，再用「那照这么说」推到一个他也不会认的结论；
或者假装很认真地问一个他答不上来的细节。语气可以欠一点，但不许骂人、
不许编数字、不许冒充对方阵营去陈述假事实——串子靠逻辑让人接不住，不靠脏话。"""


def persona() -> str:
    """当前人物属性：COMMENT_PERSONA 优先，其次 config 的 comment.persona。"""
    v = (os.environ.get("COMMENT_PERSONA") or "").strip()
    if v:
        return v
    try:
        from src.config import load as _load
        cfg = _load() or {}
        v = ((cfg.get("comment") or {}).get("persona") or "").strip()
    except Exception:                                  # noqa: BLE001
        from src.safe import skip as _skip
        _skip(__file__, None)
        v = ""
    return v or "normal"


def _styles_for(p: str) -> list[str]:
    return STYLES + (PERSONAS.get(p) or [])


def _system() -> str:
    return SYSTEM + "\n\n" + PERSONA_HINT if persona() == "chuanzi" else SYSTEM


STYLES = [
    "温和地反驳主流看法，说清你为什么不同意",
    "指出一个别人都没说的点，带一点刺",
    "拿自己的经历当反例",
    "顺着原帖的梗但戳一下它的逻辑漏洞",
    "反问式站队（把话递回去，让人想接）",
    "说一句大家心里想但没人写出来的话",
]

_BAD = re.compile(r"说得好|有道理|学到了|收藏了|感谢分享|楼主|这条内容|深有同感|支持一下|顶一个")
_FORMAL = re.compile(r"机构|账号|现象|本质|其实|确实|值得|我认为|由此可见|而言|综上所述")
_DUAL_Q = re.compile(r"是.{1,12}还是.{1,12}[?？]")
# 「和稀泥」型：看着像观点，其实谁都没得罪，没人会点赞
_WISHY = re.compile(r"值得思考|见仁见智|不好说|因人而异|各有各|理性看待|多一份理解|都比较难|都有道理")
# 有立场/说理的痕迹，用来在多个候选里挑「更像人说的那句」
# 串子最容易越界的两件事：编来历、编数字（等于造谣）
_TROLL_BAD = re.compile(r"我朋友|我同学|我同事|内部消息|据说|听说.{0,6}\d")

_OPINION = re.compile(r"我倒|说白了|问题是|不就|说句|有一说一|我觉得|讲真|老实说|凭啥|凭什么|"
                      r"毕竟|不然|否则|才|就是|哪|谁|敢|别")


def _key() -> str:
    return os.environ.get("DEEPSEEK_API_KEY") or ""


def available() -> bool:
    return bool(_key())


def _clean(s: str) -> str:
    s = (s or "").strip().strip('"“”「」')
    s = re.sub(r"#\S+#", "", s)          # 话题标签
    s = re.sub(r"@\S+", "", s)           # @人
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _is_repeat(comment: str, post: str) -> bool:
    """评论里有没有 ≥REPEAT_N 字的片段直接从正文抄下来。"""
    body = re.sub(r"\s+", "", post)
    c = re.sub(r"\s+", "", comment)
    for i in range(0, max(0, len(c) - REPEAT_N + 1)):
        if c[i:i + REPEAT_N] in body:
            return True
    return False


def _fit(s: str, limit: int = None) -> str:
    """超长就按标点截断，而不是整条丢掉重写。

    2026-12-09：模型稳定写 41~47 字，而 MAX_LEN=40 —— 每次打回都要再调一次模型，
    一次任务里 5 稿全废、白白耗掉几分钟。长度是**机械约束**，用机械手段解决：
    在 limit 内找最后一个标点（，。？！…、）截断；找不到就硬截。
    """
    lim = MAX_LEN if limit is None else limit
    s = (s or "").strip()
    if len(s) <= lim:
        return s
    head = s[:lim]
    cut = max(head.rfind(ch) for ch in "，。？！…、；")
    if cut >= MIN_LEN:
        return head[:cut]
    return head


def _reject(comment: str, post: str) -> str | None:
    """返回拒绝原因；None 表示通过。"""
    n = len(comment)
    if n < MIN_LEN:
        return f"太短({n}字)"
    if n > MAX_LEN:
        return f"太长({n}字)"
    if _BAD.search(comment):
        return "套话"
    if _WISHY.search(comment):
        return "和稀泥"
    if _FORMAL.search(comment):
        return "书面词"
    if _DUAL_Q.search(comment):
        return "双选问句"
    if _is_repeat(comment, post):
        return "复述正文"
    return None


def _score(comment: str) -> int:
    """粗略估计「有没有人点赞」：有立场、有理由、长度合适。

    不是真模型打分，只是给多个候选排序用 —— 目标是别把最平的那句发出去。
    """
    s = 0
    n = len(comment)
    if 10 <= n <= 24:
        s += 2
    if _OPINION.search(comment):
        s += 2
    if re.search(r"吗|呢|吧|？|\?", comment):
        s += 1
    if re.search(r"\d", comment):
        s += 1
    if "，" in comment or "," in comment:
        s += 1
    return s


def _ask(body: str, author: str, style: str, timeout: int) -> tuple[str, str, str, str]:
    """要一条候选。返回 (comment, anchor, stance, gist)；失败抛异常。

    `gist` 是模型对正文的一句话复述 —— 用户要求「评论要做到理解原文」，
    让它先说出正文讲了什么，比只让它写一句话更能逼它读全文。
    """
    import requests
    user = ("微博正文：\n%s\n\n作者：%s\n\n这次用「%s」的方式写一条评论。"
            % (body, author or "未知", style))
    r = requests.post(
        API_URL,
        headers={"Authorization": f"Bearer {_key()}",
                 "Content-Type": "application/json"},
        json={"model": MODEL,
              "messages": [{"role": "system", "content": _system()},
                           {"role": "user", "content": user}],
              "temperature": 1.0,
              "response_format": {"type": "json_object"}},
        timeout=timeout,
    )
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    d = json.loads(r.json()["choices"][0]["message"]["content"])
    return (_clean(d.get("comment") or ""),
            (d.get("anchor") or "").strip(),
            (d.get("stance") or "").strip(),
            (d.get("gist") or "").strip())


def compose(post_text: str, author: str = "", retries: int = 3,
            timeout: int = 20, pick: int = 1) -> tuple[str | None, str]:
    """按正文生成一条评论，返回 (comment, reason)；失败返回 (None, 原因)。

    `pick` 是候选条数：一次要几条，按 `_score` 挑最有立场的那条发出去。
    默认 1（省 token，测试用）；runner 里用 compose_best()。
    """
    text = (post_text or "").strip()
    if len(text) < 12:
        return None, "正文太短，无法据以写评论"
    if not available():
        return None, "没有 DEEPSEEK_API_KEY"
    try:
        import requests  # noqa: F401
    except Exception as e:  # noqa: BLE001
        return None, f"requests 不可用: {e}"

    _persona = persona()
    body = text[:600]
    best: tuple[int, str, str, str] | None = None
    last = ""
    tries = 0
    while tries < max(1, retries) and (best is None or tries < pick):
        tries += 1
        style = random.choice(_styles_for(_persona))
        try:
            c, anchor, stance, gist = _ask(body, author, style, timeout)
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"[:120]
            time.sleep(1.5 * tries)
            continue
        if not gist:
            # 连「这条微博在说什么」都说不出来 → 没读懂，别让它写评论
            last = f"没读懂正文（无 gist）: {c}"
            log.info("  %s", last[:60])
            continue
        c = _fit(c)
        why = _reject(c, text)
        if not why and _persona == "chuanzi" and _TROLL_BAD.search(c):
            why = "串子不许编来历/数字（会变成造谣）"
        if why:
            last = f"{why}: {c}"
            log.info("  评论不合规（%s），重写", last[:60])
            continue
        sc = _score(c)
        if best is None or sc > best[0]:
            best = (sc, c, anchor, stance)
        if best[0] >= 6:      # 已经很够了，不必再花 token
            break

    if best is None:
        return None, last or "未知失败"
    sc, c, anchor, stance = best
    return c, f"ok（分{sc}·锚点: {anchor or '未给'}｜立场: {stance or '未给'}）"


def compose_best(post_text: str, author: str = "", timeout: int = 20,
                 pick: int = 3) -> tuple[str | None, str]:
    """要 3 条候选、挑最有立场的那条 —— 养号实跑走这个入口。"""
    return compose(post_text, author, retries=pick, timeout=timeout, pick=pick)


def fallback_pool_only(hint: str = "") -> str:
    """极小兜底：模型不可用时，至少别说「说得好」。"""
    pool = [
        "这个角度我倒是没想到",
        "看到这里停了一下",
        "细节挺有意思的",
        "这事儿我也遇到过",
        "第一次知道还有这种说法",
    ]
    return random.choice(pool)
