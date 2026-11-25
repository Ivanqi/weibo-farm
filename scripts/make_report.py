"""生成《微博谣言与水军监控 — 技术报告》DOCX。

数据全部来自仓库里的实测产物，不另行计算：
  data/labels/posts.jsonl          帖级标注 1,900 条
  data/source_pair/pairs_*.jsonl   四版配对池
  data/dogwhistle/spikes.json      九个尖峰
  data/botset/timelines.jsonl      562 号时间线
  data/botset/dw.json              水军/正常对比
  data/botset/cresci_shape.json    Twitter 形态
  data/experts/profiles.jsonl      达人画像
  data/watch/verdicts.json         最新一轮 L2 判定

用法：
    python -m scripts.make_report
    python -m scripts.make_report --out 报告.docx
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]

BODY_FONT = "宋体"
HEAD_FONT = "黑体"
MONO_FONT = "Consolas"


# ---------------------------------------------------------------- 排版小工具

def _font(run, name: str, size: float | None = None, bold: bool | None = None,
          color: tuple[int, int, int] | None = None) -> None:
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def h1(doc: Document, text: str) -> None:
    p = doc.add_heading(level=1)
    _font(p.add_run(text), HEAD_FONT, 17, True, (0x1A, 0x1A, 0x1A))
    p.paragraph_format.space_before = Pt(16)
    p.paragraph_format.space_after = Pt(8)


def h2(doc: Document, text: str) -> None:
    p = doc.add_heading(level=2)
    _font(p.add_run(text), HEAD_FONT, 13, True, (0x2E, 0x2E, 0x2E))
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(6)


def h3(doc: Document, text: str) -> None:
    p = doc.add_heading(level=3)
    _font(p.add_run(text), HEAD_FONT, 11.5, True, (0x3A, 0x3A, 0x3A))
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)


def _rich(p, text: str, name: str, size: float, color=None, bold: bool = False) -> None:
    """把 `**xxx**` 解析成加粗 run，其余按普通字排。"""
    for i, seg in enumerate(text.split("**")):
        if not seg:
            continue
        r = p.add_run(seg)
        _font(r, name, size, bold or (i % 2 == 1), color)


def para(doc: Document, text: str, indent: bool = True, size: float = 10.5) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.line_spacing = 1.35
    if indent:
        p.paragraph_format.first_line_indent = Pt(size * 2)
    _rich(p, text, BODY_FONT, size)


def bullet(doc: Document, text: str, level: int = 0) -> None:
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.left_indent = Pt(18 + level * 18)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.25
    _rich(p, text, BODY_FONT, 10)


def mono(doc: Document, text: str, size: float = 8.5) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Pt(18)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.line_spacing = 1.15
    lines = text.strip("\n").split("\n")
    for i, ln in enumerate(lines):
        r = p.add_run(ln)
        _font(r, MONO_FONT, size, False, (0x22, 0x22, 0x22))
        if i < len(lines) - 1:
            p.add_run().add_break()


def _no_split(t) -> None:
    """表格行不跨页断开。callout 是 1x1 表格，断开会留下半页空白。"""
    from docx.oxml import OxmlElement
    for row in t.rows:
        tr = row._tr
        trPr = tr.get_or_add_trPr()
        el = OxmlElement("w:cantSplit")
        trPr.append(el)


def table(doc: Document, head: list[str], rows: list[list[str]],
          widths: list[float] | None = None, size: float = 8.5) -> None:
    t = doc.add_table(rows=1, cols=len(head))
    t.style = "Light Grid Accent 1"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(head):
        cell = t.rows[0].cells[i]
        cell.text = ""
        _font(cell.paragraphs[0].add_run(h), HEAD_FONT, size, True)
        cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            _font(cells[i].paragraphs[0].add_run(str(v)), BODY_FONT, size)
    _no_split(t)
    if widths:
        t.autofit = False
        for i, w in enumerate(widths):
            t.columns[i].width = Pt(w)
            for r in t.rows:
                r.cells[i].width = Pt(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def callout(doc: Document, title: str, body: str) -> None:
    """结论框：左边一条竖线 + 加粗标题。"""
    t = doc.add_table(rows=1, cols=1)
    t.style = "Light Shading Accent 1"
    cell = t.rows[0].cells[0]
    cell.text = ""
    p = cell.paragraphs[0]
    _font(p.add_run(f"{title}  "), HEAD_FONT, 10, True, (0x0B, 0x4F, 0x8A))
    _rich(p, body, BODY_FONT, 10)
    cell.paragraphs[0].paragraph_format.line_spacing = 1.3
    _no_split(t)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


# ---------------------------------------------------------------- 数据读取

def jl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return out


def build(out_path: Path) -> Path:
    doc = Document()

    # 页面：A4 + 适中页边距
    sec = doc.sections[0]
    sec.page_width = Pt(595)
    sec.page_height = Pt(842)
    sec.left_margin = sec.right_margin = Pt(64)
    sec.top_margin = sec.bottom_margin = Pt(62)

    # ---------------- 封面
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(120)
    _font(p.add_run("微博谣言与水军监控"), HEAD_FONT, 26, True, (0x11, 0x11, 0x11))

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(p.add_run("技术报告"), HEAD_FONT, 20, False, (0x44, 0x44, 0x44))

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(28)
    _font(p.add_run("五类判据 · 十六轮实测 · 十一次证伪"),
          BODY_FONT, 12, False, (0x66, 0x66, 0x66))

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(160)
    _font(p.add_run("2026-11-11"), BODY_FONT, 10.5, False, (0x88, 0x88, 0x88))

    doc.add_page_break()

    # ---------------- 摘要
    h1(doc, "摘要")

    para(doc, "这份报告记录一个微博谣言与水军监控系统的完整实现过程，以及在这个过程中被推翻的东西。"
              "系统包含五类可落地的判据，覆盖 47 个模块、15,766 行代码、182 个脚本、29 个测试文件、372 项测试。")

    para(doc, "但比系统本身更值得记录的，是**十一次判据失效**。几乎所有「听起来应该有用」的直觉判据，"
              "在真实数据上都被推翻了：转发量的变异系数、账号昵称风格、共转图社区、注册时间按天聚合、"
              "关注关系闭包、事件类型余弦相似度、pHash 跨账号同图、评论时间线衰减、双向引用找对线……"
              "每一条都有实测数字，每一条都写清了为什么失效。")

    h2(doc, "五条能用的判据")

    table(doc,
          ["判据", "回答什么问题", "实测基线", "状态"],
          [
              ["dogwhistle", "某个议题什么时候突然热了", "9 个尖峰全部对上真实事件", "可用"],
              ["early", "这条帖的内容有没有问题", "召回 73.9% / 误报 0%（库内）", "可用，受事实库限制"],
              ["expert", "是谁在带这个话题", "误报 1.628%（10,992 条实测）", "可用"],
              ["stance", "这批帖是不是在打一个虚构的敌人", "基线 0.485%，B 边 84%", "可用"],
              ["regtime / repeat", "这个号怎么来的 / 这个数字真不真",
               "42.3% vs 3.8% / 一人转 2,201 次", "可用"],
          ],
          widths=[72, 150, 150, 90])

    h2(doc, "三个最反直觉的结论")

    callout(doc, "一、", "狗哨话题涨得最猛的那个月，恰恰不是水军。九个尖峰全部对上真实社会事件"
                       "（卫生巾塌房、世界无烟日、消失的她），通稿率最高 4.54% 来自媒体同步报道。")

    callout(doc, "二、", "274 个已知水军号里，狗哨话题的命中率只有正常号的 0.78 倍。"
                       "它们碰这些词的时候 3/3 全是软文 —— 借词卖货，不参与讨论。")

    callout(doc, "三、", "Twitter 的 spambot 比真人更「安静」。七项形态指标全部反向，"
                       "「@」差 18 倍、「RT」差 11 倍。因为它们是「隐身型」，不是「刷屏型」。")

    doc.add_page_break()

    # ---------------- 一、工程全貌
    h1(doc, "一、工程全貌")

    h2(doc, "1.1 规模")

    table(doc,
          ["项", "数量", "说明"],
          [
              ["src 模块", "47 个 / 15,766 行", "判据、客户端、图库、编排"],
              ["脚本", "182 个", "采集 / 探测 / 分析 / 标注"],
              ["测试文件", "29 个 / 372 项", "全部通过，0 失败"],
              ["README", "10,671 行", "每一轮实测的完整记录"],
              ["数据", "5.9 GB", "见 1.2"],
          ],
          widths=[100, 130, 230])

    h2(doc, "1.2 手上有什么数据")

    table(doc,
          ["数据集", "规模", "有什么", "能不能用来测"],
          [
              ["spammersd/", "1.5 GB", "1,019 个号 / 502 万条帖 / 2009~2025", "趋势与内容层的主战场"],
              ["graph.kuzu", "370 MB", "211,885 账号 / 739,661 帖 / 915,070 转发 / 147,470 关注", "图结构"],
              ["media/", "523 MB", "1,350,587 张图的 pHash", "同图检测"],
              ["botset/timelines", "40,897 条帖", "563 个号，水军 273 / 正常 290", "唯一带人工 label 的中文数据"],
              ["botset/cresci", "1.5 GB", "Twitter 1,084 真人 + 991 spambot", "跨平台对照"],
              ["experts/", "106 MB", "2,417 个百万粉号 / 131,918 条帖", "达人监控"],
              ["labels/posts.jsonl", "1,900 条", "人工 970 + LLM 预标 930", "内容层标注"],
              ["source_pair/", "四版", "132 / 133 / 133 / 638 条断言", "传谣-辟谣配对"],
          ],
          widths=[95, 65, 175, 125], size=8)

    para(doc, "缺口很清楚：没有第二个中文标注源，微博侧能带 label 的号只有 568 个。"
              "Twitter 有 41.5 万个标注号但只有属性没有推文，有推文的 Cresci 只有 1 千多个号且是英文。")

    h2(doc, "1.3 五类判据在系统中的位置")

    mono(doc, """
L1 采集      关键词 + 时间窗 + 话题追踪
   ↓
L2 取证      verify_queue.py 的 12 步编排
   ├─ 4.6  账号批次（regtime 秒级同批注册）
   ├─ 4.7  协同行为（coact / crowd / follow_pairs）
   ├─ 4.9  属性回填（followers / region / client）
   ├─ 5a   假想敌密度（stance）        ← 本轮新增
   ├─ 5b   截图文字重复（OCR + TextIndex）
   ├─ 5c   评论时间线（livetimeline）
   ├─ 5d   图片复用（pHash）
   └─ 5e   单人连转 / 转发数注水（repeat）
   ↓
L3 时序      转发延迟分布 / 事件演化
   ↓
L4 情绪      情感极性 / 强度
   ↓
L5 结构      四张图（关注 / @ / 共转 / 链图）+ Louvain + PageRank
   ↓
L6 事实      事实库 8 个事件 + 723 条自动抽取断言 + 传谣-辟谣配对
   ↓
L7 判定      unverified / conflicting / refuted + 优先级
""")

    doc.add_page_break()

    # ---------------- 二、谣言监控
    h1(doc, "二、谣言监控")

    h2(doc, "2.1 核心判据：传谣帖 ↔ 辟谣帖配对")

    para(doc, "谣言监控的立足点不是「识别谣言」，而是「**同一个说法，有人传、有人辟**」。"
              "找到这个配对，就同时拿到了正例和负例。")

    table(doc,
          ["版本", "断言数", "传谣帖", "辟谣帖", "转述帖", "成对", "改了什么"],
          [
              ["v1", "132", "202", "527", "—", "49", "初版，三层否定判据"],
              ["v2", "133", "163", "564", "4", "48", "加 fact_flip（词对翻转）+ is_mention"],
              ["v3", "133", "124", "565", "41", "38", "is_mention 第三条规则：机构号没否定词就是通报"],
              ["auto", "638", "433", "2,233", "805", "155", "从辟谣帖自动抽断言"],
          ],
          widths=[45, 55, 55, 60, 55, 45, 190])

    para(doc, "**传谣帖从 202 降到 124（−38.6%），而命中帖总数几乎不变。** "
              "这证明减少的不是「搜得少了」，是「错判被剔出去了」。")

    h3(doc, "为什么需要 fact_flip")

    para(doc, "三层否定判据（is_debunk / is_debunk_report / is_refute_post）漏了一整类："
              "断言说「案子未破」，辟谣帖说「已告破」—— 后者本身不含任何否定词。")

    mono(doc, """
PAIR_FLIP = (
    (("未破","没破","未侦破","未告破","悬案","未破获"), ("告破","破获","侦破","抓获","归案","落网")),
    (("禁止","禁用","不允许","叫停"), ("误读","误传","并未禁止","不禁止","允许","规范使用")),
    (("取消","停办","关闭","停运","停业"), ("恢复","重开","继续","复课","复运","复业")),
    (("否认","不承认","拒不承认"), ("承认","确认","证实","已认")),
    (("下跌","暴跌","下降","缩水"), ("上涨","暴涨","上升","增长")),
)
""")

    para(doc, "**必须词对，不能只看帖子**：「告破」单独出现时什么都不否定，只在断言说「未破」时才构成否定。"
              "而且方向是单向的 —— 断言「未破」+ 帖子「告破」成立，反过来不成立。")

    h3(doc, "为什么需要 is_mention")

    para(doc, "v2 里有一批机构号落在「传谣」侧，逐条看发现它们既不在传也不在辟，是在发布原始信息：")

    mono(doc, """
vt=1 @陕西省地震局  【陕西省地震局】陕西地震台网正式测定:07月14日11时13分…
vt=1 @秀洲发布      【#多地店老板带伤摆拍被顾客殴打# 警方：均为虚构，已依法处罚】
vt=3 @上海徐汇发布  【感染HPV就等于得宫颈癌？】过分夸大→网页链接
vt=2 @蚌埠门户      蚌埠警方公布3起打击网络谣言典型案例…
""")

    para(doc, "修法是给 is_mention 加第三条规则：**机构号一个否定词都没有，就是通报**。"
              "negated 由调用方传入「这条帖是否已被判成辟谣」—— 表了态的留在 debunk，不表态的才算通报。"
              "38 条重判后：mention 36 / debunk 2 / rumor 0。")

    h2(doc, "2.2 内容层：14 个信号与它们的权重")

    table(doc,
          ["信号", "权重", "判什么", "备注"],
          [
              ["fact_conflict", "0.55", "与已核事实冲突", "唯一能单独越过高危线"],
              ["internal_conflict", "0.20", "同案数值互斥", "要靠评论时间线喂料"],
              ["subject_drift", "0.20", "主体与后果错位", ""],
              ["no_material", "0.16", "有可检验指称却不给材料", ""],
              ["detail_sync", "0.15", "多账号逐字复述同一段", ""],
              ["single_source", "0.14", "只有一两个账号在说", ""],
              ["imperative", "0.14", "罕见号召词", ""],
              ["vague_attr", "0.12", "模糊归因", "「据知情人士」"],
              ["template", "0.12", "谣言模板句式", ""],
              ["hedge", "0.10", "免责词打前站", "「听说」「据说」"],
              ["no_authority", "0.10", "无权威源", ""],
              ["absolute", "0.08", "绝对化断言", ""],
              ["emotion", "0.08", "情绪诱导", ""],
              ["stale_ref", "0.06", "旧时间锚 + 现在时", ""],
              ["coordinated_push", "0.05", "有组织刷屏", "压到最低：传播方式 ≠ 内容为假"],
          ],
          widths=[95, 45, 150, 175], size=8)

    callout(doc, "诚实结论：",
            "删掉 facts.yaml 里对应的事件，0.66 高危立刻降到 0.36。**一条事实命中就是全部判别力**，"
            "库外谣言卡在结构天花板 0.36。真跑 46 条人工谣言：库里有 97%（34/35），库里没有 0%（0/11）。")

    h2(doc, "2.3 那个 96% 是假的")

    para(doc, "之前一直报「84 条判对 81 = 96%」。查下去发现：`tests/test_golden.py` 判的不是 `early.py`，"
              "而是 `scripts/make_golden.py` 里的 `label_of()` —— **一个纯正则**。"
              "而 golden.jsonl 的 label 默认就等于 auto（label_of 的产物）。")

    para(doc, "**96% 是「正则在自己生成的集合上」的分数，引擎一次都没被调用。**")

    para(doc, "真跑 EarlyDetector.scan()：")

    table(doc,
          ["", "人工谣言 46 条", "人工正常 36 条"],
          [
              ["引擎判谣", "34", "0"],
              ["引擎判正常", "12", "36"],
              ["召回 / 误报", "73.9%", "0.0%"],
          ],
          widths=[110, 140, 140])

    para(doc, "按事件拆开更清楚：yuan_chengjie_laolai 召回 34/35，其余 8 个事件里 7 个零命中。"
              "**不是判据不行，是事实库只有 8 个事件。**")

    doc.add_page_break()

    # ---------------- 三、水军监控
    h1(doc, "三、水军监控")

    h2(doc, "3.1 四条成立的判据")

    table(doc,
          ["判据", "算法", "实测"],
          [
              ["注册时间秒级\nregtime.py",
               "秒差 ≤2.0 算同批，SAME_SEC_MIN=3，SAME_SEC_RATIO=0.10\n"
               "SCRIPT_SPAN=60 / MANUAL_SPAN=3600",
               "26 个商单号 42.3% 同日注册 vs 随机 3.8%（11 倍）\n14 个号同一秒"],
              ["单人连转\nburst.py",
               "chain(ts, 60s)，.burst（≥10 条）与 .sustained（间隔中位 ≤120s）必须拆开",
               "组合判据 7/883 = 0.69%，其中 5 个是硬的"],
              ["转发数注水\nrepeat.py",
               "REPEAT_MIN=5 + TOTAL_MIN=10\ndup_ratio = 1 − 人数/条数",
               "一人转 2,201 次\n全库 1,971 条帖有单人重复 ≥5"],
              ["同图\nmedia.py",
               "pHash 32×32 DCT + numpy bitwise_count 全表异或\nsafe_crop_dist(n)",
               "3 团，误报 0"],
          ],
          widths=[85, 195, 175], size=8)

    h2(doc, "3.2 十一次判据失效")

    para(doc, "这一节是整份报告最有价值的部分。以下每一条都曾经「听起来很有道理」，"
              "在真实数据上全部被推翻，每一条都附实测数字。")

    table(doc,
          ["判据", "直觉", "实测结果", "死因"],
          [
              ["爆量帖 CV", "水军发的帖间隔均匀，CV 低",
               "低 CV 命中的是媒体号，组织偏斜 18.62 vs 全体 3.14", "媒体号才发得最规律"],
              ["潜伏孤峰断崖", "水军平时不动，某天爆发",
               "波动极小的是搬运号", "搬运号才是最平的"],
              ["共转投影", "水军互转形成小圈子",
               "模块度 0.633，8 个团伙全是粉丝团", "粉圈与水军同构"],
              ["pHash 跨账号", "同一张图被多个号发",
               "4 对人工核对只有 1 对真（和服街拍 d=0）\n另 3 对是「图片已失效」占位图 / 两种截图",
               "pHash 对截图无效：截图 90% 面积是 UI"],
              ["事件类型余弦", "同一团伙发的领域一样",
               "随机两号中位 0.83、共转对 0.99，区分度 2 倍\n62.8% 的帖是「娱乐」",
               "向量都指向同一方向"],
              ["关注关系", "水军互相关注",
               "3,231 号 × 83,725 边，互关只有 7 对（0.006%）", "水军不互关"],
              ["@ 图", "@ 形成双向对话",
               "982,872 边，双向 211（0.17%）", "@ 是向心的，指向大 V"],
              ["注册时间按天", "水军同一天批量注册",
               "只 11 倍，且公司矩阵也同日", "公司开号也是同一天"],
              ["异常边（链图）", "不在三角形里的边是异常",
               "445 条里第一条就是已知那对 6416687437↔6856585079", "只是度数低，不是异常"],
              ["内容层单条", "一套判据能抓 70%+",
               "A 正文重叠 49% / B 引文否定 71% / C 通稿 47%，并集 92%",
               "单条最高只有 71%"],
              ["评论时间线", "水军冲击会让评论量不衰减",
               "max_id=0 就是没下一页；total=623 的帖只抓到 4 条（0.6%）",
               "接口不翻页（后来换了端点解决）"],
          ],
          widths=[80, 115, 175, 105], size=7.5)

    h2(doc, "3.3 三档分层：判据不能互换")

    para(doc, "用 weibo_dataset.csv 那 568 个号按可见度切三档，同一批单特征 AUC 完全变形：")

    table(doc,
          ["特征", "low 档 (194)", "mid 档 (104)", "high 档 (270)", "全部 (568)"],
          [
              ["mbrank", "0.500", "0.322", "0.042", "0.083"],
              ["interact", "0.500", "0.512", "0.070", "0.158"],
              ["followers_count", "0.554", "0.750", "0.214", "0.188"],
              ["urank", "0.627", "0.483", "0.240", "0.311"],
              ["verified", "0.529", "0.642", "0.495", "0.304"],
          ],
          widths=[110, 90, 90, 90, 80])

    callout(doc, "结论：",
            "一眼假的低端号用画像特征（AUC 0.917）；中高端号用粉丝数反向（AUC 0.214）；"
            "真实微博批次用 regtime（11 倍）。**拿第一套去第三行场景，一个都抓不到。**")

    doc.add_page_break()

    # ---------------- 四、早期谣言
    h1(doc, "四、早期谣言监控")

    h2(doc, "4.1 唯一活着的账号层信号")

    para(doc, "42.3% vs 3.8% 这个 11 倍差距是全部账号层判据里唯一没有失效的。但它的语义必须说清楚：")

    callout(doc, "它判的是「同批」，不是「水军」：",
            "568 个号上 AUC 0.445（水军反而更老），regtime.note() 在 283 个正常号上触发 0.0%。"
            "靶子是批量买的号，不是老号被拿去刷。")

    para(doc, "所以文案全部重写，并把这条钉进测试：")

    mono(doc, """
改前  同秒批次：14/14 个号（100%）在秒级重合
改后  同批注册：14/14 个号（100%）注册于同一秒（说明这批号同源，不说明它们在刷量）；最大一批 ...

# tests/test_regtime.py::test_note_hit
assert n.startswith("同批注册")
assert "同源" in n
assert "水军" not in n        ← 钉住措辞
""")

    para(doc, "跨平台验证时这条彻底失效：TwiBot-22 的 415,624 个号里，"
              "bot 同日注册 0.10% vs human 0.11% —— **0.92 倍，完全无区分度，甚至反向**。"
              "而微博上是 11 倍。")

    callout(doc, "结论：",
            "注册时间集中度是「微博号商生态」特有的，不是水军通用特征。")

    doc.add_page_break()

    # ---------------- 五、本轮新增
    h1(doc, "五、本轮新增的三类判据")

    h2(doc, "5.1 狗哨话题")

    para(doc, "问的是：月经、抽烟、动保、女厕所、打拳、同性恋这六类话题，怎么监控它们的增长趋势、"
              "怎么判断是不是水军或谣言。")

    h3(doc, "词表必须三层，纯词表会被字面义淹没")

    mono(doc, """
月经   2,437 条  月经833 卫生巾759 痛经386 经期370 大姨妈254
抽烟   3,457 条  抽烟1575 吸烟1164 电子烟464 戒烟335 二手烟198
动保   3,243 条  流浪猫781 流浪狗605 动物保护561 动保386 投毒288
女厕所 1,887 条  偷拍1541 女厕290 女厕所163 男厕140 第三卫生间9
打拳   1,100 条  打拳537 女拳370 拳师108 性别对立90 男拳43
同性恋 2,848 条  拉拉1149 同性1015 同性恋477 LGBT458 出柜179
""")

    para(doc, "抽样看，四组根本不能用：`女厕所` 里 `偷拍` 占绝对多数（酒店偷拍、自拍被偷拍）；"
              "`打拳` 的 537 次大半是字面（打拳部分会相当精彩，拍戏）；"
              "`同性恋` 的 `拉拉` 1,149 次是「拉拉他的衣袖」。")

    para(doc, "修法是 main + ctx + bad 三元组：**主词和语境词必须同时出现**，任一 bad 命中直接丢掉。")

    table(doc,
          ["话题", "词命中", "词+语境", "留存", "丢弃原因"],
          [
              ["月经", "2,128", "1,289", "60.6%", "无语境 839"],
              ["抽烟", "3,348", "988", "29.5%", "无语境 2,349 · 反例 11"],
              ["动保", "3,215", "398", "12.4%", "无语境 2,817"],
              ["女厕所", "302", "300", "99.3%", "无语境 2（ctx 词全是单字，等于没筛）"],
              ["打拳", "1,088", "637", "58.5%", "反例 147 · 无语境 304"],
              ["同性恋", "1,182", "373", "31.6%", "无语境 809"],
          ],
          widths=[55, 65, 65, 55, 200], size=8)

    h3(doc, "九个尖峰，九个真事件")

    table(doc,
          ["话题", "月份", "条数", "倍数", "通稿率", "是什么事"],
          [
              ["月经", "2024-11", "328", "×5.8", "0.13%", "卫生巾塌房（长度虚标）"],
              ["月经", "2024-05", "66", "×3.5", "0.19%", "复旦《中国育龄女性生殖健康研究报告》"],
              ["月经", "2024-03", "51", "×3.2", "0.24%", "三八节 + 月经羞耻 + 西班牙免费经期产品"],
              ["月经", "2024-06", "56", "×2.8", "2.08%", "考试季药物推迟经期"],
              ["月经", "2023-10", "50", "×2.4", "0.00%", "经期养生科普"],
              ["月经", "2023-09", "46", "×2.3", "4.54%", "卫生巾免税（增值税法征求意见）"],
              ["月经", "2023-12", "60", "×2.1", "0.17%", "甘肃震区卫生巾捐赠"],
              ["抽烟", "2024-05", "61", "×2.8", "1.20%", "世界无烟日 + 油烟致女性肺癌"],
              ["打拳", "2023-06", "30", "×2.4", "0.23%", "《消失的她》+ 女导游紧身裤"],
          ],
          widths=[50, 60, 45, 45, 55, 175], size=8)

    callout(doc, "九个尖峰，九个真事件，零投放。",
            "通稿率最高 4.54% 那个月是「卫生巾免税」的媒体同步报道。动保 / 女厕所 / 同性恋三个话题 16 年全是平线。")

    h3(doc, "决定性反证：投放号零命中")

    para(doc, "三个商单矩阵号的 zip 全扫（234 + 219 + 247 = 700 条帖），狗哨命中 **0**。"
              "扩大到底 562 个号、40,897 条帖之后：")

    table(doc,
          ["", "有帖号", "命中号", "号命中率", "总帖", "命中帖", "帖命中率"],
          [
              ["水军", "165", "3", "1.818%", "5,838", "3", "0.051%"],
              ["正常", "272", "13", "4.779%", "21,393", "14", "0.065%"],
          ],
          widths=[55, 55, 55, 65, 55, 55, 65], size=8)

    para(doc, "**水军只有正常号的 0.78 倍。** 而水军那 3 条命中，3 条全是软文：")

    mono(doc, """
[月经] 疯狂轻松背单词不得不看 一个方子治好每月痛经 女孩必看 男生帮忙转给她吧
[月经] 纾缓经痛喝点红酒 红酒辛甘性温 有温阳补血及缓急止痛的功效…
[抽烟] 抽烟现在很多年轻的美眉都有抽烟的习惯 对肌肤的危害真的非常大…
""")

    para(doc, "正常号那 14 条全在讨论：`对于这种劝阻吸烟的网红你怎么看` / "
              "`高铁站终于广播处罚吸烟的相关法律了` / `从菜菜勇敢为月经发声` / `男宝妈带男宝进女厕`。")

    callout(doc, "完整结论：",
            "① 数量上水军更少（0.78 倍），不关心这些议题；② 内容上 3/3 是软文，只在能卖货时借由头出现。"
            "投放号既不讨论也不推动狗哨话题，只是路过卖东西。")

    h2(doc, "5.2 领域达人")

    para(doc, "问的是：领域达人不小心发了错误内容怎么办。")

    para(doc, "第一次尝试用「文本像不像达人」判，直接失效：有 content domain 的号 cov 中位 0.52，"
              "无 domain 的 0.56 —— **没有沟**。看术语集就明白了：")

    mono(doc, """
爱奇艺       cov=0.96  代言人 / 傅云深 / 传送门 / 主创        ← 影视宣发
广东朱小姐    cov=0.98  上证指数 / 个股 / 仓位 / 主力 / 亏损    ← 股票号
王珞丹工作室  cov=0.77  丹丹 / 丹磁 / 井柏然 / 亮相            ← 粉圈
太原校园     cov=0.82  人民日报 / 传媒 / 人间烟火 / 充满希望     ← 校园号
""")

    para(doc, "**每家营销号都有自己稳定的内容域。** 一个 500 万粉财经号和一家股评营销号在文本层是同一件事。")

    para(doc, "改成用户给的定义之后（粉丝 ≥10 万 + 活跃度），池子建起来了：")

    table(doc,
          ["筛选", "账号数"],
          [
              ["graph.kuzu 里 followers ≥ 10 万", "2,588"],
              ["＋ 本地有正文 / 已抓时间线", "2,417"],
              ["＋ 术语集建成功（cov ≥ 0.35 且术语 ≥ 8）", "459（19.0%）"],
          ],
          widths=[280, 120])

    para(doc, "但 459 个可用画像的 coverage 中位只有 0.19，所以「越界判据」只能在真实帖上量误报。"
              "10,992 条自身帖实测：")

    table(doc,
          ["版本", "误报率", "触发构成"],
          [
              ["第一版", "24.913%", "数字 2,550 / 绝对化 364 / 自报资质 149 / 模糊归因 3"],
              ["修三处后", "1.628%", "数字 93 / 绝对化 64 / 自报资质 27 / 模糊归因 1"],
          ],
          widths=[90, 90, 240])

    para(doc, "三处退化，第一个是主因：")

    mono(doc, """
① alerts 用原始 text 不是 clean(text)
   微博正文里全是有 <a href="...containerid=231522type%3D1%26t%3D10...">
   RE_QTY 的单位表里有 %，于是 type%3D1%26t%3D10 里的 1% 命中了「数字」
   2,550 / 2,800 条误报全是这一处

② drop > 0.6 在小 base 上退化成空判据
   459 个可用画像 self_med 中位只有 0.0206，227 个（49.5%）< 0.02
   base=0.02 时 drop>0.6 要求 hit<0.008，即「一个术语都没命中」

③ 「术语命中为 0」有两种判据分不开
   真越界 vs 帖本来没内容（音频简介、发布了头条文章、第N集更新）
""")

    callout(doc, "最终：",
            "误报 1.628%，检出 5.528%。剩下那 1.6% 全是「达人发日常帖」（节日祝福、剧照、生活记录）——"
            "要再压得加「这条帖有没有实质主张」这一档。")

    h2(doc, "5.3 对立度")

    para(doc, "问的是：两个对立阵营各自的说法重合度 + 假想敌检测 + 两边互不引用对方的证据。")

    para(doc, "第一版全错 —— 直接在整月语料上按关键词分边：")

    mono(doc, """
卫生巾免税  A 27 / B 503     B 边全是「双十一省钱指南」「欧盟反补贴调查」
男童进女厕  A 2457 / B 93    A 边全是「资本主义铁拳教育」「OpenAI 解雇派遣工」
月经羞耻    A 796 / B 22568  B 边全是「拒绝反弹」「开什么车跟爱国有关系么」
""")

    para(doc, "修法是加 gate 前置筛。加完之后样本骤降，四个议题全部「每边不足 20 条」："
              "卫生巾免税 130→A4/B1、消失的她 1107→A12/B24、男童进女厕 92→A56/B0、月经羞耻 149→A34/B7。")

    para(doc, "放宽窗口到 2023-06~12 之后，「消失的她」跑出了结果：")

    table(doc,
          ["指标", "值"],
          [
              ["过 gate", "3,562 条"],
              ["A 边 / B 边", "51 / 49"],
              ["对立度", "0.43"],
              ["说法重合", "0%"],
              ["互引 A→B / B→A", "0% / 0%"],
              ["人身攻击", "9%"],
              ["假想敌密度 A 边", "4%"],
              ["假想敌密度 B 边", "84%"],
          ],
          widths=[150, 120])

    mono(doc, """
A 边：208w一边霸凌女素人 粉丝一边打女权帮208w洗地 还要骂观众厌女…
      一边享受特权打压普通女性 一边利用女权洗地 到底谁厌女

B 边：现在拳师已经无耻到这个程度了吗？消防员在救人…当然 以上这些道理女拳是不会在意的
      那些在网上打拳的女拳师不一定是女性 这些人在网上煽动仇恨 刻意制造性别对立
""")

    callout(doc, "A 边在讨论概念，B 边在打人。",
            "84% vs 4% 这个不对称是关键：「打拳」这个框架本身靠虚构对立面运作 —— "
            "它不需要论点，只需要一个敌人。")

    para(doc, "接进 L2 时换了做法：不分边，只量「这批帖里有多少条在打一个虚构的敌人」。"
              "随机抽 3,000 条实测基线 **0.485%**，对 25% 门槛有 51 倍间距。")

    para(doc, "调这个基线花了两轮：第一版 1.04%，一半是误伤 —— `圣母玛利亚` / `洗地机` 撞上框架词，"
              "`果然` / `不愧是` 在测评里满地跑（果然好看、真不愧是影帝）。"
              "加 ENEMY_BAD 剔除 + 收紧 RE_IRONY 后降到 0.485%。")

    doc.add_page_break()

    # ---------------- 六、L2 实录
    h1(doc, "六、完整 L2 运行实录")

    para(doc, "上面五类判据全部接在 verify_queue.py 的 L2 里，一次调用全部输出。"
              "以下是一条真实争议帖的完整记录。")

    mono(doc, """
$ python -m scripts.verify_queue --max 2

图库 <GraphDB data\\graph.kuzu 账号 211871 帖子 739642 转发 915051 379MB>
======================================================================
L2 取证 · 2 条待查
======================================================================

[1/2] 女子三十岁前离婚三十九岁重生  (A 档 / 后果性谓词)
    样本 26 条 · 现场辟谣 0 条（strong 0）
    假想敌密度 12%，未到门槛
    图片 1350587 张在库，无复用
        评论 p1: 8 条（新 8）累计 8 / 18
    评论 8/18 条（覆盖 38.89%，跨度 82 分钟）
    → unverified（优先级 0.13）证据 0 条

[2/2] 厉娜商务报价被曝180万  (B 档 / 指控传言句式、含具体数字)
    样本 25 条 · 现场辟谣 0 条（strong 0）
    ⚠ 人群形状：14 个号里没有一个单类型（都在跨领域转发）
    假想敌密度 0%，未到门槛
    图片相似（距离 12，未当证据）
    截图文字太少（1 字），跳过
    图片 1350587 张在库，无复用
        评论 p1: 19 条（新 19）累计 19 / 420
        ...（p2~p10 各约 19 条）
        评论 189/420 条（覆盖 4.52%，跨度 300 分钟）
    → conflicting（优先级 0.83）证据 1 条
      · [medium] 金额：最早「180万元」(11-05 00:06:27 加一一鸭)，
                  后来的「10万」(11-05 08:16:58 装傻才会幸福) 被缩小 18 倍

======================================================================
已证伪 0 · 有矛盾 1 · 未获证据 1
""")

    h2(doc, "6.1 这次运行抓到了什么")

    para(doc, "第二条抓到的东西是真的：")

    callout(doc, "internal_conflict 命中：",
            "同一件事，最早的说法是「180 万」，7 小时 10 分钟后变成了「10 万」，相差 18 倍。"
            "而且「10 万」这个说法来自另一个账号，不是同一人改口。")

    para(doc, "这个判据的权重只有 0.20，但它单独把这条帖的优先级推到 0.83（最高一档）。"
              "原因是它必须喂「评论时间线」才能工作 —— 而当时只有 4.52% 的评论被采到。"
              "如果评论接口没修（那轮换了端点才把观测深度从 0.6% 提到 4.52%），这条证据根本不会出现。")

    h2(doc, "6.2 五条判据会不会打架")

    para(doc, "会，而且打架的方式是对的。上例中：")

    bullet(doc, "stance 报「假想敌密度 12%，未到门槛」→ 这条帖在讨论事件，不是在打人")
    bullet(doc, "expert 报「人群形状：14 个号里没有一个单类型」→ 参与讨论的是跨领域号，不是粉丝团")
    bullet(doc, "dogwhistle 不适用（这条帖不属于六个狗哨话题）")
    bullet(doc, "regtime 不出声 → 14 个号注册时间分散，不是同批")
    bullet(doc, "只有 internal_conflict 命中 → 唯一硬证据")

    para(doc, "**这正是想要的行为**：四条判据说「没发现异常」，一条判据说「这里有矛盾」。"
              "如果五条全响，反而说明判据太宽。")

    doc.add_page_break()

    # ---------------- 七、边界
    h1(doc, "七、能做什么，不能做什么")

    h2(doc, "7.1 三条硬边界")

    table(doc,
          ["边界", "具体数字", "含义"],
          [
              ["观测深度",
               "转发关系 0.018%\n评论 4.52%（10 万评论的帖）",
               "只能测「我看到的」，测不了「全站」"],
              ["事实库天花板",
               "8 个事件 / 18 条正则\n库内召回 97%，库外 0%",
               "内容层判据的上限是事实库大小，不是算法"],
              ["标注样本",
               "1,900 条（人工 970 + LLM 930）\nrumor 侧 445 条，CI ±4.64%",
               "要压到 ±2.7% 需 n≈1,300"],
          ],
          widths=[80, 165, 210], size=8)

    h2(doc, "7.2 大规模测试可行性")

    table(doc,
          ["层", "能不能大规模测", "缺什么"],
          [
              ["内容层", "⚠️ 1,900 条", "补到 3,000 条可压到 ±2.7%"],
              ["账号层（微博）", "✅ 562 号全量可跑", "已完成"],
              ["账号层（Twitter）", "✅ 41.5 万号", "但 regtime 0.92 倍不成立"],
              ["传播层（链图）", "⚠️ 225,202 边", "只对「有回应」的样本有效"],
              ["投放型协同", "❌ 召回 0/26", "商单号不产生图上的边"],
              ["跨源", "❌ 交集 57", "corpus ∩ zyj 只有 57 个作者"],
          ],
          widths=[95, 145, 215], size=8)

    h2(doc, "7.3 三个「测不出不等于不存在」")

    para(doc, "这三点必须写清楚，否则前面的结论会被误读成「不存在」：")

    bullet(doc, "狗哨话题九个尖峰全是真事件 —— 但那是 1,019 个 normal 采样号的视野，本来就没采水军号")
    bullet(doc, "274 个水军号狗哨命中率 0.78 倍 —— 但 weibo_dataset.csv 的「正常」标签本身有噪声"
                "（正常号里 22% 也是 filler 内容）")
    bullet(doc, "Twitter spambot 七项指标全反向 —— 但 Cresci 的 social_spambots 是「隐身型」，"
                "不是「刷屏型」，不能代表所有 spambot")

    doc.add_page_break()

    # ---------------- 八、下一步
    h1(doc, "八、下一步")

    h2(doc, "8.1 继续做能立刻见效的三件")

    table(doc,
          ["任务", "为什么值", "成本"],
          [
              ["补标 debunk 侧 1,532 条\n（LLM 已预标 930 条）",
               "rumor 侧 CI 从 ±4.64% 压到 ±2.7%",
               "LLM 已跑完，人工抽查即可"],
              ["从传谣帖人工提炼\n20~30 条 wrong_patterns",
               "直接抬高事实库天花板 —— 现在库外召回 0%",
               "需人工读 1,143 条传谣帖"],
              ["抓 1,999 条 debunk 侧剩余标注",
               "内容层判据的分母",
               "约 1,500 条待标"],
          ],
          widths=[110, 210, 135], size=8)

    h2(doc, "8.2 需要新数据源的两件")

    bullet(doc, "扩标注样本到几万个号 —— 现有唯一中文 label 只有 568 个。"
                "可行的路：按「异常账号」筛出一批候选，人工标 500~1,000 个，再半监督扩")
    bullet(doc, "跨平台内容层验证 —— Cresci 是英文 2014-2015 的「隐身型」，"
                "要真做跨平台，需要找中文的 spambot 语料（现在没有）")

    h2(doc, "8.3 不建议做的")

    para(doc, "以下三条已经被实测推翻，不建议再投入：")

    bullet(doc, "用「热度异常」判水军 —— 九个尖峰全是真事件，水军 0.78 倍不在场")
    bullet(doc, "用「图结构」判投放型协同 —— 26 个商单号在四张图里全是零边")
    bullet(doc, "用「注册时间」做跨平台通用判据 —— Twitter 上 0.92 倍，方向都不对")

    # ---------------- 结尾
    doc.add_page_break()
    h1(doc, "附：这份报告的方法")

    para(doc, "每一节的数字都来自仓库里的实测产物，路径写在 README 对应章节里。"
              "所有「已经做过的」都能用一条命令重跑，所有「证伪的」都留下了当时的数字和死因。")

    para(doc, "最重要的一条经验写在这里：")

    callout(doc, "不报错只失效。",
            "这十六轮里最耗时的不是写代码，是发现「脚本跑完了、没报错、结果是错的」。"
            "RapidOCR 静默返回空 Page、zip 里没有 t 字段所以时间戳全 0、"
            "搜索结果不是精确匹配所以每条帖都算同一个作者、"
            "三行缩进错位让整批返回空、HTML 里的 1% 触发了数字断言 —— "
            "这些都不会抛异常，只会给你一个看起来合理的错数字。")

    n = doc.add_paragraph()
    n.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _font(n.add_run("（全文完）"), BODY_FONT, 10, False, (0x88, 0x88, 0x88))

    doc.save(str(out_path))
    return out_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="微博谣言与水军监控_技术报告.docx")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if not out.is_absolute():
        out = ROOT / out
    p = build(out)
    print(f"已生成 {p}  ({p.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
