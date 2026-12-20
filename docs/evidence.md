# 证据卡包（`src/evidence/`）

> 目标：**给别人看的证据**——少而准、可复核、结论用同一套词。
> 一个判断能不能对外，取决于三件事：说清楚了没、别人能不能自己核对、结论用词是不是我们统一的。

## 1. 结构

```
src/evidence/
  card.py        卡片外壳：五段骨架 + 快照哈希 + index.md 登记
  verdicts.py    全项目唯一的结论词表（11 个词，每个带「适用条件」和「最容易被反驳的点」）
  subject.py     议题级判定卡（src.det_spam 的结论 → 可复核证据）
  sources/
    buzz.py      明星/词条营销（粉丝团控评 / 商业投放）
    chart.py     榜单进场（空降 / 长尾 / 陡升）
    pool.py      内容池分发（同一份稿子被多个号发）
    reuse.py     旧素材复用（旧文/旧图换主体重发）
    comments.py  评论区控评
    alias.py     一人多号
```

CLI 只剩三个薄壳，参数不变：

```bash
python -m scripts.evidence --latest 3            # 议题判定卡
python -m scripts.evidence_buzz --word 成毅 --pages 2
python -m scripts.evidence_extra --chart --hours 90
python -m scripts.evidence_extra --pool --days 7
python -m scripts.evidence_other --reuse --days 8
python -m scripts.evidence_other --comments --posts 5
python -m scripts.evidence_other --aliases --days 8
```

## 2. 五段骨架（缺一段不算证据）

| 段 | 回答什么 | 谁写 |
|---|---|---|
| 头部 | 对象、抓取时刻、**词表口径的结论**、结论的软肋 | `Card.header()` |
| 0. 结论 | 一句话 + 规模（几个号、几分钟、几组） | 各 source 的 render |
| 1. 依据 | 每条判据的值、阈值、命中与否（**未命中的也写**） | 各 source 的 render |
| 2. 原始材料 | mid + `m.weibo.cn/detail/<mid>`，读者能点开 | 各 source 的 render |
| 3. 复核步骤 + 局限 | 怎么看懂、这个词会被从哪儿攻 | `Card.footer()` 兜底写 |

## 3. 快照哈希

卡片底部有一行 `快照哈希 6f2c…`：被引用帖子的 `mid|uid|赞|转|评|粉丝` 排序后 sha1。

- 复核时**先比哈希**：一样 → 数据没动，再比内容；不一样 → 数据变了（赞涨了、粉丝回填了），不等于结论被推翻。
- 为什么需要：`posts` 会被后续采集刷新，`followers` 会被回填改写。卡片一旦对外，「你说的和我现在看到的不一样」是必然会被问的。

## 4. 词表（`verdicts.V`）

每个词是三元组 `(标题, 什么情况下能用, 最容易被反驳的点)`。第三项是硬要求——写结论的人得先知道对方会从哪儿攻。

| 键 | 标题 |
|---|---|
| `matrix` | 自动化搬运矩阵 |
| `batch` | 疑似批次投放 |
| `ambient` | 自动化账号搬运（背景） |
| `repost` | 跟热点（非水军） |
| `brigade` | 粉丝团控评／打投 |
| `boost` | 商业投放迹象 |
| `chart_ad` | 榜单广告位形态 |
| `chart_real` | 榜单真事件 |
| `copy` | 同模板齐发 |
| `reuse` | 旧素材复用 |
| `comment_ctl` | 评论区控评 |
| `alias` | 一人多号 |
| `none` | 未发现协同（**负样本也要出卡**） |

`verdicts.normalize(text)` 把旧脚本里的自由文本映射到词表键，`label()` 给标准标题，`caveat()` 给反击点。新增结论请在 `V` 里加键，不要在 `ALIAS` 里堆别名。

## 5. 索引

`article/evidence/<YYYYMMDD>/index.md` 每落一张卡追加一行（时刻 / 对象 / 结论 / 规模 / 链接）。
未命中的卡**也要**在这里——它们是负样本，证明我们不是只挑中的报。

## 6. 已知边界

- 「没看到」不等于「不存在」：一次抓取只是快照（实测 19:25 命中 6 个号，19:27 再抓归零，那批号已被新帖挤出搜索页）。
- 评论只抓前 2 页、图片只比 URL 不比内容、帖子只覆盖 12 个议题——这三条决定了两个方向（旧素材复用、评论控评）现在多半是 0 命中，那是**采样面**的问题，不是判据太严。

## 卡片的唯一出口（`src/evidence/pipeline.py`，2026-11-29）

所有证据卡从 data 到正文到落盘只走一条路：

```python
from src.evidence import pipeline as PL
card = PL.build("buzz", word, data, verdict, scale)   # 默认开关全在 PL.DEFAULTS
path = PL.write(card, db=db)
```

**为什么**：buzz 曾有两条构造路径（手跑 `evidence_buzz` / 定时 `evidence_words`），
默认值各写一份，「要不要算 §0.6 两拨人并排」「要不要抓转发链」两边不一致
→ 同一天同一个词条出两张内容不同的卡，用户三次退回「这张卡还是不行」。

**规矩**：入口脚本只准写「这次要不要」（`contrast=False`），不准再自己算对照段、
不准再自己定「转发链默认抓几个」。新卡型要在 `PL.KINDS` 与 `PL.DEFAULTS` 各登记一行，
`tests/test_pipeline.py` 会钉住「登记了但没有默认值」。

## 事件时间与出卡游标（2026-12-01）

| 模块 | 作用 |
|---|---|
| `src/times.py` | `pub_ts()` / `seen_ts()` / `span_line()` —— 全仓唯一的时间解析入口 |
| `src/cardcursors.py` | 出卡水位线（`monitor.card_cursors`）：`decide()` 判「有没有新东西」、`set_()` 推水位 |
| `src/pubrate.py` | 每个词的更新率（帖/天），`hot_stream` 用它把额度从死词挪给活词 |

判据：**新鲜度不是准入条件**（见 R27）。第一次见到 → 出卡；之后只有「发布时间晚于
水位线」的新帖 ≥3 条才出下一张；连续 7 天无新增 → 出一张「无新增」台账，避免看起来像停了。
