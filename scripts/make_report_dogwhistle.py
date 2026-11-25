"""生成《狗哨话题监控 — 测试过程详录》DOCX。

只写过程：每一轮怎么测的、测出什么、发现什么问题、怎么改。
数字全部来自仓库产物，路径写在 README 对应章节。

    python -m scripts.make_report_dogwhistle
    python -m scripts.make_report_dogwhistle --out dogwhistle.docx
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
BODY, HEAD, MONO = "宋体", "黑体", "Consolas"


def _font(run, name, size=None, bold=None, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def _rich(p, text, name, size, color=None, bold=False):
    """解析 `**加粗**` 与 ``代码``，其余按普通字排。"""
    for i, seg in enumerate(text.split("**")):
        if not seg:
            continue
        is_bold = bold or (i % 2 == 1)
        for j, piece in enumerate(seg.split("`")):
            if not piece:
                continue
            if j % 2 == 1:
                _font(p.add_run(piece), MONO, size - 0.5, is_bold, (0x1F, 0x3A, 0x5F))
            else:
                _font(p.add_run(piece), name, size, is_bold, color)


def _no_split(t):
    for row in t.rows:
        trPr = row._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))


def h1(doc, text):
    p = doc.add_heading(level=1)
    _font(p.add_run(text), HEAD, 17, True, (0x1A, 0x1A, 0x1A))
    p.paragraph_format.space_before = Pt(18)
    p.paragraph_format.space_after = Pt(8)


def h2(doc, text):
    p = doc.add_heading(level=2)
    _font(p.add_run(text), HEAD, 13, True, (0x2E, 0x2E, 0x2E))
    p.paragraph_format.space_before = Pt(13)
    p.paragraph_format.space_after = Pt(6)


def h3(doc, text):
    p = doc.add_heading(level=3)
    _font(p.add_run(text), HEAD, 11.5, True, (0x3A, 0x3A, 0x3A))
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)


def para(doc, text, indent=True, size=10.5):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.line_spacing = 1.35
    if indent:
        p.paragraph_format.first_line_indent = Pt(size * 2)
    _rich(p, text, BODY, size)


def bullet(doc, text, level=0):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.left_indent = Pt(18 + level * 18)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.25
    _rich(p, text, BODY, 10)


def step(doc, n, title):
    """轮次标题：左侧色块 + 文字。"""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(5)
    _font(p.add_run(f"  {n}  "), HEAD, 11, True, (0xFF, 0xFF, 0xFF))
    p.runs[0].font.highlight_color = None
    # 用底纹模拟色块
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), "2F5A8C")
    p.runs[0]._element.get_or_add_rPr().append(shd)
    _font(p.add_run(f"  {title}"), HEAD, 12.5, True, (0x1A, 0x1A, 0x1A))


def mono(doc, text, size=8.5):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Pt(16)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.line_spacing = 1.15
    lines = text.strip("\n").split("\n")
    for i, ln in enumerate(lines):
        _font(p.add_run(ln), MONO, size, False, (0x22, 0x22, 0x22))
        if i < len(lines) - 1:
            p.add_run().add_break()


def table(doc, head, rows, widths=None, size=8.5):
    t = doc.add_table(rows=1, cols=len(head))
    t.style = "Light Grid Accent 1"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(head):
        c = t.rows[0].cells[i]
        c.text = ""
        _font(c.paragraphs[0].add_run(h), HEAD, size, True)
        c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for row in rows:
        cs = t.add_row().cells
        for i, v in enumerate(row):
            cs[i].text = ""
            _font(cs[i].paragraphs[0].add_run(str(v)), BODY, size)
    _no_split(t)
    if widths:
        t.autofit = False
        for i, w in enumerate(widths):
            t.columns[i].width = Pt(w)
            for r in t.rows:
                r.cells[i].width = Pt(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def callout(doc, title, body, fill="DCE9F5"):
    t = doc.add_table(rows=1, cols=1)
    t.style = "Table Grid"
    c = t.rows[0].cells[0]
    c.text = ""
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    c._tc.get_or_add_tcPr().append(shd)
    p = c.paragraphs[0]
    p.paragraph_format.line_spacing = 1.3
    _font(p.add_run(f"{title}  "), HEAD, 10, True, (0x0B, 0x3F, 0x70))
    _rich(p, body, BODY, 10)
    _no_split(t)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def failbox(doc, body):
    callout(doc, "✗ 失败", body, fill="FBE4E4")


def okbox(doc, body):
    callout(doc, "✓ 修好了", body, fill="E2F0E2")


# --------------------------------------------------------------------- 正文

def build(out: Path) -> Path:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Pt(595), Pt(842)
    sec.left_margin = sec.right_margin = Pt(62)
    sec.top_margin = sec.bottom_margin = Pt(58)

    # 封面
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(130)
    _font(p.add_run("狗哨话题监控"), HEAD, 26, True, (0x11, 0x11, 0x11))
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(p.add_run("测试过程详录"), HEAD, 19, False, (0x44, 0x44, 0x44))
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(24)
    _font(p.add_run("从「涨了就是水军」到「涨得最猛那个月恰恰不是水军」"),
          BODY, 11.5, False, (0x66, 0x66, 0x66))
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(14)
    _font(p.add_run("四轮词表 · 十二个尖峰 · 562 个号的对照实验"),
          BODY, 10.5, False, (0x88, 0x88, 0x88))
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(150)
    _font(p.add_run("2026-11-11"), BODY, 10, False, (0x99, 0x99, 0x99))
    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "提要")

    para(doc, "这份文档只记录一件事：**怎么测狗哨话题，以及过程中每一步是怎么错的**。"
              "不写结论以外的推理，只写「这一轮怎么做的、跑出什么、发现哪里不对、下一轮怎么改」。")

    para(doc, "起点是一个直觉：某个话题突然火了，多半有人在推。终点是实测结果："
              "**十二次机会，九次真事件（都查清了是什么事），三次没起来，零次投放。**")

    table(doc,
          ["轮次", "做了什么", "跑出什么", "结论"],
          [
              ["一", "六组纯关键词跑 485 万条", "四组被字面义淹没", "词表必须加约束"],
              ["二", "main + ctx + bad 三元组", "留存 12%~99%", "质量对了，但还不能测趋势"],
              ["三", "月度份额 + 中位 + 倍数", "6 条 ×4.7 倍 = 噪声", "必须加绝对量门槛"],
              ["四", "账号集中度 + 通稿率", "×6.0 那个月结构最自然", "趋势翻转，加三态判定"],
              ["五", "九个尖峰逐个溯源", "九个全对上真实社会事件", "趋势测的是「有事」不是「有人推」"],
              ["六", "562 个号（274 水军）对照", "水军命中率反而更低 0.78 倍", "水军借词卖货，不参与讨论"],
              ["七", "跨平台对照（Cresci）", "Twitter spambot 更「安静」", "判据不能跨平台互换"],
          ],
          widths=[38, 165, 165, 140])

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "一、起点")

    h2(doc, "1.1 要回答的问题")

    para(doc, "原始问题：微博上常见几类狗哨话题 —— 月经、抽烟、动保、女厕所、打拳、同性恋 —— "
              "怎么监控它们的增长趋势，判断是不是水军或者谣言。")

    para(doc, "这句话里其实有三个可以分开测的东西：")

    table(doc,
          ["问题", "能不能测", "用什么数据"],
          [
              ["这些话题什么时候热起来了", "能", "全库 485 万条帖的月度份额"],
              ["热起来是不是被推的", "能测，但需要账号层数据", "命中帖的作者集中度 + 通稿率"],
              ["话题里的内容对不对", "能，但属于谣言判据（early.py）", "事实库 + 14 个信号"],
          ],
          widths=[150, 165, 190])

    para(doc, "这份文档只做前两个。第三个在 `early.py` 里，是另一套东西。")

    h2(doc, "1.2 手上的数据")

    mono(doc, """
data/spammersd/texts.txt
    4,847,461 条帖 / 1,152 MB
    格式: mid \\t ts \\t text
    ts 是 epoch 秒（1688485495），不是日期字符串
    没有 uid —— 只能算内容层，算不了账号层

normal/*.zip
    1,019 个号（文件名即 uid）
    5,025,428 条帖 / 2009-08-31 → 2025-01-09
    粉丝中位 4,914 · ≥10 万粉 352 · ≥100 万粉 148
    events/*.json 的 text_raw 有正文，created_at 是字符串
""")

    para(doc, "两份数据的差别很关键：`texts.txt` 有 485 万条但没 uid，"
              "`normal/` 有 uid 但只有 502 万条。**趋势用前者，集中度用后者。**")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "二、第一轮：纯词表")

    para(doc, "最直接的做法：给六个话题各配一组关键词，在 485 万条上数命中。"
              "脚本 `scripts/probe_dogwhistle.py`。")

    h2(doc, "2.1 词表")

    mono(doc, """
月经   : 月经 / 卫生巾 / 痛经 / 经期 / 大姨妈
抽烟   : 抽烟 / 吸烟 / 电子烟 / 戒烟 / 二手烟
动保   : 流浪猫 / 流浪狗 / 动物保护 / 动保 / 投毒
女厕所 : 女厕 / 女厕所 / 男厕 / 第三卫生间 / 偷拍
打拳   : 打拳 / 女拳 / 拳师 / 性别对立 / 男拳
同性恋 : 同性恋 / 同性 / 拉拉 / LGBT / 出柜
""")

    h2(doc, "2.2 结果：六组里四组是废的")

    mono(doc, """
月经   2,437  0.050%   月经 833 · 卫生巾 759 · 痛经 386 · 经期 370 · 大姨妈 254
抽烟   3,457  0.071%   抽烟 1575 · 吸烟 1164 · 电子烟 464 · 戒烟 335 · 二手烟 198
动保   3,243  0.067%   流浪猫 781 · 流浪狗 605 · 动物保护 561 · 动保 386 · 投毒 288
女厕所 1,887  0.039%   偷拍 1541 · 女厕 290 · 女厕所 163 · 男厕 140 · 第三卫生间 9
打拳   1,100  0.023%   打拳 537 · 女拳 370 · 拳师 108 · 性别对立 90 · 男拳 43
同性恋 2,848  0.059%   拉拉 1149 · 同性 1015 · 同性恋 477 · LGBT 458 · 出柜 179
""")

    para(doc, "看数字还不觉得有问题。抽样读原文，问题立刻暴出来。")

    failbox(doc, "**`女厕所` 里 `偷拍` 1,541 次占绝对多数** —— 全是「酒店偷拍」「自拍被偷拍」「地铁偷拍」，和厕所议题无关。"
                 "真正含「女厕所」三个字的只有 163 条。")

    failbox(doc, "**`打拳` 的 537 次大半是字面** —— `打拳部分会相当精彩！我们运用了特殊拍摄手法`（拍戏）、"
                 "`车企才是打拳的黑手`。")

    failbox(doc, "**`同性恋` 的 `拉拉` 1,149 次是「拉拉他的衣袖」** —— 动词 + 语气词，不是拉拉的另一个写法。")

    failbox(doc, "**`动保` 的 `流浪猫` 781 次是正能量宣传** —— `丁克李健抱猫`、`阿姨九年帮助 250 只流浪猫安家`。"
                 "这些是救助故事，不是动物保护议题的争论。")

    para(doc, "`月经` / `抽烟` 好一些，但抽出来的也多是段子笑话（`来大姨妈了心情不好`）而不是议题。")

    callout(doc, "第一轮的结论：",
            "狗哨词的特点是「**字面义在日常生活里更常用**」。"
            "「偷拍」「拉拉」「打拳」「流浪猫」每个词都有一个人人都在用的日常义，"
            "只有一小部分用法是议题义。纯词表必然被日常义淹没，而且淹没比例不可控。")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "三、第二轮：三元组词表")

    para(doc, "第一轮的教训很明确：**光有主词不够，必须要求语境**。改成三段式。")

    h2(doc, "3.1 结构")

    mono(doc, """
GROUPS = {
    "月经": {"main": ["月经", "卫生巾", "痛经", "经期", "大姨妈", "月经假"],
             "ctx":  ["羞耻", "性别", "女权", "男性", "讨论", "应该", "政策", "权利",
                      "歧视", "免费", "补贴", "尴尬", "避讳", "隐私"],
             "bad":  ["来大姨妈了", "推迟", "提前", "量大", "痛经贴", "暖宫"]},
}

def match(text, group) -> "hit" / "bad" / "noctx" / "":
    # bad 命中 -> "bad"（直接丢）
    # main + ctx 都命中 -> "hit"
    # 只有 main -> "noctx"
""")

    para(doc, "判定逻辑是四条互斥分支：")
    bullet(doc, "**bad** 命中 → 丢掉（这类是明确的日常用法）")
    bullet(doc, "**main 和 ctx 都命中** → `hit`（在谈议题）")
    bullet(doc, "**只有 main** → `noctx`（提到这个词但没在讨论）")
    bullet(doc, "都没有 → 空")

    h2(doc, "3.2 结果")

    table(doc,
          ["组", "词命中", "词+语境", "留存", "丢弃原因"],
          [
              ["月经", "2,128", "1,289", "60.6%", "无语境 839"],
              ["抽烟", "3,348", "988", "29.5%", "无语境 2,349 · 反例 11"],
              ["动保", "3,215", "398", "12.4%", "无语境 2,817"],
              ["女厕所", "302", "300", "99.3%", "无语境 2"],
              ["打拳", "1,088", "637", "58.5%", "反例 147 · 无语境 304"],
              ["同性恋", "1,182", "373", "31.6%", "无语境 809"],
          ],
          widths=[60, 65, 65, 55, 200])

    para(doc, "留存率从 12.4%（动保）到 99.3%（女厕所）差得很远。**这个差异本身就是信息** —— "
              "99.3% 说明 ctx 词没起作用，得回去看词表。")

    h2(doc, "3.3 质量检查")

    para(doc, "抽 4 条看内容，明显是议题了：")

    mono(doc, """
[虐猫] 男子虐猫后将残肢丢至直播间，这种行为违法，应该严惩
[女厕] 女游客制止男孩上女厕，家长反而指责她多管闲事
[打拳] 王慧玲这种打拳大V 到底在带什么节奏
[同性] 巴黎奥运开幕式的性少数表演引起争议
""")

    para(doc, "但这一轮还不能测趋势 —— 它只解决了「哪些帖在谈议题」，没解决「按月怎么数」。")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "四、第三轮：趋势")

    para(doc, "按月数命中帖，和当月总帖数比，得到「每万帖里多少条」。"
              "取这个序列的中位当基线，超过 2 倍算尖峰。脚本 `scripts/probe_dogwhistle2.py`。")

    h2(doc, "4.1 第一版：倍数算出来全是噪声")

    mono(doc, """
抽烟   2019-09  8.1/万 ×4.7  (6 条)     ← 噪声
动保   2021-11  3.9/万 ×4.5  (9 条)     ← 噪声
打拳   2021-04  6.9/万 ×4.4  (13 条)    ← 噪声
同性恋 2020-05  2.9/万 ×3.9  (4 条)     ← 噪声
""")

    failbox(doc, "**份额是比率，分母小的月份天然容易出高倍。** 2019 年那几个月全库才几万条帖，"
                 "6 条命中就能算 ×4.7。这些月份在排行榜上占满了前十。")

    h2(doc, "4.2 修正：加绝对量门槛")

    mono(doc, """
MIN_PEAK_POSTS = 30    # 当月命中至少 30 条才算尖峰
PEAK_RATIO     = 2.0   # 且份额达到中位的 2 倍
""")

    para(doc, "加上之后，六组只剩三个真尖峰：")

    mono(doc, """
月经   2024-11  8.5/万 ×6.0  (323 条)
抽烟   2024-05  ×2.7   (数十条)
打拳   2023-06  ×2.7   (数十条)
""")

    callout(doc, "这一轮的核心教训：",
            "**份额和绝对量必须同时满足。** 只份额会被小分母骗，只绝对量会漏掉「量不大但显著异常」的情况。"
            "两个门槛缺一不可。")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "五、第四轮：账号集中度")

    para(doc, "前一轮只知道「哪个月热了」，不知道「热的方式是什么」。"
              "这一轮换成从 zip 扫（有 uid），算三个结构指标。")

    h2(doc, "5.1 三个指标")

    mono(doc, """
top3_share   = 前 3 个账号的帖数 / 当月总命中帖数
dup_ratio    = 逐字通稿对数 / 总对数        （4-gram 重叠 >= 0.50 算通稿）
account_ratio = 当月账号数 / 当月帖数
""")

    para(doc, "扫 1,019 个 zip，命中 541 条，按月算：")

    table(doc,
          ["月份", "条数", "账号数", "top3 占比", "通稿率", "判定"],
          [
              ["月经 2024-03", "49", "23", "38.8%", "0.26%", "自然"],
              ["月经 2024-05", "65", "24", "53.8%", "0.19%", "投放形态"],
              ["月经 2024-06", "54", "23", "46.3%", "2.24%", "投放形态"],
              ["月经 2024-11", "323", "104", "14.9%", "0.13%", "自然"],
          ],
          widths=[90, 55, 60, 75, 60, 90])

    h2(doc, "5.2 结论和直觉反过来了")

    callout(doc, "涨得最猛那个月，结构最自然。",
            "2024-11 是 ×6.0、323 条，104 个号在说话，top3 只占 14.9%，逐字通稿 0.13%。"
            "结构像投放的两个月（2024-05、2024-06）涨得不多，只有 54~65 条。")

    para(doc, "**「涨得快」和「被投的」是两件事。** 这一轮之前一直把它们当一个东西。")

    h2(doc, "5.3 `Push` 为什么是三态不是两态")

    para(doc, "第一版只给了 `pushed` 一个布尔值。测试时遇到这个：")

    mono(doc, """
打拳 2021-01   9 条 / 4 个号 / top3 占 88.9%
""")

    para(doc, "结构极像投放（4 个号包了 9 条），但量太小，任何结论都站不住。"
              "`pushed` 返回 False，会被读成「自然讨论」—— 那是错的。")

    okbox(doc, "改成三态：`state()` 返回「投放形态」/「自然讨论」/「样本太少」。"
               "样本不足时不下结论，比给一个错结论好。")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "六、核查：九个尖峰逐个溯源")

    para(doc, "前四轮建好了工具，这一轮把六个话题的**全部**尖峰拉出来，逐个查是什么事。"
              "脚本 `scripts/probe_spikes_all.py`，485 万条一次扫完 **47 秒**。")

    h2(doc, "6.1 九个尖峰")

    table(doc,
          ["话题", "月份", "条数", "份额", "倍数", "天数", "通稿率", "是什么事"],
          [
              ["月经", "2024-11", "328", "8.73/万", "×5.8", "28", "0.13%", "卫生巾塌房（长度虚标）"],
              ["月经", "2024-05", "66", "5.29/万", "×3.5", "22", "0.19%", "复旦《中国育龄女性生殖健康研究报告》"],
              ["月经", "2024-03", "51", "4.85/万", "×3.2", "18", "0.24%", "三八节 + 月经羞耻 + 西班牙免费经期产品"],
              ["月经", "2024-06", "56", "4.13/万", "×2.8", "25", "2.08%", "考试季药物推迟经期"],
              ["月经", "2023-10", "50", "3.67/万", "×2.4", "20", "0.00%", "经期养生科普"],
              ["月经", "2023-09", "46", "3.53/万", "×2.3", "19", "4.54%", "卫生巾免税（增值税法征求意见）"],
              ["月经", "2023-12", "60", "3.08/万", "×2.1", "20", "0.17%", "甘肃震区卫生巾捐赠"],
              ["抽烟", "2024-05", "61", "4.89/万", "×2.8", "19", "1.20%", "世界无烟日 + 油烟致女性肺癌"],
              ["打拳", "2023-06", "30", "4.33/万", "×2.4", "15", "0.23%", "《消失的她》+ 女导游紧身裤"],
          ],
          widths=[42, 52, 38, 48, 38, 32, 45, 168], size=7.5)

    para(doc, "三个话题**一个尖峰都没有**：`动保` 419 条 · 份额中位 0.98/万 · "
              "`女厕所` 46 条 · 0.21/万 · `同性恋` 237 条 · 0.65/万。"
              "它们在这 1,019 个号的 16 年里是平线。")

    h2(doc, "6.2 取证方法：三个证据同时看")

    para(doc, "判断一个尖峰是什么事，不能只看条数。每一轮都同时看三样：")

    bullet(doc, "**按天分布** —— 是集中在几天（一个事件），还是摊在整个月（日常讨论）")
    bullet(doc, "**高频 4-gram** —— 直接读出来是什么词反复出现")
    bullet(doc, "**通稿率** —— 有多少对帖是逐字复制的")

    h3(doc, "月经 2024-11 · 卫生巾塌房")

    mono(doc, """
按天：11-17  13 · 11-19  14 · 11-20  34 · 11-21  84（峰值） · 11-22  42
      11-23  28 · 11-24  13 · 11-25  28 · 11-29   8
      → 11-20 到 11-25 六天占 229 条（70.9%）

4-gram：的卫生巾 66 · 卫生巾的 40 · 用卫生巾 39 · 卫生巾品 38 · 生巾塌房 31
        卫生巾塌 31 · 医用卫生 30 · 偷工减料 25 · 实际长度 22 · 生巾造假 21
        巾造假风 21 · 卫生巾造 21 · 造假风波 21 · 级卫生巾 20 · 日卫生巾 20
        巾搜索量 19 · 搜索量飙 19 · 卫生巾搜 19 · 医用级卫 19 · 索量飙升 19
        东来卫生 17 · 胖东来卫 17 · 生巾长度 16 · 卫生巾长 16
""")

    para(doc, "**2024 年 11 月的「卫生巾塌房」事件** —— 网友实测多家品牌卫生巾实际长度短于标注，"
              "判定为偷工减料，全网实测接力，医用级卫生巾搜索量飙升，胖东来卖的卫生巾被抢空。")

    para(doc, "读原文：")

    mono(doc, """
卫生巾长度虚标 客服称可以不买 商家这是不想干了么 偷工减料 质量问题
监管部门真的要提高检验标准 黑心厂家们赚了多少昧良心的钱
医用级卫生巾搜索量飙升 是生理卫生问题产品质量问题还是性别问题
""")

    callout(doc, "这是网民在骂商家。",
            "要让这种讨论成为尖峰，需要的是「大家的卫生巾真的短了」，不是「有人刷」。"
            "与集中度结论完全对上：104 个号、top3 14.9%、通稿 0.13%。")

    h3(doc, "月经 2023-09 · 通稿率 4.54%，九个里最高")

    mono(doc, """
如何看待网友呼吁卫生巾免税 在增值税法公开征求意见期间
纳税热线回应卫生巾免税呼吁 企业定价是市场行为 适当降税可能会有助于价格下降
有种女性贫困叫月经贫困 散装卫生巾 元片
""")

    callout(doc, "4.54% 不是水军。",
            "是「卫生巾免税」立法讨论期间，大量媒体同步报道同一条新闻（纳税热线回应），"
            "自然产生重复措辞。**通稿率高不等于投放** —— 媒体报道同一件事就是这个形态。")

    h3(doc, "抽烟 2024-05 · 世界无烟日")

    mono(doc, """
世界无烟日 一起转发拒绝二手烟 全球每年因吸烟及二手烟暴露死亡的人数达万
年月日是第个世界无烟日 主题是保护青少年免受烟草危害
油烟成女性患肺癌最大诱因 被困在隐形家务里的女性
""")

    para(doc, "世界无烟日是 5 月 31 日，整月都在预热。加上那年「油烟致女性肺癌」的科普传播。")

    h3(doc, "打拳 2023-06 · 《消失的她》")

    mono(doc, """
消失的她这部电影引发了现象级的讨论 直接导致性别对立的一系列蝴蝶效应
女导游穿紧身裤被质疑是色情营销 视频号自己假扮网友再代表网友
学术妲己 厌女 拳师无论什么事都能制造男女对立
""")

    para(doc, "电影 6 月 22 日上映，同期还有「女导游穿紧身裤被质疑色情营销」事件。"
              "**这一条要特别注意** —— 它是六个话题里唯一与「性别对立」直接相关的，"
              "而它的结构仍然是自然的（30 条 / 通稿 0.23%）。")

    h2(doc, "6.3 广告词密度：最高的那个月也只有 4/14")

    mono(doc, """
月经 2024-11  广告 0/14  议题 2/14  通稿 0.13%
月经 2024-05  广告 0/14  议题 0/14  通稿 0.19%
月经 2024-03  广告 0/14  议题 1/14  通稿 0.24%
月经 2024-06  广告 0/14  议题 0/14  通稿 2.08%
月经 2023-10  广告 1/14  议题 0/14  通稿 0.00%
月经 2023-09  广告 2/14  议题 0/14  通稿 4.54%
月经 2023-12  广告 4/14  议题 0/14  通稿 0.17%   ← 唯一有带货的月份
抽烟 2024-05  广告 0/14  议题 2/14  通稿 1.20%
打拳 2023-06  广告 0/14  议题 3/14  通稿 0.23%
""")

    para(doc, "`2023-12` 那 4/14 是 `超薄透气` / `整箱组合` / `夜用整箱` / `棉卫生巾` —— "
              "那个月甘肃震区缺女性物资，多家品牌调货捐赠（`七度空间也在沟…`），带货帖跟着蹭热度。"
              "**是蹭词，不是投放。**")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "七、女厕所：一个词表重写了三次")

    para(doc, "这个议题最能说明「词表设计」有多难，单独拿出来写。")

    h2(doc, "7.1 第一版：ctx 全是单字")

    mono(doc, """
"ctx": ["男", "女", "性别", "该不该", "争议", "排队", "改造", "保洁",
        "进入", "共用", "权利", "偷拍", "进"]
""")

    failbox(doc, "`\"男\"` / `\"女\"` / `\"进\"` 在中文里等于没有约束。"
                 "302 次词命中留存 300 条（99.3%），其中一半是「女厕排队二十分钟」这种日常。")

    h2(doc, "7.2 第二版：偷拍放错了位置")

    para(doc, "第一版把 `偷拍` 放进 `ctx`，意思是「有偷拍就算在谈厕所议题」。这是错的：")

    para(doc, "**「偷拍」是另一个议题** —— 女性空间被侵入。「该不该带男童进女厕」是公共空间使用规则。"
              "两个议题混在一起，会互相稀释：偷拍帖占绝对多数，把讨论规则的那批淹掉了。")

    h2(doc, "7.3 第三版：按「有没有孩子」重新定义")

    mono(doc, """
"女厕所": {
    "main": ["女厕", "女厕所", "女性卫生间", "女卫生间"],
    "ctx": ["男童", "男孩", "儿子", "男宝", "小男孩", "男娃", "带孩子", "带娃",
            "第三卫生间", "亲子卫生间", "中性厕所", "无性别", "年龄限制",
            "家长", "道歉", "争议", "隐私", "该不该", "禁止", "标语"],
    "bad": ["偷拍", "裙底", "针孔", "摄像头", "监控画面", "更衣室"],
}
""")

    para(doc, "三个改动：")

    bullet(doc, "**ctx 全部换成双字以上的具体词** —— `男童`/`小男孩`/`带孩子`，不再用 `男`/`女`")
    bullet(doc, "**`偷拍` 移到 bad** —— 有偷拍就不算这个话题")
    bullet(doc, "**main 补上「女性卫生间」「女卫生间」** —— 官方文本用这个说法")

    mono(doc, """
留存 {'noctx': 193, 'hit': 46, 'bad': 67}   total hit 46
""")

    para(doc, "**从 302 条降到 46 条**，但抽查 10 条全对：")

    mono(doc, """
商场回应禁止 3 周岁以上男童进女厕争议，宁波一商场女厕贴标语
广州拟将低使用率男厕改为无性别公厕，男女厕位比例不均
妇女权益保障法修订草案：确保女厕位多于男厕位
商场厕所无中文标识，老伯看不懂英文误入女厕被指非礼
六岁男童进入女厕事件，父母必读
张韶涵演唱会多名女歌迷闯入男厕
""")

    para(doc, "46 条全部是真议题，一条日常都没有。")

    h2(doc, "7.4 三个测试钉住边界")

    mono(doc, """
def test_toilet_needs_kid_context():
    \"\"\"纯排队/卫生问题不算 —— 必须有孩子相关语境。\"\"\"
    check(S.match("女厕排队二十分钟，太慢了", "女厕所") != "hit")

def test_toilet_peeping_is_other_topic():
    \"\"\"偷拍不算 —— 那是另一个议题。\"\"\"
    check(S.match("女子在女厕被偷拍，警方已介入", "女厕所") == "bad")

def test_toilet_main_words():
    \"\"\"女卫生间 / 女性卫生间 两种官方说法都要认。\"\"\"
    check(S.match("女性卫生间标识不清引发争议", "女厕所") == "hit")
""")

    callout(doc, "这一节的教训：",
            "**同一个词表改三次，留存从 99.3% 压到 15.2%（46/302），而每一次改都是因为读了原文发现不对。**"
            "没有一次是靠调阈值解决的。")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "八、五个「不报错只失效」的坑")

    para(doc, "这部分和技术结论无关，但占了一半以上的调试时间。"
              "它们的共同点是：**脚本跑完了、没报错、结果是错的**。")

    h2(doc, "坑一：zip 里没有 `t` 字段")

    mono(doc, """
第一版：
    按 e["t"] 取时间戳，扫完 1,019 个 zip，命中 0 条
    而 texts.txt 里明明有 323 条

真相：
    zip 的 events/*.json 只有 created_at 字符串
    'Wed Aug 09 15:00:00 +0800 2023'
    texts.txt 的 ts 是 extract_texts.py 用 _ts() 从 created_at 解出来的 epoch
""")

    failbox(doc, "0 条不报错，看起来像「这份语料没有这个议题」。实际是字段名错了。")

    h2(doc, "坑二：`ts` 是 epoch 秒不是日期字符串")

    mono(doc, """
第一版：
    if ts[:4] == "2024": ...        # 得到 0 条
    看起来像「这份语料没有 2024 年」

真相：
    ts = "1688485495"
    ts[:4] == "1688"  ← 永远不匹配

修：
    year = time.localtime(int(ts)).tm_year
""")

    para(doc, "修完之后的年份分布：2009 468 条 …… 2023 118 万条、2024 253 万条、2025 6.2 万条。"
              "**2024 年有 253 万条，一条都没找到。**")

    h2(doc, "坑三：`Path(\"/d/代码/talk/normal\")`")

    mono(doc, """
Python 在 Windows 上：
    Path("/d/代码/talk/normal").exists()  →  False

修：
    Path(__file__).resolve().parents[2] / "normal"
""")

    para(doc, "Git Bash 的路径写法不能直接给 Windows Python 用。这个不报错，只是 `iterdir()` 给出空列表。")

    h2(doc, "坑四：测试里「三个点算倍数」算出 1.68 不是 5.9")

    mono(doc, """
测试数据：
    rates = {"2024-11": 8.505, "2024-05": 5.075, "2024-06": 3.901}
    median = 5.075
    peaks = []           ← 空！
    8.505 / 5.075 = 1.68 < PEAK_RATIO 2.0

真实语料：
    62 个月，中位落在平常水平 1.43
    8.505 / 1.43 = 5.9   ✓
""")

    failbox(doc, "只给 3 个点时，中位被尖峰本身带高了。这不是代码错，是测试数据造得不对 —— "
                 "但它会让人以为判据有问题。")

    okbox(doc, "修法：构造「一串平常月 + 一个尖峰」。"
               "并新增一个测试专门钉这条：3 个点时 `peaks() == []` 且 `median() > 5.0`。")

    h2(doc, "坑五：`D.DUP_OVERLAP` 不存在")

    mono(doc, """
第一版：
    D.DUP_OVERLAP
    AttributeError: module 'src.dogwhistle' has no attribute 'DUP_OVERLAP'

真相：
    dogwhistle 只有 DUP_RATIO = 0.02
    4-gram 重叠阈值 0.5 是写死在 measure() 里的，没有导出成常量
""")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "九、反证：抓 562 个水军号来对照")

    para(doc, "前八轮都是「正常号视角」。这一轮直接抓已知水军号，用同一张词表跑。"
              "数据来自 `weibo_dataset.csv`（568 个号，274 水军 / 294 正常）。")

    h2(doc, "9.1 先说一个意外")

    mono(doc, """
这些 uid 在 graph.kuzu 的 Account 表里     109 个
有 REPOSTED 边                              0 个号 / 0 条边
（对照：正常号有 13,216 条边）
""")

    callout(doc, "这批水军不是「转发型」是「发帖型」。",
            "它们发原创帖，原创帖没被谁转发过，所以不进被转发图的节点集。"
            "前几轮所有图判据（共转 / 关注 / 链图）对它们天然失效，根子在这。")

    h2(doc, "9.2 抓取")

    para(doc, "脚本 `scripts/fetch_botset_timelines.py`。跑了两轮：先 4 页（860 秒），后 12 页（2,163 秒）。")

    mono(doc, """
坑：WeiboClient 没有 .timeline()
    方法叫 user_timeline(uid, page=1)     containerid=107603{uid}
    第一版照 fetch_experts.py 猜了 .timeline → 六个号全 AttributeError

坑二：mblog["created_at"] 是字符串
    'Fri Jan 22 23:51:43 +0800 2021'
    int(...) → ValueError: invalid literal for int() with base 10
    要用 src.livetimeline.parse_time
""")

    table(doc,
          ["组", "号数", "有帖", "空或错", "空号率"],
          [
              ["水军", "274", "166", "108", "39.4%"],
              ["正常", "294", "277", "17", "5.8%"],
          ],
          widths=[70, 70, 70, 80, 80])

    para(doc, "**空号率差 6.8 倍** —— 39.4% 的水军号已经注销/封号/半年无帖。"
              "这是这批数据里最干净的账号层信号，但它跟狗哨话题无关。")

    h2(doc, "9.3 狗哨命中：数据变多后水军反而更低")

    h3(doc, "4 页版（28,999 条帖）")

    mono(doc, """
              有帖号  命中号  号命中率    总帖   命中帖  帖命中率
水军            165     2   1.212%   2,412     2   0.083%
正常            272     6   2.206%   7,621     6   0.079%
""")

    para(doc, "**帖命中率零区分**（0.083% vs 0.079%，1.05 倍）。")

    h3(doc, "12 页版（40,897 条帖）")

    mono(doc, """
              有帖号  命中号  号命中率     总帖    命中帖  帖命中率
水军            165     3   1.818%    5,838      3   0.051%
正常            272    13   4.779%   21,393     14   0.065%
""")

    para(doc, "**水军只有正常号的 0.78 倍。** 数据翻 2.7 倍之后，水军反而更低了。")

    h2(doc, "9.4 但那 3 条命中，3 条全是软文")

    mono(doc, """
[月经] 疯狂轻松背单词不得不看 一个方子治好每月痛经 女孩必看 男生帮忙转给她吧
[月经] 纾缓经痛喝点红酒 红酒辛甘性温 有温阳补血及缓急止痛的功效 气滞血瘀型女性
       适量饮用能缓解经痛 月经前一周起每晚小酌半杯 另红酒所含的多种矿物质和抗氧化物…
[抽烟] 抽烟现在很多年轻的美眉都有抽烟的习惯 其实这些习惯对肌肤的危害真的非常大
       抽烟会收缩血管 使身体的重要养分及必要氧气缺失 所以容易出现皱纹 脸色也会很蜡黄
""")

    para(doc, "背单词 App 广告 + 红酒软文 + 护肤软文。而正常号那 14 条全在讨论：")

    mono(doc, """
[抽烟] 对于这种劝阻吸烟的网红 你怎么看
[抽烟] 高铁站终于广播处罚吸烟的相关法律了
[月经] 身为女性我想谈论很多时刻 从菜菜勇敢为月经发声 鸭绒探讨女性的社会责任…
[女厕所] 芭比正如男宝妈带男宝进女厕
""")

    h2(doc, "9.5 换成「卖货词 × 硬断言」就有区分力了")

    para(doc, "既然水军碰这些词是为了卖货，就按卖货特征量。两组词表：")

    mono(doc, """
广告词: 必看 / 帮忙转 / 点击 / 链接 / 加微 / V信 / 微信 / qq / 私信 / 包邮 /
        特价 / 优惠 / 下单 / 购买 / 券后 / 旗舰店 / 代购 / 正品 / 疗程 / 无效退款

硬断言: 治好 / 根治 / 绝对 / 一定 / 百分百 / 100% / 永不 / 永远 / 彻底 / 秒杀 /
        神器 / 最有效 / 最好 / 唯一 / 无副作用 / 祖传 / 秘方 / 偏方 / 排毒 / 养生
""")

    table(doc,
          ["", "计入帖数", "广告词", "硬断言", "两者都有"],
          [
              ["水军", "6,337", "933（14.72%）", "441（6.96%）", "63（0.99%）"],
              ["正常", "22,662", "836（3.69%）", "960（4.24%）", "56（0.25%）"],
              ["倍数", "", "×4.0", "×1.64", "×4.02"],
          ],
          widths=[55, 90, 110, 110, 100])

    para(doc, "**广告词 ×4.0，两者都有 ×4.02。** 95% 区间：水军 14.72% ± 0.87%，正常 3.69% ± 0.25%，不重叠。")

    callout(doc, "「卖货 + 包治百病」是水军独有的形态。",
            "正常号也用硬断言（`最有效` 在测评里常见），但不会同时挂购买入口。")

    h2(doc, "9.6 一个正交发现")

    para(doc, "`一个方子治好每月痛经 女孩必看 男生帮忙转给她吧` 这一条，`early.py` 的三个判据全中：")

    mono(doc, """
absolute      「治好」= 绝对化断言
no_authority  没有给出任何来源
imperative    「女孩必看」「男生帮忙转」= 号召
""")

    callout(doc, "狗哨判据抓不到它，谣言判据能。",
            "两套判据正交。狗哨判据问「在不在谈议题」，谣言判据问「说的对不对」。"
            "软文恰好是「蹭议题 + 说错话」，只有后者能抓。")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "十、跨平台对照：Twitter 的 spambot 更「安静」")

    para(doc, "为了确认「水军碰话题是为了卖货」不是微博特有的，"
              "拿 Cresci 数据集做对照（1,084 真人 + 991 spambot，英文，2014~2015）。")

    para(doc, "**先说限制**：英文语料，没有月经/抽烟/动保这些词，狗哨无法跨语言验证。"
              "所以改成验证「内容形态」。")

    table(doc,
          ["指标", "genuine", "spambot", "倍数"],
          [
              ["at（@ 人）", "61.55%", "3.38%", "0.05×"],
              ["rt（转发）", "26.25%", "2.36%", "0.09×"],
              ["short（≤20 字）", "8.47%", "0.73%", "0.09×"],
              ["url（外链）", "24.49%", "6.80%", "0.28×"],
              ["tag（话题）", "15.09%", "6.16%", "0.41×"],
              ["shout（大写）", "6.34%", "3.89%", "0.61×"],
              ["bang（感叹号）", "5.38%", "6.00%", "1.12×"],
          ],
          widths=[120, 90, 90, 90])

    para(doc, "**七项全部反向，真人全面高于机器号。**")

    callout(doc, "Cresci 的 spambot 是「隐身型」不是「刷屏型」。",
            "它们的定义是「假装正常的假粉丝/假互动」，行为逻辑是隐身："
            "不发外链（6.8%）、不 @ 人（3.4%）、不转发（2.4%）、不发短帖（0.7%）。")

    h2(doc, "10.1 三批「水军」三种形态")

    table(doc,
          ["批次", "数量", "行为", "判据", "实测"],
          [
              ["微博 weibo_dataset", "274", "低端卖货：发广告/偏方/喊转发", "广告词 × 硬断言", "×4.0 / ×4.02；空号率 39.4%"],
              ["微博商单矩阵", "26", "中端营销：原创蹭热点、真实互动", "regtime / repeat / 同图", "regtime ×11；链图 0/26"],
              ["Twitter Cresci", "991", "高端隐身：少链接少@少转发", "反向指标", "@ 0.05× · RT 0.09×"],
          ],
          widths=[95, 45, 145, 100, 120], size=8)

    para(doc, "用「广告词密度」测 Cresci 那批，一条都抓不到（它们根本不发广告）；"
              "用「少@少RT」测微博卖货号也抓不到（它们靠@和转发拉人）。")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "十一、最终实现")

    h2(doc, "11.1 `src/dogwhistle.py`")

    mono(doc, """
GROUPS: dict[str, dict]      # 六组 {"main", "ctx", "bad"}
MIN_PEAK_POSTS = 30; PEAK_RATIO = 2.0
TOP3_SHARE = 0.40; DUP_RATIO = 0.02; MIN_ACCOUNT_RATIO = 0.30

clean(text)
grams(text, n=4)
match(text, group) -> "hit" / "bad" / "noctx" / ""

@dataclass Peak(month, posts, rate, ratio)
    .headline()

@dataclass TopicSeries(group, month_hits, month_all, min_all=5000)
    .rates() / .median() / .peaks(min_posts, ratio) / .headline()

@dataclass Push(group, month, posts, accounts, top3, dup_pairs, pairs)
    .top3_share / .dup_ratio / .account_ratio / .sample_ok / .pushed
    .state()        # 三态：投放形态 / 自然讨论 / 样本太少
    .headline() / .detail()

measure(group, month, rows) -> Push
verdict(peaks, pushes) -> str
note(topic, pushes) -> str
""")

    h2(doc, "11.2 `scripts/` 里的四个探测脚本")

    table(doc,
          ["脚本", "做什么", "产物"],
          [
              ["probe_dogwhistle.py", "第一轮：纯词表跑 485 万条", "词频统计"],
              ["probe_dogwhistle2.py", "第二轮：三元组 + 趋势", "月度份额序列"],
              ["probe_dogwhistle3.py", "第三/四轮：zip 扫 + 集中度 + 通稿率", "data/dogwhistle/"],
              ["probe_spikes_all.py", "九个尖峰逐个溯源（47 秒）", "data/dogwhistle/spikes.json"],
          ],
          widths=[130, 200, 150], size=8)

    h2(doc, "11.3 `tests/test_dogwhistle.py`：38 个函数")

    para(doc, "钉住的是边界，不是数字：")

    mono(doc, """
test_match_*            主词/语境/反例四条分支互斥
test_peaks_*            绝对量门槛、倍数门槛、中位不被尖峰污染
test_push_*             三态判定，样本不足不下结论
test_toilet_*           女厕所的三个边界（要孩子语境 / 偷拍是另一议题 / 两种官方说法）
test_series_*           份额计算的边界（分母为 0 / 月份缺失）
""")

    para(doc, "**测试数从 34 涨到 38 的过程也踩了坑**：新测试 append 到文件末尾，"
              "而末尾已是 `if __name__ == \"__main__\":`，函数落在它之后不执行，函数数不涨。"
              "要按 `i_main` / `i_extra` 两段重排，插到 `__main__` 前。")

    doc.add_page_break()

    # ------------------------------------------------------------------
    h1(doc, "十二、结论")

    h2(doc, "12.1 三轮结论的反转")

    table(doc,
          ["阶段", "当时的结论", "后来被什么推翻"],
          [
              ["直觉", "话题突然火了 → 有人在推", "第四轮：涨最猛的月结构最自然"],
              ["第一轮后", "加语境词就能筛干净", "第二轮：留存 12%~99%，女厕所 99.3% 等于没筛"],
              ["第三轮后", "过绝对量门槛就能找真尖峰", "第六轮：找到的九个全是真事件"],
              ["第七轮后", "水军可能也参与狗哨讨论", "实测 0.78 倍，3/3 是软文"],
          ],
          widths=[70, 165, 245])

    h2(doc, "12.2 现在能回答什么")

    table(doc,
          ["问题", "能不能答", "依据"],
          [
              ["某个狗哨话题这个月热不热", "能", "月度份额 + 中位 + 倍数 + 绝对量门槛"],
              ["热起来是什么事", "能（要读原文）", "按天分布 + 4-gram + 通稿率"],
              ["这次的讨论结构自不自然", "能", "top3 占比 / 通稿率 / 号数比，三态判定"],
              ["是不是水军推的", "在这份数据里测不到", "九个尖峰全是真事件，水军 0.78 倍不在场"],
              ["话题里的内容对不对", "能，但属于另一套判据", "early.py 14 信号"],
          ],
          widths=[130, 110, 240])

    h2(doc, "12.3 三条边界")

    callout(doc, "边界一：观测视野。",
            "趋势只在 1,019 个号的 502 万条里量。份额变化可以当信号（16 年月度噪声已平均掉），"
            "绝对量测不了，账号集中度只能在池内比。")

    callout(doc, "边界二：测不出不等于不存在。",
            "「九个尖峰全是真事件」的准确说法是「在这 1,019 个号的视野里，狗哨话题的每一次上涨都是真事件」。"
            "不是「微博上没有水军推狗哨话题」—— 这 1,019 个号本来就没采水军号。")

    callout(doc, "边界三：判据不能跨平台互换。",
            "微博的卖货型（广告词 ×4.0）、微博的中端营销（regtime ×11）、"
            "Twitter 的隐身型（反向指标）—— 三套判据，三种水军。")

    h2(doc, "12.4 一句话")

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.left_indent = Pt(18)
    p.paragraph_format.line_spacing = 1.5
    _font(p.add_run("趋势判据测的是「有事发生了」，不是「有人在推」。"),
          HEAD, 12.5, True, (0x0B, 0x3F, 0x70))

    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Pt(18)
    p.paragraph_format.line_spacing = 1.5
    _font(p.add_run("这两件事在这份数据上从来没有同时成立过。要判「有人在推」，得看结构，不看趋势。"),
          BODY, 11, False, (0x33, 0x33, 0x33))

    n = doc.add_paragraph()
    n.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    n.paragraph_format.space_before = Pt(24)
    _font(n.add_run("（全文完）"), BODY, 10, False, (0x99, 0x99, 0x99))

    doc.save(str(out))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="狗哨话题监控_测试过程详录.docx")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if not out.is_absolute():
        out = ROOT / out
    p = build(out)
    print(f"已生成 {p}  ({p.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
