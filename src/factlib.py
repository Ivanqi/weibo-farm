"""`facts.yaml` 只有 8 条 —— 这是整套系统召回率的天花板。

消融实验证明得很干净：贝索斯案删掉 `bezos_hair_2026` 一条，0.66 高危 → 0.36 关注；
九寨沟删掉 `jiuzhaigou_2026`，0.63 → 0.33。**一条事实命中就是全部判别力**，
库外谣言永远卡在结构天花板 0.36，越不过 0.55 的高危线。

这个模块把事实库从「手写 8 条」换成「抓现成的辟谣记录」。

## 为什么是 piyao.org.cn

中国互联网联合辟谣平台，中央网信办违法和不良信息举报中心主办。
它是**国内唯一有官方定性的汇总源**，而且页面结构极其规整：

    辟 谣 “新疆克州乌恰县发生5.0级地震致房屋倒塌”系谣言
    详情：据中国地震台网正式测定，……（来源：乌恰县委网信办）

    误 区 静脉曲张袜可以当瘦腿神器？
    真相：这是一种常见误区。……（来源：“科学辟谣”微信公众号）

    提 示 警惕不法分子冒用海关名义实施虚假招聘诈骗
    详情：……

四类标签 `辟 谣` / `误 区` / `提 示` / `通 报`。前两类是**断言 + 判定 + 依据**三件套齐全，
正是 `FactHit` 需要的东西。`提 示` 是诈骗警示（"警惕冒充海关招聘"），
里面没有「某条流传的说法是假的」这个结构，跳过。

## 抓不到全站历史，只能抓列表页

`/jrpy/index.htm`、`/sq/index.htm`、`/dsspy.htm`、`/wlpysl/index.html` 都是**单页不翻页**
（`index_1.htm` 全 404），每个 26 条详情链接。站内搜索 `/search/index.htm` 404，
新华网通用搜索 `so.news.cn/getNews` 403。所以拿不到「过去三年的全部辟谣」，
只能拿到「各专区当前 26 条 + 首页 87 条」——去重后 100~150 个日报页，
每页含 3~5 条断言，一轮约 **300~600 条**。

这已经比手写 8 条多两个数量级，而且**日报每天更新**，常驻跑就能持续积累。

## 断言原文不能直接当正则

piyao 的断言是新闻标题式（`“新疆克州乌恰县发生5.0级地震致房屋倒塌”系谣言`），
微博上的传谣措辞是 `乌恰县地震百余户房屋倒塌`。字面对不上。

所以 `to_facts()` 输出三项一起交给 `early.FactBase`：
- `wrong_patterns`：断言原文（精确措辞能命中时最可靠）
- `soft_claim`：给 2-gram 软匹配兜底（`SOFT_THRESH=0.60`）
- `exempt_patterns`：辟谣词豁免（否则辟谣帖和谣言帖共享大量 2-gram，会被判传谣）
"""
from __future__ import annotations
from src.endpoints import E

import json
import re
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

import requests
from src import safe

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

BASE = (E.base.piyao)

# 四个专区的列表页，都只有一页
LIST_PAGES = (
    (BASE + "/index.htm", "home"),
    (BASE + "/jrpy/index.htm", "jrpy"),
    (BASE + "/sq/index.htm", "sqiye"),
    (BASE + "/dsspy.htm", "dsspy"),
    (BASE + "/wlpysl/index.html", "shalong"),
)

# 详情链接的路径形态有三种：绝对（https://www.piyao.org.cn/2026.../c.html）、
# 根相对（/2026.../c.html）、文档相对（2026.../c.html，出现在 /jrpy/index.htm 里）。
# 第一版只认绝对和根相对，结果 /jrpy 页 26 条链接只识别出 2 条。
RE_DETAIL = re.compile(r"(?:href=\"|href=')[^\"']*?(\d{8})/([0-9a-f]{32})/c\.html")

# 段落标签的约束条件，三版才定下来：
#   v1 `(辟\s*谣|...)\s*[：:]?\s*(.{0,120}?)(?:详情|真相|来源|$)` —— 没约束标签位置，
#      匹配到正文里的「辟谣」二字（「校园辟谣网络体系」「专访…当好辟谣新军」），41 条一半是杂质
#   v2 `^[ \t]*(标签)[ \t]+(\S.{3,130})$` —— 锚行首 + 到行尾，只剩 10 条。
#      日报页里标签常和正文同段（`辟 谣 “XX”系谣言 详情：…`），到行尾就匹配不上
#   v3 用 lookbehind 排掉「汉字紧跟标签」这一种杂质，不要求行首、不要求到行尾
RE_SECTION = re.compile(
    r"(?<![\u4e00-\u9fa5])(辟[ \t]*谣|误[ \t]*区|提[ \t]*示|通[ \t]*报)[ \t:：]+"
    r"([“\"「‘']?[^。\n]{6,130})")

# 断言尾部常见的定性尾巴，剥掉才是干净的断言。
#
# 这一步**不是美化**：piyao 的标题形态是「X 传言有误」「X 系谣言」，
# 如果不剥，`wrong_patterns` 就是 `X 传言有误` —— 这个 pattern 只会匹配到
# **辟谣帖**（因为只有辟谣帖会写「X 传言有误」），传谣帖写的是 `X`。
# 实测 71 条里有 36 条能"命中"微博，抽查发现命中全是 @奉新发布/@大河网 这类
# 官方辟谣号 —— 方向反了，得把尾巴剥干净。
TAILS = (
    "系谣言", "系不实信息", "系虚假信息", "系误读", "系误传", "系误区",
    "系夸大", "系不准确", "传言有误", "消息有误", "说法有误",
    "并不准确", "不准确", "过分夸大", "过于夸大", "言过其实",
    "为谣言", "是谣言", "纯属谣言", "纯属虚构", "纯属误读",
    "不实", "假的", "别信", "不可信", "不要信",
    "？", "?",
)


@dataclass
class Item:
    claim: str            # 断言（剥掉定性的干净版）
    raw_title: str        # 原始标题行
    kind: str             # piyao | wuyu | tongbao | other
    verdict: str          # refuted | misleading
    basis: str            # 依据正文
    source: str           # 「（来源：XXX）」
    url: str
    date: str             # YYYY-MM-DD

    def key(self) -> str:
        return self.url + "|" + self.claim[:40]


def _get(url: str, timeout: int = 20) -> str:
    r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
    r.encoding = r.apparent_encoding or "utf-8"
    return r.text


def _clean(h: str) -> str:
    h = re.sub(r"<script.*?</script>", "", h, flags=re.S | re.I)
    h = re.sub(r"<style.*?</style>", "", h, flags=re.S | re.I)
    h = re.sub(r"</(p|div|h[1-6]|li|tr|br)>", "\n", h, flags=re.I)
    h = re.sub(r"<br\s*/?>", "\n", h, flags=re.I)
    h = re.sub(r"<[^>]+>", "", h)
    h = h.replace("&emsp;", " ").replace("&nbsp;", " ").replace("&amp;", "&")
    h = h.replace("&quot;", '"').replace("&#39;", "'")
    h = re.sub(r"[ \t\u3000]+", " ", h)
    h = re.sub(r"\n{2,}", "\n", h)
    return h.strip()


def list_urls() -> list[str]:
    """把五个列表页上的详情链接全抓出来，按日期降序。"""
    uniq: dict[str, str] = {}
    for url, tag in LIST_PAGES:
        try:
            html = _get(url)
        except Exception as e:
            safe.skip(__file__, e)
            continue
        for day, h in RE_DETAIL.findall(html):
            u = f"{BASE}/{day}/{h}/c.html"
            uniq.setdefault(u, day)
        time.sleep(0.8)
    return sorted(uniq, key=lambda u: uniq[u], reverse=True)


def _verdict_of(kind: str, title: str) -> str:
    if kind == "wuyu":
        return "misleading"
    if re.search(r"误读|误传|误区|曲解|断章取义", title):
        return "misleading"
    return "refuted"


RE_DATE_PAREN = re.compile(r"[（(]\s*\d{4}\s*[·\-\.]\s*\d{1,2}\s*[·\-\.]\s*\d{1,2}\s*[）)]")
# 断言的开头常见这些「主谓残片」，剥掉
RE_LEAD_JUNK = re.compile(r"^(?:所谓的|所谓|网传|近日|近期|有网民称|有网友称)[：:，,]?\s*")
# 不是断言的：页脚、署名、行动号召
NOT_CLAIM = re.compile(
    r"(来源[：:]|文字[：:]|设计[：:]|责任编辑|转发权威辟谣|抵制网络谣言|"
    r"版权所有|京ICP|举报电话|扫码关注|点击查看)")
# 必须像个断言：含至少一个动词/判断结构，或者带数量的具体主张
CLAIM_VERB = re.compile(
    r"(发生|造成|致|将|会|能|可以|不得|禁止|取消|新增|上涨|下降|涨价|降价|"
    r"去世|死亡|身亡|获刑|判刑|被捕|吸毒|出轨|离婚|结婚|怀孕|生子|患|感染|"
    r"倒塌|爆炸|起火|坠|失联|拐卖|诈骗|偷|抢|打|杀|毒|造假|封禁|下架|停运|"
    r"是|为|系|有|无|没有|全部|所有|必须|需要|开始|结束|发布|实施|执行)")


def _clean_title(s: str) -> str:
    s = RE_DATE_PAREN.sub("", s)
    s = s.strip().strip("“”\"'「」《》‘’")
    s = RE_LEAD_JUNK.sub("", s).strip()
    # 尾部残留的半边引号（原文「“XX会侵犯隐私”系误读」，开引号在标题外层丢了）
    s = s.strip("“”\"'‘’")
    for t in TAILS:
        if s.endswith(t):
            s = s[: -len(t)]
    # 剥尾巴之后可能**再露出**引号：「“重庆…轻伤”系谣言」→ 剥「系谣言」→ `…轻伤”`
    # 第一版只剥一次引号，结果 7 条断言的 pattern 里带着孤零零的 `”`
    return s.strip("“”\"'‘’").strip("，,。. 、：:")


def _is_claim(s: str) -> bool:
    """判「这句像不像一条可核查的断言」。

    第一版要求必须含动词，结果 150 条砍到 26 条 —— 断言一大半是名词句
    （「XX 会侵犯学生隐私」），被误杀。改成宽进严出：
    这里只挡明确的非断言（页脚、署名、栏目标题、纯标点），
    动词/数量这类「像断言」的特征交给 `claim_score()` 打分排序。
    """
    s = s.strip()
    if len(s) < 8 or len(s) > 90:
        return False
    if NOT_CLAIM.search(s):
        return False
    if s.startswith(("|", "｜", "→", "·", "-", "_")):
        return False
    han = len(re.findall(r"[\u4e00-\u9fa5]", s))
    if han < 6:
        return False
    # 栏目标题：「XX辟谣榜发布」「XX专项行动」
    if re.search(r"(榜发布|排行榜|专项行动|工作情况|年度报告|宣传月|启动仪式)$", s):
        return False
    return True


def claim_score(s: str) -> float:
    """0~1，越像「一句可核查的断言」越高。

    早先这里是个硬门槛（必须含动词才算断言），结果把名词句全砍了。
    现在改成连续分：`to_facts()` 里按分降序取，低分不是丢掉而是排后面。
    """
    sc = 0.4
    if CLAIM_VERB.search(s):
        sc += 0.25
    if re.search(r"\d", s):                       # 具体数字/数量
        sc += 0.15
    if re.search(r"(“|”|\"|「|」)", s):
        sc -= 0.05                                # 引号残留，多半是切歪了
    if re.search(r"(某人|某地|某某|某校|某企业)", s):
        sc += 0.05                                # 有具体指代对象
    if re.search(r"(发布|通报|举行|召开|开展)", s) and len(s) > 30:
        sc -= 0.15                                # 新闻通稿式，不是断言
    return max(0.0, min(1.0, sc))


def parse_page(url: str, html: str, day: str) -> list[Item]:
    """一页日报里可能有多条，按段落标签切。"""
    body = _clean(html)
    # 去掉导航和页脚噪音
    i = body.find("辟 谣")
    if i < 0:
        i = body.find("辟\u3000谣")
    if i < 0:
        i = body.find("误 区")
    if i >= 0:
        body = body[i:]

    # 先按标签位置切开
    marks = list(RE_SECTION.finditer(body))
    if not marks:
        return []

    items: list[Item] = []
    for n, m in enumerate(marks):
        raw_kind = re.sub(r"\s", "", m.group(1))
        kind = {"辟谣": "piyao", "误区": "wuyu",
                "提示": "tishi", "通报": "tongbao"}.get(raw_kind, "other")
        if kind == "tishi":
            continue          # 诈骗警示，不是「某说法是假的」这个结构
        head = m.group(2).strip()
        end = marks[n + 1].start() if n + 1 < len(marks) else min(len(body), m.end() + 2000)
        chunk = body[m.end():end]

        src = ""
        sm = re.search(r"（来源[：:]\s*([^）]{2,40})）", chunk)
        if sm:
            src = sm.group(1).strip()
        basis = re.sub(r"（来源[：:][^）]{2,40}）", "", chunk).strip()
        basis = re.sub(r"^(详情|真相|来源)[：:]\s*", "", basis).strip()

        if kind == "tongbao":
            # 通报里嵌着多条案例。要抽的是**引号里的那句断言**，
            # 不是整句「张某某为博取流量…发布…的不实信息」—— 那是案情描述，
            # 拿它当 pattern 永远不会命中任何微博。
            for cm in re.finditer(r"案例[一二三四五六七八九十]+[：:]([^。]{10,260})。", chunk):
                body_case = cm.group(1)
                quoted = re.findall(r"[“\"]([^”\"]{6,80})[”\"]", body_case)
                cand = quoted[0] if quoted else ""
                if not cand:
                    continue
                claim = _clean_title(cand)
                if not _is_claim(claim):
                    continue
                items.append(Item(claim=claim, raw_title=head, kind=kind,
                                  verdict="refuted", basis=body_case.strip()[:400],
                                  source=src, url=url, date=day))
            continue

        claim = _clean_title(head)
        if not _is_claim(claim):
            continue
        items.append(Item(claim=claim, raw_title=head, kind=kind,
                          verdict=_verdict_of(kind, head),
                          basis=basis[:600], source=src, url=url, date=day))
    return items


def harvest(days: int = 90, sleep: float = 1.0, log=print) -> list[Item]:
    """抓列表页 → 逐页解析。`days` 只筛最近 N 天（列表页里混着 2023 年的链接）。"""
    urls = list_urls()
    log(f"列表页共 {len(urls)} 个详情链接")
    if days > 0:
        cutoff = time.strftime("%Y%m%d", time.localtime(time.time() - days * 86400))
        urls = [u for u in urls if re.search(r"/(\d{8})/", u).group(1) >= cutoff]
        log(f"筛最近 {days} 天 → {len(urls)} 个")

    out: list[Item] = []
    seen: set[str] = set()
    for i, u in enumerate(urls, 1):
        day = re.search(r"/(\d{8})/", u).group(1)
        day_fmt = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        try:
            html = _get(u)
        except Exception as e:  # noqa: BLE001
            log(f"  [{i}/{len(urls)}] 失败 {type(e).__name__}")
            time.sleep(sleep)
            continue
        got = parse_page(u, html, day_fmt)
        fresh = [x for x in got if x.key() not in seen]
        for x in fresh:
            seen.add(x.key())
        out.extend(fresh)
        log(f"  [{i}/{len(urls)}] {day_fmt} +{len(fresh):>2} 累计 {len(out)}")
        time.sleep(sleep)
    return out


# 辟谣词豁免：和 notes.py 同一个理由 —— 软匹配分不出「在传谣」和「在辟谣」。
#
# 这里比 notes.py 那份长，因为 piyao 的断言被辟谣帖**必然**复述一遍
# （不写出原断言就没法辟它）。所以豁免必须覆盖「这是辟谣报道」的各种写法，
# 否则 `fb.check()` 会把每条官方辟谣都算成命中。
EXEMPT = (r"(?:不实|辟谣|假的|并非真实|纯属虚构|无稽之谈|查无此|澄清|否认|"
          r"造谣|是谣言|系谣言|系误读|误传|传言有误|并不准确|不准确|过分夸大|"
          r"经查|经核实|经向.{0,8}部门|官方回应|气象部门|网信办|公安机关|"
          r"AI生成|AI 生成|AI合成|合成图|P图|权威回应|真相是|实为)")


def to_facts(items: list[Item], min_len: int = 8, min_score: float = 0.0,
             limit: int = 0) -> list[dict]:
    """转成 `early.FactBase` 认的格式。

    只收断言够长的 —— 六七个字的断言（「XX去世」）当 pattern 会误伤所有提这个名字的帖子。
    按 `claim_score` 降序，`limit > 0` 时截断。
    """
    scored: list[tuple[float, Item]] = []
    for it in items:
        claim = it.claim.strip()
        if len(claim) < min_len:
            continue
        sc = claim_score(claim)
        if sc < min_score:
            continue
        scored.append((sc, it))
    scored.sort(key=lambda x: (-x[0], -len(x[1].claim)))

    out: list[dict] = []
    seen: set[str] = set()
    for sc, it in scored:
        claim = it.claim.strip()
        key = re.sub(r"[^\u4e00-\u9fa5]", "", claim)[:16]
        if key in seen:
            continue
        seen.add(key)
        pat = re.escape(claim).replace(r"\ ", r"\s*")
        head = claim[:12]
        pats = [pat]
        if len(head) >= 8 and head != claim:
            pats.append(re.escape(head))
        out.append({
            "id": f"piyao:{it.date}:{len(out)}",
            "subject": claim[:24],
            "wrong_patterns": pats,
            "soft_claim": claim,
            "exempt_patterns": [EXEMPT],
            "known_at": f"{it.date} 00:00",
            "verdict_kind": "refuted" if it.verdict == "refuted" else "misleading",
            "source": f"piyao.org.cn {it.source or ''}".strip(),
            "url": it.url,
            "claim": claim,
            "basis": it.basis[:200],
            "score": round(sc, 2),
        })
        if limit and len(out) >= limit:
            break
    return out


def save(items: list[Item], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(asdict(it), ensure_ascii=False) + "\n")


def load(path: Path) -> list[Item]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [Item(**json.loads(line)) for line in f if line.strip()]


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--out", default="data/factlib/items.jsonl")
    ap.add_argument("--facts", default="data/factlib/facts.json")
    ap.add_argument("--sleep", type=float, default=1.0)
    a = ap.parse_args()

    print("抓列表页…")
    items = harvest(days=a.days, sleep=a.sleep)
    print(f"\n共 {len(items)} 条")
    by_kind: dict[str, int] = {}
    for it in items:
        by_kind[it.kind] = by_kind.get(it.kind, 0) + 1
    print("按类型：", by_kind)

    save(items, Path(a.out))
    facts = to_facts(items)
    p = Path(a.facts)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"可做 pattern 的 {len(facts)} 条 → {p}")
    print("\n前 8 条：")
    for f in facts[:8]:
        print(f"  [{f['verdict_kind']}] {f['claim'][:50]}")
        print(f"      {f['source']}  {f['known_at']}")
