# WeiboFarm — 微博舆情监测、证据卡与自动化发布

> 一个面向微博公开数据的舆情监测与取证系统：从采集、账号与批次检测、说法聚合、证据卡生成，到把已报警的案件图文化发布回微博，形成“采集 → 检测 → 证据 → 发布 → 反馈”的闭环。
>
> 当前版本：2026-12-20。全仓约 148 个 `src` 模块、479 个 `scripts` 脚本、149 个测试文件、18 个本地模型目录。

---

## 1. 产品描述

### 1.1 解决什么问题

微博上的异常舆论往往不是“一条帖子”的问题，而是**同一时间窗、同一段文本、同一批账号**共同出现，再被媒体、营销号或普通用户放大。WeiboFarm 的核心目标是：

1. **看见**：持续采样议题、热搜、事件、转发链、评论、账号画像；
2. **分辨**：把“自然讨论 / 媒体通稿 / 自动化搬运 / 批次投放 / 粉丝团控评”拆开；
3. **留证**：每条结论都落到可复核的证据卡，附原始帖子、判据值、阈值、反证和快照哈希；
4. **行动**：把已报警的 spam 案件清洗成适合公开发布的图文，经采集账号发布回微博，并记录发布台账；
5. **回填**：把卡片基线与 24 小时后的互动增量对账，用结果反过来校准判据。

### 1.2 产品原则

- **事实与推断分开**：可观测的是文本、时间、账号、转发、评论、粉丝和发帖节奏；对这些事实的“收钱 / 有组织”推断只作为线索，不作为默认结论。
- **证据卡也是负样本**：未命中的议题同样出卡，避免只展示“抓到的”。
- **不只给分，要给分母**：同日同类位置、基数、置信区间、抽样覆盖率、截断原因都写在卡里。
- **可复核优先**：卡底有快照哈希；数据变了会先反映在哈希，再讨论结论是否被推翻。
- **规则先行、模型补位**：结构化判据先给出可解释的分数；小型 BERT 分类器用于语义召回和补充判断，低置信时保留规则兜底。
- **用对抗性写法写卡**：claim 卡在结论后直接列出同题其他说法、质疑/旧帖线索和“还差什么才能排除”，主动把最容易被反驳的地方摊开。

### 1.3 适用场景

- 议题舆情异常监控与日报；
- 热搜词条的内容工程/商业化识别；
- 水军批次、同稿分发、复读号、共转簇、自动化搬运线索；
- 谣言说法的跨号扩散、早期待核线索；
- 给研究、运营或决策同事看的证据卡、案卷、台账；
- 将已报警的 spam 卡通过采集账号发布到微博，形成公开过程记录。

---

## 2. 项目整体架构

```text
                         ┌─────────────────────────────────────────────┐
                         │ ① 采集与账号层                              │
                         │ monitor / hot_watch / cascade_watch /       │
                         │ event_sweep / hot_stream / deep_threads /   │
                         │ comments / story_scan                       │
                         └──────────────────────┬──────────────────────┘
                                                │ posts / hot_items / post_stats
                                                ▼
                         ┌─────────────────────────────────────────────┐
                         │ ② 存储与原始事实层（MongoDB）               │
                         │ posts · hot_posts · hot_items · hot_signal  │
                         │ post_stats · opinion · diffusion_edges      │
                         │ rumor.<day>（rumor / early）· spam.<day>    │
                         │ monitor.login_check · publish_log · ...     │
                         └──────────────────────┬──────────────────────┘
                                                │
                         ┌──────────────────────▼──────────────────────┐
                         │ ③ 检测与研判层                              │
                         │ 规则：dogwhistle · rumor/early · spam ·     │
                         │       claim_soft · cohort · opinion z       │
                         │ 模型：同稿/抽象/态度/预设/意图/反讽/目标…   │
                         └──────────────────────┬──────────────────────┘
                                                │ Detection / Verdict
                                                ▼
                         ┌─────────────────────────────────────────────┐
                         │ ④ 证据卡层（src/evidence/）                 │
                         │ 卡片外壳 + 统一词表 + 渲染器 + 快照哈希      │
                         │ subject / buzz / claim / tagstuff / ...     │
                         └──────────────────────┬──────────────────────┘
                                                │ markdown → 图片 / 发布
                                                ▼
                         ┌─────────────────────────────────────────────┐
                         │ ⑤ 发布与反馈层                              │
                         │ cards_watch · claim_watch · words_watch     │
                         │ spam_publish · outcomes 回填 · 索引登记      │
                         └──────────────────────┬──────────────────────┘
                                                │
                                                ▼
                         ┌─────────────────────────────────────────────┐
                         │ ⑥ 运维与风控层                              │
                         │ daemons.sh · heartbeat · 跨进程令牌桶 ·      │
                         │ 文件锁 · 审计日志 · preflight · 规则测试      │
                         └─────────────────────────────────────────────┘
```

### 2.1 采集层

- **议题搜索**：18 个长期议题（彩礼、全职妈妈、留学生、月经、宠物动保、打拳、同性恋、GHG、全女、激女、大女主、女权主义、卫生巾、隐形家务、生孩子警告、隐形弟弟、精日、美分），综合与实时两个通道。
- **热榜通道**：`hot_watch` 约每 5 分钟拍快照（主榜 + 科技/生活/体育/同城分类榜）；词条搜索写入 `hot_posts`；`hot_stream` 对前 12 词做连续采样。
- **热词说法线索**：`hot_claim_watch`（只读库、每 15 分钟）从 `hot_items`/`hot_posts`/`posts` 找热词及低相似邻近词的纠正帖、身份组合/事实字段分歧、对抗性说法对，产出**待核线索卡**与全热词覆盖审计；写 `article/evidence/<day>/claim/lead-*.md`、`article/evidence/<day>/claim/lead-coverage.md` 和 `monitor.hot_claim_leads/hot_claim_runs/hot_claim_coverage`。`lead-*.md` 是 claim 类待核线索、不算正式证据卡；`lead` 不是谣言结论，规则见 `config/hot_claim.yaml` 与 R66。
- **早期待核雷达**：`early_watch`（只读库、每 5 分钟）从非热搜采集池找窗口内新出现、背景里少见、尚未上榜/未监测的词（`src.cand.candidates` 抽词 + `src.entities.novel` + 同批帖重叠聚簇），写 `monitor.early_candidates/early_alerts/early_runs`。代表词优先话题标签里的实体和词质量，过滤纯地名残片与已上榜长实体的上下文簇；窗口/背景只读到本次 `asof`，避免回放看到未来。默认 `shadow` 只记候选；`alert` 模式每日最多 `daily_k` 条并写 `article/evidence/<day>/claim/early-*.md`。分数只是排序信号，不是谣言判定或概率。规则见 `config/early_watch.yaml` 与 R67。
- **早期线索核验**：`early_verify`（按需，不常驻）把候选样本抽成一条具体断言，跑本地事实库，可选现场搜辟谣帖、#微博附注# 与 Bing/裁判文书站限定检索，输出 `已证实/已证伪/存在矛盾/未获证据/无法核查` 证据状态、逐条核查动作、检索式和判定门槛；卡面列出雷达入选依据和断言级特征（只作待核依据，不是谣言概率）。外部结果按“主体实体 + 本次事件词”过滤，并记录原始/过滤/去重条数；英文标题用非 LLM 翻译服务转中文（失败保留英文原题），卡片以 Markdown 链接展示、可点击用浏览器打开；写 `monitor.early_verifications`、更新 `early_candidates.verification`，统一输出一张 `article/evidence/<day>/claim/claim-早期线索-*.md` 卡（不再写 `early-verify-*.md`）。人工结论 `--verdict` 必须带 `--evidence-url`（未定/无法核查除外），没查到只能写「未获证据」；搜索结果是线索，不自动判真伪。
- **非热搜补充通道**：`nonhot_watch`（WF_LANE=nonhot）按 15 分钟周期轮转账号池时间线（运行时唯一来源是 MongoDB `monitor.nonhot_accounts`，当前 342 个；每轮 23 个按最久未抓轮转）、6 个监测词和 2 个 Hashtag；落库 `posts` 后走与 monitor 相同的检测和出卡队列。规则配置在 `config/nonhot.yaml`，`config/nonhot_accounts.yaml` 只保留 23 个初始种子供首次导入。
- **事件通道**：`event_sweep` 抓取事故灾害类实时词，给旧素材复用与截图转述补充样本面。
- **转发链与评论**：`deep_threads` 深挖热点原帖转发；评论按需采样；`story_scan` 从单条链接出发，用全文接口 + 搜索补全同故事帖。
- **级联采样**：`cascade_watch` 对热帖高频采转发/评论/赞，支撑 Hawkes 拟合与级联预测。
- **风控与预算**：所有请求经过跨进程令牌桶（`src/ratelimit.py`），按 monitor / nonhot / hot / cascade / act / other / card 等车道限速；403/418/429 触发冷却与降速；登录态由 `scripts/login_check.py` 检查，并做真实搜索探针。

### 2.2 存储层

- **MongoDB**：`monitor` 主库存 `posts`、`hot_posts`、`hot_items`、`hot_signal`、`post_stats`、`opinion`、`heartbeat`、`card_outcomes`、`publish_log` 等；`rumor.<day>` 同时存 `module=rumor`（说法簇检测）与 `module=early`（单帖早期线索）；`spam.<day>` 存 spam 判定行；`monitor.nonhot_accounts` 存非热搜账号池（342 个，含 `why=following:<采集号uid>` 来源），`monitor.nonhot_seen` 记账号/监测词/Hashtag 的轮转时间；`monitor.hot_claim_leads/hot_claim_runs/hot_claim_coverage` 存热词待核线索、每轮统计与覆盖审计。
- **文件层**：`data/` 存凭证、配额状态、心跳日志、核验缓存、发布锁和临时产物；`article/evidence/<day>/` 存卡片与 `index.md`；`article/_img/` 存待发布的卡片图片；`models/` 存模型权重；`docs/` 存方法论、阈值、规则和复盘。
- **语义约束**：缺失值不等于 0（R7）；事件时间统一走 `src/times.py::pub_ts`，抓取时间用 `seen_ts`；同概念只保留一处实现（R4/R47）。

### 2.3 检测与研判层

| 模块 | 观测单元 | 核心判据 | 产出 |
|---|---|---|---|
| `src/det_spam.py` | 议题 / 账号批次 | 连号段、同稿、复读、共转簇、阵型、名单内核验号 | spam 判定行、subject 案卷 |
| `src/claim_soft.py` | 跨号长文 | 个人外观大号 + ≥60 字跨号同稿（含跨月字段） | claim_soft 线索 |
| `src/det_rumor.py` | 说法簇 | 跨号表述扩散、材料/模糊词、cohesion | 表述扩散 / 需核查 |
| `src/det_early.py` | 单帖 | 断言结构、可检验指称、与已核事实对撞 | 早期待核线索 |
| `src/whistle.py` 等 | 议题 | 狗哨靶子、褒贬、预设等结构化信号 | 狗哨 / 疑似狗哨 |
| `src/opinion.py` | 议题 × 30 分钟 | 相对自身 7 天同格基线的稳健 z | 舆情异常格 |
| `src/hawkes.py` 等 | 单帖级联 | 指数核 Hawkes、分支比 α/β | 级联潜力和预测 |

### 2.4 证据卡层

证据卡统一由 `src/evidence/pipeline.py` 出口生成，卡片由 `src/evidence/card.py` 负责五段骨架、快照哈希、编号和落盘登记。主要卡型：

- **subject（议题案卷 / 台账）**：对报警议题给出结论、判据表、批次/原帖证据、账号画像、反证和复核步骤；
- **buzz（词条卡）**：看一个热搜词下有没有账号结构异常、同稿、打榜或商业化痕迹；
- **claim（说法卡）**：`scripts/claim_watch.py` 当前三来源：
  - `claim_soft`：跨号同稿长文线索（含跨月同文指纹）；
  - `claim_rumor`：说法簇扩散（未判真伪）；
  - `claim_early`：早期待核线索；
  - soft/rumor 卡在结论后带 `## 0.5 对抗性对照：同题其他说法` 与 `## 0.6` 排除还差什么段，把辟谣/质疑/旧帖/外站线索和反证直接摆到卡面；
- **tagstuff / chart / pool / reuse / comments / alias 等辅助卡**：贴标号、榜单进场、内容池分发、旧素材复用、评论区控评、一人多号。

### 2.5 发布与反馈层

- `scripts/spam_publish.py`：只发布已报警的 spam 卡。正文按固定格式输出（`#水军检测# #<议题># <结论>` + 三条判据），图片由清洗后的 markdown 经 `scripts/md_image.py`/`article.sh mdimg` 渲染；清洗掉版本、卡片编号、消融、复核、局限、快照哈希等辅助段；图片命名 `article/_img/subject-<议题>-<fp[:8]>-spam.png`；同一 `topic + 锚点正文 SHA-1` 只发一次；跨进程文件锁保证检查与发布原子；必须使用 `act=True && crawl=True` 的采集账号，按健康分选择。
- `scripts/cards_watch.py`：常驻出卡编排；队列补卡、词条卡、说法卡等按周期触发；`claim_watch` 默认开启（`CLAIM_WATCH_CARDS=1`）。
- `src/outcomes.py` + `scripts/backfill_outcomes.py`：登记出卡时的互动基线，24 小时后回填增量与热榜表现，形成历史兑现率。
- `article/evidence/<day>/index.md`：每张卡登记时刻、对象、结论、规模、链接；未命中的卡也登记。

### 2.6 运维与风控层

- `scripts/daemons.sh`：Windows + Git Bash 下的常驻进程管理（pidfile、nohup、ensure、reload、状态与代码版本检查）；计划任务每 10 分钟兜底。
- 常驻/周期任务覆盖 monitor、nonhot_watch、hot_claim_watch、early_watch、cascade_watch、hot_watch/hot_stream、event_sweep、deep_threads、comments、cards_watch、words_watch、policy、cprobe、patrol 等。
- `monitor.heartbeat` 记录每轮业务流转、items_out 和异常；`src/safe.py` 记录被吞异常并接入 `skip_triage`；`src/filelock.py` 保护账号与发布等共享状态。
- `scripts/preflight.sh`：提交前的固定出口检查——全仓语法、字段登记、今日卡片核验、常驻代码版本、异常指纹、重复实现、产出量级、删行数、族行一致性、全量测试（`--full`）。

---

## 3. 项目功能

| 功能域 | 说明 | 主要入口 |
|---|---|---|
| 账号接管与登录 | 扫码登录、Cookie 导入、登录体检、真实搜索探针 | `src/cli.py login-qr/login-cookie/verify/status`、`scripts/login_check.py` |
| 防封与发言 | 五层风控：账号状态、配额、节奏、内容、全局熔断 | `src/antiban.py`、`config.yaml`、`src/runner.py` |
| 议题/热榜/事件采集 | 长期议题、主榜+分类榜、词条搜索、事件词 | `scripts/monitor.py`、`scripts/hot_watch.py`、`scripts/event_sweep.py` |
| 非热搜故事采集 | 单链接全文 + 同故事搜索，进入 claim 卡 | `scripts/story_scan.py` |
| 水军判定 | 批次、复读、共转簇、阵型、名单核验、跨帖号 | `src/det_spam.py`、`src/cohort.py`、`scripts/reunit_scan.py` |
| 软水军线索 | 个人外观大号跨号同稿长文，跨月同文指纹 | `src/claim_soft.py`、`scripts/claim_watch.py` |
| 谣言/早期线索 | 说法簇扩散、单帖待核指称、已核事实对撞 | `src/det_rumor.py`、`src/det_early.py`、`src/early.py` |
| 热词说法线索 | 热榜词纠正帖、身份/字段分歧、对抗性说法对与全热词覆盖审计（只出待核线索） | `src/hot_claims.py`、`scripts/hot_claim_watch.py`、`config/hot_claim.yaml` |
| 早期待核雷达 | 非热搜池新词/新组合、新颖度、共同帖聚簇、shadow/alert（只出早期信号） | `scripts/early_watch.py`、`config/early_watch.yaml` |
| 早期线索核验 | 抽具体断言、本地事实/现场辟谣/附注/Bing 检索、证据档位、核查动作与统一 claim 卡 | `scripts/early_verify.py`、`src/early.py`、`src/livefact.py`、`src/websearch.py` |
| 早期历史标签/回放 | factlib/复盘案例/核验单及已入库人工/盲审标签汇成标签集；按 as-of 逐窗回放，报告提前量/命中/漏检与覆盖限制 | `src/early_eval.py`、`scripts/early_labels.py`、`scripts/early_backtest.py`、`config/early_labels.yaml` |
| 早期风险预测研究线 | 标签本体与就绪门槛、无偏盲审抽样/标注导入（可选危害等级/复核成本）、prediction-time 严格 as-of 快照、factlib 标签 strict claim→mid 链接；门槛通过后跑离线简单基线（训练先验/数值/文本/组合 logistic）、替代切点/时间块 bootstrap、term/claim_id 分组与同窗口时间窗 holdout、训练期时间交叉拟合 Platt 校准、阈值/预算/成本弃权曲线与 early_watch as-of 对照，不接生产（见 `docs/early_research.md`） | `src/early_research.py`、`src/early_link.py`、`src/early_baseline.py`、`scripts/early_research.py`、`scripts/early_baseline.py`、`config/early_research.yaml` |
| 说法聚合与扩散 | 4-gram 聚类、跨天说法轨迹、转发边表、分层覆盖 | `src/claims.py`、`src/diffusion.py`、`scripts/claim_card.py` |
| 级联动力学 | 高频采样 + Hawkes 参数拟合 + 未来转发预测 | `scripts/cascade_watch.py`、`src/hawkes.py`、`src/cascade.py` |
| 舆情时序异常 | 按抓取时间分桶，稳健 z 与断档/补采识别 | `scripts/trend.py`、`src/opinion.py` |
| 证据卡 | subject/buzz/claim 等统一卡片、快照哈希、对抗性对照 | `src/evidence/pipeline.py`、`src/evidence/card.py`、`src/evidence/sources/*` |
| 自动发布 | spam 报警卡清洗→渲染图片→采集号发博→去重与回填 | `scripts/spam_publish.py`、`scripts/post_slot.py`、`src/client.py` |
| 模型推理 | 18 个本地 BERT 小模型覆盖目标、抽象、态度、预设、意图、反讽等 | `src/*_model.py`、`src/*_clf.py`、`models/` |
| 评测与回填 | 卡片历史兑现率、互动增量、人工标注与阈值审计 | `src/outcomes.py`、`scripts/backfill_outcomes.py`、`scripts/threshold_audit.py` |
| 质量保障 | 单测、卡片核验、schema 字段、重复实现扫描、删除行审计 | `tests/`、`scripts/preflight.sh`、`scripts/card_verify.py` |
| 脚本使用计数 | `ScriptUsageInterface` 显式 `record_usage(n)`；`scripts/` 下 Python 入口由 sitecustomize 自动补计一次，shell 包装器由 `scripts/env.sh` 被 source 时补计（环境库 `env.sh` 自身不计）；进程内聚合、批量 `$inc` upsert 到 `monitor.script_usage`，写失败不影响脚本 | `src/script_usage.py`、`src/script_usage_auto.py`、`scripts/script_usage.py`、`scripts/env.sh` |

### 3.1 模型与规则如何协作

- 规则负责**结构化、可解释的硬判据**：账号是否连号、文本是否同稿、时间是否齐发、账号粉丝与发帖节奏、预设/立场词、断言指称等。
- 模型负责**语义侧召回或补充**：目标实体、抽象表达、态度/立场、预设、意图/极性、反讽、说法类别等。
- 模型输出不过度替代门槛：例如抽象度模型做召回、第二道闸做结构化否决；预设分类器纳入 whistle 计分；target 分类器只做候选实体最后一步判别。
- 所有检测行统一写入 MongoDB，证据卡只读取和展示这些行以及可回溯的原始帖子。

---

## 4. 模型细节

### 4.1 总体结构

`models/` 下共有 **18 个模型目录**，均以 `hfl/chinese-roberta-wwm-ext` 系列为主（`BertForSequenceClassification` 配置）：

- Transformer：BERT-base 结构，12 层、hidden size 768、12 个注意力头、intermediate 3072、最大位置 512；
- 参数量约 **102M**，单模型权重约 390 MB；目录总规模约 6.9 GB（含多版本与 tokenizer）；
- 训练侧使用 PyTorch + Transformers，权重为 `model.safetensors`；推理时懒加载，缺少 PyTorch/Transformers 时按代码路径回退到规则实现；
- 训练脚本在 `scripts/train_*.py`，推理入口分散在 `src/abstract_model.py`、`src/attitude.py`、`src/claim_clf.py`、`src/presup_clf.py`、`src/irony.py`、`src/target_infer.py` 等。

### 4.2 模型清单

| 目录/系列 | 任务 | 在系统中的用途 |
|---|---|---|
| `abstract_clf_v7` | 抽象/整活二分类 | 抽象度路径 C 召回 + 闸门 |
| `target_clf` / `target_bio` | 候选靶子实体判别 | 狗哨/议题靶子识别最后一公里 |
| `rumor_sent` | 五分类：fact / opinion / fiction / ad / unsure | 说法类型、断言与广告判断 |
| `attitude_bio*` / `attitude_va*` | 态度/立场/褒贬与情感方向 | 评论与帖文的态度层 |
| `debate_clf` | 要求 / 辩护 / 无 | 论点与争论结构 |
| `denial_clf` | 否认表达 | 谣言/辟谣语境 |
| `intent_clf` / `polarity_clf` | 意图与极性 | 意图/极性补充判断 |
| `presup_clf` / `presup_clf6k` | 预设触发二分类 | 狗哨与断言结构 |
| `irony_clf` / `irony_ciron` / `irony_wsl` | 反讽分类 | 反讽与语境理解 |

### 4.3 训练与评估要点

- **防泄漏切分**：优先按主题/时间留出验证与测试，随机切分的数字仅作乐观上界参考。
- **先验对齐**：训练集正例率高于自然语料时，重新校准阈值；抽象度模型因此在真实语料上对齐到约 25% 命中率后再使用。
- **人工验证集**：`abstract_clf_v7/meta.json` 记录验证集 235 条人工样本，F1 0.573、P 0.481、R 0.708（阈值 0.20）；训练 3,836 条（其中人工 843 条）。
- **预设模型**：`presup_clf6k` 盲测 F1 83.2%，旧版 4k 为 78.7%。
- **靶子模型**：候选召回上限约 80.9%，规则打分 F1 约 10.2%，因此引入 BERT 分类器做最后一步；模型说明记录 102M 参数、权重约 390 MB、CPU 单条约 30 ms、GPU（RTX 500 4GB）单条约 8 ms。
- **态度模型**：`attitude_bio3` 方向约 66.3%、帖级约 35.4%（旧版本对照见 `src/attitude.py` 注释）；低置信度结果由规则与未标注状态承接。
- **模型使用原则**：模型输出是证据信号之一，不替代原始材料；模型缺失或加载失败时，规则路径继续给出结果并标注不确定性。

---

## 5. 所使用的技术

| 层次 | 技术 / 组件 | 用途 |
|---|---|---|
| 语言与运行时 | Python 3.12 | 主代码、脚本、模型训练与推理 |
| 网络 | `requests` | 微博 H5/API 采集、登录、发布、转发链 |
| 配置 | `PyYAML` | `config.yaml` 风控、采集、阈值配置 |
| 数据库 | MongoDB（PyMongo） | 帖子、时序、检测行、心跳、发布台账、结果回填 |
| 数据处理 | 自研 `src/claims.py`、`src/cohort.py`、`src/statsx.py` | 4-gram/5-gram 文本指纹、聚类、统计区间、Z 检验 |
| 图与图论 | `networkx`（可选）、自研共转/扩散图 | 账号共现、传播边、社区/分层 |
| 文本工具 | `opencc`（可选） | 繁简归一化与文本清洗 |
| 深度学习 | PyTorch + Transformers + `safetensors` | 本地 BERT 分类器训练/推理 |
| 图像与 OCR | Pillow、RapidOCR（ONNX） | 证据卡长图渲染、截图 OCR 与图片指纹 |
| 二维码 | `qrcode[pil]` | 扫码登录二维码 |
| 操作系统/调度 | Windows 计划任务 + VBS 隐藏启动 + Git Bash | 常驻进程保活、任务调度、日志 |
| 运维工具 | `scripts/daemons.sh`、`scripts/preflight.sh`、`scripts/mongo_schema.py` | 启停/重载、心跳、字段登记、全量测试 |
| 可靠性 | 自研令牌桶、文件锁、心跳、审计 JSONL、异常台账 | 限速、跨进程互斥、可观测与恢复 |
| 测试 | 自研 `tests/_runner.py` | 顶层测试函数发现、无参数测试执行 |

---

## 6. 测试效果

### 6.1 自动化测试

- 全量测试入口：`source scripts/env.sh && "$PY" -m tests._runner`；
- 当前结果：**通过 1364 项，失败 0 项**；测试文件 149 个，测试函数 1,366 个（截至 2026-12-20）；
- 覆盖范围包括：账号与风控、采集解析、文本聚类、说法与扩散、spam/claim/rumor/early 判据、证据卡渲染与契约、发布清洗与去重、模型调用与回退、卡片核验、运维预检等；
- 出口检查：`bash scripts/preflight.sh` 检查语法、字段登记、卡片核验、常驻代码是否最新、被吞异常指纹、重复实现、产出量级、删行数、族行一致性；`--full` 再跑全量测试；
- 实卡冒烟：`scripts.smoke_cards` 校验 buzz/subject/claim 等卡型能生成并符合必需段落；
- 观测性自检：`scripts.skip_triage`、`scripts.dup_impl --check`、`scripts.out_volume --check`、`scripts.card_verify` 等均纳入 preflight。

### 6.2 判据定标的实测效果

| 判据 | 定标前命中率 | 定标后命中率 | 说明 |
|---|---:|---:|---|
| 狗哨 | 87.0% | 5.1% | 用必要条件 + 双阈值替代三条恒真条件 |
| 谣言/说法扩散 | 84.1% | 8.1% | spread 随窗口缩放，加材料/模糊度/cohesion 约束 |
| 水军跨帖号 | 16.9% | 2.6% | 低粉跨帖号数量 ≥4 且占比 ≥15% |
| 批次连号覆盖 | — | 1/266 桶（0.4%） | 真零分布 p99=0.167，阈值 0.20，假阳性 0/266 |

> 这些数字来自历史语料上的全库零分布与人工对照，用于说明阈值有区分度；它们不是“收钱水军”的金标准确率，真实任务里的误报仍需逐卡复核。

### 6.3 模型侧参考结果

- `abstract_clf_v7`：人工验证 235 条，F1 **0.573**、P **0.481**、R **0.708**（阈值 0.20）；
- `presup_clf6k`：盲测 F1 **83.2%**；
- `target_clf`：候选实体召回上限约 **80.9%**；规则打分的 F1 约 **10.2%**，模型用于候选的最后一步判别；
- `attitude_bio3`：方向 **66.3%**、帖级 **35.4%**（旧版本对照记录在源码注释）；
- 模型侧的工程结论是：**单条文本判断有上限，增量主要来自时间、结构和账号层证据**；因此系统把文本模型当作召回/补充信号，同时用传播结构、账号批次和分母对照收敛结论。

---

## 7. 快速开始

### 7.1 环境

```bash
cd "/d/代码/talk/weibo-farm"
source scripts/env.sh
"$PY" -m src.cli status        # 账号池状态
bash scripts/daemons.sh status # 常驻进程与代码版本
"$PY" -m scripts.login_check   # 登录态 + 搜索探针
```

### 7.2 常用命令

```bash
# 议题/热榜/事件采集与状态
"$PY" -u scripts/monitor.py --interval 60 --pages 2
"$PY" -u scripts/hot_watch.py --once
"$PY" -u -m scripts.nonhot_watch --once --dry   # 非热搜：DB 账号池/监测词/Hashtag 预演
"$PY" -u -m scripts.nonhot_watch --import-accounts  # 仅首次：把 config/nonhot_accounts.yaml 的 23 个种子导入 DB
"$PY" -u -m scripts.nonhot_follows --dry        # 预演：采集号真实关注与 DB 账号池增量
"$PY" -u -m scripts.nonhot_follows              # 抓取真实关注并同步到 monitor.nonhot_accounts
bash mongo.sh trend --days 1
"$PY" -m scripts.evidence --days 1 --latest 3

# 说法卡三来源（soft / rumor / early）
"$PY" -m scripts.claim_watch --day 20261220 --limit 4 --write

# 热词待核线索与覆盖审计（只读库，不联网）
"$PY" -u -m scripts.hot_claim_watch --dry --word "36岁文科状元被妈妈催婚"
"$PY" -u -m scripts.hot_claim_watch --day 20261221 --top 12 --write

# 早期待核雷达（只读库；默认 shadow 只写候选，alert 才写报告）
"$PY" -u -m scripts.early_watch --dry
"$PY" -u -m scripts.early_watch --day 20261221 --mode alert --write

# 早期线索核验单（按需；抽具体断言、证据档位和下一步核查动作）
"$PY" -u -m scripts.early_verify --term "美国得克萨斯州" --dry
"$PY" -u -m scripts.early_verify --term "美国得克萨斯州" --live --notes --web --web-fetch 2
"$PY" -u -m scripts.early_verify --term "美国得克萨斯州" --verdict refuted --evidence-url URL --note "依据"

# 历史标签集与 as-of 回放（P@K 只在区间标签上计算，未匹配不等于误报）
"$PY" -u -m scripts.early_labels --write
"$PY" -u -m scripts.early_backtest --start "2026-12-21 21:30" --end "2026-12-22 00:10" --step-s 1800 --top-k 5

# 早期风险预测研究线（独立；不写生产卡；盲审标签要带来源链接和标注人）
"$PY" -u -m scripts.early_research readiness
"$PY" -u -m scripts.early_research audit-sample --days 1 --write
"$PY" -u -m scripts.early_research audit-export

# 交互盲审：1 不实 / 2 误导 / 3 属实 / 4 未核实 / 5 不可核查；默认续标
bash 数据标注/早期研究标注.sh
bash 数据标注/早期研究标注.sh --stat
bash 数据标注/早期研究标注.sh --guide

# 标完先预览校验，--write 才入库
"$PY" -u -m scripts.early_research audit-label --input data/early_audit_labels.jsonl
"$PY" -u -m scripts.early_research audit-label --input data/early_audit_labels.jsonl --write
"$PY" -u -m scripts.early_research snapshot --claim-id 1d853ba5adb7b4f0 --write

# 事实库标签→帖子 mid 严格链接（默认预览；--write 只保存 accepted）
"$PY" -u -m scripts.early_research link-mids
"$PY" -u -m scripts.early_research link-mids --write

# 门槛通过后的离线基线：只读研究数据，报告 AP/ROC-AUC/Brier/P@K、Platt 校准、阈值/预算/成本弃权、替代切点/时间块 bootstrap、term/claim_id 分组与时间窗 holdout、early_watch 对照（不接生产）
"$PY" -u -m scripts.early_baseline
"$PY" -u -m scripts.early_baseline --no-radar

# scripts/ 脚本使用次数（monitor.script_usage；入口自动计数，接口可显式 record_usage）
"$PY" -u -m scripts.script_usage top --limit 20
"$PY" -u -m scripts.script_usage get scripts/early_watch.py

# 非热搜故事：单条链接进入 claim 卡
"$PY" -m scripts.story_scan --url "https://weibo.com/<uid>/<mid>"

# 发布已报警 spam 卡（先 dry-run，再 --live）
"$PY" -m scripts.spam_publish --day 20261220 --limit 1
"$PY" -m scripts.spam_publish --day 20261220 --limit 1 --live

# 全量自检
"$PY" -m tests._runner
bash scripts/preflight.sh --full
```

### 7.3 配置与数据

- `config.yaml`：采集速率、关键词、账号池路径、风控阈值、指纹和内容策略；
- `data/accounts.json`：账号 Cookie/指纹/健康分/配额（敏感文件，已纳入忽略策略）；
- `data/.ratelimit.json`：跨进程令牌桶状态，勿手动删除；
- `models/`：本地模型权重，推理路径在 `src/` 中懒加载；
- `article/evidence/<YYYYMMDD>/`：每日证据卡与 `index.md`。

---

## 8. 目录结构

```text
weibo-farm/
├── README.md                 本文件
├── AGENTS.md                 项目开发约束与硬规则
├── config.yaml               风控/采集配置
├── requirements.txt          Python 依赖（核心 + 可选）
├── models/                   18 个本地 BERT 模型与词表
├── src/
│   ├── client.py / session.py / login.py     微博客户端与会话
│   ├── antiban.py / runner.py / ratelimit.py  账号风控与调度配额
│   ├── monitor.py / hotlist.py / cascade.py   采集与级联
│   ├── det_spam.py / det_rumor.py / det_early.py / whistle.py  检测
│   ├── claim_soft.py / claims.py / cohort.py  说法与账号批次
│   ├── evidence/             证据卡渲染器、pipeline、词表、模板
│   ├── mongo_store.py / times.py / safe.py    存储与基础语义
│   ├── script_usage.py / script_usage_auto.py / early_*.py   脚本使用计数与研究线
│   └── *_clf.py / *_model.py 本地模型推理封装
├── config/                   monitor.yaml / nonhot.yaml / hot_claim.yaml / early_watch.yaml / early_labels.yaml / early_research.yaml / endpoints.yaml 等配置
├── scripts/
│   ├── monitor.py / nonhot_watch.py / nonhot_follows.py / hot_claim_watch.py / early_watch.py / early_verify.py / early_labels.py / early_backtest.py / early_research.py / early_baseline.py / script_usage.py / hot_watch.py / cascade_watch.py / event_sweep.py
│   ├── cards_watch.py / claim_watch.py / words_watch.py
│   ├── evidence.py / evidence_buzz.py / claim_card.py
│   ├── spam_publish.py / post_slot.py / md_image.py
│   ├── daemons.sh / preflight.sh / card_verify.py
│   └── ...（共 479 个脚本）
├── sitecustomize.py          Python 入口自动补计 scripts 使用次数
├── tests/                    149 个测试文件（顶层函数式测试）
├── docs/                     方法论、阈值、规则、复盘、schema
├── data/                     运行态数据、日志、缓存（部分忽略）
├── article/                  证据卡案卷、索引与发布图片
└── mongo.sh / article.sh     常用命令薄封装
```

---

## 9. 设计边界与演进方向

### 9.1 已知边界

- **采样面**：搜索接口偏向历史爆款，转发链对大帖存在分页截断；卡片会写明“可及最早”和覆盖率，不把未采到的部分当成不存在。
- **缺失值语义**：粉丝数、登录态、互动字段缺失时保留“未知”，不按 0 处理。
- **结论强度**：同稿、同分钟、连号段等是结构化线索；“收钱/有组织”属于推断，需结合更多证据，卡片里同时列出反证与局限。
- **模型回退**：本地权重依赖 PyTorch/Transformers；缺失时规则路径接管，并在测试中覆盖。
- **发布侧**：只发已报警的 spam 卡；同一锚点文本指纹只发一次；登录态过期会阻断采集和发布，需要重新扫码并在 `login_check` 中查看搜索探针。

### 9.2 后续方向

1. 把账号组、说法、文本指纹和传播边收敛到统一证据表，减少“每张卡各自抓数据”的重复成本；
2. 强化对照组与历史兑现率，建立可回填的判据精确率台账；
3. 把登录体检与搜索探针接入更高频的常驻巡检，缩短登录态失效到发现之间的窗口；
4. 继续优化 claim 卡的对抗性段落和 denominator/置信区间表达，让结论更接近可直接用于决策的“证据”。

---

*最后更新：2026-12-23。修改代码请遵循 `docs/rules.md`、`docs/thresholds.md` 与 `AGENTS.md`；提交前运行 `bash scripts/preflight.sh --full`。*