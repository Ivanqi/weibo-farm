"""辟谣条目的解析与落库（2026-12-02）。

为什么不去抓「辟谣」：库里本来就躺着这些帖 —— 近 3 天 `hot_posts` 里
241 条含「辟谣」字样、其中 97 条是微博官方的日汇总贴（`#联合辟谣# #微博辟谣#`
`#今日辟谣#`）。但它们**不是**「某条说法不实」的一块，而是一天打包几十条，
而且搜索接口只给前 150 字（后面是「…全文」）。
所以两步：①要全文（`statuses/extend`，1 请求/条）②从全文里拆条目。

条目形态（实测）：
    #联合辟谣##微博辟谣#【#话题#】11月27日，兰州大学发布严正声明称，……
    【#湖南常德石门桔子含致癌物不实#】近日，有网民发布……
拆法：先用【…】切块，块内去掉话题标签，剩下的「。；\n」再切；
每块必须带否定词或声明词，否则可能是普通新闻。
"""

from __future__ import annotations

import html
import re

from src import times as T

COLL = "debunk_items"

RE_ROUNDUP = re.compile(r"联合辟谣|微博辟谣|今日辟谣|网络辟谣标签|辟谣标签")
RE_BLOCK = re.compile(r"[【\[]([^】\]]{4,120})[】\]](.*?)(?=[【\[]|$)", re.S)
RE_TAG = re.compile(r"#[^#\s]{1,30}#")
RE_TAGS = re.compile(r"<[^>]+>")
RE_DENY = re.compile(r"不实|系谣言|假的|虚假|谣言|从未|严正声明|澄清|否认|不存在")
RE_SPLIT = re.compile(r"[。；;\n]+")

MIN_ITEM, MAX_ITEM = 8, 120
# 科普/提示类不是辟谣条目（实测：应急管理号的「洗浴场所火灾特点」「如何逃生」被当条目收进来了）
RE_VAGUE = re.compile(r"^(?:经核实|经查|核实|据了解|据查)?[，,]?(?:该|此)?(?:信息|消息|说法|传言)?"
                      r"[，,]?(?:为|系)?(?:不实|虚假|谣言|误传)(?:信息|消息)?$")
RE_NOISE = re.compile(r"提示|须知|如何|逃生|防范|注意|科普|戳下图|请查收")


def plain(text: str) -> str:
    return html.unescape(RE_TAGS.sub("", text or "")).strip()


def is_roundup(text: str) -> bool:
    """是不是「一天打包多条」的辟谣汇总贴。"""
    t = text or ""
    return bool(RE_ROUNDUP.search(t)) and ("辟谣" in t)


def items_of(text: str, trusted: bool = False) -> list[str]:
    """把一条汇总贴拆成条目。trusted=True 时（正文已确认是辟谣汇总）不再要求每条都带否定词。"""
    t = plain(text)
    out: list[str] = []
    blocks = RE_BLOCK.findall(t)
    if not blocks:
        blocks = [("", t)]
    for head, body in blocks:
        head_clean = RE_TAG.sub("", head).strip()
        for seg in RE_SPLIT.split(body):
            seg = RE_TAG.sub("", seg).strip()
            if not seg:
                continue
            cand = (head_clean + " " + seg).strip() if head_clean and seg.startswith(("近日", "近期", "有网民", "网传")) else seg
            # 汇总体常见写法：【网传“X”】经核实为不实信息。 —— 条目是 X（在标题里），
            # 正文那句「经核实为不实信息」单独拿出来没有任何信息量（2026-12-03 实测）。
            if head_clean and RE_VAGUE.match(seg):
                cand = head_clean
            if not (MIN_ITEM <= len(cand) <= MAX_ITEM):
                continue
            if RE_NOISE.search(cand):
                continue
            # trusted 只在「这个块的话题标签本身就在说辟谣/不实」时才放宽：
            # 汇总贴里也常夹带科普与提示，一律信任会把噪声当辟谣条目。
            # 汇总贴的否认词常在正文（【网传“X”】经核实为不实信息），
            # 只看标题会把整块丢掉（2026-12-03 实测）。
            relax = trusted and bool(RE_DENY.search(head_clean) or RE_DENY.search(body))
            if not relax and not RE_DENY.search(cand):
                continue
            if cand.count("…") or cand.endswith("全文"):
                continue
            out.append(cand)
    # 保序去重
    return list(dict.fromkeys(out))


def parse(row: dict, long_text: str = "") -> dict:
    """一条汇总贴 → {mid, name, when_ts, n_items, items[]}。"""
    txt = long_text or str(row.get("text") or "")
    its = items_of(txt, trusted=True)
    return {"mid": str(row.get("mid") or ""), "name": str(row.get("name") or ""),
            "when_ts": T.pub_ts(row) or 0.0, "n_items": len(its), "items": its}


def _ents(text: str) -> set[str]:
    """粗粒度实体：连续 2~6 个汉字里挑出「像名字/地名/机构」的片段。

    不追求准，只要能回答「这条辟谣说的和这条热搜说的是不是同一个东西」。
    实测 `哈尔滨洗浴中心` vs `哈尔滨一洗浴中心多人一氧化碳中毒` 有 `洗浴中心` 这个共同片段。
    """
    t = RE_TAG.sub("", plain(text))
    out = set()
    for chunk in re.split(r"[^一-龥A-Za-z0-9]+", t):
        for n in (2, 3, 4, 5, 6):
            for i in range(0, max(0, len(chunk) - n + 1)):
                out.add(chunk[i:i + n])
    return out


RE_DATE = re.compile(r"\d{1,2}月\d{1,2}日|\d{4}年|\d{1,2}:\d{2}|\d+")


def _body(text: str) -> str:
    """匹配用的正文：去掉日期与数字。

    踩过：`11月27日`（7 字）曾让「兰州大学声明」和「A股月线收阳」配成一对 ——
    六字公共片段全是日期，说明「共享 6 字」这条判据必须先剔掉数字。
    """
    return RE_DATE.sub("", plain(text))


def match_item(item_text: str, target: str, min_shared: int = 6) -> int:
    """item 与 target 共享的最长连续片段长度（用来判「同一件事」）。"""
    a, b = _body(item_text), _body(target)
    if len(a) < 6 or len(b) < 6:
        return 0
    best = 0
    lo, hi = 6, min(len(a), len(b))
    while lo <= hi:                      # 二分最长公共片段（够用且不慢）
        mid = (lo + hi) // 2
        grams = {a[i:i + mid] for i in range(0, len(a) - mid + 1)}
        if any(g in b for g in grams):
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    return best


RE_SLOGAN = re.compile(r"宣传视频|不造谣|不信谣|不传谣|出一出戏|一出大戏|倡议|公益广告")
# 法条/科普废话：不含具体说法，只讲「造谣要罚」，曾把「朝鲜代表团启程」和它配成一对
RE_LAW = re.compile(r"中华人民共和国|治安管理处罚法|刑法|依据《|予以处罚|行政拘留|公安机关可|依法查处")


def match(items: list[dict], target: str, need: int = 8,
          skip_denied_target: bool = True) -> list[dict]:
    """从辟谣条目里找「同一条热搜/说法」的条目。

    两条过滤（都是实测加的）：
    - 条目必须是「否认某说法」，不是宣传口号（`不造谣不传谣` 那种，曾把校园法治宣传
      和辟谣配在一起）；
    - 目标本身如果已经是辟谣帖（含否定词），它不需要被「辟谣」，跳过。
    """
    if skip_denied_target and RE_DENY.search(plain(target)):
        return []
    out = []
    for it in items:
        t = str(it.get("text") or "")
        if RE_SLOGAN.search(t) or not RE_DENY.search(t):
            continue
        if RE_LAW.search(t):
            continue                     # 法条型条目一律不参与配对（它不含具体说法）
        if match_item(t, target, min_shared=need) >= need:
            out.append(it)
    return out

# ---- 锚点匹配（2026-12-03）---------------------------------------------
# 为什么不用「共享 6 字」：中文长句里 6 个字的重合纯属偶然。
# 实测「哈哈哈哈哈哈挺好看的」配上了「…后来我选了离职哈哈哈」，13 对全是假的。
# 判「同一件事」的锚点必须是**可核查的对象**：数字、机构/地名、引号里的说法。
RE_AN_NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:万|亿|千|元|人|岁|%|小时|分钟|公里|吨)")
RE_AN_ORG = re.compile(r"[一-龥]{2,10}(?:局|委|办|公司|集团|法院|检察院|大学|学院|"
                       r"医院|政府|中心|协会|银行|警方|支队|分局|平台|学校|机场)")
RE_AN_NAME = re.compile(r"[一-龥]{2,4}(?=辟谣|否认|澄清|回应|声明)")
RE_AN_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9]{2,12}")
RE_AN_QUOTE = re.compile(r"[「“\"《]([^」”\"》]{2,24})[」”\"》]")


def anchors(text: str) -> set[str]:
    """抽出可核查的锚点（数字归一化、机构名、引号内说法）。"""
    t = plain(text or "")
    out: set[str] = set()
    # 日期不是锚点：`12月`/`11月30日` 这种「数字」在任何两条新闻里都会重合，
    # 拿它当锚点会配出 288 对全假的（2026-12-03 实测）。先剔日期再抽数字。
    t_num = RE_DATE.sub(" ", t)
    for m in RE_AN_NUM.finditer(t_num):
        out.add(re.sub(r"\s+", "", m.group(0)))
    for m in RE_AN_ORG.finditer(t):
        out.add(m.group(0))
    for m in RE_AN_NAME.finditer(t):
        out.add(m.group(0))
    for m in RE_AN_LATIN.finditer(t):
        w = m.group(0)
        # 小写单词（Love/Reaction/tion）不是专名，当锚点会配出满屏假对（实测 23 对全假）
        if w[0].isupper() and (len(w) >= 4 or w.isupper()) and w.lower() not in ("http", "https"):
            out.add(w)
    for m in RE_AN_QUOTE.finditer(t):
        q = re.sub(r"\s+", "", m.group(1))
        if len(q) >= 2:
            out.add(q)
    return out


def match_anchored(denial: str, target: str, min_shared: int = 5) -> dict:
    """否认句 ↔ 说法：**必须先共享锚点**，再看正文重叠。

    返回 {ok, shared, overlap}。shared 为空 = 不是同一件事，直接判否。
    """
    a1, a2 = anchors(denial), anchors(target)
    shared = _shared_anchors(a1, a2)
    if not shared:
        return {"ok": False, "shared": set(), "strong": [], "overlap": 0}
    ov = match_item(denial, target, min_shared=min_shared)
    # 判定：锚点够「具体」就算同一件事（≥4 字，或纯数字 ≥3 位）；
    # 只共享「中心/公司」这种通用后缀一律不算——那是巧合，不是同一件事。
    strong = [x for x in shared
              if x not in GENERIC_ANCHORS
              and not any(g in x for g in GENERIC_ANCHORS)
              and (len(_norm_ent(x)) >= 4 or (x[:1].isdigit() and len(x) >= 3))]
    return {"ok": bool(strong), "shared": shared, "strong": strong, "overlap": ov}

def _lcs(a: str, b: str) -> int:
    """最长公共子串长度（锚点之间允许措辞不同：`哈尔滨涉事洗浴中心` vs `哈尔滨一洗浴中心`）。"""
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


GENERIC_ANCHORS = {"专案组正在侦办", "正在侦办", "上市公司", "专案组", "正在侦办", "相关部门", "当地政府", "有关方面",
                  "工作人员", "负责人", "有关部门", "公安机关", "事发地", "现场"}
RE_FILLER = re.compile(r"网传|涉事|相关|该|一|某|近日|昨日|今日|有|称|消息")
def _norm_ent(x: str) -> str:
    return RE_FILLER.sub("", x)


def _shared_anchors(a1: set[str], a2: set[str], min_len: int = 4) -> set[str]:
    """两组锚点里「指向同一个对象」的那些。

    不能用 `x in target` 精确比：`哈尔滨涉事洗浴中心` 与 `哈尔滨一洗浴中心`
    指的是同一起事件，字面却不互相包含 —— 必须允许 ≥4 字的重合。
    """
    out: set[str] = set()
    for x in a1:
        for y in a2:
            xn, yn = _norm_ent(x), _norm_ent(y)
            if (xn and yn and (xn in yn or yn in xn)) or _lcs(xn, yn) >= min_len:
                out.add(x if len(x) <= len(y) else y)
    return out


RE_Q = re.compile(r"[“\"]([^”\"]{6,60})[”\"]")
RE_TOPIC_TAG = re.compile(r"#([^#]{2,30})#")


def claim_of(item: str) -> str:
    """从辟谣条目里取出「被否认的那个说法」。

    优先引号里的（网传"重庆放3天雪假"），其次话题标签（#兰州大学严正声明#），
    都没有就整条——整条里通常也是「网传X为谣言」的 X。
    """
    t = plain(item)
    m = RE_Q.search(t)
    if m:
        return m.group(1).strip()
    m = RE_TOPIC_TAG.search(t)
    if m:
        return m.group(1).strip()
    t = re.sub(r"^(网传|近日|近期|有网民|据.*?消息[，,]?)", "", t)
    t = re.sub(r"(相关)?(消息|说法|传言|信息)?(为|系)?(谣言|不实|虚假|误传).*$", "", t)
    return t.strip(" ，,。；;：:")


def match_claim(item: str, target: str, min_cont: float = 0.65, min_jac: float = 0.0) -> dict:
    """说法级配对：比「被否认的那句话」和「说法簇代表句」的字面重合度。

    不用实体、不用锚点——实测按实体配精度不可用（Love/SpaceX/Reaction 满地都是）。
    宁可漏，不可错：>=0.34 才算同一说法。
    """
    import src.claims as CL

    a = claim_of(item)
    if len(CL.norm(a)) < 6:
        return {"ok": False, "jac": 0.0, "claim": a}
    ja = CL.shingles(CL.norm(a))
    jb = CL.shingles(CL.norm(target))
    if not ja or not jb:
        return {"ok": False, "jac": 0.0, "claim": a}
    # 用「包含度」而不是 Jaccard：被否认的说法只有十几个字，说法簇代表句是整段帖文，
    # Jaccard 会被后者的长度稀释（实测最高只有 0.17，全漏）。包含度问的是
    # 「被否认的那句话有多少比例出现在这条帖里」——这才是我们想问的。
    cont = len(ja & jb) / float(len(ja))
    jac = len(ja & jb) / float(len(ja | jb))
    return {"ok": cont >= min_cont, "cont": round(cont, 3), "jac": round(jac, 3), "claim": a}
