"""小红书版图文：同一个点评，换一套「规矩」再发一遍。

和微博的差别不是平台口味，是**硬性格式**：
- 标题**必填**，≤20 字（微博没有标题，所以微博版的第一句不能直接当标题）；
- 正文 ≤1000 字，**不能带外链**，话题标签写在正文末尾、以 `#` 开头；
- 图片 **3:4 竖版**（1080×1440），第一张是封面，读者在信息流里只看得到封面；
- 标签 5~10 个，小红书按标签做分发，标签太泛会被判定「蹭流量」。

所以这里做三件事：改标题、并入正文、挑标签。**文案由规则生成，可关掉 AI**：
模型改写会引入「小红书腔」，反而稀释观点；默认只做切分与拼接。
"""
from __future__ import annotations

import re

TITLE_MAX = 20         # 小红书标题硬上限
BODY_MAX = 1000        # 正文硬上限
TAGS_MIN, TAGS_MAX = 5, 10

# 议题 → 小红书侧的标签（与微博那套分开：小红书靠标签分发，
# 泛标签流量大但竞争也大，所以一条里「窄标签 + 中标签 + 宽标签」各占一些）
XHS_TAGS: dict[str, tuple[str, ...]] = {
    "女权主义": ("女性主义", "女性成长", "girlstalk", "性别观察", "女性议题"),
    "激女": ("女性主义", "girlstalk", "性别观察", "女性议题", "独立思考"),
    "GHG": ("女性互助", "girlstalk", "女性成长", "女性议题", "姐妹互助"),
    "全女": ("女性空间", "女性成长", "girlstalk", "女性议题", "生活方式"),
    "大女主": ("女性叙事", "女性成长", "影视剧吐槽", "追剧", "女性议题"),
    "打拳": ("性别观察", "女性议题", "girlstalk", "网络观察", "独立思考"),
    "彩礼": ("彩礼", "婚恋观", "婚姻", "情感树洞", "两性关系"),
    "月经": ("月经羞耻", "女性健康", "生理期", "女性议题", "身体自主"),
    "卫生巾": ("女性健康", "月经羞耻", "女性议题", "身体自主", "好物分享"),
    "全职妈妈": ("全职妈妈", "育儿", "家庭分工", "女性成长", "生活方式"),
    "隐形家务": ("家务分工", "婚姻", "家庭", "情感树洞", "女性议题"),
    "留学生": ("留学生", "海外生活", "教育", "成长记录", "经验分享"),
    "宠物动保": ("宠物", "动物保护", "流浪动物", "养宠日常", "热搜观察"),
    "同性恋": ("性少数", "平权", "情感树洞", "性别观察", "独立思考"),
    "生孩子警告": ("生育", "女性议题", "婚育", "女性成长", "情感树洞"),
    "隐形弟弟": ("原生家庭", "家庭", "性别观察", "情感树洞", "成长记录"),
}

FALLBACK_TAGS = ("热搜观察", "网友热议", "互联网观察", "情绪树洞", "独立思考")

# 正文开头那句「引子」：小红书读者先看第一行决定要不要点开
HOOKS = (
    "刷到这条的时候我愣了三秒。",
    "今天又见识了一种新的逻辑。",
    "有些话看完真的会沉默一下。",
    "这条我反复看了两遍才反应过来他在说什么。",
)

RE_CLAUSE = re.compile(r"[，。！？；：\n]")
# 点评常见的开场连接词：分句太短时先剥掉再取
RE_LEAD = re.compile(
    r"^(?:按(?:这|这个|照)?(?:逻辑|思路|说法|标准)?[，,、]?"
    r"|顺着(?:这个|这)?(?:逻辑|思路)?[，,、]?"
    r"|既然|要是|如果|所以|那么|于是|然后|讲真|说实话|说真的)[，,、\s]*")


def title_of(talk: str, max_len: int = TITLE_MAX, min_len: int = 8) -> str:
    """从点评里切一个标题。

    三步：剥开场连接词 → 取第一分句；**分句太短就并到第二分句**
    （首版只取第一分句，结果「按这逻辑」四个字当了标题，信息量为零）。
    仍然超长再按顿号/逗号退，最后硬截。
    """
    t = (talk or "").strip().replace("\n", " ")
    if not t:
        return "网友的脑回路又超前了"
    t = RE_LEAD.sub("", t) or t
    clauses = [c.strip(" 　，。！？…—") for c in RE_CLAUSE.split(t)]
    clauses = [c for c in clauses if c]
    head = clauses[0] if clauses else t
    for nxt in clauses[1:]:
        if len(head) >= min_len:
            break
        cand = head + "，" + nxt
        if len(cand) > max_len:
            break
        head = cand
    if len(head) > max_len:
        for sep in ("、", " ", "—", "，"):
            if sep in head:
                cand = head.split(sep)[0]
                if min_len <= len(cand) <= max_len:
                    return cand
        head = head[:max_len]
    return head or t[:max_len]


def tags_of(topic: str, n: int = TAGS_MAX) -> list[str]:
    """挑标签：议题标签优先，再补泛标签，去重后截到 n 个。"""
    out: list[str] = []
    for t in XHS_TAGS.get((topic or "").strip(), ()):
        if t not in out:
            out.append(t)
    for t in FALLBACK_TAGS:
        if len(out) >= n:
            break
        if t not in out:
            out.append(t)
    return out[:n]


def body_of(talk: str, text_orig: str, topic: str = "", tags: list[str] | None = None,
            hook: str = "", credit: str = "图源微博 · 侵删", max_len: int = BODY_MAX) -> str:
    """拼正文：引子 + 点评 + 原帖一句话引用 + 标签行。

    引用原帖是「有出处」的意思，也是小红书读者最爱看的部分（他们不点图里的字）。
    但只引用前 60 字——整段搬过来会变成「搬运」，这条线本来就是做点评不做搬运。
    """
    hook = hook or HOOKS[abs(hash(talk or "")) % len(HOOKS)]
    tags = tags if tags is not None else tags_of(topic)
    quote = re.sub(r"\s+", " ", (text_orig or "").strip())[:60]
    parts = [hook, "", (talk or "").strip()]
    if quote:
        parts += ["", f"原帖那句：「{quote}…」"]
    parts += ["", credit]
    if tags:
        parts += ["", " ".join(f"#{t}" for t in tags)]
    body = "\n".join(parts).strip()
    if len(body) > max_len:
        # 超长先砍引用，再砍标签（标题已经承担了钩子）
        parts = [hook, "", (talk or "").strip(), "", credit,
                 "", " ".join(f"#{t}" for t in tags[:TAGS_MIN])]
        body = "\n".join(parts).strip()[:max_len]
    return body


def strip_tags(talk: str) -> str:
    """剥掉微博正文末尾那串 `#话题#`：小红书要自己的一套标签。

    首版忘了在**封面**上剥（只在正文里剥），于是封面底部挂着三个微博话题，
    截图风格立刻破功——封面用的必须和正文同一份文本。
    """
    return re.sub(r"(?:\s*#[^#\s]{1,20}#)+\s*$", "", (talk or "").strip()).strip()


def compose(rec: dict) -> dict:
    """从 `talk_queue` 的一条记录生成小红书图文包。"""
    talk = strip_tags(rec.get("text_final") or rec.get("talk") or "")
    topic = rec.get("topic") or ""
    tags = tags_of(topic)
    title = title_of(talk)
    body = body_of(talk, rec.get("text_orig") or "", topic, tags)
    return {"title": title, "body": body, "tags": tags,
            "topic": topic, "src_mid": str(rec.get("mid") or ""),
            "name": rec.get("name") or "", "when": rec.get("when") or ""}


def check(pkg: dict) -> list[str]:
    """发布前自检（对应平台硬限制，不满足就不该发）。"""
    bad = []
    if not pkg.get("title"):
        bad.append("没有标题（小红书必填）")
    if len(pkg.get("title") or "") > TITLE_MAX:
        bad.append(f"标题 {len(pkg['title'])} 字，超过 {TITLE_MAX}")
    if len(pkg.get("body") or "") > BODY_MAX:
        bad.append(f"正文 {len(pkg['body'])} 字，超过 {BODY_MAX}")
    n = len(pkg.get("tags") or [])
    if not (TAGS_MIN <= n <= TAGS_MAX):
        bad.append(f"标签 {n} 个，应在 {TAGS_MIN}~{TAGS_MAX}")
    if "http" in (pkg.get("body") or ""):
        bad.append("正文含外链（小红书会限流）")
    if "@" in (pkg.get("body") or ""):
        bad.append("正文含 @（跨平台账号不存在）")
    return bad
