"""微博「社区附注」（`#微博附注#`）的抓取与解析。

微博的附注是社区协作核查：用户对一条博文提交背景补充，经平台审核后显示在
博文下方，文本以 `#微博附注#` 开头。

这是**平台自带、经过审核**的核查数据 —— 比我们自己手写 facts.yaml 可靠，
比现场搜到的辟谣帖干净（辟谣帖是普通用户说的，附注是审核过的）。而且它
是结构化的：一段附注里几乎总有「被核查的断言原文 + 判定 + 依据」三件套。

实测样本：

    #微博附注#经核实，违规用户@套公式滴神 多次煽动群体对立情绪...
    #微博附注#视频原文澄清：本片段为阿什拉夫采访原声...网传"阿什拉夫称梅西
                摧毁球队"属于歪曲、二次加工
    #微博附注#博主称"一名俄罗斯妇女跪地哀求不要抓她丈夫上战场"不实。据@新京报
                视频："乌克兰女子跪地哀求征兵人员放过丈夫"。

把这三件套抽出来，就是一条可以直接进事实库的条目 —— 不需要人写。
"""
from __future__ import annotations
from src.endpoints import E

import json
import re
import time
from dataclasses import asdict, dataclass, field

from .rumor import parse_time
from src import safe

# 附注正文的固定前缀
RE_NOTE = re.compile(r"#\s*微博附注\s*#\s*(.+)", re.S)

# 判定词 → 结论类型。顺序有意义：「不实」比「澄清」强。
VERDICT_WORDS: list[tuple[str, str]] = [
    ("纯属虚构", "refuted"),
    ("无稽之谈", "refuted"),
    ("查无此", "refuted"),
    ("并非真实", "refuted"),
    ("不是真实", "refuted"),
    ("AI生成", "refuted"),
    ("AI 生成", "refuted"),
    ("AI合成", "refuted"),
    ("AI 合成", "refuted"),
    ("合成图", "refuted"),
    ("P图", "refuted"),
    ("PS过", "refuted"),
    ("不实", "refuted"),
    ("造谣", "refuted"),
    ("虚假", "refuted"),
    ("谣言", "refuted"),
    ("捏造", "refuted"),
    ("歪曲", "distorted"),
    ("曲解", "distorted"),
    ("断章取义", "distorted"),
    ("二次加工", "distorted"),
    ("移花接木", "distorted"),
    ("拼接", "distorted"),
    ("否认", "distorted"),
    ("澄清", "clarified"),
    ("原文", "clarified"),
    ("经核实", "verified"),
]

# 被核查的断言原文：中文引号 / 直角引号 / 英文引号 / 方头括号都见过
RE_CLAIM_QUOTE = re.compile(r"[「“\"『【]([^」”\"』】]{6,140})[」”\"』】]")
# 没有引号时的兜底：从「网传/传言」这类引子后面抽到第一个标点
RE_CLAIM_LEAD = re.compile(r"(?:网传|传言|有消息称|据传|流传)([^，。；！？\n]{6,60})")
# 依据来源：@某个机构/媒体
RE_SOURCE_AT = re.compile(r"@([\u4e00-\u9fa5A-Za-z0-9_\-]{2,30})")
# 断言原文里带这些词的，说明抽到的其实是辟谣语而不是谣言（见 to_facts 的说明）
RE_CLAIM_NEG = re.compile(
    r"(?:\bAI\b|AI生成|AI 生成|AI合成|是否|并非|不是|假的|不实|辟谣|澄清|否认|"
    r"谣言|为谣言|系谣言|造谣|合成图|P图|纯属虚构|无稽之谈)")
# 一条帖子自己在辟谣/质疑时，不能算作在传这条谣言。
# 附注转出来的事实必须带这组豁免词，否则软匹配会把辟谣帖判成传谣帖。
RE_EXEMPT_BODY = re.compile(
    r"(?:不实|辟谣|假的|并非真实|纯属虚构|无稽之谈|查无此|澄清|否认|造谣|"
    r"是谣言|系谣言|AI生成|AI 生成|AI合成|合成图|P图|反向图片搜索)")

# 抽主体用的停用词（附注句子里这些不是主体）
SUBJ_STOP = {
    "网传", "博主", "视频", "原文", "本片段", "该", "此", "其", "有关", "相关",
    "一名", "上述", "内容", "信息", "说法", "图片", "照片", "消息",
}


@dataclass
class Note:
    """一条解析后的社区附注。"""
    post_id: str
    author: str
    when: str
    ts: float
    text: str          # 附注正文（已去掉 #微博附注# 前缀）
    claim: str         # 被核查的断言原文，抽不到就为空
    verdict: str       # refuted / distorted / clarified / verified / unknown
    verdict_word: str  # 命中的具体判定词
    source: str        # 依据来源（@xxx）
    url: str

    def key(self) -> str:
        return f"note:{self.post_id}"


def parse(text: str) -> tuple[str, str, str, str]:
    """从一段附注正文里抽 (claim, verdict, verdict_word, source)。

    抽不到断言原文时 claim 为空 —— 这种附注仍然有用（它至少说明「这个说法
    出过问题」），但没法当精确匹配模式用。
    """
    body = text.strip()
    m = RE_NOTE.search(body)
    if m:
        body = m.group(1).strip()

    verdict, word = "unknown", ""
    for w, v in VERDICT_WORDS:
        if w in body:
            verdict, word = v, w
            break

    claim = ""
    quotes = [q.strip() for q in RE_CLAIM_QUOTE.findall(body) if len(q.strip()) >= 6]
    if quotes:
        # 取最长的一段 —— 附注里短引号往往是「不实」这类判定词本身
        claim = max(quotes, key=len)
    else:
        # 没有引号时退回「网传 X 是假的」这个句式：X 就是被核查的断言
        m2 = RE_CLAIM_LEAD.search(body)
        if m2:
            claim = m2.group(1).strip()

    src = ""
    ats = RE_SOURCE_AT.findall(body)
    if ats:
        src = ats[0]
    return claim, verdict, word, src


def fetch(client, queries: list[str] | None = None, pages: int = 2,
          per_query: int = 20, pace: float = 1.5, log=print) -> list[Note]:
    """抓一批社区附注。返回按时间倒序的 Note 列表（按 post_id 去重）。"""
    qs = queries or [
        "#微博附注#",
        "#微博附注# 不实",
        "#微博附注# 辟谣",
        "#微博附注# 澄清",
        "#微博附注# 造谣",
    ]
    out: dict[str, Note] = {}
    for q in qs:
        n = 0
        for page in range(1, pages + 1):
            try:
                mbs = client.search(q, page)
            except Exception as e:  # noqa: BLE001
                log(f"    [note] 检索失败 {q} p{page}: {e}")
                continue
            for mb in (mbs or [])[:per_query]:
                pid = str(mb.get("id") or mb.get("mid") or "")
                if not pid or pid in out:
                    continue
                raw = re.sub(r"<[^>]+>", "", mb.get("text") or "")
                if "微博附注" not in raw:
                    continue
                claim, verdict, word, src = parse(raw)
                u = mb.get("user") or {}
                ts = 0.0
                raw_time = str(mb.get("created_at") or "")
                if raw_time:
                    dt = parse_time(raw_time)
                    if dt:
                        ts = dt.timestamp()
                out[pid] = Note(
                    post_id=pid, author=u.get("screen_name") or "",
                    when=time.strftime("%m-%d %H:%M", time.localtime(ts)) if ts else "",
                    ts=ts,
                    text=RE_NOTE.sub(r"\1", raw).strip()[:400],
                    claim=claim, verdict=verdict, verdict_word=word,
                    source=src, url=f'{E.base.m}/detail/{pid}',
                )
                n += 1
            time.sleep(pace)
        log(f"    [note] 「{q}」→ 新增 {n} 条")
    return sorted(out.values(), key=lambda x: -x.ts)


def to_facts(notes: list[Note], subject: str = "") -> list[dict]:
    """把附注转成 facts.yaml 的条目格式。

    只收 refuted / distorted 且抽到了断言原文的 —— 没有原文就没法做匹配，
    有原文没有判定就是「补充说明」而不是「核查结论」，两者都不能当事实用。

    还有一道必须的过滤：**断言原文里自己带否定词的要丢掉**。
    附注有两种写法：
      ① `博主称"俄罗斯妇女跪地哀求"不实`  —— 引号里是谣言，可以直接用
      ② `网传贝索斯植发后的照片是AI生成的，并非真实影像` —— 附注自己在辟谣，
         抽出来的「断言」其实是辟谣语；拿它当 pattern 会把辟谣帖判成传谣
    没有引号时只能靠这条启发式分开两者，宁可漏，不可反。

    `known_at` 用附注发布的时间：在它之前发的帖子，不能用它定罪。
    """
    facts = []
    for n in notes:
        if n.verdict not in ("refuted", "distorted"):
            continue
        if not n.claim or len(n.claim) < 6:
            continue
        if RE_CLAIM_NEG.search(n.claim):
            continue
        # 断言原文里没提到主体，说明引号抽错了地方。
        # 实测踩过：「贝索斯否认豪掷6亿美元娶新妻」这条附注里最长的一段引号是
        # 阿克曼的论证（「这不可信，除非你为每位客人都买一套房子…」），
        # 跟被核查的断言无关，抽出来会当成本案的事实用。
        if subject and len(subject) >= 2 and subject[:2] not in n.claim:
            continue
        # 断言原文本身当匹配模式。去掉引号内可能干扰正则的字符。
        pattern = re.escape(n.claim[:40]).replace(r"\ ", r"\s*")
        # known_at 必须是带年份的完整时间（FactBase 用 %Y-%m-%d %H:%M 解析），
        # Note.when 是给人看的「11-04 11:14」，不能直接拿去当时间戳用。
        known = (time.strftime("%Y-%m-%d %H:%M", time.localtime(n.ts))
                 if n.ts else "")
        facts.append({
            "id": n.key(),
            "subject": n.claim[:40],
            # 抽到的原文当软匹配指纹：网友转述不会一字不差，2-gram 覆盖率比正则稳
            "soft_claim": n.claim[:60],
            "wrong_patterns": [pattern],
            # 断言原文和辟谣语必然共享大量字词（「X 植发」vs「X 植发照片是AI生成的」），
            # 软匹配两边都会命中 —— 必须让正文自己带否定词的帖先被豁免掉，
            # 否则辟谣帖会被判成传谣帖。
            "exempt_patterns": [RE_EXEMPT_BODY.pattern],
            "correct": f"社区附注判定为「{n.verdict_word}」：{n.text[:120]}",
            "source": f"{n.author} {n.when} {n.url}" + (f"（依据 @{n.source}）" if n.source else ""),
            "known_at": known,
            "kind": "note",
        })
    return facts


def save(notes: list[Note], path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for n in notes:
            f.write(json.dumps(asdict(n), ensure_ascii=False) + "\n")


def load(path) -> list[Note]:
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    out.append(Note(**json.loads(line)))
    except FileNotFoundError as e:
        safe.skip(__file__, e)
        pass
    return out
