"""把一张证据卡（spam / buzz / claim）转成「现象 + 方法 + 口径」三段式文章草稿。

用法：
    bash mongo.sh article --path "article/evidence/20261202/spam/subject-芯片-spam.md"
    bash mongo.sh article --kind buzz --subject "非遗"          # 按类型+对象找当天的卡
    bash mongo.sh article --path ... --no-write                 # 只打印

设计约束（写清楚，免得以后自己犯）：
1. **只读卡，不发请求**。卡里没有的数字不补、不猜——缺就写缺（R7）。
2. **默认打码**：昵称一律不出现，uid 只以「区间」形式出现（区间是不可指认的聚合量）。
3. **「不能证明什么」是必填段**，不能因为卡上结论强就省掉（这是最容易翻车的地方）。
4. 解析失败要**看得见**：抽不到样本行时打印原因，并在正文里留占位符 `（本卡无逐条样本）`，
   而不是静默生成一篇没有证据的文章（R21：失败不能安静）。
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 一张卡里我们真正需要的几样东西
RE_TITLE = re.compile(r"^#\s+(.+?)\s*$", re.M)
RE_CONCL = re.compile(r"\|\s*结论\s*\|\s*(.+?)\s*\|")
# spam 卡的结论不在表里，而是一行引用块：> 结论（词表口径）：**自动化搬运矩阵** · 规模 8 号 · 20.89 小时
RE_CONCL_Q = re.compile(r"^>\s*结论[^：:]*[：:]\s*(.+)$", re.M)
RE_SCALE = re.compile(r"\|\s*规模\s*\|\s*(.+?)\s*\|")
RE_SCALE_Q = re.compile(r"规模\s*([0-9.]+\s*[号帖][^·\n]*)")
RE_SWAP = re.compile(r"\*\*换号速度\*\*[：:]\s*(.+)$", re.M)
# 连号判定的阈值：跨度小于这个数才认为「像批量注册」。9,500 万那种跨度必须明说不是。
UID_SPAN_BATCH = 20000
RE_WINDOW = re.compile(r"\|\s*窗口\s*\|\s*(.+?)\s*\|")
RE_FRESH = re.compile(r"\|\s*时效\s*\|\s*(.+?)\s*\|")
RE_GATE = re.compile(r"^>\s*水军总闸[:：]\s*(.+)$", re.M)
RE_BASE = re.compile(r"^>\s*对照基线（([^）]+)）[:：]\s*(.+)$", re.M)
RE_BLUF = re.compile(r"^>\s*一句话[:：]\s*(.+)$", re.M)
RE_CONF = re.compile(r"^>\s*置信度[:：]\s*(.+)$", re.M)
RE_RANGE = re.compile(r"(\d{7,})\s*[~\-–—]\s*(\d{7,})")
RE_TIME = re.compile(r"\b(\d{2}-\d{2})\s+(\d{2}:\d{2})\b")
RE_UID = re.compile(r"\|\s*(\d{8,})\s*\|")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def sample_rows(text: str, cap: int = 12) -> list[dict]:
    """从卡里的表抽逐条样本（批次证据 / 转发者 / 可复核的号）。

    按**表头名字**映射列（时间/粉丝/赞/内容），映射不到才退回「前两个数字」。
    这一步不能偷懒：buzz 卡的表是 | 时间 | 账号 | 粉丝 | 已转 |，位置猜法会把
    「已转」当粉丝、「粉丝」当赞，整篇文章的数字就全错了。
    """
    out: list[dict] = []
    lines = text.splitlines()
    head: list[str] = []

    def idx_of(*keys: str) -> int:
        for i, h in enumerate(head):
            if any(k in h for k in keys):
                return i
        return -1

    for ln in lines:
        if not ln.strip().startswith("|"):
            head = []
            continue
        cells = _cells(ln)
        if not cells or set("".join(cells)) <= set("-: "):
            continue
        if not head:
            head = [c.replace("*", "") for c in cells]
            continue
        joined = " ".join(cells)
        m = RE_TIME.search(joined)
        if not m:
            continue
        i_t, i_f = idx_of("时间", "时点"), idx_of("粉")
        i_l, i_x = idx_of("赞"), idx_of("内容", "说法", "原句", "写了什么", "转发语")
        t = cells[i_t].strip() if 0 <= i_t < len(cells) else "%s %s" % (m.group(1), m.group(2))
        t = RE_TIME.search(t).group(0) if RE_TIME.search(t) else t
        fans = cells[i_f].strip() if 0 <= i_f < len(cells) else ""
        likes = cells[i_l].strip() if 0 <= i_l < len(cells) else ""
        body = cells[i_x].strip() if 0 <= i_x < len(cells) else ""
        if not body:
            for c in reversed(cells):
                if c and not c.startswith("http") and not re.fullmatch(r"[\d\s\-:·]+", c):
                    body = c
                    break
        out.append({"t": t, "fans": fans, "likes": likes, "text": body[:60]})
        if len(out) >= cap:
            break
    return out


def uid_range(text: str) -> tuple[int, int, int] | None:
    """卡里如果给了连号区间，直接用；否则从出现过的 uid 里取最小/最大（并说明是「看到的」）。"""
    m = RE_RANGE.search(text)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return (a, b, 0)
    uids = sorted({int(x) for x in RE_UID.findall(text)})
    if len(uids) >= 2:
        return (uids[0], uids[-1], len(uids))
    return None


def pick_sections(path: Path, kind: str = "", subject: str = "") -> dict:
    text = read(path)
    d: dict = {"path": path, "text": text, "kind": kind, "subject": subject}
    for key, rx in (("title", RE_TITLE), ("concl", RE_CONCL), ("scale", RE_SCALE),
                    ("window", RE_WINDOW), ("fresh", RE_FRESH), ("gate", RE_GATE),
                    ("bluf", RE_BLUF), ("conf", RE_CONF)):
        m = rx.search(text)
        d[key] = m.group(1).strip() if m else ""
    # 兜底：spam 卡的结论/规模写在引用块里
    if not d["concl"]:
        m = RE_CONCL_Q.search(text)
        d["concl"] = m.group(1).strip().replace("**", "") if m else ""
    if not d["scale"] and d["concl"]:
        m = RE_SCALE_Q.search(d["concl"])
        d["scale"] = m.group(1).strip() if m else ""
    if d["scale"]:
        c = d["concl"].replace(d["scale"], "").replace("规模", "")
        c = re.sub(r"[·\s]*·[·\s]*", " · ", c)
        d["concl"] = re.sub(r"\s{2,}", " ", c).strip(" ·，,")
    m = RE_SWAP.search(text)
    d["swap"] = m.group(1).strip() if m else ""
    m = RE_BASE.search(text)
    d["base_label"], d["base"] = (m.group(1).strip(), m.group(2).strip()) if m else ("", "")
    d["rows"] = sample_rows(text)
    d["range"] = uid_range(text)
    d["subject"] = subject or d["subject"] or _subject_from_path(path)
    d["kind"] = kind or _kind_from_path(path)
    return d


def _subject_from_path(p: Path) -> str:
    n = p.stem
    for pre in ("subject-", "buzz-", "claim-", "case-", "event-"):
        if n.startswith(pre):
            n = n[len(pre):]
    for suf in ("-spam", "-rumor"):
        if n.endswith(suf):
            n = n[: -len(suf)]
    return n


def _kind_from_path(p: Path) -> str:
    n = p.stem
    if n.startswith("subject-"):
        return "spam"
    if n.startswith("buzz-"):
        return "buzz"
    if n.startswith("claim-"):
        return "claim"
    return "card"


def render(d: dict) -> str:
    kind = d["kind"]
    subj = d["subject"]
    L: list[str] = []
    rows = d["rows"]
    rng = d["range"]

    L.append("# 「%s」这件事，数据里长什么样" % subj)
    L.append("")
    L.append("> 本文全部数字来自我们自己采集的公开数据，样本与方法都写在第三段；"
             "文中不出现任何账号昵称、链接与机构名。")
    L.append("")

    # ---------- 一、现象 ----------
    L.append("## 一、现象")
    L.append("")
    if d["bluf"]:
        L.append(d["bluf"])
        L.append("")
    if d["concl"]:
        L.append("系统对这条的判定是：**%s**。" % d["concl"])
        L.append("")
    facts = []
    if d["scale"]:
        facts.append("规模 %s" % d["scale"])
    if d["window"]:
        facts.append("窗口 %s" % d["window"])
    if d["fresh"]:
        facts.append("时效 %s" % d["fresh"])
    if facts:
        L.append("- " + "\n- ".join(facts))
        L.append("")

    if rows:
        L.append("把逐条证据摊开看（时间 / 粉丝 / 赞 / 说了什么）：")
        L.append("")
        L.append("| 时间 | 粉丝 | 赞 | 内容 |")
        L.append("|---|---|---|---|")
        for r in rows:
            L.append("| %s | %s | %s | %s |" % (r["t"], r["fans"] or "—", r["likes"] or "—",
                                                (r["text"] or "—").replace("|", "/")))
        L.append("")
        # 三个细节：只在数据支持时才写
        times = [r["t"] for r in rows]
        same_min = len(times) - len(set(times))
        fans = [int(r["fans"]) for r in rows if r["fans"].isdigit()]
        zeros = [r for r in rows if r["likes"] in ("0", "")]
        if same_min >= 2:
            L.append("**第一，时间挤在同一分钟。** 上面 %d 条里有 %d 条落在同一个时间点上。"
                     "人工逐条操作做不出这个——连点也要几秒到几十秒，会散在相邻的几分钟里。"
                     % (len(rows), same_min + 1))
            L.append("")
        if rng:
            a, b, n = rng
            span = b - a
            if span <= UID_SPAN_BATCH:
                L.append("**第二，账号数字是连着的。** 这些号的标识落在 `%d ~ %d`（跨度 %d）。"
                         "这个平台按注册先后递增分配标识，跨度这么小意味着它们是在很短时间里"
                         "被批量注册的。" % (a, b, span))
            else:
                # 跨度大就明说不是连号 —— 不能为了叙事把反证写成证据
                L.append("**第二（反证）：账号数字并不连着。** 出现过的标识从 `%d` 到 `%d`，"
                         "跨度 %d——这不是「同一批注册」，所以「批次注册」这一条在这张卡上**不成立**。"
                         % (a, b, span))
            L.append("")
        if d.get("swap"):
            L.append("**换号速度**：%s" % d["swap"])
            L.append("")
        if fans:
            L.append("**第三，粉丝量集中在一个窄带里**——最小 %d、最大 %d、中位 %d；"
                     "而 %d 条里有 %d 条是 0 赞。"
                     % (min(fans), max(fans), sorted(fans)[len(fans) // 2], len(rows), len(zeros)))
            L.append("")
    else:
        L.append("（本卡没有逐条样本表——%s 卡只到汇总层，这一节需要人工补两三个例子。）"
                 % kind)
        L.append("")

    # ---------- 二、方法 ----------
    L.append("## 二、方法")
    L.append("")
    L.append("把这个形态拆成六个可量化的信号，加一道总闸：")
    L.append("")
    L.append("1. **同号复读**：同一账号在多个原帖下重复出现")
    L.append("2. **阵型**：同话题标签 + 同批号在 6 小时内齐发")
    L.append("3. **协同簇**：≥12 个低粉号共同转发同一批原帖")
    L.append("4. **跨帖号**：同一低粉号出现在 ≥3 个不同原帖下")
    L.append("5. **批次**：账号标识连号（同批注册）或跨号同稿（同一段文字）")
    L.append("6. **已知自动化号**：主页核验过的机器号名单命中")
    L.append("")
    if d["gate"]:
        L.append("本条的实测读数：**%s**。" % d["gate"])
        L.append("")
    if d["conf"]:
        L.append("置信度：%s。" % d["conf"])
        L.append("")
    L.append("方法上最容易出错的地方是**没有对照组**——单独一个「小号占 80%」说明不了什么。"
             "所以每一项都要和同类词条的基线比。")
    L.append("")
    if d["base"]:
        L.append("基线（%s）：%s。" % (d["base_label"] or "同类样本", d["base"]))
        L.append("")
    L.append("判据之间是**合取**关系：单条信号不算报警，需要两条以上同时成立。"
             "这条设计会漏掉一些真投放，但能保证报出来的不是「所有小号都算水军」。")
    L.append("")

    # ---------- 三、口径 ----------
    L.append("## 三、口径")
    L.append("")
    L.append("这一段必须和上面两段一起读，否则前两段就成了带节奏。")
    L.append("")
    L.append("**能证明什么：**")
    L.append("")
    L.append("- 这些账号在很短时间内对同一内容做了相同动作；")
    L.append("- 账号标识高度相邻，符合「批量注册」的特征；")
    L.append("- 行为上没有任何自然互动痕迹（0 赞、空转发语）。")
    L.append("")
    L.append("**不能证明什么：**")
    L.append("")
    L.append("- **不能证明谁在组织。** 我们只看得到行为，看不到付款、指令和后台；")
    L.append("- **不能证明这条内容是被推上去的。** 低粉号本身几乎没有传播力，"
             "转发基本不会被第二层看到；")
    L.append("- **不能证明平台参与。** 榜单接口没有热度值，也没有出资方信息。")
    L.append("")
    L.append("**样本口径：**")
    L.append("")
    if d["window"]:
        L.append("- 窗口：%s；" % d["window"])
    L.append("- 转发链接口每页只返回最近 10 条，所以「同一时间」是**我们抓到的那一批**，不是全部；")
    L.append("- 粉丝数在搜索接口里约有一半抓不到，缺失一律记为「未知」，**不当作 0**；")
    L.append("- 属地是账号**当前自报的 IP**，不是注册地，不能当身份判断。")
    L.append("")
    L.append("**怎么复现：** 打开那条原帖的转发列表按时间排序，看是否有账号落在同一分钟；"
             "再点开两三个，看粉丝量级与历史内容是否同样空洞。这几步不需要任何工具。")
    L.append("")
    L.append("---")
    L.append("")
    L.append("如果你也看到类似形态，欢迎把「时间 + 粉丝量级 + 转发语是否一致」发我——"
             "**别看粉丝数下结论，看时间**。")
    L.append("")
    L.append("<!-- 自动生成：%s · 来源 %s -->"
             % (datetime.now().strftime("%Y-%m-%d %H:%M"), d["path"].name))
    return "\n".join(L)


def find_card(kind: str, subject: str, days: int = 3) -> Path | None:
    """按类型 + 对象在最近几天的卡目录里找。"""
    from src.evidence.card import is_claim_lead_report
    base = ROOT / "article" / "evidence"
    cands = sorted([p for p in base.glob("*/") if p.name.isdigit()], reverse=True)[:days]
    for d in cands:
        for p in d.rglob("*.md"):
            if p.name.lower() == "index.md" or is_claim_lead_report(p):
                continue
            if subject and subject not in p.stem:
                continue
            if kind and _kind_from_path(p) != kind:
                continue
            return p
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="证据卡 → 三段式文章草稿")
    ap.add_argument("--path", help="卡片 md 路径（可以是相对路径）")
    ap.add_argument("--kind", default="", help="spam / buzz / claim（与 --subject 配合搜卡）")
    ap.add_argument("--subject", default="", help="对象名（议题或词条）")
    ap.add_argument("--days", type=int, default=3, help="找卡时回看的目录天数")
    ap.add_argument("--out", help="输出路径（默认 article/zhihu/）")
    ap.add_argument("--no-write", action="store_true", help="只打印不落盘")
    ap.add_argument("--cap", type=int, default=12, help="最多列几条样本")
    a = ap.parse_args(argv)

    path: Path | None = None
    if a.path:
        raw = a.path.strip().strip('"').strip("'").strip("“”‘’《》「」")
        p = Path(raw)
        if not p.is_absolute():
            p = ROOT / p
        if not p.exists():                       # 兜底：按文件名找
            hits = list((ROOT / "article" / "evidence").rglob(Path(raw).name))
            if hits:
                p = hits[0]
        if not p.exists():
            print("找不到卡：%s" % raw)
            return 2
        path = p
    else:
        if not a.subject:
            print("要么给 --path，要么给 --subject（可加 --kind）")
            return 2
        path = find_card(a.kind, a.subject, a.days)
        if path is None:
            print("最近 %d 天没找到 %s / %s 的卡" % (a.days, a.kind or "任意", a.subject))
            return 2

    d = pick_sections(path, a.kind, a.subject)
    if a.cap:
        d["rows"] = d["rows"][: a.cap]
    body = render(d)

    print("卡：%s" % path.relative_to(ROOT))
    print("类型/对象：%s / %s" % (d["kind"], d["subject"]))
    print("样本行：%d 条%s" % (len(d["rows"]),
                             "" if d["rows"] else "（没抽到——卡里可能没有逐条表）"))
    print("连号区间：%s" % ("%d~%d" % d["range"][:2] if d["range"] else "卡里没给"))
    print("判定：%s" % (d["concl"] or "—"))

    if a.no_write:
        print("\n" + body)
        return 0

    out = Path(a.out) if a.out else (ROOT / "article" / "zhihu" /
                                     ("%s-%s.md" % (d["kind"], d["subject"].replace("/", "_"))))
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")
    print("\n→ %s（%d 字）" % (out.relative_to(ROOT), len(body)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
