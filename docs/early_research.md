# 早期风险预测研究线

## 定位

这条线研究“能否在结论形成之前，根据当时可见的信号预测某条具体断言后来会被判为不实/误导”，
是独立研究基础设施。它**不是**生产谣言判定器，不接 `early_watch` 的候选、不写 claim 卡、
不修改 `early_verifications` 的人工结论。

生产链路解决“发现待核线索、核验具体断言”；本研究线解决“预测是否有效”的统计问题。
两者分开，避免把便利样本上的命中当成能力证明。

## 本阶段边界

- 只做标签本体、数据就绪度、无偏盲审抽样/人工标注、prediction-time 快照；门槛通过后增加离线首轮简单基线（按时间外切分），不接生产；
- 门槛未过时不跑基线、不产出“谣言概率”；离线基线也不改生产告警/发布；
- 研究写入只在 `monitor.early_audit_samples`、`monitor.early_labels`（仅人工/盲审标注）、
  `monitor.early_research_snapshots` 与 `monitor.early_label_links`（事实库标签的严格
  claim→mid 链接）；
- 门槛是研究规划值，未在数据上校准，不是生产阈值。

## 标签本体

`src/early_research.py::ONTOLOGY` 固定以下映射，未知结论不能静默变成负例：

| outcome | 二分类 | 含义 |
|---|---|---|
| `refuted` | positive | 有明确材料表明断言不成立 |
| `misleading` | positive | 含真实片段，但关键结论或上下文误导 |
| `confirmed` | negative | 断言基本成立；不等于每个措辞都准确 |
| `unverified` | unknown | 证据不足，不能当正例或负例 |
| `uncheckable` | unknown | 抽不出可检验的具体断言 |
| `unknown` | unknown | 来源结论无法映射；单独计数 |

每条标签应保留 `label_at`（可知时刻）、`claim_id`、`source_type` 与 `source_url`；
盲审结论另带标注人和复核记录。没有 `label_at` 的标签不能进入时间外回放。

## 数据就绪门槛

配置见 `config/early_research.yaml`。这是进入简单基线实验前的检查，不是报警阈值：

| 门槛 | 默认要求 | 目的 |
|---|---:|---|
| 正类标签（不实/误导） | >= 100 | 避免只靠极少数案例下结论 |
| 真阴性标签（属实） | >= 100 | 防止模型只学“辟谣来源=不实” |
| 不同主体词 | >= 100 | 避免模型记住少数词 |
| 可知时间跨度 | >= 30 天 | 支持时间外切分 |
| `label_at` 覆盖率 | = 1.0 | 防止用“以后才知道的结论”做当时特征 |
| `claim_id` 覆盖率 | >= 0.8 | 能把标签接到预测时点快照 |
| 来源链接覆盖率 | >= 0.8 | 结论可追溯 |
| 无偏盲审已标注数 | >= 200 | 估计全网基线，校正便利样本偏差 |

事实库/复盘案例/核验单都是便利样本；未通过盲审抽样不能估计真实命中率。

## 无偏盲审抽样

`src/early_research.py::audit_sample` 从 `monitor.posts` 的一个抓取窗口内取合格帖，
按 `SHA1(seed:mid)` 排序取前 `n` 条（默认 200），记录：

- 抽样框 `frame_n`、实际 `sample_n`、`selection_prob`、扫描数 `scanned`；
- `scan_truncated`（达到扫描上限）与各类丢弃计数（短正文、重复 mid、窗外等）；
- 每条样本 `pending` 状态和 `selection_prob`，供后续按抽样概率校正。

抽样单位是“帖”，人工标注时再判断它是否含具体可核查断言；一篇帖不等于一条 claim，
进入基线前需要按断言归并并保留抽样权重。固定 seed 的结果可复现。

## 盲审标注流程

1. `audit-export` 把 `monitor.early_audit_samples` 中待标注样本导出为 JSONL 模板
   （`sample_id/mid/text/kw/topic/src/pub_ts/fetched_at/...`）；默认只导 `pending`，
   `--include-labeled` 可连已标注一起导出。
2. 人工填写 `outcome`、`source_url`、`note`、`annotator`（可再补 `term/claim/claim_id`），
   保存为 JSON 数组或 JSONL。也可以直接运行
   `bash 数据标注/早期研究标注.sh` 交互标注：1 不实 / 2 误导或部分不实 / 3 属实 /
   4 未核实 / 5 不可核查；`s` 保存退出、`u` 撤销上一条、`k` 规范、`n` 跳过。
   脚本默认续标，逐条保存到 `data/early_audit_labels.jsonl`，可加 `--annotator` 提前指定
   标注人；1/2/3 必须输入可复核的证据 URL，4/5 的 URL 可空。
   `label_at` 填“当时可知”的时间，不填则取导入时刻（保守的现在）。
3. `audit-label --input FILE` 默认只预览校验结果；加 `--write` 才在同一事务边界内写入
   `monitor.early_labels` 并更新样本状态为 `labeled`。任一记录校验失败时**整批不写**，
   不出现半批入库。交互脚本保存的本地文件可直接作为 `--input` 使用；未导入前不会影响
   readiness 或回放。

校验规则：`outcome` 必须能映射到本体（未知词拒绝）；人工/盲审必须写 `annotator`；
`refuted/misleading/confirmed` 必须有 `source_url`；`label_at` 必须大于 0 且不晚于导入时刻；
`claim` 必填（缺省取样本正文），`claim_id` 缺省为 `post:<mid>`。标签保留 `mid`、`sample_id`、
`selection_prob/frame_n/sample_n`（供后续按抽样概率校正）。`early_labels` 配置的
`sources.stored: true` 让已入库的人工/盲审标签进入就绪度和回放；与配置来源同 id 时以配置来源为准。
盲审标签是独立来源，不改 `early_verifications` 或生产卡。

## Prediction-time 快照

`src/early_research.py::snapshot_claim` 只用 `as_of` 时点已经可见的记录：

- 原帖必须已发布且 `fetched_at <= as_of`；
- `diffusion_edges` 的 `at`、`first_seen` 均 `<= as_of`；
- 评论的 `at`、`fetched_at` 均 `<= as_of`；
- 用户画像只在 `users.fetched_at <= as_of` 时可用；
- `post_stats` 只取 `at <= as_of` 的最新点。

Mongo 读取的 naive BSON datetime 按 UTC 解释（`_bson_ts`），不能用 `src.times.ts_of`
把它当成北京时间。帖子未抓到、晚于 as_of 或缺失必需字段时返回 `unavailable` 并给出原因，
不伪装成“0 条”；输出列出抓取时间、未来记录丢弃数、截断标志和 `data_cut`。

## factlib 标签到帖子 mid 的严格链接

`src/early_link.py::link_labels` 只处理 `source_type=factlib`、结论可判别（不实/误导/属实）且缺
`mid` 的标签。它复用生产 `FactBase.check`（含 `crosslang.expand_patterns` 的别名扩展、辟谣/澄清
过滤、严格匹配与软匹配区分），先用 `wrong_patterns` 的 `$or` 正则缩小 posts 候选，再只接受
`matched` 不含“软匹配”的严格命中。链接还必须满足 `pub_ts <= fetched_at < label_at`；同一标签
有多个严格命中取最早抓取的帖子。软匹配只进 `soft_candidates`，不自动 accepted。

接受或待审的链接写入 `monitor.early_label_links`，格式保留 `label_id/claim_id/term/mid/matched/
accepted/reason/post_pub_ts/post_fetched_at/label_at/source/note/linked_at`。默认 `link-mids`
只预览；`--write` 只保存 accepted 链接（软匹配与拒绝项留在 JSON 输出供复核）。`build_dataset`
在标签缺 mid 时回退读取 accepted link，并仍要求 `at_ts=fetched_at < label_at`。

实测（2026-12-25，当前库）：120 条 factlib 标签中 120 条可链接、33 个候选帖、严格命中 0、
软匹配 0、接受 0。高置信 claim→mid 仍是最大覆盖缺口；不能把软匹配或未过滤的辟谣帖冒充正例。

## 2026-12-24 首轮简单基线（门槛通过后）

`src/early_baseline.py` 只在 readiness 为 `ready_for_baseline` 时运行。数据与结果：

- 标签 324 条：阳性 143、真阴性 119、未定 62；其中 200 条盲审结论全部入库，事实库补齐到 120 条。
- 可判别标签 262 条中，200 条盲审样本都有 mid，构造出 **140 条** prediction-time 快照；
  factlib/复盘案例 122 条没有 mid，跳过（这是当前最大的覆盖缺口）。140 条为阳性 21、阴性 119。
- 快照时点取帖子首次抓取 `at_ts = post.fetched_at`，并严格要求 `fetched_at < label_at`，
  特征只取该时点可见的帖子、评论、转发边、账号画像与统计点；标签的结论/来源链接/备注不进入特征。
- 按预测时点时间排序，前 70% 训练、后 30% 测试：训练 98 条（阳性 15）、测试 42 条（阳性 6），
  切点 12-23 13:12。模型为训练先验、数值特征 logistic、字符 2-3 gram TF-IDF logistic 与组合 logistic。

| 模型（测试集） | AP | ROC-AUC | Brier | ECE | P@10 | R@10 |
|---|---:|---:|---:|---:|---:|---:|
| 训练先验 | 0.143 | 0.500 | 0.123 | 0.014 | 0.100 | 0.167 |
| 数值特征 + logistic | 0.528 | 0.708 | 0.113 | 0.087 | 0.300 | 0.500 |
| 字符 2-3 gram + logistic | 0.373 | 0.671 | 0.122 | 0.010 | 0.200 | 0.333 |
| 数值 + 文本 + logistic | 0.527 | 0.704 | 0.112 | 0.068 | 0.300 | 0.500 |

这只说明接口能跑通、方向上有弱信号：测试只有 6 个正类、样本来自单一抓取窗口、
文本模型在训练集 AP=1.000 明显过拟合，且未与 `early_watch` 生产排序比较。不能据此说
“模型能预测谣言”，也不能发布任何概率或接生产。完整输出在 `data/early_baseline.md`/
`data/early_baseline.json`（运行产物，不入库）。

## 2026-12-25 稳健性、雷达对照与第二轮盲审

- 重新按 readiness（仍为 `ready_for_baseline`）跑 `scripts.early_baseline`：140 条快照
  （21 正 / 119 负）不变，122 条 factlib/case 仍因无 mid 跳过。
- 主切点（70%/30%）组合模型 AP=0.527、Brier=0.112；替代切点（训练比例 0.5/0.6/0.8）组合 AP
  分别为 0.206、0.257、0.226，测试正类分别为 13/10/4，说明结果对切点敏感，且这些测试区间
  彼此重叠，只是同一样本内的敏感性检查，不是独立复现。
- 测试集 10 个时间块、200 次 bootstrap 的 95% 区间：组合 AP 0.142–0.891、ROC-AUC 0.415–0.969、
  Brier 0.056–0.166、P@10 0.098–0.600；区间仍然很宽。
- `early_watch` 同口径 as-of 对照（按每个唯一 `at_ts` 回放 `discover`）：140 条样本、115 个时点，
  命中雷达候选 0 条（覆盖率 0.000），警报 0，AP 0.150（等于样本正类比例）、ROC-AUC 0.500。
  early_watch 只扫描 nonhot 来源，而盲审样本还含 seed/realtime/repost 等；本次覆盖为 0，
  不能据此判断雷达排序优劣，也不能把 AP=0.150 当作雷达负向能力证据。
- 盲审第二轮：抽样窗口 2026-12-23 19:35–2026-12-24 19:35，seed=20261224、n=200，
  扫描 13786、合格 10099、短正文丢弃 3687、`selection_prob=0.019804`，写入
  `monitor.early_audit_samples` 200 条（累计 400；已标仍 200）；待标模板导出为
  `data/early_audit_template_round2.jsonl`，保持 pending，不自动填写结论。

## 2026-12-25 校准、弃权与有限核查预算

`scripts.early_baseline` 已把目标拆成可检查的组件（仍为研究性评估，不是生产接入）：

- **风险分**：组合 logistic（数值 + 字符 2-3 gram）；主切分测试 AP=0.527、ROC-AUC=0.704。
  这是排序信号，不足以证明概率有效。
- **校准**：只用训练期内部做时间向前交叉拟合（3 折，验证 65 条 / 12 个正类），在交叉拟合分数上
  拟合 Platt scaling；测试集不参与拟合。测试集 ECE 0.068→0.085、Brier 0.112→0.124、
  LogLoss 0.376→0.415，**校准没有改善外部测试**；训练期验证 ECE 0.096→0.006 不能当作泛化证据。
- **弃权与预算**：按阈值或预算顺序分配核查，未选中的样本记为弃权。当前默认阈值 0.5、预算 10
  在测试集上合格 0 条（全部弃权），召回 0/6；阈值 0.2 时只覆盖 1/42、命中 1/6 正类。
  预算 5/10/20 的前 K 排序 precision 为 0.400/0.300/0.200、recall 为 0.333/0.500/0.667，
  FP/TP 为 1.5/2.333/4.0。小测试集下这只能说明接口工作，不能证明核查策略有效。
- **危害优先**：标签目前没有危害等级、核查工时或误报成本字段；`harm_weight` 未提供时不能把
  “固定预算前 K”包装成危害优先或最优资源配置，报告会显式标记 `harm_measured=False`。
- 结论：需求的关键组件已有可测试出口，但当前效果**未达到可用于有限核查分流**的证据门槛；
  下一步需要更多独立窗口/事件、足够测试正类、危害与成本标注，再复核校准与预算曲线。

## 2026-12-25 危害/成本字段、分组与时间窗检查、第三轮盲审

- **可选标签字段**：研究线支持 `harm_level`（0=无/未标、1=低、2=中、3=高）、显式 `harm_weight`、
  `review_cost`（正数）和 `harm_weight_source`。透明研究映射默认为 0/1/3/6，只用于评估，不是
  实测危害或核查工时；`audit_template` 导出可选列，交互标注对 1/2/3 询问并可空跳过，
  `audit-label` 全量校验，非法值整批拒绝，任一错误不写库。当前已标注样本尚未补填这些字段。
- **危害与成本评估**：`harm_measured=True` 只在测试集所有正类都有正 `harm_weight` 时成立
  （阴性不要求）；否则报告缺失正类数并拒绝声称危害优先。除固定预算外，新增
  `cost_budgets` 曲线：按风险分从高到低贪心选择，累计 `review_cost` 不超过预算；成本缺失按
  `default_review_cost` 并注明是研究假设。
- **分组 holdout**：按 `term`/`claim_id` 代理事件分组，用正例数/大小轮转分折，保证同一组不跨
  train/test；报告组泄漏数、每折模型 AP/Brier。这是代理分组，不是人工事件 ID，也不是时序复现。
- **时间窗 holdout**：同一批快照按唯一 `at_ts` 切成连续时间块，早期块训练、当前块测试，防止
  精确时间泄漏；它仍来自同一抓取窗口，不是独立新窗口。替代切点、bootstrap、这两个 holdout
  都只是同一窗口内的稳健性检查。
- **当前实测（140 条快照，21 正/119 负）**：分组 holdout 3 折各约 46–47 条测试、7 个正类，
  组合 AP=0.406/0.176/0.151、Brier=0.119/0.137/0.135，组泄漏 0；时间窗 holdout 4 块的前三折
  测试正类 4/8/5，组合 AP=0.590/0.319/0.258、Brier=0.098/0.198/0.113。**两个新增检查都不稳定**，
  且仍来自同一窗口；默认 6 个测试正类没有危害字段，`harm_measured=False`。因此不能据此声称
  稳定预测能力、独立事件泛化或危害优先。
- 第三轮盲审：窗口 2026-12-24 19:35–2026-12-25 01:35，seed=20261225、n=200，扫描 2388、
  合格 2023、短正文丢弃 365、`selection_prob=0.098863`；累计样本 600（已标 200、待标 400）。
  导出待标注模板 `data/early_audit_template_round3.jsonl`（含此前未标的第二轮与新增第三轮，
  共 400 条），不自动填写结论。研究线与生产 `early_watch`/claim 卡保持隔离。

## 2026-12-23 首轮运行记录（历史）

这是运行记录，不是固定阈值，数据增长后以重新运行结果为准：

- 标签 75 条：`refuted` 56、`misleading` 17、`uncheckable` 1、`unverified` 1；
  二分类为阳性 73、阴性 0、未定 2；来源为 factlib 71、case 2、verification 2。
- 覆盖：`label_at` 100%、`claim_id` 2.67%、来源链接 94.67%；时间跨度约 71 天，
  不同主体词 75 个。
- 结论：**未就绪**，阻塞为正类不足、阴性为 0、不同主体词不足、`claim_id` 覆盖率不足、
  盲审标注不足（当时 0/200）。
- 盲审抽样：12-22 19:35 前推一天窗口，扫描 13006、合格 9705、抽样 200、丢弃短正文 3301，
  `selection_prob=0.020608`；样本已写入，全部待人工标注；`audit-export` 已导出 200 条待标注模板
  `data/early_audit_template.jsonl`，尚无人工标注，readiness 仍为 `not_ready`。
- 快照：按 `claim_id=1d853ba5adb7b4f0` 导出 1 条
  (`mid=5378461332146461`，`as_of=2026-12-23 19:35`)；当时评论/转发可见均为 0，
  仅写入研究集合，未改生产卡。
- 此后 2026-12-24 导入 200 条盲审标签并刷新 factlib 后门槛已通过，见上面的“2026-12-24 首轮简单基线”。

## 命令

```bash
# 数据就绪度（只读库，导出 data/early_research_readiness.{json,md}）
"$PY" -u -m scripts.early_research readiness

# 无偏盲审抽样；默认只导出，显式 --write 才写 monitor.early_audit_samples
"$PY" -u -m scripts.early_research audit-sample --days 1 --write
# 指定窗口/种子（第三轮示例：2026-12-24 19:35 至 2026-12-25 01:35）
"$PY" -u -m scripts.early_research audit-sample \
  --start "2026-12-24 19:35" --end "2026-12-25 01:35" \
  --n 200 --seed 20261225 --write
# 导出全部 pending 模板（当前为第二、三轮共 400 条）
"$PY" -u -m scripts.early_research audit-export --out data/early_audit_template_round3.jsonl

# 导出待标注 JSONL；交互盲审（逐条保存到 data/early_audit_labels.jsonl）
"$PY" -u -m scripts.early_research audit-export
bash 数据标注/早期研究标注.sh
bash 数据标注/早期研究标注.sh --stat
bash 数据标注/早期研究标注.sh --guide

# 导入前预览；确认无误后 --write 才写研究集合
"$PY" -u -m scripts.early_research audit-label --input data/early_audit_labels.jsonl
"$PY" -u -m scripts.early_research audit-label --input data/early_audit_labels.jsonl --write

# prediction-time 快照；默认只导出，显式 --write 且 status=ok 才写库
"$PY" -u -m scripts.early_research snapshot --claim-id 1d853ba5adb7b4f0 --write
"$PY" -u -m scripts.early_research snapshot --mid 5378461332146461 \
  --at "2026-12-23 19:35" --write

# factlib 标签→帖子 mid 的严格链接（默认只预览；--write 只保存 accepted）
"$PY" -u -m scripts.early_research link-mids
"$PY" -u -m scripts.early_research link-mids --write

# 门槛通过后的离线首轮基线（只读研究数据，输出本地 JSON/MD/JSONL，不接生产）
"$PY" -u -m scripts.early_baseline
# 不加 early_watch 对照（只跑模型与稳健性）
"$PY" -u -m scripts.early_baseline --no-radar
```

## 门槛通过后的下一步

首轮简单基线已经跑通（见上节）；下一步仍不接生产：

1. 第二、三轮共 400 条盲审样本待标；标注并导入后再扩到更多独立抓取窗口。factlib 的
   claim→mid 严格链接当前 0 条，需要人工/外部来源补足（不得用软匹配凑数）；
2. `harm_level`/`review_cost` 字段与模板已支持，但已标样本尚未填写；补填后再评估危害捕获与
   成本预算，不把透明权重冒充实测危害/工时；
3. 当前 `early_watch` 同口径对照覆盖率 0，不能评价其排序；后续需单独构造能从雷达候选
   回查到原帖的评估集，或改善来源覆盖后再比较，并报告误报/核查成本；
4. 已实现替代切点、时间块 bootstrap、term/claim_id 分组与同窗口时间窗 holdout，但区间仍很宽；
   需要独立抓取窗口/人工事件级 holdout 与充足测试正类后才能判断稳定性；
5. 只有校准、时间外覆盖和 shadow 评审都通过，才讨论任何生产接入；在此之前不发布模型分数，也不改 claim 卡。

如果多轮后仍无法获得足够阴性/盲审标签，或时间外指标不优于简单基线，应停止这条研究线，
而不是把便利样本上的命中包装成预测能力。
