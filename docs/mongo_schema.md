# MongoDB 字段说明（自动生成）

由 `python -m scripts.mongo_schema` 从**库里实时读取**结构生成，含义来自脚本里的 `FIELD_DOC`。

`⚠` = 库里有这个字段、`FIELD_DOC` 里没登记 —— 说明加字段时忘了写含义。`--check` 模式下出现 ⚠ 会返回非零。

## 总览

| 库 | 集合 | 条数 | 类型 | 说明 |
|---|---|---:|---|---|
| monitor | campaigns | 200 | 普通 | 战役台账：`(靶子, 叙事簇)` 跨天累积。账号是消耗品、战役才是资产 —— 对方每年换一批号，但「打谁、讲哪版」换不掉。`src/campaign.py` 写，`scripts/campaign_watch.py` 与 monitor 第 ⑤ 段共用 `scan_ledger()`。 |
| monitor | card_cursors | 714 | 普通 | 出卡游标：每个词/议题的水位线（上一次出卡的最大发布时间），新卡只统计水位线之后的帖；连续 7 天无新增才出「无新增」台账（2026-12-01） |
| monitor | card_outcomes | 1 | 普通 | （未登记） |
| monitor | card_recheck_queue | 0 | 普通 | （未登记） |
| monitor | cardid_cards | 497 | 普通 | （未登记） |
| monitor | cascade_slots | 1825 | 普通 | （未登记） |
| monitor | causal_fams | 5909 | 普通 | 解释族跨卡累积池：一张卡只抓 1 页、族要出现 ≥2 次才列，所以把每次算出的族累加到这里，第二张卡就能看到「累计」（零额外请求） |
| monitor | comment_probe | 8450 | 普通 | 评论区观测的每帖摘要：抓了几条、几个号、控评组、零赞占比、粉丝中位。`scripts/comment_probe.py` 每轮写一条，供卡片与查询直接用 |
| monitor | comments | 295390 | 普通 | 评论区采样：按分钟级靠近「刚发出来、评论在涨」的帖，存评论原文（协同检测的原料） |
| monitor | counters | 1 | 普通 | 全局自增计数（run id 之类）。 |
| monitor | cursors | 402 | 普通 | 每议题的增量游标（跑到第几轮、上次看到的 mid/页码）。 |
| monitor | debunk_items | 66 | 普通 | 官方辟谣条目：由 scripts.debunk_scan 从 #联合辟谣# 日汇总拆出，用于和热搜说法配对 |
| monitor | demog_cache | 83268 | 普通 | 号画像缓存（原来是一个 9.4 MB 的 `data/vet/demog.json`，2026-12-11 迁到库里）：键 `d:<uid>` 存属性明细（性别/生日/属地/注册日）、`p:<uid>` 存领域画像。换成集合的理由：多进程同时补画像时整份读-整份写会互相抹掉（同 `accounts.json` 那类 bug），而且没法按 uid 查/按时间清。`src/evidence/demog_store.py` 读写，`scripts/migrate_demog.py` 做迁移。 |
| monitor | diffusion_edges | 3178 | 普通 | （未登记） |
| monitor | dup_vet | 869 | 普通 | 同稿核验留痕：每个议题每轮的同稿组 + 主页核验结论（matrix/batch/ambient/copy） |
| monitor | early_candidates | 7 | 普通 | 早期待核雷达候选：非热搜采集窗口内新颖、但尚未进入热榜/监测词的对象；按词聚合、同一批帖重叠聚簇，只用于排序，不下谣言结论。`scripts/early_watch.py` 写。 |
| monitor | early_runs | 21 | 普通 | 早期待核雷达的每轮运行记录（窗口/背景帖数、过滤原因、候选与预警统计）。`scripts/early_watch.py` 写。 |
| monitor | early_verifications | 2 | 普通 | 早期待核线索的 L2 核验单：抽出的具体断言、本地/现场证据、可执行核查动作与人工结论记录；`scripts/early_verify.py` 写。这是证据档位，不是自动谣言判定。 |
| monitor | event_ids | 3413 | 普通 | 事件 ID：同一「实体 + 动作」在 72 小时内算同一轮（`e:<sha1>`）。存在理由：一件事会被切成几百个热搜词条（梁杰财一案 7 天 267 个词条），按词条统计读者看到的是十几件不相干的事，这一层把说法压回事件（2026-12-10） |
| monitor | events | 144 | 普通 | 事件档：一条事件 = 一批词条的集合（2026-12-05 建） |
| monitor | evidence_cards | 1269 | 普通 | （未登记） |
| monitor | evidence_queue | 5 | 普通 | 证据卡排队：窗口外产生的报警先登记，进窗口再出卡（一张都不能丢） |
| monitor | family_pool | 116 | 普通 | （未登记） |
| monitor | heartbeat | 14 | 普通 | **心跳台账**：每个常驻任务一行（`_id` = 任务名），每轮结束覆盖写。存在的理由：`at` 一直新鲜**不等于**在干活 —— 抓取函数抛 NameError 空转两天、Cookie 失效空转 14.8 天，两次都是「活着但零产出」。所以判异常有两条：太旧，或连续 N 轮 `items_out == 0`。`src/heartbeat.py` 写，`bash scripts/sched.sh status` 看。 |
| monitor | hot_claim_coverage | 1628 | 普通 | 热词覆盖审计：每个热词在 hot_posts/posts/verdicts/hot_claim_leads 里各有多少覆盖，标出未覆盖原因。 |
| monitor | hot_claim_leads | 28 | 普通 | 热词「待核线索」：从热榜词及邻近词语料里找纠正帖、身份组合分歧、事实字段分歧和对抗性说法对；只产出线索，不下谣言结论。`scripts/hot_claim_watch.py` 写。 |
| monitor | hot_claim_runs | 92 | 普通 | 热词线索的每轮运行记录（选词、lead/drop 统计、热词覆盖汇总）；`scripts/hot_claim_watch.py` 写。 |
| monitor | hot_items | 456796 | 普通 | 热搜榜快照：每 5 分钟一拍，一拍一行（`ts/word/rank/query`）。榜面**没有热度数字**，热度只能用排名当代理。`hot_watch.py` 写。 |
| monitor | hot_posts | 776593 | 普通 | 热榜词的搜帖结果（独立集合，不写 `posts` 以免污染议题统计）。用来算「同一个号出现在多少个不相关的热搜词下」。 |
| monitor | hot_signal | 126671 | 普通 | 词条连续采样：每个热榜词每轮一行的打榜/控评指标（时序，metaField meta.word） |
| monitor | login_check | 85 | 普通 | 登录态体检台账：每查一次写一行（`ok/age_days/left_days`）。Cookie 失效不报错、只静默停摆，靠这张表提前发现。`scripts/login_check.py` 写。 |
| monitor | mood_hist | 1277 | 普通 | 情绪读数的历史（每张卡一条）：负面占比、可判条数、引擎版本。够 3 条才能算「本议题常态」，卡上那句「与常态比」读的就是它（2026-12-08） |
| monitor | nonhot_accounts | 342 | 普通 | （未登记） |
| monitor | nonhot_seen | 578 | 普通 | （未登记） |
| monitor | obs | 10724 | 时序 | **时序集合**。议题级指标每轮一条，不去重 —— 这是「议题怎么长起来的」的原料。 |
| monitor | opinion | 8753 | 时序 | **时序集合**。舆情桶序列：每 30 分钟一格的「新增帖数/新号/褒贬占比」外加和自身基线的偏离（z）。`scripts/opinion_series.py` 写。和 `obs` 的区别：obs 是一轮的横截面（400 条窗口，只增不减），opinion 是一格时间窗的新增（可增可减）。 |
| monitor | pics | 17230 | 普通 | 图片感知哈希（dHash）：同图被换号重传时用来认出是同一张 |
| monitor | policy | 382 | 普通 | 政策原文语料：国务院政策文件库（sousuo.www.gov.cn/zhengcelibrary_gw）按标题/正文检索到的文件条目。用途是给「官方到底说没说、怎么说的」提供可直接引用的一手文本，替代过去从微博政务号转述里读口径的做法（2026-12-07 建）。 |
| monitor | policy_runs | 9 | 普通 | 政策增量常驻的**运行记录**（2026-12-12 建）：每天一行，`_id` 是东八区日期。存在的理由是「空与失败必须可区分」——政策库只覆盖国务院层面，`--hot` 命中 0 个词是常态，这时 `policy.fetched_at` 不会变，拿它当探针会把「跑了但今天没有新政」误报成停摆。所以另记这份运行记录，`sched` 的 policy 探针查它的 `at`（36 小时没有 = 真的没跑）。 |
| monitor | post_stats | 111383 | 时序 | **时序集合**。单帖热度快照，一次回访一个点：转评赞 + 账号广度 + 账号属性。 |
| monitor | posts | 195349 | 普通 | 抓到的帖（正文 + 互动数 + 作者属性）。唯一的事实来源，所有检测都从它取数。`monitor.py` 的 `add_posts` 写。 |
| monitor | publish_log | 13 | 普通 | （未登记） |
| monitor | publish_outcomes | 1 | 普通 | （未登记） |
| monitor | rounds | 47721 | 普通 | 每轮每议题的结论流水（议题级），**不覆盖** —— 要看趋势就得留每一轮。 |
| monitor | runs | 2632 | 普通 | 每轮运行的元信息：抓多少、检多少、命中多少、耗时、限速闸门状态。 |
| monitor | seeds | 5044 | 普通 | 拉过转发链的种子帖，带冷却时间（同一个种子 6 小时内不重复拉）。 |
| monitor | talk_queue | 25 | 普通 | （未登记） |
| monitor | topic_seen | 402 | 普通 | （未登记） |
| monitor | users | 956 | 普通 | 账号维表（慢变维）：uid → 最近一次核验到的粉丝数/微博数/发帖节奏/档位。事实表 `posts` 里那份 `followers` 是采集时的快照，缺 24%；判据要判断「这个号是不是低粉新号」时应以维表为准。`src/vetting.py` 的 `apply_vet` 与 `scripts/backfill_followers.py` 写。 |
| monitor | verdicts | 301481 | 普通 | 逐帖检测结果，一条帖×一条判据一行，**可覆盖**（同一帖同一判据重跑会更新而不是追加）。`save_verdict` 写。 |
| monitor | watched | 7696 | 普通 | 关注队列：哪些帖要定期回访攒热度点。热帖和检测命中的帖自动进。 |
| monitor | watchwords | 554 | 普通 | （未登记） |
| whistle | 20261116 | 1017 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261117 | 3099 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261118 | 1771 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261119 | 3863 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261120 | 3791 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261121 | 19942 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261122 | 38448 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261123 | 29476 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261124 | 21907 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261125 | 24042 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261126 | 20451 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261127 | 22544 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261128 | 22998 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261129 | 29478 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261130 | 28272 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261201 | 28136 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261202 | 27446 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261203 | 25130 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261204 | 26351 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261205 | 2565 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261206 | 15393 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261207 | 18943 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261208 | 16106 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261209 | 17910 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261210 | 12670 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261211 | 21654 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261212 | 25066 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261213 | 25090 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261214 | 27940 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261215 | 22170 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261216 | 18662 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261217 | 25895 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261218 | 27435 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261219 | 22594 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261220 | 13594 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| whistle | 20261221 | 16290 | 普通 | 狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。** |
| rumor | 20261116 | 347 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261117 | 1081 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261118 | 596 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261119 | 1326 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261120 | 1282 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261121 | 6820 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261122 | 13118 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261123 | 10029 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261124 | 7411 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261125 | 8132 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261126 | 7084 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261127 | 7749 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261128 | 7780 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261129 | 9978 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261130 | 9574 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261201 | 9556 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261202 | 9280 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261203 | 8497 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261204 | 8906 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261205 | 862 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261206 | 5192 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261207 | 6389 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261208 | 5437 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261209 | 6037 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261210 | 4271 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261211 | 7305 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261212 | 8461 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261213 | 8472 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261214 | 9430 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261215 | 7488 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261216 | 8241 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261217 | 8749 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261218 | 9261 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261219 | 7638 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261220 | 5160 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | 20261221 | 10329 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | cursors | 0 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | obs | 0 | 时序 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | opinion | 0 | 时序 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | post_stats | 0 | 时序 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | posts | 0 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | runs | 0 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | seeds | 0 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| rumor | verdicts | 0 | 普通 | 谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。 |
| spam | 20261116 | 12 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261117 | 82 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261118 | 17 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261119 | 115 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261120 | 55 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261121 | 518 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261122 | 906 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261123 | 611 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261124 | 326 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261125 | 354 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261126 | 333 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261127 | 346 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261128 | 342 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261129 | 456 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261130 | 480 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261201 | 394 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261202 | 394 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261203 | 361 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261204 | 727 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261205 | 123 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261206 | 376 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261207 | 448 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261208 | 410 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261209 | 402 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261210 | 286 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261211 | 522 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261212 | 634 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261213 | 652 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261214 | 700 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261215 | 589 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261216 | 670 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261217 | 704 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261218 | 696 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261219 | 640 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261220 | 408 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | 20261221 | 888 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | cursors | 0 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | obs | 0 | 时序 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | opinion | 0 | 时序 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | post_stats | 0 | 时序 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | posts | 0 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | runs | 0 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | seeds | 0 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |
| spam | verdicts | 0 | 普通 | 水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。 |

> `system.buckets.*` / `system.views` 是 MongoDB 给时序集合自动建的内部集合，不要直接读写。

## 怎么读这份数据（九个坑）

| # | 坑 | 正确读法 |
|---|---|---|
| 1 | **时区** | `obs` / `post_stats` 是时序集合，`at` 按 UTC 存 —— 显示要 +8 小时。其余集合的 `at` 是 unix 时间戳（float），配套的 `at_iso` 才是可读本地时间。 |
| 2 | **缺失 ≠ 0** | `verified_type` / `followers` / `n_reposters` 采不到时**字段不存在**，不是 0；`followers=0` 是「0 粉」，缺失是「没采到」。`target_share = -1` 是「测不了」，不是「很分散」。 |
| 3 | **两种 mid** | `mid` 为 `__topic__女司机` 的行是**议题级结论**，不是真帖 —— 按 mid 回查 posts 会查不到。 |
| 4 | **detail 两种类型** | 新记录是 dict，迁移进来的旧记录是 **JSON 字符串**。读之前先 `isinstance(detail, dict)`，否则静默取到空。 |
| 5 | **谁去重** | `verdicts` 按指纹**覆盖**（同一帖同一判据只留最新）；`{线}.{日}` 也按指纹覆盖（不命中的也存）；`obs` / `post_stats` **不去重** —— 时间线就是靠多点连出来的。 |
| 6 | **抽样深度** | `post_stats.n_reposters` 来自转发链前 N 页。**只在 `repost_pages` 相同的两个点之间可比**，1 页→2 页会让数字凭空翻倍。 |
| 7 | **采集门槛** | `SEARCH_MIN_LIKES` 会挡掉低赞帖：`posts` 里没有它们，`obs.n_posts` 也不含。门槛改过之后曲线会台阶式跳变 —— 对照 `obs.search_likes_min`。 |
| 8 | **正文是截断的** | `posts.text` 截到 300 字且**保留 HTML 标签**，`&quot;` 这类实体也没解。当证据引用前先剥标签。 |
| 9 | **when_ts = 0** | 表示时间解析失败，不是 1970 年。这类帖的 `when_iso` 是空串。 |

### 自查

```bash
bash mongo.sh dbs                          # 库/集合/条数/时间跨度
bash mongo.sh hits                         # 各线每天：条数 / 命中几条
bash mongo.sh series 女司机                 # 议题级时间线（obs）
bash mongo.sh post 5311164159625869        # 单帖热度时间线（post_stats）
bash mongo.sh evidence whistle 女司机        # 结论能点回原文吗
bash mongo.sh watch                        # 回访队列
python -m scripts.mongo_schema --check     # 有字段没登记就报错
```

## monitor.campaigns

战役台账：`(靶子, 叙事簇)` 跨天累积。账号是消耗品、战役才是资产 —— 对方每年换一批号，但「打谁、讲哪版」换不掉。`src/campaign.py` 写，`scripts/campaign_watch.py` 与 monitor 第 ⑤ 段共用 `scan_ledger()`。

共 200 条，抽样 200 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `bot_share` | float | 200/200 | 已知搬运号（media_bot 名单）占比 | 0.0 |
| `days` | array | 200/200 | 出现过的日期列表（跨天累积，用于判「复现」） | 11-16 |
| `first_seen` | float | 200/200 | 首次入账的 unix 时间 | 1795409145.2668154 |
| `is_new` | bool | 200/200 | 本轮是否为新战役（台账里没匹配上） | False |
| `kid` | str | 200/200 | 战役 id（16 位 hash，首次出现时生成） | cf5b780c46e4a3aa |
| `last_seen` | float | 200/200 | 最近一次入账的 unix 时间 | 1795607842.926298 |
| `low_fan_share` | float | 200/200 | 低粉（<100 粉且核验过）账号占比 | 0.457 |
| `match` | float | 200/200 | 与台账匹配的包含率（≥0.5 认为同一战役；新战役为 0） | 1.0 |
| `media_share` | float | 200/200 | 官媒/机构号（核验为 media）占比；有它说明是新闻扩散 | 0.0 |
| `n_new_uids` | int | 200/200 | 本轮回第一次出现的账号数（轮换制的直接证据） | 0 |
| `n_posts` | int | 200/200 | 本轮窗口内该叙事命中多少帖 | 50 |
| `n_uids` | int | 200/200 | 这些帖涉及多少个账号 | 49 |
| `new_uids` | array | 200/200 | 本轮回第一次出现的账号 id 列表 |  |
| `sample` | str | 200/200 | 代表句（组内最长那条，前 120 字） | 刷到个又好笑又暖心的。先是一个日本男的发，说怎么有女生在电车里公然看… |
| `shingles` | array | 200/200 | 代表句的 4-gram 列表，用于和台账匹配（不存原文全文） | app， |
| `target` | str | 200/200 | 靶子实体（议题词表命中，取帖内最先出现的那个） | 男同 |
| `uid_jaccard` | float | 200/200 | 相邻两次出现之间账号集合的平均 Jaccard（-1 = 只有一天） | 0.0 |
| `uids` | array | 200/200 | 累计见过的账号 id（跨轮累积） | 1052487392 |
| `verbatim_share` | float | 200/200 | 与代表句几乎逐字相同（4-gram 包含率 ≥0.85）的占比 | 0.1 |

## monitor.card_cursors

出卡游标：每个词/议题的水位线（上一次出卡的最大发布时间），新卡只统计水位线之后的帖；连续 7 天无新增才出「无新增」台账（2026-12-01）

共 714 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `last_card_at` | float | 300/300 | 上一张卡的出卡时刻（处理时间） | 1796753174.2027051 |
| `last_day` | str | 300/300 | 上一张卡的检测日 |  |
| `last_max_pub` | float | 300/300 | 水位线：已出过卡的样本里最大的发布时间（epoch 秒） | 1796753092.0 |
| `last_n` | int | 300/300 | 上一张卡的样本条数 | 22 |
| `last_n_known` | int | 300/300 | 其中有发布时间的条数（缺失≠0） | 22 |
| `last_path` | str | 300/300 | 上一张卡的文件路径 |  |
| `last_pub_hi` | float | 300/300 | 上一张卡样本的最晚发布时间 | 1796753092.0 |
| `last_pub_lo` | float | 300/300 | 上一张卡样本的最早发布时间 | 1796625398.0 |
| `n_cards` | int | 300/300 | 累计出卡次数 | 2 |

## monitor.card_outcomes

（未登记）

共 1 条，抽样 1 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 1/1 | 回填时刻（naive UTC） | 1795669431.7871475 |
| `card` | str | 1/1 | 卡片标识（kind:subject 形式） | subject:彩礼-spam |
| `comments` | object | 1/1 | 评论数快照。 | {'base': 0, 'now': 1, 'd': 1} |
| `hot_hit` | bool | 1/1 | 这些 mid 里有没有上过热搜 | False |
| `hours` | float | 1/1 | 观测窗口（小时） | 24.0 |
| `kind` | str | 1/1 | 卡片类型（subject/buzz/claim/...） | subject |
| `likes` | object | 1/1 | 点赞数快照。 | {'base': 0, 'now': 0, 'd': 0} |
| `n_mids` | int | 1/1 | 本次回填用到的 mid 数 | 1 |
| `reposts` | object | 1/1 | 抓这条帖时的转发数快照。 | {'base': 0, 'now': 0, 'd': 0} |
| `comments.base` | int | 1/1 | 基线评论数 | 0 |
| `comments.d` | int | 1/1 | 增量 | 1 |
| `comments.now` | int | 1/1 | 当前评论数 | 1 |
| `likes.base` | int | 1/1 | 基线点赞数 | 0 |
| `likes.d` | int | 1/1 | 增量 | 0 |
| `likes.now` | int | 1/1 | 当前点赞数 | 0 |
| `reposts.base` | int | 1/1 | 基线转发数 | 0 |
| `reposts.d` | int | 1/1 | 增量（now − base） | 0 |
| `reposts.now` | int | 1/1 | 当前转发数 | 0 |

## monitor.card_recheck_queue

（未登记）

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## monitor.cardid_cards

（未登记）

共 497 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `filled_at` | bool | 207/300 | 是否已经跑过画像补全（补全流程写回） | True |
| `kind` | str | 300/300 | 卡片类型（subject/buzz/claim 等） | subject |
| `missing_after` | array | 21/300 | 补全后仍缺画像的账号 uid 列表 |  |
| `path` | str | 273/300 | 卡片 Markdown 文件路径 | article\evidence\20261209\spam\sub… |
| `rebuild` | array\|str | 189/300 | 补画像后重建这张卡要跑的命令（可选） | bash |
| `reposters` | array | 192/300 | 补画像时从转发链补充的账号 uid 列表（可选） | 5866328536 |
| `saved_at` | str | 300/300 | 记录保存时间（本地时间字符串，排错用） | 2026-12-21 00:42:11 |
| `subject` | str | 300/300 | 卡片对象名（议题/词条/说法等） | 卫生巾 |
| `uid` | str | 300/300 | 卡片身份证：sha1(kind\|subject)[:12]，同一卡型同一对象永远不变 | 656952f174cd |
| `uids` | array | 300/300 | 这张卡证据涉及的账号 uid 列表 | 7879777107 |

## monitor.cascade_slots

（未登记）

共 1825 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `first` | float | 300/300 | 开始跟踪的时刻（epoch 秒） | 1796309121.6200924 |
| `last` | float | 300/300 | 最近一次成功采样的时刻（epoch 秒） | 1796375086.9647007 |
| `n` | int | 300/300 | 已经采到几个点（决定下次间隔，>24 退役） | 25 |
| `next_due` | float | 300/300 | 下次必采的时刻（epoch 秒；0 = 已退役）。到点的帖在 _due 里排最前 | 0.0 |

## monitor.causal_fams

解释族跨卡累积池：一张卡只抓 1 页、族要出现 ≥2 次才列，所以把每次算出的族累加到这里，第二张卡就能看到「累计」（零额外请求）

共 5909 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `approx` | bool | 298/300 | true = 该行时间是「我们首见它」的时刻（发布时刻读不出来时的兜底） | False |
| `c` | int | 1/300 | 评论票（支持/反驳/追问合计） | 7 |
| `day` | str | 300/300 | 本次出卡日 |  |
| `example` | str | 300/300 | 示例原句（≤80 字） |  |
| `fam` | str | 300/300 | 归一化的解释短语 | 远程失联被推上热搜 |
| `first` | datetime\|float | 294/300 | 最早出现时间（发布时间，UTC） | datetime.datetime(2026, 12, 5, 13,… |
| `last` | datetime\|float | 294/300 | 最近出现时间 | datetime.datetime(2026, 12, 5, 13,… |
| `n` | int | 300/300 | 累计出现次数 | 33 |
| `word` | str | 300/300 | 词条 | 小米充电桩故障售后难 |

## monitor.comment_probe

评论区观测的每帖摘要：抓了几条、几个号、控评组、零赞占比、粉丝中位。`scripts/comment_probe.py` 每轮写一条，供卡片与查询直接用

共 8450 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | datetime | 300/300 | 抓取时刻（naive UTC，读出 +8 小时） | datetime.datetime(2026, 11, 26, 20… |
| `dup_groups` | array | 300/300 | 控评组明细：text / n_uids / n / span_min / likes_max / uids |  |
| `fans_median` | float | 300/300 | 评论者粉丝中位（只算已知的） | 78.0 |
| `fans_unknown` | int | 300/300 | 粉丝数缺失的评论条数（缺失≠0 粉，R7） | 1 |
| `mid` | str | 300/300 | 被观测的帖（原帖 mid） | 5369560917349354 |
| `n` | int | 300/300 | 本轮抓到多少条评论（只取前排 1~2 页） | 18 |
| `n_dup` | int | 300/300 | 控评组个数（同一句 + ≥3 个号 + 10 分钟内） | 0 |
| `n_uids` | int | 300/300 | 这些评论来自多少个不同账号 | 16 |
| `post_comments` | int | 300/300 | 原帖当时的评论数 | 1820 |
| `post_likes` | int | 300/300 | 原帖当时的点赞数 | 3227 |
| `profiles` | object | 296/300 | 评论者画像汇总（只核控评组 + 高赞号，每帖 6 个）；键见下表 | {'n_prof': 4, 'n_tried': 4, 'n_det… |
| `src` | str | 296/300 | 这条观测的来源（anchor=案卷锚点帖 / domain=三域 / hot=热搜 / topic=议题），锚点优先：有组织评论最可能出现在被判定过的那条原帖底下 | hot |
| `words` | array | 300/300 | 所属热搜词条（hot_posts 的 words） |  |
| `zero_like_share` | float | 300/300 | 零赞评论占比（前排没人点赞 = 不自然） | 1.0 |
| `dup_groups[].likes_max` | int | 5/300 | 这几条评论里的最高点赞 | 0 |
| `dup_groups[].n` | int | 5/300 | 这句话出现了几条 | 3 |
| `dup_groups[].n_uids` | int | 5/300 | 发这句话的不同账号数（≥3 才算控评组） | 3 |
| `dup_groups[].span_min` | float | 5/300 | 这几条评论的时间跨度（分钟，>10 分钟不判控评） | 3.3 |
| `dup_groups[].text` | str | 5/300 | 同一句话的正文（判重复用） | imgalttitlesrc |
| `dup_groups[].uids` | array | 5/300 | 发这句话的账号列表 | 7758091451 |
| `profiles.ages` | object | 296/300 | 画像子字段（见相邻条目）；值是动态键，用通配匹配 | {'未知': 4} |
| `profiles.default_avatar` | int | 296/300 | 画像子字段（见相邻条目）；值是动态键，用通配匹配 | 0 |
| `profiles.fans_median` | int | 296/300 | 画像子字段（见相邻条目）；值是动态键，用通配匹配 | 211 |
| `profiles.female_share` | float | 296/300 | 画像子字段（见相邻条目）；值是动态键，用通配匹配 | 1.0 |
| `profiles.ip_top` | array | 296/300 | 画像子字段（见相邻条目）；值是动态键，用通配匹配 | ['河北', 1] |
| `profiles.n_det` | int | 296/300 | 画像子字段（见相邻条目）；值是动态键，用通配匹配 | 4 |
| `profiles.n_prof` | int | 296/300 | 画像子字段（见相邻条目）；值是动态键，用通配匹配 | 4 |
| `profiles.n_tried` | int | 296/300 | 画像子字段（见相邻条目）；值是动态键，用通配匹配 | 4 |
| `profiles.reg_day_top` | array | 296/300 | 画像子字段（见相邻条目）；值是动态键，用通配匹配 | ['2017-07-16', 1] |
| `profiles.ages.19-24` | int | 83/300 | 年龄段键（19-24/25-29/30-34/35-39/40+/≤18/未知）的计数 | 1 |
| `profiles.ages.25-29` | int | 86/300 | 年龄段键（19-24/25-29/30-34/35-39/40+/≤18/未知）的计数 | 1 |
| `profiles.ages.30-34` | int | 55/300 | 年龄段键（19-24/25-29/30-34/35-39/40+/≤18/未知）的计数 | 1 |
| `profiles.ages.35-39` | int | 57/300 | 年龄段键（19-24/25-29/30-34/35-39/40+/≤18/未知）的计数 | 1 |
| `profiles.ages.40+` | int | 60/300 | 年龄段键（19-24/25-29/30-34/35-39/40+/≤18/未知）的计数 | 1 |
| `profiles.ages.≤18` | int | 48/300 | 年龄段键（19-24/25-29/30-34/35-39/40+/≤18/未知）的计数 | 1 |
| `profiles.ages.未知` | int | 276/300 | 年龄段键（19-24/25-29/30-34/35-39/40+/≤18/未知）的计数 | 4 |

## monitor.comments

评论区采样：按分钟级靠近「刚发出来、评论在涨」的帖，存评论原文（协同检测的原料）

共 295390 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | datetime | 300/300 | 评论发布时刻（UTC 存储；接口给 epoch 秒，这里转成 datetime） | datetime.datetime(2026, 11, 25, 4,… |
| `cid` | str | 300/300 | 评论 id（去重键之一，与 mid 组成 upsert 条件） | 5369121655229901 |
| `fans` | int | 300/300 | 评论者粉丝数（接口有时给字符串，统一转 int） | 151 |
| `fetched_at` | datetime | 300/300 | 我们抓到它的时刻 —— 与 at 的差就是「晚了多久才看见这条评论」 | datetime.datetime(2026, 11, 25, 10… |
| `likes` | int | 300/300 | 评论的赞数 | 0 |
| `mid` | str | 300/300 | 被采的帖（原帖 mid） | 5368843086336209 |
| `name` | str | 300/300 | 评论者昵称 | -阿加斯拉- |
| `text` | str | 300/300 | 评论原文（保留 HTML 里的表情标签，另存 norm 前先剥） | 6 |
| `text_rev` | int | 45/300 | 清洗版本（1=首次回填、2=换成 HTMLParser 后重清洗）。 | 2 |
| `topic` | str | 300/300 | 所属议题（事件词则是「事件·xx」） | 宠物动保 |
| `uid` | str | 300/300 | 评论者 uid | 2802007612 |

## monitor.counters

全局自增计数（run id 之类）。

共 1 条，抽样 1 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `n` | int | 1/1 | 自增计数器的当前值（`start_run()` 每轮 +1）。 | 2632 |

## monitor.cursors

每议题的增量游标（跑到第几轮、上次看到的 mid/页码）。

共 402 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `last_at` | float | 300/300 | 上次更新的 unix 时间戳。 | 1797853124.5180154 |
| `last_mid` | str | 300/300 | 上一轮见到的最后一条 mid，用来续抓。 |  |
| `last_page` | int | 300/300 | 上一轮翻到第几页。 | 0 |
| `note` | str | 300/300 | 备注（比如暂停原因）。 |  |
| `rounds` | int | 300/300 | 这个议题跑过多少轮。 | 744 |
| `topic` | str | 300/300 | 议题名（一个议题一个游标）。 | 彩礼 |

## monitor.debunk_items

官方辟谣条目：由 scripts.debunk_scan 从 #联合辟谣# 日汇总拆出，用于和热搜说法配对

共 66 条，抽样 66 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | str | 66/66 | 写入时间（ISO，东八区） | 2026-12-02T21:46:32+08:00 |
| `day` | str | 66/66 | 解析当时的话题日（YYYYMMDD） |  |
| `mid` | str | 66/66 | 来源汇总帖 mid | 5370882663121733 |
| `name` | str | 66/66 | 来源账号名（天津辟谣/全国网络辟谣…） | 天津辟谣 |
| `text` | str | 66/66 | 辟谣条目正文（从官方日汇总里拆出的一句话） | 11月27日，兰州大学发布严正声明称，近期部分机构或个人，以“兰州大… |
| `when_ts` | float | 66/66 | 来源帖发布时间（epoch 秒） | 1796001676.0 |

## monitor.demog_cache

号画像缓存（原来是一个 9.4 MB 的 `data/vet/demog.json`，2026-12-11 迁到库里）：键 `d:<uid>` 存属性明细（性别/生日/属地/注册日）、`p:<uid>` 存领域画像。换成集合的理由：多进程同时补画像时整份读-整份写会互相抹掉（同 `accounts.json` 那类 bug），而且没法按 uid 查/按时间清。`src/evidence/demog_store.py` 读写，`scripts/migrate_demog.py` 做迁移。

共 83268 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 300/300 | 写入时刻（unix 秒）。 | 1795603715.7463782 |
| `v` | object | 300/300 | 缓存值：`d:` 键存 detail() 的返回、`p:` 键存 profile() 的返回；子字段见下面 `v.*`（两套键的并集，读侧一律 `dict.get`）。 | {'uid': '1997735473', 'ok': True, … |
| `v.age` | NoneType\|int | 176/300 | 按生日算的年龄。 | 28 |
| `v.age_days` | int | 235/300 | 生日距今天数（用来判断「生日字段是不是乱填的」）。 | 1767 |
| `v.at` | float | 300/300 | 这条缓存自身的抓取时刻（与顶层 `at` 同源，兼容旧格式）。 | 1795603715.7463782 |
| `v.birthday` | str | 300/300 | 生日（detail 页给的原样字符串）。 | 1998-05-03 金牛座 |
| `v.created_at` | str | 235/300 | 注册时间戳（detail 页给的原值）。 | 2022-01-23 21:12:01 |
| `v.ip` | str | 300/300 | 属地。 | 安徽 |
| `v.ok` | bool | 300/300 | 这次抓取成不成功。`False` 是「问了但没拿到」（权限/删号/接口变了），不是「这个号没有属性」。 | True |
| `v.reg_day` | str | 300/300 | 注册日。 | 2011-02-28 |
| `v.uid` | str | 300/300 | 号 uid（与 `_id` 的后半段相同，留着方便整条读）。 | 1997735473 |

## monitor.diffusion_edges

（未登记）

共 3178 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 300/300 | 转发时刻（发布时间，不是抓取时刻） | 1795610398.0 |
| `claim` | str | 300/300 | 这条边所属的说法（claim 卡写入时记） | 1cfd9448c3ea |
| `fans` | int | 300/300 | 转发者粉丝数 | 166 |
| `first_seen` | float | 300/300 | 首次入库时刻 | 1795633720.0155373 |
| `gender` | str | 300/300 | 转发者性别（m/f，来源 container/getIndex） | m |
| `name` | str | 300/300 | 转发者昵称 | 韭菜消费之路 |
| `seed_mid` | str | 300/300 | 种子帖 mid（这条边属于哪条转发链） | 5369238640135615 |
| `text` | str | 300/300 | 转发时写的话（纯转发为空） | 所以要加关税啊<span class="url-icon"><img… |
| `uid` | str | 300/300 | 转发者 uid | 5817726136 |

## monitor.dup_vet

同稿核验留痕：每个议题每轮的同稿组 + 主页核验结论（matrix/batch/ambient/copy）

共 869 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 300/300 | 这一轮核验的时刻（UTC） | 1795533034.008487 |
| `groups` | array | 300/300 | 组明细数组（见下） | {'key': '', 'n_uids': 2, 'verdict'… |
| `hours` | float | 300/300 | 回看窗口（小时） | 24.0 |
| `n_bad` | int | 300/300 | 被判成 matrix / batch 的组数 | 1 |
| `n_groups` | int | 300/300 | 同稿组总数（≥min_uids 个号的才进） | 6 |
| `topic` | str | 300/300 | 议题名 | 彩礼 |
| `groups[].key` | str | 300/300 | 组的身份键（组内 uid 排序拼接，用作证据卡 identity） |  |
| `groups[].kinds` | array | 300/300 | 主页核验结论分布（media_bot / media / normal / suspect 计数） | normal |
| `groups[].mids` | array | 300/300 | 组内帖子 mid（点回原文核对用） |  |
| `groups[].n_uids` | int | 300/300 | 组里有多少个不同账号 | 2 |
| `groups[].text` | str | 300/300 | 组内代表句（前 80 字） | 【男人一个人过日子比婚后生活轻松?赞同吗？】网友：家里那位发表言论，… |
| `groups[].verdict` | str | 300/300 | 该组结论（matrix / batch / ambient / copy） | batch |

## monitor.early_candidates

早期待核雷达候选：非热搜采集窗口内新颖、但尚未进入热榜/监测词的对象；按词聚合、同一批帖重叠聚簇，只用于排序，不下谣言结论。`scripts/early_watch.py` 写。

共 7 条，抽样 7 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `alert_day` | NoneType | 7/7 | 最近一次发出告警的日期 YYYYMMDD；未告警为空 |  |
| `background_s` | float | 7/7 | 本轮背景窗口秒数 | 21600.0 |
| `bg` | int | 7/7 | 背景窗口（去重后）该词出现帖数 | 0 |
| `day` | str | 7/7 | 候选生成日 YYYYMMDD（CST） | 20261221 |
| `first_pub` | float | 7/7 | 该词最早出现帖的发布时间（unix），读不出时为 0 | 1797808571.0 |
| `first_seen` | float | 7/7 | 最早一次在采集窗口里见到该词的抓取时刻（unix） | 1797851394.9196465 |
| `generated_at` | float | 7/7 | 最近一轮生成时刻（unix） | 1797854989.0715823 |
| `hot_first_ts` | NoneType | 7/7 | 该词最近一次进入热榜的首见时刻（unix，可空） |  |
| `last_seen` | float | 7/7 | 最近一次见到该词的抓取时刻（unix） | 1797851394.9196465 |
| `members` | array | 7/7 | 同簇词列表（同一批帖重叠 ≥80% 聚类） | Dan |
| `n` | int | 7/7 | 窗口内该词代表簇的帖数 | 10 |
| `n_members` | int | 7/7 | 同簇词数量 | 6 |
| `novelty` | float | 7/7 | 新颖度（窗口/背景的极值归一化，0~1） | 1.0 |
| `report_path` | NoneType | 7/7 | 告警报告相对路径（仅 alerted 时） |  |
| `rounds` | int | 7/7 | 累计看到并写入该候选的轮数 | 3 |
| `samples` | array | 7/7 | 最多 3 条样例帖（按窗口内抓取时刻排序） | {'mid': '5378461332146461', 'uid':… |
| `score` | float | 7/7 | 排序分数：novelty × min(uids,20) × (1 + min(n,20)/20) | 15.0 |
| `sources` | object | 7/7 | 采集来源分布 `{来源: 帖数}`（nonhot_account/nonhot_word/nonhot_hashtag） | {'nonhot_word': 10} |
| `status` | str | 7/7 | watch/alerted；只有 alert 模式命中且未被每日名额挡住才为 alerted | watch |
| `term` | str | 7/7 | 候选代表词 | 美国得克萨斯州 |
| `topics` | object | 7/7 | 所属议题分布 `{议题: 帖数}`；空字符串为未归类 | {'Starbase': 10} |
| `uids` | int | 7/7 | 窗口内该词代表簇的账号数 | 10 |
| `verification` | object | 1/7 | 最近一次 L2 核验摘要（`scripts/early_verify.py` 写） | {'status': 'unverified', 'status_l… |
| `window_s` | float | 7/7 | 本轮窗口秒数 | 3600.0 |
| `samples[].fetched_at` | float | 7/7 | 抓取时刻（unix） | 1797851394.9196465 |
| `samples[].mid` | str | 7/7 | 帖子 mid | 5378461332146461 |
| `samples[].name` | str | 7/7 | 作者昵称 | 财经大V频道 |
| `samples[].pub_ts` | float | 7/7 | 发布时间（unix） | 1797808571.0 |
| `samples[].src` | str | 7/7 | 采集来源 | nonhot_word |
| `samples[].text` | str | 7/7 | 正文（截 280 字） | 【#SpaceX星舰第16次试飞##SpaceX星舰发射前紧急叫停#… |
| `samples[].topic` | str | 7/7 | 对应议题（可空） | Starbase |
| `samples[].uid` | str | 7/7 | 作者 uid | 6112795249 |
| `sources.nonhot_account` | int | 1/7 | 某来源的帖数 | 2 |
| `sources.nonhot_word` | int | 7/7 | 某来源的帖数 | 10 |
| `topics.` | int | 1/7 | 某议题的帖数 | 2 |
| `topics.CES` | int | 2/7 | 某议题的帖数 | 3 |
| `topics.CavalleriaToscana代言人于适` | int | 1/7 | 某议题的帖数 | 7 |
| `topics.Starbase` | int | 1/7 | 某议题的帖数 | 10 |
| `topics.TCL` | int | 1/7 | 某议题的帖数 | 6 |
| `topics.TOP30` | int | 1/7 | 某议题的帖数 | 10 |
| `topics.Token` | int | 1/7 | 某议题的帖数 | 1 |
| `verification.checked_at` | float | 1/7 | 最近核验时刻（unix） | 1797859501.1118953 |
| `verification.claim_score` | float | 1/7 | 断言核查价值分 | 0.45 |
| `verification.claim_text` | str | 1/7 | 核验单抽出的具体断言 | 【  】想要再次看到 SpaceX 星舰升空，至少还得再等一天。  … |
| `verification.evidence_url` | str | 1/7 | 人工结论的证据链接 | https://www.ithome.com/1/044/844.h… |
| `verification.report_path` | str | 1/7 | 核验单相对路径 | article/evidence/20261221/claim/ea… |
| `verification.status` | str | 1/7 | refuted/conflicting/unverified/uncheckable | unverified |
| `verification.status_label` | str | 1/7 | 证据档位中文标签 | 未获证据（还没查出来，不能写成谣言） |
| `verification.verdict` | str | 1/7 | 人工结论 confirmed/refuted/conflicting/unresolved/uncheckable（空=未记录） | refuted |
| `verification.verdict_at` | float | 1/7 | 人工结论记录时刻（unix） | 1797859501.1128988 |
| `verification.verdict_label` | str | 1/7 | 人工结论中文标签 | 不实 |
| `verification.verdict_note` | str | 1/7 | 人工结论说明 | 依据 |
| `verification.verifier` | str | 1/7 | 核验人 | 人工 |

## monitor.early_runs

早期待核雷达的每轮运行记录（窗口/背景帖数、过滤原因、候选与预警统计）。`scripts/early_watch.py` 写。

共 21 条，抽样 21 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `alert_terms` | array | 21/21 | 本轮实际发出告警的代表词列表 |  |
| `alerted_today` | int | 21/21 | 本轮结束后当天累计告警数 | 0 |
| `alerts` | int | 21/21 | 本轮实际发出的告警数 | 0 |
| `background_s` | float | 21/21 | 背景窗口秒数 | 21600.0 |
| `clusters` | int | 21/21 | 最终簇数 | 2 |
| `day` | str | 21/21 | 运行日 YYYYMMDD（CST） | 20261221 |
| `deferred` | array | 21/21 | 因每日名额/已告警而暂缓的候选词列表 |  |
| `docs_background` | int | 21/21 | 背景窗口内帖子数 | 635 |
| `docs_total` | int | 21/21 | window+background 去重后的帖子数 | 751 |
| `docs_window` | int | 21/21 | 窗口内帖子数 | 116 |
| `dropped` | object | 21/21 | 过滤原因计数 `{原因: 数量}` | {'term_filter': 15, 'on_board': 7} |
| `eligible` | int | 21/21 | 达到 alert_score_min 的候选簇数 | 1 |
| `generated_at` | float | 21/21 | 运行时刻（unix） | 1797854670.0716267 |
| `kept_terms` | int | 21/21 | 通过榜单/词形过滤后的词数 | 7 |
| `max_score` | float | 21/21 | 本轮最高候选分数 | 15.0 |
| `mode` | str | 21/21 | shadow/alert | shadow |
| `novel` | int | 21/21 | 新颖度过滤后词数 | 29 |
| `terms_background` | int | 21/21 | 背景窗口抽出的候选词数 | 5375 |
| `terms_window` | int | 21/21 | 窗口内抽出的候选词数 | 1282 |
| `window_s` | float | 21/21 | 窗口秒数 | 3600.0 |
| `write` | bool | 21/21 | 是否写库（true 表示非 dry） | True |
| `dropped.on_board` | int | 21/21 | 某过滤原因的计数（on_board/term_filter） | 7 |
| `dropped.term_filter` | int | 21/21 | 某过滤原因的计数（on_board/term_filter） | 15 |

## monitor.early_verifications

早期待核线索的 L2 核验单：抽出的具体断言、本地/现场证据、可执行核查动作与人工结论记录；`scripts/early_verify.py` 写。这是证据档位，不是自动谣言判定。

共 2 条，抽样 2 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `checkable` | bool | 2/2 | 是否抽到了可检验的事实断言 | True |
| `checked_at` | float | 2/2 | 核验时刻（unix） | 1797859501.1118953 |
| `claim_predicates` | array | 2/2 | 可核查谓词列表 |  |
| `claim_score` | float | 2/2 | claimspot 核查价值分（0~1） | 0.45 |
| `claim_subject` | str | 2/2 | 断言主体 | SpaceX星舰发射前紧急叫停 |
| `claim_text` | str | 2/2 | 抽出的具体断言 | 【  】想要再次看到 SpaceX 星舰升空，至少还得再等一天。  … |
| `claim_why` | array | 2/2 | claimspot 打分理由列表 | 含具体数值 |
| `day` | str | 2/2 | 报告日期 YYYYMMDD（CST） | 20261221 |
| `evidence` | array | 2/2 | 结构化证据列表 |  |
| `evidence_url` | str | 2/2 | 人工结论的证据链接 | https://www.ithome.com/1/044/844.h… |
| `fact_hits` | array | 2/2 | 本地事实库命中条目 |  |
| `live_error` | str | 2/2 | 现场检索失败原因（不把失败写成 0 条） |  |
| `live_hits` | array | 2/2 | 现场搜到的辟谣/否定帖 |  |
| `live_status` | str | 2/2 | not_run/ok/failed | ok |
| `notes_count` | int | 2/2 | 附注转成事实的条数 | 0 |
| `notes_error` | str | 2/2 | #微博附注# 查询失败原因 |  |
| `notes_status` | str | 2/2 | not_run/ok/failed | not_run |
| `queries` | array | 2/2 | 可用于现场检索的查询式 | SpaceX星舰发射前紧急叫停 辟谣 |
| `referents` | array | 2/2 | 可检验指称（金额/日期/机构等） | {'kind': '日期', 'text': '12 月 20 日'… |
| `report_path` | str | 2/2 | 核验报告相对路径 article/evidence/<day>/claim/early-verify-<term>.md | article/evidence/20261221/claim/ea… |
| `samples` | array | 2/2 | 用于核验的样例帖（最多 3 条） | {'mid': '5378461332146461', 'name'… |
| `status` | str | 2/2 | refuted/conflicting/unverified/uncheckable | unverified |
| `status_label` | str | 2/2 | 证据档位中文标签 | 未获证据（还没查出来，不能写成谣言） |
| `term` | str | 2/2 | 候选代表词 | 美国得克萨斯州 |
| `todo` | array | 2/2 | 可执行的下一步核查动作 | 日期逐个落地：12 月 20 日、12 月 21 日、12 月 22… |
| `verdict` | str | 2/2 | 人工结论 confirmed/refuted/conflicting/unresolved/uncheckable（空=未记录） | refuted |
| `verdict_at` | float\|int | 1/2 | 人工结论记录时刻（unix） | 1797859501.1128988 |
| `verdict_label` | str | 2/2 | 人工结论中文标签 | 不实 |
| `verdict_note` | str | 2/2 | 人工结论说明 | 依据 |
| `verifier` | str | 2/2 | 核验人 | 人工 |
| `referents[].how` | str | 1/2 | 怎么查这条指称 | 查当日该主体行程、发布记录、官方通报，看时间点对不对得上 |
| `referents[].kind` | str | 1/2 | 指称类型 | 日期 |
| `referents[].text` | str | 1/2 | 指称原文 | 12 月 20 日 |
| `samples[].mid` | str | 2/2 | 帖子 mid | 5378461332146461 |
| `samples[].name` | str | 2/2 | 作者昵称 | 财经大V频道 |
| `samples[].pub_ts` | float | 2/2 | 发布时间（unix） | 1797808571.0 |
| `samples[].text` | str | 2/2 | 正文（截 280 字） | 【#SpaceX星舰第16次试飞##SpaceX星舰发射前紧急叫停#… |
| `samples[].url` | str | 2/2 | 原帖链接 | https://m.weibo.cn/detail/53784613… |

## monitor.event_ids

事件 ID：同一「实体 + 动作」在 72 小时内算同一轮（`e:<sha1>`）。存在理由：一件事会被切成几百个热搜词条（梁杰财一案 7 天 267 个词条），按词条统计读者看到的是十几件不相干的事，这一层把说法压回事件（2026-12-10）

共 3413 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `act` | str | 300/300 | 动作（`src/eventid.ACTIONS` 词表，按严重度取主作用）。 | 其它 |
| `entity` | str | 300/300 | 实体（目前来自榜单标签剥出的主体，`src/subject_extract.py`）。 | 骆驼王者铠甲系列 |
| `examples` | array | 300/300 | 示例正文（≤80 字，最多 3 条）。 | 𝟐𝟖𝟒💰骆驼王者凯甲𝐢𝐜𝐨𝐧三合一#骆驼王者铠甲系列##骆驼冲锋衣#… |
| `first_at` | float | 300/300 | 这一轮最早的发布时间（unix）。 | 1796704407.0 |
| `last_act_dt` | datetime | 300/300 | TTL 锚点（BSON UTC 日期）：每续一轮就推到当前时刻；`ttl_last_act` 索引 30 天过期 —— 过期的是「30 天没再出现的轮次」，不是老事件本身（2026-12-10 建）。 | datetime.datetime(2026, 12, 8, 4, … |
| `last_at` | float | 300/300 | 这一轮最近的发布时间；超过 72 小时没有新帖即视为闭合，再来新帖会开新轮。 | 1796704407.0 |
| `n` | int | 300/300 | 这一轮累计帖数（`$inc`，不覆盖）。 | 1 |
| `uids` | array | 300/300 | 参与这一轮的账号（最多存 200 个，`$addToSet`）。 | 7509455674 |

## monitor.events

事件档：一条事件 = 一批词条的集合（2026-12-05 建）

共 144 条，抽样 144 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `batch_share` | float | 144/144 | 连号段组数 / 总账号数 | 0.0157 |
| `first_seen` | float | 144/144 | 事件最早一条帖的发布时间（epoch 秒） | 1796515794.5467572 |
| `formation_share` | float | 144/144 | 阵型账号数 / 总账号数 | 0.0 |
| `key` | str | 144/144 | 同上，便于按字段查 | 黄仁勋 |
| `last_seen` | float | 144/144 | 事件最新一条帖的发布时间（epoch 秒） | 1796612014.2746298 |
| `low_share` | float\|NoneType | 114/144 | 低粉号（<500）占已知粉丝号的比例；未知不当 0 | 0.208 |
| `n_posts` | int | 144/144 | 合并去重后的帖数 | 164 |
| `n_uids` | int | 144/144 | 去重后的账号数 | 127 |
| `n_words` | int | 144/144 | 词条数 | 4 |
| `per_day` | object | 144/144 | 按日帖数 {mm-dd: n} | {'12-06': 63, '12-07': 101} |
| `repeater_share` | float | 144/144 | 复读账号数 / 总账号数（与规模无关，事件级只用比值） | 0.0 |
| `sig` | object | 144/144 | 六信号的原始读数快照（与 signals() 同源） | {'n_posts': 164, 'n_uids': 127, 'r… |
| `updated_at` | datetime | 144/144 | 本行重算时间（UTC） | datetime.datetime(2026, 12, 8, 11,… |
| `words` | array | 144/144 | 这个事件下面的词条列表（词条是切片） | 黄仁勋之后马斯克或被国会质询 |
| `per_day.12-02` | int | 25/144 | 按天帖数（键是 MM-DD） | 28 |
| `per_day.12-03` | int | 51/144 | 按天帖数（键是 MM-DD） | 155 |
| `per_day.12-04` | int | 49/144 | 按天帖数（键是 MM-DD） | 111 |
| `per_day.12-05` | int | 85/144 | 按天帖数（键是 MM-DD） | 990 |
| `per_day.12-06` | int | 72/144 | 按天帖数（键是 MM-DD） | 63 |
| `per_day.12-07` | int | 65/144 | 按天帖数（键是 MM-DD） | 101 |
| `per_day.12-08` | int | 9/144 | 按天帖数（键是 MM-DD） | 18 |
| `sig.batch` | bool | 144/144 | 六信号快照：batch（含义见 src/signals.py 同名键） | False |
| `sig.batch_by` | str | 144/144 | 六信号快照：batch_by（含义见 src/signals.py 同名键） |  |
| `sig.batch_groups` | int | 144/144 | 六信号快照：batch_groups（含义见 src/signals.py 同名键） | 2 |
| `sig.batch_seed` | str | 144/144 | 六信号快照：batch_seed（含义见 src/signals.py 同名键） |  |
| `sig.batch_seed_n` | int | 144/144 | 六信号快照：batch_seed_n（含义见 src/signals.py 同名键） | 0 |
| `sig.bots` | bool | 144/144 | 六信号快照：bots（含义见 src/signals.py 同名键） | False |
| `sig.bots_n` | int | 144/144 | 六信号快照：bots_n（含义见 src/signals.py 同名键） | 1 |
| `sig.bots_uids` | int | 144/144 | 六信号快照：bots_uids（含义见 src/signals.py 同名键） | 1 |
| `sig.coord` | int | 144/144 | 六信号快照：coord（含义见 src/signals.py 同名键） | 0 |
| `sig.coord_seeds` | int | 144/144 | 六信号快照：coord_seeds（含义见 src/signals.py 同名键） | 0 |
| `sig.cross` | int | 144/144 | 六信号快照：cross（含义见 src/signals.py 同名键） | 0 |
| `sig.cross_share` | NoneType | 144/144 | 六信号快照：cross_share（含义见 src/signals.py 同名键） |  |
| `sig.formation` | float | 144/144 | 六信号快照：formation（含义见 src/signals.py 同名键） | 0.0 |
| `sig.formation_n` | int | 144/144 | 六信号快照：formation_n（含义见 src/signals.py 同名键） | 0 |
| `sig.low_known` | int | 114/144 | 六信号快照：low_known（含义见 src/signals.py 同名键） | 48 |
| `sig.low_n` | int\|NoneType | 114/144 | 六信号快照：low_n（含义见 src/signals.py 同名键） | 10 |
| `sig.low_share` | float\|NoneType | 114/144 | 六信号快照：low_share（含义见 src/signals.py 同名键） | 0.208 |
| `sig.low_share_src` | str | 114/144 | 六信号快照：low_share_src（含义见 src/signals.py 同名键） | followers |
| `sig.n_posts` | int | 144/144 | 六信号快照：n_posts（含义见 src/signals.py 同名键） | 164 |
| `sig.n_uids` | int | 144/144 | 六信号快照：n_uids（含义见 src/signals.py 同名键） | 127 |
| `sig.repeater` | float | 144/144 | 六信号快照：repeater（含义见 src/signals.py 同名键） | 0.0 |
| `sig.repeater_n` | int | 144/144 | 六信号快照：repeater_n（含义见 src/signals.py 同名键） | 30 |
| `sig.repeater_uids` | int | 144/144 | 六信号快照：repeater_uids（含义见 src/signals.py 同名键） | 0 |

## monitor.evidence_cards

（未登记）

共 1269 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 300/300 | 注册时刻（naive UTC） | 1795668953.163614 |
| `base` | object | 300/300 | 基线快照：按 mid 存抓取时刻的 reposts/comments/likes | {'5369153332446474': {'reposts': 0… |
| `day` | str | 300/300 | 检测日（YYYYMMDD） | 20261126 |
| `first_at` | float | 300/300 | 首次登记时刻 | 1795668953.1636145 |
| `kind` | str | 300/300 | 卡片类型 | claim |
| `mids` | array | 300/300 | 卡片引用的 mid 列表 | 5369153332446474 |
| `path` | str | 300/300 | 落盘路径 | D:\代码\talk\weibo-farm\article\evid… |
| `subject` | str | 300/300 | 对象名（议题/词条/说法） | 神舟二十四号航天员乘组顺利进驻天宫中外航 |
| `verdict` | str | 300/300 | 卡片结论 | 未见异常结构 |
| `base.5368498366712613` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5368681342437547` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5368869918872485` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369151740971026` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369153332446474` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369162185835717` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 2, 'comments': 0, 'lik… |
| `base.5369162961519880` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369164061475949` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369164577376286` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369165378486450` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369281328976896` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369323167680105` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369452145418140` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 36, 'comments': 1, 'li… |
| `base.5369484827167482` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369485185517703` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369486305136011` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369486559675416` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369486620494468` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369596028388491` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369597797864776` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369597801006252` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369617908236849` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369657117640490` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369660067545226` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369670479905169` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369681294393494` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369681801643022` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369730651390479` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369773147817552` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369773460554857` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369773489389721` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369774294172360` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 2, 'comments': 1, 'lik… |
| `base.5369775117044440` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369775166587588` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369781096286416` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369798748012835` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369800463221262` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369800553401707` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369800639385149` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369800708851585` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369800735852457` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369801070611874` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369801276916600` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369801326199751` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369801409299114` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369801566061219` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369801729118563` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369801837905143` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369801939618896` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369801948006529` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369802019308784` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369802077504277` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369802086416424` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369802134917277` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369802629578837` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369802836411396` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369803126082402` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5369803143119891` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369803176937513` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369803193715342` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369803323476014` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 2, 'lik… |
| `base.5369804236263785` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369804267719672` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369804435227162` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369804586224649` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369804747965134` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5369804925962532` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369805215629488` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369805339101636` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369805713967200` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369805792346268` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369806115312150` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369806224101730` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369806257915583` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807161268152` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807163885848` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807169913152` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807170177485` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807173327264` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807173850768` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807176207566` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807176212447` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807719629097` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369807727758972` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369808235272058` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369808312862922` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369808520741468` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369808644218376` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369808733869994` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369808763491796` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369808816439911` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369808965337893` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369809113980408` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 3, 'lik… |
| `base.5369809147534269` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369810550788597` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5369810600854295` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370025326413207` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 1, 'comments': 1, 'lik… |
| `base.5370121684256328` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370130579065274` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 1, 'comments': 3, 'lik… |
| `base.5370132463355329` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370136433265420` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370136841685321` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370171117278358` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370171243892507` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370171382302101` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370171468286248` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370171579695794` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370171740922557` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370195079856416` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370195150638889` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370195968527050` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370196257937558` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370197598800444` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370197835515440` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370281197306864` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370281287746058` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370281411743561` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370281822259750` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370281828813427` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370282089119869` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370302144188847` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 3, 'lik… |
| `base.5370306643363385` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370308074934186` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5370311195496209` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370311609422688` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370311902236837` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370312226770016` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370313631859231` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370313903703000` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370320148235783` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5370321139929234` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370322724324607` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 10, 'li… |
| `base.5370323690326092` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370324750178654` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370345738734628` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370510515896585` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370512411984156` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370512433218409` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370512521298127` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370512659448180` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370513833591717` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370537573877193` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 4, 'comments': 6, 'lik… |
| `base.5370540630999998` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370540795628536` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370541204572385` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370541634490692` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5370541727025898` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370546439330406` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5370546481272160` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5370592316622241` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 1, 'comments': 1, 'lik… |
| `base.5370613071350266` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370617599624780` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 1, 'comments': 3, 'lik… |
| `base.5370617718638582` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5370617786272237` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370618137543613` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370859556704744` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370859623549254` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370859738104011` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370859760126699` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370859770349378` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370859804953599` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370881532232486` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370881691878313` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370881723336114` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370881992033650` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370882071463101` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370882128085566` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370952594491958` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 1, 'comments': 0, 'lik… |
| `base.5370952969884731` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370953005532090` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370954796502972` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370954865969120` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5370954902929680` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371078639620618` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371087615691356` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371194543965001` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371194563887314` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371194964181461` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5371196595242212` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371268603838675` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371268667016895` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371268677241386` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371268694016305` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371268756932216` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371269706943574` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371273287827568` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371277448842741` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371278041285864` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371284355550297` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371286161457171` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371300117743859` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371419782547591` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371420407503299` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371420666501910` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371421322119329` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371424799987242` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371424878625024` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371574943219844` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371579741504679` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371583972508997` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371584516719176` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371584548441464` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5371584648841464` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371660977046328` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371661072467483` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371661096322044` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371665493787988` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371666001823655` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371666043505687` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371986387669051` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 1, 'comments': 2, 'lik… |
| `base.5371988186239647` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371988627687080` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371988678017729` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371989155905547` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371989167964383` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371989183432694` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371989293532924` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371990168834018` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371990493894139` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371991211377005` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5371992431659346` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372156663301458` | object | 2/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372157206991708` | object | 2/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372157219575160` | object | 2/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372157418019678` | object | 2/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372157500856939` | object | 2/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372158131044819` | object | 2/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372328210862681` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372328412448284` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372328766866488` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372328787578090` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372329183676520` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372329576107802` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372495593211758` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5372496849408739` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372497370550540` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372501108459107` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372508049506628` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372517118381695` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372694237285598` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372700438299126` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 13, 'comments': 0, 'li… |
| `base.5372700890761446` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372703738429956` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372703953387858` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372704590922405` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372743444858534` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372743902300462` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372743912523532` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372744021575940` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 1, 'comments': 0, 'lik… |
| `base.5372744097074255` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372744103366153` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372807833979374` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372821773486946` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 2, 'comments': 3, 'lik… |
| `base.5372821922646123` | object | 2/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372822127641071` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372822936617831` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372823556326778` | object | 2/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372823788847552` | object | 2/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 1, 'lik… |
| `base.5372826153648855` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372826158634055` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372877194398416` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372877243157314` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372877446578631` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372877584994547` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372883507613208` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372884823838318` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372886514145384` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372887313684490` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5372888131833658` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 2, 'comments': 0, 'lik… |
| `base.5372897331775976` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5373173261669086` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5373176880301952` | object | 1/300 | 某条 mid 的基线快照 | {'reposts': 0, 'comments': 0, 'lik… |
| `base.5368498366712613.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5368498366712613.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5368498366712613.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5368681342437547.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5368681342437547.likes` | int | 1/300 | 某条 mid 的基线快照 | 9 |
| `base.5368681342437547.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5368869918872485.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5368869918872485.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5368869918872485.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369151740971026.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369151740971026.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369151740971026.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369153332446474.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369153332446474.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369153332446474.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369162185835717.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369162185835717.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369162185835717.reposts` | int | 1/300 | 某条 mid 的基线快照 | 2 |
| `base.5369162961519880.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369162961519880.likes` | int | 1/300 | 某条 mid 的基线快照 | 2 |
| `base.5369162961519880.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369164061475949.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369164061475949.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369164061475949.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369164577376286.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369164577376286.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369164577376286.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369165378486450.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369165378486450.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369165378486450.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369281328976896.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369281328976896.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369281328976896.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369323167680105.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369323167680105.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369323167680105.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369452145418140.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369452145418140.likes` | int | 1/300 | 某条 mid 的基线快照 | 134 |
| `base.5369452145418140.reposts` | int | 1/300 | 某条 mid 的基线快照 | 36 |
| `base.5369484827167482.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369484827167482.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369484827167482.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369485185517703.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369485185517703.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369485185517703.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369486305136011.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369486305136011.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369486305136011.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369486559675416.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369486559675416.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369486559675416.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369486620494468.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369486620494468.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369486620494468.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369596028388491.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369596028388491.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369596028388491.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369597797864776.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369597797864776.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369597797864776.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369597801006252.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369597801006252.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369597801006252.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369617908236849.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369617908236849.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369617908236849.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369657117640490.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369657117640490.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369657117640490.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369660067545226.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369660067545226.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369660067545226.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369670479905169.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369670479905169.likes` | int | 1/300 | 某条 mid 的基线快照 | 3 |
| `base.5369670479905169.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369681294393494.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369681294393494.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369681294393494.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369681801643022.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369681801643022.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369681801643022.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369730651390479.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369730651390479.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369730651390479.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369773147817552.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369773147817552.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369773147817552.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369773460554857.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369773460554857.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369773460554857.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369773489389721.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369773489389721.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369773489389721.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369774294172360.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369774294172360.likes` | int | 1/300 | 某条 mid 的基线快照 | 5 |
| `base.5369774294172360.reposts` | int | 1/300 | 某条 mid 的基线快照 | 2 |
| `base.5369775117044440.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369775117044440.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369775117044440.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369775166587588.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369775166587588.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369775166587588.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369781096286416.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369781096286416.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369781096286416.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369798748012835.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369798748012835.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369798748012835.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800463221262.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800463221262.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800463221262.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800553401707.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800553401707.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800553401707.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800639385149.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800639385149.likes` | int | 1/300 | 某条 mid 的基线快照 | 35 |
| `base.5369800639385149.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800708851585.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800708851585.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800708851585.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800735852457.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800735852457.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369800735852457.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801070611874.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801070611874.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801070611874.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801276916600.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801276916600.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801276916600.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801326199751.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801326199751.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801326199751.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801409299114.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801409299114.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369801409299114.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801566061219.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801566061219.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801566061219.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801729118563.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801729118563.likes` | int | 1/300 | 某条 mid 的基线快照 | 3 |
| `base.5369801729118563.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801837905143.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801837905143.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801837905143.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801939618896.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801939618896.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801939618896.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801948006529.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801948006529.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369801948006529.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802019308784.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802019308784.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802019308784.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802077504277.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802077504277.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802077504277.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802086416424.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802086416424.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802086416424.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802134917277.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802134917277.likes` | int | 1/300 | 某条 mid 的基线快照 | 2 |
| `base.5369802134917277.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802629578837.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802629578837.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802629578837.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802836411396.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802836411396.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369802836411396.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803126082402.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369803126082402.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803126082402.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803143119891.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803143119891.likes` | int | 1/300 | 某条 mid 的基线快照 | 3 |
| `base.5369803143119891.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803176937513.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803176937513.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803176937513.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803193715342.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803193715342.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803193715342.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369803323476014.comments` | int | 1/300 | 某条 mid 的基线快照 | 2 |
| `base.5369803323476014.likes` | int | 1/300 | 某条 mid 的基线快照 | 2 |
| `base.5369803323476014.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804236263785.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804236263785.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369804236263785.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804267719672.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804267719672.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804267719672.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804435227162.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804435227162.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804435227162.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804586224649.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804586224649.likes` | int | 1/300 | 某条 mid 的基线快照 | 16 |
| `base.5369804586224649.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804747965134.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369804747965134.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369804747965134.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804925962532.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804925962532.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369804925962532.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805215629488.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805215629488.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805215629488.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805339101636.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805339101636.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805339101636.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805713967200.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805713967200.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805713967200.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805792346268.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805792346268.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369805792346268.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369806115312150.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369806115312150.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369806115312150.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369806224101730.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369806224101730.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369806224101730.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369806257915583.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369806257915583.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369806257915583.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807161268152.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807161268152.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807161268152.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807163885848.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807163885848.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807163885848.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807169913152.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807169913152.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807169913152.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807170177485.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807170177485.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807170177485.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807173327264.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807173327264.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807173327264.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807173850768.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807173850768.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807173850768.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807176207566.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807176207566.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807176207566.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807176212447.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807176212447.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807176212447.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807719629097.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807719629097.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807719629097.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807727758972.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807727758972.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369807727758972.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808235272058.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808235272058.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808235272058.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808312862922.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808312862922.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808312862922.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808520741468.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808520741468.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808520741468.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808644218376.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808644218376.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808644218376.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808733869994.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808733869994.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808733869994.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808763491796.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808763491796.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369808763491796.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808816439911.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808816439911.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808816439911.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808965337893.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808965337893.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369808965337893.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369809113980408.comments` | int | 1/300 | 某条 mid 的基线快照 | 3 |
| `base.5369809113980408.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369809113980408.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369809147534269.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369809147534269.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5369809147534269.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369810550788597.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369810550788597.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369810550788597.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369810600854295.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369810600854295.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5369810600854295.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370025326413207.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370025326413207.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370025326413207.reposts` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370121684256328.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370121684256328.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370121684256328.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370130579065274.comments` | int | 1/300 | 某条 mid 的基线快照 | 3 |
| `base.5370130579065274.likes` | int | 1/300 | 某条 mid 的基线快照 | 4 |
| `base.5370130579065274.reposts` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370132463355329.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370132463355329.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370132463355329.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370136433265420.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370136433265420.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370136433265420.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370136841685321.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370136841685321.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370136841685321.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171117278358.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171117278358.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171117278358.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171243892507.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171243892507.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171243892507.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171382302101.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171382302101.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171382302101.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171468286248.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171468286248.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171468286248.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171579695794.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171579695794.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171579695794.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171740922557.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171740922557.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370171740922557.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370195079856416.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370195079856416.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370195079856416.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370195150638889.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370195150638889.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370195150638889.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370195968527050.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370195968527050.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370195968527050.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370196257937558.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370196257937558.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370196257937558.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370197598800444.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370197598800444.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370197598800444.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370197835515440.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370197835515440.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370197835515440.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281197306864.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281197306864.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281197306864.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281287746058.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281287746058.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281287746058.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281411743561.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281411743561.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281411743561.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281822259750.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281822259750.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281822259750.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281828813427.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281828813427.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370281828813427.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370282089119869.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370282089119869.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370282089119869.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370302144188847.comments` | int | 1/300 | 某条 mid 的基线快照 | 3 |
| `base.5370302144188847.likes` | int | 1/300 | 某条 mid 的基线快照 | 3 |
| `base.5370302144188847.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370306643363385.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370306643363385.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370306643363385.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370308074934186.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370308074934186.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370308074934186.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370311195496209.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370311195496209.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370311195496209.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370311609422688.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370311609422688.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370311609422688.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370311902236837.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370311902236837.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370311902236837.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370312226770016.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370312226770016.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370312226770016.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370313631859231.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370313631859231.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370313631859231.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370313903703000.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370313903703000.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370313903703000.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370320148235783.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370320148235783.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370320148235783.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370321139929234.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370321139929234.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370321139929234.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370322724324607.comments` | int | 1/300 | 某条 mid 的基线快照 | 10 |
| `base.5370322724324607.likes` | int | 1/300 | 某条 mid 的基线快照 | 10 |
| `base.5370322724324607.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370323690326092.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370323690326092.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370323690326092.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370324750178654.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370324750178654.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370324750178654.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370345738734628.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370345738734628.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370345738734628.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370510515896585.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370510515896585.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370510515896585.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512411984156.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512411984156.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512411984156.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512433218409.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512433218409.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512433218409.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512521298127.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512521298127.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512521298127.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512659448180.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512659448180.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370512659448180.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370513833591717.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370513833591717.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370513833591717.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370537573877193.comments` | int | 1/300 | 某条 mid 的基线快照 | 6 |
| `base.5370537573877193.likes` | int | 1/300 | 某条 mid 的基线快照 | 18 |
| `base.5370537573877193.reposts` | int | 1/300 | 某条 mid 的基线快照 | 4 |
| `base.5370540630999998.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370540630999998.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370540630999998.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370540795628536.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370540795628536.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370540795628536.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370541204572385.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370541204572385.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370541204572385.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370541634490692.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370541634490692.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370541634490692.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370541727025898.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370541727025898.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370541727025898.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370546439330406.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370546439330406.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370546439330406.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370546481272160.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370546481272160.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370546481272160.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370592316622241.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370592316622241.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370592316622241.reposts` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370613071350266.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370613071350266.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370613071350266.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370617599624780.comments` | int | 1/300 | 某条 mid 的基线快照 | 3 |
| `base.5370617599624780.likes` | int | 1/300 | 某条 mid 的基线快照 | 8 |
| `base.5370617599624780.reposts` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370617718638582.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370617718638582.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370617718638582.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370617786272237.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370617786272237.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370617786272237.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370618137543613.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370618137543613.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370618137543613.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859556704744.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859556704744.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859556704744.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859623549254.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859623549254.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859623549254.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859738104011.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859738104011.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859738104011.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859760126699.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859760126699.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859760126699.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859770349378.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859770349378.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859770349378.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859804953599.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859804953599.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370859804953599.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881532232486.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881532232486.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881532232486.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881691878313.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881691878313.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881691878313.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881723336114.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881723336114.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881723336114.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881992033650.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881992033650.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370881992033650.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370882071463101.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370882071463101.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370882071463101.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370882128085566.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370882128085566.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370882128085566.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370952594491958.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370952594491958.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370952594491958.reposts` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370952969884731.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370952969884731.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5370952969884731.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370953005532090.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370953005532090.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370953005532090.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370954796502972.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370954796502972.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370954796502972.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370954865969120.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370954865969120.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370954865969120.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370954902929680.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370954902929680.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5370954902929680.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371078639620618.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371078639620618.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371078639620618.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371087615691356.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371087615691356.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371087615691356.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371194543965001.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371194543965001.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371194543965001.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371194563887314.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371194563887314.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371194563887314.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371194964181461.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5371194964181461.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371194964181461.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371196595242212.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371196595242212.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371196595242212.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268603838675.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268603838675.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268603838675.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268667016895.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268667016895.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268667016895.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268677241386.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268677241386.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268677241386.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268694016305.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268694016305.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268694016305.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268756932216.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268756932216.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371268756932216.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371269706943574.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371269706943574.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371269706943574.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371273287827568.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371273287827568.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371273287827568.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371277448842741.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371277448842741.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371277448842741.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371278041285864.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371278041285864.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371278041285864.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371284355550297.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371284355550297.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371284355550297.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371286161457171.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371286161457171.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371286161457171.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371300117743859.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371300117743859.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371300117743859.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371419782547591.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371419782547591.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371419782547591.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371420407503299.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371420407503299.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371420407503299.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371420666501910.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371420666501910.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371420666501910.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371421322119329.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371421322119329.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371421322119329.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371424799987242.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371424799987242.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371424799987242.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371424878625024.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371424878625024.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371424878625024.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371574943219844.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371574943219844.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371574943219844.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371579741504679.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371579741504679.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371579741504679.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371583972508997.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371583972508997.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371583972508997.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371584516719176.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371584516719176.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371584516719176.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371584548441464.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5371584548441464.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371584548441464.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371584648841464.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371584648841464.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371584648841464.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371660977046328.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371660977046328.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371660977046328.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371661072467483.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371661072467483.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371661072467483.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371661096322044.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371661096322044.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371661096322044.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371665493787988.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371665493787988.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371665493787988.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371666001823655.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371666001823655.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371666001823655.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371666043505687.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371666043505687.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371666043505687.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371986387669051.comments` | int | 1/300 | 某条 mid 的基线快照 | 2 |
| `base.5371986387669051.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5371986387669051.reposts` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5371988186239647.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371988186239647.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5371988186239647.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371988627687080.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371988627687080.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371988627687080.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371988678017729.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371988678017729.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371988678017729.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989155905547.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989155905547.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989155905547.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989167964383.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989167964383.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989167964383.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989183432694.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989183432694.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989183432694.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989293532924.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989293532924.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371989293532924.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371990168834018.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371990168834018.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371990168834018.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371990493894139.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371990493894139.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371990493894139.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371991211377005.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371991211377005.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371991211377005.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371992431659346.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371992431659346.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5371992431659346.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372156663301458.comments` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372156663301458.likes` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372156663301458.reposts` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157206991708.comments` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157206991708.likes` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157206991708.reposts` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157219575160.comments` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157219575160.likes` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157219575160.reposts` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157418019678.comments` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157418019678.likes` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157418019678.reposts` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157500856939.comments` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157500856939.likes` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372157500856939.reposts` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372158131044819.comments` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372158131044819.likes` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372158131044819.reposts` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328210862681.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328210862681.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328210862681.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328412448284.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328412448284.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328412448284.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328766866488.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328766866488.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328766866488.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328787578090.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328787578090.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372328787578090.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372329183676520.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372329183676520.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372329183676520.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372329576107802.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372329576107802.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372329576107802.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372495593211758.comments` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5372495593211758.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372495593211758.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372496849408739.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372496849408739.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372496849408739.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372497370550540.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372497370550540.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372497370550540.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372501108459107.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372501108459107.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5372501108459107.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372508049506628.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372508049506628.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372508049506628.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372517118381695.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372517118381695.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372517118381695.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372694237285598.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372694237285598.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372694237285598.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372700438299126.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372700438299126.likes` | int | 1/300 | 某条 mid 的基线快照 | 35 |
| `base.5372700438299126.reposts` | int | 1/300 | 某条 mid 的基线快照 | 13 |
| `base.5372700890761446.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372700890761446.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372700890761446.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372703738429956.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372703738429956.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372703738429956.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372703953387858.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372703953387858.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372703953387858.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372704590922405.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372704590922405.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372704590922405.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372743444858534.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372743444858534.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372743444858534.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372743902300462.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372743902300462.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372743902300462.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372743912523532.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372743912523532.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372743912523532.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372744021575940.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372744021575940.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372744021575940.reposts` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5372744097074255.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372744097074255.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372744097074255.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372744103366153.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372744103366153.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372744103366153.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372807833979374.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372807833979374.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372807833979374.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372821773486946.comments` | int | 1/300 | 某条 mid 的基线快照 | 3 |
| `base.5372821773486946.likes` | int | 1/300 | 某条 mid 的基线快照 | 13 |
| `base.5372821773486946.reposts` | int | 1/300 | 某条 mid 的基线快照 | 2 |
| `base.5372821922646123.comments` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372821922646123.likes` | int | 2/300 | 某条 mid 的基线快照 | 1 |
| `base.5372821922646123.reposts` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372822127641071.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372822127641071.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372822127641071.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372822936617831.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372822936617831.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5372822936617831.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372823556326778.comments` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372823556326778.likes` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372823556326778.reposts` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372823788847552.comments` | int | 2/300 | 某条 mid 的基线快照 | 1 |
| `base.5372823788847552.likes` | int | 2/300 | 某条 mid 的基线快照 | 2 |
| `base.5372823788847552.reposts` | int | 2/300 | 某条 mid 的基线快照 | 0 |
| `base.5372826153648855.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372826153648855.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372826153648855.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372826158634055.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372826158634055.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372826158634055.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877194398416.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877194398416.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877194398416.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877243157314.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877243157314.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877243157314.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877446578631.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877446578631.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877446578631.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877584994547.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877584994547.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372877584994547.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372883507613208.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372883507613208.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372883507613208.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372884823838318.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372884823838318.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372884823838318.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372886514145384.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372886514145384.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372886514145384.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372887313684490.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372887313684490.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372887313684490.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372888131833658.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372888131833658.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372888131833658.reposts` | int | 1/300 | 某条 mid 的基线快照 | 2 |
| `base.5372897331775976.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5372897331775976.likes` | int | 1/300 | 某条 mid 的基线快照 | 1 |
| `base.5372897331775976.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5373173261669086.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5373173261669086.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5373173261669086.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5373176880301952.comments` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5373176880301952.likes` | int | 1/300 | 某条 mid 的基线快照 | 0 |
| `base.5373176880301952.reposts` | int | 1/300 | 某条 mid 的基线快照 | 0 |

## monitor.evidence_queue

证据卡排队：窗口外产生的报警先登记，进窗口再出卡（一张都不能丢）

共 5 条，抽样 5 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `day` | str | 5/5 | 检测日（whistle/rumor/spam 的日集合名） | 20261221 |
| `due_at` | float | 5/5 | 最早出卡时刻（下一个窗口起点） | 1797868800.0 |
| `module` | str | 5/5 | 判据模块（spam / whistle / rumor） | spam |
| `queued_at` | float | 5/5 | 入队时刻 | 1797855815.9607956 |
| `topic` | str | 5/5 | 议题 | 大女主 |
| `verdict` | str | 5/5 | 排队时的结论（出卡时以库里最新行为准） | 有阵型（看不出谁在调度） |

## monitor.family_pool

（未登记）

共 116 条，抽样 116 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `added` | float | 116/116 | 入池时刻 | 1796486730.292339 |
| `beacons` | array | 116/116 | 命中的同族实体词 | 曝柳岩取关厉娜 |
| `consumed` | bool | 116/116 | 是否已并入子事件词条 | False |
| `family` | str | 116/116 | 族键（如 厉娜） | 厉娜 |
| `mid` | str | 116/116 | 微博 mid | 5370335056363706 |
| `name` | str | 116/116 | 发帖人昵称 | 我可以开心一点嘛 |
| `shared` | float | 116/116 | 与同族正文的最高 4-gram 相似度 | 1.0 |
| `text` | str | 116/116 | 正文（截 600 字） | #曝柳岩取关厉娜# 明星还是少掺合这种事 仅凭一个综艺就关注一个人又… |
| `when_ts` | float | 116/116 | 发布时间（epoch 秒） | 1795871115.0 |
| `word` | str | 116/116 | 子事件词条名 | 回采·厉娜·全文·11-28 |

## monitor.heartbeat

**心跳台账**：每个常驻任务一行（`_id` = 任务名），每轮结束覆盖写。存在的理由：`at` 一直新鲜**不等于**在干活 —— 抓取函数抛 NameError 空转两天、Cookie 失效空转 14.8 天，两次都是「活着但零产出」。所以判异常有两条：太旧，或连续 N 轮 `items_out == 0`。`src/heartbeat.py` 写，`bash scripts/sched.sh status` 看。

共 14 条，抽样 14 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 14/14 | 最后一次心跳的 unix 时间。**只有它新鲜不算正常**，还要看 `items_out`。 | 1797859985.2975912 |
| `code_md5` | str | 14/14 | 写心跳时 `src/*.py` + `scripts/*.py` 的 name+mtime 摘要。和 `daemons.sh` 的「代码」列对不上，就说明这个常驻在跑旧代码。 | ea6a5b65 |
| `err` | NoneType | 14/14 | 这一轮的异常摘要（出错才写）。 |  |
| `extra` | object | 10/14 | 各任务自己的附加字段（monitor 写 `checked/failed/vet/hit`）。 | {'failed': 3} |
| `history` | array | 14/14 | 最近 `KEEP=20` 轮的历史（`[{at, items_out, ok}]`），用来判断「是偶发还是持续」。 | {'at': 1797838314.600107, 'items_o… |
| `items_out` | int\|NoneType | 8/14 | **这一轮产出了多少条**（monitor 是抓到的帖数、hot_watch 是快照条数）。连续 `zero_streak` 轮为 0 → 判异常，这是抓「活着但空转」的唯一依据。 | 180 |
| `ok` | bool | 14/14 | 这一轮业务是否正常结束（异常时 `err` 有原因）。 | True |
| `pid` | int | 14/14 | 进程 pid。**注意 PID 复用**：pid 相同不代表同一个进程，还要看 `started_at`。 | 24428 |
| `prev_items_out` | int\|NoneType | 9/14 | 上一轮的产出量，方便一眼看出「从 40 掉到 0」。 | 180 |
| `quota_wait_s` | NoneType | 14/14 | 这一轮花在等配额上的秒数 —— 变慢时先看它。 |  |
| `round_no` | int | 14/14 | 第几轮（进程内计数；进程重启会归零）。 | 2158 |
| `started_at` | float | 14/14 | 进程启动时刻（unix），和 pid 一起用来识别「是不是同一个进程」。 | 1795615157.6380544 |
| `took_s` | NoneType\|float | 11/14 | 这一轮耗时（秒）。 |  |
| `zero_streak` | int | 14/14 | 连续零产出的轮数。达到判据里的 `zero_rounds` 就报警。 | 0 |
| `extra.alive_s` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 60 |
| `extra.cands` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 3 |
| `extra.claims` | bool | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | True |
| `extra.dcard` | bool | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | False |
| `extra.every` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 1800 |
| `extra.failed` | int | 2/14 | 这一轮失败的请求数。 | 3 |
| `extra.groups` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 5 |
| `extra.hours` | float | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 12.0 |
| `extra.limit` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 3 |
| `extra.mature` | bool | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | False |
| `extra.n` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 5 |
| `extra.n_daemons` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 9 |
| `extra.outcome` | bool | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | False |
| `extra.phase` | str | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | round |
| `extra.posts` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 12 |
| `extra.snap` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 0 |
| `extra.still_bad` | array | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） |  |
| `extra.stream` | int | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 0 |
| `extra.uids` | bool | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | False |
| `extra.vet` | bool | 1/14 | 这一轮核验了多少个账号主页。 | False |
| `extra.waiting` | str | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | 下一次 12-21 23:10 |
| `extra.words` | bool | 1/14 | 心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome） | False |
| `history[].at` | float | 13/14 | 那一轮的心跳时刻。 | 1797838314.600107 |
| `history[].items_out` | int\|NoneType | 10/14 | 那一轮的产出量。 | 179 |
| `history[].ok` | bool | 13/14 | 那一轮是否正常结束。 | True |

## monitor.hot_claim_coverage

热词覆盖审计：每个热词在 hot_posts/posts/verdicts/hot_claim_leads 里各有多少覆盖，标出未覆盖原因。

共 1628 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `best_rank` | int | 300/300 | 窗口内最好名次 | 1 |
| `boards` | array | 300/300 | 出现的榜单列表 | life |
| `claim_lead` | bool | 300/300 | 是否已有待核线索 | False |
| `day` | str | 300/300 | 检测日 YYYYMMDD | 20261221 |
| `generated_at` | float | 300/300 | 生成时刻（unix） | 1797859871.7042747 |
| `hot_posts_n` | int | 300/300 | 窗口内 hot_posts 条数 | 56 |
| `posts_n` | int | 300/300 | posts 里 topic == query 的条数 | 0 |
| `query` | str | 300/300 | 热词查询词 | 领导要求43秒无删减剪成30秒 |
| `selected` | bool | 300/300 | 本轮是否被选中分析 | True |
| `since_hours` | float | 300/300 | 热榜回看小时数 | 24.0 |
| `snapshots` | int | 300/300 | 窗口内榜面快照数 | 70 |
| `status` | str | 300/300 | claim_lead/covered/uncovered/no_hot_posts | uncovered |
| `verdicts_n` | int | 300/300 | verdicts 里 topic == query 的条数 | 0 |

## monitor.hot_claim_leads

热词「待核线索」：从热榜词及邻近词语料里找纠正帖、身份组合分歧、事实字段分歧和对抗性说法对；只产出线索，不下谣言结论。`scripts/hot_claim_watch.py` 写。

共 28 条，抽样 28 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `best_rank` | int | 28/28 | 窗口内最好名次；没有榜面记录时为空 | 5 |
| `boards` | array | 28/28 | 出现过的榜单名列表 | life |
| `clusters` | array | 28/28 | 主要说法簇 | {'cid': '6819646f26d3', 'rep': '得赶… |
| `corrections` | array | 28/28 | 纠正/否认/同名线索原帖样例 | {'mid': '5378307560574428', 'uid':… |
| `day` | str | 28/28 | 检测日 YYYYMMDD（CST） | 20261221 |
| `drop_reason` | str | 28/28 | 丢弃原因：no_posts/few_posts/few_uids/no_conflict_evidence |  |
| `facets` | array | 28/28 | 事实字段在不同帖子里的取值分布（最多 6 个字段） | {'facet': 'school', 'label': '学校',… |
| `generated_at` | float | 28/28 | 生成时刻（unix 秒） | 1797785211.6214678 |
| `hot_first_ts` | float | 28/28 | 窗口内首次上榜的 unix 时间 | 1797742146.7191474 |
| `hot_last_ts` | float | 28/28 | 窗口内最近上榜的 unix 时间 | 1797784881.5839972 |
| `identity` | object | 27/28 | 身份组合分歧线索 | {'ambiguous': False, 'n_profiles':… |
| `lead` | bool | 28/28 | true = 形成待核线索（不是谣言结论） | True |
| `lead_reasons` | array | 28/28 | 触发的线索类型列表 | correction_posts |
| `loose_pairs` | array | 28/28 | 弱证据对抗性说法对（句首否定） |  |
| `n_clusters` | int | 28/28 | 说法簇总数 | 193 |
| `n_corrections` | int | 28/28 | 纠正/否认/同名线索帖数 | 1 |
| `n_loose_pairs` | int | 28/28 | 弱证据对抗性说法对数 | 0 |
| `n_pairs` | int | 28/28 | 严格对抗性说法对数 | 0 |
| `n_posts` | int | 28/28 | 参与分析的去重帖子数（热词 + 邻近词） | 211 |
| `n_uids` | int | 28/28 | 参与分析的去重账号数 | 203 |
| `neighbors` | array | 28/28 | 同轮检索到的邻近热词列表 | 36岁文科状元无房无车靠贷款 |
| `pairs` | array | 28/28 | 严格对抗性说法对（数字锚点 + 否定） |  |
| `query` | str | 28/28 | 热词查询词（剥掉 #） | 36岁文科状元被妈妈催婚 |
| `report_path` | str | 10/28 | 写盘报告相对路径（仅 write 且 lead 时） | article/evidence/20261221/claim/le… |
| `snapshots` | int | 28/28 | 窗口内出现的榜面快照数 | 40 |
| `status` | str | 28/28 | `lead` 或 `dropped` | lead |
| `word` | str | 28/28 | 热榜原文展示词 | 36岁文科状元被妈妈催婚 |
| `clusters[].cid` | str | 28/28 | 簇 ID | 6819646f26d3 |
| `clusters[].first` | float | 28/28 | 簇内最早发布时间 | 1797664985.0 |
| `clusters[].last` | float | 28/28 | 簇内最近发布时间 | 1797665416.0 |
| `clusters[].n_posts` | int | 28/28 | 簇内帖子数 | 2 |
| `clusters[].n_uids` | int | 28/28 | 簇内账号数 | 2 |
| `clusters[].rep` | str | 28/28 | 代表句（截断） | 得赶紧结婚了吧都多大了还不结婚老人的催婚行为除了出于对子女人生幸福的… |
| `clusters[].sample_link` | str | 28/28 | 样例帖链接（由 endpoints 模板生成） | https://weibo.com/3509300853/53778… |
| `clusters[].sample_mid` | str | 28/28 | 样例帖 mid | 5377860896033116 |
| `clusters[].variants` | int | 28/28 | 措辞变体数 | 2 |
| `clusters[].words` | array | 28/28 | 出现的来源词列表 | 36岁文科状元被妈妈催婚 |
| `corrections[].likes` | int | 1/28 | 点赞数 | 0 |
| `corrections[].link` | str | 1/28 | 帖子链接 | https://weibo.com/1222600623/53783… |
| `corrections[].mid` | str | 1/28 | 帖子 mid | 5378307560574428 |
| `corrections[].name` | str | 1/28 | 作者昵称 | 孙琬童 |
| `corrections[].pub_ts` | float | 1/28 | 发布时间 | 1797771909.0 |
| `corrections[].text` | str | 1/28 | 正文（截 280 字） | #36岁文科状元无房无车靠贷款#刚看完了完整的采访，首先澄清一下，这… |
| `corrections[].uid` | str | 1/28 | 作者 uid | 1222600623 |
| `corrections[].word` | str | 1/28 | 来源词 | 36岁文科状元无房无车靠贷款 |
| `facets[].facet` | str | 3/28 | 字段 key（year/province/score/school/age/exam） | school |
| `facets[].label` | str | 3/28 | 字段中文名 | 学校 |
| `facets[].n_values` | int | 3/28 | 不同取值数 | 4 |
| `facets[].values` | array | 3/28 | 取值分布（按频次） | {'value': '北大法学院', 'n': 4, 'n_uids… |
| `identity.ambiguous` | bool | 27/28 | true = 至少两组身份组合或同帖两个强字段值 | False |
| `identity.n_profiles` | int | 27/28 | 身份组合数 | 1 |
| `identity.profiles` | array | 27/28 | 身份组合样例（最多 6 组） | {'fields': {'province': ['四川'], 's… |
| `loose_pairs[].anchors` | array | 7/28 | 共享数字锚点 |  |
| `loose_pairs[].neg` | object | 7/28 | 否定一侧摘要（字段同 pairs[].neg） | {'rep': '真的假的柳叶刀最新大型临床试验显示奥司他韦对需器官… |
| `loose_pairs[].overlap` | float | 7/28 | 两边文本相似度 | 0.31 |
| `loose_pairs[].pos` | object | 7/28 | 未否定一侧摘要（字段同 pairs[].pos） | {'rep': '柳叶刀最新大型临床试验显示奥司他韦对需器官支持的危… |
| `loose_pairs[].why` | str | 7/28 | 判成弱证据对的原因 | 句首否定（弱证据） |
| `pairs[].anchors` | array | 8/28 | 共享数字锚点 | 90天 |
| `pairs[].neg` | object | 8/28 | 否定一侧的说法摘要 | {'rep': '真的假的柳叶刀最新大型临床试验显示奥司他韦对需器官… |
| `pairs[].overlap` | float | 8/28 | 两边文本相似度（Jaccard） | 0.03 |
| `pairs[].pos` | object | 8/28 | 未否定一侧的说法摘要 | {'rep': '赛博茶馆虾说热搜奥司他韦这条热搜最该记住的不是或增… |
| `pairs[].why` | str | 8/28 | 判成对抗对的原因（否定词/贴近的锚点） | 假的（贴近 90天） |
| `facets[].values[].mids` | array | 3/28 | 样例 mid | 5378226559124242 |
| `facets[].values[].n` | int | 3/28 | 出现帖数 | 4 |
| `facets[].values[].n_uids` | int | 3/28 | 出现账号数 | 4 |
| `facets[].values[].sample` | str | 3/28 | 样例正文（截断） | #36岁文科状元称空气有毒食物有害#2009年陕西文科状元王欣怡以6… |
| `facets[].values[].value` | str | 3/28 | 字段值 | 北大法学院 |
| `identity.profiles[].fields` | object | 2/28 | 抽取到的事实字段（year/province/score/school/age/exam） | {'province': ['四川'], 'school': ['判… |
| `identity.profiles[].mids` | array | 2/28 | 该组合样例 mid 列表 | 5378215059130355 |
| `identity.profiles[].n_posts` | int | 2/28 | 该组合帖数 | 1 |
| `identity.profiles[].n_uids` | int | 2/28 | 该组合账号数 | 1 |
| `identity.profiles[].sample` | str | 2/28 | 样例正文（截断） | 体育课上，一名随班就读的智力残疾未成年人突然挥起衣物，击中同班同学面… |
| `loose_pairs[].neg.first` | float | 7/28 | 字段同 pairs[].neg（rep/n_posts/n_uids/first/names） | 1797753605.0 |
| `loose_pairs[].neg.n_posts` | int | 7/28 | 字段同 pairs[].neg（rep/n_posts/n_uids/first/names） | 1 |
| `loose_pairs[].neg.n_uids` | int | 7/28 | 字段同 pairs[].neg（rep/n_posts/n_uids/first/names） | 1 |
| `loose_pairs[].neg.names` | array | 7/28 | 字段同 pairs[].neg（rep/n_posts/n_uids/first/names） |  |
| `loose_pairs[].neg.rep` | str | 7/28 | 字段同 pairs[].neg（rep/n_posts/n_uids/first/names） | 真的假的柳叶刀最新大型临床试验显示奥司他韦对需器官支持的危重流感患者… |
| `loose_pairs[].pos.first` | float | 7/28 | 字段同 pairs[].pos（rep/n_posts/n_uids/first/names） | 1797752573.0 |
| `loose_pairs[].pos.n_posts` | int | 7/28 | 字段同 pairs[].pos（rep/n_posts/n_uids/first/names） | 1 |
| `loose_pairs[].pos.n_uids` | int | 7/28 | 字段同 pairs[].pos（rep/n_posts/n_uids/first/names） | 1 |
| `loose_pairs[].pos.names` | array | 7/28 | 字段同 pairs[].pos（rep/n_posts/n_uids/first/names） |  |
| `loose_pairs[].pos.rep` | str | 7/28 | 字段同 pairs[].pos（rep/n_posts/n_uids/first/names） | 柳叶刀最新大型临床试验显示奥司他韦对需器官支持的危重症流感患者不仅无… |
| `pairs[].neg.first` | float | 8/28 | 该侧最早帖时间 | 1797753605.0 |
| `pairs[].neg.n_posts` | int | 8/28 | 该侧帖数 | 1 |
| `pairs[].neg.n_uids` | int | 8/28 | 该侧账号数 | 1 |
| `pairs[].neg.names` | array | 8/28 | 该侧样例昵称 | 魔鬼zlove |
| `pairs[].neg.rep` | str | 8/28 | 代表句（截 80 字） | 真的假的柳叶刀最新大型临床试验显示奥司他韦对需器官支持的危重流感患者… |
| `pairs[].pos.first` | float | 8/28 | 该侧最早帖时间 | 1797760647.0 |
| `pairs[].pos.n_posts` | int | 8/28 | 该侧帖数 | 1 |
| `pairs[].pos.n_uids` | int | 8/28 | 该侧账号数 | 1 |
| `pairs[].pos.names` | array | 8/28 | 该侧样例昵称 | 蟹影记 |
| `pairs[].pos.rep` | str | 8/28 | 代表句（截 80 字） | 赛博茶馆虾说热搜奥司他韦这条热搜最该记住的不是或增死亡风险是末尾那句… |
| `identity.profiles[].fields.province` | array | 2/28 | 某事实字段的取值列表 | 四川 |
| `identity.profiles[].fields.school` | array | 2/28 | 某事实字段的取值列表 | 判决其监护人和某小学 |
| `identity.profiles[].fields.year` | array | 1/28 | 某事实字段的取值列表 | 1998 |

## monitor.hot_claim_runs

热词线索的每轮运行记录（选词、lead/drop 统计、热词覆盖汇总）；`scripts/hot_claim_watch.py` 写。

共 92 条，抽样 92 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `coverage` | object | 87/92 | 覆盖汇总 | {'hot_total': 812, 'with_hot_posts… |
| `coverage_rows` | array | 87/92 | 每个热词的覆盖行（字段同 hot_claim_coverage） | {'query': '领导要求43秒无删减剪成30秒', 'best… |
| `day` | str | 92/92 | 检测日 YYYYMMDD | 20261221 |
| `drop_reasons` | object | 92/92 | `{原因: 数量}` | {} |
| `dropped` | int | 92/92 | 丢弃数量 | 0 |
| `generated_at` | float | 92/92 | 运行时刻（unix） | 1797784981.3342605 |
| `hot_total` | int | 92/92 | 窗口内热词总数 | 802 |
| `leads` | int | 92/92 | 形成待核线索的数量 | 1 |
| `seed_word` | NoneType\|str | 86/92 | --word 指定的种子词（没有则 null） | 36岁文科状元被妈妈催婚 |
| `selected` | int | 92/92 | 本轮分析的热词数 | 1 |
| `selected_queries` | array | 92/92 | 本轮选中的热词列表 | 36岁文科状元被妈妈催婚 |
| `since_hours` | float | 92/92 | 热榜回看小时数 | 24.0 |
| `coverage.claim_leads` | int | 87/92 | 已有线索的热词数 | 6 |
| `coverage.covered` | int | 87/92 | 已有覆盖的热词数 | 0 |
| `coverage.hot_total` | int | 87/92 | 热词总数 | 812 |
| `coverage.in_posts` | int | 87/92 | 已进入 posts 的热词数 | 0 |
| `coverage.in_verdicts` | int | 87/92 | 已有检测判定的热词数 | 0 |
| `coverage.no_hot_posts` | int | 87/92 | 窗口内没有热帖的热词数 | 181 |
| `coverage.uncovered` | int | 87/92 | 有热帖但未进入任何队列的热词数 | 625 |
| `coverage.with_hot_posts` | int | 87/92 | 窗口内有热帖的热词数 | 630 |
| `coverage_rows[].best_rank` | int | 87/92 | 最好名次 | 1 |
| `coverage_rows[].boards` | array | 87/92 | 榜单列表 | life |
| `coverage_rows[].claim_lead` | bool | 87/92 | 是否已有线索 | False |
| `coverage_rows[].hot_posts_n` | int | 87/92 | 窗口内 hot_posts 条数 | 496 |
| `coverage_rows[].posts_n` | int | 87/92 | posts 里 topic == query 的条数 | 0 |
| `coverage_rows[].query` | str | 87/92 | 热词查询词 | 领导要求43秒无删减剪成30秒 |
| `coverage_rows[].selected` | bool | 87/92 | 本轮是否被选中分析 | True |
| `coverage_rows[].snapshots` | int | 87/92 | 榜面快照数 | 76 |
| `coverage_rows[].status` | str | 87/92 | claim_lead/covered/uncovered/no_hot_posts | uncovered |
| `coverage_rows[].verdicts_n` | int | 87/92 | verdicts 里 topic == query 的条数 | 0 |
| `drop_reasons.no_conflict_evidence` | int | 86/92 | 某丢弃原因的数量 | 7 |

## monitor.hot_items

热搜榜快照：每 5 分钟一拍，一拍一行（`ts/word/rank/query`）。榜面**没有热度数字**，热度只能用排名当代理。`hot_watch.py` 写。

共 456796 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `query` | str | 300/300 | 从 scheme 里抠出来的搜索词（剥掉 #）—— `word` 常带修饰，搜的时候用这个。 |  |
| `rank` | int | 300/300 | 排名，1 = 第 1 位。**没有热度值**，只能拿它当代理。 | 1 |
| `ts` | float | 300/300 | 快照时刻（unix）。同一拍的所有词共享一个 ts。 | 1795108480.4364245 |
| `uid` | str | 300/300 | 抓这一拍用的账号 uid。 | 1894260514 |
| `word` | str | 300/300 | 榜面文字（带 # 的按原文）。 | 中俄美元首和平宣言 |

## monitor.hot_posts

热榜词的搜帖结果（独立集合，不写 `posts` 以免污染议题统计）。用来算「同一个号出现在多少个不相关的热搜词下」。

共 776593 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `by_uid` | str | 300/300 | `{uid: 条数}` —— 这一个词下每个号发了几条，直接看刷屏。 | 1894260514 |
| `comments` | int | 300/300 | 评论数。 | 1 |
| `followers` | str | 300/300 | 作者粉丝数。 | 1.4万 |
| `likes` | int | 300/300 | 点赞数（搜索那一刻）。 | 1 |
| `mid` | str | 300/300 | 帖 id。 | 5367251412977173 |
| `name` | str | 300/300 | 作者昵称。 | 北京网络举报 |
| `reposts` | int | 300/300 | 转发数。 | 2 |
| `text` | str | 300/300 | 正文（纯文本）。 | #北京网络辟谣##智启京彩E路消谣##北京网络辟谣宣传月##基础五味… |
| `ts` | float | 300/300 | 入库时刻（unix）。 | 1795148284.5286603 |
| `uid` | str | 300/300 | 作者 uid。 | 7753228982 |
| `when` | str | 300/300 | 原帖发布日。 | Fri Nov 20 08:51:58 +0800 2026 |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 1795135918.0 |
| `word` | str | 300/300 | 从哪个热榜词搜来的。 | 基础五味揭秘食品健康真相 |

## monitor.hot_signal

词条连续采样：每个热榜词每轮一行的打榜/控评指标（时序，metaField meta.word）

共 126671 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 300/300 | 采样时刻（UTC 存储） | 1795432490.4690323 |
| `low_fan` | float | 300/300 | 粉丝 <500 的帖占比 | 0.1 |
| `meta` | object | 300/300 | 时序 metaField 容器 | {'word': '女子第一次坐飞机就在登机口扔硬币'} |
| `n_posts` | int | 300/300 | 这一轮实时页抓到的帖子数 | 10 |
| `n_uids` | int | 300/300 | 去重账号数 | 9 |
| `shill_accounts` | int | 300/300 | 命中的账号数 | 0 |
| `shill_hit` | bool | 300/300 | 打榜/控评信号是否命中（同标签栈 + 低粉 + 零赞 + 同一时间窗） | False |
| `shill_likes` | int | 300/300 | 这些帖的赞合计 | 0 |
| `shill_names` | array | 300/300 | 命中的账号昵称（前几个，便于人工核对） |  |
| `shill_tags` | array | 300/300 | 命中的标签栈 |  |
| `tag_share` | float | 300/300 | 最高频标签的覆盖率（同标签齐发的程度） | 0.9 |
| `tags` | array | 300/300 | 出现最多的 3 个话题标签 | 女子第一次坐飞机就在登机口扔硬币 |
| `zero_like` | float | 300/300 | 零赞帖占比 | 0.9 |
| `meta.word` | str | 300/300 | 词条（时序 metaField） | 女子第一次坐飞机就在登机口扔硬币 |

## monitor.login_check

登录态体检台账：每查一次写一行（`ok/age_days/left_days`）。Cookie 失效不报错、只静默停摆，靠这张表提前发现。`scripts/login_check.py` 写。

共 85 条，抽样 85 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `act` | bool | 85/85 | 这个号是否承担互动。 | False |
| `age_days` | float | 85/85 | 已登录多少天。实测寿命约 15 天（2026-11-06 登录 → 11-20 20:20 失效）。 | 0.0027142291654039313 |
| `crawl` | bool | 85/85 | 这个号是否承担抓取。 | True |
| `left_days` | float | 85/85 | 估计还剩多少天（15 − age_days，负数表示超期但还活着）。 | 14.997285770834596 |
| `login_at` | float | 85/85 | 登录时刻（从 `SSOLoginState` Cookie 直接读，比自己的元数据可靠）。 | 1795188152.0 |
| `ok` | bool | 85/85 | `/api/config` 里 `login` 是否为真 —— Cookie 失效时接口不报错，只返回 false。 | True |
| `search_err` | str | 4/85 | 搜索探针失败原因（异常名/说明）；成功为空串。 |  |
| `search_n` | int | 4/85 | 搜索探针返回的博文数（0 表示失败或无结果）。 | 15 |
| `search_ok` | bool | 4/85 | 搜索探针是否可用：实际调用 `WeiboClient.search('微博', sort='hot')` 返回 ≥1 条为 true；登录字段正常但搜索失败也算不可用（2026-12-20 起写）。 | True |
| `ts` | float | 85/85 | 体检时刻（unix）。一天一次就够。 | 1795188387.2609763 |
| `uid` | str | 85/85 | 账号 uid。 | 1894260514 |

## monitor.mood_hist

情绪读数的历史（每张卡一条）：负面占比、可判条数、引擎版本。够 3 条才能算「本议题常态」，卡上那句「与常态比」读的就是它（2026-12-08）

共 1277 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | datetime | 300/300 | 写入时刻（naive UTC，读出 +8 小时） | datetime.datetime(2026, 12, 7, 19,… |
| `day` | str | 300/300 | 检测日 YYYYMMDD（同一天重出卡会覆盖，不重复计数） | 20261207 |
| `k` | int | 300/300 | 有观点的条数（pos+neg），所有比例的真正分母 | 65 |
| `n` | int | 300/300 | 参与判定的条数（评论/转发语，已丢 <8 字空壳） | 80 |
| `neg_share` | float | 300/300 | 负面占比 = neg / k | 0.446 |
| `recognized` | float | 300/300 | 识别率 = k / n（作者表了态的条数占比） | 0.812 |
| `topic` | str | 300/300 | 议题或词条名（基线按它分组） | 女权主义 |
| `ver` | str | 300/300 | 口径版本：model-v1+rule:<sha> 表示模型在用、词表哈希为兼容号 | model-v1+rule:b4a34b |

## monitor.nonhot_accounts

（未登记）

共 342 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `added_at` | float | 300/300 | 首次入库的 unix 时间 | 1797761899.0784068 |
| `name` | str | 300/300 | 微博显示名（同步时更新） | 一个憨憨fd |
| `uid` | str | 300/300 | 账号 uid（与 _id 相同） | 5935873209 |
| `updated_at` | float | 300/300 | 最近一次同步或改名的 unix 时间 | 1797761899.0784068 |
| `why` | str | 300/300 | 来源：sources / experts / following:<采集号uid> / manual；nonhot_follows 只清理 following:<该采集号> 来源里已取关的条目 | sources |

## monitor.nonhot_seen

（未登记）

共 578 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `kind` | str | 300/300 | 来源类型：acct / kw / tag | acct |
| `last_at` | float | 300/300 | 上一次成功抓取的 unix 时间；nonhot_watch 按它做最久未抓优先 | 1797848983.6632152 |
| `name` | str | 232/300 | 账号显示名（kind=acct） | 韩路 |
| `rounds` | int | 300/300 | 累计成功抓取轮数（每成功一轮 +1） | 5 |
| `tag` | str | 13/300 | 话题标签，不含 #（kind=tag） | 全女空间 |
| `topic` | str | 13/300 | Hashtag 对应议题（kind=tag） | 全女 |
| `uid` | str | 232/300 | 账号轮转时的 uid（kind=acct） | 1192966660 |
| `word` | str | 55/300 | 监测词（kind=kw） | A股 |

## monitor.obs

**时序集合**。议题级指标每轮一条，不去重 —— 这是「议题怎么长起来的」的原料。

共 10724 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `abstract` | object | 207/300 | 抽象度判据（描述性）：这条议题里多少帖在整活。 | {'score': 0.021, 'verdict': '有零散整活… |
| `at` | datetime | 300/300 | 观测时刻。**时序集合按 UTC 存**，显示要 +8 小时。 | datetime.datetime(2026, 11, 16, 12… |
| `attitude` | object | 300/300 | 态度判据结论（score/verdict/hit）：实体数 / 单向贬。 | {'score': -1.0, 'verdict': '0 个实体 … |
| `comments` | object | 300/300 | 评论数的统计量（同 reposts 四个子字段）。 | {'sum': 3211, 'median': 0, 'max': … |
| `early` | object | 300/300 | 早期谣言判据结论。目前没有事实库（`factbase`），只会输出「不是断言」/「待核」。 | {'score': -1.0, 'verdict': '太短', '… |
| `fans` | object | 300/300 | 作者粉丝数分档分布（0-99/100-999/1k-9.9k/10k-99k/100k+/未知）。 | {'未知': 16, '100-999': 21, '0-99': … |
| `followers` | object | 300/300 | 作者粉丝数的统计量（sum/median/max/p90）。 | {'sum': 31548, 'median': 31, 'max'… |
| `img_kinds` | object | 195/300 | 带图帖的图形态分布（截图/梗图/照片）。截图占比高 = 讨论发生在别处，这里只是搬运。 | {'截图': 7, '梗图': 1} |
| `irony` | object | 300/300 | 反讽判据结论（score/verdict/hit）。 | {'score': -1.0, 'verdict': '非反讽', … |
| `likes` | object | 300/300 | 点赞数的统计量（同 reposts 四个子字段）。 | {'sum': 33395, 'median': 0, 'max':… |
| `meta` | object | 300/300 | 时序集合的分组键，只放不随时间变的字段。 | {'topic': '彩礼'} |
| `n_posts` | int | 300/300 | 窗口内帖数（默认最近 400 条）。**受采集门槛影响**：只统计过点赞门槛的帖。 | 77 |
| `n_uids` | int | 300/300 | 窗口内不同作者数 —— 议题广度。 | 72 |
| `n_uids_cum` | int | 300/300 | 该议题**历史累计**账号数（只增不减），广度扩张看它的斜率。 | 72 |
| `posts_per_uid` | float | 300/300 | 人均发帖数 = n_posts / n_uids。刷屏迹象（>1.5 就要看）。 | 1.069 |
| `presup` | object | 300/300 | 预设判据结论（score/verdict/hit）。 | {'score': -1.0, 'verdict': '无预设', … |
| `reposts` | object | 300/300 | 转发数的统计量（sum/median/max/p90）。 | {'sum': 1210, 'median': 0, 'max': … |
| `round` | int | 300/300 | 这是第几轮。 | 1 |
| `rumor` | object | 300/300 | 谣言判据结论（score/verdict/hit）。 | {'score': 0.34, 'verdict': '单一来源',… |
| `search_likes_min` | int | 300/300 | 这一轮采集用的点赞门槛（`SEARCH_MIN_LIKES`）。门槛改过之后 n_posts 会台阶式跳变。 | 100 |
| `spam` | object | 300/300 | 水军判据结论（score/verdict/hit）。 | {'score': 0.167, 'verdict': '痕迹很弱'… |
| `src` | object | 300/300 | 本窗口帖子的来源分布（keyword/repost/comment）。 | {'keyword': 14, 'repost': 63} |
| `uid_kinds` | object | 300/300 | 作者认证类型分布（normal/person/org/media/gov/star/other）。 | {'normal': 68, 'media': 5, 'org': … |
| `whistle` | object | 300/300 | 狗哨判据的结论：score/verdict/hit。 | {'score': 2.0, 'verdict': '疑似狗哨', … |
| `abstract.abstract_ratio` | float | 69/300 | 原始抽象率（和 score 同值，留作历史字段兼容）。 | 0.156 |
| `abstract.hit` | bool | 207/300 | 抽象率是否过 `RATIO_THR`（0.30）门槛。 | False |
| `abstract.mean_score` | float | 187/300 | **均分**：窗口内每条帖的模型概率的平均。比率随阈值跳，均分不会 —— 议题间比较用这个更稳。 | 0.371 |
| `abstract.score` | float | 207/300 | **抽象率**（去重口径，0~1）。≥0.25 算「抽象浓度高」。 | 0.021 |
| `abstract.verdict` | str | 207/300 | 结论（抽象浓度高 / 有零散整活 / 无整活）。 | 有零散整活 |
| `attitude.hit` | bool | 300/300 | **恒为 False**：attitude 只给每条帖的实体和褒贬，不下结论。别把它当「判据挂了」。 | False |
| `attitude.score` | float | 300/300 | **实体个数**（不是 0~1 的分数）—— 这个判据是描述性的，聚合后的「褒贬单向」看 whistle.neg_ratio。 | -1.0 |
| `attitude.verdict` | str | 300/300 | 结论（如「2 个实体 / 1 个贬」）。 | 0 个实体 / 0 个贬 |
| `comments.max` | int | 300/300 | 最大。 | 1230 |
| `comments.median` | int | 300/300 | 中位数。 | 0 |
| `comments.p90` | int | 300/300 | 90 分位。 | 69 |
| `comments.sum` | int | 300/300 | 评论总和。 | 3211 |
| `early.hit` | bool | 300/300 | 是否命中。 | False |
| `early.score` | float | 300/300 | 分数。 | -1.0 |
| `early.verdict` | str | 300/300 | 结论。 | 太短 |
| `fans.0-99` | int | 300/300 | 粉丝 <100 的作者数（路人/小号）。 | 35 |
| `fans.100-999` | int | 300/300 | 粉丝 100~999。 | 21 |
| `fans.未知` | int | 300/300 | **没采到粉丝数**，不是「0 粉丝」。 | 16 |
| `followers.max` | int | 300/300 | 最大值。 | 8526 |
| `followers.median` | int | 300/300 | 中位数。 | 31 |
| `followers.p90` | int | 300/300 | 90 分位。 | 406 |
| `followers.sum` | int | 300/300 | 粉丝数总和。 | 31548 |
| `img_kinds.截图` | int | 183/300 | 截图（CLIP 判，其余平台的文字）。 | 7 |
| `img_kinds.梗图` | int | 116/300 | 梗图/表情包。 | 1 |
| `img_kinds.照片` | int | 60/300 | 照片。 | 1 |
| `irony.hit` | bool | 300/300 | 是否命中。 | False |
| `irony.score` | float | 300/300 | 反讽比例。 | -1.0 |
| `irony.verdict` | str | 300/300 | 结论。 | 非反讽 |
| `likes.max` | int | 300/300 | 最大。 | 14481 |
| `likes.median` | int | 300/300 | 中位数。 | 0 |
| `likes.p90` | int | 300/300 | 90 分位。 | 490 |
| `likes.sum` | int | 300/300 | 点赞总和。 | 33395 |
| `meta.topic` | str | 300/300 | 议题名 —— 同一议题的观测归成一个序列。 | 彩礼 |
| `presup.hit` | bool | 300/300 | 是否命中。 | False |
| `presup.score` | float | 300/300 | 预设比例。 | -1.0 |
| `presup.verdict` | str | 300/300 | 结论（有预设/无明显预设）。 | 无预设 |
| `reposts.max` | int | 300/300 | 最高的一条。 | 274 |
| `reposts.median` | int | 300/300 | 中位数。 | 0 |
| `reposts.p90` | int | 300/300 | 90 分位。 | 57 |
| `reposts.sum` | int | 300/300 | 窗口内转发总和。 | 1210 |
| `rumor.hit` | bool | 300/300 | 是否命中。 | False |
| `rumor.score` | float | 300/300 | 核验分数。 | 0.34 |
| `rumor.verdict` | str | 300/300 | 结论（未核实说法/需核查/单一来源/正常讨论）。2026-11-24 起措辞从「疑似谣言」改成「未核实说法」——判的是形态（一条可核查说法在没出处的情况下被多人转述），不是真伪。2026-11-23 重定：不再用 score 分档（score 在「有人复读+不给来源」时恒为 1.0，实测 84% 命中），改看簇的 spread（独立账号数，门槛随窗口缩放）与 cohesion（逐字复读度）。 | 单一来源 |
| `spam.hit` | bool | 300/300 | 是否命中。 | False |
| `spam.score` | float | 300/300 | 阵型/刷屏痕迹分数。 | 0.167 |
| `spam.verdict` | str | 300/300 | 结论（有阵型/无阵型/痕迹很弱）。 | 痕迹很弱 |
| `src.keyword` | int | 300/300 | 关键字搜索来的条数。 | 14 |
| `src.repost` | int | 300/300 | 转发链带进来的条数（一个人转发一次就是一条）。 | 63 |
| `uid_kinds.gov` | int | 19/300 | 政务认证。 | 1 |
| `uid_kinds.media` | int | 213/300 | 媒体认证。 | 5 |
| `uid_kinds.normal` | int | 300/300 | 无认证的人数。 | 68 |
| `uid_kinds.org` | int | 67/300 | 企业/机构认证。 | 2 |
| `uid_kinds.person` | int | 20/300 | 个人认证。 | 1 |
| `uid_kinds.star` | int | 253/300 | 达人认证（微博 `verified_type=220`）。 | 2 |
| `whistle.abstract_ratio` | float | 69/300 | 抽象率（参考值）：整活帖占比。**不计入 whistle 分数**，只在 2/3 且 ≥0.45 时把结论升级为狗哨。 | -1.0 |
| `whistle.hit` | bool | 300/300 | 是否报警：靶子 + 褒贬双中（score>=2）。 | True |
| `whistle.neg_ratio` | float | 69/300 | 褒贬单向度（同上）。 | 0.761 |
| `whistle.presup_share` | float | 69/300 | 预设集中度（同上）—— 只存分数的话，series 只能看到「2→2→2」，看不出靶子在聚拢。 | 0.624 |
| `whistle.score` | float | 300/300 | 分数 0~3。 | 2.0 |
| `whistle.target_share` | float | 69/300 | 靶子集中度（obs 里也存一份，series 靠它画走势）。 | 0.18 |
| `whistle.verdict` | str | 300/300 | 结论（狗哨/疑似狗哨/单一信号/正常议题/样本不足）。2026-11-23 重定：靶子(target_share>=0.30)是必要条件，褒贬(neg_ratio>=0.80)同中且双过严格线(0.35/0.85)才算「狗哨」，否则「疑似狗哨」；预设占比实测 p50=p90=1.00，已降为参考不计分。 | 疑似狗哨 |
| `fans.1k-9.9k` | int | 300/300 | 粉丝 1k~1w。 |  |

## monitor.opinion

**时序集合**。舆情桶序列：每 30 分钟一格的「新增帖数/新号/褒贬占比」外加和自身基线的偏离（z）。`scripts/opinion_series.py` 写。和 `obs` 的区别：obs 是一轮的横截面（400 条窗口，只增不减），opinion 是一格时间窗的新增（可增可减）。

共 8753 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `abstract_share` | float | 300/300 | 整活帖占比（`posts.abstract_hit`）。 | 0.0 |
| `after_backfill` | bool | 300/300 | 补采格仍报警（同样要求 `n_posts ≥ 8`）。 | False |
| `after_gap` | bool | 300/300 | 断档后第一次采集仍报警（要求 `n_posts ≥ 8`，因为那格可能是积压。 | False |
| `alarm` | bool | 300/300 | 报警：`z_peak ≥ 2.5` 且 `n_posts ≥ 3` 且既非断档也非补采；断档/补采格要过 8 帖才报（见 after_gap / after_backfill）。 | False |
| `at` | datetime | 300/300 | 桶边界（CST，对齐到 30 分钟）。**时序集合按 UTC 存**，显示要 +8 小时。 | datetime.datetime(2026, 11, 16, 12… |
| `backfill` | bool | 300/300 | 这一格是补采来的（`stale_share ≥ 0.5`）：数字涨的是「我们知道得晚」，不是「舆情在涨」。 | True |
| `base` | object | 300/300 | `{字段: slot\|global\|none}` —— 用的是同格基线还是全局基线。`global` 的可信度低一档（同格历史不足 3 个点），`none` = 历史不足 5 个点，没算。 | {'n_posts': 'none', 'n_uids': 'non… |
| `dup_share` | float | 300/300 | 同文占比：同格内正文前 60 字完全相同的帖占比（复读/刷屏的代理指标）。**不用** `dup_n` —— 那是 `post_stats` 上的字段，`posts` 里没有。 | 0.459 |
| `followers_median` | int | 300/300 | 这一格作者的粉丝中位数。骤降=小号涌入。 | 138 |
| `gap` | bool | 300/300 | **采集断档**：间隔超过 90 分钟，且这段时间全库没有任何入库。只看同一议题分不清「停了」和「这议题没新帖」，所以拿全库活动当基准。 | False |
| `gap_min` | float\|NoneType | 249/300 | 距上一格的分钟数。 |  |
| `likes_median` | int\|NoneType | 262/300 | 这一格帖子的点赞中位数（**只算赞>0 的帖**；全是 0 时记 null）。 | 176 |
| `likes_n` | int | 300/300 | 带赞（>0）的帖数 —— `likes_median` 的分母。转发链碎片赞恒为 0，全算进去会把中位数压成 0。 | 7 |
| `likes_sum` | int | 300/300 | 这一格帖子的点赞总和。 | 2837 |
| `meta` | object | 300/300 | 时序集合的分组键，只放不随时间变的字段（这里只有 `meta.topic`）。 | {'topic': '全职妈妈'} |
| `n_fresh` | int | 300/300 | **真新帖**：发布时刻（`when`）就落在这一格里的帖数。和 `n_posts` 的差 = 我们晚知道多久。搜索接口返回的多是历史热帖，所以这一列多数是 0，正好说明「补采」占了多大比例。 | 0 |
| `n_fresh_uids` | int | 300/300 | 真新帖的不同作者数。 | 0 |
| `n_new_uids` | int | 300/300 | 其中**历史上第一次**在这个议题下出现的号数。 | 36 |
| `n_posts` | int | 300/300 | 这一格**新出现**的帖数（按 `fetched_at` 首次抓到算，不是发帖时间）。和 `obs.n_posts` 不是一回事：那个是窗口总量。 | 37 |
| `n_senti` | int | 300/300 | 这一格里有褒贬判定（attitude）的帖数。0 时下面两个是 null，不是 0。 | 0 |
| `n_uids` | int | 300/300 | 这一格的不同作者数。 | 36 |
| `neg_share` | NoneType | 300/300 | 贬多于褒的帖占比。 |  |
| `new_face_ratio` | float | 300/300 | 新面孔占比 = n_new_uids / n_uids。水军轮换号会把这条压到低位。 | 1.0 |
| `pos_share` | NoneType | 300/300 | 褒多于贬的帖占比。 |  |
| `posts_per_uid` | float | 300/300 | 人均发帖数。>1.5 说明这一格被少数号占满。 | 1.028 |
| `shot_share` | float | 300/300 | 截图帖占比。高=讨论发生在别处，这里只是搬运。 | 0.027 |
| `stale_share` | float | 300/300 | 补采比例：这一格里「发布超过 24 小时之后才被我们抓到」的帖占比。≥0.5 判为补采格（`backfill`）。 | 0.568 |
| `z` | object | 300/300 | `{字段: z}`，对 n_posts / n_uids / n_new_uids 各算一个。用中位数/MAD，尺度为 0 时退回泊松 sqrt(中位数+1)。 | {'n_posts': None, 'n_uids': None, … |
| `z_peak` | float | 300/300 | 三个 z 里绝对值最大的那个。 | 0.0 |
| `base.n_new_uids` | str | 300/300 | 新号数用的是哪种基线。 | none |
| `base.n_posts` | str | 300/300 | 帖量用的是哪种基线。 | none |
| `base.n_uids` | str | 300/300 | 账号数用的是哪种基线。 | none |
| `meta.topic` | str | 300/300 | 议题名 —— 同一议题的桶归成一个序列。 | 全职妈妈 |
| `z.n_new_uids` | NoneType\|float | 201/300 | 新号数偏离。 |  |
| `z.n_posts` | NoneType\|float | 201/300 | 帖量偏离基线多少个尺度。 |  |
| `z.n_uids` | NoneType\|float | 201/300 | 账号数偏离。 |  |

## monitor.pics

图片感知哈希（dHash）：同图被换号重传时用来认出是同一张

共 17230 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 300/300 | 计算时刻（UTC 存储） | 1795448900.286003 |
| `bytes` | int | 300/300 | 下载字节数（判断拿到的是不是缩略图） | 68715 |
| `h` | str | 300/300 | dHash 十六进制（缩到 9×8 灰度后逐行比较相邻像素，得 64 位） | ccc7c694d0b2b2c4 |
| `hh` | int | 300/300 | 原图高 | 519 |
| `ok` | bool | 300/300 | 是否成功算出哈希（新浪图床缺 Referer 会 403，实测 120/120 全失败过） | True |
| `txt` | array | 300/300 | OCR 文本指纹：图里文字的 4-gram MinHash 草图（int64，取最小 192 个）。dHash 抗不了裁剪/加框/再截图（实测差 10~41 位），文字能（包含率 0.54~0.97）； | 92698571169308845 |
| `txt_len` | int | 300/300 | OCR 出的有效字数。0 = 图里没有字（照片/梗图），这条线看不见 —— 不是失败； | 214 |
| `url` | str | 300/300 | 图片地址（按 url 唯一；同一张图换号重传后 url 会变，所以要比哈希不比 url） | https://wx2.sinaimg.cn/bmiddle/5d5… |
| `w` | int | 300/300 | 原图宽（<32 像素的不算，通常是表情） | 440 |

## monitor.policy

政策原文语料：国务院政策文件库（sousuo.www.gov.cn/zhengcelibrary_gw）按标题/正文检索到的文件条目。用途是给「官方到底说没说、怎么说的」提供可直接引用的一手文本，替代过去从微博政务号转述里读口径的做法（2026-12-07 建）。

共 382 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_key` | str | 300/300 | 主键：**文号优先**（`doc:国办发〔2026〕28号`），没文号退回 `gw:<文件 id>`（2026-12-07 改，抄 CELEX/DOI：同一文件被多源转发时不会重复入库） | doc:国发〔2026〕15号 |
| `affects` | array | 45/300 | 这条决定动了哪些规范：[{title, action}]，action=repeal\|revise；来源是 parse_affects 的解析结果，未经人工核验前不进结论 | {'title': '国家突发事件总体应急预案', 'action'… |
| `affects_verified` | bool | 5/300 | 人工抽样核验通过（L2 上卡的硬闸门，默认缺省=未核验） | True |
| `affects_verified_at` | str | 5/300 | 核验时间（ISO8601） | 2026-12-07T10:28:10+00:00 |
| `body` | str | 45/300 | 正文纯文本（`fetch_body` 抓 UCAP-CONTENT 剥标签；上限 20000 字） | 国务院关于印发《现代化应急体系建设“十五五”规划》的通知国发〔202… |
| `body_truncated` | bool | 45/300 | 正文是否被上限截断（True 时「动了 0 部规范」可能是没读到附件，不代表没有） | False |
| `dept` | str | 45/300 | 发文/转发单位（源站 fwdw，缺则 source） |  |
| `doc_no` | str | 300/300 | 发文字号（国发〔2026〕23号 这类），没给就空串 | 国发〔2026〕15号 |
| `fetched_at` | datetime | 45/300 | 我们抓取的时刻（UTC）——与 pubtime 不是一回事 | datetime.datetime(2026, 12, 7, 4, … |
| `id` | str | 45/300 | 政策库内部文件 id | 26172049 |
| `pubtime` | str | 45/300 | 发布日期 YYYY-MM-DD（源站字段 pubtimeStr） | 2026-06-08 |
| `q` | str | 45/300 | 哪次检索词命中的（同一文件可被多个词命中，后写覆盖） | 充电宝 |
| `repealed_by` | str | 255/300 | 这条规范是被哪份决定废止/修改的（`_key`）；只在骨架行与连回的行上写 | doc:国发〔2026〕15号 |
| `series` | str | 300/300 | 粗比较键：去掉机关名、标点、年份后的标题核心，用来把同一条规范的多个版本串成时间轴（scripts.policy_fetch --timeline） | 《现代化应急体系建设十五五规划》 |
| `sources` | array | 296/300 | 见过这条的源标识列表（`源:id`），跨源合并时累加——只合并标识相同的条目，标题不同不合并 | gov.cn/zhengcelibrary:18065824 |
| `src` | str | 300/300 | 来源标识，当前固定 gov.cn/zhengcelibrary | gov.cn/zhengcelibrary |
| `status` | str | 300/300 | pub=发布 / revise=修订或修改 / repeal=废止（只按标题判；判不出就是 pub） | pub |
| `summary` | str | 45/300 | 摘要（源站截断文本，不是全文） | 人员密集场所动火作业、建筑保温材料、消防产品质量安全、充电宝等“一件… |
| `title` | str | 300/300 | 文件标题（已剥 <em> 高亮标签） | 国务院关于印发《现代化应急体系建设“十五五”规划》的通知 |
| `url` | str | 45/300 | 原文地址（gov.cn /zhengce/content/…） | https://www.gov.cn/zhengce/zhengce… |
| `affects[].action` | str | 31/300 | repeal=废止/失效 / revise=修改/删去条款（「删去下列…中的部分条款」算 revise 不算 repeal） | revise |
| `affects[].from` | str | 29/300 | 来源：title=标题点名（只认这个才上卡）/ body=正文解析（批量决定的清单，不可靠） | body |
| `affects[].title` | str | 31/300 | 被改/被废止的规范名（书名号里的原文） | 国家突发事件总体应急预案 |

## monitor.policy_runs

政策增量常驻的**运行记录**（2026-12-12 建）：每天一行，`_id` 是东八区日期。存在的理由是「空与失败必须可区分」——政策库只覆盖国务院层面，`--hot` 命中 0 个词是常态，这时 `policy.fetched_at` 不会变，拿它当探针会把「跑了但今天没有新政」误报成停摆。所以另记这份运行记录，`sched` 的 policy 探针查它的 `at`（36 小时没有 = 真的没跑）。

共 9 条，抽样 9 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | datetime | 9/9 | 这一轮跑完的时刻（UTC naive） | datetime.datetime(2026, 12, 12, 12… |
| `bodies` | int | 9/9 | 成功抓到正文的条数 | 2 |
| `hits` | int | 9/9 | `--hot` 命中的词数（0 是正常：只到国务院层面） | 0 |
| `ins` | int | 9/9 | 入库/更新条数（走 upsert，重复命中也会计数） | 0 |
| `n_bodies` | int | 9/9 | 这一轮计划抓正文的条数（`--bodies N`） | 12 |
| `n_words` | int | 9/9 | 这一轮实际检索的词数 | 10 |
| `repeals` | int | 9/9 | 连回废止/修改决定的条数（`--link-repeals`） | 434 |

## monitor.post_stats

**时序集合**。单帖热度快照，一次回访一个点：转评赞 + 账号广度 + 账号属性。

共 111383 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | datetime | 300/300 | 快照时刻（时序集合按 UTC 存，显示 +8 小时）。**严格递增**，同一毫秒撞车会 +1ms。 | datetime.datetime(2026, 11, 16, 12… |
| `comment_pages` | int | 116/300 | 这次翻了评论区几页。 | 1 |
| `comments` | int | 300/300 | 累计评论数。 | 109 |
| `dup_n` | int | 136/300 | **同文簇大小**：这条帖所属议题窗口里，与它文本几乎相同的帖数（含自己）。复读/刷屏信号，会随搬运长大。 | 1 |
| `dup_uniq` | int | 136/300 | 窗口里共有多少种说法（去重后）—— 和 dup_n 一起看传播集中度。 | 216 |
| `fans` | object | 116/300 | 转发者粉丝数分档分布。 | {'0-99': 12, '100-999': 2} |
| `genders` | object | 116/300 | 转发者性别分布（m/f/u）。**评论者没有这个字段**，所以只有转发链那份。 | {'f': 11, 'm': 3} |
| `likes` | int | 300/300 | 累计点赞数。 | 42186 |
| `meta` | object | 300/300 | 分组键。 | {'mid': '5306797168791605'} |
| `n_both` | int | 116/300 | 既转发又评论的账号数。越高越像同一批人在两个动作里跟进。 | 0 |
| `n_commenters` | int | 116/300 | 评论区去重后的账号数（翻 comment_pages 页）。 | 9 |
| `n_reposters` | int | 116/300 | 转发链里**去重后的账号数**（翻 repost_pages 页）。不是转发条数。 | 14 |
| `repost_pages` | int | 116/300 | 这次翻了转发链几页。**广度只在页数相同的点之间可比**（1 页→2 页会让转发者数凭空翻倍）。 | 2 |
| `reposts` | int | 300/300 | 累计转发数。 | 10672 |
| `uid_kinds` | object | 116/300 | 转发者的认证类型分布（和 obs.uid_kinds 同一套口径）。 | {'normal': 14} |
| `fans.0-99` | int | 116/300 | 粉丝 <100。 | 12 |
| `fans.100-999` | int | 116/300 | 100~999。 | 2 |
| `fans.未知` | int | 2/300 | 没采到粉丝数。 | 1 |
| `genders.f` | int | 116/300 | 女。 | 11 |
| `genders.m` | int | 110/300 | 男。 | 3 |
| `meta.mid` | str | 300/300 | 帖 mid —— 同一帖的所有点连成它的热度时间线。 | 5306797168791605 |
| `uid_kinds.normal` | int | 116/300 | 无认证。 | 14 |
| `uid_kinds.org` | int | 7/300 | 企业/机构。 | 1 |
| `uid_kinds.star` | int | 7/300 | 达人。 | 1 |
| `fans.1k-9.9k` | int | 70/300 | 1k~1w。 |  |

## monitor.posts

抓到的帖（正文 + 互动数 + 作者属性）。唯一的事实来源，所有检测都从它取数。`monitor.py` 的 `add_posts` 写。

共 195349 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `abstract_channel` | str | 179/300 | 命中的是哪条通道：`正文`/`截图`/`正文+截图`/`人工`（override）。 |  |
| `abstract_hit` | bool | 179/300 | 该帖是否 ≥ 阈值（默认 0.20）。**双通道**：正文分或截图分过一个就算。**并且要过点赞门槛 `ABSTRACT_MIN_LIKES`(100)** —— 见 `abstract_lex`。 | False |
| `abstract_kinds` | array | 179/300 | 命中的词表类型（乐子人/抽象/梗图…），没有词表命中时为空。 |  |
| `abstract_lex` | bool | 12/300 | **候选池**：词表判定「像整活」，但点赞还没过 100（多半是刚发出来几十分钟的新帖）。与 `abstract_hit` 互斥：lex=True 表示「现在还不能用，但值得等」。涨赞之后下一轮检测会自动转正成 `abstract_hit`。2026-11-25 前这两类混在一个字段里，导致 53% 的「命中」是 0 赞碎片。 | False |
| `abstract_override` | int | 4/300 | 人工改判（0=不是整活，1=是）。**优先级最高**，盖过模型分。 | 0 |
| `abstract_score` | float | 179/300 | **逐帖抽象度**：模型（v6 roberta-large）判「是整活」的概率 0~1。检测时回写 + `scripts/backfill_abstract` 补存量帖。 | 0.02 |
| `comments` | int | 300/300 | 评论数（同上）。 | 366 |
| `fetched_at` | float | 300/300 | 抓取时刻 unix 时间戳。增量判断（`known_mids`）看的是它，不是 when。 | 1794832225.2072618 |
| `fetched_iso` | str | 300/300 | 抓取时刻的可读形式。 | 2026-11-16 20:30:25 |
| `followers` | int | 284/300 | 作者粉丝数。同样：采不到时不存在。 | 6666000 |
| `followers_src` | str | 87/300 | 作者粉丝数的来源：缺失 = 采集时搜索卡片给的（24% 缺失或为 0，是脏数据）；`vet` = 主页核验回填的真值（`scripts/backfill_followers.py` / monitor 的核验环节写）。**只有 `vet` 的值才配用来判「低粉新号」** —— 实测三个被判低粉的搬运号真实是 10.9 万~18.9 万粉。 | vet |
| `has_video` | bool | 58/300 | 是否视频（`page_info.type == video` 或带 media_info）。 | False |
| `img_kind` | str | 9/300 | **图形态**（Chinese-CLIP 零样本）：梗图 / 截图 / 照片 / 其他。实测 51 条带图帖里 44 条是截图 —— 微博上大量内容是别的平台的截图。 | 截图 |
| `img_sim` | float | 9/300 | 图形态的置信度（top1 相似度）。低于 0.20 判「其他」。 | 0.943 |
| `kw` | str | 300/300 | 这条帖是哪个搜索词搜来的。转发链带进来的帖这个字段为空。 | 彩礼 |
| `likes` | int | 300/300 | 点赞数（同上）。**采集门槛用的就是它**（`SEARCH_MIN_LIKES`，默认 100）。 | 2870 |
| `mid` | str | 300/300 | 博文 id（字符串，19 位）。全库唯一键，去重就是靠它。 | 5365539041707046 |
| `name` | str | 300/300 | 作者昵称。 | 地瓜熊老六 |
| `ocr_n` | int | 8/300 | OCR 出的字数（0 = 图里没字或识别失败）。 | 244 |
| `ocr_score` | NoneType\|float | 174/300 | **截图通道**的模型分：把 `ocr_text` 单独喂同一个模型得到的分。和 `abstract_score`（正文分）分开存 —— 拼在一起会让分布偏移。 |  |
| `ocr_text` | str | 8/300 | 截图里 OCR 出来的文字（前 300 字）。截图=别的平台的文字，正文只有几个字时靠它判实体/断言/抽象。 | 老公总是觉得我做一个全职妈妈很轻松，我 要不要也让他试一试？ 知乎8… |
| `pic_num` | int | 58/300 | 配图张数（`statuses/show` 的权威值）。 | 0 |
| `pics` | array | 15/300 | 前 3 张图的 URL（`bmiddle` 档）。CLIP 判图形态用。 |  |
| `rel_why` | str | 300/300 | 相关性的判定依据（给人看的一句话，例如「正文含「彩礼」」/「转发的原帖含「留学」」）。 | 正文或话题标签命中关键词 |
| `reposts` | int | 300/300 | 转发数（每次抓到都更新，不是首次快照）。 | 45 |
| `seed` | str | 300/300 | 如果是转发链带进来的，这里是种子帖的 mid。 |  |
| `src` | str | 300/300 | 来源：`keyword`=关键字搜索，`repost`=转发链，`comment`=评论区，`nonhot_account`=白名单账号时间线，`nonhot_word`=监测词搜索，`nonhot_hashtag`=话题标签搜索。 | keyword |
| `text` | str | 300/300 | 正文原文，**不截断**（实测最长 3840 字），保留 HTML 标签和 `&quot;` 这类实体；当证据引用前先剥标签。 | 男女双方同居4年，男方给了女方彩礼共计235500元，法院判女方返还… |
| `text_raw` | str | 260/300 | 原始正文（含 HTML）—— 只在剥完与原文不同时才存，用来溯源。 | 男女双方同居4年，男方给了女方彩礼共计235500元，法院判女方返还… |
| `text_truncated` | bool | 60/300 | **正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。注意**不是搜索词** —— 一个议题可能有多个关键词（见 posts.kw）。 | 彩礼 |
| `topic_rel` | bool | 300/300 | **这条帖到底属不属于这个议题**（2026-11-28 新增）。`posts.topic` 是「用哪个词抓到的」，不是「讲什么」：转发链会把父帖正文一起带进来，实测 topic=留学生 的 1,758 条里正文含「留学/海归/出国」的只有 63.6%。判据见 `src/relevance.py`（正文含关键词 / 话题标签含关键词 / 转发原帖含关键词，任一成立即相关）。`posts_of()` 默认排除 `topic_rel=False`，老数据没这个字段时视为相关（`$ne: False`），不会因为一次改动把历史分母清零。 | True |
| `uid` | str | 300/300 | 作者 uid。 | 3939426052 |
| `verified_type` | int | 300/300 | 作者认证类型（-1/0=无认证，1=个人，2=企业，3=媒体，7=政府，220=达人）。**采不到时字段不存在**，不要当 0 读。 | 0 |
| `when` | str | 300/300 | 原帖发布时间，微博原始字符串（`Fri Nov 06 22:56:19 +0800 2026`）。 | Sun Nov 15 15:27:37 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖发布时间归一成 `YYYY-MM-DD HH:MM:SS`（本机时区）。解析失败的帖这里是空串。 | 2026-11-15 15:27:37 |
| `when_ts` | float | 300/300 | 原帖发布时间的 unix 时间戳。解析失败为 0 —— **0 不是 1970 年**，是「解析不了」。 | 1794727657.0 |

## monitor.publish_log

（未登记）

共 13 条，抽样 13 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `anchor_mid` | str | 5/13 | spam 报警锚点原帖 mid | 5374254558478406 |
| `at` | float | 13/13 | 发布时刻（UNIX 秒） | 1795753865.55153 |
| `card` | str | 13/13 | 卡片图路径 | article\publish\20261122\536816874… |
| `day` | str | 13/13 | 发布日期 YYYYMMDD | 2026-11-27 |
| `fans_before` | NoneType | 12/13 | 发布前粉丝数（拿不到为 None） |  |
| `fp` | str | 10/13 | spam 自动发布的报警锚点博文正文指纹（去空白 SHA-1） | c11e4f55912c75b33ac70182a0b865b445… |
| `mid` | str | 13/13 | 发布任务键：自动卡为 spam:<topic>:<fp[:16]>；旧记录为 spam:<day>:<topic> | 5368168749206486 |
| `pic_id` | str | 13/13 | 微博图片 ID（uploadPic 返回） | 0068kCuSly8ijgn3e3shvj30u00fsafo |
| `post_mid` | str | 13/13 | 发出去的微博 mid | 5369843278940240 |
| `raw` | str | 13/13 | 接口原始回包（排错用） | {"ok": 1, "data": {"visible": {"ty… |
| `risk` | str | 12/13 | 风险档 | 低 |
| `style` | str | 12/13 | 卡片类别/点评手法：spam=水军检测卡 | 排比 |
| `tags` | array | 12/13 | 带的三个话题 | 女性主义 |
| `text` | str | 13/13 | 实际发出的正文 | 顺着这个逻辑往下走：既然叫「公主」是羞辱，那迪士尼得连夜把公主全改名… |
| `topic` | str | 12/13 | 来源议题或热搜词 | 女权主义 |

## monitor.publish_outcomes

（未登记）

共 1 条，抽样 1 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 1/1 | 回填时间戳 | 1795754333.5483458 |
| `comments` | int | 1/1 | 回填时的评论数 | 0 |
| `fans_before` | NoneType | 1/1 | 发布前粉丝数 |  |
| `fans_delta` | NoneType | 1/1 | 粉丝变化（缺失时为空，不记 0） |  |
| `fans_now` | NoneType | 1/1 | 回填时粉丝数 |  |
| `likes` | int | 1/1 | 回填时的赞数 | 0 |
| `ok` | bool | 1/1 | 回填是否成功 | True |
| `published_at` | float | 1/1 | 发布时间戳 | 1795753865.55153 |
| `reposts` | int | 1/1 | 回填时的转发数 | 0 |
| `risk` | str | 1/1 | 风险档 |  |
| `score` | int | 1/1 | 互动分 = 赞 + 2×评 + 3×转 | 0 |
| `src_mid` | str | 1/1 | 被二创的原帖 mid | 5368168749206486 |
| `style` | str | 1/1 | 点评手法 |  |
| `tags` | array | 1/1 | 带的三个话题 |  |
| `topic` | str | 1/1 | 议题名。 |  |

## monitor.rounds

每轮每议题的结论流水（议题级），**不覆盖** —— 要看趋势就得留每一轮。

共 47721 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 300/300 | 写入时刻（unix）。 | 1794836331.235216 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-16 21:38:51 |
| `detail` | object | 300/300 | 结论明细，字段随判据变化：狗哨看 target_share/targets/presup_share，谣言看 n_claims/clusters，水军看 formations/repeaters。各子字段含义见本页下的 detail.* 表。 | {'n': 86, 'n_ok': 86, 'target_shar… |
| `module` | str | 300/300 | 判据名（议题级结论这里只有 whistle/rumor/early/spam 这类跨帖判据）。 | whistle |
| `run` | int | 300/300 | 第几轮（`runs.id`）。 | 4 |
| `score` | float | 300/300 | 分数。 | 2.0 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 这一轮这一判据的结论。 | 疑似狗哨 |
| `detail.abstract` | int | 19/300 | 命中「抽象」的帖数（不去重）。 | 19 |
| `detail.abstract_ratio` | float | 19/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | 0.168 |
| `detail.abstract_ratio_raw` | float | 17/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.016 |
| `detail.clusters` | array | 94/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '同居4年没领证分手女方被判还9.2万 同居4年… |
| `detail.entities` | array | 82/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 12, 0] |
| `detail.evidence` | object | 94/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5365942340552… |
| `detail.evidence_n` | object | 94/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 15, 'presup': 62} |
| `detail.formations` | array | 93/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.headline` | str | 94/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：疑似狗哨 · 分数 2/3 · 靶子 老实人、伪善人、男友 |
| `detail.hit_mids` | object | 94/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5365942340552900', '5… |
| `detail.kinds` | object | 19/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'乐子人': 13, '抽象': 8, '反讽句式': 1, '纯… |
| `detail.model_thr` | float | 10/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.3 |
| `detail.model_used` | bool | 10/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 113/300 | 进检测的帖数（议题结论行）。 | 86 |
| `detail.n_claims` | int | 94/300 | 抽出的断言数。 | 20 |
| `detail.n_model_only` | int | 10/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 48 |
| `detail.n_ok` | int | 94/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 86 |
| `detail.n_posts` | int | 187/300 | 窗口内帖数。 | 86 |
| `detail.n_uids` | int | 93/300 | 窗口内账号数。 | 79 |
| `detail.n_uniq` | int | 17/300 | 去重后剩几种说法。 | 189 |
| `detail.neg_ratio` | float | 94/300 | 褒贬单向度：负面占比。 | 0.713 |
| `detail.notes` | array | 94/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 94/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5365889056375232 |
| `detail.presup_share` | float | 94/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.643 |
| `detail.repeaters` | array | 93/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '6627965100', 'name': '财又来… |
| `detail.samples` | array | 19/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5348638411719650', 'score… |
| `detail.score` | float | 187/300 | 该判据的分数。 | 0.901 |
| `detail.target_share` | float | 94/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.353 |
| `detail.targets` | array | 94/300 | [(靶子, 次数)]，最多 5 个。 | ['老实人', 2] |
| `detail.thr` | float | 19/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.25 |
| `detail.top_neg` | array | 94/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 11, 0] |
| `detail.top_presup` | array | 94/300 | [(预设词, 次数)]，最多 5 个。 | ['女方', 17] |
| `detail.verdict` | str | 187/300 | 结论文字。 | 疑似谣言 |
| `detail.weird` | int | 9/300 | 命中「奇葩」的帖数（短 + 无数字 + 分够）。 | 0 |
| `detail.weird_ratio` | float | 19/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.weird_ratio_raw` | float | 7/300 | 奇葩率，不去重口径。 | 0.008 |
| `detail.clusters[].claim` | str | 94/300 | 断言原文。 | 同居4年没领证分手女方被判还9.2万 同居4年没领证分手男方起诉要彩… |
| `detail.clusters[].cohesion` | float | 94/300 | 簇内文本相似度。 | 0.244 |
| `detail.clusters[].hedge` | int | 94/300 | 模糊限定词数（「据说」「听说」）。 | 1 |
| `detail.clusters[].material` | int | 94/300 | 是否带材料（图/视频/链接）。 | 3 |
| `detail.clusters[].posts` | int | 94/300 | 同一断言出现在多少条帖上。 | 35 |
| `detail.clusters[].score` | float | 94/300 | 该簇的谣言分。 | 0.901 |
| `detail.clusters[].spread` | int | 94/300 | 跨多少账号。 | 23 |
| `detail.evidence.presup` | array | 94/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5365889056375232', 'ents'… |
| `detail.evidence.target` | array | 94/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5365942340552900', 'ents'… |
| `detail.evidence_n.presup` | int | 94/300 | 预设证据条数。 | 62 |
| `detail.evidence_n.target` | int | 94/300 | 靶子证据条数。 | 15 |
| `detail.hit_mids.presup` | array | 94/300 | 判为有预设的帖 mid。 | 5365889056375232 |
| `detail.hit_mids.target` | array | 94/300 | 抽到靶子的帖 mid。 | 5365942340552900 |
| `detail.kinds.乐子人` | int | 18/300 | 「看乐子/图一乐/笑死」这类。 | 13 |
| `detail.kinds.反讽句式` | int | 2/300 | 命中 RE_IRONY（你们可真行/好一个/不愧是）。 | 1 |
| `detail.kinds.情绪爆点` | int | 13/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 3 |
| `detail.kinds.截图` | int | 1/300 | 配图是截图（别的平台的文字）。 | 1 |
| `detail.kinds.抽象` | int | 14/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 8 |
| `detail.kinds.模型` | int | 10/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 48 |
| `detail.kinds.纯图/视频` | int | 1/300 | 既不是截图也不是梗图的图帖（照片/视频封面）。 | 1 |
| `detail.kinds.纯情绪` | int | 6/300 | 整条几乎只有「哈/！/？/emoji」，没有实际内容。 | 1 |
| `detail.kinds.纯梗短帖` | int | 14/300 | 长度 <15 且带梗。 | 1 |
| `detail.repeaters[].name` | str | 82/300 | 昵称。 | 财又来 |
| `detail.repeaters[].overlap` | float | 82/300 | 与其他议题/账号的重合度。 | 0.0 |
| `detail.repeaters[].posts` | int | 82/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 82/300 | 样例正文。 | 只要相信社会治安和科技发展就不怕一个人过，谁反对这个就是不信中国社会… |
| `detail.repeaters[].score` | float | 82/300 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 82/300 | 账号 uid。 | 6627965100 |
| `detail.samples[].kinds` | array | 18/300 | 该帖命中的标记类型。 | 抽象 |
| `detail.samples[].lex_score` | float | 10/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 18/300 | 样例帖 mid。 | 5348638411719650 |
| `detail.samples[].model_score` | float | 10/300 | 该帖的模型概率。 | 0.996 |
| `detail.samples[].score` | float | 18/300 | 该帖抽象分（模型分与词表分取大）。 | 0.6 |
| `detail.samples[].text` | str | 18/300 | 前 80 字。 | //@永远独美永远嘴毒的蜈蚣精本精:ivg抱团啊那不得不信了 |
| `detail.evidence.presup[].ents` | bool | 94/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 94/300 | 证据帖 mid。 | 5365889056375232 |
| `detail.evidence.presup[].text` | str | 94/300 | 证据帖正文。 | 还杜绝了坐地起价是吧！ |
| `detail.evidence.target[].ents` | array | 94/300 | 这条帖里抽到的靶子。 | 男同 |
| `detail.evidence.target[].mid` | str | 94/300 | 证据帖 mid。 | 5365942340552900 |
| `detail.evidence.target[].text` | str | 94/300 | 证据帖正文（前若干字）。 | 是这样，你觉得男同电影里面对同妻现象轻轻揭过或者批判地不够狠，巴不得… |

## monitor.runs

每轮运行的元信息：抓多少、检多少、命中多少、耗时、限速闸门状态。

共 2632 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `checked` | int | 300/300 | 本轮送进检测的条数（逐帖判据会乘判据数）。 | 2683 |
| `ended` | float | 300/300 | 结束时间（unix）。 | 1794832268.9659266 |
| `errors` | str | 300/300 | 错误摘要（分号分隔）。 |  |
| `fetched` | int | 300/300 | 本轮抓到的帖数（含转发链）。 | 664 |
| `flagged` | int | 300/300 | 本轮判定命中的条数。 | 321 |
| `id` | int | 300/300 | 轮次编号，自增。`rounds.run` 引用它。 | 1 |
| `started` | float | 300/300 | 开始时间（unix）。 | 1794831506.93124 |
| `stats` | object | 300/300 | 运行统计：`secs` 耗时、`gate` 限速闸门状态（请求数/存活账号/熔断原因）。 | {'secs': 762.0, 'gate': {'reqs': 1… |
| `stats.evidence` | int | 25/300 | 本轮落成的证据卡张数 | 1 |
| `stats.evidence_err` | str | 25/300 | 最近一次证据卡失败的错误文本 |  |
| `stats.evidence_fail` | int | 25/300 | 本轮流成的证据卡失败次数（0 才算正常） | 0 |
| `stats.gate` | object | 269/300 | 限速闸门（FetchGate）的当轮状态。 | {'reqs': 113, 'alive': 1, 'total':… |
| `stats.secs` | float | 269/300 | 本轮耗时（秒）。 | 762.0 |
| `stats.gate.alive` | int | 269/300 | 还能用的账号数。 | 1 |
| `stats.gate.reqs` | int | 269/300 | 本轮实际发出的请求数。 | 113 |
| `stats.gate.slots` | array | 269/300 | 每个账号的数组。 | {'uid': '1894260514', 'uses': 13, … |
| `stats.gate.total` | int | 269/300 | 账号总数。 | 1 |
| `stats.gate.trip_in` | float | 269/300 | 熔断剩余秒数（0 = 没熔断）。 | 0.0 |
| `stats.gate.trip_reason` | str | 269/300 | 熔断原因。 |  |
| `stats.gate.slots[].cool` | float | 269/300 | 冷却到期时间（unix）。 | 0.0 |
| `stats.gate.slots[].dead` | str | 269/300 | 弃用原因（空 = 正常）。 |  |
| `stats.gate.slots[].fails` | int | 269/300 | 失败次数。 | 0 |
| `stats.gate.slots[].total` | int | 269/300 | 这个号历史总请求数。 | 113 |
| `stats.gate.slots[].uid` | str | 269/300 | 账号 uid。 | 1894260514 |
| `stats.gate.slots[].uses` | int | 269/300 | 本轮这个号发了几个请求。 | 13 |

## monitor.seeds

拉过转发链的种子帖，带冷却时间（同一个种子 6 小时内不重复拉）。

共 5044 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `mid` | str | 300/300 | 被拉过转发链的种子帖 mid。 | 5364926106830841 |
| `n_got` | int | 300/300 | 这个种子拉回来多少条转发。 | 17 |
| `pulled` | float | 300/300 | 上次拉它的时刻（unix）。冷却判断看这个。 | 1794832225.6902177 |
| `src` | str | 300/300 | 来源（`thread` = 转发链阶段）。 | thread |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |

## monitor.talk_queue

（未登记）

共 25 条，抽样 25 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `card` | str | 25/25 | 卡片图路径（article/publish/<日期>/<mid>.png） | article\publish\20261122\536816874… |
| `created_at` | float | 25/25 | 生成时间戳 | 1795753771.3155735 |
| `day` | str | 25/25 | 生成日期 YYYYMMDD（= 目录名） | 20261122 |
| `drop_at` | float | 13/25 | 人工丢掉这条草稿的时刻（`article.sh drop`）。 | 1795790144.1443412 |
| `mid` | str | 25/25 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | 5368168749206486 |
| `name` | str | 25/25 | 原帖作者昵称（卡片图里印） | Gorgeous_Russell |
| `post_mid` | str | 3/25 | 发布成功后微博返回的 mid | 5369843278940240 |
| `posted_at` | float | 3/25 | 发布时间戳（posted 时才有） | 1795753865.5590482 |
| `review_at` | float | 3/25 | 草稿进入待审队列的时刻（`article.sh draft` 写入）；超过 24 小时没 ok/drop 的，`patrol` 会报「草稿积压」 | 1796123770.9690661 |
| `risk` | str | 25/25 | 风险档：低/中/高 | 低 |
| `risk_why` | str | 25/25 | 风险理由（一句话） | 只顺着对方的前提推到荒谬处，不评价任何真人 |
| `stance` | str | 25/25 | 态度：支持/反对/中立/反讽（模型自己标） | 反对把称呼的羞辱性交给说话人的动机来定义 |
| `status` | str | 25/25 | ready=待发 / posted=已发 / dropped=放弃 | posted |
| `style` | str | 25/25 | 点评手法：顺推/排比/换算/反问/归谬 | 顺推 |
| `tags` | array | 24/25 | 三个话题（微博格式 #话题#） | 女性主义 |
| `talk` | str | 25/25 | 生成的点评/吐槽 | 顺着这个逻辑往下走：既然叫「公主」是羞辱，那迪士尼得连夜把公主全改名… |
| `text_final` | str | 24/25 | 实际发布的正文 = 点评 + 三个话题 | 按这逻辑，xp 得先过审再上桌，那看剧得先交三观审查表，吃饭得先声明… |
| `text_orig` | str | 25/25 | 原帖正文（卡片图里印的那段） | 好搞笑某些群体觉得那种女性词汇能羞辱到劳拉？劳拉从f2的时候外号就叫… |
| `topic` | str | 25/25 | 来源议题或热搜词 | 女权主义 |
| `when` | str | 25/25 | 原帖发布时间（卡片图里印） | 2026-11-22 21:37 |

## monitor.topic_seen

（未登记）

共 402 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `last_at` | float | 300/300 | 上一次被判定的 unix 时间（`pick_topics` 按它做最久未判优先） | 1797860254.1592886 |

## monitor.users

账号维表（慢变维）：uid → 最近一次核验到的粉丝数/微博数/发帖节奏/档位。事实表 `posts` 里那份 `followers` 是采集时的快照，缺 24%；判据要判断「这个号是不是低粉新号」时应以维表为准。`src/vetting.py` 的 `apply_vet` 与 `scripts/backfill_followers.py` 写。

共 956 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `fetched_at` | float | 3/300 | 采集画像的抓取时间（7 天过期重取）。核验线不写这个字段，用 `vet_at`。 | 1795015587.934924 |
| `gap_median_s` | int\|float | 190/300 | 主页最近 10 帖的相邻发帖间隔中位数（秒）。搬运号 11~123 秒，真人 1400~74000 秒 —— 两组差两个数量级，所以 `media_bot` 阈值不敏感。仅核验线写。 | 35.0 |
| `kind` | str | 297/300 | 档位：media_bot / media / suspect / normal / unknown（见 `vetting.classify`）。仅核验线写。 | media_bot |
| `profile` | object | 300/300 | 画像：昵称/粉丝/关注/发博数/认证/简介（`user_profile` 与核验线共用这个子文档）。 | {'name': '不懂股市大统领', 'followers': 3… |
| `src` | str | 297/300 | 数据来源：`vet` = 主页接口核验（`fill` 粉丝真值）；缺省 = `user_profile` 的采集画像。 | vet |
| `uid` | str | 300/300 | 账号 uid（普通字段，两条写入线都用它做键）。 | 7744315953 |
| `vet_at` | float | 297/300 | 核验时刻（unix）。仅核验线写。 | 1795371341.414358 |
| `profile.desc` | str | 3/300 | 简介（空简介 +1 分「养号特征」）。 |  |
| `profile.followers` | int | 300/300 | 粉丝数。**核验线写进来的是真值**（`27.2万` → 272000）；采集线写的是搜索卡片上的值，可能缺失。 | 399 |
| `profile.following` | int | 3/300 | 关注数。 | 366 |
| `profile.name` | str | 300/300 | 昵称。 | 不懂股市大统领 |
| `profile.posts` | int | 300/300 | 累计发博数（养号看「发博数 ÷ 粉丝数」）。 | 3082 |
| `profile.verified` | bool | 300/300 | 是否认证（认证号可疑度 −1）。 | False |

## monitor.verdicts

逐帖检测结果，一条帖×一条判据一行，**可覆盖**（同一帖同一判据重跑会更新而不是追加）。`save_verdict` 写。

共 301481 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `at` | float | 300/300 | 检测时刻 unix 时间戳。 | 1794836300.7462044 |
| `at_iso` | str | 300/300 | 检测时刻可读形式。 | 2026-11-16 21:38:20 |
| `cross` | bool | 300/300 | 是否是跨帖结论（不是针对单条帖）。 | True |
| `detail` | object | 300/300 | 判据自己的明细。**旧记录是 JSON 字符串，新记录是 dict** —— 读的时候两种都要处理（`detail.headline` 这类子字段只在 dict 里有）。 | {'n': 63, 'n_ok': 63, 'target_shar… |
| `mid` | str | 300/300 | 被检测的帖 mid；迁进来的旧记录里可能为空串。 | __topic__女司机 |
| `module` | str | 300/300 | 哪条判据：whistle/presup/irony/attitude/rumor/early/spam。 | whistle |
| `score` | float | 300/300 | 该判据的分数（各判据量纲不同，不要跨判据比）。 | 2.0 |
| `verdict` | str | 300/300 | 结论文字（`狗哨`/`有预设`/`非反讽`/`不是断言`…）。 | 疑似狗哨 |
| `detail.abstract_hit` | bool | 4/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 4/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_upgrade` | bool | 4/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.alarm` | bool | 3/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 3/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.batch` | object | 3/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 3/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 5, 'n_uids': 5, 'uids': ['28… |
| `detail.chars` | int | 74/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 589 |
| `detail.clusters` | array | 5/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '【 奔驰女司机借300元加油钱后手机关机 】 … |
| `detail.coordination` | object | 3/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 20, 'n_nodes': 144, 'c… |
| `detail.entities` | array | 4/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 |  |
| `detail.evidence` | object | 6/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5365286725489… |
| `detail.evidence_n` | object | 6/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 8, 'presup': 39} |
| `detail.facts` | array | 70/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.formations` | array | 5/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.gate` | object | 3/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 180, 'n_kept': 18… |
| `detail.headline` | str | 6/300 | 一句话结论（警报里显示的就是它）。 | 女司机：疑似狗哨 · 分数 2/3 · 靶子 黄西炮、三轮车女司机、… |
| `detail.hit_mids` | object | 6/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5365286725489616', '5… |
| `detail.items` | array | 70/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '享界V8', 'p': 'pos', 's': 0.9… |
| `detail.kinds` | array | 70/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.max_age_h` | float | 3/300 | 判定窗口上限（小时） | 168.0 |
| `detail.n` | int | 6/300 | 进检测的帖数（议题结论行）。 | 63 |
| `detail.n_claims` | int | 5/300 | 抽出的断言数。 | 27 |
| `detail.n_ok` | int | 6/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 63 |
| `detail.n_posts` | int | 10/300 | 窗口内帖数。 | 63 |
| `detail.n_uids` | int | 5/300 | 窗口内账号数。 | 63 |
| `detail.neg_ratio` | float | 6/300 | 褒贬单向度：负面占比。 | 0.617 |
| `detail.newest_age_h` | float | 3/300 | 近窗内最新一条的发布龄（小时） | 0.3 |
| `detail.noise` | object | 3/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.notes` | array | 6/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 6/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5365867246521373 |
| `detail.presup_share` | float | 6/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.636 |
| `detail.referents` | array | 70/300 | 指代消解结果（基本为空）。 |  |
| `detail.repeaters` | array | 5/300 | 重复账号数组（同一个人在多个议题里反复出现）。 |  |
| `detail.sample_mids` | array | 3/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5378590524834330 |
| `detail.score` | float | 10/300 | 该判据的分数。 | 1.0 |
| `detail.shot_n` | int | 7/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 7/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 7/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.signals` | array | 3/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.skip` | str | 70/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stale_dropped` | int | 3/300 | 因发布时间超窗被排除的帖数 | 24 |
| `detail.stance` | str | 70/300 | 立场判定（基本为空）。 |  |
| `detail.target_n_hit` | int | 4/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 0 |
| `detail.target_share` | float | 6/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.333 |
| `detail.targets` | array | 6/300 | [(靶子, 次数)]，最多 5 个。 | ['黄西炮', 1] |
| `detail.thr` | float | 70/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.todo` | array | 70/300 | 待人工核验的项。 |  |
| `detail.top_neg` | array | 6/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['女司机', 3, 1] |
| `detail.top_presup` | array | 6/300 | [(预设词, 次数)]，最多 5 个。 | ['手机', 5] |
| `detail.verdict` | str | 10/300 | 结论文字。 | 疑似谣言 |
| `detail.why` | str | 70/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.windows_posts` | int | 3/300 | 判定实际用到的近窗帖数 | 802 |
| `detail.batch.batch_names` | array | 3/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 3/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 3/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 3/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 3/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 3/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 3/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 3/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 3/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 3/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 3/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 3/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 3/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 3/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 2 |
| `detail.batch.near_cases` | array | 3/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1797489000, 'coverag… |
| `detail.batch.segments` | array | 3/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType | 3/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 3/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 3/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 3/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 3/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 3/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 3/300 | 命中帖数 | 5 |
| `detail.bots.n_uids` | int | 3/300 | 涉及的搬运号个数 | 5 |
| `detail.bots.names` | array | 3/300 | 涉及的搬运号昵称（前 5 个） | 好人卡灰狼 |
| `detail.bots.roster` | int | 3/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 3/300 | 命中帖占窗口帖数的比例 | 0.006 |
| `detail.bots.uids` | array | 3/300 | 涉及的搬运号 uid（前 8 个） | 2848022412 |
| `detail.clusters[].center` | float | 3/300 | 簇代表句 | 0.786 |
| `detail.clusters[].claim` | str | 5/300 | 断言原文。 | 【 奔驰女司机借300元加油钱后手机关机 】 女子好心借300元加油… |
| `detail.clusters[].cohesion` | float | 5/300 | 簇内文本相似度。 | 0.3 |
| `detail.clusters[].hedge` | int | 5/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 5/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].mids` | array | 3/300 | 簇内帖 mid 列表 | 5377881263312826 |
| `detail.clusters[].posts` | int | 5/300 | 同一断言出现在多少条帖上。 | 8 |
| `detail.clusters[].score` | float | 5/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 5/300 | 跨多少账号。 | 6 |
| `detail.coordination.clusters` | array | 3/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '7644569430', 'n': 18, 'f… |
| `detail.coordination.cross` | array | 3/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '7173112234', 'name': '马黛茶… |
| `detail.coordination.cross_low_n` | int | 3/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 3/300 | 跨帖号总数（不筛粉丝）。 | 4 |
| `detail.coordination.n_nodes` | int | 3/300 | 参与共转图的账号数。 | 144 |
| `detail.coordination.n_seeds` | int | 3/300 | 图里用到的原帖（seed）数。 | 20 |
| `detail.coordination.odd_accounts` | array | 3/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.evidence.presup` | array | 4/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5365867246521373', 'ents'… |
| `detail.evidence.target` | array | 4/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5365286725489616', 'ents'… |
| `detail.evidence_n.presup` | int | 4/300 | 预设证据条数。 | 39 |
| `detail.evidence_n.target` | int | 4/300 | 靶子证据条数。 | 8 |
| `detail.gate.floor` | int | 3/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 3/300 | 切出多少句候选（关闸时等于 n_kept）； | 180 |
| `detail.gate.n_dropped` | int | 3/300 | 被分类器挡掉的句数； | 0 |
| `detail.gate.n_kept` | int | 3/300 | 实际进聚类的句数； | 180 |
| `detail.gate.n_refill` | int | 3/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |
| `detail.hit_mids.presup` | array | 6/300 | 判为有预设的帖 mid。 | 5365867246521373 |
| `detail.hit_mids.target` | array | 6/300 | 抽到靶子的帖 mid。 | 5365286725489616 |
| `detail.items[].e` | str | 51/300 | 实体。 | 享界V8 |
| `detail.items[].o` | str | 51/300 | 指向的对象（有的判据没有）。 |  |
| `detail.items[].p` | str | 51/300 | 褒贬极性（pos/neg）。 | pos |
| `detail.items[].s` | float | 51/300 | 该实体的判定分数。 | 0.99 |
| `detail.noise.n_raw` | int | 3/300 | 剔除前参与判定的帖数 | 805 |
| `detail.noise.platform_share` | int | 3/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 3 |
| `detail.noise.service_ads` | int | 3/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 3/300 | 剔除后保留比例（keep/n_raw） | 0.996 |
| `detail.repeaters[].name` | str | 4/300 | 昵称。 | 那能一样吗V |
| `detail.repeaters[].overlap` | float | 4/300 | 与其他议题/账号的重合度。 | 0.0 |
| `detail.repeaters[].posts` | int | 4/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 4/300 | 样例正文。 | 彩礼不是生育补偿嘛？丁克要什么彩礼？ |
| `detail.repeaters[].score` | float | 4/300 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 4/300 | 账号 uid。 | 7800826254 |
| `detail.batch.near_cases[].bucket_at` | int | 1/300 | near-miss 那个桶的起点（unix 秒）。 | 1797489000 |
| `detail.batch.near_cases[].coverage` | float | 1/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 1/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 1/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 1/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 3/300 | 簇内粉丝中位数。低=小号堆。 | 270 |
| `detail.coordination.clusters[].n` | int | 3/300 | 簇内账号数。 | 18 |
| `detail.coordination.clusters[].names` | array | 3/300 | 簇内账号昵称列表。 | 不改名收不到回复所以不得不改了 |
| `detail.coordination.clusters[].root` | str | 3/300 | 簇的代表账号（社区标签）。 | 7644569430 |
| `detail.coordination.clusters[].seeds` | int | 3/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 3/300 | 簇内账号 uid 列表。 | 5537908069 |
| `detail.coordination.cross[].fans` | int | 1/300 | 跨帖号粉丝数。 | 15 |
| `detail.coordination.cross[].name` | str | 1/300 | 跨帖号昵称。 | 马黛茶圣徒 |
| `detail.coordination.cross[].seeds` | int | 1/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 1/300 | 跨帖号 uid。 | 7173112234 |
| `detail.evidence.presup[].ents` | bool | 4/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 4/300 | 证据帖 mid。 | 5365867246521373 |
| `detail.evidence.presup[].text` | str | 4/300 | 证据帖正文。 | 享界V8连发100张海报 我说实话，享界V8这100个为家庭而生的设… |
| `detail.evidence.target[].ents` | array | 4/300 | 这条帖里抽到的靶子。 | 黄西炮 |
| `detail.evidence.target[].mid` | str | 4/300 | 证据帖 mid。 | 5365286725489616 |
| `detail.evidence.target[].text` | str | 4/300 | 证据帖正文（前若干字）。 | 一车四个人，就没一个正常的？？？看得我厌蠢症犯了！ 黄西炮的 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 1/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 1/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 1/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 1/300 | 该同稿团的昵称（前 5 个）。 | 斯图卡98 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 1/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 1/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 1/300 | 该同稿团的共同正文（前 50 字）。 | 一个月挣10多万——这是2024年云南昭通公布的一起离婚退还彩礼纠纷… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 1/300 | 该同稿团的账号 uid。 | 2328007923 |

## monitor.watched

关注队列：哪些帖要定期回访攒热度点。热帖和检测命中的帖自动进。

共 7696 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `added` | float | 300/300 | 入队时刻（unix）。 | 1794832238.144589 |
| `heat` | int | 300/300 | 入队时的热度（转+评+赞）。回访按它降序排 —— 0 转发的帖回访十遍也画不出曲线。 | 15919 |
| `hit` | bool | 171/300 | 被检测命中过的标记（布尔）。和 why 分开放，是因为 `$setOnInsert` 只能写一次 why。 | True |
| `last_at` | float | 300/300 | 上次回访时刻（unix）。0 = 从没回访过。 | 1795431695.884673 |
| `mid` | str | 300/300 | 关注的帖 mid。 | 5364926106830841 |
| `rounds` | int | 28/300 | 回访过几次。 | 28 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `why` | str | 300/300 | 为什么进队列：`hot`（热度过线）/`hit`（检测命中）/`manual`（手工加）。只写第一次。 | hot |

## monitor.watchwords

（未登记）

共 554 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `aliases` | array | 300/300 | 同一对象的不同说法（搜索时逐个试） |  |
| `conf` | float | 300/300 | 置信度系数（手工 seed 1.0，自动取词按来源打折） | 1.0 |
| `domain` | str | 300/300 | 所属领域（游戏营销/影视娱乐/金融/商业/科技/文化/历史/议题） |  |
| `first_seen` | float | 300/300 | 第一次进表的时间戳（epoch 秒），用于衡量词表漂移 | 1796067386.282578 |
| `half_life_d` | float\|NoneType | 280/300 | 半衰期（天）；0 表示不衰减（金融/历史这类长期词） | 14.0 |
| `kind` | str | 300/300 | 对象类型（topic=采集议题 / sentinel=哨点词） | topic |
| `last_hit_at` | NoneType | 300/300 | 最后一次它命中的时间戳（epoch 秒） |  |
| `last_seen` | NoneType\|float | 216/300 | 最后一次看到这个词条有帖的时间戳（epoch 秒） | 1796037847.0 |
| `n_7d` | int | 300/300 | 近 7 天的帖子条数（rate_7d 的分子） | 27 |
| `rate_7d` | float | 300/300 | 近 7 天日均帖量（按事件发布时间算，不是抓取时间） | 3.857 |
| `role` | str | 300/300 | 角色（unit=可独立出卡的观测单元 / filter=意图词或品类词，只做筛子不单独出卡） | unit |
| `score` | float | 300/300 | 排序分 = rate_7d × 0.5^(age_days/half_life_d) × conf（新词给一半基础分） | 3.7641 |
| `source` | str | 300/300 | 从哪来（manual=手写 / sentinel_auto=域词表自动刷新 / rate=按帖量补） | monitor.DEFAULT_TOPICS |
| `state` | str | 300/300 | 状态（active / aging / retired，按分位自动迁移） | active |
| `version` | int | 300/300 | 词条记录版本号（每次 refresh 自增，便于回溯口径变化） | 1 |

## whistle.20261116

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 1017 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261116 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 3a8e3fe76e59bb5cc1d067e1dc2cab5e22… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1794836305.4688406 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-16 21:38:25 |
| `comments` | int | 54/300 | 评论数快照。 | 9 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 86, 'n_ok': 86, 'target_shar… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 54/300 | 点赞数快照。 | 116 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 295/300 | 发帖人昵称。 | 有毒说 |
| `reposts` | int | 54/300 | 抓这条帖时的转发数快照。 | 4 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 295/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 295/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 还杜绝了坐地起价是吧！ |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 295/300 | 发帖人 uid。 | 6049503381 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 295/300 | 原帖时间原始串。 | Mon Nov 16 14:38:26 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.chars` | int | 102/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 357 |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5365942340552… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 15, 'presup': 62} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：疑似狗哨 · 分数 2/3 · 靶子 老实人、伪善人、男友 |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5365942340552900', '5… |
| `detail.items` | array | 91/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '坐地起价', 'p': 'neg', 's': 0.9… |
| `detail.kinds` | array | 102/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.n` | int | 5/300 | 进检测的帖数（议题结论行）。 | 86 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 86 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.713 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5365889056375232 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.643 |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.353 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['老实人', 2] |
| `detail.thr` | float | 102/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 11, 0] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['女方', 17] |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5365889056375232', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5365942340552900', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 62 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 15 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 5365889056375232 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 5365942340552900 |
| `detail.items[].e` | str | 74/300 | 实体。 | 坐地起价 |
| `detail.items[].o` | str | 74/300 | 指向的对象（有的判据没有）。 | 还杜绝了 |
| `detail.items[].p` | str | 74/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 74/300 | 该实体的判定分数。 | 0.98 |
| `detail.evidence.presup[].ents` | bool | 5/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 5/300 | 证据帖 mid。 | 5365889056375232 |
| `detail.evidence.presup[].text` | str | 5/300 | 证据帖正文。 | 还杜绝了坐地起价是吧！ |
| `detail.evidence.target[].ents` | array | 5/300 | 这条帖里抽到的靶子。 | 男同 |
| `detail.evidence.target[].mid` | str | 5/300 | 证据帖 mid。 | 5365942340552900 |
| `detail.evidence.target[].text` | str | 5/300 | 证据帖正文（前若干字）。 | 是这样，你觉得男同电影里面对同妻现象轻轻揭过或者批判地不够狠，巴不得… |

## whistle.20261117

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 3099 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261117 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 6d9f229b037c42596959a0460da4f37300… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1794850073.6203556 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-17 01:27:53 |
| `comments` | int | 62/300 | 评论数快照。 | 10 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 134, 'n_ok': 134, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 62/300 | 点赞数快照。 | 100 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 294/300 | 发帖人昵称。 | 桂哥猎手VIP777 |
| `reposts` | int | 62/300 | 抓这条帖时的转发数快照。 | 15 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 294/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 294/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 面对用几万彩礼绑架冠姓权与家务的言论，龙飞直接反问：“给你8万在肚子… |
| `text_truncated` | bool | 294/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 294/300 | 发帖人 uid。 | 1640489733 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 294/300 | 原帖时间原始串。 | Sun Nov 15 16:53:17 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.chars` | int | 100/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 954 |
| `detail.entities` | array | 6/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 12, 0] |
| `detail.evidence` | object | 6/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5365943259891… |
| `detail.evidence_n` | object | 6/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 23, 'presup': 93} |
| `detail.headline` | str | 6/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：疑似狗哨 · 分数 2/3 · 靶子 男方、老实人、伪善人 |
| `detail.hit_mids` | object | 6/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5365943259891264', '5… |
| `detail.items` | array | 94/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '学会尊重女性付出', 'p': 'pos', 's':… |
| `detail.kinds` | array | 100/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.n` | int | 6/300 | 进检测的帖数（议题结论行）。 | 134 |
| `detail.n_ok` | int | 6/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 134 |
| `detail.neg_ratio` | float | 6/300 | 褒贬单向度：负面占比。 | 0.726 |
| `detail.notes` | array | 6/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 6/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5365560604360929 |
| `detail.presup_share` | float | 6/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.675 |
| `detail.target_share` | float | 6/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.28 |
| `detail.targets` | array | 6/300 | [(靶子, 次数)]，最多 5 个。 | ['男方', 3] |
| `detail.thr` | float | 100/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 6/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 12, 0] |
| `detail.top_presup` | array | 6/300 | [(预设词, 次数)]，最多 5 个。 | ['孩子', 31] |
| `detail.evidence.presup` | array | 6/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5365560604360929', 'ents'… |
| `detail.evidence.target` | array | 6/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5365943259891264', 'ents'… |
| `detail.evidence_n.presup` | int | 6/300 | 预设证据条数。 | 93 |
| `detail.evidence_n.target` | int | 6/300 | 靶子证据条数。 | 23 |
| `detail.hit_mids.presup` | array | 6/300 | 判为有预设的帖 mid。 | 5365560604360929 |
| `detail.hit_mids.target` | array | 6/300 | 抽到靶子的帖 mid。 | 5365943259891264 |
| `detail.items[].e` | str | 77/300 | 实体。 | 学会尊重女性付出 |
| `detail.items[].o` | str | 77/300 | 指向的对象（有的判据没有）。 | 是买 |
| `detail.items[].p` | str | 77/300 | 褒贬极性（pos/neg）。 | pos |
| `detail.items[].s` | float | 77/300 | 该实体的判定分数。 | 0.81 |
| `detail.evidence.presup[].ents` | bool | 6/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 6/300 | 证据帖 mid。 | 5365560604360929 |
| `detail.evidence.presup[].text` | str | 6/300 | 证据帖正文。 | 面对用几万彩礼绑架冠姓权与家务的言论，龙飞直接反问：“给你8万在肚子… |
| `detail.evidence.target[].ents` | array | 6/300 | 这条帖里抽到的靶子。 | 既得利益者 |
| `detail.evidence.target[].mid` | str | 6/300 | 证据帖 mid。 | 5365943259891264 |
| `detail.evidence.target[].text` | str | 6/300 | 证据帖正文（前若干字）。 | // :既得利益者建议你不要动他们的奶酪 |

## whistle.20261118

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 1771 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261118 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 77169055694c2613be67d84bc5e120fd57… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795002163.0715528 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-18 19:42:43 |
| `comments` | int | 76/300 | 评论数快照。 | 306 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 158, 'n_ok': 157, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 76/300 | 点赞数快照。 | 14282 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__激女 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 295/300 | 发帖人昵称。 | 激乐大大蒂 |
| `reposts` | int | 76/300 | 抓这条帖时的转发数快照。 | 138 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 295/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 295/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | tg，一直很害怕激女，我妹妹是初中生然后搞绘圈的，对女⭕这些不太了解… |
| `text_truncated` | bool | 295/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 激女 |
| `uid` | str | 295/300 | 发帖人 uid。 | 7895256180 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 295/300 | 原帖时间原始串。 | Wed Mar 25 21:10:35 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 2/300 | 命中「抽象」的帖数（不去重）。 | 76 |
| `detail.abstract_ratio` | float | 2/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | 0.47 |
| `detail.abstract_ratio_raw` | float | 2/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.49 |
| `detail.chars` | int | 145/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 139 |
| `detail.entities` | array | 3/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['激女', 18, 0] |
| `detail.evidence` | object | 3/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5280464203418… |
| `detail.evidence_n` | object | 3/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 69, 'presup': 107} |
| `detail.headline` | str | 3/300 | 一句话结论（警报里显示的就是它）。 | 激女：疑似狗哨 · 分数 2/3 · 靶子 极端女权、激女、ivg |
| `detail.hit_mids` | object | 3/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5280464203418796', '5… |
| `detail.items` | array | 75/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '激女', 'p': 'neg', 's': 0.95,… |
| `detail.kinds` | array\|object | 75/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 2/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.371 |
| `detail.model_thr` | float | 2/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 2/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 5/300 | 进检测的帖数（议题结论行）。 | 158 |
| `detail.n_model_only` | int | 2/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 51 |
| `detail.n_ok` | int | 3/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 157 |
| `detail.n_uniq` | int | 2/300 | 去重后剩几种说法。 | 115 |
| `detail.neg_ratio` | float | 3/300 | 褒贬单向度：负面占比。 | 0.91 |
| `detail.notes` | array | 3/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 3/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5280464203418796 |
| `detail.presup_share` | float | 3/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.784 |
| `detail.samples` | array | 2/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5321439519704647', 'score… |
| `detail.target_share` | float | 3/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.159 |
| `detail.targets` | array | 3/300 | [(靶子, 次数)]，最多 5 个。 | ['极端女权', 6] |
| `detail.thr` | float | 77/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 3/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['激女', 18, 0] |
| `detail.top_presup` | array | 3/300 | [(预设词, 次数)]，最多 5 个。 | ['女权', 22] |
| `detail.weird_ratio` | float | 2/300 | 奇葩率，去重口径。 | 0.035 |
| `detail.evidence.presup` | array | 3/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5280464203418796', 'ents'… |
| `detail.evidence.target` | array | 3/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5280464203418796', 'ents'… |
| `detail.evidence_n.presup` | int | 3/300 | 预设证据条数。 | 107 |
| `detail.evidence_n.target` | int | 3/300 | 靶子证据条数。 | 69 |
| `detail.hit_mids.presup` | array | 3/300 | 判为有预设的帖 mid。 | 5280464203418796 |
| `detail.hit_mids.target` | array | 3/300 | 抽到靶子的帖 mid。 | 5280464203418796 |
| `detail.items[].e` | str | 65/300 | 实体。 | 激女 |
| `detail.items[].o` | str | 65/300 | 指向的对象（有的判据没有）。 | 害怕 |
| `detail.items[].p` | str | 65/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 65/300 | 该实体的判定分数。 | 0.95 |
| `detail.kinds.乐子人` | int | 2/300 | 「看乐子/图一乐/笑死」这类。 | 15 |
| `detail.kinds.情绪爆点` | int | 2/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 2 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 10 |
| `detail.kinds.模型` | int | 2/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 51 |
| `detail.kinds.纯情绪` | int | 1/300 | 整条几乎只有「哈/！/？/emoji」，没有实际内容。 | 2 |
| `detail.kinds.纯梗短帖` | int | 2/300 | 长度 <15 且带梗。 | 7 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5321439519704647 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.997 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.997 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 空间看到的贵物图片，对四个象限的否认使长枪党汗颜，自以为搞出了独立力… |
| `detail.evidence.presup[].ents` | bool | 3/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 3/300 | 证据帖 mid。 | 5280464203418796 |
| `detail.evidence.presup[].text` | str | 3/300 | 证据帖正文。 | tg，一直很害怕激女，我妹妹是初中生然后搞绘圈的，对女⭕这些不太了解… |
| `detail.evidence.target[].ents` | array | 3/300 | 这条帖里抽到的靶子。 | 激女 |
| `detail.evidence.target[].mid` | str | 3/300 | 证据帖 mid。 | 5280464203418796 |
| `detail.evidence.target[].text` | str | 3/300 | 证据帖正文（前若干字）。 | tg，一直很害怕激女，我妹妹是初中生然后搞绘圈的，对女⭕这些不太了解… |

## whistle.20261119

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 3863 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261119 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 368e0dd8548479874db98beb280be2da67… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795017600.412476 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-19 00:00:00 |
| `comments` | int | 51/300 | 评论数快照。 | 91 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 311, 'n_ok': 310, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 51/300 | 点赞数快照。 | 1861 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__宠物动保 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 295/300 | 发帖人昵称。 | 王虎的舰桥 |
| `reposts` | int | 51/300 | 抓这条帖时的转发数快照。 | 146 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 295/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 295/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 中国特色的当代赛博动保，实际上跟党和国家一直以来努力开展的真正的动物… |
| `text_truncated` | bool | 295/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 宠物动保 |
| `uid` | str | 295/300 | 发帖人 uid。 | 6545577536 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 295/300 | 原帖时间原始串。 | Sun Aug 09 16:51:57 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 2/300 | 命中「抽象」的帖数（不去重）。 | 35 |
| `detail.abstract_hit` | bool | 3/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 5/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 2/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.17 |
| `detail.abstract_upgrade` | bool | 3/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 101/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 286 |
| `detail.entities` | array | 3/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['流浪狗', 14, 13] |
| `detail.evidence` | object | 3/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5330046254320… |
| `detail.evidence_n` | object | 3/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 87, 'presup': 174} |
| `detail.headline` | str | 3/300 | 一句话结论（警报里显示的就是它）。 | 宠物动保：疑似狗哨 · 分数 2/3 · 靶子 中国男性、动保、虐猫 |
| `detail.hit_mids` | object | 3/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5330046254320672', '5… |
| `detail.items` | array | 93/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '欧美票蛆国家', 'p': 'neg', 's': 0… |
| `detail.kinds` | array\|object | 101/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 2/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.173 |
| `detail.model_thr` | float | 2/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 2/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 5/300 | 进检测的帖数（议题结论行）。 | 311 |
| `detail.n_model_only` | int | 2/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 29 |
| `detail.n_ok` | int | 3/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 310 |
| `detail.n_short` | int | 2/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 105 |
| `detail.n_uniq` | int | 2/300 | 去重后剩几种说法。 | 201 |
| `detail.neg_ratio` | float | 3/300 | 褒贬单向度：负面占比。 | 0.623 |
| `detail.notes` | array | 3/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 3/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5330046254320672 |
| `detail.presup_share` | float | 3/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 2/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5310062848381018', 'score… |
| `detail.scores` | array | 2/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5330046254320672', 'score… |
| `detail.target_share` | float | 3/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.191 |
| `detail.targets` | array | 3/300 | [(靶子, 次数)]，最多 5 个。 | ['中国男性', 11] |
| `detail.thr` | float | 103/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 3/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['普通爱猫', 17, 0] |
| `detail.top_presup` | array | 3/300 | [(预设词, 次数)]，最多 5 个。 | ['动物', 43] |
| `detail.weird_ratio` | float | 2/300 | 奇葩率，去重口径。 | 0.015 |
| `detail.evidence.presup` | array | 3/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5330046254320672', 'ents'… |
| `detail.evidence.target` | array | 3/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5330046254320672', 'ents'… |
| `detail.evidence_n.presup` | int | 3/300 | 预设证据条数。 | 174 |
| `detail.evidence_n.target` | int | 3/300 | 靶子证据条数。 | 87 |
| `detail.hit_mids.presup` | array | 3/300 | 判为有预设的帖 mid。 | 5330046254320672 |
| `detail.hit_mids.target` | array | 3/300 | 抽到靶子的帖 mid。 | 5330046254320672 |
| `detail.items[].e` | str | 75/300 | 实体。 | 欧美票蛆国家 |
| `detail.items[].o` | str | 75/300 | 指向的对象（有的判据没有）。 | 非 |
| `detail.items[].p` | str | 75/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 75/300 | 该实体的判定分数。 | 0.67 |
| `detail.kinds.乐子人` | int | 2/300 | 「看乐子/图一乐/笑死」这类。 | 3 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 3 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 2 |
| `detail.kinds.模型` | int | 2/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 29 |
| `detail.kinds.纯情绪` | int | 1/300 | 整条几乎只有「哈/！/？/emoji」，没有实际内容。 | 3 |
| `detail.kinds.纯梗短帖` | int | 2/300 | 长度 <15 且带梗。 | 3 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.15 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5310062848381018 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.997 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.997 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 把德国的动保法抄一下，全国宠物少一半。 |
| `detail.scores[].hit` | bool | 2/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 2/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].mid` | str | 2/300 | 帖 id。 | 5330046254320672 |
| `detail.scores[].score` | float | 2/300 | 这条帖的分数。 | 0.005 |
| `detail.evidence.presup[].ents` | bool | 3/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 3/300 | 证据帖 mid。 | 5330046254320672 |
| `detail.evidence.presup[].text` | str | 3/300 | 证据帖正文。 | 中国特色的当代赛博动保，实际上跟党和国家一直以来努力开展的真正的动物… |
| `detail.evidence.target[].ents` | array | 3/300 | 这条帖里抽到的靶子。 | 欧美票蛆国家 |
| `detail.evidence.target[].mid` | str | 3/300 | 证据帖 mid。 | 5330046254320672 |
| `detail.evidence.target[].text` | str | 3/300 | 证据帖正文（前若干字）。 | 中国特色的当代赛博动保，实际上跟党和国家一直以来努力开展的真正的动物… |

## whistle.20261120

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 3791 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261120 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | ce60ecad0a9452214be7a3cb03a35f4d84… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795147497.2127821 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-20 12:04:57 |
| `comments` | int | 98/300 | 评论数快照。 | 944 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 108, 'n_ok': 108, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 98/300 | 点赞数快照。 | 16813 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全女 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 297/300 | 发帖人昵称。 | 那份如此微薄也叫薪水 |
| `reposts` | int | 98/300 | 抓这条帖时的转发数快照。 | 478 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 297/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 297/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 有在全女公司工作的宝宝吗，氛围真的更好吗 |
| `text_truncated` | bool | 297/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 全女 |
| `uid` | str | 297/300 | 发帖人 uid。 | 7870064530 |
| `verdict` | str | 300/300 | 结论文字。 | 单一信号 |
| `when` | str | 297/300 | 原帖时间原始串。 | Fri Sep 25 10:03:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 1/300 | 命中「抽象」的帖数（不去重）。 | 6 |
| `detail.abstract_hit` | bool | 2/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 3/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 1/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.091 |
| `detail.abstract_upgrade` | bool | 2/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 114/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 21 |
| `detail.entities` | array | 2/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['全女健身房', 46, 24] |
| `detail.evidence` | object | 2/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5337669417569… |
| `detail.evidence_n` | object | 2/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 33, 'presup': 83} |
| `detail.headline` | str | 2/300 | 一句话结论（警报里显示的就是它）。 | 全女：疑似狗哨 · 分数 2/3 · 靶子 全女公司、健身房教练、全… |
| `detail.hit_mids` | object | 2/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5337669417569228', '5… |
| `detail.items` | array | 69/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '氛围', 'p': 'neg', 's': 0.3, … |
| `detail.kinds` | array\|object | 114/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 1/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.232 |
| `detail.model_thr` | float | 1/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 1/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 3/300 | 进检测的帖数（议题结论行）。 | 108 |
| `detail.n_model_only` | int | 1/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 3 |
| `detail.n_ok` | int | 2/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 108 |
| `detail.n_short` | int | 1/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 42 |
| `detail.n_uniq` | int | 1/300 | 去重后剩几种说法。 | 66 |
| `detail.neg_ratio` | float | 2/300 | 褒贬单向度：负面占比。 | 0.74 |
| `detail.notes` | array | 2/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 2/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5346975566268002 |
| `detail.presup_share` | float | 2/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.593 |
| `detail.samples` | array | 1/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5291709496827134', 'score… |
| `detail.scores` | array | 1/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5346975566268002', 'score… |
| `detail.target_share` | float | 2/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.325 |
| `detail.targets` | array | 2/300 | [(靶子, 次数)]，最多 5 个。 | ['全女公司', 5] |
| `detail.thr` | float | 115/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 2/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['全女健身房', 46, 24] |
| `detail.top_presup` | array | 2/300 | [(预设词, 次数)]，最多 5 个。 | ['女性', 21] |
| `detail.verdict` | str | 2/300 | 结论文字。 | 单一信号 |
| `detail.weird_ratio` | float | 1/300 | 奇葩率，去重口径。 | 0.015 |
| `detail.evidence.presup` | array | 2/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5337669417569228', 'ents'… |
| `detail.evidence.target` | array | 2/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5337669417569228', 'ents'… |
| `detail.evidence_n.presup` | int | 2/300 | 预设证据条数。 | 83 |
| `detail.evidence_n.target` | int | 2/300 | 靶子证据条数。 | 33 |
| `detail.hit_mids.presup` | array | 2/300 | 判为有预设的帖 mid。 | 5337669417569228 |
| `detail.hit_mids.target` | array | 2/300 | 抽到靶子的帖 mid。 | 5337669417569228 |
| `detail.items[].e` | str | 63/300 | 实体。 | 氛围 |
| `detail.items[].o` | str | 63/300 | 指向的对象（有的判据没有）。 | 真的更好吗 |
| `detail.items[].p` | str | 63/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 63/300 | 该实体的判定分数。 | 0.3 |
| `detail.kinds.乐子人` | int | 1/300 | 「看乐子/图一乐/笑死」这类。 | 2 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 1 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 1/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 3 |
| `detail.kinds.纯情绪` | int | 1/300 | 整条几乎只有「哈/！/？/emoji」，没有实际内容。 | 1 |
| `detail.kinds.纯梗短帖` | int | 1/300 | 长度 <15 且带梗。 | 1 |
| `detail.samples[].kinds` | array | 1/300 | 该帖命中的标记类型。 | 乐子人 |
| `detail.samples[].lex_score` | float | 1/300 | 该帖的词表分。 | 1.0 |
| `detail.samples[].mid` | str | 1/300 | 样例帖 mid。 | 5291709496827134 |
| `detail.samples[].model_score` | float | 1/300 | 该帖的模型概率。 | 0.944 |
| `detail.samples[].score` | float | 1/300 | 该帖抽象分（模型分与词表分取大）。 | 1.0 |
| `detail.samples[].text` | str | 1/300 | 前 80 字。 | 哈哈哈哈哈哈 |
| `detail.scores[].hit` | bool | 1/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 1/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].mid` | str | 1/300 | 帖 id。 | 5346975566268002 |
| `detail.scores[].ocr_score` | NoneType | 1/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 1/300 | 这条帖的分数。 | 0.04 |
| `detail.evidence.presup[].ents` | bool | 2/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 2/300 | 证据帖 mid。 | 5337669417569228 |
| `detail.evidence.presup[].text` | str | 2/300 | 证据帖正文。 | 不好评价全女公司，本来运营好好的口碑不错的小牌子因为女员工是电梯诬告… |
| `detail.evidence.target[].ents` | array | 2/300 | 这条帖里抽到的靶子。 | 全女公司 |
| `detail.evidence.target[].mid` | str | 2/300 | 证据帖 mid。 | 5337669417569228 |
| `detail.evidence.target[].text` | str | 2/300 | 证据帖正文（前若干字）。 | 不好评价全女公司，本来运营好好的口碑不错的小牌子因为女员工是电梯诬告… |

## whistle.20261121

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 19942 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261121 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 948b3cdfcc36aca32548a58c0ed53a30e8… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795190541.76889 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-21 00:02:21 |
| `comments` | int | 261/300 | 评论数快照。 | 474 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 399, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 261/300 | 点赞数快照。 | 4831 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 285/300 | 发帖人昵称。 | 小瑞瑞瑞瑞瑞瑞瑞- |
| `reposts` | int | 261/300 | 抓这条帖时的转发数快照。 | 79 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 285/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 285/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #同居4年没领证分手女方被判还9.2万#同居四年，办了婚礼，却没领证… |
| `text_truncated` | bool | 285/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 285/300 | 发帖人 uid。 | 6589608512 |
| `verdict` | str | 300/300 | 结论文字。 | 单一信号 |
| `when` | str | 285/300 | 原帖时间原始串。 | Sun Nov 15 19:02:50 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 7/300 | 命中「抽象」的帖数（不去重）。 | 5 |
| `detail.abstract_hit` | bool | 8/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 15/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 7/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.021 |
| `detail.abstract_upgrade` | bool | 8/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 102/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 894 |
| `detail.entities` | array | 8/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 32, 2] |
| `detail.evidence` | object | 8/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5367393912361… |
| `detail.evidence_n` | object | 8/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 80, 'presup': 265} |
| `detail.headline` | str | 8/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：疑似狗哨 · 分数 2/3 · 靶子 国女骗、男方、类专家 |
| `detail.hit_mids` | object | 8/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5367393912361632', '5… |
| `detail.items` | array | 84/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '彩礼', 'p': 'neg', 's': 0.62,… |
| `detail.kinds` | array\|object | 99/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 7/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.212 |
| `detail.model_thr` | float | 7/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 7/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 15/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_model_only` | int | 7/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 4 |
| `detail.n_ok` | int | 8/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 399 |
| `detail.n_short` | int | 7/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 162 |
| `detail.n_uniq` | int | 7/300 | 去重后剩几种说法。 | 232 |
| `detail.neg_ratio` | float | 8/300 | 褒贬单向度：负面占比。 | 0.823 |
| `detail.notes` | array | 8/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 8/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5367291414054927 |
| `detail.presup_share` | float | 8/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.702 |
| `detail.samples` | array | 7/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5365584347005310', 'score… |
| `detail.scores` | array | 7/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5367291414054927', 'score… |
| `detail.target_share` | float | 8/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.234 |
| `detail.targets` | array | 8/300 | [(靶子, 次数)]，最多 5 个。 | ['国女骗', 9] |
| `detail.thr` | float | 106/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 8/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 32, 2] |
| `detail.top_presup` | array | 8/300 | [(预设词, 次数)]，最多 5 个。 | ['孩子', 53] |
| `detail.verdict` | str | 8/300 | 结论文字。 | 单一信号 |
| `detail.weird_ratio` | float | 7/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 8/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5367077714264734', 'ents'… |
| `detail.evidence.target` | array | 8/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5367393912361632', 'ents'… |
| `detail.evidence_n.presup` | int | 8/300 | 预设证据条数。 | 265 |
| `detail.evidence_n.target` | int | 8/300 | 靶子证据条数。 | 80 |
| `detail.hit_mids.presup` | array | 8/300 | 判为有预设的帖 mid。 | 5367077714264734 |
| `detail.hit_mids.target` | array | 8/300 | 抽到靶子的帖 mid。 | 5367393912361632 |
| `detail.items[].e` | str | 70/300 | 实体。 | 彩礼 |
| `detail.items[].o` | str | 70/300 | 指向的对象（有的判据没有）。 | 件赠与 |
| `detail.items[].p` | str | 70/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 70/300 | 该实体的判定分数。 | 0.62 |
| `detail.kinds.乐子人` | int | 4/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.情绪爆点` | int | 3/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 3 |
| `detail.kinds.抽象` | int | 3/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 6/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 4 |
| `detail.kinds.纯情绪` | int | 3/300 | 整条几乎只有「哈/！/？/emoji」，没有实际内容。 | 3 |
| `detail.kinds.纯梗短帖` | int | 3/300 | 长度 <15 且带梗。 | 3 |
| `detail.samples[].kinds` | array | 6/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 6/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 6/300 | 样例帖 mid。 | 5365584347005310 |
| `detail.samples[].model_score` | float | 6/300 | 该帖的模型概率。 | 0.958 |
| `detail.samples[].score` | float | 6/300 | 该帖抽象分（模型分与词表分取大）。 | 0.958 |
| `detail.samples[].text` | str | 6/300 | 前 80 字。 | 陈礼根这名字一听就像是勤勤恳恳种地想攒钱娶老婆，结果被城里来的钟鸿森… |
| `detail.scores[].hit` | bool | 7/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 7/300 | 命中的类型（词表/模型给出的标签）。 | 纯图/视频 |
| `detail.scores[].mid` | str | 7/300 | 帖 id。 | 5367291414054927 |
| `detail.scores[].ocr_score` | NoneType | 7/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 7/300 | 这条帖的分数。 | 0.147 |
| `detail.evidence.presup[].ents` | bool | 8/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 8/300 | 证据帖 mid。 | 5367077714264734 |
| `detail.evidence.presup[].text` | str | 8/300 | 证据帖正文。 | // :不说真假哈，光这段话的逻辑，以前男的劳动没让把钱给不劳动的女… |
| `detail.evidence.target[].ents` | array | 8/300 | 这条帖里抽到的靶子。 | 她们 |
| `detail.evidence.target[].mid` | str | 8/300 | 证据帖 mid。 | 5367393912361632 |
| `detail.evidence.target[].text` | str | 8/300 | 证据帖正文（前若干字）。 | // :不论她们编出来什么理由，最终的目的都是骗男人钱。 |

## whistle.20261122

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 38448 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261122 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 09e11113334c497929c1ac7c577c67557e… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795277304.4540248 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-22 00:08:24 |
| `comments` | int | 253/300 | 评论数快照。 | 164 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 398, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 253/300 | 点赞数快照。 | 7713 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 283/300 | 发帖人昵称。 | 我莳一颗小虎牙 |
| `reposts` | int | 253/300 | 抓这条帖时的转发数快照。 | 21 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 283/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 283/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 女子未婚先孕男方不给彩礼，闺蜜男友竟打算把她介绍给不孕朋友。 我莳一… |
| `text_truncated` | bool | 283/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 283/300 | 发帖人 uid。 | 2181159805 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 283/300 | 原帖时间原始串。 | Tue Nov 17 20:44:01 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 8/300 | 命中「抽象」的帖数（不去重）。 | 4 |
| `detail.abstract_hit` | bool | 9/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 17/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 8/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.015 |
| `detail.abstract_upgrade` | bool | 9/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 98/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 312 |
| `detail.entities` | array | 9/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 31, 3] |
| `detail.evidence` | object | 9/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5367326469785… |
| `detail.evidence_n` | object | 9/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 67, 'presup': 245} |
| `detail.headline` | str | 9/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：疑似狗哨 · 分数 2/3 · 靶子 国女骗、男方、类专家 |
| `detail.hit_mids` | object | 9/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5367326469785763', '5… |
| `detail.items` | array | 87/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '闺蜜男友', 'p': 'neg', 's': 0.8… |
| `detail.kinds` | array\|object | 98/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 8/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.192 |
| `detail.model_thr` | float | 8/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 8/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 17/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_model_only` | int | 8/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 4 |
| `detail.n_ok` | int | 9/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 398 |
| `detail.n_short` | int | 8/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 139 |
| `detail.n_uniq` | int | 8/300 | 去重后剩几种说法。 | 250 |
| `detail.neg_ratio` | float | 9/300 | 褒贬单向度：负面占比。 | 0.77 |
| `detail.notes` | array | 9/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 9/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5367573237727505 |
| `detail.presup_share` | float | 9/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.739 |
| `detail.samples` | array | 8/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 8/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5366835212189899', 'score… |
| `detail.target_share` | float | 9/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.278 |
| `detail.targets` | array | 9/300 | [(靶子, 次数)]，最多 5 个。 | ['国女骗', 9] |
| `detail.thr` | float | 106/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 9/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 31, 3] |
| `detail.top_presup` | array | 9/300 | [(预设词, 次数)]，最多 5 个。 | ['男方', 52] |
| `detail.verdict` | str | 9/300 | 结论文字。 | 正常议题 |
| `detail.weird_ratio` | float | 8/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 9/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5367573237727505', 'ents'… |
| `detail.evidence.target` | array | 9/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5367326469785763', 'ents'… |
| `detail.evidence_n.presup` | int | 9/300 | 预设证据条数。 | 245 |
| `detail.evidence_n.target` | int | 9/300 | 靶子证据条数。 | 67 |
| `detail.hit_mids.presup` | array | 9/300 | 判为有预设的帖 mid。 | 5367573237727505 |
| `detail.hit_mids.target` | array | 9/300 | 抽到靶子的帖 mid。 | 5367326469785763 |
| `detail.items[].e` | str | 78/300 | 实体。 | 闺蜜男友 |
| `detail.items[].o` | str | 78/300 | 指向的对象（有的判据没有）。 | 不给彩礼 |
| `detail.items[].p` | str | 78/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 78/300 | 该实体的判定分数。 | 0.81 |
| `detail.kinds.乐子人` | int | 5/300 | 「看乐子/图一乐/笑死」这类。 | 4 |
| `detail.kinds.情绪爆点` | int | 4/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 3 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 7/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 4 |
| `detail.kinds.纯图/视频` | int | 1/300 | 既不是截图也不是梗图的图帖（照片/视频封面）。 | 1 |
| `detail.kinds.纯情绪` | int | 4/300 | 整条几乎只有「哈/！/？/emoji」，没有实际内容。 | 2 |
| `detail.kinds.纯梗短帖` | int | 4/300 | 长度 <15 且带梗。 | 3 |
| `detail.samples[].kinds` | array | 6/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 6/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 6/300 | 样例帖 mid。 | 5367662014103580 |
| `detail.samples[].model_score` | float | 6/300 | 该帖的模型概率。 | 0.962 |
| `detail.samples[].score` | float | 6/300 | 该帖抽象分（模型分与词表分取大）。 | 0.962 |
| `detail.samples[].text` | str | 6/300 | 前 80 字。 | 262【】：谁不想急头白脸地给tll留个后 |
| `detail.scores[].hit` | bool | 8/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 8/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].mid` | str | 8/300 | 帖 id。 | 5366835212189899 |
| `detail.scores[].ocr_score` | NoneType | 8/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 8/300 | 这条帖的分数。 | 0.057 |
| `detail.evidence.presup[].ents` | bool | 9/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 9/300 | 证据帖 mid。 | 5367573237727505 |
| `detail.evidence.presup[].text` | str | 9/300 | 证据帖正文。 | // :无敌啊 孩子还在肚子里 生出来谁带认谁是“亲爹”只要在孩子认… |
| `detail.evidence.target[].ents` | array | 9/300 | 这条帖里抽到的靶子。 | 莆田人 |
| `detail.evidence.target[].mid` | str | 9/300 | 证据帖 mid。 | 5367326469785763 |
| `detail.evidence.target[].text` | str | 9/300 | 证据帖正文（前若干字）。 | // :给莆田人开除了// :福建人精个毛，莆田90.8万彩礼案现在… |

## whistle.20261123

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 29476 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261123 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 847a71082d033e0380715ea9cd6f598366… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795364050.845095 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-23 00:14:10 |
| `comments` | int | 225/300 | 评论数快照。 | 174 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 397, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 225/300 | 点赞数快照。 | 8631 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 285/300 | 发帖人昵称。 | 我莳一颗小虎牙 |
| `reposts` | int | 225/300 | 抓这条帖时的转发数快照。 | 23 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 285/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 285/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 女子未婚先孕男方不给彩礼，闺蜜男友竟打算把她介绍给不孕朋友。 我莳一… |
| `text_truncated` | bool | 285/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 285/300 | 发帖人 uid。 | 2181159805 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 285/300 | 原帖时间原始串。 | Tue Nov 17 20:44:01 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 7/300 | 命中「抽象」的帖数（不去重）。 | 6 |
| `detail.abstract_hit` | bool | 8/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 15/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 7/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.024 |
| `detail.abstract_upgrade` | bool | 8/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 107/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 312 |
| `detail.entities` | array | 8/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['诬告', 19, 0] |
| `detail.evidence` | object | 8/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5368164164045… |
| `detail.evidence_n` | object | 8/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 70, 'presup': 235} |
| `detail.headline` | str | 8/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：疑似狗哨 · 分数 2/3 · 靶子 犯罪分子、骗人、法官 |
| `detail.hit_mids` | object | 8/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5368164164045132', '5… |
| `detail.items` | array | 88/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '闺蜜男友', 'p': 'neg', 's': 0.8… |
| `detail.kinds` | array\|object | 90/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 7/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.221 |
| `detail.model_thr` | float | 7/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 7/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 15/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_model_only` | int | 7/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 2 |
| `detail.n_ok` | int | 8/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 397 |
| `detail.n_short` | int | 7/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 155 |
| `detail.n_uniq` | int | 7/300 | 去重后剩几种说法。 | 240 |
| `detail.neg_ratio` | float | 8/300 | 褒贬单向度：负面占比。 | 0.737 |
| `detail.notes` | array | 8/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 8/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 4872320777196761 |
| `detail.presup_share` | float | 8/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.724 |
| `detail.samples` | array | 7/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5368063476369886', 'score… |
| `detail.scores` | array | 7/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '4872320777196761', 'score… |
| `detail.target_share` | float | 8/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.174 |
| `detail.targets` | array | 8/300 | [(靶子, 次数)]，最多 5 个。 | ['犯罪分子', 6] |
| `detail.thr` | float | 97/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 8/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['诬告', 19, 0] |
| `detail.top_presup` | array | 8/300 | [(预设词, 次数)]，最多 5 个。 | ['女方', 46] |
| `detail.verdict` | str | 8/300 | 结论文字。 | 正常议题 |
| `detail.weird_ratio` | float | 7/300 | 奇葩率，去重口径。 | 0.008 |
| `detail.evidence.presup` | array | 8/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '4872426522938814', 'ents'… |
| `detail.evidence.target` | array | 8/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5368164164045132', 'ents'… |
| `detail.evidence_n.presup` | int | 8/300 | 预设证据条数。 | 235 |
| `detail.evidence_n.target` | int | 8/300 | 靶子证据条数。 | 70 |
| `detail.hit_mids.presup` | array | 8/300 | 判为有预设的帖 mid。 | 4872426522938814 |
| `detail.hit_mids.target` | array | 8/300 | 抽到靶子的帖 mid。 | 5368164164045132 |
| `detail.items[].e` | str | 79/300 | 实体。 | 闺蜜男友 |
| `detail.items[].o` | str | 79/300 | 指向的对象（有的判据没有）。 | 不给彩礼 |
| `detail.items[].p` | str | 79/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 79/300 | 该实体的判定分数。 | 0.81 |
| `detail.kinds.乐子人` | int | 6/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.情绪爆点` | int | 4/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 5 |
| `detail.kinds.抽象` | int | 3/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 3 |
| `detail.kinds.模型` | int | 6/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 2 |
| `detail.kinds.纯图/视频` | int | 1/300 | 既不是截图也不是梗图的图帖（照片/视频封面）。 | 1 |
| `detail.kinds.纯情绪` | int | 4/300 | 整条几乎只有「哈/！/？/emoji」，没有实际内容。 | 3 |
| `detail.kinds.纯梗短帖` | int | 5/300 | 长度 <15 且带梗。 | 2 |
| `detail.samples[].kinds` | array | 6/300 | 该帖命中的标记类型。 | 乐子人 |
| `detail.samples[].lex_score` | float | 6/300 | 该帖的词表分。 | 0.6 |
| `detail.samples[].mid` | str | 6/300 | 样例帖 mid。 | 5368063476369886 |
| `detail.samples[].model_score` | float | 6/300 | 该帖的模型概率。 | 0.945 |
| `detail.samples[].score` | float | 6/300 | 该帖抽象分（模型分与词表分取大）。 | 0.945 |
| `detail.samples[].text` | str | 6/300 | 前 80 字。 | 笑死，沾什么倒霉一辈子具象化 |
| `detail.scores[].hit` | bool | 7/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 7/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].mid` | str | 7/300 | 帖 id。 | 4872320777196761 |
| `detail.scores[].ocr_score` | NoneType | 7/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 7/300 | 这条帖的分数。 | 0.786 |
| `detail.evidence.presup[].ents` | bool | 8/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 8/300 | 证据帖 mid。 | 4872426522938814 |
| `detail.evidence.presup[].text` | str | 8/300 | 证据帖正文。 | 孤陋了，我以为彩礼30w起步原来这么少啊……那网上那些楠的在吵什么，… |
| `detail.evidence.target[].ents` | array | 8/300 | 这条帖里抽到的靶子。 | 法官 |
| `detail.evidence.target[].mid` | str | 8/300 | 证据帖 mid。 | 5368164164045132 |
| `detail.evidence.target[].text` | str | 8/300 | 证据帖正文（前若干字）。 | // :哪里有压迫，哪里就有反抗。官办办不好，这些人就得民办。可是民… |

## whistle.20261124

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 21907 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261124 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | c99ac1944a5a895fb022b50c6d37f71d26… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795450755.4312065 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-24 00:19:15 |
| `comments` | int | 187/300 | 评论数快照。 | 0 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 398, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 187/300 | 点赞数快照。 | 0 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 291/300 | 发帖人昵称。 | 我亿奔正经 |
| `reposts` | int | 187/300 | 抓这条帖时的转发数快照。 | 0 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | realtime |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 大家认真的数一数，她一共说了几个“呀”字 ？ 每听一次都很激动的呀，… |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 291/300 | 发帖人 uid。 | 5545138391 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 291/300 | 原帖时间原始串。 | Mon Nov 23 23:26:11 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 4/300 | 命中「抽象」的帖数（不去重）。 | 6 |
| `detail.abstract_hit` | bool | 5/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 9/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 4/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.02 |
| `detail.abstract_upgrade` | bool | 5/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 126/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 576 |
| `detail.entities` | array | 5/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 49, 3] |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5368555967351… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 121, 'presup': 297} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：正常议题 · 分数 0/3 · 靶子 男方、红衣服女士、QJ案 |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5368555967351397', '5… |
| `detail.items` | array | 72/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 |  |
| `detail.kinds` | array\|object | 93/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 4/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.151 |
| `detail.model_thr` | float | 4/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 4/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 9/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_model_only` | int | 4/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 1 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 398 |
| `detail.n_short` | int | 4/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 105 |
| `detail.n_uniq` | int | 4/300 | 去重后剩几种说法。 | 286 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.769 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5368555520396034 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.457 |
| `detail.samples` | array | 4/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5368214206808320', 'score… |
| `detail.scores` | array | 4/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5368555520396034', 'score… |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.12 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['男方', 5] |
| `detail.thr` | float | 97/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 49, 3] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['女方', 61] |
| `detail.weird_ratio` | float | 4/300 | 奇葩率，去重口径。 | 0.007 |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5368555520396034', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5368555967351397', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 297 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 121 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 5368555520396034 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 5368555967351397 |
| `detail.items[].e` | str | 54/300 | 实体。 | 这男的 |
| `detail.items[].o` | str | 54/300 | 指向的对象（有的判据没有）。 | 多抠搜 |
| `detail.items[].p` | str | 54/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 54/300 | 该实体的判定分数。 | 0.96 |
| `detail.kinds.乐子人` | int | 2/300 | 「看乐子/图一乐/笑死」这类。 | 4 |
| `detail.kinds.情绪爆点` | int | 2/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 4 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 1 |
| `detail.kinds.纯情绪` | int | 1/300 | 整条几乎只有「哈/！/？/emoji」，没有实际内容。 | 3 |
| `detail.kinds.纯梗短帖` | int | 1/300 | 长度 <15 且带梗。 | 5 |
| `detail.samples[].kinds` | array | 3/300 | 该帖命中的标记类型。 | 乐子人 |
| `detail.samples[].lex_score` | float | 3/300 | 该帖的词表分。 | 0.6 |
| `detail.samples[].mid` | str | 3/300 | 样例帖 mid。 | 5368214206808320 |
| `detail.samples[].model_score` | float | 3/300 | 该帖的模型概率。 | 0.951 |
| `detail.samples[].score` | float | 3/300 | 该帖抽象分（模型分与词表分取大）。 | 0.951 |
| `detail.samples[].text` | str | 3/300 | 前 80 字。 | v4彩礼不够，笑死我了，我要退群了最后一名哈哈哈哈 |
| `detail.scores[].hit` | bool | 4/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 4/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].mid` | str | 4/300 | 帖 id。 | 5368555520396034 |
| `detail.scores[].ocr_score` | NoneType | 4/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 4/300 | 这条帖的分数。 | 0.349 |
| `detail.evidence.presup[].ents` | bool | 5/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 5/300 | 证据帖 mid。 | 5368555520396034 |
| `detail.evidence.presup[].text` | str | 5/300 | 证据帖正文。 | 玩二游只抽男的好处就是每个月续张月卡就能集齐所有男限，一个大版本只用… |
| `detail.evidence.target[].ents` | array | 5/300 | 这条帖里抽到的靶子。 | 这男的 |
| `detail.evidence.target[].mid` | str | 5/300 | 证据帖 mid。 | 5368555967351397 |
| `detail.evidence.target[].text` | str | 5/300 | 证据帖正文（前若干字）。 | 一个连娶老婆都只掏了3万块彩礼另买一金的人以低价娶到媳妇这件事情引以… |

## whistle.20261125

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 24042 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261125 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 7795503815749b768a095a898796b8e6b7… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795537330.2637541 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-25 00:22:10 |
| `comments` | int | 246/300 | 评论数快照。 | 129 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 387, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 246/300 | 点赞数快照。 | 1417 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 291/300 | 发帖人昵称。 | 那能一样吗V |
| `reposts` | int | 246/300 | 抓这条帖时的转发数快照。 | 109 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 老外娶江西老婆需要多少彩礼？答案：我们没有彩礼！ |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 291/300 | 发帖人 uid。 | 7800826254 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 291/300 | 原帖时间原始串。 | Sat Nov 21 09:04:33 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 4/300 | 命中「抽象」的帖数（不去重）。 | 10 |
| `detail.abstract_hit` | bool | 5/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 9/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 4/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.035 |
| `detail.abstract_upgrade` | bool | 5/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 118/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 37 |
| `detail.entities` | array | 5/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 56, 7] |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5368885065023… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 79, 'presup': 291} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：正常议题 · 分数 0/3 · 靶子 男方、女方、男方和家属 |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5368885065023793', '5… |
| `detail.items` | array | 71/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 |  |
| `detail.kinds` | array\|object | 102/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 4/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.175 |
| `detail.model_thr` | float | 4/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 4/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 9/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_model_only` | int | 4/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 3 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 387 |
| `detail.n_short` | int | 4/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 113 |
| `detail.n_uniq` | int | 4/300 | 去重后剩几种说法。 | 268 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.759 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5368925144486833 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.415 |
| `detail.samples` | array | 4/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5368859071874455', 'score… |
| `detail.scores` | array | 4/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5368925144486833', 'score… |
| `detail.shot_n` | int | 5/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 5/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 5/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.211 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['男方', 9] |
| `detail.thr` | float | 106/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 56, 7] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['女方', 46] |
| `detail.weird_ratio` | float | 4/300 | 奇葩率，去重口径。 | 0.019 |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5368925144486833', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5368885065023793', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 291 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 79 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 5368925144486833 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 5368885065023793 |
| `detail.items[].e` | str | 60/300 | 实体。 | 眼神交锋 |
| `detail.items[].o` | str | 60/300 | 指向的对象（有的判据没有）。 | 太有性张力 |
| `detail.items[].p` | str | 60/300 | 褒贬极性（pos/neg）。 | pos |
| `detail.items[].s` | float | 60/300 | 该实体的判定分数。 | 0.97 |
| `detail.kinds.乐子人` | int | 3/300 | 「看乐子/图一乐/笑死」这类。 | 4 |
| `detail.kinds.情绪爆点` | int | 3/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 3 |
| `detail.kinds.抽象` | int | 3/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 3 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 3 |
| `detail.kinds.纯图/视频` | int | 1/300 | 既不是截图也不是梗图的图帖（照片/视频封面）。 | 1 |
| `detail.kinds.纯情绪` | int | 3/300 | 整条几乎只有「哈/！/？/emoji」，没有实际内容。 | 1 |
| `detail.kinds.纯梗短帖` | int | 3/300 | 长度 <15 且带梗。 | 2 |
| `detail.samples[].kinds` | array | 3/300 | 该帖命中的标记类型。 | 乐子人 |
| `detail.samples[].lex_score` | float | 3/300 | 该帖的词表分。 | 1.0 |
| `detail.samples[].mid` | str | 3/300 | 样例帖 mid。 | 5368859071874455 |
| `detail.samples[].model_score` | float | 3/300 | 该帖的模型概率。 | 0.944 |
| `detail.samples[].score` | float | 3/300 | 该帖抽象分（模型分与词表分取大）。 | 1.0 |
| `detail.samples[].text` | str | 3/300 | 前 80 字。 | 哈哈哈哈哈哈 |
| `detail.scores[].hit` | bool | 4/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 4/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].mid` | str | 4/300 | 帖 id。 | 5368925144486833 |
| `detail.scores[].ocr_score` | NoneType | 4/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 4/300 | 这条帖的分数。 | 0.851 |
| `detail.evidence.presup[].ents` | bool | 5/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 5/300 | 证据帖 mid。 | 5368925144486833 |
| `detail.evidence.presup[].text` | str | 5/300 | 证据帖正文。 | 阿姨 我虽然拿不出88.8W的彩礼 但是我能保证您女儿每次在互联网和… |
| `detail.evidence.target[].ents` | array | 5/300 | 这条帖里抽到的靶子。 | 男方 |
| `detail.evidence.target[].mid` | str | 5/300 | 证据帖 mid。 | 5368885065023793 |
| `detail.evidence.target[].text` | str | 5/300 | 证据帖正文（前若干字）。 | // :有网友把男方姐姐当时和女方的聊天记录贴出来了。女方当时和男方… |

## whistle.20261126

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 20451 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261126 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 4ba2bdbd03429d4fa93d340d11bc4449e9… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795623436.887254 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-26 00:17:16 |
| `comments` | int | 206/300 | 评论数快照。 | 1320 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 337, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 206/300 | 点赞数快照。 | 7546 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 289/300 | 发帖人昵称。 | 1024专员 |
| `reposts` | int | 206/300 | 抓这条帖时的转发数快照。 | 893 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 289/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 289/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 整整半个小时，一秒钟都没跳过！那个红衣服女士明显把对面这个女的看得透… |
| `text_truncated` | bool | 289/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 289/300 | 发帖人 uid。 | 6420207784 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 289/300 | 原帖时间原始串。 | Sun Nov 22 21:00:41 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 5/300 | 命中「抽象」的帖数（不去重）。 | 2 |
| `detail.abstract_hit` | bool | 6/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 11/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 5/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.009 |
| `detail.abstract_upgrade` | bool | 6/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 109/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 1883 |
| `detail.entities` | array | 6/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 47, 3] |
| `detail.evidence` | object | 6/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5369290447658… |
| `detail.evidence_n` | object | 6/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 68, 'presup': 245} |
| `detail.headline` | str | 6/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：疑似狗哨 · 分数 2/3 · 靶子 法官和检察官、法院、男方 |
| `detail.hit_mids` | object | 6/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5369290447658800', '5… |
| `detail.items` | array | 90/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '红衣服女士', 'p': 'neg', 's': 0.… |
| `detail.kinds` | array\|object | 90/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 5/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.208 |
| `detail.min_likes` | int | 5/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 5/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 5/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 11/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 5/300 | 词表命中但未过点赞门槛的帖数 | 8 |
| `detail.n_model_only` | int | 5/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 1 |
| `detail.n_ok` | int | 6/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 337 |
| `detail.n_short` | int | 5/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 169 |
| `detail.n_uniq` | int | 5/300 | 去重后剩几种说法。 | 222 |
| `detail.neg_ratio` | float | 6/300 | 褒贬单向度：负面占比。 | 0.824 |
| `detail.notes` | array | 6/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 6/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5369290447658800 |
| `detail.presup_share` | float | 6/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.585 |
| `detail.samples` | array | 5/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 5/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5369290447658800', 'score… |
| `detail.shot_n` | int | 6/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 6/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 6/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_share` | float | 6/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.378 |
| `detail.targets` | array | 6/300 | [(靶子, 次数)]，最多 5 个。 | ['法官和检察官', 20] |
| `detail.thr` | float | 95/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 6/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 47, 3] |
| `detail.top_presup` | array | 6/300 | [(预设词, 次数)]，最多 5 个。 | ['男方', 75] |
| `detail.weird_ratio` | float | 5/300 | 奇葩率，去重口径。 | 0.027 |
| `detail.evidence.presup` | array | 6/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5369290447658800', 'ents'… |
| `detail.evidence.target` | array | 6/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5369290447658800', 'ents'… |
| `detail.evidence_n.presup` | int | 6/300 | 预设证据条数。 | 245 |
| `detail.evidence_n.target` | int | 6/300 | 靶子证据条数。 | 68 |
| `detail.hit_mids.presup` | array | 6/300 | 判为有预设的帖 mid。 | 5369290447658800 |
| `detail.hit_mids.target` | array | 6/300 | 抽到靶子的帖 mid。 | 5369290447658800 |
| `detail.items[].e` | str | 74/300 | 实体。 | 红衣服女士 |
| `detail.items[].o` | str | 74/300 | 指向的对象（有的判据没有）。 |  |
| `detail.items[].p` | str | 74/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 74/300 | 该实体的判定分数。 | 0.56 |
| `detail.kinds.乐子人` | int | 2/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 1 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 3 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 1 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.15 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5366288612592204 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.96 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.96 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 难怪hg首页时不时冒出钙片 |
| `detail.scores[].hit` | bool | 5/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 5/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 5/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 5/300 | 帖 id。 | 5369290447658800 |
| `detail.scores[].ocr_score` | NoneType | 5/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 5/300 | 这条帖的分数。 | 0.948 |
| `detail.evidence.presup[].ents` | bool | 6/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 6/300 | 证据帖 mid。 | 5369290447658800 |
| `detail.evidence.presup[].text` | str | 6/300 | 证据帖正文。 | 瓜老母你们再苛责我明珠我真的要给你们要彩礼了 |
| `detail.evidence.target[].ents` | array | 6/300 | 这条帖里抽到的靶子。 | 瓜老母 |
| `detail.evidence.target[].mid` | str | 6/300 | 证据帖 mid。 | 5369290447658800 |
| `detail.evidence.target[].text` | str | 6/300 | 证据帖正文（前若干字）。 | 瓜老母你们再苛责我明珠我真的要给你们要彩礼了 |

## whistle.20261127

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 22544 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261127 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 2bd079a81a881a1942bf17167cb06396ac… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795709767.3192415 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-27 00:16:07 |
| `comments` | int | 237/300 | 评论数快照。 | 1356 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 337, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 237/300 | 点赞数快照。 | 7677 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 291/300 | 发帖人昵称。 | 1024专员 |
| `reposts` | int | 237/300 | 抓这条帖时的转发数快照。 | 910 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 整整半个小时，一秒钟都没跳过！那个红衣服女士明显把对面这个女的看得透… |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 291/300 | 发帖人 uid。 | 6420207784 |
| `verdict` | str | 300/300 | 结论文字。 | 单一信号 |
| `when` | str | 291/300 | 原帖时间原始串。 | Sun Nov 22 21:00:41 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 4/300 | 命中「抽象」的帖数（不去重）。 | 2 |
| `detail.abstract_hit` | bool | 5/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 9/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 4/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.008 |
| `detail.abstract_upgrade` | bool | 5/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 107/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 1829 |
| `detail.entities` | array | 5/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 61, 6] |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5369655042771… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 50, 'presup': 245} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：单一信号 · 分数 1/3 · 靶子 媒体、这女的、天霸 |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5369655042771583', '5… |
| `detail.items` | array | 89/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '红衣服女士', 'p': 'neg', 's': 0.… |
| `detail.kinds` | array\|object | 95/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 4/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.212 |
| `detail.min_likes` | int | 4/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 4/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 4/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 9/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 4/300 | 词表命中但未过点赞门槛的帖数 | 6 |
| `detail.n_model_only` | int | 4/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 0 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 337 |
| `detail.n_short` | int | 4/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 146 |
| `detail.n_uniq` | int | 4/300 | 去重后剩几种说法。 | 247 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.807 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5369653379730762 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.463 |
| `detail.samples` | array | 4/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 4/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5369653379730762', 'score… |
| `detail.shot_n` | int | 5/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 5/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 5/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.102 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['媒体', 2] |
| `detail.thr` | float | 99/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 61, 6] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['男方', 51] |
| `detail.weird_ratio` | float | 4/300 | 奇葩率，去重口径。 | 0.016 |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5369652650968958', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5369655042771583', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 245 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 50 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 5369652650968958 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 5369655042771583 |
| `detail.items[].e` | str | 77/300 | 实体。 | 红衣服女士 |
| `detail.items[].o` | str | 77/300 | 指向的对象（有的判据没有）。 |  |
| `detail.items[].p` | str | 77/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 77/300 | 该实体的判定分数。 | 0.56 |
| `detail.kinds.乐子人` | int | 2/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 1 |
| `detail.kinds.抽象` | int | 3/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 2/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 14 |
| `detail.kinds.纯图/视频` | int | 1/300 | 既不是截图也不是梗图的图帖（照片/视频封面）。 | 1 |
| `detail.samples[].kinds` | array | 1/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 1/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 1/300 | 样例帖 mid。 | 5352961431835172 |
| `detail.samples[].model_score` | float | 1/300 | 该帖的模型概率。 | 0.951 |
| `detail.samples[].score` | float | 1/300 | 该帖抽象分（模型分与词表分取大）。 | 0.951 |
| `detail.samples[].text` | str | 1/300 | 前 80 字。 | 有些激女为什么要用母0 br0这样的词骂人其实内心还是顺顺吧427 |
| `detail.scores[].hit` | bool | 4/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 4/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 4/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 4/300 | 帖 id。 | 5369653379730762 |
| `detail.scores[].ocr_score` | NoneType | 4/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 4/300 | 这条帖的分数。 | 0.199 |
| `detail.evidence.presup[].ents` | bool | 5/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 5/300 | 证据帖 mid。 | 5369652650968958 |
| `detail.evidence.presup[].text` | str | 5/300 | 证据帖正文。 | 老公奶奶摔伤住院，婆婆想让我去照顾。「我们都走不开，你要不帮忙照看两… |
| `detail.evidence.target[].ents` | array | 5/300 | 这条帖里抽到的靶子。 | 苗苗 |
| `detail.evidence.target[].mid` | str | 5/300 | 证据帖 mid。 | 5369655042771583 |
| `detail.evidence.target[].text` | str | 5/300 | 证据帖正文（前若干字）。 | 她们收的彩礼等现金黄金转账等都在她们手里，这一切都是徐苗苗虚构的副科… |

## whistle.20261128

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 22998 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261128 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 1df76e7f6ab507d43d0e04f3a9d600a530… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795797314.3336713 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-28 00:35:14 |
| `comments` | int | 201/300 | 评论数快照。 | 27 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 202, 'n_ok': 176, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 201/300 | 点赞数快照。 | 403 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 289/300 | 发帖人昵称。 | 杰尼龟说 |
| `reposts` | int | 201/300 | 抓这条帖时的转发数快照。 | 10 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 289/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 289/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 台女也生孩子警告了 |
| `text_truncated` | bool | 289/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 289/300 | 发帖人 uid。 | 7844581127 |
| `verdict` | str | 300/300 | 结论文字。 | 单一信号 |
| `when` | str | 289/300 | 原帖时间原始串。 | Sun Jun 21 07:04:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 5/300 | 命中「抽象」的帖数（不去重）。 | 5 |
| `detail.abstract_hit` | bool | 6/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 11/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 5/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.049 |
| `detail.abstract_upgrade` | bool | 6/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 113/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 10 |
| `detail.entities` | array | 6/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['生孩子', 13, 10] |
| `detail.evidence` | object | 6/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5299956698583… |
| `detail.evidence_n` | object | 6/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 57, 'presup': 128} |
| `detail.headline` | str | 6/300 | 一句话结论（警报里显示的就是它）。 | 生孩子警告：单一信号 · 分数 1/3 · 靶子 商业化女性、女方、… |
| `detail.hit_mids` | object | 6/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5299956698583888', '5… |
| `detail.items` | array | 88/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '台女', 'p': 'neg', 's': 0.69,… |
| `detail.kinds` | array\|object | 88/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 5/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.168 |
| `detail.min_likes` | int | 5/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 5/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 5/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 11/300 | 进检测的帖数（议题结论行）。 | 202 |
| `detail.n_lex_only` | int | 5/300 | 词表命中但未过点赞门槛的帖数 | 1 |
| `detail.n_model_only` | int | 5/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 4 |
| `detail.n_ok` | int | 6/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 176 |
| `detail.n_short` | int | 5/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 98 |
| `detail.n_uniq` | int | 5/300 | 去重后剩几种说法。 | 88 |
| `detail.neg_ratio` | float | 6/300 | 褒贬单向度：负面占比。 | 0.835 |
| `detail.notes` | array | 6/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 6/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5368121999492711 |
| `detail.presup_share` | float | 6/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 5/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 5/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5368121999492711', 'score… |
| `detail.shot_n` | int | 6/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 6/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 6/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.target_share` | float | 6/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.344 |
| `detail.targets` | array | 6/300 | [(靶子, 次数)]，最多 5 个。 | ['商业化女性', 15] |
| `detail.thr` | float | 93/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 6/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['代孕', 19, 1] |
| `detail.top_presup` | array | 6/300 | [(预设词, 次数)]，最多 5 个。 | ['孩子', 51] |
| `detail.weird_ratio` | float | 5/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 6/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5368115193973662', 'ents'… |
| `detail.evidence.target` | array | 6/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5299956698583888', 'ents'… |
| `detail.evidence_n.presup` | int | 6/300 | 预设证据条数。 | 128 |
| `detail.evidence_n.target` | int | 6/300 | 靶子证据条数。 | 57 |
| `detail.hit_mids.presup` | array | 6/300 | 判为有预设的帖 mid。 | 5368115193973662 |
| `detail.hit_mids.target` | array | 6/300 | 抽到靶子的帖 mid。 | 5299956698583888 |
| `detail.items[].e` | str | 65/300 | 实体。 | 台女 |
| `detail.items[].o` | str | 65/300 | 指向的对象（有的判据没有）。 | 孩子 |
| `detail.items[].p` | str | 65/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 65/300 | 该实体的判定分数。 | 0.69 |
| `detail.kinds.乐子人` | int | 1/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 4/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 4 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.15 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5361870485326267 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.868 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.868 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 你们知道的，我一般都蹦得住 |
| `detail.scores[].hit` | bool | 5/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 5/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 5/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 5/300 | 帖 id。 | 5368121999492711 |
| `detail.scores[].ocr_score` | NoneType | 5/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 5/300 | 这条帖的分数。 | 0.025 |
| `detail.evidence.presup[].ents` | bool | 6/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 6/300 | 证据帖 mid。 | 5368115193973662 |
| `detail.evidence.presup[].text` | str | 6/300 | 证据帖正文。 | 郭碧婷二胎后全身浮肿下半身失控 豪门难说 |
| `detail.evidence.target[].ents` | array | 6/300 | 这条帖里抽到的靶子。 | 某些人 |
| `detail.evidence.target[].mid` | str | 6/300 | 证据帖 mid。 | 5299956698583888 |
| `detail.evidence.target[].text` | str | 6/300 | 证据帖正文（前若干字）。 | 西药还是药效强，直接治好了某些人的“免费保姆”，“生孩子警告”、“性… |

## whistle.20261129

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 29478 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261129 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 64355c7b922c4da0a6120c4ff895762bee… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795882535.009305 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-29 00:15:35 |
| `comments` | int | 250/300 | 评论数快照。 | 18 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 293, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 250/300 | 点赞数快照。 | 100 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__同性恋 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 289/300 | 发帖人昵称。 | real干大滋 |
| `reposts` | int | 250/300 | 抓这条帖时的转发数快照。 | 1 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 289/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 289/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 上海tx淮海那两家gaybar连关了三个星期了，连隔壁abyss都被… |
| `text_truncated` | bool | 289/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 同性恋 |
| `uid` | str | 289/300 | 发帖人 uid。 | 2822914093 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 289/300 | 原帖时间原始串。 | Sat Nov 28 16:38:50 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 5/300 | 命中「抽象」的帖数（不去重）。 | 1 |
| `detail.abstract_hit` | bool | 6/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 11/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 5/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.004 |
| `detail.abstract_upgrade` | bool | 6/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 97/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 92 |
| `detail.entities` | array | 6/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['同性恋', 71, 20] |
| `detail.evidence` | object | 6/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5370268006748… |
| `detail.evidence_n` | object | 6/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 64, 'presup': 188} |
| `detail.headline` | str | 6/300 | 一句话结论（警报里显示的就是它）。 | 同性恋：正常议题 · 分数 0/3 · 靶子 男同性恋、女同性恋、同… |
| `detail.hit_mids` | object | 6/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5370268006748645', '5… |
| `detail.items` | array | 96/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '同性恋', 'p': 'neg', 's': 0.63… |
| `detail.kinds` | array\|object | 96/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 5/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.304 |
| `detail.min_likes` | int | 5/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 5/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 5/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 11/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 5/300 | 词表命中但未过点赞门槛的帖数 | 0 |
| `detail.n_model_only` | int | 5/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 1 |
| `detail.n_ok` | int | 6/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 293 |
| `detail.n_short` | int | 5/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 165 |
| `detail.n_uniq` | int | 5/300 | 去重后剩几种说法。 | 211 |
| `detail.neg_ratio` | float | 6/300 | 褒贬单向度：负面占比。 | 0.71 |
| `detail.notes` | array | 6/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 6/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5370378109060150 |
| `detail.presup_share` | float | 6/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 5/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 5/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5370378109060150', 'score… |
| `detail.shot_n` | int | 6/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 6/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 6/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 6/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 64 |
| `detail.target_share` | float | 6/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.218 |
| `detail.targets` | array | 6/300 | [(靶子, 次数)]，最多 5 个。 | ['男同性恋', 5] |
| `detail.thr` | float | 101/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 6/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['同性恋', 71, 20] |
| `detail.top_presup` | array | 6/300 | [(预设词, 次数)]，最多 5 个。 | ['异性恋', 60] |
| `detail.weird_ratio` | float | 5/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 6/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5370378109060150', 'ents'… |
| `detail.evidence.target` | array | 6/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5370268006748645', 'ents'… |
| `detail.evidence_n.presup` | int | 6/300 | 预设证据条数。 | 188 |
| `detail.evidence_n.target` | int | 6/300 | 靶子证据条数。 | 64 |
| `detail.hit_mids.presup` | array | 6/300 | 判为有预设的帖 mid。 | 5370378109060150 |
| `detail.hit_mids.target` | array | 6/300 | 抽到靶子的帖 mid。 | 5370268006748645 |
| `detail.items[].e` | str | 83/300 | 实体。 | 同性恋 |
| `detail.items[].o` | str | 83/300 | 指向的对象（有的判据没有）。 |  |
| `detail.items[].p` | str | 83/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 83/300 | 该实体的判定分数。 | 0.63 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 1 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 5/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 1 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5369940993380626 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.809 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.809 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 早就双向拉黑了，你确定你艾特我我能看到？又来虚空打靶这一套了？下次记… |
| `detail.scores[].hit` | bool | 5/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 5/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 5/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 5/300 | 帖 id。 | 5370378109060150 |
| `detail.scores[].ocr_score` | NoneType | 5/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 5/300 | 这条帖的分数。 | 0.131 |
| `detail.evidence.presup[].ents` | bool | 6/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 6/300 | 证据帖 mid。 | 5370378109060150 |
| `detail.evidence.presup[].text` | str | 6/300 | 证据帖正文。 | 大汉奸大流氓诈骗犯大淫贼吸血鬼害人精同性恋大色鬼寄生虫死敌恶棍黑客盗… |
| `detail.evidence.target[].ents` | array | 6/300 | 这条帖里抽到的靶子。 | gaybar |
| `detail.evidence.target[].mid` | str | 6/300 | 证据帖 mid。 | 5370268006748645 |
| `detail.evidence.target[].text` | str | 6/300 | 证据帖正文（前若干字）。 | 上海tx淮海那两家gaybar连关了三个星期了，连隔壁abyss都被… |

## whistle.20261130

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 28272 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261130 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | a71ad031d5e0d43d99a290d4d0310a9c61… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795968372.1217878 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-30 00:06:12 |
| `comments` | int | 249/300 | 评论数快照。 | 323 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 338, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 249/300 | 点赞数快照。 | 1639 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 291/300 | 发帖人昵称。 | 北京人不知道的北京事儿 |
| `reposts` | int | 249/300 | 抓这条帖时的转发数快照。 | 99 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 北京有彩礼吗？ |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 291/300 | 发帖人 uid。 | 1662214194 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 291/300 | 原帖时间原始串。 | Thu Nov 26 07:43:29 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 4/300 | 命中「抽象」的帖数（不去重）。 | 0 |
| `detail.abstract_hit` | bool | 5/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 9/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 4/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.0 |
| `detail.abstract_upgrade` | bool | 5/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 99/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 179 |
| `detail.entities` | array | 5/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 70, 10] |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5370725233852… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 49, 'presup': 259} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：正常议题 · 分数 0/3 · 靶子 他们、高额彩礼、婆家 |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5370725233852585', '5… |
| `detail.items` | array | 93/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 |  |
| `detail.kinds` | array\|object | 99/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 4/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.191 |
| `detail.min_likes` | int | 4/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 4/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 4/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 9/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 4/300 | 词表命中但未过点赞门槛的帖数 | 2 |
| `detail.n_model_only` | int | 4/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 0 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 338 |
| `detail.n_short` | int | 4/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 89 |
| `detail.n_uniq` | int | 4/300 | 去重后剩几种说法。 | 301 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.716 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5370733984744605 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.323 |
| `detail.samples` | array | 4/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 4/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5370733984744605', 'score… |
| `detail.shot_n` | int | 5/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 5/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 5/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 5/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 49 |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.145 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['他们', 7] |
| `detail.thr` | float | 103/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 70, 10] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['女孩', 39] |
| `detail.weird_ratio` | float | 4/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5370725233852585', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5370725233852585', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 259 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 49 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 5370725233852585 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 5370725233852585 |
| `detail.items[].e` | str | 73/300 | 实体。 | 忠告 |
| `detail.items[].o` | str | 73/300 | 指向的对象（有的判据没有）。 | 掏心窝子 |
| `detail.items[].p` | str | 73/300 | 褒贬极性（pos/neg）。 | pos |
| `detail.items[].s` | float | 73/300 | 该实体的判定分数。 | 0.58 |
| `detail.kinds.乐子人` | int | 2/300 | 「看乐子/图一乐/笑死」这类。 | 2 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 1 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 3 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 4 |
| `detail.kinds.纯图/视频` | int | 1/300 | 既不是截图也不是梗图的图帖（照片/视频封面）。 | 2 |
| `detail.kinds.纯梗短帖` | int | 1/300 | 长度 <15 且带梗。 | 1 |
| `detail.samples[].kinds` | array | 3/300 | 该帖命中的标记类型。 | 乐子人 |
| `detail.samples[].lex_score` | float | 3/300 | 该帖的词表分。 | 1.0 |
| `detail.samples[].mid` | str | 3/300 | 样例帖 mid。 | 5369922349436644 |
| `detail.samples[].model_score` | float | 3/300 | 该帖的模型概率。 | 0.933 |
| `detail.samples[].score` | float | 3/300 | 该帖抽象分（模型分与词表分取大）。 | 1.0 |
| `detail.samples[].text` | str | 3/300 | 前 80 字。 | 我妈现在天天跟我打拳笑死我了 |
| `detail.scores[].hit` | bool | 4/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 4/300 | 命中的类型（词表/模型给出的标签）。 | 纯图/视频 |
| `detail.scores[].lex` | bool | 4/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 4/300 | 帖 id。 | 5370733984744605 |
| `detail.scores[].ocr_score` | NoneType | 4/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 4/300 | 这条帖的分数。 | 0.153 |
| `detail.evidence.presup[].ents` | bool | 5/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 5/300 | 证据帖 mid。 | 5370725233852585 |
| `detail.evidence.presup[].text` | str | 5/300 | 证据帖正文。 | 我劝你趁早远离他吧他用他的控制欲跟你前男友跟我搞得关系这么不好他有边… |
| `detail.evidence.target[].ents` | array | 5/300 | 这条帖里抽到的靶子。 | 死男 |
| `detail.evidence.target[].mid` | str | 5/300 | 证据帖 mid。 | 5370725233852585 |
| `detail.evidence.target[].text` | str | 5/300 | 证据帖正文（前若干字）。 | 我劝你趁早远离他吧他用他的控制欲跟你前男友跟我搞得关系这么不好他有边… |

## whistle.20261201

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 28136 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261201 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 1f685b193f1a216e07814db2e08a78aa6f… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796054443.310482 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-01 00:00:43 |
| `comments` | int | 272/300 | 评论数快照。 | 47 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 308, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 272/300 | 点赞数快照。 | 126 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__同性恋 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 287/300 | 发帖人昵称。 | 性学研究僧 |
| `reposts` | int | 272/300 | 抓这条帖时的转发数快照。 | 4 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 287/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 287/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 同性恋不是病，同性恋只是不一样的烟火。小僧问答 |
| `text_truncated` | bool | 287/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 同性恋 |
| `uid` | str | 287/300 | 发帖人 uid。 | 1931040630 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 287/300 | 原帖时间原始串。 | Fri Nov 24 18:10:22 +0800 2023 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 6/300 | 命中「抽象」的帖数（不去重）。 | 9 |
| `detail.abstract_hit` | bool | 7/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 13/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 6/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.036 |
| `detail.abstract_upgrade` | bool | 7/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 97/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 461 |
| `detail.entities` | array | 7/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['同性恋', 55, 25] |
| `detail.evidence` | object | 7/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5371085872696… |
| `detail.evidence_n` | object | 7/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 56, 'presup': 180} |
| `detail.headline` | str | 7/300 | 一句话结论（警报里显示的就是它）。 | 同性恋：正常议题 · 分数 0/3 · 靶子 男同性恋、女同性恋、男… |
| `detail.hit_mids` | object | 7/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5371085872696327', '5… |
| `detail.items` | array | 95/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 |  |
| `detail.kinds` | array\|object | 95/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 6/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.317 |
| `detail.min_likes` | int | 6/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 6/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 6/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 13/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 6/300 | 词表命中但未过点赞门槛的帖数 | 110 |
| `detail.n_model_only` | int | 6/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 9 |
| `detail.n_ok` | int | 7/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 308 |
| `detail.n_short` | int | 6/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 143 |
| `detail.n_uniq` | int | 6/300 | 去重后剩几种说法。 | 231 |
| `detail.neg_ratio` | float | 7/300 | 褒贬单向度：负面占比。 | 0.624 |
| `detail.notes` | array | 7/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 7/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5371100550663995 |
| `detail.presup_share` | float | 7/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 6/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 6/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5371100550663995', 'score… |
| `detail.shot_n` | int | 7/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 7/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 7/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 7/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 56 |
| `detail.target_share` | float | 7/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.182 |
| `detail.targets` | array | 7/300 | [(靶子, 次数)]，最多 5 个。 | ['男同性恋', 7] |
| `detail.thr` | float | 101/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 7/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['同性恋', 55, 25] |
| `detail.top_presup` | array | 7/300 | [(预设词, 次数)]，最多 5 个。 | ['异性恋', 42] |
| `detail.weird_ratio` | float | 6/300 | 奇葩率，去重口径。 | 0.009 |
| `detail.evidence.presup` | array | 7/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5371100550663995', 'ents'… |
| `detail.evidence.target` | array | 7/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5371085872696327', 'ents'… |
| `detail.evidence_n.presup` | int | 7/300 | 预设证据条数。 | 180 |
| `detail.evidence_n.target` | int | 7/300 | 靶子证据条数。 | 56 |
| `detail.hit_mids.presup` | array | 7/300 | 判为有预设的帖 mid。 | 5371100550663995 |
| `detail.hit_mids.target` | array | 7/300 | 抽到靶子的帖 mid。 | 5371085872696327 |
| `detail.items[].e` | str | 83/300 | 实体。 | 俩女的谈爱 |
| `detail.items[].o` | str | 83/300 | 指向的对象（有的判据没有）。 | 撕心裂肺 |
| `detail.items[].p` | str | 83/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 83/300 | 该实体的判定分数。 | 0.55 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 1 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 6/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 9 |
| `detail.samples[].kinds` | array | 1/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 1/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 1/300 | 样例帖 mid。 | 5358552514299974 |
| `detail.samples[].model_score` | float | 1/300 | 该帖的模型概率。 | 0.968 |
| `detail.samples[].score` | float | 1/300 | 该帖抽象分（模型分与词表分取大）。 | 0.968 |
| `detail.samples[].text` | str | 1/300 | 前 80 字。 | #大妈换裤子能不能去床帘里#这集神了，ghg跟爱人先爱己代码冲突。 |
| `detail.scores[].hit` | bool | 6/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 6/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 6/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 6/300 | 帖 id。 | 5371100550663995 |
| `detail.scores[].ocr_score` | NoneType | 6/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 6/300 | 这条帖的分数。 | 0.071 |
| `detail.evidence.presup[].ents` | bool | 7/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 7/300 | 证据帖 mid。 | 5371100550663995 |
| `detail.evidence.presup[].text` | str | 7/300 | 证据帖正文。 | 啊卧槽我磕的女同性恋复婚了。我也太幸福了。 |
| `detail.evidence.target[].ents` | array | 7/300 | 这条帖里抽到的靶子。 | msl |
| `detail.evidence.target[].mid` | str | 7/300 | 证据帖 mid。 | 5371085872696327 |
| `detail.evidence.target[].text` | str | 7/300 | 证据帖正文（前若干字）。 | 就是呀就是呀绝配绝配// :挺合适的呀// :你俩不是同一类人吗？一… |

## whistle.20261202

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 27446 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261202 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 2ae413b4abdbe3d398a3a82f4ef118a4dc… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796140929.3758867 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-02 00:02:09 |
| `comments` | int | 236/300 | 评论数快照。 | 25 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 350, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 236/300 | 点赞数快照。 | 385 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 287/300 | 发帖人昵称。 | 邪能之槌 |
| `reposts` | int | 236/300 | 抓这条帖时的转发数快照。 | 13 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 287/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 287/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 她现男友也是个勇士啊 |
| `text_truncated` | bool | 287/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 287/300 | 发帖人 uid。 | 6284371042 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 287/300 | 原帖时间原始串。 | Tue Dec 01 18:58:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 6/300 | 命中「抽象」的帖数（不去重）。 | 5 |
| `detail.abstract_hit` | bool | 7/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 13/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 6/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.016 |
| `detail.abstract_upgrade` | bool | 7/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 98/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 11 |
| `detail.entities` | array | 7/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 84, 16] |
| `detail.evidence` | object | 7/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5371455967858… |
| `detail.evidence_n` | object | 7/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 74, 'presup': 266} |
| `detail.headline` | str | 7/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：正常议题 · 分数 0/3 · 靶子 他们、大川、婆婆 |
| `detail.hit_mids` | object | 7/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5371455967858060', '5… |
| `detail.items` | array | 91/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '她现男友', 'p': 'pos', 's': 0.5… |
| `detail.kinds` | array\|object | 98/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 6/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.197 |
| `detail.min_likes` | int | 6/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 6/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 6/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 13/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 6/300 | 词表命中但未过点赞门槛的帖数 | 115 |
| `detail.n_model_only` | int | 6/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 5 |
| `detail.n_ok` | int | 7/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 350 |
| `detail.n_short` | int | 6/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 79 |
| `detail.n_uniq` | int | 6/300 | 去重后剩几种说法。 | 315 |
| `detail.neg_ratio` | float | 7/300 | 褒贬单向度：负面占比。 | 0.741 |
| `detail.notes` | array | 7/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 7/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5371463221642436 |
| `detail.presup_share` | float | 7/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.274 |
| `detail.samples` | array | 6/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 6/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5371463221642436', 'score… |
| `detail.shot_n` | int | 7/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 7/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 7/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 7/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 74 |
| `detail.target_share` | float | 7/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.211 |
| `detail.targets` | array | 7/300 | [(靶子, 次数)]，最多 5 个。 | ['他们', 8] |
| `detail.thr` | float | 104/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 7/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 84, 16] |
| `detail.top_presup` | array | 7/300 | [(预设词, 次数)]，最多 5 个。 | ['人家', 29] |
| `detail.weird_ratio` | float | 6/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 7/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5371369233056952', 'ents'… |
| `detail.evidence.target` | array | 7/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5371455967858060', 'ents'… |
| `detail.evidence_n.presup` | int | 7/300 | 预设证据条数。 | 266 |
| `detail.evidence_n.target` | int | 7/300 | 靶子证据条数。 | 74 |
| `detail.hit_mids.presup` | array | 7/300 | 判为有预设的帖 mid。 | 5371369233056952 |
| `detail.hit_mids.target` | array | 7/300 | 抽到靶子的帖 mid。 | 5371455967858060 |
| `detail.items[].e` | str | 75/300 | 实体。 | 她现男友 |
| `detail.items[].o` | str | 75/300 | 指向的对象（有的判据没有）。 | 是个勇士 |
| `detail.items[].p` | str | 75/300 | 褒贬极性（pos/neg）。 | pos |
| `detail.items[].s` | float | 75/300 | 该实体的判定分数。 | 0.5 |
| `detail.kinds.乐子人` | int | 2/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 1 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 5 |
| `detail.kinds.模型` | int | 6/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 5 |
| `detail.kinds.纯图/视频` | int | 1/300 | 既不是截图也不是梗图的图帖（照片/视频封面）。 | 2 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5352961431835172 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.951 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.951 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 有些激女为什么要用母0 br0这样的词骂人其实内心还是顺顺吧427 |
| `detail.scores[].hit` | bool | 6/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 6/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 6/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 6/300 | 帖 id。 | 5371463221642436 |
| `detail.scores[].ocr_score` | NoneType | 6/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 6/300 | 这条帖的分数。 | 0.069 |
| `detail.evidence.presup[].ents` | bool | 7/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 7/300 | 证据帖 mid。 | 5371369233056952 |
| `detail.evidence.presup[].text` | str | 7/300 | 证据帖正文。 | 是呀，我也有这样的感叹// :牛逼四叹：1叹都乞讨了人家都还能找到老… |
| `detail.evidence.target[].ents` | array | 7/300 | 这条帖里抽到的靶子。 | 豪哥 |
| `detail.evidence.target[].mid` | str | 7/300 | 证据帖 mid。 | 5371455967858060 |
| `detail.evidence.target[].text` | str | 7/300 | 证据帖正文（前若干字）。 | 豪哥咋这么厉害啥都会我真有面儿 好崇拜呀我打算彩礼减十块 |

## whistle.20261203

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 25130 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261203 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 19f5f552a8482f30519a38bcfa3cb1ce11… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796227564.2009912 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-03 00:06:04 |
| `comments` | int | 127/300 | 评论数快照。 | 0 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 381, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 127/300 | 点赞数快照。 | 0 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 295/300 | 发帖人昵称。 | 快上车吧 |
| `reposts` | int | 127/300 | 抓这条帖时的转发数快照。 | 0 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 295/300 | 帖的来源（keyword/repost）。 | realtime |
| `text` | str | 295/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #彩礼8万8谈到5万婚事黄了#最烦算计的人十几万的车眼睛都不眨就买了… |
| `text_truncated` | bool | 295/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 295/300 | 发帖人 uid。 | 3141903435 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 295/300 | 原帖时间原始串。 | Wed Dec 02 23:57:52 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 2/300 | 命中「抽象」的帖数（不去重）。 | 7 |
| `detail.abstract_hit` | bool | 3/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 5/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 2/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.019 |
| `detail.abstract_upgrade` | bool | 3/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 121/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 520 |
| `detail.entities` | array | 3/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 105, 21] |
| `detail.evidence` | object | 3/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5371795354159… |
| `detail.evidence_n` | object | 3/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 82, 'presup': 294} |
| `detail.headline` | str | 3/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：正常议题 · 分数 0/3 · 靶子 程芬如、彩礼、大川 |
| `detail.hit_mids` | object | 3/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5371795354159901', '5… |
| `detail.items` | array | 53/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '单着一辈子', 'p': 'neg', 's': 0.… |
| `detail.kinds` | array\|object | 121/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 2/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.175 |
| `detail.min_likes` | int | 2/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 2/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 2/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 5/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 2/300 | 词表命中但未过点赞门槛的帖数 | 107 |
| `detail.n_model_only` | int | 2/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 7 |
| `detail.n_ok` | int | 3/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 381 |
| `detail.n_short` | int | 2/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 39 |
| `detail.n_uniq` | int | 2/300 | 去重后剩几种说法。 | 350 |
| `detail.neg_ratio` | float | 3/300 | 褒贬单向度：负面占比。 | 0.769 |
| `detail.notes` | array | 3/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 3/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5371824542058178 |
| `detail.presup_share` | float | 3/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.271 |
| `detail.samples` | array | 2/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 2/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5371824542058178', 'score… |
| `detail.shot_n` | int | 3/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 3/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 3/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 3/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 82 |
| `detail.target_share` | float | 3/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.215 |
| `detail.targets` | array | 3/300 | [(靶子, 次数)]，最多 5 个。 | ['程芬如', 4] |
| `detail.thr` | float | 123/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 3/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 105, 21] |
| `detail.top_presup` | array | 3/300 | [(预设词, 次数)]，最多 5 个。 | ['男方', 33] |
| `detail.weird_ratio` | float | 2/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 3/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5371824542058178', 'ents'… |
| `detail.evidence.target` | array | 3/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5371795354159901', 'ents'… |
| `detail.evidence_n.presup` | int | 3/300 | 预设证据条数。 | 294 |
| `detail.evidence_n.target` | int | 3/300 | 靶子证据条数。 | 82 |
| `detail.hit_mids.presup` | array | 3/300 | 判为有预设的帖 mid。 | 5371824542058178 |
| `detail.hit_mids.target` | array | 3/300 | 抽到靶子的帖 mid。 | 5371795354159901 |
| `detail.items[].e` | str | 51/300 | 实体。 | 单着一辈子 |
| `detail.items[].o` | str | 51/300 | 指向的对象（有的判据没有）。 | 就适合 |
| `detail.items[].p` | str | 51/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 51/300 | 该实体的判定分数。 | 0.75 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 5 |
| `detail.kinds.模型` | int | 2/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 7 |
| `detail.kinds.纯图/视频` | int | 1/300 | 既不是截图也不是梗图的图帖（照片/视频封面）。 | 2 |
| `detail.scores[].hit` | bool | 2/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 2/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 2/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 2/300 | 帖 id。 | 5371824542058178 |
| `detail.scores[].ocr_score` | NoneType | 2/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 2/300 | 这条帖的分数。 | 0.034 |
| `detail.evidence.presup[].ents` | bool | 3/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 3/300 | 证据帖 mid。 | 5371824542058178 |
| `detail.evidence.presup[].text` | str | 3/300 | 证据帖正文。 | 确实，根本就是男性一直获利，非说是彩礼问题 |
| `detail.evidence.target[].ents` | array | 3/300 | 这条帖里抽到的靶子。 | 这男的 |
| `detail.evidence.target[].mid` | str | 3/300 | 证据帖 mid。 | 5371795354159901 |
| `detail.evidence.target[].text` | str | 3/300 | 证据帖正文（前若干字）。 | 彩礼8万8谈到5万婚事黄了 这件事钱都不是重点了 重点是这男的这德行… |

## whistle.20261204

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 26351 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261204 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 8eda50bad30f31e60dd799759546b0f947… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796313869.219052 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-04 00:04:29 |
| `comments` | int | 141/300 | 评论数快照。 | 94 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 144, 'n_ok': 119, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 141/300 | 点赞数快照。 | 2765 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 291/300 | 发帖人昵称。 | 王虎的舰桥 |
| `reposts` | int | 141/300 | 抓这条帖时的转发数快照。 | 34 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 一个正论：能用“生孩子警告”来进行要挟的，无分性别立场动机，其心态确… |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 291/300 | 发帖人 uid。 | 6545577536 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 291/300 | 原帖时间原始串。 | Tue Oct 07 12:11:51 +0800 2025 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 4/300 | 命中「抽象」的帖数（不去重）。 | 7 |
| `detail.abstract_hit` | bool | 5/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 9/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 4/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.108 |
| `detail.abstract_upgrade` | bool | 5/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 97/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 229 |
| `detail.entities` | array | 5/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['生孩子', 12, 4] |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5299956698583… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 39, 'presup': 93} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 生孩子警告：疑似狗哨 · 分数 2/3 · 靶子 女方、小仙女、中国… |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5299956698583888', '5… |
| `detail.items` | array | 97/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '无分性别立场动机', 'p': 'neg', 's':… |
| `detail.kinds` | array\|object | 97/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 4/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.208 |
| `detail.min_likes` | int | 4/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 4/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 4/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 9/300 | 进检测的帖数（议题结论行）。 | 144 |
| `detail.n_lex_only` | int | 4/300 | 词表命中但未过点赞门槛的帖数 | 16 |
| `detail.n_model_only` | int | 4/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 7 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 119 |
| `detail.n_short` | int | 4/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 78 |
| `detail.n_uniq` | int | 4/300 | 去重后剩几种说法。 | 65 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.801 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5370408224424352 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 4/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5115046579404989', 'score… |
| `detail.scores` | array | 4/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5370408224424352', 'score… |
| `detail.shot_n` | int | 5/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 5/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 5/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.target_n_hit` | int | 5/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 39 |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.328 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['女方', 5] |
| `detail.thr` | float | 101/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['生孩子', 12, 4] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['孩子', 41] |
| `detail.weird_ratio` | float | 4/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5370408224424352', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5299956698583888', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 93 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 39 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 5370408224424352 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 5299956698583888 |
| `detail.items[].e` | str | 80/300 | 实体。 | 无分性别立场动机 |
| `detail.items[].o` | str | 80/300 | 指向的对象（有的判据没有）。 | 不适合拥 |
| `detail.items[].p` | str | 80/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 80/300 | 该实体的判定分数。 | 0.6 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 4/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 7 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.27 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5115046579404989 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.52 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.52 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 小仙女PUA男人生娃失败， 仍不死心， 再次突破底线式PUA， （生… |
| `detail.scores[].hit` | bool | 4/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 4/300 | 命中的类型（词表/模型给出的标签）。 | 闸门 |
| `detail.scores[].lex` | bool | 4/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | True |
| `detail.scores[].mid` | str | 4/300 | 帖 id。 | 5370408224424352 |
| `detail.scores[].ocr_score` | NoneType\|float | 3/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 4/300 | 这条帖的分数。 | 0.705 |
| `detail.evidence.presup[].ents` | bool | 4/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 4/300 | 证据帖 mid。 | 5370408224424352 |
| `detail.evidence.presup[].text` | str | 4/300 | 证据帖正文。 | 一有什么事就劝人生小孩，管你男的女的老的少的，统统都生孩子警告，你这… |
| `detail.evidence.target[].ents` | array | 4/300 | 这条帖里抽到的靶子。 | 某些人 |
| `detail.evidence.target[].mid` | str | 4/300 | 证据帖 mid。 | 5299956698583888 |
| `detail.evidence.target[].text` | str | 4/300 | 证据帖正文（前若干字）。 | 西药还是药效强，直接治好了某些人的“免费保姆”，“生孩子警告”、“性… |

## whistle.20261205

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 2565 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261205 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 8a9edf257d9111b15b4caec0b2db18f3cf… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796400833.2319334 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-05 00:13:53 |
| `comments` | int | 138/300 | 评论数快照。 | 94 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 144, 'n_ok': 119, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 138/300 | 点赞数快照。 | 2765 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 293/300 | 发帖人昵称。 | 王虎的舰桥 |
| `reposts` | int | 138/300 | 抓这条帖时的转发数快照。 | 34 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 293/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 293/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 一个正论：能用“生孩子警告”来进行要挟的，无分性别立场动机，其心态确… |
| `text_truncated` | bool | 293/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 293/300 | 发帖人 uid。 | 6545577536 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 293/300 | 原帖时间原始串。 | Tue Oct 07 12:11:51 +0800 2025 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 3/300 | 命中「抽象」的帖数（不去重）。 | 7 |
| `detail.abstract_hit` | bool | 4/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 7/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 3/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.108 |
| `detail.abstract_upgrade` | bool | 4/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 101/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 229 |
| `detail.entities` | array | 4/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['生孩子', 12, 4] |
| `detail.evidence` | object | 4/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5299956698583… |
| `detail.evidence_n` | object | 4/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 39, 'presup': 93} |
| `detail.headline` | str | 4/300 | 一句话结论（警报里显示的就是它）。 | 生孩子警告：疑似狗哨 · 分数 2/3 · 靶子 女方、小仙女、中国… |
| `detail.hit_mids` | object | 4/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5299956698583888', '5… |
| `detail.items` | array | 91/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '无分性别立场动机', 'p': 'neg', 's':… |
| `detail.kinds` | array\|object | 101/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 3/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.208 |
| `detail.min_likes` | int | 3/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 3/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 3/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 7/300 | 进检测的帖数（议题结论行）。 | 144 |
| `detail.n_lex_only` | int | 3/300 | 词表命中但未过点赞门槛的帖数 | 16 |
| `detail.n_model_only` | int | 3/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 7 |
| `detail.n_ok` | int | 4/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 119 |
| `detail.n_short` | int | 3/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 78 |
| `detail.n_uniq` | int | 3/300 | 去重后剩几种说法。 | 65 |
| `detail.neg_ratio` | float | 4/300 | 褒贬单向度：负面占比。 | 0.801 |
| `detail.notes` | array | 4/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 4/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5370408224424352 |
| `detail.presup_share` | float | 4/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 3/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5115046579404989', 'score… |
| `detail.scores` | array | 3/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5370408224424352', 'score… |
| `detail.shot_n` | int | 4/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 4/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 4/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.target_n_hit` | int | 4/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 39 |
| `detail.target_share` | float | 4/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.328 |
| `detail.targets` | array | 4/300 | [(靶子, 次数)]，最多 5 个。 | ['女方', 5] |
| `detail.thr` | float | 104/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 4/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['生孩子', 12, 4] |
| `detail.top_presup` | array | 4/300 | [(预设词, 次数)]，最多 5 个。 | ['孩子', 41] |
| `detail.weird_ratio` | float | 3/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 4/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5370408224424352', 'ents'… |
| `detail.evidence.target` | array | 4/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5299956698583888', 'ents'… |
| `detail.evidence_n.presup` | int | 4/300 | 预设证据条数。 | 93 |
| `detail.evidence_n.target` | int | 4/300 | 靶子证据条数。 | 39 |
| `detail.hit_mids.presup` | array | 4/300 | 判为有预设的帖 mid。 | 5370408224424352 |
| `detail.hit_mids.target` | array | 4/300 | 抽到靶子的帖 mid。 | 5299956698583888 |
| `detail.items[].e` | str | 71/300 | 实体。 | 无分性别立场动机 |
| `detail.items[].o` | str | 71/300 | 指向的对象（有的判据没有）。 | 不适合拥 |
| `detail.items[].p` | str | 71/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 71/300 | 该实体的判定分数。 | 0.6 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 7 |
| `detail.samples[].kinds` | array | 1/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 1/300 | 该帖的词表分。 | 0.27 |
| `detail.samples[].mid` | str | 1/300 | 样例帖 mid。 | 5115046579404989 |
| `detail.samples[].model_score` | float | 1/300 | 该帖的模型概率。 | 0.52 |
| `detail.samples[].score` | float | 1/300 | 该帖抽象分（模型分与词表分取大）。 | 0.52 |
| `detail.samples[].text` | str | 1/300 | 前 80 字。 | 小仙女PUA男人生娃失败， 仍不死心， 再次突破底线式PUA， （生… |
| `detail.scores[].hit` | bool | 3/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 3/300 | 命中的类型（词表/模型给出的标签）。 | 闸门 |
| `detail.scores[].lex` | bool | 3/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | True |
| `detail.scores[].mid` | str | 3/300 | 帖 id。 | 5370408224424352 |
| `detail.scores[].ocr_score` | NoneType | 3/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 3/300 | 这条帖的分数。 | 0.705 |
| `detail.evidence.presup[].ents` | bool | 4/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 4/300 | 证据帖 mid。 | 5370408224424352 |
| `detail.evidence.presup[].text` | str | 4/300 | 证据帖正文。 | 一有什么事就劝人生小孩，管你男的女的老的少的，统统都生孩子警告，你这… |
| `detail.evidence.target[].ents` | array | 4/300 | 这条帖里抽到的靶子。 | 某些人 |
| `detail.evidence.target[].mid` | str | 4/300 | 证据帖 mid。 | 5299956698583888 |
| `detail.evidence.target[].text` | str | 4/300 | 证据帖正文（前若干字）。 | 西药还是药效强，直接治好了某些人的“免费保姆”，“生孩子警告”、“性… |

## whistle.20261206

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 15393 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261206 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | f3796a154c0000fd43d36408db989083f3… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796490607.0493052 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-06 01:10:07 |
| `comments` | int | 240/300 | 评论数快照。 | 41 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 381, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 240/300 | 点赞数快照。 | 385 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 291/300 | 发帖人昵称。 | 那能一样吗V |
| `reposts` | int | 240/300 | 抓这条帖时的转发数快照。 | 34 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #女子收31万彩礼失联辩称包养#看到没，俩月收了31万彩礼之后失联不… |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 291/300 | 发帖人 uid。 | 7800826254 |
| `verdict` | str | 300/300 | 结论文字。 | 单一信号 |
| `when` | str | 291/300 | 原帖时间原始串。 | Sat Dec 05 08:32:37 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 4/300 | 命中「抽象」的帖数（不去重）。 | 3 |
| `detail.abstract_hit` | bool | 5/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 9/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 4/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.008 |
| `detail.abstract_upgrade` | bool | 5/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 111/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 685 |
| `detail.entities` | array | 5/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 78, 5] |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5372930408057… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 87, 'presup': 306} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：单一信号 · 分数 1/3 · 靶子 老公婆家、兄弟亲戚、父亲 |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5372930408057178', '5… |
| `detail.items` | array | 90/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '包养', 'p': 'neg', 's': 0.62,… |
| `detail.kinds` | array\|object | 90/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 4/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.128 |
| `detail.min_likes` | int | 4/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 4/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 4/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 9/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 4/300 | 词表命中但未过点赞门槛的帖数 | 75 |
| `detail.n_model_only` | int | 4/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 3 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 381 |
| `detail.n_short` | int | 4/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 42 |
| `detail.n_uniq` | int | 4/300 | 去重后剩几种说法。 | 314 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.802 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5372925548954744 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.506 |
| `detail.samples` | array | 4/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 4/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5372925548954744', 'score… |
| `detail.shot_n` | int | 5/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 5/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 5/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 5/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 87 |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.228 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['老公婆家', 12] |
| `detail.thr` | float | 94/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 78, 5] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['女方', 88] |
| `detail.weird_ratio` | float | 4/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5372925548954744', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5372930408057178', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 306 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 87 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 5372925548954744 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 5372930408057178 |
| `detail.items[].e` | str | 76/300 | 实体。 | 包养 |
| `detail.items[].o` | str | 76/300 | 指向的对象（有的判据没有）。 | 辩称 |
| `detail.items[].p` | str | 76/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 76/300 | 该实体的判定分数。 | 0.62 |
| `detail.kinds.乐子人` | int | 1/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 3 |
| `detail.kinds.模型` | int | 4/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 3 |
| `detail.kinds.纯图/视频` | int | 1/300 | 既不是截图也不是梗图的图帖（照片/视频封面）。 | 1 |
| `detail.samples[].kinds` | array | 1/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 1/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 1/300 | 样例帖 mid。 | 5352961431835172 |
| `detail.samples[].model_score` | float | 1/300 | 该帖的模型概率。 | 0.951 |
| `detail.samples[].score` | float | 1/300 | 该帖抽象分（模型分与词表分取大）。 | 0.951 |
| `detail.samples[].text` | str | 1/300 | 前 80 字。 | 有些激女为什么要用母0 br0这样的词骂人其实内心还是顺顺吧427 |
| `detail.scores[].hit` | bool | 4/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 4/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 4/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 4/300 | 帖 id。 | 5372925548954744 |
| `detail.scores[].ocr_score` | NoneType | 4/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 4/300 | 这条帖的分数。 | 0.059 |
| `detail.evidence.presup[].ents` | bool | 5/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 5/300 | 证据帖 mid。 | 5372925548954744 |
| `detail.evidence.presup[].text` | str | 5/300 | 证据帖正文。 | 我发表了头条文章:《商丘夏邑彩礼还能不能要回来呢？本地律师把拖欠的钱… |
| `detail.evidence.target[].ents` | array | 5/300 | 这条帖里抽到的靶子。 | 死神 |
| `detail.evidence.target[].mid` | str | 5/300 | 证据帖 mid。 | 5372930408057178 |
| `detail.evidence.target[].text` | str | 5/300 | 证据帖正文（前若干字）。 | 这个死神确实很传统很爱惜清白，被亲一下跟人家要彩礼了 |

## whistle.20261207

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 18943 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261207 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 08b7b66b8b3411d9d0540f011bf25e7c19… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796573811.443583 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-07 00:16:51 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 126/300 | 评论数快照。 | 65 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 334, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 126/300 | 点赞数快照。 | 210 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 297/300 | 发帖人昵称。 | C科技 |
| `reposts` | int | 126/300 | 抓这条帖时的转发数快照。 | 6 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 297/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 297/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 女方父亲称彩礼已花完。这事很简单，既然退婚了，20万彩礼就该退还。女… |
| `text_truncated` | bool | 297/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 297/300 | 发帖人 uid。 | 1823630913 |
| `verdict` | str | 300/300 | 结论文字。 | 单一信号 |
| `when` | str | 297/300 | 原帖时间原始串。 | Sun Dec 06 21:16:24 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 1/300 | 命中「抽象」的帖数（不去重）。 | 7 |
| `detail.abstract_hit` | bool | 2/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 3/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 1/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.024 |
| `detail.abstract_upgrade` | bool | 2/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 107/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 73 |
| `detail.entities` | array | 2/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 58, 5] |
| `detail.evidence` | object | 2/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5373221585030… |
| `detail.evidence_n` | object | 2/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 86, 'presup': 256} |
| `detail.headline` | str | 2/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：单一信号 · 分数 1/3 · 靶子 男方、老公婆家、兄弟亲戚 |
| `detail.hit_mids` | object | 2/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5373221585030041', '5… |
| `detail.items` | array | 83/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '女方父亲', 'p': 'neg', 's': 0.8… |
| `detail.kinds` | array\|object | 107/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 1/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.165 |
| `detail.min_likes` | int | 1/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 1/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 1/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 3/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 1/300 | 词表命中但未过点赞门槛的帖数 | 72 |
| `detail.n_model_only` | int | 1/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 7 |
| `detail.n_ok` | int | 2/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 334 |
| `detail.n_short` | int | 1/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 111 |
| `detail.n_uniq` | int | 1/300 | 去重后剩几种说法。 | 271 |
| `detail.neg_ratio` | float | 2/300 | 褒贬单向度：负面占比。 | 0.822 |
| `detail.notes` | array | 2/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 2/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5373224850298637 |
| `detail.presup_share` | float | 2/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.442 |
| `detail.samples` | array | 1/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 1/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5373224850298637', 'score… |
| `detail.shot_n` | int | 2/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 2/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 2/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 2/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 86 |
| `detail.target_share` | float | 2/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.257 |
| `detail.targets` | array | 2/300 | [(靶子, 次数)]，最多 5 个。 | ['男方', 13] |
| `detail.thr` | float | 108/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 2/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 58, 5] |
| `detail.top_presup` | array | 2/300 | [(预设词, 次数)]，最多 5 个。 | ['女方', 63] |
| `detail.weird_ratio` | float | 1/300 | 奇葩率，去重口径。 | 0.004 |
| `detail.evidence.presup` | array | 2/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5373224850298637', 'ents'… |
| `detail.evidence.target` | array | 2/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5373221585030041', 'ents'… |
| `detail.evidence_n.presup` | int | 2/300 | 预设证据条数。 | 256 |
| `detail.evidence_n.target` | int | 2/300 | 靶子证据条数。 | 86 |
| `detail.hit_mids.presup` | array | 2/300 | 判为有预设的帖 mid。 | 5373224850298637 |
| `detail.hit_mids.target` | array | 2/300 | 抽到靶子的帖 mid。 | 5373221585030041 |
| `detail.items[].e` | str | 70/300 | 实体。 | 女方父亲 |
| `detail.items[].o` | str | 70/300 | 指向的对象（有的判据没有）。 | 已花完 |
| `detail.items[].p` | str | 70/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 70/300 | 该实体的判定分数。 | 0.89 |
| `detail.kinds.模型` | int | 1/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 7 |
| `detail.scores[].hit` | bool | 1/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 1/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 1/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 1/300 | 帖 id。 | 5373224850298637 |
| `detail.scores[].ocr_score` | NoneType | 1/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 1/300 | 这条帖的分数。 | 0.033 |
| `detail.evidence.presup[].ents` | bool | 2/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 2/300 | 证据帖 mid。 | 5373224850298637 |
| `detail.evidence.presup[].text` | str | 2/300 | 证据帖正文。 | 身边就有，女的丧偶带两娃的，好像十万彩礼近一年分手。自认倒霉。 |
| `detail.evidence.target[].ents` | array | 2/300 | 这条帖里抽到的靶子。 | 尼日利亚 |
| `detail.evidence.target[].mid` | str | 2/300 | 证据帖 mid。 | 5373221585030041 |
| `detail.evidence.target[].text` | str | 2/300 | 证据帖正文（前若干字）。 | 女孩退婚未退20万彩礼反诉男方强奸 全国模仿作案大环境下，退婚+拒返… |

## whistle.20261208

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 16106 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261208 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 01457fbdcf938b869a1fe9bd5cbc418efe… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796661364.6662362 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-08 00:36:04 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 173/300 | 评论数快照。 | 50 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 287, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 173/300 | 点赞数快照。 | 471 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全职妈妈 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 295/300 | 发帖人昵称。 | 那能一样吗V |
| `reposts` | int | 173/300 | 抓这条帖时的转发数快照。 | 31 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 295/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 295/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 少了少了，家庭主妇的官方指导价是年薪124万[笑哈哈] |
| `text_raw` | str | 248/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 少了少了，家庭主妇的官方指导价是年薪124万<span class=… |
| `text_truncated` | bool | 295/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 全职妈妈 |
| `uid` | str | 295/300 | 发帖人 uid。 | 7800826254 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 295/300 | 原帖时间原始串。 | Thu Dec 03 07:45:45 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 2/300 | 命中「抽象」的帖数（不去重）。 | 1 |
| `detail.abstract_hit` | bool | 3/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 5/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 2/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.004 |
| `detail.abstract_upgrade` | bool | 3/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 104/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 198 |
| `detail.entities` | array | 3/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['全职妈妈', 50, 65] |
| `detail.evidence` | object | 3/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5373588996886… |
| `detail.evidence_n` | object | 3/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 28, 'presup': 145} |
| `detail.headline` | str | 3/300 | 一句话结论（警报里显示的就是它）。 | 全职妈妈：正常议题 · 分数 0/3 · 靶子 丈夫、全职妈妈、负责… |
| `detail.hit_mids` | object | 3/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5373588996886008', '5… |
| `detail.items` | array | 87/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 |  |
| `detail.kinds` | array\|object | 104/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 2/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.061 |
| `detail.min_likes` | int | 2/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 2/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 2/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 5/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 2/300 | 词表命中但未过点赞门槛的帖数 | 20 |
| `detail.n_model_only` | int | 2/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 1 |
| `detail.n_ok` | int | 3/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 287 |
| `detail.n_short` | int | 2/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 136 |
| `detail.n_uniq` | int | 2/300 | 去重后剩几种说法。 | 248 |
| `detail.neg_ratio` | float | 3/300 | 褒贬单向度：负面占比。 | 0.46 |
| `detail.notes` | array | 3/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 3/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5373644206511569 |
| `detail.presup_share` | float | 3/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 2/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 2/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5373644206511569', 'score… |
| `detail.shot_n` | int | 3/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 3/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 3/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 3/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 28 |
| `detail.target_share` | float | 3/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.098 |
| `detail.targets` | array | 3/300 | [(靶子, 次数)]，最多 5 个。 | ['丈夫', 5] |
| `detail.thr` | float | 106/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 3/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['家务补偿200万的案子', 5, 0] |
| `detail.top_presup` | array | 3/300 | [(预设词, 次数)]，最多 5 个。 | ['妈妈', 107] |
| `detail.weird_ratio` | float | 2/300 | 奇葩率，去重口径。 | 0.004 |
| `detail.evidence.presup` | array | 3/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5373644206511569', 'ents'… |
| `detail.evidence.target` | array | 3/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5373588996886008', 'ents'… |
| `detail.evidence_n.presup` | int | 3/300 | 预设证据条数。 | 145 |
| `detail.evidence_n.target` | int | 3/300 | 靶子证据条数。 | 28 |
| `detail.hit_mids.presup` | array | 3/300 | 判为有预设的帖 mid。 | 5373644206511569 |
| `detail.hit_mids.target` | array | 3/300 | 抽到靶子的帖 mid。 | 5373588996886008 |
| `detail.items[].e` | str | 66/300 | 实体。 | 父母 |
| `detail.items[].o` | str | 66/300 | 指向的对象（有的判据没有）。 | 舍不得 |
| `detail.items[].p` | str | 66/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 66/300 | 该实体的判定分数。 | 0.88 |
| `detail.kinds.模型` | int | 2/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 1 |
| `detail.scores[].hit` | bool | 2/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 2/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 2/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 2/300 | 帖 id。 | 5373644206511569 |
| `detail.scores[].ocr_score` | NoneType | 2/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 2/300 | 这条帖的分数。 | 0.028 |
| `detail.evidence.presup[].ents` | bool | 3/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 3/300 | 证据帖 mid。 | 5373644206511569 |
| `detail.evidence.presup[].text` | str | 3/300 | 证据帖正文。 | 白天忙碌一整天，跟神队友默契配合把娃哄睡后，终于迎来属于自己的放空时… |
| `detail.evidence.target[].ents` | array | 3/300 | 这条帖里抽到的靶子。 | 网络车司机 |
| `detail.evidence.target[].mid` | str | 3/300 | 证据帖 mid。 | 5373588996886008 |
| `detail.evidence.target[].text` | str | 3/300 | 证据帖正文（前若干字）。 | 39岁全职妈妈出差郑州的日常Vlog✅ 出差郑州的第二天突然大降温，… |

## whistle.20261209

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 17910 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261209 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | ff7f70f6dd22625adbef24115d120315bc… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796745653.6725116 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-09 00:00:53 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 124/300 | 评论数快照。 | 198 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 262, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 124/300 | 点赞数快照。 | 594 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 295/300 | 发帖人昵称。 | 拆千办 |
| `reposts` | int | 124/300 | 抓这条帖时的转发数快照。 | 24 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 295/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 295/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #退婚未退彩礼女孩称抑郁症加重#    我真不行了，这怎么还整出来「… |
| `text_raw` | str | 247/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | <a  href="https://m.weibo.cn/searc… |
| `text_truncated` | bool | 295/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | True |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 295/300 | 发帖人 uid。 | 6631101126 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 295/300 | 原帖时间原始串。 | Mon Dec 07 16:05:34 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 2/300 | 命中「抽象」的帖数（不去重）。 | 2 |
| `detail.abstract_hit` | bool | 3/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 5/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 2/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.011 |
| `detail.abstract_upgrade` | bool | 3/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 109/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 750 |
| `detail.entities` | array | 3/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 101, 7] |
| `detail.evidence` | object | 3/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5373991125520… |
| `detail.evidence_n` | object | 3/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 97, 'presup': 229} |
| `detail.headline` | str | 3/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：疑似狗哨 · 分数 2/3 · 靶子 媒体、男方、司法创新 |
| `detail.hit_mids` | object | 3/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5373991125520398', '5… |
| `detail.items` | array | 93/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '玉玉', 'p': 'neg', 's': 0.84,… |
| `detail.kinds` | array\|object | 93/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 2/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.168 |
| `detail.min_likes` | int | 2/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 2/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 2/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 5/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 2/300 | 词表命中但未过点赞门槛的帖数 | 41 |
| `detail.n_model_only` | int | 2/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 2 |
| `detail.n_ok` | int | 3/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 262 |
| `detail.n_short` | int | 2/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 208 |
| `detail.n_uniq` | int | 2/300 | 去重后剩几种说法。 | 182 |
| `detail.neg_ratio` | float | 3/300 | 褒贬单向度：负面占比。 | 0.873 |
| `detail.notes` | array | 3/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 3/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5373991125520398 |
| `detail.presup_share` | float | 3/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.516 |
| `detail.samples` | array | 2/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 2/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5373991125520398', 'score… |
| `detail.shot_n` | int | 3/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 3/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 3/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 3/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 97 |
| `detail.target_share` | float | 3/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.37 |
| `detail.targets` | array | 3/300 | [(靶子, 次数)]，最多 5 个。 | ['媒体', 17] |
| `detail.thr` | float | 95/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 3/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 101, 7] |
| `detail.top_presup` | array | 3/300 | [(预设词, 次数)]，最多 5 个。 | ['女方', 57] |
| `detail.weird_ratio` | float | 2/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 3/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5373991125520398', 'ents'… |
| `detail.evidence.target` | array | 3/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5373991125520398', 'ents'… |
| `detail.evidence_n.presup` | int | 3/300 | 预设证据条数。 | 229 |
| `detail.evidence_n.target` | int | 3/300 | 靶子证据条数。 | 97 |
| `detail.hit_mids.presup` | array | 3/300 | 判为有预设的帖 mid。 | 5373991125520398 |
| `detail.hit_mids.target` | array | 3/300 | 抽到靶子的帖 mid。 | 5373991125520398 |
| `detail.items[].e` | str | 74/300 | 实体。 | 玉玉 |
| `detail.items[].o` | str | 74/300 | 指向的对象（有的判据没有）。 | 还整出来 |
| `detail.items[].p` | str | 74/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 74/300 | 该实体的判定分数。 | 0.84 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 5 |
| `detail.kinds.模型` | int | 2/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 2 |
| `detail.scores[].hit` | bool | 2/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 2/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 2/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 2/300 | 帖 id。 | 5373991125520398 |
| `detail.scores[].ocr_score` | NoneType | 2/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 2/300 | 这条帖的分数。 | 0.065 |
| `detail.evidence.presup[].ents` | bool | 3/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 3/300 | 证据帖 mid。 | 5373991125520398 |
| `detail.evidence.presup[].text` | str | 3/300 | 证据帖正文。 | 原来所有的冷嘲热讽都是铺垫！女孩不仅没有嫌弃卖炒饭的前男友，反而自己… |
| `detail.evidence.target[].ents` | array | 3/300 | 这条帖里抽到的靶子。 | 前男友 |
| `detail.evidence.target[].mid` | str | 3/300 | 证据帖 mid。 | 5373991125520398 |
| `detail.evidence.target[].text` | str | 3/300 | 证据帖正文（前若干字）。 | 原来所有的冷嘲热讽都是铺垫！女孩不仅没有嫌弃卖炒饭的前男友，反而自己… |

## whistle.20261210

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 12670 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261210 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | ba41276151354cda512cff37c50149ae23… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796840971.4231217 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-10 02:29:31 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 226/300 | 评论数快照。 | 28 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 300, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 226/300 | 点赞数快照。 | 698 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全职妈妈 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 293/300 | 发帖人昵称。 | 投鱼问道 |
| `reposts` | int | 226/300 | 抓这条帖时的转发数快照。 | 69 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 293/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 293/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 以前有很多同事，老婆收入一般不高，生了孩子后，想着请个保姆和老婆工资… |
| `text_raw` | str | 260/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 全职妈妈工资条  |
| `text_truncated` | bool | 293/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | True |
| `topic` | str | 300/300 | 议题名。 | 全职妈妈 |
| `uid` | str | 293/300 | 发帖人 uid。 | 1888116862 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 293/300 | 原帖时间原始串。 | Sat Nov 14 22:04:33 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 3/300 | 命中「抽象」的帖数（不去重）。 | 1 |
| `detail.abstract_hit` | bool | 4/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 7/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 3/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.004 |
| `detail.abstract_upgrade` | bool | 4/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 101/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 229 |
| `detail.entities` | array | 4/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['全职妈妈', 65, 65] |
| `detail.evidence` | object | 4/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5374307053865… |
| `detail.evidence_n` | object | 4/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 33, 'presup': 147} |
| `detail.headline` | str | 4/300 | 一句话结论（警报里显示的就是它）。 | 全职妈妈：正常议题 · 分数 0/3 · 靶子 全职妈妈、丈夫、全职 |
| `detail.hit_mids` | object | 4/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5374307053865173', '5… |
| `detail.items` | array | 91/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '父母', 'p': 'neg', 's': 0.88,… |
| `detail.kinds` | array\|object | 101/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 3/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.054 |
| `detail.min_likes` | int | 3/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 3/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 3/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 7/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 3/300 | 词表命中但未过点赞门槛的帖数 | 18 |
| `detail.n_model_only` | int | 3/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 1 |
| `detail.n_ok` | int | 4/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 300 |
| `detail.n_short` | int | 3/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 114 |
| `detail.n_uniq` | int | 3/300 | 去重后剩几种说法。 | 267 |
| `detail.neg_ratio` | float | 4/300 | 褒贬单向度：负面占比。 | 0.463 |
| `detail.notes` | array | 4/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 4/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5374321518184497 |
| `detail.presup_share` | float | 4/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 3/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 3/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5374321518184497', 'score… |
| `detail.shot_n` | int | 4/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 4/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 4/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 4/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 33 |
| `detail.target_share` | float | 4/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.11 |
| `detail.targets` | array | 4/300 | [(靶子, 次数)]，最多 5 个。 | ['全职妈妈', 5] |
| `detail.thr` | float | 104/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 4/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['家务补偿200万的案子', 5, 0] |
| `detail.top_presup` | array | 4/300 | [(预设词, 次数)]，最多 5 个。 | ['妈妈', 118] |
| `detail.weird_ratio` | float | 3/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 4/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5374321518184497', 'ents'… |
| `detail.evidence.target` | array | 4/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5374307053865173', 'ents'… |
| `detail.evidence_n.presup` | int | 4/300 | 预设证据条数。 | 147 |
| `detail.evidence_n.target` | int | 4/300 | 靶子证据条数。 | 33 |
| `detail.hit_mids.presup` | array | 4/300 | 判为有预设的帖 mid。 | 5374321518184497 |
| `detail.hit_mids.target` | array | 4/300 | 抽到靶子的帖 mid。 | 5374307053865173 |
| `detail.items[].e` | str | 70/300 | 实体。 | 父母 |
| `detail.items[].o` | str | 70/300 | 指向的对象（有的判据没有）。 | 舍不得 |
| `detail.items[].p` | str | 70/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 70/300 | 该实体的判定分数。 | 0.88 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 1 |
| `detail.scores[].hit` | bool | 3/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 3/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 3/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 3/300 | 帖 id。 | 5374321518184497 |
| `detail.scores[].ocr_score` | NoneType | 3/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 3/300 | 这条帖的分数。 | 0.035 |
| `detail.evidence.presup[].ents` | bool | 4/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 4/300 | 证据帖 mid。 | 5374321518184497 |
| `detail.evidence.presup[].text` | str | 4/300 | 证据帖正文。 | 感恩日记 三十六万遍感恩的奇迹 全职妈妈 2026/12/9 第46… |
| `detail.evidence.target[].ents` | array | 4/300 | 这条帖里抽到的靶子。 | 偏执的妈妈 |
| `detail.evidence.target[].mid` | str | 4/300 | 证据帖 mid。 | 5374307053865173 |
| `detail.evidence.target[].text` | str | 4/300 | 证据帖正文（前若干字）。 | 其实我一直都很尊重全职妈妈 我也认同全职妈妈是一种职业这个观点 但最… |

## whistle.20261211

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 21654 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261211 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | c0d100fbfaa4926e0f4bf7e3d46f8b0a39… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796919650.3898702 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-11 00:20:50 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 123/300 | 评论数快照。 | 27 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 155, 'n_ok': 128, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 123/300 | 点赞数快照。 | 402 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 293/300 | 发帖人昵称。 | 杰尼龟说 |
| `reposts` | int | 123/300 | 抓这条帖时的转发数快照。 | 10 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 293/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 293/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 台女也生孩子警告了 |
| `text_raw` | str | 263/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 台女也生孩子警告了  |
| `text_truncated` | bool | 293/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 293/300 | 发帖人 uid。 | 7844581127 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 293/300 | 原帖时间原始串。 | Sun Jun 21 07:04:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 3/300 | 命中「抽象」的帖数（不去重）。 | 7 |
| `detail.abstract_hit` | bool | 4/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 7/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 3/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.1 |
| `detail.abstract_upgrade` | bool | 4/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 107/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 10 |
| `detail.entities` | array | 4/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['生孩子', 13, 4] |
| `detail.evidence` | object | 4/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '4836778459006… |
| `detail.evidence_n` | object | 4/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 40, 'presup': 97} |
| `detail.headline` | str | 4/300 | 一句话结论（警报里显示的就是它）。 | 生孩子警告：疑似狗哨 · 分数 2/3 · 靶子 女方、小仙女、中国… |
| `detail.hit_mids` | object | 4/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['4836778459006687', '5… |
| `detail.items` | array | 93/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '台女', 'p': 'neg', 's': 0.69,… |
| `detail.kinds` | array\|object | 93/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 3/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.223 |
| `detail.min_likes` | int | 3/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 3/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 3/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 7/300 | 进检测的帖数（议题结论行）。 | 155 |
| `detail.n_lex_only` | int | 3/300 | 词表命中但未过点赞门槛的帖数 | 17 |
| `detail.n_model_only` | int | 3/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 7 |
| `detail.n_ok` | int | 4/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 128 |
| `detail.n_short` | int | 3/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 84 |
| `detail.n_uniq` | int | 3/300 | 去重后剩几种说法。 | 70 |
| `detail.neg_ratio` | float | 4/300 | 褒贬单向度：负面占比。 | 0.814 |
| `detail.notes` | array | 4/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 4/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 4836778459006687 |
| `detail.presup_share` | float | 4/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 3/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 3/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '4836778459006687', 'score… |
| `detail.shot_n` | int | 4/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 4/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 4/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.target_n_hit` | int | 4/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 40 |
| `detail.target_share` | float | 4/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.312 |
| `detail.targets` | array | 4/300 | [(靶子, 次数)]，最多 5 个。 | ['女方', 5] |
| `detail.thr` | float | 96/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 4/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['生孩子', 13, 4] |
| `detail.top_presup` | array | 4/300 | [(预设词, 次数)]，最多 5 个。 | ['孩子', 42] |
| `detail.weird_ratio` | float | 3/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 4/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '4836778459006687', 'ents'… |
| `detail.evidence.target` | array | 4/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '4836778459006687', 'ents'… |
| `detail.evidence_n.presup` | int | 4/300 | 预设证据条数。 | 97 |
| `detail.evidence_n.target` | int | 4/300 | 靶子证据条数。 | 40 |
| `detail.hit_mids.presup` | array | 4/300 | 判为有预设的帖 mid。 | 4836778459006687 |
| `detail.hit_mids.target` | array | 4/300 | 抽到靶子的帖 mid。 | 4836778459006687 |
| `detail.items[].e` | str | 62/300 | 实体。 | 台女 |
| `detail.items[].o` | str | 62/300 | 指向的对象（有的判据没有）。 | 孩子 |
| `detail.items[].p` | str | 62/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 62/300 | 该实体的判定分数。 | 0.69 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 7 |
| `detail.samples[].kinds` | array | 1/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 1/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 1/300 | 样例帖 mid。 | 5372437286887552 |
| `detail.samples[].model_score` | float | 1/300 | 该帖的模型概率。 | 0.449 |
| `detail.samples[].score` | float | 1/300 | 该帖抽象分（模型分与词表分取大）。 | 0.449 |
| `detail.samples[].text` | str | 1/300 | 前 80 字。 | 突然意识到买东西是隐形家务 人类恋爱图鉴的微博视频 |
| `detail.scores[].hit` | bool | 3/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 3/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 3/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 3/300 | 帖 id。 | 4836778459006687 |
| `detail.scores[].ocr_score` | NoneType | 3/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 3/300 | 这条帖的分数。 | 0.819 |
| `detail.evidence.presup[].ents` | bool | 4/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 4/300 | 证据帖 mid。 | 4836778459006687 |
| `detail.evidence.presup[].text` | str | 4/300 | 证据帖正文。 | 挟宫要价，俗称宫本家// :不是不婚不育，而是……[doge] |
| `detail.evidence.target[].ents` | array | 4/300 | 这条帖里抽到的靶子。 | 宫本家 |
| `detail.evidence.target[].mid` | str | 4/300 | 证据帖 mid。 | 4836778459006687 |
| `detail.evidence.target[].text` | str | 4/300 | 证据帖正文（前若干字）。 | 挟宫要价，俗称宫本家// :不是不婚不育，而是……[doge] |

## whistle.20261212

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 25066 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261212 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 7c2043221fb7645ffb2a09733e66544e0d… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797004946.012379 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-12 00:02:26 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 99/300 | 评论数快照。 | 83 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 155, 'n_ok': 128, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 99/300 | 点赞数快照。 | 900 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 295/300 | 发帖人昵称。 | 斯图卡98 |
| `reposts` | int | 99/300 | 抓这条帖时的转发数快照。 | 64 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 295/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 295/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 西药还是药效强，直接治好了某些人的“免费保姆”，“生孩子警告”、“性… |
| `text_raw` | str | 245/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 西药还是药效强，直接治好了某些人的“免费保姆”，“生孩子警告”、“性… |
| `text_truncated` | bool | 295/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 295/300 | 发帖人 uid。 | 3279710155 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 295/300 | 原帖时间原始串。 | Mon May 18 16:06:48 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 2/300 | 命中「抽象」的帖数（不去重）。 | 7 |
| `detail.abstract_hit` | bool | 3/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 5/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 2/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.1 |
| `detail.abstract_upgrade` | bool | 3/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 102/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 41 |
| `detail.entities` | array | 3/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['生孩子', 13, 4] |
| `detail.evidence` | object | 3/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '4836778459006… |
| `detail.evidence_n` | object | 3/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 40, 'presup': 97} |
| `detail.headline` | str | 3/300 | 一句话结论（警报里显示的就是它）。 | 生孩子警告：疑似狗哨 · 分数 2/3 · 靶子 女方、小仙女、中国… |
| `detail.hit_mids` | object | 3/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['4836778459006687', '5… |
| `detail.items` | array | 91/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '免费保姆', 'p': 'neg', 's': 0.9… |
| `detail.kinds` | array\|object | 102/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 2/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.223 |
| `detail.min_likes` | int | 2/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 2/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 2/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 5/300 | 进检测的帖数（议题结论行）。 | 155 |
| `detail.n_lex_only` | int | 2/300 | 词表命中但未过点赞门槛的帖数 | 17 |
| `detail.n_model_only` | int | 2/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 7 |
| `detail.n_ok` | int | 3/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 128 |
| `detail.n_short` | int | 2/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 84 |
| `detail.n_uniq` | int | 2/300 | 去重后剩几种说法。 | 70 |
| `detail.neg_ratio` | float | 3/300 | 褒贬单向度：负面占比。 | 0.814 |
| `detail.notes` | array | 3/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 3/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 4836778459006687 |
| `detail.presup_share` | float | 3/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 2/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 2/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '4836778459006687', 'score… |
| `detail.shot_n` | int | 3/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 3/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 3/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.target_n_hit` | int | 3/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 40 |
| `detail.target_share` | float | 3/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.312 |
| `detail.targets` | array | 3/300 | [(靶子, 次数)]，最多 5 个。 | ['女方', 5] |
| `detail.thr` | float | 104/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 3/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['生孩子', 13, 4] |
| `detail.top_presup` | array | 3/300 | [(预设词, 次数)]，最多 5 个。 | ['孩子', 42] |
| `detail.weird_ratio` | float | 2/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 3/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '4836778459006687', 'ents'… |
| `detail.evidence.target` | array | 3/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '4836778459006687', 'ents'… |
| `detail.evidence_n.presup` | int | 3/300 | 预设证据条数。 | 97 |
| `detail.evidence_n.target` | int | 3/300 | 靶子证据条数。 | 40 |
| `detail.hit_mids.presup` | array | 3/300 | 判为有预设的帖 mid。 | 4836778459006687 |
| `detail.hit_mids.target` | array | 3/300 | 抽到靶子的帖 mid。 | 4836778459006687 |
| `detail.items[].e` | str | 64/300 | 实体。 | 免费保姆 |
| `detail.items[].o` | str | 64/300 | 指向的对象（有的判据没有）。 | 治好 |
| `detail.items[].p` | str | 64/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 64/300 | 该实体的判定分数。 | 0.93 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 1/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 7 |
| `detail.scores[].hit` | bool | 2/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 2/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 2/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 2/300 | 帖 id。 | 4836778459006687 |
| `detail.scores[].ocr_score` | NoneType | 2/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 2/300 | 这条帖的分数。 | 0.819 |
| `detail.evidence.presup[].ents` | bool | 3/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 3/300 | 证据帖 mid。 | 4836778459006687 |
| `detail.evidence.presup[].text` | str | 3/300 | 证据帖正文。 | 挟宫要价，俗称宫本家// :不是不婚不育，而是……[doge] |
| `detail.evidence.target[].ents` | array | 3/300 | 这条帖里抽到的靶子。 | 宫本家 |
| `detail.evidence.target[].mid` | str | 3/300 | 证据帖 mid。 | 4836778459006687 |
| `detail.evidence.target[].text` | str | 3/300 | 证据帖正文（前若干字）。 | 挟宫要价，俗称宫本家// :不是不婚不育，而是……[doge] |

## whistle.20261213

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 25090 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261213 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 8d81c0ef3feb5a75e4834524806d3a91c0… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797092121.7151856 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-13 00:15:21 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 225/300 | 评论数快照。 | 68 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 331, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 225/300 | 点赞数快照。 | 227 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 291/300 | 发帖人昵称。 | 军武吐槽 |
| `reposts` | int | 225/300 | 抓这条帖时的转发数快照。 | 12 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 好险 |
| `text_raw` | str | 240/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 好险  |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 291/300 | 发帖人 uid。 | 7467004060 |
| `verdict` | str | 300/300 | 结论文字。 | 单一信号 |
| `when` | str | 291/300 | 原帖时间原始串。 | Sat Dec 12 20:21:30 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 4/300 | 命中「抽象」的帖数（不去重）。 | 5 |
| `detail.abstract_hit` | bool | 5/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 9/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 4/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.017 |
| `detail.abstract_upgrade` | bool | 5/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 97/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 3 |
| `detail.entities` | array | 5/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 81, 2] |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5375452861695… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 81, 'presup': 280} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：单一信号 · 分数 1/3 · 靶子 女方、女子、男方 |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5375452861695691', '5… |
| `detail.items` | array | 97/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 |  |
| `detail.kinds` | array\|object | 97/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 4/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.127 |
| `detail.min_likes` | int | 4/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 4/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 4/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 9/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 4/300 | 词表命中但未过点赞门槛的帖数 | 62 |
| `detail.n_model_only` | int | 4/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 5 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 331 |
| `detail.n_short` | int | 4/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 112 |
| `detail.n_uniq` | int | 4/300 | 去重后剩几种说法。 | 259 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.886 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5375453029210216 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.444 |
| `detail.samples` | array | 4/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 4/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5375453029210216', 'score… |
| `detail.shot_n` | int | 5/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 5/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 5/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 5/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 81 |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.245 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['女方', 4] |
| `detail.thr` | float | 101/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 81, 2] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['女子', 74] |
| `detail.weird_ratio` | float | 4/300 | 奇葩率，去重口径。 | 0.004 |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5375453029210216', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5375452861695691', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 280 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 81 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 5375453029210216 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 5375452861695691 |
| `detail.items[].e` | str | 80/300 | 实体。 | 人 |
| `detail.items[].o` | str | 80/300 | 指向的对象（有的判据没有）。 | 贪心 |
| `detail.items[].p` | str | 80/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 80/300 | 该实体的判定分数。 | 0.55 |
| `detail.kinds.乐子人` | int | 1/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 2 |
| `detail.kinds.模型` | int | 4/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 5 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5375400614302589 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.938 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.938 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 这尼玛也能打拳，已经没人性了 |
| `detail.scores[].hit` | bool | 4/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 4/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 4/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 4/300 | 帖 id。 | 5375453029210216 |
| `detail.scores[].ocr_score` | NoneType | 4/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 4/300 | 这条帖的分数。 | 0.025 |
| `detail.evidence.presup[].ents` | bool | 5/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 5/300 | 证据帖 mid。 | 5375453029210216 |
| `detail.evidence.presup[].text` | str | 5/300 | 证据帖正文。 | 人怎么可以这么贪心？ 前几天我妈回老家办补缴养老的事，共补21800… |
| `detail.evidence.target[].ents` | array | 5/300 | 这条帖里抽到的靶子。 | 男方 |
| `detail.evidence.target[].mid` | str | 5/300 | 证据帖 mid。 | 5375452861695691 |
| `detail.evidence.target[].text` | str | 5/300 | 证据帖正文（前若干字）。 | 既然平等、独立自主了，为什么男方不能要个态度呢！？不能要彩礼，不能加… |

## whistle.20261214

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 27940 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261214 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | a48e2323629532eb744723237264087ed7… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797177772.8630176 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-14 00:02:52 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 207/300 | 评论数快照。 | 0 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 342, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 207/300 | 点赞数快照。 | 1 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 291/300 | 发帖人昵称。 | 山村大郎-1 |
| `reposts` | int | 207/300 | 抓这条帖时的转发数快照。 | 0 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | realtime |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #为什么婚后经济会更紧张#父母一边催婚，一边又拿不出钱来，你都不知道… |
| `text_raw` | str | 279/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | <a  href="https://m.weibo.cn/searc… |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 291/300 | 发帖人 uid。 | 7835232473 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 291/300 | 原帖时间原始串。 | Sun Dec 13 23:49:28 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 4/300 | 命中「抽象」的帖数（不去重）。 | 9 |
| `detail.abstract_hit` | bool | 5/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 9/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 4/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.029 |
| `detail.abstract_upgrade` | bool | 5/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 99/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 579 |
| `detail.entities` | array | 5/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['彩礼', 84, 6] |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5375783847334… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 64, 'presup': 270} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：正常议题 · 分数 0/3 · 靶子 高额彩礼、网友、集美们 |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5375783847334262', '5… |
| `detail.items` | array | 96/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '婚后经济', 'p': 'neg', 's': 0.7… |
| `detail.kinds` | array\|object | 96/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 4/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.163 |
| `detail.min_likes` | int | 4/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 4/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 4/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 9/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 4/300 | 词表命中但未过点赞门槛的帖数 | 87 |
| `detail.n_model_only` | int | 4/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 9 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 342 |
| `detail.n_short` | int | 4/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 93 |
| `detail.n_uniq` | int | 4/300 | 去重后剩几种说法。 | 281 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.797 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5375811446113583 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.302 |
| `detail.samples` | array | 4/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 4/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5375811446113583', 'score… |
| `detail.shot_n` | int | 5/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 5/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 5/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 5/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 64 |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.187 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['高额彩礼', 2] |
| `detail.thr` | float | 100/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['彩礼', 84, 6] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['婚姻', 33] |
| `detail.weird_ratio` | float | 4/300 | 奇葩率，去重口径。 | 0.011 |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5375811028779332', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5375783847334262', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 270 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 64 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 5375811028779332 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 5375783847334262 |
| `detail.items[].e` | str | 81/300 | 实体。 | 婚后经济 |
| `detail.items[].o` | str | 81/300 | 指向的对象（有的判据没有）。 | 更紧张 |
| `detail.items[].p` | str | 81/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 81/300 | 该实体的判定分数。 | 0.79 |
| `detail.kinds.乐子人` | int | 1/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.抽象` | int | 2/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 4/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 9 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5375400614302589 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.938 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.938 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 这尼玛也能打拳，已经没人性了 |
| `detail.scores[].hit` | bool | 4/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 4/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 4/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 4/300 | 帖 id。 | 5375811446113583 |
| `detail.scores[].ocr_score` | NoneType | 4/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 4/300 | 这条帖的分数。 | 0.041 |
| `detail.evidence.presup[].ents` | bool | 5/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 5/300 | 证据帖 mid。 | 5375811028779332 |
| `detail.evidence.presup[].text` | str | 5/300 | 证据帖正文。 | 人家都要开始戒断cb要官配了这不是闹嘛[阴险]原来今天gslm是来给… |
| `detail.evidence.target[].ents` | array | 5/300 | 这条帖里抽到的靶子。 | 要彩礼的女人 |
| `detail.evidence.target[].mid` | str | 5/300 | 证据帖 mid。 | 5375783847334262 |
| `detail.evidence.target[].text` | str | 5/300 | 证据帖正文（前若干字）。 | 杨剪阿姨这种坚强刚硬愿意洗手作羹汤的强女大女人我直接恋母癖了那种要彩… |

## whistle.20261215

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 22170 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261215 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 2bae5bc3a6a76ad18d6129593d56877ddb… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797264003.2455795 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-15 00:00:03 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 154/300 | 评论数快照。 | 35 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 321, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 154/300 | 点赞数快照。 | 734 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全女 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 293/300 | 发帖人昵称。 | 激乐大大蒂 |
| `reposts` | int | 154/300 | 抓这条帖时的转发数快照。 | 2 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 293/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 293/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | tg 之前在番薯刷到一个全女游戏群，加入之后被群友一些言论雷得受不了… |
| `text_raw` | str | 220/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 奥啊，原来你说的为了全女运动会做的指甲真去做啦 🩷💙 ，还穿着AW  |
| `text_truncated` | bool | 293/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | True |
| `topic` | str | 300/300 | 议题名。 | 全女 |
| `uid` | str | 293/300 | 发帖人 uid。 | 7895256180 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 293/300 | 原帖时间原始串。 | Mon Feb 23 09:17:48 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 3/300 | 命中「抽象」的帖数（不去重）。 | 8 |
| `detail.abstract_hit` | bool | 4/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 7/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 3/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.043 |
| `detail.abstract_upgrade` | bool | 4/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 110/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 241 |
| `detail.entities` | array | 4/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['全女酒吧', 95, 30] |
| `detail.evidence` | object | 4/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5375976431419… |
| `detail.evidence_n` | object | 4/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 75, 'presup': 220} |
| `detail.headline` | str | 4/300 | 一句话结论（警报里显示的就是它）。 | 全女：正常议题 · 分数 0/3 · 靶子 全女团队、全女公司、恶势… |
| `detail.hit_mids` | object | 4/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5375976431419855', '5… |
| `detail.items` | array | 85/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '群友', 'p': 'neg', 's': 0.57,… |
| `detail.kinds` | array\|object | 98/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 3/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.266 |
| `detail.min_likes` | int | 3/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 3/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 3/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 7/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 3/300 | 词表命中但未过点赞门槛的帖数 | 64 |
| `detail.n_model_only` | int | 3/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 8 |
| `detail.n_ok` | int | 4/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 321 |
| `detail.n_short` | int | 3/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 212 |
| `detail.n_uniq` | int | 3/300 | 去重后剩几种说法。 | 179 |
| `detail.neg_ratio` | float | 4/300 | 褒贬单向度：负面占比。 | 0.724 |
| `detail.notes` | array | 4/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 4/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5376068355359207 |
| `detail.presup_share` | float | 4/300 | 预设集中度：最多人共享的那个预设所占比例。 | 0.616 |
| `detail.samples` | array | 3/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 3/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5376068355359207', 'score… |
| `detail.shot_n` | int | 4/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 4/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 4/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 4/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 75 |
| `detail.target_share` | float | 4/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.234 |
| `detail.targets` | array | 4/300 | [(靶子, 次数)]，最多 5 个。 | ['全女团队', 6] |
| `detail.thr` | float | 101/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 4/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['全女酒吧', 95, 30] |
| `detail.top_presup` | array | 4/300 | [(预设词, 次数)]，最多 5 个。 | ['酒吧', 39] |
| `detail.weird_ratio` | float | 3/300 | 奇葩率，去重口径。 | 0.034 |
| `detail.evidence.presup` | array | 4/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5376068355359207', 'ents'… |
| `detail.evidence.target` | array | 4/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5375976431419855', 'ents'… |
| `detail.evidence_n.presup` | int | 4/300 | 预设证据条数。 | 220 |
| `detail.evidence_n.target` | int | 4/300 | 靶子证据条数。 | 75 |
| `detail.hit_mids.presup` | array | 4/300 | 判为有预设的帖 mid。 | 5376068355359207 |
| `detail.hit_mids.target` | array | 4/300 | 抽到靶子的帖 mid。 | 5375976431419855 |
| `detail.items[].e` | str | 64/300 | 实体。 | 群友 |
| `detail.items[].o` | str | 64/300 | 指向的对象（有的判据没有）。 | 雷得受不了 |
| `detail.items[].p` | str | 64/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 64/300 | 该实体的判定分数。 | 0.57 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 8 |
| `detail.scores[].hit` | bool | 3/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 3/300 | 命中的类型（词表/模型给出的标签）。 | 闸门 |
| `detail.scores[].lex` | bool | 3/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | True |
| `detail.scores[].mid` | str | 3/300 | 帖 id。 | 5376068355359207 |
| `detail.scores[].ocr_score` | NoneType | 3/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 3/300 | 这条帖的分数。 | 0.13 |
| `detail.evidence.presup[].ents` | bool | 4/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 4/300 | 证据帖 mid。 | 5376068355359207 |
| `detail.evidence.presup[].text` | str | 4/300 | 证据帖正文。 | 三集美合伙创业，一个做瑜伽迟到了，一个痛经也迟到了，第三个集美也来月… |
| `detail.evidence.target[].ents` | array | 4/300 | 这条帖里抽到的靶子。 | 甘比 |
| `detail.evidence.target[].mid` | str | 4/300 | 证据帖 mid。 | 5375976431419855 |
| `detail.evidence.target[].text` | str | 4/300 | 证据帖正文（前若干字）。 | 三集美合伙创业，一个做瑜伽迟到了，一个痛经也迟到了，第三个集美也来月… |

## whistle.20261216

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 18662 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261216 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 423c75be6c7b434b244bc254cb537a0828… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797350565.6274288 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-16 00:02:45 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 165/300 | 评论数快照。 | 27 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 155, 'n_ok': 128, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 165/300 | 点赞数快照。 | 402 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 291/300 | 发帖人昵称。 | 杰尼龟说 |
| `reposts` | int | 165/300 | 抓这条帖时的转发数快照。 | 10 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 2.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 台女也生孩子警告了 |
| `text_raw` | str | 262/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 台女也生孩子警告了  |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 291/300 | 发帖人 uid。 | 7844581127 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似狗哨 |
| `when` | str | 291/300 | 原帖时间原始串。 | Sun Jun 21 07:04:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 4/300 | 命中「抽象」的帖数（不去重）。 | 7 |
| `detail.abstract_hit` | bool | 5/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 9/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 4/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.1 |
| `detail.abstract_upgrade` | bool | 5/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 105/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 10 |
| `detail.entities` | array | 5/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['生孩子', 13, 4] |
| `detail.evidence` | object | 5/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '4836778459006… |
| `detail.evidence_n` | object | 5/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 40, 'presup': 97} |
| `detail.headline` | str | 5/300 | 一句话结论（警报里显示的就是它）。 | 生孩子警告：疑似狗哨 · 分数 2/3 · 靶子 女方、小仙女、中国… |
| `detail.hit_mids` | object | 5/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['4836778459006687', '5… |
| `detail.items` | array | 81/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '台女', 'p': 'neg', 's': 0.69,… |
| `detail.kinds` | array\|object | 105/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 4/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.223 |
| `detail.min_likes` | int | 4/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 4/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 4/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 9/300 | 进检测的帖数（议题结论行）。 | 155 |
| `detail.n_lex_only` | int | 4/300 | 词表命中但未过点赞门槛的帖数 | 17 |
| `detail.n_model_only` | int | 4/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 7 |
| `detail.n_ok` | int | 5/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 128 |
| `detail.n_short` | int | 4/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 84 |
| `detail.n_uniq` | int | 4/300 | 去重后剩几种说法。 | 70 |
| `detail.neg_ratio` | float | 5/300 | 褒贬单向度：负面占比。 | 0.814 |
| `detail.notes` | array | 5/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 5/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 4836778459006687 |
| `detail.presup_share` | float | 5/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 4/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 4/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '4836778459006687', 'score… |
| `detail.shot_n` | int | 5/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 5/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 5/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.target_n_hit` | int | 5/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 40 |
| `detail.target_share` | float | 5/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.312 |
| `detail.targets` | array | 5/300 | [(靶子, 次数)]，最多 5 个。 | ['女方', 5] |
| `detail.thr` | float | 109/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 5/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['生孩子', 13, 4] |
| `detail.top_presup` | array | 5/300 | [(预设词, 次数)]，最多 5 个。 | ['孩子', 42] |
| `detail.weird_ratio` | float | 4/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 5/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '4836778459006687', 'ents'… |
| `detail.evidence.target` | array | 5/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '4836778459006687', 'ents'… |
| `detail.evidence_n.presup` | int | 5/300 | 预设证据条数。 | 97 |
| `detail.evidence_n.target` | int | 5/300 | 靶子证据条数。 | 40 |
| `detail.hit_mids.presup` | array | 5/300 | 判为有预设的帖 mid。 | 4836778459006687 |
| `detail.hit_mids.target` | array | 5/300 | 抽到靶子的帖 mid。 | 4836778459006687 |
| `detail.items[].e` | str | 62/300 | 实体。 | 台女 |
| `detail.items[].o` | str | 62/300 | 指向的对象（有的判据没有）。 | 孩子 |
| `detail.items[].p` | str | 62/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 62/300 | 该实体的判定分数。 | 0.69 |
| `detail.kinds.模型` | int | 4/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 7 |
| `detail.samples[].kinds` | array | 2/300 | 该帖命中的标记类型。 | 模型 |
| `detail.samples[].lex_score` | float | 2/300 | 该帖的词表分。 | 0.0 |
| `detail.samples[].mid` | str | 2/300 | 样例帖 mid。 | 5372437286887552 |
| `detail.samples[].model_score` | float | 2/300 | 该帖的模型概率。 | 0.449 |
| `detail.samples[].score` | float | 2/300 | 该帖抽象分（模型分与词表分取大）。 | 0.449 |
| `detail.samples[].text` | str | 2/300 | 前 80 字。 | 突然意识到买东西是隐形家务 人类恋爱图鉴的微博视频 |
| `detail.scores[].hit` | bool | 4/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 4/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 4/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 4/300 | 帖 id。 | 4836778459006687 |
| `detail.scores[].ocr_score` | NoneType | 4/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 4/300 | 这条帖的分数。 | 0.819 |
| `detail.evidence.presup[].ents` | bool | 5/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 5/300 | 证据帖 mid。 | 4836778459006687 |
| `detail.evidence.presup[].text` | str | 5/300 | 证据帖正文。 | 挟宫要价，俗称宫本家// :不是不婚不育，而是……[doge] |
| `detail.evidence.target[].ents` | array | 5/300 | 这条帖里抽到的靶子。 | 宫本家 |
| `detail.evidence.target[].mid` | str | 5/300 | 证据帖 mid。 | 4836778459006687 |
| `detail.evidence.target[].text` | str | 5/300 | 证据帖正文（前若干字）。 | 挟宫要价，俗称宫本家// :不是不婚不育，而是……[doge] |

## whistle.20261217

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 25895 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261217 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | f49b2e14b5947082a664c62998c0565724… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797437693.6391742 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-17 00:14:53 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 198/300 | 评论数快照。 | 19 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 315, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 198/300 | 点赞数快照。 | 1970 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__GHG |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 293/300 | 发帖人昵称。 | 她的亿万种可能 |
| `reposts` | int | 198/300 | 抓这条帖时的转发数快照。 | 157 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 293/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 293/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 原来“girls help girls”的思想在中国早就出现了！ |
| `text_raw` | str | 257/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 原来“girls help girls”的思想在中国早就出现了！  |
| `text_truncated` | bool | 293/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | GHG |
| `uid` | str | 293/300 | 发帖人 uid。 | 7632633363 |
| `verdict` | str | 300/300 | 结论文字。 | 单一信号 |
| `when` | str | 293/300 | 原帖时间原始串。 | Wed Jul 08 13:35:17 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 3/300 | 命中「抽象」的帖数（不去重）。 | 11 |
| `detail.abstract_hit` | bool | 4/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 7/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 3/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.05 |
| `detail.abstract_upgrade` | bool | 4/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 103/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 33 |
| `detail.entities` | array | 4/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['女权媒体', 24, 0] |
| `detail.evidence` | object | 4/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5376895849074… |
| `detail.evidence_n` | object | 4/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 98, 'presup': 177} |
| `detail.headline` | str | 4/300 | 一句话结论（警报里显示的就是它）。 | GHG：单一信号 · 分数 1/3 · 靶子 女权媒体、女老师、开河… |
| `detail.hit_mids` | object | 4/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5376895849074930', '5… |
| `detail.items` | array | 87/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': 'girls help girls', 'p': 'po… |
| `detail.kinds` | array\|object | 103/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 3/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.263 |
| `detail.min_likes` | int | 3/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 3/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 3/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 7/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 3/300 | 词表命中但未过点赞门槛的帖数 | 86 |
| `detail.n_model_only` | int | 3/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 10 |
| `detail.n_ok` | int | 4/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 315 |
| `detail.n_short` | int | 3/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 180 |
| `detail.n_uniq` | int | 3/300 | 去重后剩几种说法。 | 192 |
| `detail.neg_ratio` | float | 4/300 | 褒贬单向度：负面占比。 | 0.609 |
| `detail.notes` | array | 4/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 4/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5376895849074930 |
| `detail.presup_share` | float | 4/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 3/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 3/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5376895849074930', 'score… |
| `detail.shot_n` | int | 4/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 4/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 4/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 4/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 98 |
| `detail.target_share` | float | 4/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.311 |
| `detail.targets` | array | 4/300 | [(靶子, 次数)]，最多 5 个。 | ['女权媒体', 19] |
| `detail.thr` | float | 106/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 4/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['女权媒体', 24, 0] |
| `detail.top_presup` | array | 4/300 | [(预设词, 次数)]，最多 5 个。 | ['性别', 33] |
| `detail.weird_ratio` | float | 3/300 | 奇葩率，去重口径。 | 0.01 |
| `detail.evidence.presup` | array | 4/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5376895849074930', 'ents'… |
| `detail.evidence.target` | array | 4/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5376895849074930', 'ents'… |
| `detail.evidence_n.presup` | int | 4/300 | 预设证据条数。 | 177 |
| `detail.evidence_n.target` | int | 4/300 | 靶子证据条数。 | 98 |
| `detail.hit_mids.presup` | array | 4/300 | 判为有预设的帖 mid。 | 5376895849074930 |
| `detail.hit_mids.target` | array | 4/300 | 抽到靶子的帖 mid。 | 5376895849074930 |
| `detail.items[].e` | str | 78/300 | 实体。 | girls help girls |
| `detail.items[].o` | str | 78/300 | 指向的对象（有的判据没有）。 | 早就出现了 |
| `detail.items[].p` | str | 78/300 | 褒贬极性（pos/neg）。 | pos |
| `detail.items[].s` | float | 78/300 | 该实体的判定分数。 | 0.38 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 1 |
| `detail.kinds.抽象` | int | 1/300 | 「抽象/整活/魔幻/离谱/典」这类。 | 1 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 10 |
| `detail.scores[].hit` | bool | 3/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 3/300 | 命中的类型（词表/模型给出的标签）。 | 闸门 |
| `detail.scores[].lex` | bool | 3/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | True |
| `detail.scores[].mid` | str | 3/300 | 帖 id。 | 5376895849074930 |
| `detail.scores[].ocr_score` | NoneType | 3/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 3/300 | 这条帖的分数。 | 0.178 |
| `detail.evidence.presup[].ents` | bool | 4/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 4/300 | 证据帖 mid。 | 5376895849074930 |
| `detail.evidence.presup[].text` | str | 4/300 | 证据帖正文。 | 更神奇的是，这么一个烂事，还出现了girls help girls的… |
| `detail.evidence.target[].ents` | array | 4/300 | 这条帖里抽到的靶子。 | girls |
| `detail.evidence.target[].mid` | str | 4/300 | 证据帖 mid。 | 5376895849074930 |
| `detail.evidence.target[].text` | str | 4/300 | 证据帖正文（前若干字）。 | 更神奇的是，这么一个烂事，还出现了girls help girls的… |

## whistle.20261218

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 27435 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261218 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 3622232bdb15c779daeb17d6bfe69b3fa8… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797524457.8906162 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-18 00:20:57 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 183/300 | 评论数快照。 | 312 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 337, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 183/300 | 点赞数快照。 | 17359 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全职妈妈 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 295/300 | 发帖人昵称。 | 黄腿肠 |
| `reposts` | int | 183/300 | 抓这条帖时的转发数快照。 | 190 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 295/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 295/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 被这样爱着 看到 理解 共情有多珍贵呢……很多人一生都无法得到以上词… |
| `text_raw` | str | 241/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 被这样爱着 看到 理解 共情有多珍贵呢……很多人一生都无法得到以上词… |
| `text_truncated` | bool | 295/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 全职妈妈 |
| `uid` | str | 295/300 | 发帖人 uid。 | 7335979459 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 295/300 | 原帖时间原始串。 | Fri Nov 20 10:46:15 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 2/300 | 命中「抽象」的帖数（不去重）。 | 2 |
| `detail.abstract_hit` | bool | 3/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 5/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 2/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.006 |
| `detail.abstract_upgrade` | bool | 3/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 104/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 262 |
| `detail.entities` | array | 3/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['全职妈妈', 89, 89] |
| `detail.evidence` | object | 3/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5330620768848… |
| `detail.evidence_n` | object | 3/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 35, 'presup': 158} |
| `detail.headline` | str | 3/300 | 一句话结论（警报里显示的就是它）。 | 全职妈妈：正常议题 · 分数 0/3 · 靶子 全职妈妈、丈夫、全职 |
| `detail.hit_mids` | object | 3/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5330620768848450', '5… |
| `detail.items` | array | 87/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '被', 'p': 'pos', 's': 0.53, … |
| `detail.kinds` | array\|object | 104/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 2/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.053 |
| `detail.min_likes` | int | 2/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 2/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 2/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 5/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 2/300 | 词表命中但未过点赞门槛的帖数 | 26 |
| `detail.n_model_only` | int | 2/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 2 |
| `detail.n_ok` | int | 3/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 337 |
| `detail.n_short` | int | 2/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 76 |
| `detail.n_uniq` | int | 2/300 | 去重后剩几种说法。 | 304 |
| `detail.neg_ratio` | float | 3/300 | 褒贬单向度：负面占比。 | 0.461 |
| `detail.notes` | array | 3/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 3/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5377224133840588 |
| `detail.presup_share` | float | 3/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 2/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 2/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5377224133840588', 'score… |
| `detail.shot_n` | int | 3/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 3/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 3/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 3/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 35 |
| `detail.target_share` | float | 3/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.104 |
| `detail.targets` | array | 3/300 | [(靶子, 次数)]，最多 5 个。 | ['全职妈妈', 9] |
| `detail.thr` | float | 106/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 3/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['丈夫', 14, 7] |
| `detail.top_presup` | array | 3/300 | [(预设词, 次数)]，最多 5 个。 | ['妈妈', 147] |
| `detail.weird_ratio` | float | 2/300 | 奇葩率，去重口径。 | 0.0 |
| `detail.evidence.presup` | array | 3/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5377099686743313', 'ents'… |
| `detail.evidence.target` | array | 3/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5330620768848450', 'ents'… |
| `detail.evidence_n.presup` | int | 3/300 | 预设证据条数。 | 158 |
| `detail.evidence_n.target` | int | 3/300 | 靶子证据条数。 | 35 |
| `detail.hit_mids.presup` | array | 3/300 | 判为有预设的帖 mid。 | 5377099686743313 |
| `detail.hit_mids.target` | array | 3/300 | 抽到靶子的帖 mid。 | 5330620768848450 |
| `detail.items[].e` | str | 63/300 | 实体。 | 被 |
| `detail.items[].o` | str | 63/300 | 指向的对象（有的判据没有）。 |  |
| `detail.items[].p` | str | 63/300 | 褒贬极性（pos/neg）。 | pos |
| `detail.items[].s` | float | 63/300 | 该实体的判定分数。 | 0.53 |
| `detail.kinds.乐子人` | int | 1/300 | 「看乐子/图一乐/笑死」这类。 | 1 |
| `detail.kinds.情绪爆点` | int | 1/300 | 连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。 | 1 |
| `detail.kinds.模型` | int | 2/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 2 |
| `detail.samples[].kinds` | array | 1/300 | 该帖命中的标记类型。 | 乐子人 |
| `detail.samples[].lex_score` | float | 1/300 | 该帖的词表分。 | 0.6 |
| `detail.samples[].mid` | str | 1/300 | 样例帖 mid。 | 5376687703327173 |
| `detail.samples[].model_score` | float | 1/300 | 该帖的模型概率。 | 0.688 |
| `detail.samples[].score` | float | 1/300 | 该帖抽象分（模型分与词表分取大）。 | 0.688 |
| `detail.samples[].text` | str | 1/300 | 前 80 字。 | 笑死你是说咱姐夫给咱姐买了这么两大袋子的卫生巾吗 陆意礼：Hello… |
| `detail.scores[].hit` | bool | 2/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 2/300 | 命中的类型（词表/模型给出的标签）。 |  |
| `detail.scores[].lex` | bool | 2/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | False |
| `detail.scores[].mid` | str | 2/300 | 帖 id。 | 5377224133840588 |
| `detail.scores[].ocr_score` | NoneType | 2/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 2/300 | 这条帖的分数。 | 0.038 |
| `detail.evidence.presup[].ents` | bool | 3/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 3/300 | 证据帖 mid。 | 5377099686743313 |
| `detail.evidence.presup[].text` | str | 3/300 | 证据帖正文。 | 各行各业今年有自己的大结果了 带娃算不算行业？今年把娃从天天哭闹带到… |
| `detail.evidence.target[].ents` | array | 3/300 | 这条帖里抽到的靶子。 | 渣男 |
| `detail.evidence.target[].mid` | str | 3/300 | 证据帖 mid。 | 5330620768848450 |
| `detail.evidence.target[].text` | str | 3/300 | 证据帖正文（前若干字）。 | 它肯定是渣男亲戚或渣男渣女[允悲]// :可以不看啊[允悲]// :… |

## whistle.20261219

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 22594 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261219 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 2711056a2876a1c83c32b1eae86b248ec0… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797609622.3045568 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-19 00:00:22 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 192/300 | 评论数快照。 | 34 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 300, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 192/300 | 点赞数快照。 | 518 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__GHG |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 293/300 | 发帖人昵称。 | 狒狒的烦恼之路 |
| `reposts` | int | 192/300 | 抓这条帖时的转发数快照。 | 13 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 293/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 293/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | girls help girls，但是男士买单[doge][doge… |
| `text_raw` | str | 262/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | girls help girls，但是男士买单<span class… |
| `text_truncated` | bool | 293/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | GHG |
| `uid` | str | 293/300 | 发帖人 uid。 | 5180971082 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 293/300 | 原帖时间原始串。 | Fri Jul 31 11:33:17 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 3/300 | 命中「抽象」的帖数（不去重）。 | 10 |
| `detail.abstract_hit` | bool | 4/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 7/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 3/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.048 |
| `detail.abstract_upgrade` | bool | 4/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 105/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 364 |
| `detail.entities` | array | 4/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['女权媒体', 22, 0] |
| `detail.evidence` | object | 4/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5377442308687… |
| `detail.evidence_n` | object | 4/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 87, 'presup': 152} |
| `detail.headline` | str | 4/300 | 一句话结论（警报里显示的就是它）。 | GHG：正常议题 · 分数 0/3 · 靶子 女权媒体、女老师、开河… |
| `detail.hit_mids` | object | 4/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5377442308687410', '5… |
| `detail.items` | array | 89/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': '男士', 'p': 'neg', 's': 0.53,… |
| `detail.kinds` | array\|object | 99/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 3/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.287 |
| `detail.min_likes` | int | 3/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 3/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 3/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 7/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 3/300 | 词表命中但未过点赞门槛的帖数 | 95 |
| `detail.n_model_only` | int | 3/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 10 |
| `detail.n_ok` | int | 4/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 300 |
| `detail.n_short` | int | 3/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 190 |
| `detail.n_uniq` | int | 3/300 | 去重后剩几种说法。 | 180 |
| `detail.neg_ratio` | float | 4/300 | 褒贬单向度：负面占比。 | 0.553 |
| `detail.notes` | array | 4/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 4/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5377621588184398 |
| `detail.presup_share` | float | 4/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 3/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 3/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5377621588184398', 'score… |
| `detail.shot_n` | int | 4/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 4/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 4/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 4/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 87 |
| `detail.target_share` | float | 4/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.29 |
| `detail.targets` | array | 4/300 | [(靶子, 次数)]，最多 5 个。 | ['女权媒体', 19] |
| `detail.thr` | float | 102/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 4/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['女权媒体', 22, 0] |
| `detail.top_presup` | array | 4/300 | [(预设词, 次数)]，最多 5 个。 | ['性别', 33] |
| `detail.weird_ratio` | float | 3/300 | 奇葩率，去重口径。 | 0.011 |
| `detail.evidence.presup` | array | 4/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5377542560944683', 'ents'… |
| `detail.evidence.target` | array | 4/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5377442308687410', 'ents'… |
| `detail.evidence_n.presup` | int | 4/300 | 预设证据条数。 | 152 |
| `detail.evidence_n.target` | int | 4/300 | 靶子证据条数。 | 87 |
| `detail.hit_mids.presup` | array | 4/300 | 判为有预设的帖 mid。 | 5377542560944683 |
| `detail.hit_mids.target` | array | 4/300 | 抽到靶子的帖 mid。 | 5377442308687410 |
| `detail.items[].e` | str | 72/300 | 实体。 | 男士 |
| `detail.items[].o` | str | 72/300 | 指向的对象（有的判据没有）。 | 买单 |
| `detail.items[].p` | str | 72/300 | 褒贬极性（pos/neg）。 | neg |
| `detail.items[].s` | float | 72/300 | 该实体的判定分数。 | 0.53 |
| `detail.kinds.模型` | int | 3/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 10 |
| `detail.scores[].hit` | bool | 3/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 3/300 | 命中的类型（词表/模型给出的标签）。 | 闸门 |
| `detail.scores[].lex` | bool | 3/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | True |
| `detail.scores[].mid` | str | 3/300 | 帖 id。 | 5377621588184398 |
| `detail.scores[].ocr_score` | NoneType | 3/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 3/300 | 这条帖的分数。 | 0.104 |
| `detail.evidence.presup[].ents` | bool | 4/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 4/300 | 证据帖 mid。 | 5377542560944683 |
| `detail.evidence.presup[].text` | str | 4/300 | 证据帖正文。 | 🐶很多都是女粉。从girls help girls的角度来说，女性在… |
| `detail.evidence.target[].ents` | array | 4/300 | 这条帖里抽到的靶子。 | 田园母们 |
| `detail.evidence.target[].mid` | str | 4/300 | 证据帖 mid。 | 5377442308687410 |
| `detail.evidence.target[].text` | str | 4/300 | 证据帖正文（前若干字）。 | 库迪门店回应女生向服务员泼咖啡 西南交大向服务员泼咖啡女生已道歉 网… |

## whistle.20261220

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 13594 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261220 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | d95c1f72bbe541e2080d7cbf5eb972741b… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797743263.5044029 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-20 13:07:43 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 175/300 | 评论数快照。 | 19 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 301, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 175/300 | 点赞数快照。 | 1970 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__GHG |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 295/300 | 发帖人昵称。 | 她的亿万种可能 |
| `reposts` | int | 175/300 | 抓这条帖时的转发数快照。 | 157 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 295/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 295/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 原来“girls help girls”的思想在中国早就出现了！ |
| `text_raw` | str | 237/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 原来“girls help girls”的思想在中国早就出现了！  |
| `text_truncated` | bool | 295/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | GHG |
| `uid` | str | 295/300 | 发帖人 uid。 | 7632633363 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 295/300 | 原帖时间原始串。 | Wed Jul 08 13:35:17 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract` | int | 2/300 | 命中「抽象」的帖数（不去重）。 | 12 |
| `detail.abstract_hit` | bool | 3/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 5/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_ratio_raw` | float | 2/300 | 抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。 | 0.057 |
| `detail.abstract_upgrade` | bool | 3/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.chars` | int | 125/300 | 正文长度（early/谣言判据用它挡太短的帖）。 | 33 |
| `detail.entities` | array | 3/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 | ['女权媒体', 22, 0] |
| `detail.evidence` | object | 3/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {'target': [{'mid': '5377442308687… |
| `detail.evidence_n` | object | 3/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {'target': 86, 'presup': 152} |
| `detail.headline` | str | 3/300 | 一句话结论（警报里显示的就是它）。 | GHG：正常议题 · 分数 0/3 · 靶子 女权媒体、女老师、开河… |
| `detail.hit_mids` | object | 3/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': ['5377442308687410', '5… |
| `detail.items` | array | 85/300 | 逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。 | {'e': 'girls help girls', 'p': 'po… |
| `detail.kinds` | array\|object | 85/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.mean_score` | float | 2/300 | 窗口内模型概率的均分（连续分数，比比率稳定）。 | 0.291 |
| `detail.min_likes` | int | 2/300 | 抽象判据的点赞门槛（词表命中要达此赞数才算 hit） | 100 |
| `detail.model_thr` | float | 2/300 | 模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。 | 0.2 |
| `detail.model_used` | bool | 2/300 | 这一轮模型是否可用。false 时只剩词表口径。 | True |
| `detail.n` | int | 5/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_lex_only` | int | 2/300 | 词表命中但未过点赞门槛的帖数 | 95 |
| `detail.n_model_only` | int | 2/300 | 只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。 | 12 |
| `detail.n_ok` | int | 3/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 301 |
| `detail.n_short` | int | 2/300 | 帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。 | 188 |
| `detail.n_uniq` | int | 2/300 | 去重后剩几种说法。 | 175 |
| `detail.neg_ratio` | float | 3/300 | 褒贬单向度：负面占比。 | 0.551 |
| `detail.notes` | array | 3/300 | 判据自己的备注（模块不可用、抽取出错等）。 |  |
| `detail.post_mids` | array | 3/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5378013543532138 |
| `detail.presup_share` | float | 3/300 | 预设集中度：最多人共享的那个预设所占比例。 | 1.0 |
| `detail.samples` | array | 2/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 |  |
| `detail.scores` | array | 2/300 | 逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，用来人工复核「这个结论是怎么来的」。 | {'mid': '5378013543532138', 'score… |
| `detail.shot_n` | int | 3/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 3/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 3/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 3/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 86 |
| `detail.target_share` | float | 3/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | 0.286 |
| `detail.targets` | array | 3/300 | [(靶子, 次数)]，最多 5 个。 | ['女权媒体', 19] |
| `detail.thr` | float | 87/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 3/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 | ['女权媒体', 22, 0] |
| `detail.top_presup` | array | 3/300 | [(预设词, 次数)]，最多 5 个。 | ['性别', 33] |
| `detail.weird_ratio` | float | 2/300 | 奇葩率，去重口径。 | 0.011 |
| `detail.evidence.presup` | array | 3/300 | 预设证据数组：[{mid, ents, text}]。 | {'mid': '5378013543532138', 'ents'… |
| `detail.evidence.target` | array | 3/300 | 靶子证据数组：[{mid, ents, text}]。 | {'mid': '5377442308687410', 'ents'… |
| `detail.evidence_n.presup` | int | 3/300 | 预设证据条数。 | 152 |
| `detail.evidence_n.target` | int | 3/300 | 靶子证据条数。 | 86 |
| `detail.hit_mids.presup` | array | 3/300 | 判为有预设的帖 mid。 | 5378013543532138 |
| `detail.hit_mids.target` | array | 3/300 | 抽到靶子的帖 mid。 | 5377442308687410 |
| `detail.items[].e` | str | 68/300 | 实体。 | girls help girls |
| `detail.items[].o` | str | 68/300 | 指向的对象（有的判据没有）。 | 早就出现了 |
| `detail.items[].p` | str | 68/300 | 褒贬极性（pos/neg）。 | pos |
| `detail.items[].s` | float | 68/300 | 该实体的判定分数。 | 0.38 |
| `detail.kinds.模型` | int | 2/300 | 只有模型判抽象、词表没命中的那部分（词表漏检）。 | 12 |
| `detail.scores[].hit` | bool | 2/300 | 这条帖是否命中。 | False |
| `detail.scores[].kinds` | array | 2/300 | 命中的类型（词表/模型给出的标签）。 | 闸门 |
| `detail.scores[].lex` | bool | 2/300 | 逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段 | True |
| `detail.scores[].mid` | str | 2/300 | 帖 id。 | 5378013543532138 |
| `detail.scores[].ocr_score` | NoneType | 2/300 | 截图通道的分数（有 OCR 文本时才有）。 |  |
| `detail.scores[].score` | float | 2/300 | 这条帖的分数。 | 0.345 |
| `detail.evidence.presup[].ents` | bool | 3/300 | 这条帖里抽到的预设。 | True |
| `detail.evidence.presup[].mid` | str | 3/300 | 证据帖 mid。 | 5378013543532138 |
| `detail.evidence.presup[].text` | str | 3/300 | 证据帖正文。 | 领域转发区有些人特别可爱喜欢拿黄腔说事还可以上升到女性主义girls… |
| `detail.evidence.target[].ents` | array | 3/300 | 这条帖里抽到的靶子。 | 田园母们 |
| `detail.evidence.target[].mid` | str | 3/300 | 证据帖 mid。 | 5377442308687410 |
| `detail.evidence.target[].text` | str | 3/300 | 证据帖正文（前若干字）。 | 库迪门店回应女生向服务员泼咖啡 西南交大向服务员泼咖啡女生已道歉 网… |

## whistle.20261221

狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**

共 16290 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261221 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 8124d881529c9b4414ffb01c814be3fdf4… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797783388.0757096 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-21 00:16:28 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 173/300 | 评论数快照。 | 74 |
| `detail` | object | 281/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'n': 400, 'n_ok': 395, 'target_sh… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 173/300 | 点赞数快照。 | 1314 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | whistle |
| `name` | str | 275/300 | 发帖人昵称。 | 冰蛇陛下 |
| `reposts` | int | 173/300 | 抓这条帖时的转发数快照。 | 47 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 275/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 275/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 其实有些东西大部分女孩子们没想明白之所以存在的原因  比如彩礼，这东… |
| `text_raw` | str | 244/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | <a  href="https://m.weibo.cn/searc… |
| `text_truncated` | bool | 202/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | True |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 275/300 | 发帖人 uid。 | 1644700745 |
| `verdict` | str | 300/300 | 结论文字。 | 正常议题 |
| `when` | str | 275/300 | 原帖时间原始串。 | Thu Dec 17 15:27:29 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.abstract_hit` | bool | 6/300 | 抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。 | False |
| `detail.abstract_ratio` | float | 6/300 | 抽象率，**去重口径**：同一条说法被多个号复制只算一次。 | -1.0 |
| `detail.abstract_upgrade` | bool | 6/300 | 这次是否靠抽象率从 2/3 升到 3/3。 | False |
| `detail.entities` | array | 6/300 | 实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。 |  |
| `detail.evidence` | object | 6/300 | 证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。 | {} |
| `detail.evidence_n` | object | 6/300 | 证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。 | {} |
| `detail.headline` | str | 6/300 | 一句话结论（警报里显示的就是它）。 | 彩礼：正常议题 · 分数 0/3 · 靶子 （无） |
| `detail.hit_mids` | object | 6/300 | 命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。 | {'target': [], 'presup': []} |
| `detail.kinds` | array | 275/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 |  |
| `detail.n` | int | 6/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_ok` | int | 6/300 | **可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。 | 395 |
| `detail.neg_ratio` | float | 6/300 | 褒贬单向度：负面占比。 | -1.0 |
| `detail.notes` | array | 6/300 | 判据自己的备注（模块不可用、抽取出错等）。 | 靶子抽取失败 RuntimeError: CUDA error: a… |
| `detail.post_mids` | array | 6/300 | **这次判断实际用到的帖**（mid 数组，按传入顺序）。复核一条结论时靠它把原帖逐条捞出来 —— 没有它，「判过但没命中」的帖在库里查不到痕迹。 | 5378352070001455 |
| `detail.presup_share` | float | 6/300 | 预设集中度：最多人共享的那个预设所占比例。 | -1.0 |
| `detail.shot_n` | int | 6/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 6/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 6/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.target_n_hit` | int | 6/300 | 有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。 | 0 |
| `detail.target_share` | float | 6/300 | 靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。 | -1.0 |
| `detail.targets` | array | 6/300 | [(靶子, 次数)]，最多 5 个。 |  |
| `detail.thr` | float | 275/300 | 逐帖判据的阈值（presup/irony/attitude 用）。 | 0.5 |
| `detail.top_neg` | array | 6/300 | [(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。 |  |
| `detail.top_presup` | array | 6/300 | [(预设词, 次数)]，最多 5 个。 |  |
| `detail.hit_mids.presup` | array | 6/300 | 判为有预设的帖 mid。 |  |
| `detail.hit_mids.target` | array | 6/300 | 抽到靶子的帖 mid。 |  |

## rumor.20261116

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 347 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261116 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | e6d7946c5286a0d256e61689100c302676… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1794836305.4688406 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-16 21:38:25 |
| `comments` | int | 85/300 | 评论数快照。 | 9 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.901, 'verdict': '疑似谣言'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 85/300 | 点赞数快照。 | 116 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 289/300 | 发帖人昵称。 | 有毒说 |
| `reposts` | int | 85/300 | 抓这条帖时的转发数快照。 | 4 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.901 |
| `src` | str | 289/300 | 帖的来源（keyword/repost）。 | keyword |
| `term` | str | 8/300 | 断言抽取口径（post=整帖前段 / sentence=句级断言）。2026-11-24 起默认 sentence：整帖前 60 字有 86.5% 是长文开头（科普/攻略/事件总结），按整帖聚类会把「这篇很火」误读成「这条说法被 206 个号传播」。 | sentence |
| `text` | str | 289/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 还杜绝了坐地起价是吧！ |
| `text_truncated` | bool | 148/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 289/300 | 发帖人 uid。 | 6049503381 |
| `verdict` | str | 300/300 | 结论文字。 | 未核实说法 |
| `when` | str | 289/300 | 原帖时间原始串。 | Mon Nov 16 14:38:26 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 11/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '同居4年没领证分手女方被判还9.2万 同居4年… |
| `detail.facts` | array | 289/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.n_claims` | int | 11/300 | 抽出的断言数。 | 20 |
| `detail.n_posts` | int | 11/300 | 窗口内帖数。 | 86 |
| `detail.referents` | array | 289/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 11/300 | 该判据的分数。 | 0.901 |
| `detail.skip` | str | 289/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 289/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 289/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 11/300 | 结论文字。 | 疑似谣言 |
| `detail.why` | str | 289/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 11/300 | 断言原文。 | 同居4年没领证分手女方被判还9.2万 同居4年没领证分手男方起诉要彩… |
| `detail.clusters[].cohesion` | float | 11/300 | 簇内文本相似度。 | 0.244 |
| `detail.clusters[].hedge` | int | 11/300 | 模糊限定词数（「据说」「听说」）。 | 1 |
| `detail.clusters[].material` | int | 11/300 | 是否带材料（图/视频/链接）。 | 3 |
| `detail.clusters[].posts` | int | 11/300 | 同一断言出现在多少条帖上。 | 35 |
| `detail.clusters[].score` | float | 11/300 | 该簇的谣言分。 | 0.901 |
| `detail.clusters[].spread` | int | 11/300 | 跨多少账号。 | 23 |

## rumor.20261117

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 1081 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261117 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 322dd0ae98fdef4562c4327eb5465215b1… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1794850073.6203556 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-17 01:27:53 |
| `comments` | int | 55/300 | 评论数快照。 | 10 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.871, 'verdict': '疑似谣言'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 55/300 | 点赞数快照。 | 100 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 278/300 | 发帖人昵称。 | 桂哥猎手VIP777 |
| `reposts` | int | 55/300 | 抓这条帖时的转发数快照。 | 15 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.871 |
| `src` | str | 278/300 | 帖的来源（keyword/repost）。 | keyword |
| `term` | str | 15/300 | 断言抽取口径（post=整帖前段 / sentence=句级断言）。2026-11-24 起默认 sentence：整帖前 60 字有 86.5% 是长文开头（科普/攻略/事件总结），按整帖聚类会把「这篇很火」误读成「这条说法被 206 个号传播」。 | sentence |
| `text` | str | 278/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 面对用几万彩礼绑架冠姓权与家务的言论，龙飞直接反问：“给你8万在肚子… |
| `text_truncated` | bool | 278/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 278/300 | 发帖人 uid。 | 1640489733 |
| `verdict` | str | 300/300 | 结论文字。 | 未核实说法 |
| `when` | str | 278/300 | 原帖时间原始串。 | Sun Nov 15 16:53:17 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 22/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '同居4年没领证分手女方被判还9.2万 同居4年… |
| `detail.facts` | array | 278/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.n_claims` | int | 22/300 | 抽出的断言数。 | 64 |
| `detail.n_posts` | int | 22/300 | 窗口内帖数。 | 134 |
| `detail.referents` | array | 278/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 22/300 | 该判据的分数。 | 0.871 |
| `detail.skip` | str | 278/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 278/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 278/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 22/300 | 结论文字。 | 疑似谣言 |
| `detail.why` | str | 278/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 22/300 | 断言原文。 | 同居4年没领证分手女方被判还9.2万 同居4年没领证分手男方起诉要彩… |
| `detail.clusters[].cohesion` | float | 22/300 | 簇内文本相似度。 | 0.369 |
| `detail.clusters[].hedge` | int | 22/300 | 模糊限定词数（「据说」「听说」）。 | 2 |
| `detail.clusters[].material` | int | 22/300 | 是否带材料（图/视频/链接）。 | 1 |
| `detail.clusters[].posts` | int | 22/300 | 同一断言出现在多少条帖上。 | 15 |
| `detail.clusters[].score` | float | 22/300 | 该簇的谣言分。 | 0.871 |
| `detail.clusters[].spread` | int | 22/300 | 跨多少账号。 | 12 |

## rumor.20261118

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 596 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261118 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 6e124be24129a36d58cde5c247e8381f68… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795002163.0715528 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-18 19:42:43 |
| `comments` | int | 96/300 | 评论数快照。 | 306 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.25, 'verdict': '单一来源',… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 96/300 | 点赞数快照。 | 14282 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__激女 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 294/300 | 发帖人昵称。 | 激乐大大蒂 |
| `reposts` | int | 96/300 | 抓这条帖时的转发数快照。 | 138 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.25 |
| `src` | str | 294/300 | 帖的来源（keyword/repost）。 | keyword |
| `term` | str | 2/300 | 断言抽取口径（post=整帖前段 / sentence=句级断言）。2026-11-24 起默认 sentence：整帖前 60 字有 86.5% 是长文开头（科普/攻略/事件总结），按整帖聚类会把「这篇很火」误读成「这条说法被 206 个号传播」。 | sentence |
| `text` | str | 294/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | tg，一直很害怕激女，我妹妹是初中生然后搞绘圈的，对女⭕这些不太了解… |
| `text_truncated` | bool | 294/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 激女 |
| `uid` | str | 294/300 | 发帖人 uid。 | 7895256180 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 294/300 | 原帖时间原始串。 | Wed Mar 25 21:10:35 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 6/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '明明污名化的人是你们自己 都打到别人家门口了，… |
| `detail.facts` | array | 294/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.n_claims` | int | 6/300 | 抽出的断言数。 | 86 |
| `detail.n_posts` | int | 6/300 | 窗口内帖数。 | 158 |
| `detail.referents` | array | 294/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 6/300 | 该判据的分数。 | 0.25 |
| `detail.skip` | str | 294/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 294/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 294/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 6/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 294/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 6/300 | 断言原文。 | 明明污名化的人是你们自己 都打到别人家门口了，还叫别人不要还手 那你… |
| `detail.clusters[].cohesion` | float | 6/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 6/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 6/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 6/300 | 同一断言出现在多少条帖上。 | 4 |
| `detail.clusters[].score` | float | 6/300 | 该簇的谣言分。 | 0.25 |
| `detail.clusters[].spread` | int | 6/300 | 跨多少账号。 | 2 |

## rumor.20261119

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 1326 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261119 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | ba4c1b7afe7be6a2552060ac250ee26a17… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795017600.412476 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-19 00:00:00 |
| `comments` | int | 59/300 | 评论数快照。 | 91 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.971, 'verdict': '疑似谣言'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `likes` | int | 59/300 | 点赞数快照。 | 1861 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__宠物动保 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 283/300 | 发帖人昵称。 | 王虎的舰桥 |
| `reposts` | int | 59/300 | 抓这条帖时的转发数快照。 | 146 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.971 |
| `src` | str | 283/300 | 帖的来源（keyword/repost）。 | keyword |
| `term` | str | 16/300 | 断言抽取口径（post=整帖前段 / sentence=句级断言）。2026-11-24 起默认 sentence：整帖前 60 字有 86.5% 是长文开头（科普/攻略/事件总结），按整帖聚类会把「这篇很火」误读成「这条说法被 206 个号传播」。 | sentence |
| `text` | str | 283/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 中国特色的当代赛博动保，实际上跟党和国家一直以来努力开展的真正的动物… |
| `text_truncated` | bool | 283/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 宠物动保 |
| `uid` | str | 283/300 | 发帖人 uid。 | 6545577536 |
| `verdict` | str | 300/300 | 结论文字。 | 未核实说法 |
| `when` | str | 283/300 | 原帖时间原始串。 | Sun Aug 09 16:51:57 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 17/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '有点幽默子 我没绷住 。 自轻自贱到这种程度…… |
| `detail.facts` | array | 283/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.n_claims` | int | 17/300 | 抽出的断言数。 | 125 |
| `detail.n_posts` | int | 17/300 | 窗口内帖数。 | 311 |
| `detail.referents` | array | 283/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 17/300 | 该判据的分数。 | 0.971 |
| `detail.skip` | str | 283/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 283/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 283/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 17/300 | 结论文字。 | 疑似谣言 |
| `detail.why` | str | 283/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 17/300 | 断言原文。 | 有点幽默子 我没绷住 。 自轻自贱到这种程度…… 自始至终在某些人眼… |
| `detail.clusters[].cohesion` | float | 17/300 | 簇内文本相似度。 | 0.615 |
| `detail.clusters[].hedge` | int | 17/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 17/300 | 是否带材料（图/视频/链接）。 | 1 |
| `detail.clusters[].posts` | int | 17/300 | 同一断言出现在多少条帖上。 | 34 |
| `detail.clusters[].score` | float | 17/300 | 该簇的谣言分。 | 0.971 |
| `detail.clusters[].spread` | int | 17/300 | 跨多少账号。 | 16 |

## rumor.20261120

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 1282 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261120 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 096552b3f27660963f1b60b3cfd60697aa… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795147497.2127821 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-20 12:04:57 |
| `comments` | int | 94/300 | 评论数快照。 | 944 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 1.0, 'verdict': '需核查', '… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 94/300 | 点赞数快照。 | 16813 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全女 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 293/300 | 发帖人昵称。 | 那份如此微薄也叫薪水 |
| `reposts` | int | 94/300 | 抓这条帖时的转发数快照。 | 478 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 293/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 293/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 有在全女公司工作的宝宝吗，氛围真的更好吗 |
| `text_truncated` | bool | 293/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 全女 |
| `uid` | str | 293/300 | 发帖人 uid。 | 7870064530 |
| `verdict` | str | 300/300 | 结论文字。 | 需核查 |
| `when` | str | 293/300 | 原帖时间原始串。 | Fri Sep 25 10:03:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 7/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '全男、全女不是本质问题，任何行业赚一半人的钱也… |
| `detail.facts` | array | 293/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.n_claims` | int | 7/300 | 抽出的断言数。 | 40 |
| `detail.n_posts` | int | 7/300 | 窗口内帖数。 | 108 |
| `detail.referents` | array | 293/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 7/300 | 该判据的分数。 | 1.0 |
| `detail.skip` | str | 293/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 293/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 293/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 7/300 | 结论文字。 | 需核查 |
| `detail.why` | str | 293/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 7/300 | 断言原文。 | 全男、全女不是本质问题，任何行业赚一半人的钱也足够了。市面上一直都有… |
| `detail.clusters[].cohesion` | float | 7/300 | 簇内文本相似度。 | 0.481 |
| `detail.clusters[].hedge` | int | 7/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 7/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 7/300 | 同一断言出现在多少条帖上。 | 27 |
| `detail.clusters[].score` | float | 7/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 7/300 | 跨多少账号。 | 17 |

## rumor.20261121

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 6820 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261121 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | e1a3abfa91ccf6516a82e11bbc6c08da00… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795190541.76889 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-21 00:02:21 |
| `comments` | int | 166/300 | 评论数快照。 | 474 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 1.0, 'verdict': '单一来源', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 166/300 | 点赞数快照。 | 4831 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 282/300 | 发帖人昵称。 | 小瑞瑞瑞瑞瑞瑞瑞- |
| `reposts` | int | 166/300 | 抓这条帖时的转发数快照。 | 79 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 282/300 | 帖的来源（keyword/repost）。 | keyword |
| `term` | str | 4/300 | 断言抽取口径（post=整帖前段 / sentence=句级断言）。2026-11-24 起默认 sentence：整帖前 60 字有 86.5% 是长文开头（科普/攻略/事件总结），按整帖聚类会把「这篇很火」误读成「这条说法被 206 个号传播」。 | sentence |
| `text` | str | 282/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #同居4年没领证分手女方被判还9.2万#同居四年，办了婚礼，却没领证… |
| `text_truncated` | bool | 282/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 282/300 | 发帖人 uid。 | 6589608512 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 282/300 | 原帖时间原始串。 | Sun Nov 15 19:02:50 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 18/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '单位一同事儿子找了个广东媳妇，女方没要彩礼，同… |
| `detail.facts` | array | 282/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.n_claims` | int | 18/300 | 抽出的断言数。 | 183 |
| `detail.n_posts` | int | 18/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 282/300 | 指代消解结果（基本为空）。 | 引文:data-hide= |
| `detail.score` | float | 18/300 | 该判据的分数。 | 1.0 |
| `detail.skip` | str | 282/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 |  |
| `detail.stance` | str | 282/300 | 立场判定（基本为空）。 | unverified |
| `detail.todo` | array | 282/300 | 待人工核验的项。 | 引文逐个落地：data-hide=、><span class=、ht… |
| `detail.verdict` | str | 18/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 282/300 | 同上，另一批记录用的键名。 | 低风险 |
| `detail.clusters[].claim` | str | 18/300 | 断言原文。 | 单位一同事儿子找了个广东媳妇，女方没要彩礼，同事感觉过意不去，给了1… |
| `detail.clusters[].cohesion` | float | 18/300 | 簇内文本相似度。 | 0.414 |
| `detail.clusters[].hedge` | int | 18/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 18/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 18/300 | 同一断言出现在多少条帖上。 | 22 |
| `detail.clusters[].score` | float | 18/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 18/300 | 跨多少账号。 | 13 |

## rumor.20261122

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 13118 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261122 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 3c311dd7949939f299462e0a93e66f5a7c… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795277304.4540248 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-22 00:08:24 |
| `comments` | int | 214/300 | 评论数快照。 | 164 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.952, 'verdict': '单一来源'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 214/300 | 点赞数快照。 | 7713 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 277/300 | 发帖人昵称。 | 我莳一颗小虎牙 |
| `reposts` | int | 214/300 | 抓这条帖时的转发数快照。 | 21 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.952 |
| `src` | str | 277/300 | 帖的来源（keyword/repost）。 | keyword |
| `term` | str | 1/300 | 断言抽取口径（post=整帖前段 / sentence=句级断言）。2026-11-24 起默认 sentence：整帖前 60 字有 86.5% 是长文开头（科普/攻略/事件总结），按整帖聚类会把「这篇很火」误读成「这条说法被 206 个号传播」。 | sentence |
| `text` | str | 277/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 女子未婚先孕男方不给彩礼，闺蜜男友竟打算把她介绍给不孕朋友。 我莳一… |
| `text_truncated` | bool | 277/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 277/300 | 发帖人 uid。 | 2181159805 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 277/300 | 原帖时间原始串。 | Tue Nov 17 20:44:01 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 23/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '事实上很多男性其实并不介意入赘的，真正不让女人… |
| `detail.facts` | array | 277/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.n_claims` | int | 23/300 | 抽出的断言数。 | 172 |
| `detail.n_posts` | int | 23/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 277/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 23/300 | 该判据的分数。 | 0.952 |
| `detail.skip` | str | 277/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 277/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 277/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 23/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 277/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 23/300 | 断言原文。 | 事实上很多男性其实并不介意入赘的，真正不让女人找赘婿的是女方家庭和女… |
| `detail.clusters[].cohesion` | float | 23/300 | 簇内文本相似度。 | 0.316 |
| `detail.clusters[].hedge` | int | 23/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 23/300 | 是否带材料（图/视频/链接）。 | 2 |
| `detail.clusters[].posts` | int | 23/300 | 同一断言出现在多少条帖上。 | 42 |
| `detail.clusters[].score` | float | 23/300 | 该簇的谣言分。 | 0.952 |
| `detail.clusters[].spread` | int | 23/300 | 跨多少账号。 | 27 |

## rumor.20261123

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 10029 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261123 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 7d11a7e22be266af97c202e49659a6ce16… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795364050.845095 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-23 00:14:10 |
| `comments` | int | 230/300 | 评论数快照。 | 174 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 1.0, 'verdict': '单一来源', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 230/300 | 点赞数快照。 | 8631 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 279/300 | 发帖人昵称。 | 我莳一颗小虎牙 |
| `reposts` | int | 230/300 | 抓这条帖时的转发数快照。 | 23 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 279/300 | 帖的来源（keyword/repost）。 | keyword |
| `term` | str | 1/300 | 断言抽取口径（post=整帖前段 / sentence=句级断言）。2026-11-24 起默认 sentence：整帖前 60 字有 86.5% 是长文开头（科普/攻略/事件总结），按整帖聚类会把「这篇很火」误读成「这条说法被 206 个号传播」。 | sentence |
| `text` | str | 279/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 女子未婚先孕男方不给彩礼，闺蜜男友竟打算把她介绍给不孕朋友。 我莳一… |
| `text_truncated` | bool | 279/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 279/300 | 发帖人 uid。 | 2181159805 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 279/300 | 原帖时间原始串。 | Tue Nov 17 20:44:01 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 21/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '女人不要找奇奇怪怪的男人就行了。 不准备房子婚… |
| `detail.facts` | array | 279/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.n_claims` | int | 21/300 | 抽出的断言数。 | 156 |
| `detail.n_posts` | int | 21/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 279/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 21/300 | 该判据的分数。 | 1.0 |
| `detail.skip` | str | 279/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 279/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 279/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 21/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 279/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 21/300 | 断言原文。 | 女人不要找奇奇怪怪的男人就行了。 不准备房子婚礼彩礼 就想结婚的、追… |
| `detail.clusters[].cohesion` | float | 21/300 | 簇内文本相似度。 | 0.293 |
| `detail.clusters[].hedge` | int | 21/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 21/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 21/300 | 同一断言出现在多少条帖上。 | 38 |
| `detail.clusters[].score` | float | 21/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 21/300 | 跨多少账号。 | 21 |

## rumor.20261124

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 7411 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261124 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 098fa65eba14165aa2758efb11971a082f… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795450755.4312065 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-24 00:19:15 |
| `comments` | int | 162/300 | 评论数快照。 | 0 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.844, 'verdict': '单一来源'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 162/300 | 点赞数快照。 | 0 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 287/300 | 发帖人昵称。 | 我亿奔正经 |
| `reposts` | int | 162/300 | 抓这条帖时的转发数快照。 | 0 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.844 |
| `src` | str | 287/300 | 帖的来源（keyword/repost）。 | realtime |
| `text` | str | 287/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 大家认真的数一数，她一共说了几个“呀”字 ？ 每听一次都很激动的呀，… |
| `text_truncated` | bool | 287/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 287/300 | 发帖人 uid。 | 5545138391 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 287/300 | 原帖时间原始串。 | Mon Nov 23 23:26:11 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 13/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '记录生活 周日，近7点，网约车女司机说，哎呀，… |
| `detail.facts` | array | 287/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.n_claims` | int | 13/300 | 抽出的断言数。 | 126 |
| `detail.n_posts` | int | 13/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 287/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 13/300 | 该判据的分数。 | 0.844 |
| `detail.shot_n` | int | 7/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 7/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 7/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 287/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 287/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 287/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 13/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 287/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 13/300 | 断言原文。 | 记录生活 周日，近7点，网约车女司机说，哎呀，我今天少挣两小时的钱，… |
| `detail.clusters[].cohesion` | float | 13/300 | 簇内文本相似度。 | 0.336 |
| `detail.clusters[].hedge` | int | 13/300 | 模糊限定词数（「据说」「听说」）。 | 3 |
| `detail.clusters[].material` | int | 13/300 | 是否带材料（图/视频/链接）。 | 23 |
| `detail.clusters[].posts` | int | 13/300 | 同一断言出现在多少条帖上。 | 156 |
| `detail.clusters[].score` | float | 13/300 | 该簇的谣言分。 | 0.844 |
| `detail.clusters[].spread` | int | 13/300 | 跨多少账号。 | 112 |

## rumor.20261125

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 8132 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261125 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 778bc54d5d5ddf579706acc2161096d77e… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795537330.2637541 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-25 00:22:10 |
| `comments` | int | 149/300 | 评论数快照。 | 129 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 1.0, 'verdict': '需核查', '… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 149/300 | 点赞数快照。 | 1417 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 290/300 | 发帖人昵称。 | 那能一样吗V |
| `reposts` | int | 149/300 | 抓这条帖时的转发数快照。 | 109 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 290/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 290/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 老外娶江西老婆需要多少彩礼？答案：我们没有彩礼！ |
| `text_truncated` | bool | 290/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 290/300 | 发帖人 uid。 | 7800826254 |
| `verdict` | str | 300/300 | 结论文字。 | 需核查 |
| `when` | str | 290/300 | 原帖时间原始串。 | Sat Nov 21 09:04:33 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 10/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '工作人员耐心清理拼验，最终为其累计兑换14.8… |
| `detail.facts` | array | 290/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 10/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 129, 'n_kept': 32… |
| `detail.n_claims` | int | 10/300 | 抽出的断言数。 | 10 |
| `detail.n_posts` | int | 10/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 290/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 10/300 | 该判据的分数。 | 1.0 |
| `detail.shot_n` | int | 10/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 10/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 10/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 290/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 290/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 290/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 10/300 | 结论文字。 | 需核查 |
| `detail.why` | str | 290/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 10/300 | 断言原文。 | 工作人员耐心清理拼验，最终为其累计兑换14.87万元，最大限度挽回了… |
| `detail.clusters[].cohesion` | float | 10/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 10/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 10/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 10/300 | 同一断言出现在多少条帖上。 | 9 |
| `detail.clusters[].score` | float | 10/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 10/300 | 跨多少账号。 | 9 |
| `detail.gate.floor` | int | 10/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 10/300 | 切出多少句候选（关闸时等于 n_kept）； | 129 |
| `detail.gate.n_dropped` | int | 10/300 | 被分类器挡掉的句数； | 97 |
| `detail.gate.n_kept` | int | 10/300 | 实际进聚类的句数； | 32 |
| `detail.gate.n_refill` | int | 10/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261126

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 7084 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261126 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 763686ec8deabc8edd6d86aa2279c59bb1… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795623436.887254 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-26 00:17:16 |
| `comments` | int | 175/300 | 评论数快照。 | 1320 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 1.0, 'verdict': '单一来源', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 175/300 | 点赞数快照。 | 7546 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 286/300 | 发帖人昵称。 | 1024专员 |
| `reposts` | int | 175/300 | 抓这条帖时的转发数快照。 | 893 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 286/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 286/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 整整半个小时，一秒钟都没跳过！那个红衣服女士明显把对面这个女的看得透… |
| `text_truncated` | bool | 286/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 286/300 | 发帖人 uid。 | 6420207784 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 286/300 | 原帖时间原始串。 | Sun Nov 22 21:00:41 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 14/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '工作人员耐心清理拼验，最终为其累计兑换14.8… |
| `detail.facts` | array | 286/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 14/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 95, 'n_kept': 24,… |
| `detail.n_claims` | int | 14/300 | 抽出的断言数。 | 7 |
| `detail.n_posts` | int | 14/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 286/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 14/300 | 该判据的分数。 | 1.0 |
| `detail.shot_n` | int | 14/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 14/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 14/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 286/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 286/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 286/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 14/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 286/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 14/300 | 断言原文。 | 工作人员耐心清理拼验，最终为其累计兑换14.87万元，最大限度挽回了… |
| `detail.clusters[].cohesion` | float | 14/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 14/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 14/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 14/300 | 同一断言出现在多少条帖上。 | 5 |
| `detail.clusters[].score` | float | 14/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 14/300 | 跨多少账号。 | 5 |
| `detail.gate.floor` | int | 14/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 14/300 | 切出多少句候选（关闸时等于 n_kept）； | 95 |
| `detail.gate.n_dropped` | int | 14/300 | 被分类器挡掉的句数； | 71 |
| `detail.gate.n_kept` | int | 14/300 | 实际进聚类的句数； | 24 |
| `detail.gate.n_refill` | int | 14/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261127

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 7749 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261127 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 44a38976799e23aced87c558db20b289a8… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795709767.3192415 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-27 00:16:07 |
| `comments` | int | 202/300 | 评论数快照。 | 1356 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.75, 'verdict': '单一来源',… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 202/300 | 点赞数快照。 | 7677 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 288/300 | 发帖人昵称。 | 1024专员 |
| `reposts` | int | 202/300 | 抓这条帖时的转发数快照。 | 910 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.75 |
| `src` | str | 288/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 288/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 整整半个小时，一秒钟都没跳过！那个红衣服女士明显把对面这个女的看得透… |
| `text_truncated` | bool | 288/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 288/300 | 发帖人 uid。 | 6420207784 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 288/300 | 原帖时间原始串。 | Sun Nov 22 21:00:41 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 12/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '搞笑事件A女和B男是朋友 A女和B男的哥哥交情… |
| `detail.facts` | array | 288/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 12/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 114, 'n_kept': 18… |
| `detail.n_claims` | int | 12/300 | 抽出的断言数。 | 9 |
| `detail.n_posts` | int | 12/300 | 窗口内帖数。 | 399 |
| `detail.referents` | array | 288/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 12/300 | 该判据的分数。 | 0.75 |
| `detail.shot_n` | int | 12/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 12/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 12/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 288/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 288/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 288/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 12/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 288/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 12/300 | 断言原文。 | 搞笑事件A女和B男是朋友 A女和B男的哥哥交情很好B找A借钱A借给了… |
| `detail.clusters[].cohesion` | float | 12/300 | 簇内文本相似度。 | 0.388 |
| `detail.clusters[].hedge` | int | 12/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 12/300 | 是否带材料（图/视频/链接）。 | 2 |
| `detail.clusters[].posts` | int | 12/300 | 同一断言出现在多少条帖上。 | 8 |
| `detail.clusters[].score` | float | 12/300 | 该簇的谣言分。 | 0.75 |
| `detail.clusters[].spread` | int | 12/300 | 跨多少账号。 | 8 |
| `detail.gate.floor` | int | 12/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 12/300 | 切出多少句候选（关闸时等于 n_kept）； | 114 |
| `detail.gate.n_dropped` | int | 12/300 | 被分类器挡掉的句数； | 96 |
| `detail.gate.n_kept` | int | 12/300 | 实际进聚类的句数； | 18 |
| `detail.gate.n_refill` | int | 12/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261128

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 7780 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261128 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 650e09298442798bb6727ecaae3b535c08… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795797314.3336713 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-28 00:35:14 |
| `comments` | int | 146/300 | 评论数快照。 | 27 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 1.0, 'verdict': '需核查', '… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 146/300 | 点赞数快照。 | 403 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 289/300 | 发帖人昵称。 | 杰尼龟说 |
| `reposts` | int | 146/300 | 抓这条帖时的转发数快照。 | 10 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 289/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 289/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 台女也生孩子警告了 |
| `text_truncated` | bool | 289/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 289/300 | 发帖人 uid。 | 7844581127 |
| `verdict` | str | 300/300 | 结论文字。 | 需核查 |
| `when` | str | 289/300 | 原帖时间原始串。 | Sun Jun 21 07:04:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 11/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '郭碧婷二胎后全身浮肿下半身失控', 'spre… |
| `detail.facts` | array | 289/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 11/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 110, 'n_kept': 20… |
| `detail.n_claims` | int | 11/300 | 抽出的断言数。 | 6 |
| `detail.n_posts` | int | 11/300 | 窗口内帖数。 | 201 |
| `detail.referents` | array | 289/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 11/300 | 该判据的分数。 | 1.0 |
| `detail.shot_n` | int | 11/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 11/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 11/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.skip` | str | 289/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 太短 |
| `detail.stance` | str | 289/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 289/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 11/300 | 结论文字。 | 需核查 |
| `detail.why` | str | 289/300 | 同上，另一批记录用的键名。 | 太短 |
| `detail.clusters[].claim` | str | 11/300 | 断言原文。 | 郭碧婷二胎后全身浮肿下半身失控 |
| `detail.clusters[].cohesion` | float | 11/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 11/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 11/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 11/300 | 同一断言出现在多少条帖上。 | 13 |
| `detail.clusters[].score` | float | 11/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 11/300 | 跨多少账号。 | 13 |
| `detail.gate.floor` | int | 11/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 11/300 | 切出多少句候选（关闸时等于 n_kept）； | 110 |
| `detail.gate.n_dropped` | int | 11/300 | 被分类器挡掉的句数； | 90 |
| `detail.gate.n_kept` | int | 11/300 | 实际进聚类的句数； | 20 |
| `detail.gate.n_refill` | int | 11/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261129

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 9978 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261129 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | f1b9d654de0dd96c7379cf016130674746… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795882535.009305 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-29 00:15:35 |
| `comments` | int | 206/300 | 评论数快照。 | 18 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '正常讨论', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 206/300 | 点赞数快照。 | 100 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__同性恋 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 287/300 | 发帖人昵称。 | real干大滋 |
| `reposts` | int | 206/300 | 抓这条帖时的转发数快照。 | 1 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 287/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 287/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 上海tx淮海那两家gaybar连关了三个星期了，连隔壁abyss都被… |
| `text_truncated` | bool | 287/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 同性恋 |
| `uid` | str | 287/300 | 发帖人 uid。 | 2822914093 |
| `verdict` | str | 300/300 | 结论文字。 | 正常讨论 |
| `when` | str | 287/300 | 原帖时间原始串。 | Sat Nov 28 16:38:50 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 13/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '这篇帖子暗示，是寄生虫劫持了大脑。', 'sp… |
| `detail.facts` | array | 287/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 13/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 146, 'n_kept': 8,… |
| `detail.n_claims` | int | 13/300 | 抽出的断言数。 | 8 |
| `detail.n_posts` | int | 13/300 | 窗口内帖数。 | 398 |
| `detail.referents` | array | 287/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 13/300 | 该判据的分数。 | 0.0 |
| `detail.shot_n` | int | 13/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 13/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 13/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 287/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 287/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 287/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 13/300 | 结论文字。 | 正常讨论 |
| `detail.why` | str | 287/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 13/300 | 断言原文。 | 这篇帖子暗示，是寄生虫劫持了大脑。 |
| `detail.clusters[].cohesion` | float | 13/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 13/300 | 模糊限定词数（「据说」「听说」）。 | 1 |
| `detail.clusters[].material` | int | 13/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 13/300 | 同一断言出现在多少条帖上。 | 1 |
| `detail.clusters[].score` | float | 13/300 | 该簇的谣言分。 | 0.0 |
| `detail.clusters[].spread` | int | 13/300 | 跨多少账号。 | 1 |
| `detail.gate.floor` | int | 13/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 13/300 | 切出多少句候选（关闸时等于 n_kept）； | 146 |
| `detail.gate.n_dropped` | int | 13/300 | 被分类器挡掉的句数； | 141 |
| `detail.gate.n_kept` | int | 13/300 | 实际进聚类的句数； | 8 |
| `detail.gate.n_refill` | int | 13/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 3 |

## rumor.20261130

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 9574 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261130 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 0b5155771750755502b712df02d3a1cdef… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795968372.122794 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-30 00:06:12 |
| `comments` | int | 214/300 | 评论数快照。 | 323 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.917, 'verdict': '单一来源'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 214/300 | 点赞数快照。 | 1639 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 286/300 | 发帖人昵称。 | 北京人不知道的北京事儿 |
| `reposts` | int | 214/300 | 抓这条帖时的转发数快照。 | 99 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.917 |
| `src` | str | 286/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 286/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 北京有彩礼吗？ |
| `text_truncated` | bool | 286/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 286/300 | 发帖人 uid。 | 1662214194 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 286/300 | 原帖时间原始串。 | Thu Nov 26 07:43:29 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 14/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '婚礼上女孩没穿婚纱，只穿了件敬酒服，喜婆婆当场… |
| `detail.facts` | array | 286/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 14/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 233, 'n_kept': 63… |
| `detail.n_claims` | int | 14/300 | 抽出的断言数。 | 18 |
| `detail.n_posts` | int | 14/300 | 窗口内帖数。 | 398 |
| `detail.referents` | array | 286/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 14/300 | 该判据的分数。 | 0.917 |
| `detail.shot_n` | int | 14/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 14/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 14/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 286/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 286/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 286/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 14/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 286/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 14/300 | 断言原文。 | 婚礼上女孩没穿婚纱，只穿了件敬酒服，喜婆婆当场当司仪，亲友们敲锣打鼓… |
| `detail.clusters[].cohesion` | float | 14/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 14/300 | 模糊限定词数（「据说」「听说」）。 | 1 |
| `detail.clusters[].material` | int | 14/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 14/300 | 同一断言出现在多少条帖上。 | 6 |
| `detail.clusters[].score` | float | 14/300 | 该簇的谣言分。 | 0.917 |
| `detail.clusters[].spread` | int | 14/300 | 跨多少账号。 | 6 |
| `detail.gate.floor` | int | 14/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 14/300 | 切出多少句候选（关闸时等于 n_kept）； | 233 |
| `detail.gate.n_dropped` | int | 14/300 | 被分类器挡掉的句数； | 170 |
| `detail.gate.n_kept` | int | 14/300 | 实际进聚类的句数； | 63 |
| `detail.gate.n_refill` | int | 14/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261201

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 9556 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261201 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 7dc8fbe7bbab1aa81f3c39bdcbe6b135e1… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796054443.310482 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-01 00:00:43 |
| `comments` | int | 242/300 | 评论数快照。 | 47 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '正常讨论', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 242/300 | 点赞数快照。 | 126 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__同性恋 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 283/300 | 发帖人昵称。 | 性学研究僧 |
| `reposts` | int | 242/300 | 抓这条帖时的转发数快照。 | 4 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 283/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 283/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 同性恋不是病，同性恋只是不一样的烟火。小僧问答 |
| `text_truncated` | bool | 283/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 同性恋 |
| `uid` | str | 283/300 | 发帖人 uid。 | 1931040630 |
| `verdict` | str | 300/300 | 结论文字。 | 正常讨论 |
| `when` | str | 283/300 | 原帖时间原始串。 | Fri Nov 24 18:10:22 +0800 2023 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 17/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '柳智敏fm收获两则theqoo热帖，其中一条已… |
| `detail.facts` | array | 283/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 17/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 141, 'n_kept': 8,… |
| `detail.n_claims` | int | 17/300 | 抽出的断言数。 | 8 |
| `detail.n_posts` | int | 17/300 | 窗口内帖数。 | 395 |
| `detail.referents` | array | 283/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 17/300 | 该判据的分数。 | 0.0 |
| `detail.shot_n` | int | 17/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 17/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 17/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 283/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 283/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 283/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 17/300 | 结论文字。 | 正常讨论 |
| `detail.why` | str | 283/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 17/300 | 断言原文。 | 柳智敏fm收获两则theqoo热帖，其中一条已经789楼12万+浏览… |
| `detail.clusters[].cohesion` | float | 17/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 17/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 17/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].posts` | int | 17/300 | 同一断言出现在多少条帖上。 | 1 |
| `detail.clusters[].score` | float | 17/300 | 该簇的谣言分。 | 0.0 |
| `detail.clusters[].spread` | int | 17/300 | 跨多少账号。 | 1 |
| `detail.gate.floor` | int | 17/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 17/300 | 切出多少句候选（关闸时等于 n_kept）； | 141 |
| `detail.gate.n_dropped` | int | 17/300 | 被分类器挡掉的句数； | 134 |
| `detail.gate.n_kept` | int | 17/300 | 实际进聚类的句数； | 8 |
| `detail.gate.n_refill` | int | 17/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 1 |

## rumor.20261202

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 9280 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261202 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | f767425ceced82fea581f2e3f3a010af60… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796140929.3758867 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-02 00:02:09 |
| `comments` | int | 171/300 | 评论数快照。 | 25 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.607, 'verdict': '单一来源'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 171/300 | 点赞数快照。 | 385 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 285/300 | 发帖人昵称。 | 邪能之槌 |
| `reposts` | int | 171/300 | 抓这条帖时的转发数快照。 | 13 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.607 |
| `src` | str | 285/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 285/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 她现男友也是个勇士啊 |
| `text_truncated` | bool | 285/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 285/300 | 发帖人 uid。 | 6284371042 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 285/300 | 原帖时间原始串。 | Tue Dec 01 18:58:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 15/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '：《婚约财产纠纷中如何区分彩礼与赠与？乐安杨允… |
| `detail.facts` | array | 285/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 15/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 242, 'n_kept': 63… |
| `detail.n_claims` | int | 15/300 | 抽出的断言数。 | 19 |
| `detail.n_posts` | int | 15/300 | 窗口内帖数。 | 398 |
| `detail.referents` | array | 285/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 15/300 | 该判据的分数。 | 0.607 |
| `detail.shot_n` | int | 15/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 15/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 15/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 285/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 太短 |
| `detail.stance` | str | 285/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 285/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 15/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 285/300 | 同上，另一批记录用的键名。 | 太短 |
| `detail.clusters[].claim` | str | 15/300 | 断言原文。 | ：《婚约财产纠纷中如何区分彩礼与赠与？乐安杨允浩律师解析判例》 婚约… |
| `detail.clusters[].cohesion` | float | 15/300 | 簇内文本相似度。 | 0.305 |
| `detail.clusters[].hedge` | int | 15/300 | 模糊限定词数（「据说」「听说」）。 | 1 |
| `detail.clusters[].material` | int | 15/300 | 是否带材料（图/视频/链接）。 | 15 |
| `detail.clusters[].posts` | int | 15/300 | 同一断言出现在多少条帖上。 | 39 |
| `detail.clusters[].score` | float | 15/300 | 该簇的谣言分。 | 0.607 |
| `detail.clusters[].spread` | int | 15/300 | 跨多少账号。 | 36 |
| `detail.gate.floor` | int | 15/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 15/300 | 切出多少句候选（关闸时等于 n_kept）； | 242 |
| `detail.gate.n_dropped` | int | 15/300 | 被分类器挡掉的句数； | 179 |
| `detail.gate.n_kept` | int | 15/300 | 实际进聚类的句数； | 63 |
| `detail.gate.n_refill` | int | 15/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261203

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 8497 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261203 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 46ccdba44fd9aef438fcf1d2983bdce9ef… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796227564.2009912 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-03 00:06:04 |
| `comments` | int | 116/300 | 评论数快照。 | 0 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.621, 'verdict': '单一来源'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 116/300 | 点赞数快照。 | 0 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 291/300 | 发帖人昵称。 | 快上车吧 |
| `reposts` | int | 116/300 | 抓这条帖时的转发数快照。 | 0 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.621 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | realtime |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #彩礼8万8谈到5万婚事黄了#最烦算计的人十几万的车眼睛都不眨就买了… |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 291/300 | 发帖人 uid。 | 3141903435 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 291/300 | 原帖时间原始串。 | Wed Dec 02 23:57:52 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 9/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '：《婚约财产纠纷中如何区分彩礼与赠与？乐安杨允… |
| `detail.facts` | array | 291/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 9/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 274, 'n_kept': 76… |
| `detail.n_claims` | int | 9/300 | 抽出的断言数。 | 17 |
| `detail.n_posts` | int | 9/300 | 窗口内帖数。 | 399 |
| `detail.referents` | array | 291/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 9/300 | 该判据的分数。 | 0.621 |
| `detail.shot_n` | int | 9/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 9/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 9/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 291/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 291/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 291/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 9/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 291/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 9/300 | 断言原文。 | ：《婚约财产纠纷中如何区分彩礼与赠与？乐安杨允浩律师解析判例》 婚约… |
| `detail.clusters[].cohesion` | float | 9/300 | 簇内文本相似度。 | 0.312 |
| `detail.clusters[].hedge` | int | 9/300 | 模糊限定词数（「据说」「听说」）。 | 1 |
| `detail.clusters[].material` | int | 9/300 | 是否带材料（图/视频/链接）。 | 19 |
| `detail.clusters[].posts` | int | 9/300 | 同一断言出现在多少条帖上。 | 51 |
| `detail.clusters[].score` | float | 9/300 | 该簇的谣言分。 | 0.621 |
| `detail.clusters[].spread` | int | 9/300 | 跨多少账号。 | 45 |
| `detail.gate.floor` | int | 9/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 9/300 | 切出多少句候选（关闸时等于 n_kept）； | 274 |
| `detail.gate.n_dropped` | int | 9/300 | 被分类器挡掉的句数； | 198 |
| `detail.gate.n_kept` | int | 9/300 | 实际进聚类的句数； | 76 |
| `detail.gate.n_refill` | int | 9/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261204

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 8906 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261204 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 73ee53af7f061d2f22bb4bb6515ca9bdcf… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796313869.219052 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-04 00:04:29 |
| `comments` | int | 127/300 | 评论数快照。 | 94 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '正常讨论', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 127/300 | 点赞数快照。 | 2765 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 288/300 | 发帖人昵称。 | 王虎的舰桥 |
| `reposts` | int | 127/300 | 抓这条帖时的转发数快照。 | 34 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 288/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 288/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 一个正论：能用“生孩子警告”来进行要挟的，无分性别立场动机，其心态确… |
| `text_truncated` | bool | 288/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 288/300 | 发帖人 uid。 | 6545577536 |
| `verdict` | str | 300/300 | 结论文字。 | 正常讨论 |
| `when` | str | 288/300 | 原帖时间原始串。 | Tue Oct 07 12:11:51 +0800 2025 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 12/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '女性单独决定生育子女后，根 据儿童利益最大化原… |
| `detail.facts` | array | 288/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 12/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 81, 'n_kept': 8, … |
| `detail.n_claims` | int | 12/300 | 抽出的断言数。 | 6 |
| `detail.n_posts` | int | 12/300 | 窗口内帖数。 | 143 |
| `detail.referents` | array | 288/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 12/300 | 该判据的分数。 | 0.0 |
| `detail.shot_n` | int | 12/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 12/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 12/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.skip` | str | 288/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 288/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 288/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 12/300 | 结论文字。 | 正常讨论 |
| `detail.why` | str | 288/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 12/300 | 断言原文。 | 女性单独决定生育子女后，根 据儿童利益最大化原则，不直接抚养非婚生 … |
| `detail.clusters[].cohesion` | float | 12/300 | 簇内文本相似度。 | 0.5 |
| `detail.clusters[].hedge` | int | 12/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 12/300 | 是否带材料（图/视频/链接）。 | 2 |
| `detail.clusters[].posts` | int | 12/300 | 同一断言出现在多少条帖上。 | 2 |
| `detail.clusters[].score` | float | 12/300 | 该簇的谣言分。 | 0.0 |
| `detail.clusters[].spread` | int | 12/300 | 跨多少账号。 | 2 |
| `detail.gate.floor` | int | 12/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 12/300 | 切出多少句候选（关闸时等于 n_kept）； | 81 |
| `detail.gate.n_dropped` | int | 12/300 | 被分类器挡掉的句数； | 76 |
| `detail.gate.n_kept` | int | 12/300 | 实际进聚类的句数； | 8 |
| `detail.gate.n_refill` | int | 12/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 3 |

## rumor.20261205

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 862 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261205 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 29389620e623867a10f5acb489eae7a4aa… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796400833.2319334 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-05 00:13:53 |
| `comments` | int | 128/300 | 评论数快照。 | 94 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '正常讨论', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 128/300 | 点赞数快照。 | 2765 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 291/300 | 发帖人昵称。 | 王虎的舰桥 |
| `reposts` | int | 128/300 | 抓这条帖时的转发数快照。 | 34 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 一个正论：能用“生孩子警告”来进行要挟的，无分性别立场动机，其心态确… |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 291/300 | 发帖人 uid。 | 6545577536 |
| `verdict` | str | 300/300 | 结论文字。 | 正常讨论 |
| `when` | str | 291/300 | 原帖时间原始串。 | Tue Oct 07 12:11:51 +0800 2025 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 9/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '女性单独决定生育子女后，根 据儿童利益最大化原… |
| `detail.facts` | array | 291/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 9/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 81, 'n_kept': 8, … |
| `detail.n_claims` | int | 9/300 | 抽出的断言数。 | 6 |
| `detail.n_posts` | int | 9/300 | 窗口内帖数。 | 143 |
| `detail.referents` | array | 291/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 9/300 | 该判据的分数。 | 0.0 |
| `detail.shot_n` | int | 9/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 9/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 9/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.skip` | str | 291/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 291/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 291/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 9/300 | 结论文字。 | 正常讨论 |
| `detail.why` | str | 291/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].claim` | str | 9/300 | 断言原文。 | 女性单独决定生育子女后，根 据儿童利益最大化原则，不直接抚养非婚生 … |
| `detail.clusters[].cohesion` | float | 9/300 | 簇内文本相似度。 | 0.5 |
| `detail.clusters[].hedge` | int | 9/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 9/300 | 是否带材料（图/视频/链接）。 | 2 |
| `detail.clusters[].posts` | int | 9/300 | 同一断言出现在多少条帖上。 | 2 |
| `detail.clusters[].score` | float | 9/300 | 该簇的谣言分。 | 0.0 |
| `detail.clusters[].spread` | int | 9/300 | 跨多少账号。 | 2 |
| `detail.gate.floor` | int | 9/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 9/300 | 切出多少句候选（关闸时等于 n_kept）； | 81 |
| `detail.gate.n_dropped` | int | 9/300 | 被分类器挡掉的句数； | 76 |
| `detail.gate.n_kept` | int | 9/300 | 实际进聚类的句数； | 8 |
| `detail.gate.n_refill` | int | 9/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 3 |

## rumor.20261206

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 5192 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261206 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 74efa39a548fbf7e97e725dd91d55f725d… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796658964.6090193 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-06 01:10:07 |
| `code` | str | 8/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 170/300 | 评论数快照。 | 41 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 1.0, 'verdict': '表述扩散（未判… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 170/300 | 点赞数快照。 | 385 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 290/300 | 发帖人昵称。 | 那能一样吗V |
| `rejudged` | str | 8/300 | 被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。 | 2026-12-07 23:56:04 |
| `reposts` | int | 170/300 | 抓这条帖时的转发数快照。 | 34 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 290/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 290/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #女子收31万彩礼失联辩称包养#看到没，俩月收了31万彩礼之后失联不… |
| `text_truncated` | bool | 290/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 290/300 | 发帖人 uid。 | 7800826254 |
| `verdict` | str | 300/300 | 结论文字。 | 表述扩散（未判真伪） |
| `when` | str | 290/300 | 原帖时间原始串。 | Sat Dec 05 08:32:37 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 10/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '工作人员耐心清理拼验，最终为其累计兑换14.8… |
| `detail.facts` | array | 290/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 10/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 1284, 'n_kept': 1… |
| `detail.n_claims` | int | 10/300 | 抽出的断言数。 | 338 |
| `detail.n_posts` | int | 10/300 | 窗口内帖数。 | 3294 |
| `detail.referents` | array | 290/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 10/300 | 该判据的分数。 | 1.0 |
| `detail.shot_n` | int | 2/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 2/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 2/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 290/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 290/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 290/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 10/300 | 结论文字。 | 表述扩散（未判真伪） |
| `detail.why` | str | 290/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 10/300 | 簇代表句 | 1.0 |
| `detail.clusters[].claim` | str | 10/300 | 断言原文。 | 工作人员耐心清理拼验，最终为其累计兑换14.87万元，最大限度挽回了… |
| `detail.clusters[].cohesion` | float | 10/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 10/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 10/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].mids` | array | 10/300 | 簇内帖 mid 列表 | 5369155853224764 |
| `detail.clusters[].posts` | int | 10/300 | 同一断言出现在多少条帖上。 | 10 |
| `detail.clusters[].score` | float | 10/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 10/300 | 跨多少账号。 | 10 |
| `detail.gate.floor` | int | 10/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 10/300 | 切出多少句候选（关闸时等于 n_kept）； | 1284 |
| `detail.gate.n_dropped` | int | 10/300 | 被分类器挡掉的句数； | 0 |
| `detail.gate.n_kept` | int | 10/300 | 实际进聚类的句数； | 1284 |
| `detail.gate.n_refill` | int | 10/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261207

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 6389 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261207 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 8db8836d6d5844c68bddd6b5ce328edfb0… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796659093.5483432 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-07 00:16:51 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 125/300 | 评论数快照。 | 65 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 1.0, 'verdict': '表述扩散（未判… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 125/300 | 点赞数快照。 | 210 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 292/300 | 发帖人昵称。 | C科技 |
| `rejudged` | str | 8/300 | 被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。 | 2026-12-07 23:58:13 |
| `reposts` | int | 125/300 | 抓这条帖时的转发数快照。 | 6 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 292/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 292/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 女方父亲称彩礼已花完。这事很简单，既然退婚了，20万彩礼就该退还。女… |
| `text_truncated` | bool | 292/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 292/300 | 发帖人 uid。 | 1823630913 |
| `verdict` | str | 300/300 | 结论文字。 | 表述扩散（未判真伪） |
| `when` | str | 292/300 | 原帖时间原始串。 | Sun Dec 06 21:16:24 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 8/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '工作人员耐心清理拼验，最终为其累计兑换14.8… |
| `detail.facts` | array | 292/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 8/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 1284, 'n_kept': 1… |
| `detail.n_claims` | int | 8/300 | 抽出的断言数。 | 344 |
| `detail.n_posts` | int | 8/300 | 窗口内帖数。 | 3294 |
| `detail.referents` | array | 292/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 8/300 | 该判据的分数。 | 1.0 |
| `detail.skip` | str | 292/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 |  |
| `detail.stance` | str | 292/300 | 立场判定（基本为空）。 | unverified |
| `detail.todo` | array | 292/300 | 待人工核验的项。 | 查该主体的主管机构/当事机构是否有一手发布（不是转载） |
| `detail.verdict` | str | 8/300 | 结论文字。 | 表述扩散（未判真伪） |
| `detail.why` | str | 292/300 | 同上，另一批记录用的键名。 | 低风险 |
| `detail.clusters[].center` | float | 8/300 | 簇代表句 | 1.0 |
| `detail.clusters[].claim` | str | 8/300 | 断言原文。 | 工作人员耐心清理拼验，最终为其累计兑换14.87万元，最大限度挽回了… |
| `detail.clusters[].cohesion` | float | 8/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 8/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 8/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].mids` | array | 8/300 | 簇内帖 mid 列表 | 5369155853224764 |
| `detail.clusters[].posts` | int | 8/300 | 同一断言出现在多少条帖上。 | 10 |
| `detail.clusters[].score` | float | 8/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 8/300 | 跨多少账号。 | 10 |
| `detail.gate.floor` | int | 8/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 8/300 | 切出多少句候选（关闸时等于 n_kept）； | 1284 |
| `detail.gate.n_dropped` | int | 8/300 | 被分类器挡掉的句数； | 0 |
| `detail.gate.n_kept` | int | 8/300 | 实际进聚类的句数； | 1284 |
| `detail.gate.n_refill` | int | 8/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261208

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 5437 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261208 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 3a197701e1ab7bbef1c61e4b72591ac38f… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796661364.6662362 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-08 00:36:04 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 179/300 | 评论数快照。 | 50 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.25, 'verdict': '单一来源',… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 179/300 | 点赞数快照。 | 471 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全职妈妈 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 290/300 | 发帖人昵称。 | 那能一样吗V |
| `reposts` | int | 179/300 | 抓这条帖时的转发数快照。 | 31 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.25 |
| `src` | str | 290/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 290/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 少了少了，家庭主妇的官方指导价是年薪124万[笑哈哈] |
| `text_raw` | str | 246/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 少了少了，家庭主妇的官方指导价是年薪124万<span class=… |
| `text_truncated` | bool | 290/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 全职妈妈 |
| `uid` | str | 290/300 | 发帖人 uid。 | 7800826254 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 290/300 | 原帖时间原始串。 | Thu Dec 03 07:45:45 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 10/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '爸爸在外面工作赚钱养家，不也是家务的一部分 是… |
| `detail.facts` | array | 290/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 10/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 99, 'n_kept': 15,… |
| `detail.n_claims` | int | 10/300 | 抽出的断言数。 | 7 |
| `detail.n_posts` | int | 10/300 | 窗口内帖数。 | 395 |
| `detail.referents` | array | 290/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 10/300 | 该判据的分数。 | 0.25 |
| `detail.shot_n` | int | 10/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 10/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 10/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 290/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 290/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 290/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 10/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 290/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 10/300 | 簇代表句 | 0.821 |
| `detail.clusters[].claim` | str | 10/300 | 断言原文。 | 爸爸在外面工作赚钱养家，不也是家务的一部分 是之前选了家务补偿200… |
| `detail.clusters[].cohesion` | float | 10/300 | 簇内文本相似度。 | 0.933 |
| `detail.clusters[].hedge` | int | 10/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 10/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].mids` | array | 10/300 | 簇内帖 mid 列表 | 5313725141620096 |
| `detail.clusters[].posts` | int | 10/300 | 同一断言出现在多少条帖上。 | 4 |
| `detail.clusters[].score` | float | 10/300 | 该簇的谣言分。 | 0.25 |
| `detail.clusters[].spread` | int | 10/300 | 跨多少账号。 | 2 |
| `detail.gate.floor` | int | 10/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 10/300 | 切出多少句候选（关闸时等于 n_kept）； | 99 |
| `detail.gate.n_dropped` | int | 10/300 | 被分类器挡掉的句数； | 84 |
| `detail.gate.n_kept` | int | 10/300 | 实际进聚类的句数； | 15 |
| `detail.gate.n_refill` | int | 10/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261209

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 6037 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261209 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | b1d810c4eba787443a90761fe908c8b6c1… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796745653.6735117 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-09 00:00:53 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 134/300 | 评论数快照。 | 198 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.917, 'verdict': '表述扩散（… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 134/300 | 点赞数快照。 | 594 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 292/300 | 发帖人昵称。 | 拆千办 |
| `reposts` | int | 134/300 | 抓这条帖时的转发数快照。 | 24 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.917 |
| `src` | str | 292/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 292/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #退婚未退彩礼女孩称抑郁症加重#    我真不行了，这怎么还整出来「… |
| `text_raw` | str | 253/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | <a  href="https://m.weibo.cn/searc… |
| `text_truncated` | bool | 292/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | True |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 292/300 | 发帖人 uid。 | 6631101126 |
| `verdict` | str | 300/300 | 结论文字。 | 表述扩散（未判真伪） |
| `when` | str | 292/300 | 原帖时间原始串。 | Mon Dec 07 16:05:34 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 8/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '12月6日晚，当事女孩曾某某告诉新京报 ，双方… |
| `detail.facts` | array | 292/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 8/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 93, 'n_kept': 41,… |
| `detail.n_claims` | int | 8/300 | 抽出的断言数。 | 7 |
| `detail.n_posts` | int | 8/300 | 窗口内帖数。 | 398 |
| `detail.referents` | array | 292/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 8/300 | 该判据的分数。 | 0.917 |
| `detail.shot_n` | int | 8/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 8/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 8/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 292/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 292/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 292/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 8/300 | 结论文字。 | 表述扩散（未判真伪） |
| `detail.why` | str | 292/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 8/300 | 簇代表句 | 0.95 |
| `detail.clusters[].claim` | str | 8/300 | 断言原文。 | 12月6日晚，当事女孩曾某某告诉新京报 ，双方订婚时她才17岁，她多… |
| `detail.clusters[].cohesion` | float | 8/300 | 簇内文本相似度。 | 0.917 |
| `detail.clusters[].hedge` | int | 8/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 8/300 | 是否带材料（图/视频/链接）。 | 1 |
| `detail.clusters[].mids` | array | 8/300 | 簇内帖 mid 列表 | 5373455232926718 |
| `detail.clusters[].posts` | int | 8/300 | 同一断言出现在多少条帖上。 | 12 |
| `detail.clusters[].score` | float | 8/300 | 该簇的谣言分。 | 0.917 |
| `detail.clusters[].spread` | int | 8/300 | 跨多少账号。 | 11 |
| `detail.gate.floor` | int | 8/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 8/300 | 切出多少句候选（关闸时等于 n_kept）； | 93 |
| `detail.gate.n_dropped` | int | 8/300 | 被分类器挡掉的句数； | 52 |
| `detail.gate.n_kept` | int | 8/300 | 实际进聚类的句数； | 41 |
| `detail.gate.n_refill` | int | 8/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261210

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 4271 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261210 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | e2ecf0d95ed2f8a38a48dc216775010a77… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796840971.4231217 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-10 02:29:31 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 143/300 | 评论数快照。 | 28 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.286, 'verdict': '单一来源'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 143/300 | 点赞数快照。 | 698 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全职妈妈 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 291/300 | 发帖人昵称。 | 投鱼问道 |
| `reposts` | int | 143/300 | 抓这条帖时的转发数快照。 | 69 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.286 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 以前有很多同事，老婆收入一般不高，生了孩子后，想着请个保姆和老婆工资… |
| `text_raw` | str | 242/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 全职妈妈工资条  |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | True |
| `topic` | str | 300/300 | 议题名。 | 全职妈妈 |
| `uid` | str | 291/300 | 发帖人 uid。 | 1888116862 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 291/300 | 原帖时间原始串。 | Sat Nov 14 22:04:33 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 9/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '31岁宝妈唐艺热辣唱跳惊艳《中国梦之声》，全职… |
| `detail.facts` | array | 291/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 9/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 108, 'n_kept': 16… |
| `detail.n_claims` | int | 9/300 | 抽出的断言数。 | 7 |
| `detail.n_posts` | int | 9/300 | 窗口内帖数。 | 395 |
| `detail.referents` | array | 291/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 9/300 | 该判据的分数。 | 0.286 |
| `detail.shot_n` | int | 9/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 9/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 9/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 291/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 291/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 291/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 9/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 291/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 9/300 | 簇代表句 | 1.0 |
| `detail.clusters[].claim` | str | 9/300 | 断言原文。 | 31岁宝妈唐艺热辣唱跳惊艳《中国梦之声》，全职妈妈舞台追梦获导师全票… |
| `detail.clusters[].cohesion` | float | 9/300 | 簇内文本相似度。 | 0.53 |
| `detail.clusters[].hedge` | int | 9/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 9/300 | 是否带材料（图/视频/链接）。 | 5 |
| `detail.clusters[].mids` | array | 9/300 | 簇内帖 mid 列表 | 5313798966608794 |
| `detail.clusters[].posts` | int | 9/300 | 同一断言出现在多少条帖上。 | 7 |
| `detail.clusters[].score` | float | 9/300 | 该簇的谣言分。 | 0.286 |
| `detail.clusters[].spread` | int | 9/300 | 跨多少账号。 | 7 |
| `detail.gate.floor` | int | 9/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 9/300 | 切出多少句候选（关闸时等于 n_kept）； | 108 |
| `detail.gate.n_dropped` | int | 9/300 | 被分类器挡掉的句数； | 92 |
| `detail.gate.n_kept` | int | 9/300 | 实际进聚类的句数； | 16 |
| `detail.gate.n_refill` | int | 9/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261211

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 7305 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261211 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 264db717099f07a042aff3d5f7c33d86cd… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796919650.3898702 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-11 00:20:50 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 116/300 | 评论数快照。 | 27 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '正常讨论', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 116/300 | 点赞数快照。 | 402 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 291/300 | 发帖人昵称。 | 杰尼龟说 |
| `reposts` | int | 116/300 | 抓这条帖时的转发数快照。 | 10 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 台女也生孩子警告了 |
| `text_raw` | str | 256/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 台女也生孩子警告了  |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 291/300 | 发帖人 uid。 | 7844581127 |
| `verdict` | str | 300/300 | 结论文字。 | 正常讨论 |
| `when` | str | 291/300 | 原帖时间原始串。 | Sun Jun 21 07:04:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 9/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '网友投稿：以后遇到生孩子警告', 'sprea… |
| `detail.facts` | array | 291/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 9/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 64, 'n_kept': 8, … |
| `detail.n_claims` | int | 9/300 | 抽出的断言数。 | 6 |
| `detail.n_posts` | int | 9/300 | 窗口内帖数。 | 154 |
| `detail.referents` | array | 291/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 9/300 | 该判据的分数。 | 0.0 |
| `detail.shot_n` | int | 9/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 9/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 9/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.skip` | str | 291/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 太短 |
| `detail.stance` | str | 291/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 291/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 9/300 | 结论文字。 | 正常讨论 |
| `detail.why` | str | 291/300 | 同上，另一批记录用的键名。 | 太短 |
| `detail.clusters[].center` | float | 9/300 | 簇代表句 | 0.75 |
| `detail.clusters[].claim` | str | 9/300 | 断言原文。 | 网友投稿：以后遇到生孩子警告 |
| `detail.clusters[].cohesion` | float | 9/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 9/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 9/300 | 是否带材料（图/视频/链接）。 | 1 |
| `detail.clusters[].mids` | array | 9/300 | 簇内帖 mid 列表 | 4836746251208347 |
| `detail.clusters[].posts` | int | 9/300 | 同一断言出现在多少条帖上。 | 2 |
| `detail.clusters[].score` | float | 9/300 | 该簇的谣言分。 | 0.0 |
| `detail.clusters[].spread` | int | 9/300 | 跨多少账号。 | 1 |
| `detail.gate.floor` | int | 9/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 9/300 | 切出多少句候选（关闸时等于 n_kept）； | 64 |
| `detail.gate.n_dropped` | int | 9/300 | 被分类器挡掉的句数； | 60 |
| `detail.gate.n_kept` | int | 9/300 | 实际进聚类的句数； | 8 |
| `detail.gate.n_refill` | int | 9/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 4 |

## rumor.20261212

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 8461 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261212 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 46aafb03f228fd7734addf176f52e706f7… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797004946.012379 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-12 00:02:26 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 116/300 | 评论数快照。 | 83 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '正常讨论', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 116/300 | 点赞数快照。 | 900 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 291/300 | 发帖人昵称。 | 斯图卡98 |
| `reposts` | int | 116/300 | 抓这条帖时的转发数快照。 | 64 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 西药还是药效强，直接治好了某些人的“免费保姆”，“生孩子警告”、“性… |
| `text_raw` | str | 242/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 西药还是药效强，直接治好了某些人的“免费保姆”，“生孩子警告”、“性… |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 291/300 | 发帖人 uid。 | 3279710155 |
| `verdict` | str | 300/300 | 结论文字。 | 正常讨论 |
| `when` | str | 291/300 | 原帖时间原始串。 | Mon May 18 16:06:48 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 9/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '网友投稿：以后遇到生孩子警告', 'sprea… |
| `detail.facts` | array | 291/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 9/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 64, 'n_kept': 8, … |
| `detail.n_claims` | int | 9/300 | 抽出的断言数。 | 6 |
| `detail.n_posts` | int | 9/300 | 窗口内帖数。 | 154 |
| `detail.referents` | array | 291/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 9/300 | 该判据的分数。 | 0.0 |
| `detail.shot_n` | int | 9/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 9/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 9/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.skip` | str | 291/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 291/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 291/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 9/300 | 结论文字。 | 正常讨论 |
| `detail.why` | str | 291/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 9/300 | 簇代表句 | 0.75 |
| `detail.clusters[].claim` | str | 9/300 | 断言原文。 | 网友投稿：以后遇到生孩子警告 |
| `detail.clusters[].cohesion` | float | 9/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 9/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 9/300 | 是否带材料（图/视频/链接）。 | 1 |
| `detail.clusters[].mids` | array | 9/300 | 簇内帖 mid 列表 | 4836746251208347 |
| `detail.clusters[].posts` | int | 9/300 | 同一断言出现在多少条帖上。 | 2 |
| `detail.clusters[].score` | float | 9/300 | 该簇的谣言分。 | 0.0 |
| `detail.clusters[].spread` | int | 9/300 | 跨多少账号。 | 1 |
| `detail.gate.floor` | int | 9/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 9/300 | 切出多少句候选（关闸时等于 n_kept）； | 64 |
| `detail.gate.n_dropped` | int | 9/300 | 被分类器挡掉的句数； | 60 |
| `detail.gate.n_kept` | int | 9/300 | 实际进聚类的句数； | 8 |
| `detail.gate.n_refill` | int | 9/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 4 |

## rumor.20261213

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 8472 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261213 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | b4ae3d1073c43b26b8f4000531aa6cadf0… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797092121.7151856 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-13 00:15:21 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 163/300 | 评论数快照。 | 68 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.688, 'verdict': '表述扩散（… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 163/300 | 点赞数快照。 | 227 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 287/300 | 发帖人昵称。 | 军武吐槽 |
| `reposts` | int | 163/300 | 抓这条帖时的转发数快照。 | 12 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.688 |
| `src` | str | 287/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 287/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 好险 |
| `text_raw` | str | 238/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 好险  |
| `text_truncated` | bool | 287/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 287/300 | 发帖人 uid。 | 7467004060 |
| `verdict` | str | 300/300 | 结论文字。 | 表述扩散（未判真伪） |
| `when` | str | 287/300 | 原帖时间原始串。 | Sat Dec 12 20:21:30 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 13/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '男子回应前妻离婚转移420万彩礼 【 法官回应… |
| `detail.facts` | array | 287/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 13/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 150, 'n_kept': 69… |
| `detail.n_claims` | int | 13/300 | 抽出的断言数。 | 7 |
| `detail.n_posts` | int | 13/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 287/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 13/300 | 该判据的分数。 | 0.688 |
| `detail.shot_n` | int | 13/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 13/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 13/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 287/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 太短 |
| `detail.stance` | str | 287/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 287/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 13/300 | 结论文字。 | 表述扩散（未判真伪） |
| `detail.why` | str | 287/300 | 同上，另一批记录用的键名。 | 太短 |
| `detail.clusters[].center` | float | 13/300 | 簇代表句 | 0.983 |
| `detail.clusters[].claim` | str | 13/300 | 断言原文。 | 男子回应前妻离婚转移420万彩礼 【 法官回应女子转移420万彩礼离… |
| `detail.clusters[].cohesion` | float | 13/300 | 簇内文本相似度。 | 0.463 |
| `detail.clusters[].hedge` | int | 13/300 | 模糊限定词数（「据说」「听说」）。 | 2 |
| `detail.clusters[].material` | int | 13/300 | 是否带材料（图/视频/链接）。 | 18 |
| `detail.clusters[].mids` | array | 13/300 | 簇内帖 mid 列表 | 5374860920095779 |
| `detail.clusters[].posts` | int | 13/300 | 同一断言出现在多少条帖上。 | 60 |
| `detail.clusters[].score` | float | 13/300 | 该簇的谣言分。 | 0.688 |
| `detail.clusters[].spread` | int | 13/300 | 跨多少账号。 | 56 |
| `detail.gate.floor` | int | 13/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 13/300 | 切出多少句候选（关闸时等于 n_kept）； | 150 |
| `detail.gate.n_dropped` | int | 13/300 | 被分类器挡掉的句数； | 81 |
| `detail.gate.n_kept` | int | 13/300 | 实际进聚类的句数； | 69 |
| `detail.gate.n_refill` | int | 13/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261214

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 9430 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261214 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 30bd3f420215799f8b6eaabe2aac9774d3… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797177772.8630176 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-14 00:02:52 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 159/300 | 评论数快照。 | 0 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.533, 'verdict': '表述扩散（… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 159/300 | 点赞数快照。 | 1 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 289/300 | 发帖人昵称。 | 山村大郎-1 |
| `reposts` | int | 159/300 | 抓这条帖时的转发数快照。 | 0 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.533 |
| `src` | str | 289/300 | 帖的来源（keyword/repost）。 | realtime |
| `text` | str | 289/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | #为什么婚后经济会更紧张#父母一边催婚，一边又拿不出钱来，你都不知道… |
| `text_raw` | str | 240/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | <a  href="https://m.weibo.cn/searc… |
| `text_truncated` | bool | 289/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 289/300 | 发帖人 uid。 | 7835232473 |
| `verdict` | str | 300/300 | 结论文字。 | 表述扩散（未判真伪） |
| `when` | str | 289/300 | 原帖时间原始串。 | Sun Dec 13 23:49:28 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 11/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '孙宇晨向遇害厨师家属捐款15万美元 以结婚为目… |
| `detail.facts` | array | 289/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 11/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 137, 'n_kept': 58… |
| `detail.n_claims` | int | 11/300 | 抽出的断言数。 | 14 |
| `detail.n_posts` | int | 11/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 289/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 11/300 | 该判据的分数。 | 0.533 |
| `detail.shot_n` | int | 11/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 11/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 11/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 289/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 289/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 289/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 11/300 | 结论文字。 | 表述扩散（未判真伪） |
| `detail.why` | str | 289/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 11/300 | 簇代表句 | 0.973 |
| `detail.clusters[].claim` | str | 11/300 | 断言原文。 | 孙宇晨向遇害厨师家属捐款15万美元 以结婚为目的谈恋爱7个月，花费5… |
| `detail.clusters[].cohesion` | float | 11/300 | 簇内文本相似度。 | 0.332 |
| `detail.clusters[].hedge` | int | 11/300 | 模糊限定词数（「据说」「听说」）。 | 1 |
| `detail.clusters[].material` | int | 11/300 | 是否带材料（图/视频/链接）。 | 17 |
| `detail.clusters[].mids` | array | 11/300 | 簇内帖 mid 列表 | 5375678577907944 |
| `detail.clusters[].posts` | int | 11/300 | 同一断言出现在多少条帖上。 | 37 |
| `detail.clusters[].score` | float | 11/300 | 该簇的谣言分。 | 0.533 |
| `detail.clusters[].spread` | int | 11/300 | 跨多少账号。 | 35 |
| `detail.gate.floor` | int | 11/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 11/300 | 切出多少句候选（关闸时等于 n_kept）； | 137 |
| `detail.gate.n_dropped` | int | 11/300 | 被分类器挡掉的句数； | 79 |
| `detail.gate.n_kept` | int | 11/300 | 实际进聚类的句数； | 58 |
| `detail.gate.n_refill` | int | 11/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261215

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 7488 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261215 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | d8c0ff8a028b54329e9b3a78af8b9ea2ab… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797264003.2455795 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-15 00:00:03 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 144/300 | 评论数快照。 | 35 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '正常讨论', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 144/300 | 点赞数快照。 | 734 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全女 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 291/300 | 发帖人昵称。 | 激乐大大蒂 |
| `reposts` | int | 144/300 | 抓这条帖时的转发数快照。 | 2 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | tg 之前在番薯刷到一个全女游戏群，加入之后被群友一些言论雷得受不了… |
| `text_raw` | str | 234/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 奥啊，原来你说的为了全女运动会做的指甲真去做啦 🩷💙 ，还穿着AW  |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | True |
| `topic` | str | 300/300 | 议题名。 | 全女 |
| `uid` | str | 291/300 | 发帖人 uid。 | 7895256180 |
| `verdict` | str | 300/300 | 结论文字。 | 正常讨论 |
| `when` | str | 291/300 | 原帖时间原始串。 | Mon Feb 23 09:17:48 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 9/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '3817 刷📖看到合肥一家全女青旅半夜有醉酒男… |
| `detail.facts` | array | 291/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 9/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 139, 'n_kept': 8,… |
| `detail.n_claims` | int | 9/300 | 抽出的断言数。 | 8 |
| `detail.n_posts` | int | 9/300 | 窗口内帖数。 | 397 |
| `detail.referents` | array | 291/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 9/300 | 该判据的分数。 | 0.0 |
| `detail.shot_n` | int | 9/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 9/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 9/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 291/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 291/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 291/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 9/300 | 结论文字。 | 正常讨论 |
| `detail.why` | str | 291/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 9/300 | 簇代表句 | 1.0 |
| `detail.clusters[].claim` | str | 9/300 | 断言原文。 | 3817 刷📖看到合肥一家全女青旅半夜有醉酒男生刷卡直接进 |
| `detail.clusters[].cohesion` | float | 9/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 9/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 9/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].mids` | array | 9/300 | 簇内帖 mid 列表 | 5157121969619315 |
| `detail.clusters[].posts` | int | 9/300 | 同一断言出现在多少条帖上。 | 1 |
| `detail.clusters[].score` | float | 9/300 | 该簇的谣言分。 | 0.0 |
| `detail.clusters[].spread` | int | 9/300 | 跨多少账号。 | 1 |
| `detail.gate.floor` | int | 9/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 9/300 | 切出多少句候选（关闸时等于 n_kept）； | 139 |
| `detail.gate.n_dropped` | int | 9/300 | 被分类器挡掉的句数； | 131 |
| `detail.gate.n_kept` | int | 9/300 | 实际进聚类的句数； | 8 |
| `detail.gate.n_refill` | int | 9/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261216

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 8241 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261216 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 48c1f46afb79e8a6deda60a5178de0f1a3… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797350565.6274288 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-16 00:02:45 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 152/300 | 评论数快照。 | 27 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '正常讨论', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 152/300 | 点赞数快照。 | 402 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 288/300 | 发帖人昵称。 | 杰尼龟说 |
| `reposts` | int | 152/300 | 抓这条帖时的转发数快照。 | 10 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `src` | str | 288/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 288/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 台女也生孩子警告了 |
| `text_raw` | str | 255/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 台女也生孩子警告了  |
| `text_truncated` | bool | 288/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `uid` | str | 288/300 | 发帖人 uid。 | 7844581127 |
| `verdict` | str | 300/300 | 结论文字。 | 正常讨论 |
| `when` | str | 288/300 | 原帖时间原始串。 | Sun Jun 21 07:04:00 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 12/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '网友投稿：以后遇到生孩子警告', 'sprea… |
| `detail.facts` | array | 288/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 12/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 64, 'n_kept': 8, … |
| `detail.n_claims` | int | 12/300 | 抽出的断言数。 | 6 |
| `detail.n_posts` | int | 12/300 | 窗口内帖数。 | 154 |
| `detail.referents` | array | 288/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 12/300 | 该判据的分数。 | 0.0 |
| `detail.shot_n` | int | 12/300 | 截图帖条数； | 7 |
| `detail.shot_pic_n` | int | 12/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 8 |
| `detail.shot_share` | float | 12/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.875 |
| `detail.skip` | str | 288/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 太短 |
| `detail.stance` | str | 288/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 288/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 12/300 | 结论文字。 | 正常讨论 |
| `detail.why` | str | 288/300 | 同上，另一批记录用的键名。 | 太短 |
| `detail.clusters[].center` | float | 12/300 | 簇代表句 | 0.75 |
| `detail.clusters[].claim` | str | 12/300 | 断言原文。 | 网友投稿：以后遇到生孩子警告 |
| `detail.clusters[].cohesion` | float | 12/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 12/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 12/300 | 是否带材料（图/视频/链接）。 | 1 |
| `detail.clusters[].mids` | array | 12/300 | 簇内帖 mid 列表 | 4836746251208347 |
| `detail.clusters[].posts` | int | 12/300 | 同一断言出现在多少条帖上。 | 2 |
| `detail.clusters[].score` | float | 12/300 | 该簇的谣言分。 | 0.0 |
| `detail.clusters[].spread` | int | 12/300 | 跨多少账号。 | 1 |
| `detail.gate.floor` | int | 12/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 12/300 | 切出多少句候选（关闸时等于 n_kept）； | 64 |
| `detail.gate.n_dropped` | int | 12/300 | 被分类器挡掉的句数； | 60 |
| `detail.gate.n_kept` | int | 12/300 | 实际进聚类的句数； | 8 |
| `detail.gate.n_refill` | int | 12/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 4 |

## rumor.20261217

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 8749 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261217 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 8d32dcad967855404ef7e476aae5d07ff1… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797437693.6391742 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-17 00:14:53 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 163/300 | 评论数快照。 | 19 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.25, 'verdict': '单一来源',… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 163/300 | 点赞数快照。 | 1970 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__GHG |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 289/300 | 发帖人昵称。 | 她的亿万种可能 |
| `reposts` | int | 163/300 | 抓这条帖时的转发数快照。 | 157 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.25 |
| `src` | str | 289/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 289/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 原来“girls help girls”的思想在中国早就出现了！ |
| `text_raw` | str | 247/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 原来“girls help girls”的思想在中国早就出现了！  |
| `text_truncated` | bool | 289/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | GHG |
| `uid` | str | 289/300 | 发帖人 uid。 | 7632633363 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 289/300 | 原帖时间原始串。 | Wed Jul 08 13:35:17 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 11/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '实际上这个新闻应该是，一女教师将8岁女童，打到… |
| `detail.facts` | array | 289/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 11/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 105, 'n_kept': 31… |
| `detail.n_claims` | int | 11/300 | 抽出的断言数。 | 7 |
| `detail.n_posts` | int | 11/300 | 窗口内帖数。 | 399 |
| `detail.referents` | array | 289/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 11/300 | 该判据的分数。 | 0.25 |
| `detail.shot_n` | int | 11/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 11/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 11/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 289/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 289/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 289/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 11/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 289/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 11/300 | 簇代表句 | 1.0 |
| `detail.clusters[].claim` | str | 11/300 | 断言原文。 | 实际上这个新闻应该是，一女教师将8岁女童，打到下肢抽搐。 |
| `detail.clusters[].cohesion` | float | 11/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 11/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 11/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].mids` | array | 11/300 | 簇内帖 mid 列表 | 5365793120062473 |
| `detail.clusters[].posts` | int | 11/300 | 同一断言出现在多少条帖上。 | 19 |
| `detail.clusters[].score` | float | 11/300 | 该簇的谣言分。 | 0.25 |
| `detail.clusters[].spread` | int | 11/300 | 跨多少账号。 | 2 |
| `detail.gate.floor` | int | 11/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 11/300 | 切出多少句候选（关闸时等于 n_kept）； | 105 |
| `detail.gate.n_dropped` | int | 11/300 | 被分类器挡掉的句数； | 74 |
| `detail.gate.n_kept` | int | 11/300 | 实际进聚类的句数； | 31 |
| `detail.gate.n_refill` | int | 11/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261218

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 9261 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261218 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 7042ac9a036e8d6f006ff10f36681c73b1… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797524457.8906162 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-18 00:20:57 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 151/300 | 评论数快照。 | 312 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.571, 'verdict': '单一来源'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 151/300 | 点赞数快照。 | 17359 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全职妈妈 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 290/300 | 发帖人昵称。 | 黄腿肠 |
| `reposts` | int | 151/300 | 抓这条帖时的转发数快照。 | 190 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.571 |
| `src` | str | 290/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 290/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 被这样爱着 看到 理解 共情有多珍贵呢……很多人一生都无法得到以上词… |
| `text_raw` | str | 253/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 被这样爱着 看到 理解 共情有多珍贵呢……很多人一生都无法得到以上词… |
| `text_truncated` | bool | 290/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | 全职妈妈 |
| `uid` | str | 290/300 | 发帖人 uid。 | 7335979459 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 290/300 | 原帖时间原始串。 | Fri Nov 20 10:46:15 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 10/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '那个被砸得一片狼藉的厨房，砸碎的不只是锅碗瓢盆… |
| `detail.facts` | array | 290/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 10/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 133, 'n_kept': 18… |
| `detail.n_claims` | int | 10/300 | 抽出的断言数。 | 12 |
| `detail.n_posts` | int | 10/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 290/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 10/300 | 该判据的分数。 | 0.571 |
| `detail.shot_n` | int | 10/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 10/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 10/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 290/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 290/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 290/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 10/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 290/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 10/300 | 簇代表句 | 1.0 |
| `detail.clusters[].claim` | str | 10/300 | 断言原文。 | 那个被砸得一片狼藉的厨房，砸碎的不只是锅碗瓢盆，还有一个全职妈妈时隔… |
| `detail.clusters[].cohesion` | float | 10/300 | 簇内文本相似度。 | 0.649 |
| `detail.clusters[].hedge` | int | 10/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 10/300 | 是否带材料（图/视频/链接）。 | 3 |
| `detail.clusters[].mids` | array | 10/300 | 簇内帖 mid 列表 | 5371569199122500 |
| `detail.clusters[].posts` | int | 10/300 | 同一断言出现在多少条帖上。 | 7 |
| `detail.clusters[].score` | float | 10/300 | 该簇的谣言分。 | 0.571 |
| `detail.clusters[].spread` | int | 10/300 | 跨多少账号。 | 7 |
| `detail.gate.floor` | int | 10/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 10/300 | 切出多少句候选（关闸时等于 n_kept）； | 133 |
| `detail.gate.n_dropped` | int | 10/300 | 被分类器挡掉的句数； | 115 |
| `detail.gate.n_kept` | int | 10/300 | 实际进聚类的句数； | 18 |
| `detail.gate.n_refill` | int | 10/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261219

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 7638 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261219 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 2270859837f99466c29c9eaf6172c7dea6… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797609622.3045568 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-19 00:00:22 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 147/300 | 评论数快照。 | 34 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.25, 'verdict': '单一来源',… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 147/300 | 点赞数快照。 | 518 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__GHG |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 291/300 | 发帖人昵称。 | 狒狒的烦恼之路 |
| `reposts` | int | 147/300 | 抓这条帖时的转发数快照。 | 13 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.25 |
| `src` | str | 291/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 291/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | girls help girls，但是男士买单[doge][doge… |
| `text_raw` | str | 240/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | girls help girls，但是男士买单<span class… |
| `text_truncated` | bool | 291/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | GHG |
| `uid` | str | 291/300 | 发帖人 uid。 | 5180971082 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 291/300 | 原帖时间原始串。 | Fri Jul 31 11:33:17 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 9/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '实际上这个新闻应该是，一女教师将8岁女童，打到… |
| `detail.facts` | array | 291/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 9/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 92, 'n_kept': 30,… |
| `detail.n_claims` | int | 9/300 | 抽出的断言数。 | 6 |
| `detail.n_posts` | int | 9/300 | 窗口内帖数。 | 399 |
| `detail.referents` | array | 291/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 9/300 | 该判据的分数。 | 0.25 |
| `detail.shot_n` | int | 9/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 9/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 9/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 291/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 291/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 291/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 9/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 291/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 9/300 | 簇代表句 | 1.0 |
| `detail.clusters[].claim` | str | 9/300 | 断言原文。 | 实际上这个新闻应该是，一女教师将8岁女童，打到下肢抽搐。 |
| `detail.clusters[].cohesion` | float | 9/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 9/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 9/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].mids` | array | 9/300 | 簇内帖 mid 列表 | 5365793120062473 |
| `detail.clusters[].posts` | int | 9/300 | 同一断言出现在多少条帖上。 | 19 |
| `detail.clusters[].score` | float | 9/300 | 该簇的谣言分。 | 0.25 |
| `detail.clusters[].spread` | int | 9/300 | 跨多少账号。 | 2 |
| `detail.gate.floor` | int | 9/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 9/300 | 切出多少句候选（关闸时等于 n_kept）； | 92 |
| `detail.gate.n_dropped` | int | 9/300 | 被分类器挡掉的句数； | 62 |
| `detail.gate.n_kept` | int | 9/300 | 实际进聚类的句数； | 30 |
| `detail.gate.n_refill` | int | 9/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261220

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 5160 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261220 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 1723ffc9ef5f32ee4ec1a1dfa0d0043a6d… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797743263.5044029 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-20 13:07:43 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 141/300 | 评论数快照。 | 19 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.25, 'verdict': '单一来源',… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 141/300 | 点赞数快照。 | 1970 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__GHG |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 290/300 | 发帖人昵称。 | 她的亿万种可能 |
| `reposts` | int | 141/300 | 抓这条帖时的转发数快照。 | 157 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.25 |
| `src` | str | 290/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 290/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 原来“girls help girls”的思想在中国早就出现了！ |
| `text_raw` | str | 245/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | 原来“girls help girls”的思想在中国早就出现了！  |
| `text_truncated` | bool | 290/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | False |
| `topic` | str | 300/300 | 议题名。 | GHG |
| `uid` | str | 290/300 | 发帖人 uid。 | 7632633363 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 290/300 | 原帖时间原始串。 | Wed Jul 08 13:35:17 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 10/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '实际上这个新闻应该是，一女教师将8岁女童，打到… |
| `detail.facts` | array | 290/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 10/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 95, 'n_kept': 30,… |
| `detail.n_claims` | int | 10/300 | 抽出的断言数。 | 6 |
| `detail.n_posts` | int | 10/300 | 窗口内帖数。 | 399 |
| `detail.referents` | array | 290/300 | 指代消解结果（基本为空）。 |  |
| `detail.score` | float | 10/300 | 该判据的分数。 | 0.25 |
| `detail.shot_n` | int | 10/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 10/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 10/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 290/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 | 不是断言 |
| `detail.stance` | str | 290/300 | 立场判定（基本为空）。 |  |
| `detail.todo` | array | 290/300 | 待人工核验的项。 |  |
| `detail.verdict` | str | 10/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 290/300 | 同上，另一批记录用的键名。 | 不是断言 |
| `detail.clusters[].center` | float | 10/300 | 簇代表句 | 1.0 |
| `detail.clusters[].claim` | str | 10/300 | 断言原文。 | 实际上这个新闻应该是，一女教师将8岁女童，打到下肢抽搐。 |
| `detail.clusters[].cohesion` | float | 10/300 | 簇内文本相似度。 | 1.0 |
| `detail.clusters[].hedge` | int | 10/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 10/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].mids` | array | 10/300 | 簇内帖 mid 列表 | 5365793120062473 |
| `detail.clusters[].posts` | int | 10/300 | 同一断言出现在多少条帖上。 | 19 |
| `detail.clusters[].score` | float | 10/300 | 该簇的谣言分。 | 0.25 |
| `detail.clusters[].spread` | int | 10/300 | 跨多少账号。 | 2 |
| `detail.gate.floor` | int | 10/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 10/300 | 切出多少句候选（关闸时等于 n_kept）； | 95 |
| `detail.gate.n_dropped` | int | 10/300 | 被分类器挡掉的句数； | 65 |
| `detail.gate.n_kept` | int | 10/300 | 实际进聚类的句数； | 30 |
| `detail.gate.n_refill` | int | 10/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.20261221

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 10329 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261221 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | c3e11fe56e355bf0aafb09426650f3bf15… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797783388.0757096 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-21 00:16:28 |
| `code` | str | 300/300 | 结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变 |  |
| `comments` | int | 192/300 | 评论数快照。 | 74 |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 1.0, 'verdict': '单一来源', … |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `likes` | int | 192/300 | 点赞数快照。 | 1314 |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | rumor |
| `name` | str | 294/300 | 发帖人昵称。 | 冰蛇陛下 |
| `reposts` | int | 192/300 | 抓这条帖时的转发数快照。 | 47 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 1.0 |
| `src` | str | 294/300 | 帖的来源（keyword/repost）。 | keyword |
| `text` | str | 294/300 | 帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。 | 其实有些东西大部分女孩子们没想明白之所以存在的原因  比如彩礼，这东… |
| `text_raw` | str | 262/300 | 剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。 | <a  href="https://m.weibo.cn/searc… |
| `text_truncated` | bool | 202/300 | **这条正文是微博给的截断版**（长文只给前一段）。取全文：`bash mongo.sh fulltext <mid> --save`。 | True |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `uid` | str | 294/300 | 发帖人 uid。 | 1644700745 |
| `verdict` | str | 300/300 | 结论文字。 | 单一来源 |
| `when` | str | 294/300 | 原帖时间原始串。 | Thu Dec 17 15:27:29 +0800 2026 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.clusters` | array | 6/300 | 断言簇数组（每个簇一个对象）。 | {'claim': '医学专家也指出，试管婴儿技术应用已近50年，全… |
| `detail.facts` | array | 294/300 | 事实库命中情况（factbase 未接，基本为空）。 |  |
| `detail.gate` | object | 6/300 | 句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}； | {'n_considered': 170, 'n_kept': 17… |
| `detail.n_claims` | int | 6/300 | 抽出的断言数。 | 89 |
| `detail.n_posts` | int | 6/300 | 窗口内帖数。 | 400 |
| `detail.referents` | array | 294/300 | 指代消解结果（基本为空）。 | 机构:根本不是应该躺在女人的银行 |
| `detail.score` | float | 6/300 | 该判据的分数。 | 1.0 |
| `detail.shot_n` | int | 6/300 | 截图帖条数； | 0 |
| `detail.shot_pic_n` | int | 6/300 | 带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」； | 0 |
| `detail.shot_share` | float | 6/300 | 截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度； | 0.0 |
| `detail.skip` | str | 294/300 | 为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。 |  |
| `detail.stance` | str | 294/300 | 立场判定（基本为空）。 | unverified |
| `detail.todo` | array | 294/300 | 待人工核验的项。 | 机构逐个落地：根本不是应该躺在女人的银行 |
| `detail.verdict` | str | 6/300 | 结论文字。 | 单一来源 |
| `detail.why` | str | 294/300 | 同上，另一批记录用的键名。 | 低风险 |
| `detail.clusters[].center` | float | 6/300 | 簇代表句 | 0.611 |
| `detail.clusters[].claim` | str | 6/300 | 断言原文。 | 医学专家也指出，试管婴儿技术应用已近50年，全球出生人数超过1000… |
| `detail.clusters[].cohesion` | float | 6/300 | 簇内文本相似度。 | 0.422 |
| `detail.clusters[].hedge` | int | 6/300 | 模糊限定词数（「据说」「听说」）。 | 0 |
| `detail.clusters[].material` | int | 6/300 | 是否带材料（图/视频/链接）。 | 0 |
| `detail.clusters[].mids` | array | 6/300 | 簇内帖 mid 列表 | 5377745582033186 |
| `detail.clusters[].posts` | int | 6/300 | 同一断言出现在多少条帖上。 | 6 |
| `detail.clusters[].score` | float | 6/300 | 该簇的谣言分。 | 1.0 |
| `detail.clusters[].spread` | int | 6/300 | 跨多少账号。 | 5 |
| `detail.gate.floor` | int | 6/300 | 每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）； | 8 |
| `detail.gate.n_considered` | int | 6/300 | 切出多少句候选（关闸时等于 n_kept）； | 170 |
| `detail.gate.n_dropped` | int | 6/300 | 被分类器挡掉的句数； | 0 |
| `detail.gate.n_kept` | int | 6/300 | 实际进聚类的句数； | 170 |
| `detail.gate.n_refill` | int | 6/300 | 过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）； | 0 |

## rumor.cursors

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## rumor.obs

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## rumor.opinion

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## rumor.post_stats

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## rumor.posts

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## rumor.runs

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## rumor.seeds

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## rumor.verdicts

谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）和（历史遗留的）`early`（早期谣言）。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## spam.20261116

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 12 条，抽样 12 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 12/12 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261116 |
| `_key` | str | 12/12 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | c6b596ce7873b6d379ac19dc66042cbc10… |
| `at` | float | 12/12 | 写入时刻 unix 时间戳。 | 1794836305.4688406 |
| `at_iso` | str | 12/12 | 写入时刻可读形式。 | 2026-11-16 21:38:25 |
| `code` | str | 12/12 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 12/12 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '无阵型', '… |
| `hit` | bool | 12/12 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 12/12 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 12/12 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 12/12 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 12/12 | 议题名。 | 彩礼 |
| `verdict` | str | 12/12 | 结论文字。 | 无阵型 |
| `when_iso` | str | 12/12 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 12/12 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.formations` | array | 12/12 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 12/12 | 窗口内帖数。 | 86 |
| `detail.n_uids` | int | 12/12 | 窗口内账号数。 | 79 |
| `detail.repeaters` | array | 12/12 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '6627965100', 'name': '财又来… |
| `detail.score` | float | 12/12 | 该判据的分数。 | 0.0 |
| `detail.verdict` | str | 12/12 | 结论文字。 | 无阵型 |
| `detail.repeaters[].name` | str | 11/12 | 昵称。 | 财又来 |
| `detail.repeaters[].overlap` | float | 11/12 | 与其他议题/账号的重合度。 | 0.0 |
| `detail.repeaters[].posts` | int | 11/12 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 11/12 | 样例正文。 | 只要相信社会治安和科技发展就不怕一个人过，谁反对这个就是不信中国社会… |
| `detail.repeaters[].score` | float | 11/12 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 11/12 | 账号 uid。 | 6627965100 |

## spam.20261117

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 82 条，抽样 82 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 82/82 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261117 |
| `_key` | str | 82/82 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 84f6fe2015a98aa649a849591767e1ed0e… |
| `at` | float | 82/82 | 写入时刻 unix 时间戳。 | 1794850073.6203556 |
| `at_iso` | str | 82/82 | 写入时刻可读形式。 | 2026-11-17 01:27:53 |
| `code` | str | 82/82 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 82/82 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '无阵型', '… |
| `hit` | bool | 82/82 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 82/82 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 82/82 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 82/82 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 82/82 | 议题名。 | 彩礼 |
| `verdict` | str | 82/82 | 结论文字。 | 无阵型 |
| `when_iso` | str | 82/82 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 82/82 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.formations` | array | 82/82 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 82/82 | 窗口内帖数。 | 134 |
| `detail.n_uids` | int | 82/82 | 窗口内账号数。 | 125 |
| `detail.repeaters` | array | 82/82 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '7800826254', 'name': '那能一… |
| `detail.score` | float | 82/82 | 该判据的分数。 | 0.0 |
| `detail.verdict` | str | 82/82 | 结论文字。 | 无阵型 |
| `detail.repeaters[].name` | str | 72/82 | 昵称。 | 那能一样吗V |
| `detail.repeaters[].overlap` | float | 72/82 | 与其他议题/账号的重合度。 | 0.005 |
| `detail.repeaters[].posts` | int | 72/82 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 72/82 | 样例正文。 | #同居4年没领证分手女方被判还9.2万#以为真是同居4年，实际上共同… |
| `detail.repeaters[].score` | float | 72/82 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 72/82 | 账号 uid。 | 7800826254 |

## spam.20261118

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 17 条，抽样 17 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 17/17 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261118 |
| `_key` | str | 17/17 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 3aa7e0949ca67d3d08c2f0579e0a8789f8… |
| `at` | float | 17/17 | 写入时刻 unix 时间戳。 | 1795002163.0715528 |
| `at_iso` | str | 17/17 | 写入时刻可读形式。 | 2026-11-18 19:42:43 |
| `code` | str | 17/17 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 17/17 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '无阵型', '… |
| `hit` | bool | 17/17 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 17/17 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__激女 |
| `module` | str | 17/17 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 17/17 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 17/17 | 议题名。 | 激女 |
| `verdict` | str | 17/17 | 结论文字。 | 无阵型 |
| `when_iso` | str | 17/17 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 17/17 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.formations` | array | 17/17 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 17/17 | 窗口内帖数。 | 156 |
| `detail.n_uids` | int | 17/17 | 窗口内账号数。 | 144 |
| `detail.repeaters` | array | 17/17 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '7895256180', 'name': '激乐大… |
| `detail.score` | float | 17/17 | 该判据的分数。 | 0.0 |
| `detail.verdict` | str | 17/17 | 结论文字。 | 无阵型 |
| `detail.repeaters[].name` | str | 17/17 | 昵称。 | 激乐大大蒂 |
| `detail.repeaters[].overlap` | float | 17/17 | 与其他议题/账号的重合度。 | 0.0 |
| `detail.repeaters[].posts` | int | 17/17 | 这个号在本议题里的帖数。 | 4 |
| `detail.repeaters[].sample` | str | 17/17 | 样例正文。 | tg，一直很害怕激女，我妹妹是初中生然后搞绘圈的，对女⭕这些不太了解… |
| `detail.repeaters[].score` | float | 17/17 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 17/17 | 账号 uid。 | 7895256180 |

## spam.20261119

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 115 条，抽样 115 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 115/115 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261119 |
| `_key` | str | 115/115 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | af05452ddecfc3f035237c9dd987716d6f… |
| `at` | float | 115/115 | 写入时刻 unix 时间戳。 | 1795017600.412476 |
| `at_iso` | str | 115/115 | 写入时刻可读形式。 | 2026-11-19 00:00:00 |
| `code` | str | 115/115 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 115/115 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '无阵型', '… |
| `hit` | bool | 115/115 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 115/115 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__宠物动保 |
| `module` | str | 115/115 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 115/115 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 115/115 | 议题名。 | 宠物动保 |
| `verdict` | str | 115/115 | 结论文字。 | 无阵型 |
| `when_iso` | str | 115/115 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 115/115 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.formations` | array | 115/115 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 115/115 | 窗口内帖数。 | 311 |
| `detail.n_uids` | int | 115/115 | 窗口内账号数。 | 286 |
| `detail.repeaters` | array | 115/115 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '1788857141', 'name': '鸭圣婆… |
| `detail.score` | float | 115/115 | 该判据的分数。 | 0.0 |
| `detail.verdict` | str | 115/115 | 结论文字。 | 无阵型 |
| `detail.repeaters[].name` | str | 114/115 | 昵称。 | 鸭圣婆 |
| `detail.repeaters[].overlap` | float | 114/115 | 与其他议题/账号的重合度。 | 0.0 |
| `detail.repeaters[].posts` | int | 114/115 | 这个号在本议题里的帖数。 | 7 |
| `detail.repeaters[].sample` | str | 114/115 | 样例正文。 | -提醒所有送养人！！也希望有更多受害者可以站出来，一起维权！！！ |
| `detail.repeaters[].score` | float | 114/115 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 114/115 | 账号 uid。 | 1788857141 |

## spam.20261120

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 55 条，抽样 55 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 55/55 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261120 |
| `_key` | str | 55/55 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | acb37611218d18440f6bd3cd54af38cb23… |
| `at` | float | 55/55 | 写入时刻 unix 时间戳。 | 1795147497.2127821 |
| `at_iso` | str | 55/55 | 写入时刻可读形式。 | 2026-11-20 12:04:57 |
| `code` | str | 55/55 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 55/55 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'verdict': '无阵型', '… |
| `hit` | bool | 55/55 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 55/55 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全女 |
| `module` | str | 55/55 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 55/55 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 55/55 | 议题名。 | 全女 |
| `verdict` | str | 55/55 | 结论文字。 | 无阵型 |
| `when_iso` | str | 55/55 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 55/55 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.coordination` | object | 54/55 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 9, 'n_nodes': 97, 'clu… |
| `detail.formations` | array | 55/55 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 55/55 | 窗口内帖数。 | 108 |
| `detail.n_uids` | int | 55/55 | 窗口内账号数。 | 102 |
| `detail.repeaters` | array | 55/55 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '3279710155', 'name': '斯图卡… |
| `detail.score` | float | 55/55 | 该判据的分数。 | 0.0 |
| `detail.verdict` | str | 55/55 | 结论文字。 | 无阵型 |
| `detail.coordination.clusters` | array | 54/55 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9192306977', 'n': 16, 'f… |
| `detail.coordination.cross` | array | 53/55 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '7871342680', 'name': '献哥1… |
| `detail.coordination.cross_low_n` | int | 53/55 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 2 |
| `detail.coordination.cross_n` | int | 53/55 | 跨帖号总数（不筛粉丝）。 | 8 |
| `detail.coordination.n_nodes` | int | 54/55 | 参与共转图的账号数。 | 97 |
| `detail.coordination.n_seeds` | int | 54/55 | 图里用到的原帖（seed）数。 | 9 |
| `detail.coordination.odd_accounts` | array | 54/55 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.repeaters[].name` | str | 55/55 | 昵称。 | 斯图卡98 |
| `detail.repeaters[].overlap` | float | 55/55 | 与其他议题/账号的重合度。 | 0.0 |
| `detail.repeaters[].posts` | int | 55/55 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 55/55 | 样例正文。 | 全女酒吧倒闭是因为男的搞事？而不想想商业模式本身就存在缺陷？从古至今… |
| `detail.repeaters[].score` | float | 55/55 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 55/55 | 账号 uid。 | 3279710155 |
| `detail.coordination.clusters[].fans_median` | int | 50/55 | 簇内粉丝中位数。低=小号堆。 | 46 |
| `detail.coordination.clusters[].n` | int | 50/55 | 簇内账号数。 | 16 |
| `detail.coordination.clusters[].names` | array | 50/55 | 簇内账号昵称列表。 | 圣菲66 |
| `detail.coordination.clusters[].root` | str | 50/55 | 簇的代表账号（社区标签）。 | 9192306977 |
| `detail.coordination.clusters[].seeds` | int | 50/55 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 50/55 | 簇内账号 uid 列表。 | 3904377408 |
| `detail.coordination.cross[].fans` | int | 35/55 | 跨帖号粉丝数。 | 34 |
| `detail.coordination.cross[].name` | str | 35/55 | 跨帖号昵称。 | 献哥16 |
| `detail.coordination.cross[].seeds` | int | 35/55 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 35/55 | 跨帖号 uid。 | 7871342680 |
| `detail.coordination.odd_accounts[].fans` | int | 4/55 | 异常号粉丝数（<100）。 | 11 |
| `detail.coordination.odd_accounts[].name` | str | 4/55 | 异常号昵称。 | 用户1545291230 |
| `detail.coordination.odd_accounts[].seeds` | int | 4/55 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 4/55 | 异常号 uid。 | 1545291230 |

## spam.20261121

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 518 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261121 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | f485283f66c1d77d61fda62e291ed22ecb… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795190541.76889 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-21 00:02:21 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.167, 'verdict': '痕迹很弱'… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.167 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 痕迹很弱 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 34, 'n_nodes': 288, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 400 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 359 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '2118455685', 'name': '小江南… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.167 |
| `detail.verdict` | str | 300/300 | 结论文字。 | 痕迹很弱 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9183400397', 'n': 44, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '7944361768', 'name': 'Fox… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 2 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 12 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 288 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 34 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.repeaters[].name` | str | 300/300 | 昵称。 | 小江南009 |
| `detail.repeaters[].overlap` | float | 300/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 300/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 300/300 | 样例正文。 | //@sven_shi:我很反对把案例“加工”后对大众宣传。这案子核… |
| `detail.repeaters[].score` | float | 300/300 | 可疑分。 | 0.167 |
| `detail.repeaters[].uid` | str | 300/300 | 账号 uid。 | 2118455685 |
| `detail.coordination.clusters[].fans_median` | int | 276/300 | 簇内粉丝中位数。低=小号堆。 | 205 |
| `detail.coordination.clusters[].n` | int | 276/300 | 簇内账号数。 | 44 |
| `detail.coordination.clusters[].names` | array | 276/300 | 簇内账号昵称列表。 | 黑土没颈之人 |
| `detail.coordination.clusters[].root` | str | 276/300 | 簇的代表账号（社区标签）。 | 9183400397 |
| `detail.coordination.clusters[].seeds` | int | 276/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 276/300 | 簇内账号 uid 列表。 | 5727331868 |
| `detail.coordination.cross[].fans` | int | 204/300 | 跨帖号粉丝数。 | 129 |
| `detail.coordination.cross[].name` | str | 204/300 | 跨帖号昵称。 | Foxcon不是富土康 |
| `detail.coordination.cross[].seeds` | int | 204/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 3 |
| `detail.coordination.cross[].uid` | str | 204/300 | 跨帖号 uid。 | 7944361768 |
| `detail.coordination.odd_accounts[].fans` | int | 24/300 | 异常号粉丝数（<100）。 | 11 |
| `detail.coordination.odd_accounts[].name` | str | 24/300 | 异常号昵称。 | 用户1545291230 |
| `detail.coordination.odd_accounts[].seeds` | int | 24/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 24/300 | 异常号 uid。 | 1545291230 |

## spam.20261122

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 906 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261122 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 7d0c19c08c6a48d3c23cf996fb4af06c4d… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795277304.4540248 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-22 00:08:24 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.batch |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.45, 'verdict': '疑似跨帖号协… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.45 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似跨帖号协同 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 35, 'n_nodes': 287, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 400 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 363 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '2118455685', 'name': '小江南… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.45 |
| `detail.verdict` | str | 300/300 | 结论文字。 | 疑似跨帖号协同 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9183400397', 'n': 44, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '5727331868', 'name': '黑土没… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 3 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 11 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 287 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 35 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.repeaters[].name` | str | 300/300 | 昵称。 | 小江南009 |
| `detail.repeaters[].overlap` | float | 300/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 300/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 300/300 | 样例正文。 | //@sven_shi:我很反对把案例“加工”后对大众宣传。这案子核… |
| `detail.repeaters[].score` | float | 300/300 | 可疑分。 | 0.167 |
| `detail.repeaters[].uid` | str | 300/300 | 账号 uid。 | 2118455685 |
| `detail.coordination.clusters[].fans_median` | int | 280/300 | 簇内粉丝中位数。低=小号堆。 | 205 |
| `detail.coordination.clusters[].n` | int | 280/300 | 簇内账号数。 | 44 |
| `detail.coordination.clusters[].names` | array | 280/300 | 簇内账号昵称列表。 | 大橘裔锭 |
| `detail.coordination.clusters[].root` | str | 280/300 | 簇的代表账号（社区标签）。 | 9183400397 |
| `detail.coordination.clusters[].seeds` | int | 280/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 280/300 | 簇内账号 uid 列表。 | 7905866931 |
| `detail.coordination.cross[].fans` | int | 201/300 | 跨帖号粉丝数。 | 305 |
| `detail.coordination.cross[].name` | str | 201/300 | 跨帖号昵称。 | 黑土没颈之人 |
| `detail.coordination.cross[].seeds` | int | 201/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 3 |
| `detail.coordination.cross[].uid` | str | 201/300 | 跨帖号 uid。 | 5727331868 |
| `detail.coordination.odd_accounts[].fans` | int | 29/300 | 异常号粉丝数（<100）。 | 92 |
| `detail.coordination.odd_accounts[].name` | str | 29/300 | 异常号昵称。 | 还驯鹿 |
| `detail.coordination.odd_accounts[].seeds` | int | 29/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 29/300 | 异常号 uid。 | 5384742852 |

## spam.20261123

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 611 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261123 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 1cb82cc6531a4d62eb1deedc3bea1b0558… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795364050.845095 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-23 00:14:10 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.45, 'verdict': '疑似跨帖号协… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.3 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 无阵型（跨帖号=跟热点） |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 267/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.batch` | object | 278/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': True, 'hit_by': 'uid_segme… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 42, 'n_nodes': 276, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 400 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 354 |
| `detail.patched` | str | 37/300 | 这一行是事后批量修正过的（旧口径已废弃），值为修正说明； | 2026-11-23 跨帖号口径修正 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '5794291429', 'name': '魔羯座… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.45 |
| `detail.signals` | array | 267/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.verdict` | str | 300/300 | 结论文字。 | 疑似跨帖号协同 |
| `detail.batch.batch_names` | array | 278/300 | 连号段里的账号昵称。 | 暗恋在心中下大雨 |
| `detail.batch.bucket_at` | int | 278/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 1795244400 |
| `detail.batch.coverage` | float | 278/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.25 |
| `detail.batch.dup_accounts` | int | 278/300 | 跨号同稿涉及的账号数。 | 2 |
| `detail.batch.dup_groups` | array | 278/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.dup_share` | float | 278/300 | 跨号同稿帖占桶内帖数的比例。 | 0.1 |
| `detail.batch.hit` | bool | 278/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | True |
| `detail.batch.hit_by` | str | 278/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 | uid_segment |
| `detail.batch.kinds` | object | 278/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {'none': 8, 'media': 1, 'mid': 5, … |
| `detail.batch.n_hit_buckets` | int | 278/300 | 窗口内命中桶的个数。 | 1 |
| `detail.batch.n_near` | int | 278/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 1 |
| `detail.batch.near_cases` | array | 278/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1795334400, 'coverag… |
| `detail.batch.segments` | array | 278/300 | 连号段列表：[{start, end, n}]。 | [6573835617, 6573837753, 3] |
| `detail.batch.verdict` | str | 278/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 疑似批次投放 |
| `detail.batch.vet` | object | 261/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 261/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '7945795716', 'n': 19, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '7810907363', 'name': '是不是… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 5 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 18 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 276 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 42 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 | {'uid': '7810907363', 'name': '是不是… |
| `detail.repeaters[].name` | str | 300/300 | 昵称。 | 魔羯座的攻城狮 |
| `detail.repeaters[].overlap` | float | 300/300 | 与其他议题/账号的重合度。 | 0.839 |
| `detail.repeaters[].posts` | int | 300/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 300/300 | 样例正文。 | //@魔羯座的攻城狮:仙女百分之一千没有错，但是她被沙了//@大卫素… |
| `detail.repeaters[].score` | float | 300/300 | 可疑分。 | 0.14 |
| `detail.repeaters[].uid` | str | 300/300 | 账号 uid。 | 5794291429 |
| `detail.batch.dup_groups[].low_n` | int | 6/300 | 同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.dup_groups[].n_posts` | int | 6/300 | 同稿团里的帖数。 | 2 |
| `detail.batch.dup_groups[].n_uids` | int | 6/300 | 同稿团里的账号数。 | 2 |
| `detail.batch.dup_groups[].names` | array | 6/300 | 同稿团里的昵称（前 5 个）。 | 吃什么都长不胖的大鱼 |
| `detail.batch.dup_groups[].text` | str | 6/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 好的乡风需要慢慢培养，村委带头支持简办，带动全村转变想法。 |
| `detail.batch.dup_groups[].uids` | array | 4/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 6293328136 |
| `detail.batch.kinds.low` | int | 20/300 | 粉丝 0~99 的号数。 | 6 |
| `detail.batch.kinds.media` | int | 20/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 20/300 | 其余（粉丝 ≥100 且非机构）。 | 5 |
| `detail.batch.kinds.none` | int | 20/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 8 |
| `detail.batch.near_cases[].bucket_at` | int | 70/300 | near-miss 那个桶的起点（unix 秒）。 | 1795334400 |
| `detail.batch.near_cases[].coverage` | float | 70/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 70/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 70/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 70/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.batch.vet.bots` | array | 3/300 | 确认的搬运号：[{uid, name, fans, posts, gap_s}]，gap_s 是主页相邻发帖间隔中位数。 | {'uid': '6293328136', 'name': '要充电… |
| `detail.batch.vet.hit` | bool | 3/300 | 有没有搬运号（= n_bots > 0）。 | True |
| `detail.batch.vet.kinds` | object | 3/300 | 各档账号数：media_bot（每 11 秒一帖的搬运号）/ media（官方机构）/ suspect（粉丝少、发得少）/ normal / unknown。 | {'media_bot': 2} |
| `detail.batch.vet.n` | int | 3/300 | 本轮被核验的账号数（其余命中缓存，不重复请求）。 | 2 |
| `detail.batch.vet.n_bots` | int | 3/300 | 搬运号个数。 | 2 |
| `detail.batch.vet.n_media` | int | 3/300 | 官方媒体号个数（德州新闻网 91664 帖、11 秒一帖，形态同搬运号但要单列）。 | 0 |
| `detail.batch.vet.normal` | array | 3/300 | 核验为真人的账号 uid。 |  |
| `detail.coordination.clusters[].fans_median` | int | 280/300 | 簇内粉丝中位数。低=小号堆。 | 91 |
| `detail.coordination.clusters[].n` | int | 280/300 | 簇内账号数。 | 19 |
| `detail.coordination.clusters[].names` | array | 280/300 | 簇内账号昵称列表。 | 今日笑点滴 |
| `detail.coordination.clusters[].root` | str | 280/300 | 簇的代表账号（社区标签）。 | 7945795716 |
| `detail.coordination.clusters[].seeds` | int | 280/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 280/300 | 簇内账号 uid 列表。 | 6298334091 |
| `detail.coordination.cross[].fans` | int\|NoneType | 200/300 | 跨帖号粉丝数。 | 4 |
| `detail.coordination.cross[].name` | str | 202/300 | 跨帖号昵称。 | 是不是因为太喜欢 |
| `detail.coordination.cross[].seeds` | int | 202/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 3 |
| `detail.coordination.cross[].uid` | str | 202/300 | 跨帖号 uid。 | 7810907363 |
| `detail.coordination.odd_accounts[].fans` | int | 61/300 | 异常号粉丝数（<100）。 | 4 |
| `detail.coordination.odd_accounts[].name` | str | 61/300 | 异常号昵称。 | 是不是因为太喜欢 |
| `detail.coordination.odd_accounts[].seeds` | int | 61/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 61/300 | 异常号 uid。 | 7810907363 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 40/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 40/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 40/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 40/300 | 该同稿团的昵称（前 5 个）。 | 保护你的可爱 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 40/300 | 该同稿团的共同正文（前 50 字）。 | 五块真不够精神损失费 |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 33/300 | 该同稿团的账号 uid。 | 7773859391 |
| `detail.batch.vet.bots[].fans` | NoneType\|int | 2/300 | 真实粉丝数（**不是** posts.followers —— 那列经常缺失/为 0）。 |  |
| `detail.batch.vet.bots[].gap_s` | int | 3/300 | 主页最近 10 帖的相邻间隔中位数（秒）。实测搬运号 11~123 秒，真人 1400~74000 秒。 | 11 |
| `detail.batch.vet.bots[].name` | str | 3/300 | 搬运号昵称。 | 要充电的丁丁鱼 |
| `detail.batch.vet.bots[].posts` | int | 3/300 | 微博总数。 | 28812 |
| `detail.batch.vet.bots[].uid` | str | 3/300 | 搬运号 uid。 | 6293328136 |
| `detail.batch.vet.kinds.media_bot` | int | 3/300 | 自动化搬运/聚合号个数。 | 2 |

## spam.20261124

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 326 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261124 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 096901f87a48438e4e4198246a9796fb86… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795450755.4312065 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-24 00:19:15 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.move |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.5, 'alarm': True, 'sig… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.6 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 自动化搬运矩阵 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | True |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': True, 'hit_by': 'uid_segme… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 26, 'n_uids': 19, 'uids': ['… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 84, 'n_nodes': 639, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 1116 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 954 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '2118455685', 'name': '小江南… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.5 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | odd |
| `detail.verdict` | str | 300/300 | 结论文字。 | 疑似批次投放 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 | 被冷风吹的发抖抖 |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 | 6573835617 |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 1795244400 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.25 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | True |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 | uid_segment |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {'media': 7, 'mid': 5, 'low': 6, '… |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 1 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 2 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1795334400, 'coverag… |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 | [6573835617, 6573837753, 3] |
| `detail.batch.span_h` | NoneType\|float | 282/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； | 0.07 |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 疑似批次投放 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {'n': 3, 'kinds': {'media_bot': 3}… |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | True |
| `detail.bots.hit` | bool | 300/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 300/300 | 命中帖数 | 26 |
| `detail.bots.n_uids` | int | 300/300 | 涉及的搬运号个数 | 19 |
| `detail.bots.names` | array | 300/300 | 涉及的搬运号昵称（前 5 个） | 曾经是只小可爱 |
| `detail.bots.roster` | int | 300/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 300/300 | 命中帖占窗口帖数的比例 | 0.023 |
| `detail.bots.uids` | array | 300/300 | 涉及的搬运号 uid（前 8 个） | 1559441203 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9183400397', 'n': 46, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '7871342680', 'name': '献哥1… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 5 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 41 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 639 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 84 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 | {'uid': '7871342680', 'name': '献哥1… |
| `detail.repeaters[].name` | str | 300/300 | 昵称。 | 小江南009 |
| `detail.repeaters[].overlap` | float | 300/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 300/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 300/300 | 样例正文。 | //@sven_shi:我很反对把案例“加工”后对大众宣传。这案子核… |
| `detail.repeaters[].score` | float | 300/300 | 可疑分。 | 0.167 |
| `detail.repeaters[].uid` | str | 300/300 | 账号 uid。 | 2118455685 |
| `detail.batch.kinds.low` | int | 18/300 | 粉丝 0~99 的号数。 | 6 |
| `detail.batch.kinds.media` | int | 18/300 | 官方/机构号个数（verified 或名字像媒体）。 | 7 |
| `detail.batch.kinds.mid` | int | 18/300 | 其余（粉丝 ≥100 且非机构）。 | 5 |
| `detail.batch.kinds.none` | int | 18/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 116/300 | near-miss 那个桶的起点（unix 秒）。 | 1795334400 |
| `detail.batch.near_cases[].coverage` | float | 116/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 116/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 116/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 116/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.batch.vet.bots` | array | 18/300 | 确认的搬运号：[{uid, name, fans, posts, gap_s}]，gap_s 是主页相邻发帖间隔中位数。 | {'uid': '6573835617', 'name': '被冷风… |
| `detail.batch.vet.hit` | bool | 18/300 | 有没有搬运号（= n_bots > 0）。 | True |
| `detail.batch.vet.kinds` | object | 18/300 | 各档账号数：media_bot（每 11 秒一帖的搬运号）/ media（官方机构）/ suspect（粉丝少、发得少）/ normal / unknown。 | {'media_bot': 3} |
| `detail.batch.vet.n` | int | 18/300 | 本轮被核验的账号数（其余命中缓存，不重复请求）。 | 3 |
| `detail.batch.vet.n_bots` | int | 18/300 | 搬运号个数。 | 3 |
| `detail.batch.vet.n_media` | int | 18/300 | 官方媒体号个数（德州新闻网 91664 帖、11 秒一帖，形态同搬运号但要单列）。 | 0 |
| `detail.batch.vet.normal` | array | 18/300 | 核验为真人的账号 uid。 |  |
| `detail.coordination.clusters[].fans_median` | int | 300/300 | 簇内粉丝中位数。低=小号堆。 | 227 |
| `detail.coordination.clusters[].n` | int | 300/300 | 簇内账号数。 | 46 |
| `detail.coordination.clusters[].names` | array | 300/300 | 簇内账号昵称列表。 | 半兽人浮莲紫 |
| `detail.coordination.clusters[].root` | str | 300/300 | 簇的代表账号（社区标签）。 | 9183400397 |
| `detail.coordination.clusters[].seeds` | int | 300/300 | 这簇共同转过的原帖条数。 | 3 |
| `detail.coordination.clusters[].uids` | array | 300/300 | 簇内账号 uid 列表。 | 6193751364 |
| `detail.coordination.cross[].fans` | int | 201/300 | 跨帖号粉丝数。 | 34 |
| `detail.coordination.cross[].name` | str | 201/300 | 跨帖号昵称。 | 献哥16 |
| `detail.coordination.cross[].seeds` | int | 201/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 5 |
| `detail.coordination.cross[].uid` | str | 201/300 | 跨帖号 uid。 | 7871342680 |
| `detail.coordination.odd_accounts[].fans` | int | 54/300 | 异常号粉丝数（<100）。 | 34 |
| `detail.coordination.odd_accounts[].name` | str | 54/300 | 异常号昵称。 | 献哥16 |
| `detail.coordination.odd_accounts[].seeds` | int | 54/300 | 它跨了几条原帖转发。 | 5 |
| `detail.coordination.odd_accounts[].uid` | str | 54/300 | 异常号 uid。 | 7871342680 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 75/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 75/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 75/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 75/300 | 该同稿团的昵称（前 5 个）。 | 保护你的可爱 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 75/300 | 该同稿团的共同正文（前 50 字）。 | 五块真不够精神损失费 |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 75/300 | 该同稿团的账号 uid。 | 7773859391 |
| `detail.batch.vet.bots[].fans` | int | 18/300 | 真实粉丝数（**不是** posts.followers —— 那列经常缺失/为 0）。 | 109000 |
| `detail.batch.vet.bots[].gap_s` | int | 18/300 | 主页最近 10 帖的相邻间隔中位数（秒）。实测搬运号 11~123 秒，真人 1400~74000 秒。 | 12 |
| `detail.batch.vet.bots[].name` | str | 18/300 | 搬运号昵称。 | 被冷风吹的发抖抖 |
| `detail.batch.vet.bots[].posts` | int | 18/300 | 微博总数。 | 63492 |
| `detail.batch.vet.bots[].uid` | str | 18/300 | 搬运号 uid。 | 6573835617 |
| `detail.batch.vet.kinds.media_bot` | int | 18/300 | 自动化搬运/聚合号个数。 | 3 |

## spam.20261125

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 354 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261125 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 5570cfaebe43690b4c3552c4e2a9afea55… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795537330.2637541 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-25 00:22:10 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.move |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.5, 'alarm': True, 'sig… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.6 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 自动化搬运矩阵 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | True |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': True, 'hit_by': 'uid_segme… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 23, 'n_uids': 17, 'uids': ['… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 81, 'n_nodes': 619, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 1217 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 1038 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '3278818517', 'name': '漂泊的… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.5 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | odd |
| `detail.verdict` | str | 300/300 | 结论文字。 | 疑似批次投放 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 | 被冷风吹的发抖抖 |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 | 6573835617 |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 1795244400 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.25 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | True |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 | uid_segment |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {'media': 7, 'mid': 5, 'low': 6, '… |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 1 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 3 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1795334400, 'coverag… |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 | [6573835617, 6573837753, 3] |
| `detail.batch.span_h` | NoneType\|float | 264/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； | 0.07 |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 疑似批次投放 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {'n': 3, 'kinds': {'media_bot': 3}… |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | True |
| `detail.bots.hit` | bool | 300/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 300/300 | 命中帖数 | 23 |
| `detail.bots.n_uids` | int | 300/300 | 涉及的搬运号个数 | 17 |
| `detail.bots.names` | array | 300/300 | 涉及的搬运号昵称（前 5 个） | 曾经是只小可爱 |
| `detail.bots.roster` | int | 300/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 300/300 | 命中帖占窗口帖数的比例 | 0.019 |
| `detail.bots.uids` | array | 300/300 | 涉及的搬运号 uid（前 8 个） | 1559441203 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9183400397', 'n': 46, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '7871342680', 'name': '献哥1… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 6 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 41 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 619 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 81 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 | {'uid': '7871342680', 'name': '献哥1… |
| `detail.repeaters[].name` | str | 300/300 | 昵称。 | 漂泊的洋葱头 |
| `detail.repeaters[].overlap` | float | 300/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 300/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 300/300 | 样例正文。 | 转发微博 |
| `detail.repeaters[].score` | float | 300/300 | 可疑分。 | 0.167 |
| `detail.repeaters[].uid` | str | 300/300 | 账号 uid。 | 3278818517 |
| `detail.batch.kinds.low` | int | 36/300 | 粉丝 0~99 的号数。 | 6 |
| `detail.batch.kinds.media` | int | 17/300 | 官方/机构号个数（verified 或名字像媒体）。 | 7 |
| `detail.batch.kinds.mid` | int | 36/300 | 其余（粉丝 ≥100 且非机构）。 | 5 |
| `detail.batch.kinds.none` | int | 36/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 78/300 | near-miss 那个桶的起点（unix 秒）。 | 1795334400 |
| `detail.batch.near_cases[].coverage` | float | 78/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 78/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 78/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 78/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.batch.vet.bots` | array | 28/300 | 确认的搬运号：[{uid, name, fans, posts, gap_s}]，gap_s 是主页相邻发帖间隔中位数。 | {'uid': '6573835617', 'name': '被冷风… |
| `detail.batch.vet.hit` | bool | 28/300 | 有没有搬运号（= n_bots > 0）。 | True |
| `detail.batch.vet.kinds` | object | 28/300 | 各档账号数：media_bot（每 11 秒一帖的搬运号）/ media（官方机构）/ suspect（粉丝少、发得少）/ normal / unknown。 | {'media_bot': 3} |
| `detail.batch.vet.n` | int | 28/300 | 本轮被核验的账号数（其余命中缓存，不重复请求）。 | 3 |
| `detail.batch.vet.n_bots` | int | 28/300 | 搬运号个数。 | 3 |
| `detail.batch.vet.n_media` | int | 28/300 | 官方媒体号个数（德州新闻网 91664 帖、11 秒一帖，形态同搬运号但要单列）。 | 0 |
| `detail.batch.vet.normal` | array | 28/300 | 核验为真人的账号 uid。 |  |
| `detail.coordination.clusters[].fans_median` | int | 300/300 | 簇内粉丝中位数。低=小号堆。 | 227 |
| `detail.coordination.clusters[].n` | int | 300/300 | 簇内账号数。 | 46 |
| `detail.coordination.clusters[].names` | array | 300/300 | 簇内账号昵称列表。 | 半兽人浮莲紫 |
| `detail.coordination.clusters[].root` | str | 300/300 | 簇的代表账号（社区标签）。 | 9183400397 |
| `detail.coordination.clusters[].seeds` | int | 300/300 | 这簇共同转过的原帖条数。 | 3 |
| `detail.coordination.clusters[].uids` | array | 300/300 | 簇内账号 uid 列表。 | 6193751364 |
| `detail.coordination.cross[].fans` | int | 235/300 | 跨帖号粉丝数。 | 43 |
| `detail.coordination.cross[].name` | str | 235/300 | 跨帖号昵称。 | 献哥16 |
| `detail.coordination.cross[].seeds` | int | 235/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 5 |
| `detail.coordination.cross[].uid` | str | 235/300 | 跨帖号 uid。 | 7871342680 |
| `detail.coordination.odd_accounts[].fans` | int | 71/300 | 异常号粉丝数（<100）。 | 43 |
| `detail.coordination.odd_accounts[].name` | str | 71/300 | 异常号昵称。 | 献哥16 |
| `detail.coordination.odd_accounts[].seeds` | int | 71/300 | 它跨了几条原帖转发。 | 5 |
| `detail.coordination.odd_accounts[].uid` | str | 71/300 | 异常号 uid。 | 7871342680 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 73/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 73/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 73/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 73/300 | 该同稿团的昵称（前 5 个）。 | 保护你的可爱 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 73/300 | 该同稿团的共同正文（前 50 字）。 | 五块真不够精神损失费 |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 73/300 | 该同稿团的账号 uid。 | 7773859391 |
| `detail.batch.vet.bots[].fans` | int | 1/300 | 真实粉丝数（**不是** posts.followers —— 那列经常缺失/为 0）。 | 109000 |
| `detail.batch.vet.bots[].gap_s` | int | 1/300 | 主页最近 10 帖的相邻间隔中位数（秒）。实测搬运号 11~123 秒，真人 1400~74000 秒。 | 11 |
| `detail.batch.vet.bots[].name` | str | 1/300 | 搬运号昵称。 | 被冷风吹的发抖抖 |
| `detail.batch.vet.bots[].posts` | int | 1/300 | 微博总数。 | 63492 |
| `detail.batch.vet.bots[].uid` | str | 1/300 | 搬运号 uid。 | 6573835617 |
| `detail.batch.vet.kinds.media_bot` | int | 1/300 | 自动化搬运/聚合号个数。 | 3 |
| `detail.batch.vet.kinds.normal` | int | 15/300 | 真人个数。 | 1 |
| `detail.batch.vet.kinds.suspect` | int | 15/300 | 疑似人工养号个数。 | 2 |
| `detail.batch.vet.kinds.unknown` | int | 12/300 | 核验失败的个数（主页为空/受限）。 | 3 |

## spam.20261126

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 333 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261126 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 99453330903fdf892763ddaf9ef916542c… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795623436.887254 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-26 00:17:16 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.batch |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.5, 'alarm': True, 'sig… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.5 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似批次投放 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | True |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': True, 'hit_by': 'uid_segme… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 25, 'n_uids': 18, 'uids': ['… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 88, 'n_nodes': 721, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 1457 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 1238 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '3278818517', 'name': '漂泊的… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.5 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | odd |
| `detail.verdict` | str | 300/300 | 结论文字。 | 疑似批次投放 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 | 被冷风吹的发抖抖 |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 | 6573835617 |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 1795244400 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.15 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | True |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 | uid_segment |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {'media': 7, 'mid': 5, 'low': 6, '… |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 1 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 2 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1795334400, 'coverag… |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 | [6573835617, 6573837753, 3] |
| `detail.batch.span_h` | NoneType\|float | 256/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； | 0.07 |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 疑似批次投放 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 300/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 300/300 | 命中帖数 | 25 |
| `detail.bots.n_uids` | int | 300/300 | 涉及的搬运号个数 | 18 |
| `detail.bots.names` | array | 300/300 | 涉及的搬运号昵称（前 5 个） | 迷惑伪人大赏 |
| `detail.bots.roster` | int | 300/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 300/300 | 命中帖占窗口帖数的比例 | 0.017 |
| `detail.bots.uids` | array | 300/300 | 涉及的搬运号 uid（前 8 个） | 1247346072 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9183400397', 'n': 46, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '6193751364', 'name': '半兽人… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 9 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 47 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 721 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 88 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 | {'uid': '6193751364', 'name': '半兽人… |
| `detail.formations[].accounts` | int | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张总的欢欢_1007 |
| `detail.formations[].posts` | int | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.3 |
| `detail.formations[].span_h` | float | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 1.2 |
| `detail.formations[].tag` | str | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张艺兴offwhite品牌代言人 |
| `detail.formations[].unlabelled` | int | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.repeaters[].name` | str | 300/300 | 昵称。 | 漂泊的洋葱头 |
| `detail.repeaters[].overlap` | float | 300/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 300/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 300/300 | 样例正文。 | 转发微博 |
| `detail.repeaters[].score` | float | 300/300 | 可疑分。 | 0.167 |
| `detail.repeaters[].uid` | str | 300/300 | 账号 uid。 | 3278818517 |
| `detail.batch.kinds.low` | int | 44/300 | 粉丝 0~99 的号数。 | 6 |
| `detail.batch.kinds.media` | int | 20/300 | 官方/机构号个数（verified 或名字像媒体）。 | 7 |
| `detail.batch.kinds.mid` | int | 44/300 | 其余（粉丝 ≥100 且非机构）。 | 5 |
| `detail.batch.kinds.none` | int | 44/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 75/300 | near-miss 那个桶的起点（unix 秒）。 | 1795334400 |
| `detail.batch.near_cases[].coverage` | float | 75/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 75/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 75/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 75/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 300/300 | 簇内粉丝中位数。低=小号堆。 | 227 |
| `detail.coordination.clusters[].n` | int | 300/300 | 簇内账号数。 | 46 |
| `detail.coordination.clusters[].names` | array | 300/300 | 簇内账号昵称列表。 | 半兽人浮莲紫 |
| `detail.coordination.clusters[].root` | str | 300/300 | 簇的代表账号（社区标签）。 | 9183400397 |
| `detail.coordination.clusters[].seeds` | int | 300/300 | 这簇共同转过的原帖条数。 | 3 |
| `detail.coordination.clusters[].uids` | array | 300/300 | 簇内账号 uid 列表。 | 6193751364 |
| `detail.coordination.cross[].fans` | int | 203/300 | 跨帖号粉丝数。 | 82 |
| `detail.coordination.cross[].name` | str | 203/300 | 跨帖号昵称。 | 半兽人浮莲紫 |
| `detail.coordination.cross[].seeds` | int | 203/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 7 |
| `detail.coordination.cross[].uid` | str | 203/300 | 跨帖号 uid。 | 6193751364 |
| `detail.coordination.odd_accounts[].fans` | int | 62/300 | 异常号粉丝数（<100）。 | 82 |
| `detail.coordination.odd_accounts[].name` | str | 62/300 | 异常号昵称。 | 半兽人浮莲紫 |
| `detail.coordination.odd_accounts[].seeds` | int | 62/300 | 它跨了几条原帖转发。 | 7 |
| `detail.coordination.odd_accounts[].uid` | str | 62/300 | 异常号 uid。 | 6193751364 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 75/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 75/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 75/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 75/300 | 该同稿团的昵称（前 5 个）。 | 保护你的可爱 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 75/300 | 该同稿团的共同正文（前 50 字）。 | 五块真不够精神损失费 |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 75/300 | 该同稿团的账号 uid。 | 7773859391 |

## spam.20261127

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 346 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261127 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 4dc9fb00955528cd4b3a51b2682bae5649… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795796209.5507863 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-27 00:16:07 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.batch |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.5, 'alarm': True, 'sig… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `rejudged` | str | 92/300 | 被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。 | 2026-11-28 00:16:49 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.5 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似批次投放 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | True |
| `detail.anchor` | object | 92/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {'kind': 'seed', 'seed': '53676697… |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': True, 'hit_by': 'uid_segme… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 28, 'n_uids': 20, 'uids': ['… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 96, 'n_nodes': 747, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 1679 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 1434 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '9193405881', 'name': '小阿瓜… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.5 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | batch |
| `detail.verdict` | str | 300/300 | 结论文字。 | 疑似批次投放 |
| `detail.anchor.bucket_at` | int | 60/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1795244400 |
| `detail.anchor.kind` | str | 76/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 16/300 | kind=text 时该号在本窗口发了多少条。 | 8 |
| `detail.anchor.n_uids` | int | 60/300 | kind=seed 时有多少个号转了这条。 | 3 |
| `detail.anchor.name` | str | 16/300 | kind=text 时该号昵称。 | 盐言剧场 |
| `detail.anchor.overlap` | float | 16/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.923 |
| `detail.anchor.seed` | str | 60/300 | kind=seed 时的原帖 mid。 | 5367669760458946 |
| `detail.anchor.text` | str | 16/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 轻轻控局-第41集-沈羽轻本是顶级大女主爽文的通关者，因系统突发故障… |
| `detail.anchor.uid` | str | 16/300 | kind=text 时发这段的号。 | 8218836075 |
| `detail.anchor.uids` | array | 60/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 6573835617 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 | 被冷风吹的发抖抖 |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 | 6573835617 |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 1795244400 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.15 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | True |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 | uid_segment |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {'media': 7, 'mid': 5, 'low': 6, '… |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 1 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 2 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1795334400, 'coverag… |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 | [6573835617, 6573837753, 3] |
| `detail.batch.span_h` | NoneType\|float | 240/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； | 0.07 |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 疑似批次投放 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 299/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 299/300 | 命中帖数 | 28 |
| `detail.bots.n_uids` | int | 299/300 | 涉及的搬运号个数 | 20 |
| `detail.bots.names` | array | 299/300 | 涉及的搬运号昵称（前 5 个） | 迷惑伪人大赏 |
| `detail.bots.roster` | int | 299/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 299/300 | 命中帖占窗口帖数的比例 | 0.017 |
| `detail.bots.uids` | array | 299/300 | 涉及的搬运号 uid（前 8 个） | 1247346072 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9196397011', 'n': 30, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '3889399984', 'name': 'Tan… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 7 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 57 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 747 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 96 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 | {'uid': '3889399984', 'name': 'Tan… |
| `detail.formations[].accounts` | int | 18/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 18/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 18/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 18/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张总的欢欢_1007 |
| `detail.formations[].posts` | int | 18/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 18/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.3 |
| `detail.formations[].span_h` | float | 18/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 1.2 |
| `detail.formations[].tag` | str | 18/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张艺兴offwhite品牌代言人 |
| `detail.formations[].unlabelled` | int | 18/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.repeaters[].name` | str | 299/300 | 昵称。 | 小阿瓜的幸福生活 |
| `detail.repeaters[].overlap` | float | 299/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 299/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 299/300 | 样例正文。 | 和男朋友在一起快一年了，明年就准备订婚的事情，我很爱他，但是因为以前… |
| `detail.repeaters[].score` | float | 299/300 | 可疑分。 | 0.167 |
| `detail.repeaters[].uid` | str | 299/300 | 账号 uid。 | 9193405881 |
| `detail.batch.kinds.low` | int | 60/300 | 粉丝 0~99 的号数。 | 6 |
| `detail.batch.kinds.media` | int | 35/300 | 官方/机构号个数（verified 或名字像媒体）。 | 7 |
| `detail.batch.kinds.mid` | int | 60/300 | 其余（粉丝 ≥100 且非机构）。 | 5 |
| `detail.batch.kinds.none` | int | 60/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 111/300 | near-miss 那个桶的起点（unix 秒）。 | 1795334400 |
| `detail.batch.near_cases[].coverage` | float | 111/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 111/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 111/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 111/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 299/300 | 簇内粉丝中位数。低=小号堆。 | 167 |
| `detail.coordination.clusters[].n` | int | 299/300 | 簇内账号数。 | 30 |
| `detail.coordination.clusters[].names` | array | 299/300 | 簇内账号昵称列表。 | 探蕊求花小蜜蜂 |
| `detail.coordination.clusters[].root` | str | 299/300 | 簇的代表账号（社区标签）。 | 9196397011 |
| `detail.coordination.clusters[].seeds` | int | 299/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 299/300 | 簇内账号 uid 列表。 | 1700182801 |
| `detail.coordination.cross[].fans` | int | 201/300 | 跨帖号粉丝数。 | 6 |
| `detail.coordination.cross[].name` | str | 201/300 | 跨帖号昵称。 | TangoLoong |
| `detail.coordination.cross[].seeds` | int | 201/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 5 |
| `detail.coordination.cross[].uid` | str | 201/300 | 跨帖号 uid。 | 3889399984 |
| `detail.coordination.odd_accounts[].fans` | int | 67/300 | 异常号粉丝数（<100）。 | 6 |
| `detail.coordination.odd_accounts[].name` | str | 67/300 | 异常号昵称。 | TangoLoong |
| `detail.coordination.odd_accounts[].seeds` | int | 67/300 | 它跨了几条原帖转发。 | 5 |
| `detail.coordination.odd_accounts[].uid` | str | 67/300 | 异常号 uid。 | 3889399984 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 111/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 111/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 111/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 111/300 | 该同稿团的昵称（前 5 个）。 | 保护你的可爱 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 111/300 | 该同稿团的共同正文（前 50 字）。 | 五块真不够精神损失费 |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 111/300 | 该同稿团的账号 uid。 | 7773859391 |

## spam.20261128

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 342 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261128 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | bf0652fcc71ddced2301098f9d2ddeae51… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795797314.3336713 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-28 00:35:14 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'alarm': False, 'si… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `rejudged` | str | 2/300 | 被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。 | 2026-11-28 01:19:09 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `verdict` | str | 300/300 | 结论文字。 | 无阵型 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 300/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 1, 'n_uids': 1, 'uids': ['18… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 6, 'n_nodes': 72, 'clu… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 87 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 85 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '5808231488', 'name': '万人迷… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.0 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.verdict` | str | 300/300 | 结论文字。 | 无阵型 |
| `detail.anchor.bucket_at` | int | 45/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1795797000 |
| `detail.anchor.kind` | str | 62/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 17/300 | kind=text 时该号在本窗口发了多少条。 | 8 |
| `detail.anchor.n_uids` | int | 45/300 | kind=seed 时有多少个号转了这条。 | 11 |
| `detail.anchor.name` | str | 17/300 | kind=text 时该号昵称。 | 盐言剧场 |
| `detail.anchor.overlap` | float | 17/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.923 |
| `detail.anchor.seed` | str | 45/300 | kind=seed 时的原帖 mid。 | 5369153722518316 |
| `detail.anchor.text` | str | 17/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 轻轻控局-第41集-沈羽轻本是顶级大女主爽文的通关者，因系统突发故障… |
| `detail.anchor.uid` | str | 17/300 | kind=text 时发这段的号。 | 8218836075 |
| `detail.anchor.uids` | array | 45/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7295517036 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 255/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 283/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 283/300 | 命中帖数 | 1 |
| `detail.bots.n_uids` | int | 283/300 | 涉及的搬运号个数 | 1 |
| `detail.bots.names` | array | 283/300 | 涉及的搬运号昵称（前 5 个） | 史老柒 |
| `detail.bots.roster` | int | 283/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 283/300 | 命中帖占窗口帖数的比例 | 0.011 |
| `detail.bots.uids` | array | 283/300 | 涉及的搬运号 uid（前 8 个） | 1850017837 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '7873170772', 'n': 17, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 72 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 6 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张总的欢欢_1007 |
| `detail.formations[].posts` | int | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.3 |
| `detail.formations[].span_h` | float | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 1.2 |
| `detail.formations[].tag` | str | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张艺兴offwhite品牌代言人 |
| `detail.formations[].unlabelled` | int | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.repeaters[].name` | str | 283/300 | 昵称。 | 万人迷鸡爷 |
| `detail.repeaters[].overlap` | float | 283/300 | 与其他议题/账号的重合度。 | 0.0 |
| `detail.repeaters[].posts` | int | 283/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 283/300 | 样例正文。 | 话虽然难听，但句句在理。大家自己对号入座自己属于3800档还是380… |
| `detail.repeaters[].score` | float | 283/300 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 283/300 | 账号 uid。 | 5808231488 |
| `detail.batch.kinds.low` | int | 45/300 | 粉丝 0~99 的号数。 | 5 |
| `detail.batch.kinds.media` | int | 44/300 | 官方/机构号个数（verified 或名字像媒体）。 | 2 |
| `detail.batch.kinds.mid` | int | 45/300 | 其余（粉丝 ≥100 且非机构）。 | 13 |
| `detail.batch.kinds.none` | int | 29/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 91/300 | near-miss 那个桶的起点（unix 秒）。 | 1795487400 |
| `detail.batch.near_cases[].coverage` | float | 91/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 91/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 91/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 91/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 283/300 | 簇内粉丝中位数。低=小号堆。 | 468 |
| `detail.coordination.clusters[].n` | int | 283/300 | 簇内账号数。 | 17 |
| `detail.coordination.clusters[].names` | array | 283/300 | 簇内账号昵称列表。 | 入山花露水 |
| `detail.coordination.clusters[].root` | str | 283/300 | 簇的代表账号（社区标签）。 | 7873170772 |
| `detail.coordination.clusters[].seeds` | int | 283/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 283/300 | 簇内账号 uid 列表。 | 1707424311 |
| `detail.coordination.cross[].fans` | int | 211/300 | 跨帖号粉丝数。 | 33 |
| `detail.coordination.cross[].name` | str | 211/300 | 跨帖号昵称。 | 棒棒哦豁 |
| `detail.coordination.cross[].seeds` | int | 211/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 211/300 | 跨帖号 uid。 | 7987532856 |
| `detail.coordination.odd_accounts[].fans` | int | 40/300 | 异常号粉丝数（<100）。 | 13 |
| `detail.coordination.odd_accounts[].name` | str | 40/300 | 异常号昵称。 | 无穷的探索3 |
| `detail.coordination.odd_accounts[].seeds` | int | 40/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 40/300 | 异常号 uid。 | 7830747802 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 91/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 91/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 91/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 91/300 | 该同稿团的昵称（前 5 个）。 | 我只有这一只猫ii |
| `detail.batch.near_cases[].dup_groups[].text` | str | 91/300 | 该同稿团的共同正文（前 50 字）。 | 温情没有国界，相逢即是最好的馈赠。 |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 91/300 | 该同稿团的账号 uid。 | 4040335250 |

## spam.20261129

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 456 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261129 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | ff7a871fc5d0a841141608eb805204857b… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795882535.009305 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-29 00:15:35 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.move |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.6, 'alarm': False, 'si… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__同性恋 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.6 |
| `topic` | str | 300/300 | 议题名。 | 同性恋 |
| `verdict` | str | 300/300 | 结论文字。 | 自动化搬运矩阵 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 300/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {'kind': 'seed', 'seed': '53699539… |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': True, 'hit_by': 'uid_segme… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 6, 'n_uids': 5, 'uids': ['11… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 31, 'n_nodes': 391, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 1032 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 934 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '1271580414', 'name': '王铃-… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.6 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | batch |
| `detail.verdict` | str | 300/300 | 结论文字。 | 自动化搬运矩阵 |
| `detail.anchor.bucket_at` | int | 33/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1795800600 |
| `detail.anchor.kind` | str | 68/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 35/300 | kind=text 时该号在本窗口发了多少条。 | 8 |
| `detail.anchor.n_uids` | int | 33/300 | kind=seed 时有多少个号转了这条。 | 10 |
| `detail.anchor.name` | str | 35/300 | kind=text 时该号昵称。 | 小兔音讯 |
| `detail.anchor.overlap` | float | 35/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 33/300 | kind=seed 时的原帖 mid。 | 5369953957708694 |
| `detail.anchor.text` | str | 35/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 🍊💙穿越万界，惩恶扬善；我主沉浮，不负韶华。当全新系统启动，看@鞠婧… |
| `detail.anchor.uid` | str | 35/300 | kind=text 时发这段的号。 | 6339729724 |
| `detail.anchor.uids` | array | 33/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776786 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 | 超级酷飒哥 |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 | 7879776786 |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 1795800600 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.556 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | True |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 | uid_segment |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {'low': 15, 'mid': 2, 'media': 1} |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 1 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 | [7879776786, 7879849965, 10] |
| `detail.batch.span_h` | NoneType\|float | 267/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； | 0.15 |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 疑似批次投放 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 255/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 255/300 | 命中帖数 | 6 |
| `detail.bots.n_uids` | int | 255/300 | 涉及的搬运号个数 | 5 |
| `detail.bots.names` | array | 255/300 | 涉及的搬运号昵称（前 5 个） | 佳佳的奇妙冒险 |
| `detail.bots.roster` | int | 255/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 255/300 | 命中帖占窗口帖数的比例 | 0.006 |
| `detail.bots.uids` | array | 255/300 | 涉及的搬运号 uid（前 8 个） | 1195908387 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9172847985', 'n': 27, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '3490683147', 'name': '倘若我… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 3 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 391 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 31 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张总的欢欢_1007 |
| `detail.formations[].posts` | int | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.3 |
| `detail.formations[].span_h` | float | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 1.2 |
| `detail.formations[].tag` | str | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张艺兴offwhite品牌代言人 |
| `detail.formations[].unlabelled` | int | 16/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.repeaters[].name` | str | 255/300 | 昵称。 | 王铃-婚恋亲子心理专家 |
| `detail.repeaters[].overlap` | float | 255/300 | 与其他议题/账号的重合度。 | 0.957 |
| `detail.repeaters[].posts` | int | 255/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 255/300 | 样例正文。 | 254同性恋是后天？同性恋可以改变？“无论多么努力，人心中的成见就像… |
| `detail.repeaters[].score` | float | 255/300 | 可疑分。 | 0.159 |
| `detail.repeaters[].uid` | str | 255/300 | 账号 uid。 | 1271580414 |
| `detail.batch.dup_groups[].low_n` | int | 13/300 | 同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.dup_groups[].n_posts` | int | 13/300 | 同稿团里的帖数。 | 2 |
| `detail.batch.dup_groups[].n_uids` | int | 13/300 | 同稿团里的账号数。 | 2 |
| `detail.batch.dup_groups[].names` | array | 13/300 | 同稿团里的昵称（前 5 个）。 | 种草又种菜 |
| `detail.batch.dup_groups[].text` | str | 13/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 【39.8】16个规格可选！转化超高花王乐而雅任选【券后41.8元，… |
| `detail.batch.dup_groups[].uids` | array | 13/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 5342765742 |
| `detail.batch.kinds.low` | int | 46/300 | 粉丝 0~99 的号数。 | 15 |
| `detail.batch.kinds.media` | int | 33/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 33/300 | 其余（粉丝 ≥100 且非机构）。 | 2 |
| `detail.batch.kinds.none` | int | 29/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 97/300 | near-miss 那个桶的起点（unix 秒）。 | 1795674600 |
| `detail.batch.near_cases[].coverage` | float | 97/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 97/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 97/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 97/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 255/300 | 簇内粉丝中位数。低=小号堆。 | 110 |
| `detail.coordination.clusters[].n` | int | 255/300 | 簇内账号数。 | 27 |
| `detail.coordination.clusters[].names` | array | 255/300 | 簇内账号昵称列表。 | 倘若我只是一块碎冰 |
| `detail.coordination.clusters[].root` | str | 255/300 | 簇的代表账号（社区标签）。 | 9172847985 |
| `detail.coordination.clusters[].seeds` | int | 255/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 255/300 | 簇内账号 uid 列表。 | 3490683147 |
| `detail.coordination.cross[].fans` | int | 184/300 | 跨帖号粉丝数。 | 111 |
| `detail.coordination.cross[].name` | str | 184/300 | 跨帖号昵称。 | 倘若我只是一块碎冰 |
| `detail.coordination.cross[].seeds` | int | 184/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 184/300 | 跨帖号 uid。 | 3490683147 |
| `detail.coordination.odd_accounts[].fans` | int | 35/300 | 异常号粉丝数（<100）。 | 1 |
| `detail.coordination.odd_accounts[].name` | str | 35/300 | 异常号昵称。 | 用户8295715348 |
| `detail.coordination.odd_accounts[].seeds` | int | 35/300 | 它跨了几条原帖转发。 | 4 |
| `detail.coordination.odd_accounts[].uid` | str | 35/300 | 异常号 uid。 | 8295715348 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 97/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 97/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 97/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 97/300 | 该同稿团的昵称（前 5 个）。 | 内娱乐子人g |
| `detail.batch.near_cases[].dup_groups[].text` | str | 97/300 | 该同稿团的共同正文（前 50 字）。 | 新生代第一次大女主剧开研讨会，嫁金钗非IP非大制作非重点扶持，不仅全… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 97/300 | 该同稿团的账号 uid。 | 2140565862 |

## spam.20261130

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 480 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261130 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | a07d200e2a7677028e8e7ae855409f24c0… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1795968372.122794 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-11-30 00:06:12 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.25, 'alarm': False, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.25 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 无阵型（跨帖号=跟热点） |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 300/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 8, 'n_uids': 7, 'uids': ['15… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 49, 'n_nodes': 436, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 1392 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 1230 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '9193405881', 'name': '小阿瓜… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.25 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.verdict` | str | 300/300 | 结论文字。 | 无阵型（跨帖号=跟热点） |
| `detail.anchor.bucket_at` | int | 33/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1795797000 |
| `detail.anchor.kind` | str | 74/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 41/300 | kind=text 时该号在本窗口发了多少条。 | 19 |
| `detail.anchor.n_uids` | int | 33/300 | kind=seed 时有多少个号转了这条。 | 11 |
| `detail.anchor.name` | str | 41/300 | kind=text 时该号昵称。 | 琦琦分享 |
| `detail.anchor.overlap` | float | 41/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 33/300 | kind=seed 时的原帖 mid。 | 5369153722518316 |
| `detail.anchor.text` | str | 41/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | unifree洗脸巾来啦 护舒宝和自由点 她研社卫生巾还有苏菲 洁婷… |
| `detail.anchor.uid` | str | 41/300 | kind=text 时发这段的号。 | 6058093315 |
| `detail.anchor.uids` | array | 33/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7295517036 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 267/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 241/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 241/300 | 命中帖数 | 8 |
| `detail.bots.n_uids` | int | 241/300 | 涉及的搬运号个数 | 7 |
| `detail.bots.names` | array | 241/300 | 涉及的搬运号昵称（前 5 个） | 曾经是只小可爱 |
| `detail.bots.roster` | int | 241/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 241/300 | 命中帖占窗口帖数的比例 | 0.006 |
| `detail.bots.uids` | array | 241/300 | 涉及的搬运号 uid（前 8 个） | 1559441203 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9196397011', 'n': 28, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '3889399984', 'name': 'Tan… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 3 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 22 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 436 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 49 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 | {'uid': '3889399984', 'name': 'Tan… |
| `detail.formations[].accounts` | int | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张总的欢欢_1007 |
| `detail.formations[].posts` | int | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.3 |
| `detail.formations[].span_h` | float | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 1.2 |
| `detail.formations[].tag` | str | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张艺兴offwhite品牌代言人 |
| `detail.formations[].unlabelled` | int | 17/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.repeaters[].name` | str | 241/300 | 昵称。 | 小阿瓜的幸福生活 |
| `detail.repeaters[].overlap` | float | 241/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 241/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 241/300 | 样例正文。 | 和男朋友在一起快一年了，明年就准备订婚的事情，我很爱他，但是因为以前… |
| `detail.repeaters[].score` | float | 241/300 | 可疑分。 | 0.167 |
| `detail.repeaters[].uid` | str | 241/300 | 账号 uid。 | 9193405881 |
| `detail.batch.kinds.low` | int | 33/300 | 粉丝 0~99 的号数。 | 5 |
| `detail.batch.kinds.media` | int | 33/300 | 官方/机构号个数（verified 或名字像媒体）。 | 3 |
| `detail.batch.kinds.mid` | int | 33/300 | 其余（粉丝 ≥100 且非机构）。 | 13 |
| `detail.batch.kinds.none` | int | 17/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 1 |
| `detail.batch.near_cases[].bucket_at` | int | 97/300 | near-miss 那个桶的起点（unix 秒）。 | 1795923000 |
| `detail.batch.near_cases[].coverage` | float | 97/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 97/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 97/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 97/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 241/300 | 簇内粉丝中位数。低=小号堆。 | 201 |
| `detail.coordination.clusters[].n` | int | 241/300 | 簇内账号数。 | 28 |
| `detail.coordination.clusters[].names` | array | 241/300 | 簇内账号昵称列表。 | 探蕊求花小蜜蜂 |
| `detail.coordination.clusters[].root` | str | 241/300 | 簇的代表账号（社区标签）。 | 9196397011 |
| `detail.coordination.clusters[].seeds` | int | 241/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 241/300 | 簇内账号 uid 列表。 | 1700182801 |
| `detail.coordination.cross[].fans` | int | 191/300 | 跨帖号粉丝数。 | 6 |
| `detail.coordination.cross[].name` | str | 191/300 | 跨帖号昵称。 | TangoLoong |
| `detail.coordination.cross[].seeds` | int | 191/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 5 |
| `detail.coordination.cross[].uid` | str | 191/300 | 跨帖号 uid。 | 3889399984 |
| `detail.coordination.odd_accounts[].fans` | int | 49/300 | 异常号粉丝数（<100）。 | 6 |
| `detail.coordination.odd_accounts[].name` | str | 49/300 | 异常号昵称。 | TangoLoong |
| `detail.coordination.odd_accounts[].seeds` | int | 49/300 | 它跨了几条原帖转发。 | 5 |
| `detail.coordination.odd_accounts[].uid` | str | 49/300 | 异常号 uid。 | 3889399984 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 97/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 97/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 97/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 97/300 | 该同稿团的昵称（前 5 个）。 | 小鹿体域 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 97/300 | 该同稿团的共同正文（前 50 字）。 | 乒乓球外媒解说：我认为世界上没有人不喜欢樊振东。那年新加坡大满贯卫冕… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 97/300 | 该同稿团的账号 uid。 | 6979250823 |

## spam.20261201

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 394 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261201 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 99cfae19cacc07190bbae661fe1480bd7a… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796054443.310482 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-01 00:00:43 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.formation |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.868, 'alarm': True, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__同性恋 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.868 |
| `topic` | str | 300/300 | 议题名。 | 同性恋 |
| `verdict` | str | 300/300 | 结论文字。 | 疑似水军阵型 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | True |
| `detail.anchor` | object | 300/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {'kind': 'seed', 'seed': '53699539… |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': True, 'hit_by': 'uid_segme… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 8, 'n_uids': 7, 'uids': ['20… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 46, 'n_nodes': 581, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 1355 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 1240 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '7897276926', 'name': '新X4… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.868 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | repeater |
| `detail.verdict` | str | 300/300 | 结论文字。 | 疑似水军阵型 |
| `detail.anchor.bucket_at` | int | 25/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1795800600 |
| `detail.anchor.kind` | str | 52/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 27/300 | kind=text 时该号在本窗口发了多少条。 | 8 |
| `detail.anchor.n_uids` | int | 25/300 | kind=seed 时有多少个号转了这条。 | 10 |
| `detail.anchor.name` | str | 27/300 | kind=text 时该号昵称。 | 小兔音讯 |
| `detail.anchor.overlap` | float | 27/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 25/300 | kind=seed 时的原帖 mid。 | 5369953957708694 |
| `detail.anchor.text` | str | 27/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 🍊💙穿越万界，惩恶扬善；我主沉浮，不负韶华。当全新系统启动，看@鞠婧… |
| `detail.anchor.uid` | str | 27/300 | kind=text 时发这段的号。 | 6339729724 |
| `detail.anchor.uids` | array | 25/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776786 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 | 超级酷飒哥 |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 | 7879776786 |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 1795800600 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.556 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | True |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 | uid_segment |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {'low': 15, 'mid': 2, 'media': 1} |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 2 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 1 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1796032800, 'coverag… |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 | [7879776786, 7879849965, 10] |
| `detail.batch.span_h` | NoneType\|float | 275/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； | 0.15 |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 疑似批次投放 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 262/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 262/300 | 命中帖数 | 8 |
| `detail.bots.n_uids` | int | 262/300 | 涉及的搬运号个数 | 7 |
| `detail.bots.names` | array | 262/300 | 涉及的搬运号昵称（前 5 个） | 作家圆圆 |
| `detail.bots.roster` | int | 262/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 262/300 | 命中帖占窗口帖数的比例 | 0.006 |
| `detail.bots.uids` | array | 262/300 | 涉及的搬运号 uid（前 8 个） | 2099597863 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9172847985', 'n': 27, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '3490683147', 'name': '倘若我… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 5 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 581 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 46 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张总的欢欢_1007 |
| `detail.formations[].posts` | int | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.3 |
| `detail.formations[].span_h` | float | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 1.2 |
| `detail.formations[].tag` | str | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张艺兴offwhite品牌代言人 |
| `detail.formations[].unlabelled` | int | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.repeaters[].name` | str | 262/300 | 昵称。 | 新X47 |
| `detail.repeaters[].overlap` | float | 262/300 | 与其他议题/账号的重合度。 | 0.868 |
| `detail.repeaters[].posts` | int | 262/300 | 这个号在本议题里的帖数。 | 39 |
| `detail.repeaters[].sample` | str | 262/300 | 样例正文。 | p 那个说我话的是人吗？还是不是人？给我惹事生非，用不着你瞎说 你他… |
| `detail.repeaters[].score` | float | 262/300 | 可疑分。 | 0.868 |
| `detail.repeaters[].uid` | str | 262/300 | 账号 uid。 | 7897276926 |
| `detail.batch.dup_groups[].low_n` | int | 9/300 | 同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.dup_groups[].n_posts` | int | 9/300 | 同稿团里的帖数。 | 2 |
| `detail.batch.dup_groups[].n_uids` | int | 9/300 | 同稿团里的账号数。 | 2 |
| `detail.batch.dup_groups[].names` | array | 9/300 | 同稿团里的昵称（前 5 个）。 | 猫哥寻牛 |
| `detail.batch.dup_groups[].text` | str | 9/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 突发消息！突发消息！国产替代，华为概念明天恐怕又要沸腾了重大消息！英… |
| `detail.batch.dup_groups[].uids` | array | 9/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 6001242870 |
| `detail.batch.kinds.low` | int | 34/300 | 粉丝 0~99 的号数。 | 15 |
| `detail.batch.kinds.media` | int | 26/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 34/300 | 其余（粉丝 ≥100 且非机构）。 | 2 |
| `detail.batch.kinds.none` | int | 20/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 1 |
| `detail.batch.near_cases[].bucket_at` | int | 122/300 | near-miss 那个桶的起点（unix 秒）。 | 1796032800 |
| `detail.batch.near_cases[].coverage` | float | 122/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 122/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 122/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 122/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 190/300 | 簇内粉丝中位数。低=小号堆。 | 110 |
| `detail.coordination.clusters[].n` | int | 190/300 | 簇内账号数。 | 27 |
| `detail.coordination.clusters[].names` | array | 190/300 | 簇内账号昵称列表。 | 倘若我只是一块碎冰 |
| `detail.coordination.clusters[].root` | str | 190/300 | 簇的代表账号（社区标签）。 | 9172847985 |
| `detail.coordination.clusters[].seeds` | int | 190/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 190/300 | 簇内账号 uid 列表。 | 3490683147 |
| `detail.coordination.cross[].fans` | int | 148/300 | 跨帖号粉丝数。 | 111 |
| `detail.coordination.cross[].name` | str | 148/300 | 跨帖号昵称。 | 倘若我只是一块碎冰 |
| `detail.coordination.cross[].seeds` | int | 148/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 148/300 | 跨帖号 uid。 | 3490683147 |
| `detail.coordination.odd_accounts[].fans` | int | 34/300 | 异常号粉丝数（<100）。 | 14 |
| `detail.coordination.odd_accounts[].name` | str | 34/300 | 异常号昵称。 | McGarry95 |
| `detail.coordination.odd_accounts[].seeds` | int | 34/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 34/300 | 异常号 uid。 | 7439344090 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 122/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 122/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 122/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 122/300 | 该同稿团的昵称（前 5 个）。 | Bereborn埃克斯4 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 122/300 | 该同稿团的共同正文（前 50 字）。 | 《那家伙是傻子》你们俩是想同性恋吗？🔥🔥🔥Bereborn埃克斯41… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 122/300 | 该同稿团的账号 uid。 | 5706445678 |

## spam.20261202

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 394 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261202 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | b77a6fa4a5f26921394a0bfea03121a76f… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796140929.3758867 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-02 00:02:09 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.291, 'alarm': False, '… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `rejudged` | str | 1/300 | 被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。 | 2026-12-02 13:40:41 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.291 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 痕迹很弱 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 300/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 6, 'n_uids': 5, 'uids': ['16… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 38, 'n_nodes': 326, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.max_age_h` | float | 47/300 | 判定窗口上限（小时） | 168.0 |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 1095 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 1003 |
| `detail.newest_age_h` | float | 56/300 | 近窗内最新一条的发布龄（小时） | 3.6 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '4001467081', 'name': '小翼剧… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.291 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 56/300 | 因发布时间超窗被排除的帖数 | 25 |
| `detail.verdict` | str | 300/300 | 结论文字。 | 痕迹很弱 |
| `detail.windows_posts` | int | 47/300 | 判定实际用到的近窗帖数 | 36 |
| `detail.anchor.bucket_at` | int | 26/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1795797000 |
| `detail.anchor.kind` | str | 52/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 26/300 | kind=text 时该号在本窗口发了多少条。 | 7 |
| `detail.anchor.n_uids` | int | 26/300 | kind=seed 时有多少个号转了这条。 | 11 |
| `detail.anchor.name` | str | 26/300 | kind=text 时该号昵称。 | 小兔音讯 |
| `detail.anchor.overlap` | float | 26/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 26/300 | kind=seed 时的原帖 mid。 | 5369153722518316 |
| `detail.anchor.text` | str | 26/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 🍊💙穿越万界，惩恶扬善；我主沉浮，不负韶华。当全新系统启动，看@鞠婧… |
| `detail.anchor.uid` | str | 26/300 | kind=text 时发这段的号。 | 6339729724 |
| `detail.anchor.uids` | array | 26/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7295517036 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 1 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1796086800, 'coverag… |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 274/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 227/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 227/300 | 命中帖数 | 6 |
| `detail.bots.n_uids` | int | 227/300 | 涉及的搬运号个数 | 5 |
| `detail.bots.names` | array | 227/300 | 涉及的搬运号昵称（前 5 个） | 桂哥猎手VIP777 |
| `detail.bots.roster` | int | 227/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 227/300 | 命中帖占窗口帖数的比例 | 0.005 |
| `detail.bots.uids` | array | 227/300 | 涉及的搬运号 uid（前 8 个） | 1640489733 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9196397011', 'n': 28, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '1882751037', 'name': '山里山… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 10 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 326 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 38 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 15/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 15/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 15/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 15/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张总的欢欢_1007 |
| `detail.formations[].posts` | int | 15/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 15/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.3 |
| `detail.formations[].span_h` | float | 15/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 1.2 |
| `detail.formations[].tag` | str | 15/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张艺兴offwhite品牌代言人 |
| `detail.formations[].unlabelled` | int | 15/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.repeaters[].name` | str | 227/300 | 昵称。 | 小翼剧场 |
| `detail.repeaters[].overlap` | float | 227/300 | 与其他议题/账号的重合度。 | 0.873 |
| `detail.repeaters[].posts` | int | 227/300 | 这个号在本议题里的帖数。 | 3 |
| `detail.repeaters[].sample` | str | 227/300 | 样例正文。 | 逼我妈停药拿彩礼，我掀桌退婚去养猪-第39集-大婚当天，母亲刘金花逼… |
| `detail.repeaters[].score` | float | 227/300 | 可疑分。 | 0.291 |
| `detail.repeaters[].uid` | str | 227/300 | 账号 uid。 | 4001467081 |
| `detail.batch.dup_groups[].low_n` | int | 5/300 | 同稿团里低粉/粉丝未知的号数。 | 3 |
| `detail.batch.dup_groups[].n_posts` | int | 5/300 | 同稿团里的帖数。 | 3 |
| `detail.batch.dup_groups[].n_uids` | int | 5/300 | 同稿团里的账号数。 | 3 |
| `detail.batch.dup_groups[].names` | array | 5/300 | 同稿团里的昵称（前 5 个）。 | 优迩yuer |
| `detail.batch.dup_groups[].text` | str | 5/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | Tianba青稚问问这次谷雨24小时破10,00w销量怎么样？之前追… |
| `detail.batch.dup_groups[].uids` | array | 5/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 6934416795 |
| `detail.batch.kinds.low` | int | 31/300 | 粉丝 0~99 的号数。 | 5 |
| `detail.batch.kinds.media` | int | 28/300 | 官方/机构号个数（verified 或名字像媒体）。 | 3 |
| `detail.batch.kinds.mid` | int | 31/300 | 其余（粉丝 ≥100 且非机构）。 | 13 |
| `detail.batch.kinds.none` | int | 17/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 1 |
| `detail.batch.near_cases[].bucket_at` | int | 109/300 | near-miss 那个桶的起点（unix 秒）。 | 1796086800 |
| `detail.batch.near_cases[].coverage` | float | 109/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 109/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 109/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 109/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 203/300 | 簇内粉丝中位数。低=小号堆。 | 203 |
| `detail.coordination.clusters[].n` | int | 203/300 | 簇内账号数。 | 28 |
| `detail.coordination.clusters[].names` | array | 203/300 | 簇内账号昵称列表。 | 探蕊求花小蜜蜂 |
| `detail.coordination.clusters[].root` | str | 203/300 | 簇的代表账号（社区标签）。 | 9196397011 |
| `detail.coordination.clusters[].seeds` | int | 203/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 203/300 | 簇内账号 uid 列表。 | 1700182801 |
| `detail.coordination.cross[].fans` | int | 136/300 | 跨帖号粉丝数。 | 351 |
| `detail.coordination.cross[].name` | str | 136/300 | 跨帖号昵称。 | 山里山外八百水泊 |
| `detail.coordination.cross[].seeds` | int | 136/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 3 |
| `detail.coordination.cross[].uid` | str | 136/300 | 跨帖号 uid。 | 1882751037 |
| `detail.coordination.odd_accounts[].fans` | int | 25/300 | 异常号粉丝数（<100）。 | 14 |
| `detail.coordination.odd_accounts[].name` | str | 25/300 | 异常号昵称。 | McGarry95 |
| `detail.coordination.odd_accounts[].seeds` | int | 25/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 25/300 | 异常号 uid。 | 7439344090 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 109/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 109/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 109/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 109/300 | 该同稿团的昵称（前 5 个）。 | 人人爱玉林 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 109/300 | 该同稿团的共同正文（前 50 字）。 | 【】11月30日，网友爆料称：广西南宁女子花了59800元找了某公司… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 109/300 | 该同稿团的账号 uid。 | 5693839079 |

## spam.20261203

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 361 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261203 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | ea69d739cbed1626013332c1ac90da306b… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796227564.2009912 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-03 00:06:04 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.291, 'alarm': False, '… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.291 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 痕迹很弱 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 300/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 300/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 6/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 300/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 300/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 4, 'n_uids': 4, 'uids': ['18… |
| `detail.coordination` | object | 300/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 32, 'n_nodes': 238, 'c… |
| `detail.formations` | array | 300/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.max_age_h` | float | 214/300 | 判定窗口上限（小时） | 168.0 |
| `detail.n_posts` | int | 300/300 | 窗口内帖数。 | 993 |
| `detail.n_uids` | int | 300/300 | 窗口内账号数。 | 919 |
| `detail.newest_age_h` | float | 254/300 | 近窗内最新一条的发布龄（小时） | 0.1 |
| `detail.repeaters` | array | 300/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '4001467081', 'name': '小翼剧… |
| `detail.score` | float | 300/300 | 该判据的分数。 | 0.291 |
| `detail.signals` | array | 300/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 254/300 | 因发布时间超窗被排除的帖数 | 20 |
| `detail.verdict` | str | 300/300 | 结论文字。 | 痕迹很弱 |
| `detail.windows_posts` | int | 214/300 | 判定实际用到的近窗帖数 | 993 |
| `detail.anchor.bucket_at` | int | 15/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1795800600 |
| `detail.anchor.kind` | str | 55/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | text |
| `detail.anchor.n_posts` | int | 40/300 | kind=text 时该号在本窗口发了多少条。 | 13 |
| `detail.anchor.n_uids` | int | 15/300 | kind=seed 时有多少个号转了这条。 | 10 |
| `detail.anchor.name` | str | 40/300 | kind=text 时该号昵称。 | 睡不醒的三文鱼_ |
| `detail.anchor.overlap` | float | 40/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.963 |
| `detail.anchor.seed` | str | 15/300 | kind=seed 时的原帖 mid。 | 5369953957708694 |
| `detail.anchor.text` | str | 40/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 小狗碎话 留学生回国无社交偏爱bbw 希望你物质一点满眼都是钱 |
| `detail.anchor.uid` | str | 40/300 | kind=text 时发这段的号。 | 6367772190 |
| `detail.anchor.uids` | array | 15/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776786 |
| `detail.batch.batch_names` | array | 300/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 300/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 300/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 300/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dup_accounts` | int | 300/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 300/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 300/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 300/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 300/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 300/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 300/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 300/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 300/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 1 |
| `detail.batch.near_cases` | array | 300/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1796086800, 'coverag… |
| `detail.batch.segments` | array | 300/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 285/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 300/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 300/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 300/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 300/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 214/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 214/300 | 命中帖数 | 4 |
| `detail.bots.n_uids` | int | 214/300 | 涉及的搬运号个数 | 4 |
| `detail.bots.names` | array | 214/300 | 涉及的搬运号昵称（前 5 个） | 史老柒 |
| `detail.bots.roster` | int | 214/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 214/300 | 命中帖占窗口帖数的比例 | 0.004 |
| `detail.bots.uids` | array | 214/300 | 涉及的搬运号 uid（前 8 个） | 1850017837 |
| `detail.coordination.clusters` | array | 300/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '7885825718', 'n': 17, 'f… |
| `detail.coordination.cross` | array | 300/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '2866878670', 'name': '甚嚣尘… |
| `detail.coordination.cross_low_n` | int | 300/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 300/300 | 跨帖号总数（不筛粉丝）。 | 2 |
| `detail.coordination.n_nodes` | int | 300/300 | 参与共转图的账号数。 | 238 |
| `detail.coordination.n_seeds` | int | 300/300 | 图里用到的原帖（seed）数。 | 32 |
| `detail.coordination.odd_accounts` | array | 300/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 深夜放毒少女 |
| `detail.formations[].posts` | int | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.3 |
| `detail.formations[].span_h` | float | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.1 |
| `detail.formations[].tag` | str | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 张予曦太适合代言至本清润了吧 |
| `detail.formations[].unlabelled` | int | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.repeaters[].name` | str | 214/300 | 昵称。 | 小翼剧场 |
| `detail.repeaters[].overlap` | float | 214/300 | 与其他议题/账号的重合度。 | 0.873 |
| `detail.repeaters[].posts` | int | 214/300 | 这个号在本议题里的帖数。 | 3 |
| `detail.repeaters[].sample` | str | 214/300 | 样例正文。 | 逼我妈停药拿彩礼，我掀桌退婚去养猪-第39集-大婚当天，母亲刘金花逼… |
| `detail.repeaters[].score` | float | 214/300 | 可疑分。 | 0.291 |
| `detail.repeaters[].uid` | str | 214/300 | 账号 uid。 | 4001467081 |
| `detail.batch.dup_groups[].low_n` | int | 4/300 | 同稿团里低粉/粉丝未知的号数。 | 5 |
| `detail.batch.dup_groups[].n_posts` | int | 4/300 | 同稿团里的帖数。 | 5 |
| `detail.batch.dup_groups[].n_uids` | int | 4/300 | 同稿团里的账号数。 | 5 |
| `detail.batch.dup_groups[].names` | array | 4/300 | 同稿团里的昵称（前 5 个）。 | 所有名字都被站 |
| `detail.batch.dup_groups[].text` | str | 4/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 阴阳师手游#阴阳师手游初心风雅士！相对两相知，清如水兮明如镜，寸心澈… |
| `detail.batch.dup_groups[].uids` | array | 4/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 6358768488 |
| `detail.batch.kinds.low` | int | 19/300 | 粉丝 0~99 的号数。 | 15 |
| `detail.batch.kinds.media` | int | 16/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 19/300 | 其余（粉丝 ≥100 且非机构）。 | 2 |
| `detail.batch.kinds.none` | int | 4/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 1 |
| `detail.batch.near_cases[].bucket_at` | int | 130/300 | near-miss 那个桶的起点（unix 秒）。 | 1796086800 |
| `detail.batch.near_cases[].coverage` | float | 130/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 130/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 130/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 130/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 193/300 | 簇内粉丝中位数。低=小号堆。 | 264 |
| `detail.coordination.clusters[].n` | int | 193/300 | 簇内账号数。 | 17 |
| `detail.coordination.clusters[].names` | array | 193/300 | 簇内账号昵称列表。 | 白驹过隙X-ray |
| `detail.coordination.clusters[].root` | str | 193/300 | 簇的代表账号（社区标签）。 | 7885825718 |
| `detail.coordination.clusters[].seeds` | int | 193/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 193/300 | 簇内账号 uid 列表。 | 7354640826 |
| `detail.coordination.cross[].fans` | int | 118/300 | 跨帖号粉丝数。 | 320 |
| `detail.coordination.cross[].name` | str | 118/300 | 跨帖号昵称。 | 甚嚣尘上人语杂更筹 |
| `detail.coordination.cross[].seeds` | int | 118/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 118/300 | 跨帖号 uid。 | 2866878670 |
| `detail.coordination.odd_accounts[].fans` | int | 23/300 | 异常号粉丝数（<100）。 | 14 |
| `detail.coordination.odd_accounts[].name` | str | 23/300 | 异常号昵称。 | McGarry95 |
| `detail.coordination.odd_accounts[].seeds` | int | 23/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 23/300 | 异常号 uid。 | 7439344090 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 130/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 130/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 130/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 130/300 | 该同稿团的昵称（前 5 个）。 | 人人爱玉林 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 130/300 | 该同稿团的共同正文（前 50 字）。 | 【】11月30日，网友爆料称：广西南宁女子花了59800元找了某公司… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 130/300 | 该同稿团的账号 uid。 | 5693839079 |

## spam.20261204

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 727 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261204 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 4a8e011d4adc2fc97d4fd46611825b5a2e… |
| `at` | float | 292/300 | 写入时刻 unix 时间戳。 | 1796313869.219052 |
| `at_iso` | str | 292/300 | 写入时刻可读形式。 | 2026-12-04 00:04:29 |
| `code` | str | 159/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.stale |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': -1.0, 'alarm': False, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | -1.0 |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `verdict` | str | 300/300 | 结论文字。 | 证据过期：最近的帖在 118 小时前（上限 168 小时），近窗内只… |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 155/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 155/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 8/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 155/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 155/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {} |
| `detail.coordination` | object | 155/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 0, 'n_nodes': 0, 'clus… |
| `detail.dense_thr` | float | 142/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 155/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 142/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 43, '零赞': 41, '品牌': 37} |
| `detail.max_age_h` | float | 110/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 145/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 145/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 155/300 | 窗口内帖数。 | 1 |
| `detail.n_promo` | int | 142/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 43 |
| `detail.n_uids` | int | 155/300 | 窗口内账号数。 | 1 |
| `detail.newest_age_h` | float | 129/300 | 近窗内最新一条的发布龄（小时） | 118.1 |
| `detail.note` | str | 142/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 142/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.107 |
| `detail.repeaters` | array | 155/300 | 重复账号数组（同一个人在多个议题里反复出现）。 |  |
| `detail.samples` | array | 142/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5367449866208800', 'score… |
| `detail.score` | float | 155/300 | 该判据的分数。 | -1.0 |
| `detail.signals` | array | 155/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 129/300 | 因发布时间超窗被排除的帖数 | 17 |
| `detail.thr` | float | 142/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 155/300 | 结论文字。 | 证据过期：最近的帖在 118 小时前（上限 168 小时），近窗内只… |
| `detail.windows_posts` | int | 110/300 | 判定实际用到的近窗帖数 | 1205 |
| `detail.anchor.bucket_at` | int | 7/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1795800600 |
| `detail.anchor.kind` | str | 32/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | text |
| `detail.anchor.n_posts` | int | 25/300 | kind=text 时该号在本窗口发了多少条。 | 10 |
| `detail.anchor.n_uids` | int | 7/300 | kind=seed 时有多少个号转了这条。 | 10 |
| `detail.anchor.name` | str | 25/300 | kind=text 时该号昵称。 | 睡不醒的三文鱼_ |
| `detail.anchor.overlap` | float | 25/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 7/300 | kind=seed 时的原帖 mid。 | 5369953957708694 |
| `detail.anchor.text` | str | 25/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 小狗碎话 留学生回国无社交偏爱bbw 希望你物质一点满眼都是钱 |
| `detail.anchor.uid` | str | 25/300 | kind=text 时发这段的号。 | 6367772190 |
| `detail.anchor.uids` | array | 7/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776786 |
| `detail.batch.batch_names` | array | 155/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 155/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 155/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 155/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dup_accounts` | int | 155/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 155/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 155/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 155/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 155/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 155/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 155/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 155/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 155/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 155/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 155/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 148/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 155/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 155/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 |  |
| `detail.batch.vet` | object | 155/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 155/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 110/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 110/300 | 命中帖数 | 11 |
| `detail.bots.n_uids` | int | 110/300 | 涉及的搬运号个数 | 9 |
| `detail.bots.names` | array | 110/300 | 涉及的搬运号昵称（前 5 个） | 佳佳的奇妙冒险 |
| `detail.bots.roster` | int | 110/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 110/300 | 命中帖占窗口帖数的比例 | 0.009 |
| `detail.bots.uids` | array | 110/300 | 涉及的搬运号 uid（前 8 个） | 1195908387 |
| `detail.coordination.clusters` | array | 155/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 |  |
| `detail.coordination.cross` | array | 155/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 155/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 155/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 155/300 | 参与共转图的账号数。 | 0 |
| `detail.coordination.n_seeds` | int | 155/300 | 图里用到的原帖（seed）数。 | 0 |
| `detail.coordination.odd_accounts` | array | 155/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.kinds.动作` | int | 127/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 43 |
| `detail.kinds.品牌` | int | 111/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 37 |
| `detail.kinds.标签墙` | int | 49/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 127 |
| `detail.kinds.零赞` | int | 115/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 41 |
| `detail.repeaters[].name` | str | 110/300 | 昵称。 | 睡不醒的三文鱼_ |
| `detail.repeaters[].overlap` | float | 110/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 110/300 | 这个号在本议题里的帖数。 | 10 |
| `detail.repeaters[].sample` | str | 110/300 | 样例正文。 | 小狗碎话 留学生回国无社交偏爱bbw 希望你物质一点满眼都是钱 |
| `detail.repeaters[].score` | float | 110/300 | 可疑分。 | 1.0 |
| `detail.repeaters[].uid` | str | 110/300 | 账号 uid。 | 6367772190 |
| `detail.samples[].mid` | str | 127/300 | 样例帖 mid。 | 5367449866208800 |
| `detail.samples[].score` | int | 127/300 | 该帖抽象分（模型分与词表分取大）。 | 4 |
| `detail.samples[].tags` | array | 127/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:代言 |
| `detail.samples[].text` | str | 127/300 | 前 80 字。 | 我猜是3和4！分别对应代言人鞠婧祎和超好用的凸凸棉卫生巾#鞠婧祎凸凸… |
| `detail.batch.kinds.low` | int | 7/300 | 粉丝 0~99 的号数。 | 15 |
| `detail.batch.kinds.media` | int | 7/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 7/300 | 其余（粉丝 ≥100 且非机构）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 74/300 | near-miss 那个桶的起点（unix 秒）。 | 1796227200 |
| `detail.batch.near_cases[].coverage` | float | 74/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 74/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 74/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 74/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 99/300 | 簇内粉丝中位数。低=小号堆。 | 199 |
| `detail.coordination.clusters[].n` | int | 99/300 | 簇内账号数。 | 22 |
| `detail.coordination.clusters[].names` | array | 99/300 | 簇内账号昵称列表。 | 好运气会循光而来 |
| `detail.coordination.clusters[].root` | str | 99/300 | 簇的代表账号（社区标签）。 | 7969762149 |
| `detail.coordination.clusters[].seeds` | int | 99/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 99/300 | 簇内账号 uid 列表。 | 1584816685 |
| `detail.coordination.cross[].fans` | int | 63/300 | 跨帖号粉丝数。 | 43 |
| `detail.coordination.cross[].name` | str | 63/300 | 跨帖号昵称。 | 腻腻腻得慌 |
| `detail.coordination.cross[].seeds` | int | 63/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 63/300 | 跨帖号 uid。 | 7365639856 |
| `detail.coordination.odd_accounts[].fans` | int | 7/300 | 异常号粉丝数（<100）。 | 14 |
| `detail.coordination.odd_accounts[].name` | str | 7/300 | 异常号昵称。 | McGarry95 |
| `detail.coordination.odd_accounts[].seeds` | int | 7/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 7/300 | 异常号 uid。 | 7439344090 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 74/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 74/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 74/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 74/300 | 该同稿团的昵称（前 5 个）。 | 黑夜之睛滚雪球 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 74/300 | 该同稿团的共同正文（前 50 字）。 | 三千万地下黑钱，怎么靠几百个留学生和代购手腕上的劳力士，神不知鬼不觉… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 74/300 | 该同稿团的账号 uid。 | 1781428864 |

## spam.20261205

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 123 条，抽样 123 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 123/123 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261205 |
| `_key` | str | 123/123 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | b9489ed066785193a9e98b094f231d4a62… |
| `at` | float | 123/123 | 写入时刻 unix 时间戳。 | 1796486110.851103 |
| `at_iso` | str | 123/123 | 写入时刻可读形式。 | 2026-12-05 00:13:53 |
| `code` | str | 102/123 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.thin |
| `detail` | object | 123/123 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': -1.0, 'alarm': False, 's… |
| `hit` | bool | 123/123 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 123/123 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 123/123 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `rejudged` | str | 102/123 | 被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。 | 2026-12-05 23:55:10 |
| `score` | float | 123/123 | 该判据的分数。量纲随判据变，别跨判据比。 | -1.0 |
| `topic` | str | 123/123 | 议题名。 | 生孩子警告 |
| `verdict` | str | 123/123 | 结论文字。 | 样本不足 |
| `when_iso` | str | 123/123 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 123/123 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 102/123 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 102/123 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.batch` | object | 102/123 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 102/123 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {} |
| `detail.coordination` | object | 102/123 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 0, 'n_nodes': 0, 'clus… |
| `detail.dense_thr` | float | 21/123 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 102/123 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 21/123 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 1, '零赞': 1} |
| `detail.max_age_h` | float | 84/123 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 21/123 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 21/123 | 进检测的帖数（议题结论行）。 | 144 |
| `detail.n_posts` | int | 102/123 | 窗口内帖数。 | 1 |
| `detail.n_promo` | int | 21/123 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 1 |
| `detail.n_uids` | int | 102/123 | 窗口内账号数。 | 1 |
| `detail.newest_age_h` | float | 88/123 | 近窗内最新一条的发布龄（小时） | 166.0 |
| `detail.noise` | object | 4/123 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 9, 'platform_share… |
| `detail.note` | str | 21/123 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 21/123 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.007 |
| `detail.repeaters` | array | 102/123 | 重复账号数组（同一个人在多个议题里反复出现）。 |  |
| `detail.samples` | array | 21/123 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '4843623189839932', 'score… |
| `detail.score` | float | 102/123 | 该判据的分数。 | -1.0 |
| `detail.signals` | array | 102/123 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 88/123 | 因发布时间超窗被排除的帖数 | 0 |
| `detail.thr` | float | 21/123 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 102/123 | 结论文字。 | 样本不足 |
| `detail.windows_posts` | int | 84/123 | 判定实际用到的近窗帖数 | 1055 |
| `detail.anchor.bucket_at` | int | 12/123 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796418000 |
| `detail.anchor.kind` | str | 28/123 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 16/123 | kind=text 时该号在本窗口发了多少条。 | 2 |
| `detail.anchor.n_uids` | int | 24/123 | kind=seed 时有多少个号转了这条。 | 10 |
| `detail.anchor.name` | str | 4/123 | kind=text 时该号昵称。 | 果粒短剧 |
| `detail.anchor.names` | array | 12/123 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 鬼哥顺势满仓 |
| `detail.anchor.overlap` | float | 4/123 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.945 |
| `detail.anchor.seed` | str | 12/123 | kind=seed 时的原帖 mid。 | 5372186416120764 |
| `detail.anchor.text` | str | 16/123 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 12月，瞄准华为链低价股！华为生态持续扩散，昇腾、鲲鹏、盘古、欧拉、… |
| `detail.anchor.uid` | str | 4/123 | kind=text 时发这段的号。 | 9002010369 |
| `detail.anchor.uids` | array | 24/123 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776926 |
| `detail.batch.batch_names` | array | 102/123 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 102/123 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 102/123 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 102/123 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 102/123 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 102/123 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 102/123 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 102/123 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 102/123 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 102/123 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 102/123 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 102/123 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 102/123 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 102/123 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 102/123 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 102/123 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 87/123 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 102/123 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 102/123 | 本地结论文字（固定字符串，数字都在下面的字段里）。 |  |
| `detail.batch.vet` | object | 102/123 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 102/123 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 84/123 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 84/123 | 命中帖数 | 8 |
| `detail.bots.n_uids` | int | 84/123 | 涉及的搬运号个数 | 8 |
| `detail.bots.names` | array | 84/123 | 涉及的搬运号昵称（前 5 个） | 佳佳的奇妙冒险 |
| `detail.bots.roster` | int | 84/123 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 84/123 | 命中帖占窗口帖数的比例 | 0.008 |
| `detail.bots.uids` | array | 84/123 | 涉及的搬运号 uid（前 8 个） | 1195908387 |
| `detail.coordination.clusters` | array | 102/123 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 |  |
| `detail.coordination.cross` | array | 102/123 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 102/123 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 102/123 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 102/123 | 参与共转图的账号数。 | 0 |
| `detail.coordination.n_seeds` | int | 102/123 | 图里用到的原帖（seed）数。 | 0 |
| `detail.coordination.odd_accounts` | array | 102/123 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 4/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 4/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 4/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {'1398613133': '职业自媒体'} |
| `detail.formations[].names` | array | 4/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 桂宝贝 |
| `detail.formations[].posts` | int | 4/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 4/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.2 |
| `detail.formations[].span_h` | float | 4/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4.5 |
| `detail.formations[].tag` | str | 4/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 苹果糖火了尝鲜顾客发声 |
| `detail.formations[].unlabelled` | int | 4/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 2 |
| `detail.kinds.动作` | int | 19/123 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.品牌` | int | 17/123 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 17 |
| `detail.kinds.标签墙` | int | 7/123 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 19/123 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.noise.n_raw` | int | 4/123 | 剔除前参与判定的帖数 | 458 |
| `detail.noise.platform_share` | int | 4/123 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 4/123 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 9 |
| `detail.noise.share` | float | 4/123 | 剔除后保留比例（keep/n_raw） | 0.98 |
| `detail.repeaters[].name` | str | 84/123 | 昵称。 | 睡不醒的三文鱼_ |
| `detail.repeaters[].overlap` | float | 84/123 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 84/123 | 这个号在本议题里的帖数。 | 4 |
| `detail.repeaters[].sample` | str | 84/123 | 样例正文。 | 小狗碎话 留学生回国无社交偏爱bbw 希望你物质一点满眼都是钱 |
| `detail.repeaters[].score` | float | 84/123 | 可疑分。 | 0.5 |
| `detail.repeaters[].uid` | str | 84/123 | 账号 uid。 | 6367772190 |
| `detail.samples[].mid` | str | 19/123 | 样例帖 mid。 | 4843623189839932 |
| `detail.samples[].score` | int | 19/123 | 该帖抽象分（模型分与词表分取大）。 | 3 |
| `detail.samples[].tags` | array | 19/123 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:限量 |
| `detail.samples[].text` | str | 19/123 | 前 80 字。 | 好起来了，初中拳师，前途不可限量啊//@锦江老师的真爱粉:回复@静趣… |
| `detail.batch.dispatch_groups[].low_n` | int | 2/123 | 组内低粉号数（粉丝 <100） | 4 |
| `detail.batch.dispatch_groups[].n_posts` | int | 2/123 | 组内帖数 | 4 |
| `detail.batch.dispatch_groups[].n_uids` | int | 2/123 | 组内账号数 | 4 |
| `detail.batch.dispatch_groups[].names` | array | 2/123 | 组内账号昵称 | 湘潭公安 |
| `detail.batch.dispatch_groups[].org_n` | int | 2/123 | 组内机构/政务/媒体号数 | 3 |
| `detail.batch.dispatch_groups[].org_share` | float | 2/123 | 组内机构号占比（≥0.5 判分发） | 0.75 |
| `detail.batch.dispatch_groups[].text` | str | 2/123 | 这一组共用的话术片段 | 【22台手机协作直播大型晚会】11路升降机位、3路滑轨机位、6路游机… |
| `detail.batch.dispatch_groups[].uids` | array | 2/123 | 组内账号 uid | 2626472857 |
| `detail.batch.dup_groups[].low_n` | int | 12/123 | 同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.dup_groups[].n_posts` | int | 12/123 | 同稿团里的帖数。 | 2 |
| `detail.batch.dup_groups[].n_uids` | int | 12/123 | 同稿团里的账号数。 | 2 |
| `detail.batch.dup_groups[].names` | array | 12/123 | 同稿团里的昵称（前 5 个）。 | 鬼哥顺势满仓 |
| `detail.batch.dup_groups[].org_n` | int | 12/123 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 12/123 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 12/123 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 12月，瞄准华为链低价股！华为生态持续扩散，昇腾、鲲鹏、盘古、欧拉、… |
| `detail.batch.dup_groups[].uids` | array | 12/123 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 1176267011 |
| `detail.batch.kinds.low` | int | 24/123 | 粉丝 0~99 的号数。 | 16 |
| `detail.batch.kinds.media` | int | 13/123 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 24/123 | 其余（粉丝 ≥100 且非机构）。 | 2 |
| `detail.batch.kinds.none` | int | 13/123 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 74 |
| `detail.batch.near_cases[].bucket_at` | int | 48/123 | near-miss 那个桶的起点（unix 秒）。 | 1796227200 |
| `detail.batch.near_cases[].coverage` | float | 48/123 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 48/123 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 48/123 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 48/123 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 62/123 | 簇内粉丝中位数。低=小号堆。 | 199 |
| `detail.coordination.clusters[].n` | int | 62/123 | 簇内账号数。 | 22 |
| `detail.coordination.clusters[].names` | array | 62/123 | 簇内账号昵称列表。 | Tony-land |
| `detail.coordination.clusters[].root` | str | 62/123 | 簇的代表账号（社区标签）。 | 7969762149 |
| `detail.coordination.clusters[].seeds` | int | 62/123 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 62/123 | 簇内账号 uid 列表。 | 6926507511 |
| `detail.coordination.cross[].fans` | int | 27/123 | 跨帖号粉丝数。 | 43 |
| `detail.coordination.cross[].name` | str | 27/123 | 跨帖号昵称。 | 腻腻腻得慌 |
| `detail.coordination.cross[].seeds` | int | 27/123 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 27/123 | 跨帖号 uid。 | 7365639856 |
| `detail.coordination.odd_accounts[].fans` | int | 2/123 | 异常号粉丝数（<100）。 | 56 |
| `detail.coordination.odd_accounts[].name` | str | 2/123 | 异常号昵称。 | 苔允许一切发生 |
| `detail.coordination.odd_accounts[].seeds` | int | 2/123 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 2/123 | 异常号 uid。 | 2927099455 |
| `detail.formations[].labelled.1273590234` | str | 1/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.formations[].labelled.1398613133` | str | 3/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.formations[].labelled.1859661774` | str | 1/123 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 46/123 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 46/123 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 46/123 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 46/123 | 该同稿团的昵称（前 5 个）。 | 黑夜之睛滚雪球 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 46/123 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 46/123 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 46/123 | 该同稿团的共同正文（前 50 字）。 | 三千万地下黑钱，怎么靠几百个留学生和代购手腕上的劳力士，神不知鬼不觉… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 46/123 | 该同稿团的账号 uid。 | 1781428864 |

## spam.20261206

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 376 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261206 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | a1fd4e4874292ca162c0872c1750f5c6de… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796555987.492365 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-06 01:10:07 |
| `code` | str | 150/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.repeater |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.945, 'alarm': True, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `rejudged` | str | 21/300 | 被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。 | 2026-12-06 19:19:47 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.945 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 同号复读（单账号） |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | True |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {'kind': 'text', 'text': '录取通知书被烧后… |
| `detail.anchor_offtopic` | bool | 1/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 3, 'n_uids': 3, 'uids': ['16… |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 22, 'n_nodes': 174, 'c… |
| `detail.dense_thr` | float | 150/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 150/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 26, '零赞': 24, '品牌': 24, '标签… |
| `detail.max_age_h` | float | 109/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 918 |
| `detail.n_promo` | int | 150/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 26 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 834 |
| `detail.newest_age_h` | float | 128/300 | 近窗内最新一条的发布龄（小时） | 0.1 |
| `detail.noise` | object | 21/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 1, 'platform_share… |
| `detail.note` | str | 150/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 150/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.065 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '9002010369', 'name': '果粒短… |
| `detail.samples` | array | 150/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5372930703756925', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | 0.945 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | repeater |
| `detail.stale_dropped` | int | 128/300 | 因发布时间超窗被排除的帖数 | 12 |
| `detail.thr` | float | 150/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 同号复读（单账号） |
| `detail.windows_posts` | int | 109/300 | 判定实际用到的近窗帖数 | 918 |
| `detail.anchor.bucket_at` | int | 26/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796481000 |
| `detail.anchor.kind` | str | 44/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | text |
| `detail.anchor.n_posts` | int | 18/300 | kind=text 时该号在本窗口发了多少条。 | 8 |
| `detail.anchor.n_uids` | int | 30/300 | kind=seed 时有多少个号转了这条。 | 2 |
| `detail.anchor.name` | str | 14/300 | kind=text 时该号昵称。 | 果粒短剧 |
| `detail.anchor.names` | array | 4/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | AlphaBii |
| `detail.anchor.overlap` | float | 14/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.945 |
| `detail.anchor.seed` | str | 26/300 | kind=seed 时的原帖 mid。 | 5372879967357849 |
| `detail.anchor.text` | str | 18/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 录取通知书被烧后我用盒饭改写人生-第67集-全县第一的姜满穗拿到大学… |
| `detail.anchor.uid` | str | 14/300 | kind=text 时发这段的号。 | 9002010369 |
| `detail.anchor.uids` | array | 30/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 3807963087 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 3 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1796086800, 'coverag… |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 123/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 109/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 109/300 | 命中帖数 | 3 |
| `detail.bots.n_uids` | int | 109/300 | 涉及的搬运号个数 | 3 |
| `detail.bots.names` | array | 109/300 | 涉及的搬运号昵称（前 5 个） | 包容万物恒河水 |
| `detail.bots.roster` | int | 109/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 109/300 | 命中帖占窗口帖数的比例 | 0.003 |
| `detail.bots.uids` | array | 109/300 | 涉及的搬运号 uid（前 8 个） | 1671109627 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9145217375', 'n': 35, 'f… |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '1750444435', 'name': 'Iam… |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 1 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 174 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 22 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.formations[].coverage` | float | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | LH雅柒 |
| `detail.formations[].posts` | int | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.formations[].score` | float | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.4 |
| `detail.formations[].span_h` | float | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.1 |
| `detail.formations[].tag` | str | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 鹿晗普若绮品牌全球代言人 |
| `detail.formations[].unlabelled` | int | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.kinds.动作` | int | 127/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 26 |
| `detail.kinds.品牌` | int | 117/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 24 |
| `detail.kinds.标签墙` | int | 58/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 117/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 24 |
| `detail.noise.n_raw` | int | 21/300 | 剔除前参与判定的帖数 | 922 |
| `detail.noise.platform_share` | int | 21/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 3 |
| `detail.noise.service_ads` | int | 21/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 1 |
| `detail.noise.share` | float | 21/300 | 剔除后保留比例（keep/n_raw） | 0.996 |
| `detail.repeaters[].name` | str | 109/300 | 昵称。 | 果粒短剧 |
| `detail.repeaters[].overlap` | float | 109/300 | 与其他议题/账号的重合度。 | 0.945 |
| `detail.repeaters[].posts` | int | 109/300 | 这个号在本议题里的帖数。 | 8 |
| `detail.repeaters[].sample` | str | 109/300 | 样例正文。 | 录取通知书被烧后我用盒饭改写人生-第67集-全县第一的姜满穗拿到大学… |
| `detail.repeaters[].score` | float | 109/300 | 可疑分。 | 0.945 |
| `detail.repeaters[].uid` | str | 109/300 | 账号 uid。 | 9002010369 |
| `detail.samples[].mid` | str | 127/300 | 样例帖 mid。 | 5372930703756925 |
| `detail.samples[].score` | int | 127/300 | 该帖抽象分（模型分与词表分取大）。 | 3 |
| `detail.samples[].tags` | array | 127/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:官宣 |
| `detail.samples[].text` | str | 127/300 | 前 80 字。 | 余情可待 不管了不管了我是唯粉我也尖叫我是cp粉我也惊叹我是闵然我也… |
| `detail.batch.dup_groups[].low_n` | int | 4/300 | 同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.dup_groups[].n_posts` | int | 4/300 | 同稿团里的帖数。 | 2 |
| `detail.batch.dup_groups[].n_uids` | int | 4/300 | 同稿团里的账号数。 | 2 |
| `detail.batch.dup_groups[].names` | array | 4/300 | 同稿团里的昵称（前 5 个）。 | AlphaBii |
| `detail.batch.dup_groups[].org_n` | int | 4/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 4/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 4/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 不论颜色，不限发型，玩转的不止是色彩和形态，更是永恒的自我探索和创新… |
| `detail.batch.dup_groups[].uids` | array | 4/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 3807963087 |
| `detail.batch.kinds.low` | int | 30/300 | 粉丝 0~99 的号数。 | 22 |
| `detail.batch.kinds.media` | int | 8/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 30/300 | 其余（粉丝 ≥100 且非机构）。 | 11 |
| `detail.batch.kinds.none` | int | 10/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 7 |
| `detail.batch.near_cases[].bucket_at` | int | 55/300 | near-miss 那个桶的起点（unix 秒）。 | 1796086800 |
| `detail.batch.near_cases[].coverage` | float | 55/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 55/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 55/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 55/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 92/300 | 簇内粉丝中位数。低=小号堆。 | 105 |
| `detail.coordination.clusters[].n` | int | 92/300 | 簇内账号数。 | 35 |
| `detail.coordination.clusters[].names` | array | 92/300 | 簇内账号昵称列表。 | 青山刚昌快完结 |
| `detail.coordination.clusters[].root` | str | 92/300 | 簇的代表账号（社区标签）。 | 9145217375 |
| `detail.coordination.clusters[].seeds` | int | 92/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 92/300 | 簇内账号 uid 列表。 | 1873993551 |
| `detail.coordination.cross[].fans` | int | 60/300 | 跨帖号粉丝数。 | 739 |
| `detail.coordination.cross[].name` | str | 60/300 | 跨帖号昵称。 | Iam木登子 |
| `detail.coordination.cross[].seeds` | int | 60/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 60/300 | 跨帖号 uid。 | 1750444435 |
| `detail.coordination.odd_accounts[].fans` | int | 8/300 | 异常号粉丝数（<100）。 | 14 |
| `detail.coordination.odd_accounts[].name` | str | 8/300 | 异常号昵称。 | McGarry95 |
| `detail.coordination.odd_accounts[].seeds` | int | 8/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 8/300 | 异常号 uid。 | 7439344090 |
| `detail.formations[].labelled.1398613133` | str | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 50/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 50/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 50/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 50/300 | 该同稿团的昵称（前 5 个）。 | 人人爱玉林 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 50/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 50/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 50/300 | 该同稿团的共同正文（前 50 字）。 | 【】11月30日，网友爆料称：广西南宁女子花了59800元找了某公司… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 50/300 | 该同稿团的账号 uid。 | 5693839079 |

## spam.20261207

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 448 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261207 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 3e4d2d54dea25f181a3bb4a661ec7e82f5… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796573811.443583 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-07 00:16:51 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.repeater |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.945, 'alarm': True, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `rejudged` | str | 6/300 | 被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。 | 2026-12-07 12:47:37 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.945 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 同批号转发与本议题无关 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | True |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {'kind': 'text', 'text': '录取通知书被烧后… |
| `detail.anchor_offtopic` | bool | 7/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 5, 'n_uids': 4, 'uids': ['13… |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 22, 'n_nodes': 181, 'c… |
| `detail.dense_thr` | float | 149/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 149/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 24, '零赞': 23, '品牌': 22, '标签… |
| `detail.max_age_h` | float | 124/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 916 |
| `detail.n_promo` | int | 149/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 24 |
| `detail.n_raw` | int | 10/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 97 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 830 |
| `detail.newest_age_h` | float | 140/300 | 近窗内最新一条的发布龄（小时） | 0.2 |
| `detail.noise` | object | 124/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 1, 'platform_share… |
| `detail.note` | str | 149/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 149/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.06 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '9002010369', 'name': '果粒短… |
| `detail.sample_mids` | array | 8/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5372924779299862 |
| `detail.samples` | array | 149/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5373059311863298', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | 0.945 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | repeater |
| `detail.stale_dropped` | int | 140/300 | 因发布时间超窗被排除的帖数 | 9 |
| `detail.thin` | bool | 10/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 149/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 同号复读（单账号） |
| `detail.windows_posts` | int | 124/300 | 判定实际用到的近窗帖数 | 916 |
| `detail.anchor.bucket_at` | int | 22/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796418000 |
| `detail.anchor.kind` | str | 44/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | text |
| `detail.anchor.n_posts` | int | 22/300 | kind=text 时该号在本窗口发了多少条。 | 8 |
| `detail.anchor.n_uids` | int | 25/300 | kind=seed 时有多少个号转了这条。 | 10 |
| `detail.anchor.name` | str | 19/300 | kind=text 时该号昵称。 | 果粒短剧 |
| `detail.anchor.names` | array | 3/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | A呆梨d |
| `detail.anchor.overlap` | float | 19/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.945 |
| `detail.anchor.seed` | str | 22/300 | kind=seed 时的原帖 mid。 | 5372186416120764 |
| `detail.anchor.text` | str | 22/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 录取通知书被烧后我用盒饭改写人生-第67集-全县第一的姜满穗拿到大学… |
| `detail.anchor.uid` | str | 19/300 | kind=text 时发这段的号。 | 9002010369 |
| `detail.anchor.uids` | array | 25/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776926 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 3 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1796086800, 'coverag… |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 128/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 124/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 124/300 | 命中帖数 | 5 |
| `detail.bots.n_uids` | int | 124/300 | 涉及的搬运号个数 | 4 |
| `detail.bots.names` | array | 124/300 | 涉及的搬运号昵称（前 5 个） | 大风评点 |
| `detail.bots.roster` | int | 124/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 124/300 | 命中帖占窗口帖数的比例 | 0.005 |
| `detail.bots.uids` | array | 124/300 | 涉及的搬运号 uid（前 8 个） | 1380043712 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9145217375', 'n': 35, 'f… |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '1750444435', 'name': 'Iam… |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 1 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 181 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 22 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {'1398613133': '职业自媒体'} |
| `detail.formations[].names` | array | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 桂宝贝 |
| `detail.formations[].posts` | int | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.2 |
| `detail.formations[].span_h` | float | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4.5 |
| `detail.formations[].tag` | str | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 苹果糖火了尝鲜顾客发声 |
| `detail.formations[].unlabelled` | int | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 2 |
| `detail.kinds.动作` | int | 135/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 24 |
| `detail.kinds.品牌` | int | 125/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 22 |
| `detail.kinds.标签墙` | int | 42/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 127/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 23 |
| `detail.noise.n_raw` | int | 124/300 | 剔除前参与判定的帖数 | 920 |
| `detail.noise.platform_share` | int | 124/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 3 |
| `detail.noise.service_ads` | int | 124/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 1 |
| `detail.noise.share` | float | 124/300 | 剔除后保留比例（keep/n_raw） | 0.996 |
| `detail.repeaters[].name` | str | 124/300 | 昵称。 | 果粒短剧 |
| `detail.repeaters[].overlap` | float | 124/300 | 与其他议题/账号的重合度。 | 0.945 |
| `detail.repeaters[].posts` | int | 124/300 | 这个号在本议题里的帖数。 | 8 |
| `detail.repeaters[].sample` | str | 124/300 | 样例正文。 | 录取通知书被烧后我用盒饭改写人生-第67集-全县第一的姜满穗拿到大学… |
| `detail.repeaters[].score` | float | 124/300 | 可疑分。 | 0.945 |
| `detail.repeaters[].uid` | str | 124/300 | 账号 uid。 | 9002010369 |
| `detail.samples[].mid` | str | 135/300 | 样例帖 mid。 | 5373059311863298 |
| `detail.samples[].score` | int | 135/300 | 该帖抽象分（模型分与词表分取大）。 | 4 |
| `detail.samples[].tags` | array | 135/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:链接 |
| `detail.samples[].text` | str | 135/300 | 前 80 字。 | 【彩礼做减法 幸福做加法——六安市移风易俗的生动图景】网页链接 |
| `detail.batch.dup_groups[].low_n` | int | 3/300 | 同稿团里低粉/粉丝未知的号数。 | 3 |
| `detail.batch.dup_groups[].n_posts` | int | 3/300 | 同稿团里的帖数。 | 3 |
| `detail.batch.dup_groups[].n_uids` | int | 3/300 | 同稿团里的账号数。 | 3 |
| `detail.batch.dup_groups[].names` | array | 3/300 | 同稿团里的昵称（前 5 个）。 | A呆梨d |
| `detail.batch.dup_groups[].org_n` | int | 3/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 3/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 3/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 恋与制作人我的评分：墙裂推荐！老恋给我越做越好！！！ |
| `detail.batch.dup_groups[].uids` | array | 3/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 6868677555 |
| `detail.batch.kinds.low` | int | 25/300 | 粉丝 0~99 的号数。 | 16 |
| `detail.batch.kinds.media` | int | 7/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 25/300 | 其余（粉丝 ≥100 且非机构）。 | 2 |
| `detail.batch.kinds.none` | int | 8/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 59/300 | near-miss 那个桶的起点（unix 秒）。 | 1796086800 |
| `detail.batch.near_cases[].coverage` | float | 59/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 59/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 59/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 59/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 113/300 | 簇内粉丝中位数。低=小号堆。 | 105 |
| `detail.coordination.clusters[].n` | int | 113/300 | 簇内账号数。 | 35 |
| `detail.coordination.clusters[].names` | array | 113/300 | 簇内账号昵称列表。 | 用户8287581364 |
| `detail.coordination.clusters[].root` | str | 113/300 | 簇的代表账号（社区标签）。 | 9145217375 |
| `detail.coordination.clusters[].seeds` | int | 113/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 113/300 | 簇内账号 uid 列表。 | 8287581364 |
| `detail.coordination.cross[].fans` | int | 50/300 | 跨帖号粉丝数。 | 739 |
| `detail.coordination.cross[].name` | str | 50/300 | 跨帖号昵称。 | Iam木登子 |
| `detail.coordination.cross[].seeds` | int | 50/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 50/300 | 跨帖号 uid。 | 1750444435 |
| `detail.coordination.odd_accounts[].fans` | int | 6/300 | 异常号粉丝数（<100）。 | 7 |
| `detail.coordination.odd_accounts[].name` | str | 6/300 | 异常号昵称。 | 芳心纵火犯陈丽君你住我心里干嘛 |
| `detail.coordination.odd_accounts[].seeds` | int | 6/300 | 它跨了几条原帖转发。 | 4 |
| `detail.coordination.odd_accounts[].uid` | str | 6/300 | 异常号 uid。 | 2778028745 |
| `detail.formations[].labelled.1273590234` | str | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.formations[].labelled.1398613133` | str | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.formations[].labelled.1859661774` | str | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 56/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 56/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 56/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 56/300 | 该同稿团的昵称（前 5 个）。 | 人人爱玉林 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 56/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 56/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 56/300 | 该同稿团的共同正文（前 50 字）。 | 【】11月30日，网友爆料称：广西南宁女子花了59800元找了某公司… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 56/300 | 该同稿团的账号 uid。 | 5693839079 |

## spam.20261208

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 410 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261208 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | d862200f86e9963e664352232e4f4f0bbe… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796661364.6662362 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-08 00:36:04 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.154, 'alarm': False, '… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全职妈妈 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.154 |
| `topic` | str | 300/300 | 议题名。 | 全职妈妈 |
| `verdict` | str | 300/300 | 结论文字。 | 痕迹很弱 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 6/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 0, 'n_uids': 0, 'uids': [], … |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 2, 'n_nodes': 20, 'clu… |
| `detail.dense_thr` | float | 143/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 143/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 12, '品牌': 11, '零赞': 11} |
| `detail.max_age_h` | float | 110/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 99 |
| `detail.n_promo` | int | 143/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 12 |
| `detail.n_raw` | int | 12/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 13 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 90 |
| `detail.newest_age_h` | float | 138/300 | 近窗内最新一条的发布龄（小时） | 0.4 |
| `detail.noise` | object | 110/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 143/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 143/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.03 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '8486422380', 'name': '夏暮剧… |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5373644206511569 |
| `detail.samples` | array | 143/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5371805311439427', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | 0.154 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 138/300 | 因发布时间超窗被排除的帖数 | 19 |
| `detail.thin` | bool | 12/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 143/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 痕迹很弱 |
| `detail.windows_posts` | int | 110/300 | 判定实际用到的近窗帖数 | 99 |
| `detail.anchor.bucket_at` | int | 34/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796481000 |
| `detail.anchor.kind` | str | 51/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | text |
| `detail.anchor.n_posts` | int | 17/300 | kind=text 时该号在本窗口发了多少条。 | 63 |
| `detail.anchor.n_uids` | int | 37/300 | kind=seed 时有多少个号转了这条。 | 19 |
| `detail.anchor.name` | str | 14/300 | kind=text 时该号昵称。 | 琦琦分享 |
| `detail.anchor.names` | array | 3/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 用户8328399233 |
| `detail.anchor.overlap` | float | 14/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 34/300 | kind=seed 时的原帖 mid。 | 5372879967357849 |
| `detail.anchor.text` | str | 17/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | unifree洗脸巾来啦 护舒宝和自由点 她研社卫生巾还有苏菲 洁婷… |
| `detail.anchor.uid` | str | 14/300 | kind=text 时发这段的号。 | 6058093315 |
| `detail.anchor.uids` | array | 37/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7295517126 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 115/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 110/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 110/300 | 命中帖数 | 0 |
| `detail.bots.n_uids` | int | 110/300 | 涉及的搬运号个数 | 0 |
| `detail.bots.names` | array | 110/300 | 涉及的搬运号昵称（前 5 个） |  |
| `detail.bots.roster` | int | 110/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 110/300 | 命中帖占窗口帖数的比例 | 0.0 |
| `detail.bots.uids` | array | 110/300 | 涉及的搬运号 uid（前 8 个） |  |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '8015182028', 'n': 14, 'f… |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 20 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 2 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {'1398613133': '职业自媒体'} |
| `detail.formations[].names` | array | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 桂宝贝 |
| `detail.formations[].posts` | int | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.2 |
| `detail.formations[].span_h` | float | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4.5 |
| `detail.formations[].tag` | str | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 苹果糖火了尝鲜顾客发声 |
| `detail.formations[].unlabelled` | int | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 2 |
| `detail.kinds.动作` | int | 127/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 12 |
| `detail.kinds.品牌` | int | 117/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 11 |
| `detail.kinds.标签墙` | int | 47/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 5 |
| `detail.kinds.零赞` | int | 109/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 11 |
| `detail.noise.n_raw` | int | 110/300 | 剔除前参与判定的帖数 | 99 |
| `detail.noise.platform_share` | int | 110/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 110/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 110/300 | 剔除后保留比例（keep/n_raw） | 1.0 |
| `detail.repeaters[].name` | str | 110/300 | 昵称。 | 夏暮剧场 |
| `detail.repeaters[].overlap` | float | 110/300 | 与其他议题/账号的重合度。 | 0.922 |
| `detail.repeaters[].posts` | int | 110/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 110/300 | 样例正文。 | 九块九卖我别墅我让前夫净身出户-第50集-全职妈妈沈见微遭丈夫算计婚… |
| `detail.repeaters[].score` | float | 110/300 | 可疑分。 | 0.154 |
| `detail.repeaters[].uid` | str | 110/300 | 账号 uid。 | 8486422380 |
| `detail.samples[].mid` | str | 127/300 | 样例帖 mid。 | 5371805311439427 |
| `detail.samples[].score` | int | 127/300 | 该帖抽象分（模型分与词表分取大）。 | 4 |
| `detail.samples[].tags` | array | 127/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:下单 |
| `detail.samples[].text` | str | 127/300 | 前 80 字。 | #东风日产NX7价格夯爆了##宋茜发布东风日产NX7价格11.99万… |
| `detail.batch.dup_groups[].low_n` | int | 3/300 | 同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.dup_groups[].n_posts` | int | 3/300 | 同稿团里的帖数。 | 2 |
| `detail.batch.dup_groups[].n_uids` | int | 3/300 | 同稿团里的账号数。 | 2 |
| `detail.batch.dup_groups[].names` | array | 3/300 | 同稿团里的昵称（前 5 个）。 | 用户8328399233 |
| `detail.batch.dup_groups[].org_n` | int | 3/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 3/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 3/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 《《今天是太阳雨》第24集：陈砚周向郑雨求婚，约定相守一生》《今天是… |
| `detail.batch.dup_groups[].uids` | array | 3/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 6058062718 |
| `detail.batch.kinds.low` | int | 37/300 | 粉丝 0~99 的号数。 | 8 |
| `detail.batch.kinds.media` | int | 18/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 37/300 | 其余（粉丝 ≥100 且非机构）。 | 30 |
| `detail.batch.kinds.none` | int | 18/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 46/300 | near-miss 那个桶的起点（unix 秒）。 | 1796185800 |
| `detail.batch.near_cases[].coverage` | float | 46/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 46/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 46/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 46/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 98/300 | 簇内粉丝中位数。低=小号堆。 | 186 |
| `detail.coordination.clusters[].n` | int | 98/300 | 簇内账号数。 | 14 |
| `detail.coordination.clusters[].names` | array | 98/300 | 簇内账号昵称列表。 | 厚朴GORDON |
| `detail.coordination.clusters[].root` | str | 98/300 | 簇的代表账号（社区标签）。 | 8015182028 |
| `detail.coordination.clusters[].seeds` | int | 98/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 98/300 | 簇内账号 uid 列表。 | 1698152823 |
| `detail.coordination.cross[].fans` | int | 49/300 | 跨帖号粉丝数。 | 5 |
| `detail.coordination.cross[].name` | str | 49/300 | 跨帖号昵称。 | 一猫条A |
| `detail.coordination.cross[].seeds` | int | 49/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 49/300 | 跨帖号 uid。 | 6306507688 |
| `detail.coordination.odd_accounts[].fans` | int | 12/300 | 异常号粉丝数（<100）。 | 7 |
| `detail.coordination.odd_accounts[].name` | str | 12/300 | 异常号昵称。 | TangoLoong |
| `detail.coordination.odd_accounts[].seeds` | int | 12/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 12/300 | 异常号 uid。 | 3889399984 |
| `detail.formations[].labelled.1398613133` | str | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 46/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 46/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 46/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 46/300 | 该同稿团的昵称（前 5 个）。 | 安利菌 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 46/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 46/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 46/300 | 该同稿团的共同正文（前 50 字）。 | 【午间好物合集】放在这啦看看有啥漏掉的好物没！网页链接【💰38左右】… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 46/300 | 该同稿团的账号 uid。 | 6591117971 |

## spam.20261209

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 402 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261209 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 553d07e4c3b3de03bf5fa9fb214c66b083… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796745653.6735117 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-09 00:00:53 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.move |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.945, 'alarm': True, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.945 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 同步行为·搬运（同一底稿跨号分发） |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | True |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {'kind': 'seed', 'seed': '53732299… |
| `detail.anchor_offtopic` | bool | 9/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': True, 'hit_by': 'uid_segme… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 6, 'n_uids': 5, 'uids': ['12… |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 59, 'n_nodes': 560, 'c… |
| `detail.dense_thr` | float | 146/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 146/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 1, '零赞': 1} |
| `detail.max_age_h` | float | 109/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 1335 |
| `detail.n_promo` | int | 146/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 1 |
| `detail.n_raw` | int | 24/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 15 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 1171 |
| `detail.newest_age_h` | float | 123/300 | 近窗内最新一条的发布龄（小时） | 0.3 |
| `detail.noise` | object | 109/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 146/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 146/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.003 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '9002010369', 'name': '果粒短… |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5373521123609542 |
| `detail.samples` | array | 146/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5373725329588461', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | 0.945 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | repeater |
| `detail.stale_dropped` | int | 123/300 | 因发布时间超窗被排除的帖数 | 13 |
| `detail.thin` | bool | 24/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 146/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 同步行为·搬运（同一底稿跨号分发） |
| `detail.windows_posts` | int | 109/300 | 判定实际用到的近窗帖数 | 1335 |
| `detail.anchor.bucket_at` | int | 41/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796614200 |
| `detail.anchor.kind` | str | 51/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 10/300 | kind=text 时该号在本窗口发了多少条。 | 19 |
| `detail.anchor.n_uids` | int | 42/300 | kind=seed 时有多少个号转了这条。 | 12 |
| `detail.anchor.name` | str | 9/300 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.names` | array | 1/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 小丑面具i508 |
| `detail.anchor.overlap` | float | 9/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.868 |
| `detail.anchor.seed` | str | 41/300 | kind=seed 时的原帖 mid。 | 5373229947946225 |
| `detail.anchor.text` | str | 10/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | p 那个说我话的是人吗？还是不是人？给我惹事生非，用不着你瞎说 你他… |
| `detail.anchor.uid` | str | 9/300 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 42/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776796 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 | 天外飞仙Han |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 | 7879776796 |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 1796614200 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.632 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | True |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 | uid_segment |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {'low': 16, 'mid': 3} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 1 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 2 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1796283000, 'coverag… |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 | [7879776796, 7879923448, 12] |
| `detail.batch.span_h` | NoneType\|float | 109/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； | 0.18 |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 同步行为·批次（同批号在短窗口齐发） |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 109/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 109/300 | 命中帖数 | 6 |
| `detail.bots.n_uids` | int | 109/300 | 涉及的搬运号个数 | 5 |
| `detail.bots.names` | array | 109/300 | 涉及的搬运号昵称（前 5 个） | 北京张胖子 |
| `detail.bots.roster` | int | 109/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 109/300 | 命中帖占窗口帖数的比例 | 0.004 |
| `detail.bots.uids` | array | 109/300 | 涉及的搬运号 uid（前 8 个） | 1285655147 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9145217375', 'n': 42, 'f… |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '7577717703', 'name': '祈祷非… |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 3 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 27 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 560 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 59 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 | {'uid': '5666494968', 'name': 'FJg… |
| `detail.formations[].accounts` | int | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {'1398613133': '职业自媒体'} |
| `detail.formations[].names` | array | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 桂宝贝 |
| `detail.formations[].posts` | int | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.2 |
| `detail.formations[].span_h` | float | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4.5 |
| `detail.formations[].tag` | str | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 苹果糖火了尝鲜顾客发声 |
| `detail.formations[].unlabelled` | int | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 2 |
| `detail.kinds.动作` | int | 137/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.品牌` | int | 127/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 3 |
| `detail.kinds.标签墙` | int | 39/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 129/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.noise.n_raw` | int | 109/300 | 剔除前参与判定的帖数 | 1337 |
| `detail.noise.platform_share` | int | 109/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 2 |
| `detail.noise.service_ads` | int | 109/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 109/300 | 剔除后保留比例（keep/n_raw） | 0.999 |
| `detail.repeaters[].name` | str | 109/300 | 昵称。 | 果粒短剧 |
| `detail.repeaters[].overlap` | float | 109/300 | 与其他议题/账号的重合度。 | 0.945 |
| `detail.repeaters[].posts` | int | 109/300 | 这个号在本议题里的帖数。 | 8 |
| `detail.repeaters[].sample` | str | 109/300 | 样例正文。 | 录取通知书被烧后我用盒饭改写人生-第67集-全县第一的姜满穗拿到大学… |
| `detail.repeaters[].score` | float | 109/300 | 可疑分。 | 0.945 |
| `detail.repeaters[].uid` | str | 109/300 | 账号 uid。 | 9002010369 |
| `detail.samples[].mid` | str | 137/300 | 样例帖 mid。 | 5373725329588461 |
| `detail.samples[].score` | int | 137/300 | 该帖抽象分（模型分与词表分取大）。 | 3 |
| `detail.samples[].tags` | array | 137/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:买一送一 |
| `detail.samples[].text` | str | 137/300 | 前 80 字。 | 吓到我了。 有人说: 你们那些A8A9的老板们啊。千万要出来结婚啊。… |
| `detail.batch.dup_groups[].low_n` | int | 1/300 | 同稿团里低粉/粉丝未知的号数。 | 4 |
| `detail.batch.dup_groups[].n_posts` | int | 1/300 | 同稿团里的帖数。 | 4 |
| `detail.batch.dup_groups[].n_uids` | int | 1/300 | 同稿团里的账号数。 | 4 |
| `detail.batch.dup_groups[].names` | array | 1/300 | 同稿团里的昵称（前 5 个）。 | 小丑面具i508 |
| `detail.batch.dup_groups[].org_n` | int | 1/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 1/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 1/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 阴阳师手游#阴阳师手游星曜风雅士！樱花树荫下，纵然萍水初相逢，亦非陌… |
| `detail.batch.dup_groups[].uids` | array | 1/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 5555282009 |
| `detail.batch.kinds.low` | int | 42/300 | 粉丝 0~99 的号数。 | 16 |
| `detail.batch.kinds.media` | int | 21/300 | 官方/机构号个数（verified 或名字像媒体）。 | 2 |
| `detail.batch.kinds.mid` | int | 42/300 | 其余（粉丝 ≥100 且非机构）。 | 3 |
| `detail.batch.kinds.none` | int | 22/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 58/300 | near-miss 那个桶的起点（unix 秒）。 | 1796283000 |
| `detail.batch.near_cases[].coverage` | float | 58/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 58/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 58/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 58/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 95/300 | 簇内粉丝中位数。低=小号堆。 | 125 |
| `detail.coordination.clusters[].n` | int | 95/300 | 簇内账号数。 | 42 |
| `detail.coordination.clusters[].names` | array | 95/300 | 簇内账号昵称列表。 | 温哥华汉堡 |
| `detail.coordination.clusters[].root` | str | 95/300 | 簇的代表账号（社区标签）。 | 9145217375 |
| `detail.coordination.clusters[].seeds` | int | 95/300 | 这簇共同转过的原帖条数。 | 4 |
| `detail.coordination.clusters[].uids` | array | 95/300 | 簇内账号 uid 列表。 | 6341089866 |
| `detail.coordination.cross[].fans` | int | 55/300 | 跨帖号粉丝数。 | 250 |
| `detail.coordination.cross[].name` | str | 55/300 | 跨帖号昵称。 | 祈祷非吾辈手段 |
| `detail.coordination.cross[].seeds` | int | 55/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 4 |
| `detail.coordination.cross[].uid` | str | 55/300 | 跨帖号 uid。 | 7577717703 |
| `detail.coordination.odd_accounts[].fans` | int | 23/300 | 异常号粉丝数（<100）。 | 7 |
| `detail.coordination.odd_accounts[].name` | str | 23/300 | 异常号昵称。 | FJgGSAGM |
| `detail.coordination.odd_accounts[].seeds` | int | 23/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 23/300 | 异常号 uid。 | 5666494968 |
| `detail.formations[].labelled.1398613133` | str | 9/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 57/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 57/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 57/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 57/300 | 该同稿团的昵称（前 5 个）。 | sven_shi |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 57/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 57/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 57/300 | 该同稿团的共同正文（前 50 字）。 | 今天热搜第一的也是把核心难点藏起来了。事情本身比较简单，男女双方订婚… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 57/300 | 该同稿团的账号 uid。 | 2382064902 |

## spam.20261210

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 286 条，抽样 286 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 286/286 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261210 |
| `_key` | str | 286/286 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 78c835b289d54baf383a07eec93e316069… |
| `at` | float | 286/286 | 写入时刻 unix 时间戳。 | 1796840971.4231217 |
| `at_iso` | str | 286/286 | 写入时刻可读形式。 | 2026-12-10 02:29:31 |
| `code` | str | 286/286 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 286/286 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'alarm': False, 'si… |
| `hit` | bool | 286/286 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 286/286 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全职妈妈 |
| `module` | str | 286/286 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 286/286 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 286/286 | 议题名。 | 全职妈妈 |
| `verdict` | str | 286/286 | 结论文字。 | 无阵型 |
| `when_iso` | str | 286/286 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 286/286 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 143/286 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 143/286 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 7/286 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 143/286 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 143/286 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 0, 'n_uids': 0, 'uids': [], … |
| `detail.coordination` | object | 143/286 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 2, 'n_nodes': 16, 'clu… |
| `detail.dense_thr` | float | 140/286 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 143/286 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 140/286 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 11, '品牌': 10, '零赞': 10} |
| `detail.max_age_h` | float | 102/286 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 143/286 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 143/286 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 143/286 | 窗口内帖数。 | 108 |
| `detail.n_promo` | int | 140/286 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 11 |
| `detail.n_raw` | int | 22/286 | 剔商业服务广告前的原始样本帖数（noise 段用） | 8 |
| `detail.n_uids` | int | 143/286 | 窗口内账号数。 | 100 |
| `detail.newest_age_h` | float | 116/286 | 近窗内最新一条的发布龄（小时） | 5.4 |
| `detail.noise` | object | 102/286 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 140/286 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 140/286 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.028 |
| `detail.repeaters` | array | 143/286 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '2704592785', 'name': '刘笑笑… |
| `detail.sample_mids` | array | 143/286 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5374321518184497 |
| `detail.samples` | array | 140/286 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5371805311439427', 'score… |
| `detail.score` | float | 143/286 | 该判据的分数。 | 0.0 |
| `detail.signals` | array | 143/286 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 116/286 | 因发布时间超窗被排除的帖数 | 4 |
| `detail.thin` | bool | 22/286 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 140/286 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 143/286 | 结论文字。 | 无阵型 |
| `detail.windows_posts` | int | 102/286 | 判定实际用到的近窗帖数 | 108 |
| `detail.anchor.bucket_at` | int | 43/286 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796756400 |
| `detail.anchor.kind` | str | 50/286 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 7/286 | kind=text 时该号在本窗口发了多少条。 | 14 |
| `detail.anchor.n_uids` | int | 43/286 | kind=seed 时有多少个号转了这条。 | 12 |
| `detail.anchor.name` | str | 7/286 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.overlap` | float | 7/286 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 43/286 | kind=seed 时的原帖 mid。 | 5373922494646910 |
| `detail.anchor.text` | str | 7/286 | kind=text 时被复读的那段正文（剥过 `//@`）。 | p 那个说我话的是人吗？还是不是人？给我惹事生非，用不着你瞎说 你他… |
| `detail.anchor.uid` | str | 7/286 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 43/286 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776804 |
| `detail.batch.batch_names` | array | 143/286 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 143/286 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 143/286 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 143/286 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 143/286 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 143/286 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 143/286 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 143/286 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 143/286 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 143/286 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 143/286 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 143/286 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 143/286 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 143/286 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 143/286 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 143/286 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 100/286 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 143/286 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 143/286 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 143/286 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 143/286 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 102/286 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 102/286 | 命中帖数 | 0 |
| `detail.bots.n_uids` | int | 102/286 | 涉及的搬运号个数 | 0 |
| `detail.bots.names` | array | 102/286 | 涉及的搬运号昵称（前 5 个） |  |
| `detail.bots.roster` | int | 102/286 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 102/286 | 命中帖占窗口帖数的比例 | 0.0 |
| `detail.bots.uids` | array | 102/286 | 涉及的搬运号 uid（前 8 个） |  |
| `detail.coordination.clusters` | array | 143/286 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 |  |
| `detail.coordination.cross` | array | 143/286 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 143/286 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 143/286 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 143/286 | 参与共转图的账号数。 | 16 |
| `detail.coordination.n_seeds` | int | 143/286 | 图里用到的原帖（seed）数。 | 2 |
| `detail.coordination.odd_accounts` | array | 143/286 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {'1398613133': '职业自媒体'} |
| `detail.formations[].names` | array | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 桂宝贝 |
| `detail.formations[].posts` | int | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.2 |
| `detail.formations[].span_h` | float | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4.5 |
| `detail.formations[].tag` | str | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 苹果糖火了尝鲜顾客发声 |
| `detail.formations[].unlabelled` | int | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 2 |
| `detail.kinds.动作` | int | 128/286 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 11 |
| `detail.kinds.品牌` | int | 120/286 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 10 |
| `detail.kinds.标签墙` | int | 36/286 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 4 |
| `detail.kinds.零赞` | int | 119/286 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 10 |
| `detail.noise.n_raw` | int | 102/286 | 剔除前参与判定的帖数 | 108 |
| `detail.noise.platform_share` | int | 102/286 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 102/286 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 102/286 | 剔除后保留比例（keep/n_raw） | 1.0 |
| `detail.repeaters[].name` | str | 102/286 | 昵称。 | 刘笑笑_生命教练_家庭关系讲师 |
| `detail.repeaters[].overlap` | float | 102/286 | 与其他议题/账号的重合度。 | 0.046 |
| `detail.repeaters[].posts` | int | 102/286 | 这个号在本议题里的帖数。 | 3 |
| `detail.repeaters[].sample` | str | 102/286 | 样例正文。 | #感恩日记##三十六万遍感恩的奇迹##全职妈妈#   2026/12… |
| `detail.repeaters[].score` | float | 102/286 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 102/286 | 账号 uid。 | 2704592785 |
| `detail.samples[].mid` | str | 128/286 | 样例帖 mid。 | 5371805311439427 |
| `detail.samples[].score` | int | 128/286 | 该帖抽象分（模型分与词表分取大）。 | 4 |
| `detail.samples[].tags` | array | 128/286 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:下单 |
| `detail.samples[].text` | str | 128/286 | 前 80 字。 | #东风日产NX7价格夯爆了##宋茜发布东风日产NX7价格11.99万… |
| `detail.batch.kinds.low` | int | 43/286 | 粉丝 0~99 的号数。 | 26 |
| `detail.batch.kinds.media` | int | 25/286 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 43/286 | 其余（粉丝 ≥100 且非机构）。 | 1 |
| `detail.batch.kinds.none` | int | 25/286 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 54/286 | near-miss 那个桶的起点（unix 秒）。 | 1796346000 |
| `detail.batch.near_cases[].coverage` | float | 54/286 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 54/286 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 54/286 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 54/286 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 86/286 | 簇内粉丝中位数。低=小号堆。 | 30 |
| `detail.coordination.clusters[].n` | int | 86/286 | 簇内账号数。 | 21 |
| `detail.coordination.clusters[].names` | array | 86/286 | 簇内账号昵称列表。 | 一只素su |
| `detail.coordination.clusters[].root` | str | 86/286 | 簇的代表账号（社区标签）。 | 9171137296 |
| `detail.coordination.clusters[].seeds` | int | 86/286 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 86/286 | 簇内账号 uid 列表。 | 5172223375 |
| `detail.coordination.cross[].fans` | int | 54/286 | 跨帖号粉丝数。 | 5 |
| `detail.coordination.cross[].name` | str | 54/286 | 跨帖号昵称。 | 一猫条A |
| `detail.coordination.cross[].seeds` | int | 54/286 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 54/286 | 跨帖号 uid。 | 6306507688 |
| `detail.coordination.odd_accounts[].fans` | int | 23/286 | 异常号粉丝数（<100）。 | 8 |
| `detail.coordination.odd_accounts[].name` | str | 23/286 | 异常号昵称。 | 城际川越 |
| `detail.coordination.odd_accounts[].seeds` | int | 23/286 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 23/286 | 异常号 uid。 | 7832540074 |
| `detail.formations[].labelled.1398613133` | str | 7/286 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 49/286 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 49/286 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 49/286 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 49/286 | 该同稿团的昵称（前 5 个）。 | 自醉自演70523 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 49/286 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 49/286 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 49/286 | 该同稿团的共同正文（前 50 字）。 | 淘淘氧棉卫生巾7.312月份补贴：网页链接补贴加码：网页链接【任选7… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 49/286 | 该同稿团的账号 uid。 | 1430797637 |

## spam.20261211

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 522 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261211 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 8ed86479aba8692a17838478be6086a236… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1796919650.3898702 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-11 00:20:50 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.stale |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': -1.0, 'alarm': False, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | -1.0 |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `verdict` | str | 300/300 | 结论文字。 | 证据过期：最近的帖在 35627 小时前（上限 168 小时），近窗… |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 7/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {} |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 0, 'n_nodes': 0, 'clus… |
| `detail.dense_thr` | float | 146/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 146/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 1, '零赞': 1} |
| `detail.max_age_h` | float | 85/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 155 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 0 |
| `detail.n_promo` | int | 146/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 1 |
| `detail.n_raw` | int | 37/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 13 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 0 |
| `detail.newest_age_h` | float | 106/300 | 近窗内最新一条的发布龄（小时） | 35627.3 |
| `detail.noise` | object | 85/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 146/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 146/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.006 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 |  |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 4836778459006687 |
| `detail.samples` | array | 146/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '4843623189839932', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | -1.0 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 106/300 | 因发布时间超窗被排除的帖数 | 11 |
| `detail.thin` | bool | 37/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 146/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 证据过期：最近的帖在 35627 小时前（上限 168 小时），近窗… |
| `detail.windows_posts` | int | 85/300 | 判定实际用到的近窗帖数 | 1020 |
| `detail.anchor.bucket_at` | int | 34/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796418000 |
| `detail.anchor.kind` | str | 41/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 7/300 | kind=text 时该号在本窗口发了多少条。 | 7 |
| `detail.anchor.n_uids` | int | 34/300 | kind=seed 时有多少个号转了这条。 | 10 |
| `detail.anchor.name` | str | 7/300 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.overlap` | float | 7/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 34/300 | kind=seed 时的原帖 mid。 | 5372186416120764 |
| `detail.anchor.text` | str | 7/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | p 那个说我话的是人吗？还是不是人？给我惹事生非，用不着你瞎说 你他… |
| `detail.anchor.uid` | str | 7/300 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 34/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776926 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 116/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 |  |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 85/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 85/300 | 命中帖数 | 8 |
| `detail.bots.n_uids` | int | 85/300 | 涉及的搬运号个数 | 6 |
| `detail.bots.names` | array | 85/300 | 涉及的搬运号昵称（前 5 个） | 包容万物恒河水 |
| `detail.bots.roster` | int | 85/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 85/300 | 命中帖占窗口帖数的比例 | 0.008 |
| `detail.bots.uids` | array | 85/300 | 涉及的搬运号 uid（前 8 个） | 1671109627 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 |  |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 0 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 0 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].coverage` | float | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {'1398613133': '职业自媒体'} |
| `detail.formations[].names` | array | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 桂宝贝 |
| `detail.formations[].posts` | int | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 3 |
| `detail.formations[].score` | float | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.2 |
| `detail.formations[].span_h` | float | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4.5 |
| `detail.formations[].tag` | str | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 苹果糖火了尝鲜顾客发声 |
| `detail.formations[].unlabelled` | int | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 2 |
| `detail.kinds.动作` | int | 116/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.品牌` | int | 109/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 9 |
| `detail.kinds.标签墙` | int | 31/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 104/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.noise.n_raw` | int | 85/300 | 剔除前参与判定的帖数 | 1020 |
| `detail.noise.platform_share` | int | 85/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 85/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 85/300 | 剔除后保留比例（keep/n_raw） | 1.0 |
| `detail.repeaters[].name` | str | 85/300 | 昵称。 | 老鲸没睡醒 |
| `detail.repeaters[].overlap` | float | 85/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 85/300 | 这个号在本议题里的帖数。 | 4 |
| `detail.repeaters[].sample` | str | 85/300 | 样例正文。 | 小狗碎话 留学生回国无社交偏爱bbw 希望你物质一点满眼都是钱 |
| `detail.repeaters[].score` | float | 85/300 | 可疑分。 | 0.5 |
| `detail.repeaters[].uid` | str | 85/300 | 账号 uid。 | 6498976026 |
| `detail.samples[].mid` | str | 116/300 | 样例帖 mid。 | 4843623189839932 |
| `detail.samples[].score` | int | 116/300 | 该帖抽象分（模型分与词表分取大）。 | 3 |
| `detail.samples[].tags` | array | 116/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:限量 |
| `detail.samples[].text` | str | 116/300 | 前 80 字。 | 好起来了，初中拳师，前途不可限量啊//@锦江老师的真爱粉:回复@静趣… |
| `detail.batch.kinds.low` | int | 34/300 | 粉丝 0~99 的号数。 | 16 |
| `detail.batch.kinds.media` | int | 16/300 | 官方/机构号个数（verified 或名字像媒体）。 | 2 |
| `detail.batch.kinds.mid` | int | 34/300 | 其余（粉丝 ≥100 且非机构）。 | 2 |
| `detail.batch.kinds.none` | int | 16/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 44/300 | near-miss 那个桶的起点（unix 秒）。 | 1796380200 |
| `detail.batch.near_cases[].coverage` | float | 44/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 44/300 | 该桶的跨号同稿账号数。 | 0 |
| `detail.batch.near_cases[].dup_groups` | array | 44/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 |  |
| `detail.batch.near_cases[].strength` | float | 44/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 72/300 | 簇内粉丝中位数。低=小号堆。 | 420 |
| `detail.coordination.clusters[].n` | int | 72/300 | 簇内账号数。 | 21 |
| `detail.coordination.clusters[].names` | array | 72/300 | 簇内账号昵称列表。 | 小海棠兮嘻 |
| `detail.coordination.clusters[].root` | str | 72/300 | 簇的代表账号（社区标签）。 | 9086088305 |
| `detail.coordination.clusters[].seeds` | int | 72/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 72/300 | 簇内账号 uid 列表。 | 7820832939 |
| `detail.coordination.cross[].fans` | int | 43/300 | 跨帖号粉丝数。 | 29 |
| `detail.coordination.cross[].name` | str | 43/300 | 跨帖号昵称。 | 芒绒凤梨爻 |
| `detail.coordination.cross[].seeds` | int | 43/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 43/300 | 跨帖号 uid。 | 5967114976 |
| `detail.coordination.odd_accounts[].fans` | int | 18/300 | 异常号粉丝数（<100）。 | 3 |
| `detail.coordination.odd_accounts[].name` | str | 18/300 | 异常号昵称。 | 宽门不进 |
| `detail.coordination.odd_accounts[].seeds` | int | 18/300 | 它跨了几条原帖转发。 | 4 |
| `detail.coordination.odd_accounts[].uid` | str | 18/300 | 异常号 uid。 | 4026985690 |
| `detail.formations[].labelled.1398613133` | str | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 职业自媒体 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 35/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 35/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 35/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 35/300 | 该同稿团的昵称（前 5 个）。 | 一起唱歌666 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 35/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 35/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 35/300 | 该同稿团的共同正文（前 50 字）。 | 小微企业的定位什么？小微企业是1998年后，随着果企大下冈形成的。下… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 35/300 | 该同稿团的账号 uid。 | 1565668374 |

## spam.20261212

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 634 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261212 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | ec9a991e2e9636a86361a3ab705ae647b1… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797004946.0133789 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-12 00:02:26 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.stale |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': -1.0, 'alarm': False, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | -1.0 |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `verdict` | str | 300/300 | 结论文字。 | 证据过期：最近的帖在 35651 小时前（上限 168 小时），近窗… |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 6/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {} |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 0, 'n_nodes': 0, 'clus… |
| `detail.dense_thr` | float | 144/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 144/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 1, '零赞': 1} |
| `detail.max_age_h` | float | 93/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 155 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 0 |
| `detail.n_promo` | int | 144/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 1 |
| `detail.n_raw` | int | 34/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 2 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 0 |
| `detail.newest_age_h` | float | 114/300 | 近窗内最新一条的发布龄（小时） | 35651.0 |
| `detail.noise` | object | 93/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 144/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 144/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.006 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 |  |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 4836778459006687 |
| `detail.samples` | array | 144/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '4843623189839932', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | -1.0 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 114/300 | 因发布时间超窗被排除的帖数 | 11 |
| `detail.thin` | bool | 34/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 144/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 证据过期：最近的帖在 35651 小时前（上限 168 小时），近窗… |
| `detail.windows_posts` | int | 93/300 | 判定实际用到的近窗帖数 | 953 |
| `detail.anchor.bucket_at` | int | 32/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796837400 |
| `detail.anchor.kind` | str | 40/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 8/300 | kind=text 时该号在本窗口发了多少条。 | 7 |
| `detail.anchor.n_uids` | int | 34/300 | kind=seed 时有多少个号转了这条。 | 4 |
| `detail.anchor.name` | str | 6/300 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.names` | array | 2/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 雷军 |
| `detail.anchor.overlap` | float | 6/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 32/300 | kind=seed 时的原帖 mid。 | 5374254558478406 |
| `detail.anchor.text` | str | 8/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | p 那个说我话的是人吗？还是不是人？给我惹事生非，用不着你瞎说 你他… |
| `detail.anchor.uid` | str | 6/300 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 34/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776934 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 118/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 |  |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 93/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 93/300 | 命中帖数 | 8 |
| `detail.bots.n_uids` | int | 93/300 | 涉及的搬运号个数 | 6 |
| `detail.bots.names` | array | 93/300 | 涉及的搬运号昵称（前 5 个） | 包容万物恒河水 |
| `detail.bots.roster` | int | 93/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 93/300 | 命中帖占窗口帖数的比例 | 0.008 |
| `detail.bots.uids` | array | 93/300 | 涉及的搬运号 uid（前 8 个） | 1671109627 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 |  |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 0 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 0 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.kinds.动作` | int | 125/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.品牌` | int | 117/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 10 |
| `detail.kinds.标签墙` | int | 37/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 115/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.noise.n_raw` | int | 93/300 | 剔除前参与判定的帖数 | 953 |
| `detail.noise.platform_share` | int | 93/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 93/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 93/300 | 剔除后保留比例（keep/n_raw） | 1.0 |
| `detail.repeaters[].name` | str | 93/300 | 昵称。 | 老鲸没睡醒 |
| `detail.repeaters[].overlap` | float | 93/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 93/300 | 这个号在本议题里的帖数。 | 3 |
| `detail.repeaters[].sample` | str | 93/300 | 样例正文。 | 小狗碎话 留学生回国无社交偏爱bbw 希望你物质一点满眼都是钱 |
| `detail.repeaters[].score` | float | 93/300 | 可疑分。 | 0.333 |
| `detail.repeaters[].uid` | str | 93/300 | 账号 uid。 | 6498976026 |
| `detail.samples[].mid` | str | 125/300 | 样例帖 mid。 | 4843623189839932 |
| `detail.samples[].score` | int | 125/300 | 该帖抽象分（模型分与词表分取大）。 | 3 |
| `detail.samples[].tags` | array | 125/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:限量 |
| `detail.samples[].text` | str | 125/300 | 前 80 字。 | 好起来了，初中拳师，前途不可限量啊//@锦江老师的真爱粉:回复@静趣… |
| `detail.batch.dup_groups[].low_n` | int | 2/300 | 同稿团里低粉/粉丝未知的号数。 | 3 |
| `detail.batch.dup_groups[].n_posts` | int | 2/300 | 同稿团里的帖数。 | 3 |
| `detail.batch.dup_groups[].n_uids` | int | 2/300 | 同稿团里的账号数。 | 3 |
| `detail.batch.dup_groups[].names` | array | 2/300 | 同稿团里的昵称（前 5 个）。 | 雷军 |
| `detail.batch.dup_groups[].org_n` | int | 2/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 2/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 2/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 适合长途旅行的跑车级SUV，YU7GT，特别帅！ |
| `detail.batch.dup_groups[].uids` | array | 2/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 1749127163 |
| `detail.batch.kinds.low` | int | 34/300 | 粉丝 0~99 的号数。 | 11 |
| `detail.batch.kinds.media` | int | 20/300 | 官方/机构号个数（verified 或名字像媒体）。 | 2 |
| `detail.batch.kinds.mid` | int | 34/300 | 其余（粉丝 ≥100 且非机构）。 | 8 |
| `detail.batch.kinds.none` | int | 20/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 42/300 | near-miss 那个桶的起点（unix 秒）。 | 1796466600 |
| `detail.batch.near_cases[].coverage` | float | 42/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 42/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 42/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 42/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.333 |
| `detail.coordination.clusters[].fans_median` | int | 85/300 | 簇内粉丝中位数。低=小号堆。 | 174 |
| `detail.coordination.clusters[].n` | int | 85/300 | 簇内账号数。 | 23 |
| `detail.coordination.clusters[].names` | array | 85/300 | 簇内账号昵称列表。 | 携明月以游牧 |
| `detail.coordination.clusters[].root` | str | 85/300 | 簇的代表账号（社区标签）。 | 7970309511 |
| `detail.coordination.clusters[].seeds` | int | 85/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 85/300 | 簇内账号 uid 列表。 | 6707726507 |
| `detail.coordination.cross[].fans` | int | 56/300 | 跨帖号粉丝数。 | 29 |
| `detail.coordination.cross[].name` | str | 56/300 | 跨帖号昵称。 | 芒绒凤梨爻 |
| `detail.coordination.cross[].seeds` | int | 56/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 56/300 | 跨帖号 uid。 | 5967114976 |
| `detail.coordination.odd_accounts[].fans` | int | 18/300 | 异常号粉丝数（<100）。 | 7 |
| `detail.coordination.odd_accounts[].name` | str | 18/300 | 异常号昵称。 | TangoLoong |
| `detail.coordination.odd_accounts[].seeds` | int | 18/300 | 它跨了几条原帖转发。 | 5 |
| `detail.coordination.odd_accounts[].uid` | str | 18/300 | 异常号 uid。 | 3889399984 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 42/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 42/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 42/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 42/300 | 该同稿团的昵称（前 5 个）。 | 铃妒信号 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 42/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 42/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 42/300 | 该同稿团的共同正文（前 50 字）。 | 综艺《后会友期》路透中，文吉儿撞掉马天宇的包后未回头致歉径直离开，留… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 42/300 | 该同稿团的账号 uid。 | 6600448821 |

## spam.20261213

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 652 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261213 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 7c25548709ea16301fbe3f88fdce5909df… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797333776.1905055 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-13 00:15:21 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | sync.soft |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.5, 'alarm': True, 'sig… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `rejudged` | str | 7/300 | 被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。 | 2026-12-15 19:22:56 |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.5 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 软水军（个人号跨号同稿长文） |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | True |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {'kind': 'dup', 'text': '女子收420万元彩… |
| `detail.anchor_offtopic` | bool | 7/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 10, 'n_uids': 8, 'uids': ['1… |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 43, 'n_nodes': 434, 'c… |
| `detail.dense_thr` | float | 147/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 147/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 9, '零赞': 9, '品牌': 8, '标签墙':… |
| `detail.max_age_h` | float | 98/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 1154 |
| `detail.n_promo` | int | 147/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 9 |
| `detail.n_raw` | int | 35/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 12 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 1057 |
| `detail.newest_age_h` | float | 114/300 | 近窗内最新一条的发布龄（小时） | 1.6 |
| `detail.noise` | object | 98/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 147/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 147/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.022 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '6523017748', 'name': '羽公子… |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5376414573660109 |
| `detail.samples` | array | 147/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5375409430203225', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | 0.5 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 | soft |
| `detail.soft` | object | 7/300 | 软水军判据：个人外观的大号跨号发同一篇 ≥60 字长文 | {'hit': True, 'min_chars': 60, 'mi… |
| `detail.stale_dropped` | int | 114/300 | 因发布时间超窗被排除的帖数 | 92 |
| `detail.thin` | bool | 35/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 147/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 软水军（个人号跨号同稿长文） |
| `detail.windows_posts` | int | 98/300 | 判定实际用到的近窗帖数 | 1154 |
| `detail.anchor.bucket_at` | int | 25/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796634000 |
| `detail.anchor.kind` | str | 45/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | dup |
| `detail.anchor.n_posts` | int | 20/300 | kind=text 时该号在本窗口发了多少条。 | 17 |
| `detail.anchor.n_uids` | int | 32/300 | kind=seed 时有多少个号转了这条。 | 14 |
| `detail.anchor.name` | str | 13/300 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.names` | array | 7/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 掌上温岭 |
| `detail.anchor.overlap` | float | 13/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 1.0 |
| `detail.anchor.seed` | str | 25/300 | kind=seed 时的原帖 mid。 | 5373524085836925 |
| `detail.anchor.text` | str | 20/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 女子收420万元彩礼结婚不到一年就离婚，男方起诉返还，女方卡里仅90… |
| `detail.anchor.uid` | str | 13/300 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 32/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 1497418417 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 3 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1797208200, 'coverag… |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 125/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 98/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 98/300 | 命中帖数 | 10 |
| `detail.bots.n_uids` | int | 98/300 | 涉及的搬运号个数 | 8 |
| `detail.bots.names` | array | 98/300 | 涉及的搬运号昵称（前 5 个） | 大风评点 |
| `detail.bots.roster` | int | 98/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 98/300 | 命中帖占窗口帖数的比例 | 0.009 |
| `detail.bots.uids` | array | 98/300 | 涉及的搬运号 uid（前 8 个） | 1380043712 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '8416470355', 'n': 27, 'f… |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '3889399984', 'name': 'Tan… |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 2 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 17 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 434 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 43 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 | {'uid': '3889399984', 'name': 'Tan… |
| `detail.formations[].accounts` | int | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.formations[].coverage` | float | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | Kymng1005 |
| `detail.formations[].posts` | int | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 5 |
| `detail.formations[].score` | float | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.4 |
| `detail.formations[].span_h` | float | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 1.1 |
| `detail.formations[].tag` | str | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 李宁品牌全球代言人肖战 |
| `detail.formations[].unlabelled` | int | 1/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.kinds.动作` | int | 123/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 9 |
| `detail.kinds.品牌` | int | 116/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 8 |
| `detail.kinds.标签墙` | int | 47/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 2 |
| `detail.kinds.零赞` | int | 119/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 9 |
| `detail.noise.n_raw` | int | 98/300 | 剔除前参与判定的帖数 | 1155 |
| `detail.noise.platform_share` | int | 98/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 1 |
| `detail.noise.service_ads` | int | 98/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 98/300 | 剔除后保留比例（keep/n_raw） | 0.999 |
| `detail.repeaters[].name` | str | 98/300 | 昵称。 | 羽公子__ |
| `detail.repeaters[].overlap` | float | 98/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 98/300 | 这个号在本议题里的帖数。 | 3 |
| `detail.repeaters[].sample` | str | 98/300 | 样例正文。 | #闪婚后丈夫发现妻子患精神分裂症# 司先生与耿某某的故事，像极了那些… |
| `detail.repeaters[].score` | float | 98/300 | 可疑分。 | 0.333 |
| `detail.repeaters[].uid` | str | 98/300 | 账号 uid。 | 6523017748 |
| `detail.samples[].mid` | str | 123/300 | 样例帖 mid。 | 5375409430203225 |
| `detail.samples[].score` | int | 123/300 | 该帖抽象分（模型分与词表分取大）。 | 4 |
| `detail.samples[].tags` | array | 123/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:链接 |
| `detail.samples[].text` | str | 123/300 | 前 80 字。 | 离婚！退彩礼 彩礼能不能退，先看这两个事实 彩礼纠… 戳我查看完整笔… |
| `detail.soft.groups` | array | 7/300 | 同稿组（最多 3 组）：{n_posts,n_uids,n_soft,org_share,uids,names,soft_names,text,cross_month,span_h,oldest_ts,newest_ts,n_months} | {'n_posts': 17, 'n_uids': 14, 'n_s… |
| `detail.soft.hit` | bool | 7/300 | 有没有达到 SOFT_MIN_UIDS 个个人大号的同稿长文组 | True |
| `detail.soft.min_chars` | int | 7/300 | 长文下限（SOFT_MIN_CHARS=60） | 60 |
| `detail.soft.min_fans` | int | 7/300 | 个人大号粉丝下限（SOFT_MIN_FANS=10000） | 10000 |
| `detail.soft.n_groups` | int | 7/300 | 命中组数（全部） | 3 |
| `detail.soft.n_soft` | int | 7/300 | 命中组里的个人大号数（求和） | 9 |
| `detail.batch.kinds.low` | int | 25/300 | 粉丝 0~99 的号数。 | 3 |
| `detail.batch.kinds.media` | int | 19/300 | 官方/机构号个数（verified 或名字像媒体）。 | 2 |
| `detail.batch.kinds.mid` | int | 25/300 | 其余（粉丝 ≥100 且非机构）。 | 27 |
| `detail.batch.kinds.none` | int | 19/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 45/300 | near-miss 那个桶的起点（unix 秒）。 | 1797208200 |
| `detail.batch.near_cases[].coverage` | float | 45/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 45/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 45/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 45/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 87/300 | 簇内粉丝中位数。低=小号堆。 | 112 |
| `detail.coordination.clusters[].n` | int | 87/300 | 簇内账号数。 | 27 |
| `detail.coordination.clusters[].names` | array | 87/300 | 簇内账号昵称列表。 | 江东六郡八十一州水师大都督 |
| `detail.coordination.clusters[].root` | str | 87/300 | 簇的代表账号（社区标签）。 | 8416470355 |
| `detail.coordination.clusters[].seeds` | int | 87/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 87/300 | 簇内账号 uid 列表。 | 1779982895 |
| `detail.coordination.cross[].fans` | int | 63/300 | 跨帖号粉丝数。 | 7 |
| `detail.coordination.cross[].name` | str | 63/300 | 跨帖号昵称。 | TangoLoong |
| `detail.coordination.cross[].seeds` | int | 63/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 4 |
| `detail.coordination.cross[].uid` | str | 63/300 | 跨帖号 uid。 | 3889399984 |
| `detail.coordination.odd_accounts[].fans` | int | 22/300 | 异常号粉丝数（<100）。 | 7 |
| `detail.coordination.odd_accounts[].name` | str | 22/300 | 异常号昵称。 | TangoLoong |
| `detail.coordination.odd_accounts[].seeds` | int | 22/300 | 它跨了几条原帖转发。 | 4 |
| `detail.coordination.odd_accounts[].uid` | str | 22/300 | 异常号 uid。 | 3889399984 |
| `detail.soft.groups[].n_posts` | int | 7/300 | 该同稿组的帖子数 | 17 |
| `detail.soft.groups[].n_soft` | int | 7/300 | 该同稿组里个人外观大号的账号数 | 5 |
| `detail.soft.groups[].n_uids` | int | 7/300 | 该同稿组的账号数 | 14 |
| `detail.soft.groups[].names` | array | 7/300 | 该组账号昵称（前 5） | 掌上温岭 |
| `detail.soft.groups[].org_share` | float | 7/300 | 该组政务/媒体/机构号占比（≥0.50 不算软水军） | 0.36 |
| `detail.soft.groups[].soft_names` | array | 7/300 | 其中个人大号的昵称（前 5） | 飞扬军事铁背心 |
| `detail.soft.groups[].text` | str | 7/300 | 该组共同正文（前 50 字） | 女子收420万元彩礼结婚不到一年就离婚，男方起诉返还，女方卡里仅90… |
| `detail.soft.groups[].uids` | array | 7/300 | 该组账号 uid（前 10） | 1497418417 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 45/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 45/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 45/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 45/300 | 该同稿团的昵称（前 5 个）。 | 达克鸭唐 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 45/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 45/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 45/300 | 该同稿团的共同正文（前 50 字）。 | 女子收420万元彩礼结婚不到一年就离婚，男方起诉返还，女方卡里仅90… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 45/300 | 该同稿团的账号 uid。 | 7519706333 |

## spam.20261214

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 700 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261214 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | b00c307a21843d0c3a9fb5aa8c26720727… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797177772.8630176 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-14 00:02:52 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.333, 'alarm': False, '… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | True |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.333 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 无阵型（跨帖号=跟热点） |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 7/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 11, 'n_uids': 9, 'uids': ['1… |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 76, 'n_nodes': 784, 'c… |
| `detail.dense_thr` | float | 146/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 146/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 11, '品牌': 9, '零赞': 9, '标签墙'… |
| `detail.max_age_h` | float | 93/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 1350 |
| `detail.n_promo` | int | 146/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 11 |
| `detail.n_raw` | int | 34/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 15 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 1191 |
| `detail.newest_age_h` | float | 115/300 | 近窗内最新一条的发布龄（小时） | 0.2 |
| `detail.noise` | object | 93/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 146/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 146/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.028 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '6523017748', 'name': '羽公子… |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5375812197158730 |
| `detail.samples` | array | 146/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5375677698147049', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | 0.333 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 115/300 | 因发布时间超窗被排除的帖数 | 291 |
| `detail.thin` | bool | 34/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 146/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 无阵型（跨帖号=跟热点） |
| `detail.windows_posts` | int | 93/300 | 判定实际用到的近窗帖数 | 1350 |
| `detail.anchor.bucket_at` | int | 28/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796634000 |
| `detail.anchor.kind` | str | 35/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 7/300 | kind=text 时该号在本窗口发了多少条。 | 7 |
| `detail.anchor.n_uids` | int | 28/300 | kind=seed 时有多少个号转了这条。 | 20 |
| `detail.anchor.name` | str | 7/300 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.overlap` | float | 7/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.868 |
| `detail.anchor.seed` | str | 28/300 | kind=seed 时的原帖 mid。 | 5373524085836925 |
| `detail.anchor.text` | str | 7/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | p 那个说我话的是人吗？还是不是人？给我惹事生非，用不着你瞎说 你他… |
| `detail.anchor.uid` | str | 7/300 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 28/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7295521424 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 1 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1796884200, 'coverag… |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 122/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 93/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 93/300 | 命中帖数 | 11 |
| `detail.bots.n_uids` | int | 93/300 | 涉及的搬运号个数 | 9 |
| `detail.bots.names` | array | 93/300 | 涉及的搬运号昵称（前 5 个） | 大风评点 |
| `detail.bots.roster` | int | 93/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 93/300 | 命中帖占窗口帖数的比例 | 0.008 |
| `detail.bots.uids` | array | 93/300 | 涉及的搬运号 uid（前 8 个） | 1380043712 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '8496837089', 'n': 52, 'f… |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '3889399984', 'name': 'Tan… |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 6 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 58 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 784 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 76 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 | {'uid': '3889399984', 'name': 'Tan… |
| `detail.kinds.动作` | int | 133/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 11 |
| `detail.kinds.品牌` | int | 119/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 9 |
| `detail.kinds.标签墙` | int | 52/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 126/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 9 |
| `detail.noise.n_raw` | int | 93/300 | 剔除前参与判定的帖数 | 1350 |
| `detail.noise.platform_share` | int | 93/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 93/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 93/300 | 剔除后保留比例（keep/n_raw） | 1.0 |
| `detail.repeaters[].name` | str | 93/300 | 昵称。 | 羽公子__ |
| `detail.repeaters[].overlap` | float | 93/300 | 与其他议题/账号的重合度。 | 1.0 |
| `detail.repeaters[].posts` | int | 93/300 | 这个号在本议题里的帖数。 | 3 |
| `detail.repeaters[].sample` | str | 93/300 | 样例正文。 | #闪婚后丈夫发现妻子患精神分裂症# 司先生与耿某某的故事，像极了那些… |
| `detail.repeaters[].score` | float | 93/300 | 可疑分。 | 0.333 |
| `detail.repeaters[].uid` | str | 93/300 | 账号 uid。 | 6523017748 |
| `detail.samples[].mid` | str | 133/300 | 样例帖 mid。 | 5375677698147049 |
| `detail.samples[].score` | int | 133/300 | 该帖抽象分（模型分与词表分取大）。 | 3 |
| `detail.samples[].tags` | array | 133/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:上新 |
| `detail.samples[].text` | str | 133/300 | 前 80 字。 | 《睡前聊天》很多人根本不知道婚姻是什么：对方父母干什么的、有没有负债… |
| `detail.batch.kinds.low` | int | 28/300 | 粉丝 0~99 的号数。 | 3 |
| `detail.batch.kinds.media` | int | 22/300 | 官方/机构号个数（verified 或名字像媒体）。 | 2 |
| `detail.batch.kinds.mid` | int | 28/300 | 其余（粉丝 ≥100 且非机构）。 | 27 |
| `detail.batch.kinds.none` | int | 21/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 1 |
| `detail.batch.near_cases[].bucket_at` | int | 44/300 | near-miss 那个桶的起点（unix 秒）。 | 1796884200 |
| `detail.batch.near_cases[].coverage` | float | 44/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 44/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 44/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 44/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.333 |
| `detail.coordination.clusters[].fans_median` | int | 75/300 | 簇内粉丝中位数。低=小号堆。 | 119 |
| `detail.coordination.clusters[].n` | int | 75/300 | 簇内账号数。 | 52 |
| `detail.coordination.clusters[].names` | array | 75/300 | 簇内账号昵称列表。 | 都好看都喜欢la |
| `detail.coordination.clusters[].root` | str | 75/300 | 簇的代表账号（社区标签）。 | 8496837089 |
| `detail.coordination.clusters[].seeds` | int | 75/300 | 这簇共同转过的原帖条数。 | 7 |
| `detail.coordination.clusters[].uids` | array | 75/300 | 簇内账号 uid 列表。 | 7583391398 |
| `detail.coordination.cross[].fans` | int | 53/300 | 跨帖号粉丝数。 | 7 |
| `detail.coordination.cross[].name` | str | 53/300 | 跨帖号昵称。 | TangoLoong |
| `detail.coordination.cross[].seeds` | int | 53/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 7 |
| `detail.coordination.cross[].uid` | str | 53/300 | 跨帖号 uid。 | 3889399984 |
| `detail.coordination.odd_accounts[].fans` | int | 22/300 | 异常号粉丝数（<100）。 | 7 |
| `detail.coordination.odd_accounts[].name` | str | 22/300 | 异常号昵称。 | TangoLoong |
| `detail.coordination.odd_accounts[].seeds` | int | 22/300 | 它跨了几条原帖转发。 | 7 |
| `detail.coordination.odd_accounts[].uid` | str | 22/300 | 异常号 uid。 | 3889399984 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 44/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 44/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 44/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 44/300 | 该同稿团的昵称（前 5 个）。 | 迟到小姐滴差不多先生 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 44/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 44/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 44/300 | 该同稿团的共同正文（前 50 字）。 | [doge][doge] |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 44/300 | 该同稿团的账号 uid。 | 7737793021 |

## spam.20261215

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 589 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261215 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 0eea76483384514df8392fc0a03049dc07… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797264003.2455795 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-15 00:00:03 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.thin |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': -1.0, 'alarm': False, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全女 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | -1.0 |
| `topic` | str | 300/300 | 议题名。 | 全女 |
| `verdict` | str | 300/300 | 结论文字。 | 样本太薄，判不了（10 帖 / 10 号，几乎没有号重复出现） |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 7/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {} |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 0, 'n_nodes': 0, 'clus… |
| `detail.dense_thr` | float | 148/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 148/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 4, '品牌': 3, '零赞': 3} |
| `detail.max_age_h` | float | 102/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 10 |
| `detail.n_promo` | int | 148/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 4 |
| `detail.n_raw` | int | 34/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 10 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 10 |
| `detail.newest_age_h` | float | 116/300 | 近窗内最新一条的发布龄（小时） | 0.2 |
| `detail.noise` | object | 102/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 1, 'platform_share… |
| `detail.note` | str | 148/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 148/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.01 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 |  |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5376068355359207 |
| `detail.samples` | array | 148/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5372312392304178', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | -1.0 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 116/300 | 因发布时间超窗被排除的帖数 | 33 |
| `detail.thin` | bool | 34/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 148/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 样本太薄，判不了（10 帖 / 10 号，几乎没有号重复出现） |
| `detail.windows_posts` | int | 102/300 | 判定实际用到的近窗帖数 | 682 |
| `detail.anchor.bucket_at` | int | 22/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796756400 |
| `detail.anchor.kind` | str | 30/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | text |
| `detail.anchor.n_posts` | int | 8/300 | kind=text 时该号在本窗口发了多少条。 | 8 |
| `detail.anchor.n_uids` | int | 23/300 | kind=seed 时有多少个号转了这条。 | 12 |
| `detail.anchor.name` | str | 7/300 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.names` | array | 1/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 北屿西城 |
| `detail.anchor.overlap` | float | 7/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.868 |
| `detail.anchor.seed` | str | 22/300 | kind=seed 时的原帖 mid。 | 5373922494646910 |
| `detail.anchor.text` | str | 8/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 老觉得身边有人跟着我，给我捣乱 挑拨是非，他是干什么的凭什么他说话大… |
| `detail.anchor.uid` | str | 7/300 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 23/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776804 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 128/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 |  |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 102/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 102/300 | 命中帖数 | 1 |
| `detail.bots.n_uids` | int | 102/300 | 涉及的搬运号个数 | 1 |
| `detail.bots.names` | array | 102/300 | 涉及的搬运号昵称（前 5 个） | 利维坦一号机 |
| `detail.bots.roster` | int | 102/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 102/300 | 命中帖占窗口帖数的比例 | 0.001 |
| `detail.bots.uids` | array | 102/300 | 涉及的搬运号 uid（前 8 个） | 5948776582 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 |  |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 0 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 0 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.kinds.动作` | int | 127/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 4 |
| `detail.kinds.品牌` | int | 117/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 3 |
| `detail.kinds.标签墙` | int | 32/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 117/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 3 |
| `detail.noise.n_raw` | int | 102/300 | 剔除前参与判定的帖数 | 683 |
| `detail.noise.platform_share` | int | 102/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 102/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 1 |
| `detail.noise.share` | float | 102/300 | 剔除后保留比例（keep/n_raw） | 0.999 |
| `detail.repeaters[].name` | str | 102/300 | 昵称。 | 新X47 |
| `detail.repeaters[].overlap` | float | 102/300 | 与其他议题/账号的重合度。 | 0.868 |
| `detail.repeaters[].posts` | int | 102/300 | 这个号在本议题里的帖数。 | 8 |
| `detail.repeaters[].sample` | str | 102/300 | 样例正文。 | 老觉得身边有人跟着我，给我捣乱 挑拨是非，他是干什么的凭什么他说话大… |
| `detail.repeaters[].score` | float | 102/300 | 可疑分。 | 0.868 |
| `detail.repeaters[].uid` | str | 102/300 | 账号 uid。 | 7897276926 |
| `detail.samples[].mid` | str | 127/300 | 样例帖 mid。 | 5372312392304178 |
| `detail.samples[].score` | int | 127/300 | 该帖抽象分（模型分与词表分取大）。 | 3 |
| `detail.samples[].tags` | array | 127/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:直播间 |
| `detail.samples[].text` | str | 127/300 | 前 80 字。 | 板板投稿  沪上某王道养成系老板兼成员我请问？私人关系混乱，全女宿舍… |
| `detail.batch.dup_groups[].low_n` | int | 1/300 | 同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.dup_groups[].n_posts` | int | 1/300 | 同稿团里的帖数。 | 2 |
| `detail.batch.dup_groups[].n_uids` | int | 1/300 | 同稿团里的账号数。 | 2 |
| `detail.batch.dup_groups[].names` | array | 1/300 | 同稿团里的昵称（前 5 个）。 | 北屿西城 |
| `detail.batch.dup_groups[].org_n` | int | 1/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 1/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 1/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 我在2026「年度折叠屏手机」中为华为PuraXMax投了10票。这… |
| `detail.batch.dup_groups[].uids` | array | 1/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 5648621689 |
| `detail.batch.kinds.low` | int | 23/300 | 粉丝 0~99 的号数。 | 26 |
| `detail.batch.kinds.media` | int | 14/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 22/300 | 其余（粉丝 ≥100 且非机构）。 | 1 |
| `detail.batch.kinds.none` | int | 15/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 2 |
| `detail.batch.near_cases[].bucket_at` | int | 35/300 | near-miss 那个桶的起点（unix 秒）。 | 1796720400 |
| `detail.batch.near_cases[].coverage` | float | 35/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 35/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 35/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 35/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 84/300 | 簇内粉丝中位数。低=小号堆。 | 201 |
| `detail.coordination.clusters[].n` | int | 84/300 | 簇内账号数。 | 20 |
| `detail.coordination.clusters[].names` | array | 84/300 | 簇内账号昵称列表。 | 百里屠苏mini叽叽 |
| `detail.coordination.clusters[].root` | str | 84/300 | 簇的代表账号（社区标签）。 | 7851288269 |
| `detail.coordination.clusters[].seeds` | int | 84/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 84/300 | 簇内账号 uid 列表。 | 1196726764 |
| `detail.coordination.cross[].fans` | int | 41/300 | 跨帖号粉丝数。 | 7 |
| `detail.coordination.cross[].name` | str | 41/300 | 跨帖号昵称。 | 香辣炒肉丝 |
| `detail.coordination.cross[].seeds` | int | 41/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 4 |
| `detail.coordination.cross[].uid` | str | 41/300 | 跨帖号 uid。 | 3824691920 |
| `detail.coordination.odd_accounts[].fans` | int | 21/300 | 异常号粉丝数（<100）。 | 7 |
| `detail.coordination.odd_accounts[].name` | str | 21/300 | 异常号昵称。 | 香辣炒肉丝 |
| `detail.coordination.odd_accounts[].seeds` | int | 21/300 | 它跨了几条原帖转发。 | 4 |
| `detail.coordination.odd_accounts[].uid` | str | 21/300 | 异常号 uid。 | 3824691920 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 35/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 35/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 35/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 35/300 | 该同稿团的昵称（前 5 个）。 | 小妮塑家 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 35/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 35/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 35/300 | 该同稿团的共同正文（前 50 字）。 | 难以想象我母父就这样随手贡献出了亚太地区最高颜值男同性恋自拍 |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 35/300 | 该同稿团的账号 uid。 | 6439264167 |

## spam.20261216

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 670 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261216 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 66238855a8d070858bce94e567cfb711bc… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797350565.6274288 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-16 00:02:45 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.stale |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': -1.0, 'alarm': False, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__生孩子警告 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | -1.0 |
| `topic` | str | 300/300 | 议题名。 | 生孩子警告 |
| `verdict` | str | 300/300 | 结论文字。 | 证据过期：最近的帖在 406 小时前（上限 168 小时），近窗内只… |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 7/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {} |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 0, 'n_nodes': 0, 'clus… |
| `detail.dense_thr` | float | 145/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 145/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 1, '零赞': 1} |
| `detail.max_age_h` | float | 90/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 155 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 0 |
| `detail.n_promo` | int | 145/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 1 |
| `detail.n_raw` | int | 28/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 5 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 0 |
| `detail.newest_age_h` | float | 122/300 | 近窗内最新一条的发布龄（小时） | 406.1 |
| `detail.noise` | object | 90/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 1, 'platform_share… |
| `detail.note` | str | 145/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 145/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.006 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 |  |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 4836778459006687 |
| `detail.samples` | array | 145/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '4843623189839932', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | -1.0 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 122/300 | 因发布时间超窗被排除的帖数 | 154 |
| `detail.thin` | bool | 28/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 145/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 证据过期：最近的帖在 406 小时前（上限 168 小时），近窗内只… |
| `detail.windows_posts` | int | 90/300 | 判定实际用到的近窗帖数 | 850 |
| `detail.anchor.bucket_at` | int | 7/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1796837400 |
| `detail.anchor.kind` | str | 21/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | seed |
| `detail.anchor.n_posts` | int | 14/300 | kind=text 时该号在本窗口发了多少条。 | 2 |
| `detail.anchor.n_uids` | int | 9/300 | kind=seed 时有多少个号转了这条。 | 4 |
| `detail.anchor.name` | str | 12/300 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.names` | array | 2/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 扣扣吃土 |
| `detail.anchor.overlap` | float | 12/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.868 |
| `detail.anchor.seed` | str | 7/300 | kind=seed 时的原帖 mid。 | 5374254558478406 |
| `detail.anchor.text` | str | 14/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | [期待][期待] |
| `detail.anchor.uid` | str | 12/300 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 9/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 7879776934 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 143/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 |  |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 90/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 90/300 | 命中帖数 | 6 |
| `detail.bots.n_uids` | int | 90/300 | 涉及的搬运号个数 | 5 |
| `detail.bots.names` | array | 90/300 | 涉及的搬运号昵称（前 5 个） | 包容万物恒河水 |
| `detail.bots.roster` | int | 90/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 90/300 | 命中帖占窗口帖数的比例 | 0.007 |
| `detail.bots.uids` | array | 90/300 | 涉及的搬运号 uid（前 8 个） | 1671109627 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 |  |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 0 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 0 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.kinds.动作` | int | 123/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.品牌` | int | 115/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 19 |
| `detail.kinds.标签墙` | int | 30/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 114/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.noise.n_raw` | int | 90/300 | 剔除前参与判定的帖数 | 851 |
| `detail.noise.platform_share` | int | 90/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 90/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 1 |
| `detail.noise.share` | float | 90/300 | 剔除后保留比例（keep/n_raw） | 0.999 |
| `detail.repeaters[].name` | str | 90/300 | 昵称。 | 麒京先生 |
| `detail.repeaters[].overlap` | float | 90/300 | 与其他议题/账号的重合度。 | 0.81 |
| `detail.repeaters[].posts` | int | 90/300 | 这个号在本议题里的帖数。 | 4 |
| `detail.repeaters[].sample` | str | 90/300 | 样例正文。 | 小狗碎话 留学生回国无社交偏爱bbw 希望你物质一点满眼都是钱 |
| `detail.repeaters[].score` | float | 90/300 | 可疑分。 | 0.405 |
| `detail.repeaters[].uid` | str | 90/300 | 账号 uid。 | 8315152268 |
| `detail.samples[].mid` | str | 123/300 | 样例帖 mid。 | 4843623189839932 |
| `detail.samples[].score` | int | 123/300 | 该帖抽象分（模型分与词表分取大）。 | 3 |
| `detail.samples[].tags` | array | 123/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:限量 |
| `detail.samples[].text` | str | 123/300 | 前 80 字。 | 好起来了，初中拳师，前途不可限量啊//@锦江老师的真爱粉:回复@静趣… |
| `detail.batch.dup_groups[].low_n` | int | 2/300 | 同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.dup_groups[].n_posts` | int | 2/300 | 同稿团里的帖数。 | 2 |
| `detail.batch.dup_groups[].n_uids` | int | 2/300 | 同稿团里的账号数。 | 2 |
| `detail.batch.dup_groups[].names` | array | 2/300 | 同稿团里的昵称（前 5 个）。 | 扣扣吃土 |
| `detail.batch.dup_groups[].org_n` | int | 2/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 2/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 2/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | [期待][期待] |
| `detail.batch.dup_groups[].uids` | array | 2/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 7945612782 |
| `detail.batch.kinds.low` | int | 9/300 | 粉丝 0~99 的号数。 | 11 |
| `detail.batch.kinds.media` | int | 2/300 | 官方/机构号个数（verified 或名字像媒体）。 | 7 |
| `detail.batch.kinds.mid` | int | 9/300 | 其余（粉丝 ≥100 且非机构）。 | 8 |
| `detail.batch.kinds.none` | int | 2/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 3 |
| `detail.batch.near_cases[].bucket_at` | int | 28/300 | near-miss 那个桶的起点（unix 秒）。 | 1797208200 |
| `detail.batch.near_cases[].coverage` | float | 28/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 28/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 28/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 28/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 76/300 | 簇内粉丝中位数。低=小号堆。 | 174 |
| `detail.coordination.clusters[].n` | int | 76/300 | 簇内账号数。 | 23 |
| `detail.coordination.clusters[].names` | array | 76/300 | 簇内账号昵称列表。 | Lilililis_ |
| `detail.coordination.clusters[].root` | str | 76/300 | 簇的代表账号（社区标签）。 | 7970309511 |
| `detail.coordination.clusters[].seeds` | int | 76/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 76/300 | 簇内账号 uid 列表。 | 3296849515 |
| `detail.coordination.cross[].fans` | int | 43/300 | 跨帖号粉丝数。 | 470 |
| `detail.coordination.cross[].name` | str | 43/300 | 跨帖号昵称。 | 浙江省中学生 |
| `detail.coordination.cross[].seeds` | int | 43/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 43/300 | 跨帖号 uid。 | 2635824081 |
| `detail.coordination.odd_accounts[].fans` | int | 17/300 | 异常号粉丝数（<100）。 | 7 |
| `detail.coordination.odd_accounts[].name` | str | 17/300 | 异常号昵称。 | TangoLoong |
| `detail.coordination.odd_accounts[].seeds` | int | 17/300 | 它跨了几条原帖转发。 | 4 |
| `detail.coordination.odd_accounts[].uid` | str | 17/300 | 异常号 uid。 | 3889399984 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 28/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 28/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 28/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 28/300 | 该同稿团的昵称（前 5 个）。 | 达克鸭唐 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 28/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 28/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 28/300 | 该同稿团的共同正文（前 50 字）。 | 女子收420万元彩礼结婚不到一年就离婚，男方起诉返还，女方卡里仅90… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 28/300 | 该同稿团的账号 uid。 | 7519706333 |

## spam.20261217

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 704 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261217 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | adc3a4f8ab4115287f5fbb9e0c4c31b483… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797437693.6391742 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-17 00:14:53 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.thin |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': -1.0, 'alarm': False, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__GHG |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | -1.0 |
| `topic` | str | 300/300 | 议题名。 | GHG |
| `verdict` | str | 300/300 | 结论文字。 | 样本太薄，判不了（43 帖 / 43 号，几乎没有号重复出现） |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 7/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {} |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 0, 'n_nodes': 0, 'clus… |
| `detail.dense_thr` | float | 148/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 148/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 16, '品牌': 16, '零赞': 16} |
| `detail.max_age_h` | float | 93/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 43 |
| `detail.n_promo` | int | 148/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 16 |
| `detail.n_raw` | int | 32/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 43 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 43 |
| `detail.newest_age_h` | float | 117/300 | 近窗内最新一条的发布龄（小时） | 0.2 |
| `detail.noise` | object | 93/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 1, 'platform_share… |
| `detail.note` | str | 148/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 148/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.04 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 |  |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5376895849074930 |
| `detail.samples` | array | 148/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5376532202916890', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | -1.0 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 117/300 | 因发布时间超窗被排除的帖数 | 76 |
| `detail.thin` | bool | 32/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 148/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 样本太薄，判不了（43 帖 / 43 号，几乎没有号重复出现） |
| `detail.windows_posts` | int | 93/300 | 判定实际用到的近窗帖数 | 552 |
| `detail.anchor.bucket_at` | int | 2/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1797172200 |
| `detail.anchor.kind` | str | 16/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | text |
| `detail.anchor.n_posts` | int | 14/300 | kind=text 时该号在本窗口发了多少条。 | 12 |
| `detail.anchor.n_uids` | int | 2/300 | kind=seed 时有多少个号转了这条。 | 4 |
| `detail.anchor.name` | str | 14/300 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.overlap` | float | 14/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.868 |
| `detail.anchor.seed` | str | 2/300 | kind=seed 时的原帖 mid。 | 5374852953540997 |
| `detail.anchor.text` | str | 14/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | p 那个说我话的是人吗？还是不是人？给我惹事生非，用不着你瞎说 你他… |
| `detail.anchor.uid` | str | 14/300 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 2/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 6525216756 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 148/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 |  |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 93/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 93/300 | 命中帖数 | 2 |
| `detail.bots.n_uids` | int | 93/300 | 涉及的搬运号个数 | 2 |
| `detail.bots.names` | array | 93/300 | 涉及的搬运号昵称（前 5 个） | 世界是一个巨大的提问箱 |
| `detail.bots.roster` | int | 93/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 93/300 | 命中帖占窗口帖数的比例 | 0.004 |
| `detail.bots.uids` | array | 93/300 | 涉及的搬运号 uid（前 8 个） | 6312570975 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 |  |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 0 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 0 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.formations[].coverage` | float | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | S苏33 |
| `detail.formations[].posts` | int | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 9 |
| `detail.formations[].score` | float | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.4 |
| `detail.formations[].span_h` | float | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.6 |
| `detail.formations[].tag` | str | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 赵露思自由点全球品牌代言人 |
| `detail.formations[].unlabelled` | int | 8/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.kinds.动作` | int | 128/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 16 |
| `detail.kinds.品牌` | int | 118/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 16 |
| `detail.kinds.标签墙` | int | 34/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 2 |
| `detail.kinds.零赞` | int | 125/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 16 |
| `detail.noise.n_raw` | int | 93/300 | 剔除前参与判定的帖数 | 553 |
| `detail.noise.platform_share` | int | 93/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 93/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 1 |
| `detail.noise.share` | float | 93/300 | 剔除后保留比例（keep/n_raw） | 0.998 |
| `detail.repeaters[].name` | str | 93/300 | 昵称。 | 新X47 |
| `detail.repeaters[].overlap` | float | 93/300 | 与其他议题/账号的重合度。 | 0.868 |
| `detail.repeaters[].posts` | int | 93/300 | 这个号在本议题里的帖数。 | 12 |
| `detail.repeaters[].sample` | str | 93/300 | 样例正文。 | p 那个说我话的是人吗？还是不是人？给我惹事生非，用不着你瞎说 你他… |
| `detail.repeaters[].score` | float | 93/300 | 可疑分。 | 0.868 |
| `detail.repeaters[].uid` | str | 93/300 | 账号 uid。 | 7897276926 |
| `detail.samples[].mid` | str | 129/300 | 样例帖 mid。 | 5376532202916890 |
| `detail.samples[].score` | int | 129/300 | 该帖抽象分（模型分与词表分取大）。 | 4 |
| `detail.samples[].tags` | array | 129/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:链接 |
| `detail.samples[].text` | str | 129/300 | 前 80 字。 | [笑cry]被家狗双担拉进坤坤的抢票群发现这是纯抢票群🌚🙏完全gir… |
| `detail.batch.kinds.low` | int | 2/300 | 粉丝 0~99 的号数。 | 4 |
| `detail.batch.kinds.media` | int | 2/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 2/300 | 其余（粉丝 ≥100 且非机构）。 | 12 |
| `detail.batch.kinds.none` | int | 1/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 3 |
| `detail.batch.near_cases[].bucket_at` | int | 25/300 | near-miss 那个桶的起点（unix 秒）。 | 1797046200 |
| `detail.batch.near_cases[].coverage` | float | 25/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 25/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 25/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 25/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 78/300 | 簇内粉丝中位数。低=小号堆。 | 201 |
| `detail.coordination.clusters[].n` | int | 78/300 | 簇内账号数。 | 20 |
| `detail.coordination.clusters[].names` | array | 78/300 | 簇内账号昵称列表。 | 舻舟舟 |
| `detail.coordination.clusters[].root` | str | 78/300 | 簇的代表账号（社区标签）。 | 7851288269 |
| `detail.coordination.clusters[].seeds` | int | 78/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 78/300 | 簇内账号 uid 列表。 | 1930452087 |
| `detail.coordination.cross[].fans` | int | 42/300 | 跨帖号粉丝数。 | 29 |
| `detail.coordination.cross[].name` | str | 42/300 | 跨帖号昵称。 | 拳即权权即拳 |
| `detail.coordination.cross[].seeds` | int | 42/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 3 |
| `detail.coordination.cross[].uid` | str | 42/300 | 跨帖号 uid。 | 7849795207 |
| `detail.coordination.odd_accounts[].fans` | int | 13/300 | 异常号粉丝数（<100）。 | 29 |
| `detail.coordination.odd_accounts[].name` | str | 13/300 | 异常号昵称。 | 拳即权权即拳 |
| `detail.coordination.odd_accounts[].seeds` | int | 13/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 13/300 | 异常号 uid。 | 7849795207 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 25/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 25/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 25/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 25/300 | 该同稿团的昵称（前 5 个）。 | 仪心仪意521 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 25/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 25/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 25/300 | 该同稿团的共同正文（前 50 字）。 | 网剧第一凤女超话期待赵昭仪大女主时安夏[爱你][爱你][爱你] |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 25/300 | 该同稿团的账号 uid。 | 7487736943 |

## spam.20261218

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 696 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261218 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 7b2c14c8bfad17ba7bcf8ca5ea80826462… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797524457.8906162 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-18 00:20:57 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'alarm': False, 'si… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__全职妈妈 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 300/300 | 议题名。 | 全职妈妈 |
| `verdict` | str | 300/300 | 结论文字。 | 无阵型 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 6/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 0, 'n_uids': 0, 'uids': [], … |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 2, 'n_nodes': 31, 'clu… |
| `detail.dense_thr` | float | 148/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 148/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 9, '品牌': 8, '零赞': 8} |
| `detail.max_age_h` | float | 91/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 111 |
| `detail.n_promo` | int | 148/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 9 |
| `detail.n_raw` | int | 23/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 9 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 95 |
| `detail.newest_age_h` | float | 119/300 | 近窗内最新一条的发布龄（小时） | 3.0 |
| `detail.noise` | object | 91/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 148/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 148/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.022 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '9088046125', 'name': '智达麻… |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5377224133840588 |
| `detail.samples` | array | 148/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5376470491071249', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | 0.0 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 119/300 | 因发布时间超窗被排除的帖数 | 37 |
| `detail.thin` | bool | 23/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 148/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 无阵型 |
| `detail.windows_posts` | int | 91/300 | 判定实际用到的近窗帖数 | 111 |
| `detail.anchor.bucket_at` | int | 2/300 | kind=seed 时那一分钟桶的起点（判「齐发」用）。 | 1797242400 |
| `detail.anchor.kind` | str | 15/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | dup |
| `detail.anchor.n_posts` | int | 13/300 | kind=text 时该号在本窗口发了多少条。 | 3 |
| `detail.anchor.n_uids` | int | 9/300 | kind=seed 时有多少个号转了这条。 | 3 |
| `detail.anchor.name` | str | 6/300 | kind=text 时该号昵称。 | 新X47 |
| `detail.anchor.names` | array | 7/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 迷妹小卖部 |
| `detail.anchor.overlap` | float | 6/300 | kind=text 时相邻两条的 4-gram 相似度中位。 | 0.868 |
| `detail.anchor.seed` | str | 2/300 | kind=seed 时的原帖 mid。 | 5374993810591536 |
| `detail.anchor.text` | str | 13/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 𝟑毛一片‼️薇尔卫生巾组合🉐𝟏𝟎𝟎片💰𝟑𝟒.𝟗补贴神🚗点击购买 |
| `detail.anchor.uid` | str | 6/300 | kind=text 时发这段的号。 | 7897276926 |
| `detail.anchor.uids` | array | 9/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 6707136733 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType\|float | 148/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 91/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 91/300 | 命中帖数 | 0 |
| `detail.bots.n_uids` | int | 91/300 | 涉及的搬运号个数 | 0 |
| `detail.bots.names` | array | 91/300 | 涉及的搬运号昵称（前 5 个） |  |
| `detail.bots.roster` | int | 91/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 91/300 | 命中帖占窗口帖数的比例 | 0.0 |
| `detail.bots.uids` | array | 91/300 | 涉及的搬运号 uid（前 8 个） |  |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '8001937111', 'n': 18, 'f… |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 31 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 2 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.formations[].coverage` | float | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | S苏33 |
| `detail.formations[].posts` | int | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 9 |
| `detail.formations[].score` | float | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.4 |
| `detail.formations[].span_h` | float | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.6 |
| `detail.formations[].tag` | str | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 赵露思自由点全球品牌代言人 |
| `detail.formations[].unlabelled` | int | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.kinds.动作` | int | 125/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 9 |
| `detail.kinds.品牌` | int | 115/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 8 |
| `detail.kinds.标签墙` | int | 39/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 115/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 8 |
| `detail.noise.n_raw` | int | 91/300 | 剔除前参与判定的帖数 | 111 |
| `detail.noise.platform_share` | int | 91/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 91/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 91/300 | 剔除后保留比例（keep/n_raw） | 1.0 |
| `detail.repeaters[].name` | str | 91/300 | 昵称。 | 智达麻麻 |
| `detail.repeaters[].overlap` | float | 91/300 | 与其他议题/账号的重合度。 | 0.379 |
| `detail.repeaters[].posts` | int | 91/300 | 这个号在本议题里的帖数。 | 4 |
| `detail.repeaters[].sample` | str | 91/300 | 样例正文。 | 全职妈妈Vlog｜今天吃土豆烧排骨🍛#美食##微博视频号迎新计划##… |
| `detail.repeaters[].score` | float | 91/300 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 91/300 | 账号 uid。 | 9088046125 |
| `detail.samples[].mid` | str | 125/300 | 样例帖 mid。 | 5376470491071249 |
| `detail.samples[].score` | int | 125/300 | 该帖抽象分（模型分与词表分取大）。 | 4 |
| `detail.samples[].tags` | array | 125/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:链接 |
| `detail.samples[].text` | str | 125/300 | 前 80 字。 | #bilibili# 罗宏毅123的视频 从全职妈妈到总监， 用五年… |
| `detail.batch.dup_groups[].low_n` | int | 7/300 | 同稿团里低粉/粉丝未知的号数。 | 3 |
| `detail.batch.dup_groups[].n_posts` | int | 7/300 | 同稿团里的帖数。 | 3 |
| `detail.batch.dup_groups[].n_uids` | int | 7/300 | 同稿团里的账号数。 | 3 |
| `detail.batch.dup_groups[].names` | array | 7/300 | 同稿团里的昵称（前 5 个）。 | 迷妹小卖部 |
| `detail.batch.dup_groups[].org_n` | int | 7/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 7/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 7/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 𝟑毛一片‼️薇尔卫生巾组合🉐𝟏𝟎𝟎片💰𝟑𝟒.𝟗补贴神🚗点击购买 |
| `detail.batch.dup_groups[].uids` | array | 7/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 6707136733 |
| `detail.batch.kinds.low` | int | 2/300 | 粉丝 0~99 的号数。 | 11 |
| `detail.batch.kinds.media` | int | 8/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 9/300 | 其余（粉丝 ≥100 且非机构）。 | 5 |
| `detail.batch.kinds.none` | int | 7/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 3 |
| `detail.batch.near_cases[].bucket_at` | int | 20/300 | near-miss 那个桶的起点（unix 秒）。 | 1796945400 |
| `detail.batch.near_cases[].coverage` | float | 20/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 20/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 20/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 20/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 85/300 | 簇内粉丝中位数。低=小号堆。 | 206 |
| `detail.coordination.clusters[].n` | int | 85/300 | 簇内账号数。 | 18 |
| `detail.coordination.clusters[].names` | array | 85/300 | 簇内账号昵称列表。 | 午后半杯茶201203 |
| `detail.coordination.clusters[].root` | str | 85/300 | 簇的代表账号（社区标签）。 | 8001937111 |
| `detail.coordination.clusters[].seeds` | int | 85/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 85/300 | 簇内账号 uid 列表。 | 7331122708 |
| `detail.coordination.cross[].fans` | int | 35/300 | 跨帖号粉丝数。 | 4 |
| `detail.coordination.cross[].name` | str | 35/300 | 跨帖号昵称。 | 女孩才是最美哒 |
| `detail.coordination.cross[].seeds` | int | 35/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 35/300 | 跨帖号 uid。 | 4053466086 |
| `detail.coordination.odd_accounts[].fans` | int | 7/300 | 异常号粉丝数（<100）。 | 7 |
| `detail.coordination.odd_accounts[].name` | str | 7/300 | 异常号昵称。 | TangoLoong |
| `detail.coordination.odd_accounts[].seeds` | int | 7/300 | 它跨了几条原帖转发。 | 3 |
| `detail.coordination.odd_accounts[].uid` | str | 7/300 | 异常号 uid。 | 3889399984 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 20/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 20/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 20/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 20/300 | 该同稿团的昵称（前 5 个）。 | 逛大牌 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 20/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 20/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 20/300 | 该同稿团的共同正文（前 50 字）。 | 【早间好物合集】放在这啦[憧憬]看看有啥漏掉的好物没！网页链接【3.… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 20/300 | 该同稿团的账号 uid。 | 5329511253 |

## spam.20261219

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 640 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261219 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | 1c8c53c6bfb06b13dd09b6174964767cbc… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797609622.3045568 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-19 00:00:22 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'alarm': False, 'si… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__GHG |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 300/300 | 议题名。 | GHG |
| `verdict` | str | 300/300 | 结论文字。 | 无阵型 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 0, 'n_uids': 0, 'uids': [], … |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 5, 'n_nodes': 61, 'clu… |
| `detail.dense_thr` | float | 146/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 146/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 16, '品牌': 16, '零赞': 16} |
| `detail.max_age_h` | float | 97/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 71 |
| `detail.n_promo` | int | 146/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 16 |
| `detail.n_raw` | int | 26/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 6 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 68 |
| `detail.newest_age_h` | float | 124/300 | 近窗内最新一条的发布龄（小时） | 0.3 |
| `detail.noise` | object | 97/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 146/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 146/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.04 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '7560394942', 'name': '保持对… |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5377622746071416 |
| `detail.samples` | array | 146/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5376532202916890', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | 0.0 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 124/300 | 因发布时间超窗被排除的帖数 | 38 |
| `detail.thin` | bool | 26/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 146/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 无阵型 |
| `detail.windows_posts` | int | 97/300 | 判定实际用到的近窗帖数 | 71 |
| `detail.anchor.kind` | str | 7/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | dup |
| `detail.anchor.n_posts` | int | 7/300 | kind=text 时该号在本窗口发了多少条。 | 3 |
| `detail.anchor.n_uids` | int | 7/300 | kind=seed 时有多少个号转了这条。 | 3 |
| `detail.anchor.names` | array | 7/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 迷妹小卖部 |
| `detail.anchor.text` | str | 7/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 𝟑毛一片‼️薇尔卫生巾组合🉐𝟏𝟎𝟎片💰𝟑𝟒.𝟗补贴神🚗点击购买 |
| `detail.anchor.uids` | array | 7/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 6707136733 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType | 150/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 97/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 97/300 | 命中帖数 | 0 |
| `detail.bots.n_uids` | int | 97/300 | 涉及的搬运号个数 | 0 |
| `detail.bots.names` | array | 97/300 | 涉及的搬运号昵称（前 5 个） |  |
| `detail.bots.roster` | int | 97/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 97/300 | 命中帖占窗口帖数的比例 | 0.0 |
| `detail.bots.uids` | array | 97/300 | 涉及的搬运号 uid（前 8 个） |  |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '9036043179', 'n': 18, 'f… |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 61 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 5 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 14/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 9 |
| `detail.formations[].coverage` | float | 14/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 14/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {'3624237334': '机构排期'} |
| `detail.formations[].names` | array | 14/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 圈内八叔 |
| `detail.formations[].posts` | int | 14/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 9 |
| `detail.formations[].score` | float | 14/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.8 |
| `detail.formations[].span_h` | float | 14/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].tag` | str | 14/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 辛芷蕾ELLE名利场大片 |
| `detail.formations[].unlabelled` | int | 14/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 8 |
| `detail.kinds.动作` | int | 130/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 16 |
| `detail.kinds.品牌` | int | 122/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 16 |
| `detail.kinds.标签墙` | int | 41/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 2 |
| `detail.kinds.零赞` | int | 128/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 16 |
| `detail.noise.n_raw` | int | 97/300 | 剔除前参与判定的帖数 | 71 |
| `detail.noise.platform_share` | int | 97/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 97/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 97/300 | 剔除后保留比例（keep/n_raw） | 1.0 |
| `detail.repeaters[].name` | str | 97/300 | 昵称。 | 保持对生活的热爱啊 |
| `detail.repeaters[].overlap` | float | 97/300 | 与其他议题/账号的重合度。 | 0.164 |
| `detail.repeaters[].posts` | int | 97/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 97/300 | 样例正文。 | girls help girls, 不敢想象都是女生的世界该多么美好… |
| `detail.repeaters[].score` | float | 97/300 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 97/300 | 账号 uid。 | 7560394942 |
| `detail.samples[].mid` | str | 130/300 | 样例帖 mid。 | 5376532202916890 |
| `detail.samples[].score` | int | 130/300 | 该帖抽象分（模型分与词表分取大）。 | 4 |
| `detail.samples[].tags` | array | 130/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:链接 |
| `detail.samples[].text` | str | 130/300 | 前 80 字。 | [笑cry]被家狗双担拉进坤坤的抢票群发现这是纯抢票群🌚🙏完全gir… |
| `detail.batch.dup_groups[].low_n` | int | 7/300 | 同稿团里低粉/粉丝未知的号数。 | 3 |
| `detail.batch.dup_groups[].n_posts` | int | 7/300 | 同稿团里的帖数。 | 3 |
| `detail.batch.dup_groups[].n_uids` | int | 7/300 | 同稿团里的账号数。 | 3 |
| `detail.batch.dup_groups[].names` | array | 7/300 | 同稿团里的昵称（前 5 个）。 | 迷妹小卖部 |
| `detail.batch.dup_groups[].org_n` | int | 7/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 7/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 7/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 𝟑毛一片‼️薇尔卫生巾组合🉐𝟏𝟎𝟎片💰𝟑𝟒.𝟗补贴神🚗点击购买 |
| `detail.batch.dup_groups[].uids` | array | 7/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 6707136733 |
| `detail.batch.kinds.media` | int | 7/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 7/300 | 其余（粉丝 ≥100 且非机构）。 | 5 |
| `detail.batch.kinds.none` | int | 7/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 3 |
| `detail.batch.near_cases[].bucket_at` | int | 23/300 | near-miss 那个桶的起点（unix 秒）。 | 1797046200 |
| `detail.batch.near_cases[].coverage` | float | 23/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 23/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 23/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 23/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 89/300 | 簇内粉丝中位数。低=小号堆。 | 2632 |
| `detail.coordination.clusters[].n` | int | 89/300 | 簇内账号数。 | 18 |
| `detail.coordination.clusters[].names` | array | 89/300 | 簇内账号昵称列表。 | Hcy-鞠妍熙A |
| `detail.coordination.clusters[].root` | str | 89/300 | 簇的代表账号（社区标签）。 | 9036043179 |
| `detail.coordination.clusters[].seeds` | int | 89/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 89/300 | 簇内账号 uid 列表。 | 7713801412 |
| `detail.coordination.cross[].fans` | int | 35/300 | 跨帖号粉丝数。 | 30 |
| `detail.coordination.cross[].name` | str | 35/300 | 跨帖号昵称。 | 拳即权权即拳 |
| `detail.coordination.cross[].seeds` | int | 35/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 35/300 | 跨帖号 uid。 | 7849795207 |
| `detail.formations[].labelled.3624237334` | str | 7/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 机构排期 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 16/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 16/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 16/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 16/300 | 该同稿团的昵称（前 5 个）。 | 仪心仪意521 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 16/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 16/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 16/300 | 该同稿团的共同正文（前 50 字）。 | 网剧第一凤女超话期待赵昭仪大女主时安夏[爱你][爱你][爱你] |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 16/300 | 该同稿团的账号 uid。 | 7487736943 |

## spam.20261220

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 408 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261220 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | c3a9b14cc78bc2db4e35edbb254b1648e6… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797743263.5044029 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-20 13:07:43 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.comparable |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': -1.0, 'alarm': False, 's… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__GHG |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | -1.0 |
| `topic` | str | 300/300 | 议题名。 | GHG |
| `verdict` | str | 300/300 | 结论文字。 | 没有可比对象 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {} |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 0, 'n_nodes': 0, 'clus… |
| `detail.dense_thr` | float | 148/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 148/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 16, '品牌': 16, '零赞': 16} |
| `detail.max_age_h` | float | 81/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 72 |
| `detail.n_promo` | int | 148/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 16 |
| `detail.n_raw` | int | 37/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 8 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 70 |
| `detail.newest_age_h` | float | 99/300 | 近窗内最新一条的发布龄（小时） | 0.3 |
| `detail.noise` | object | 81/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 148/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 148/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.04 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 |  |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5377223721752762 |
| `detail.samples` | array | 148/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5376532202916890', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | -1.0 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 99/300 | 因发布时间超窗被排除的帖数 | 8 |
| `detail.thin` | bool | 37/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 148/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 没有可比对象 |
| `detail.windows_posts` | int | 81/300 | 判定实际用到的近窗帖数 | 578 |
| `detail.anchor.kind` | str | 9/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | dup |
| `detail.anchor.n_posts` | int | 9/300 | kind=text 时该号在本窗口发了多少条。 | 3 |
| `detail.anchor.n_uids` | int | 9/300 | kind=seed 时有多少个号转了这条。 | 3 |
| `detail.anchor.names` | array | 9/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 迷妹小卖部 |
| `detail.anchor.text` | str | 9/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 𝟑毛一片‼️薇尔卫生巾组合🉐𝟏𝟎𝟎片💰𝟑𝟒.𝟗补贴神🚗点击购买 |
| `detail.anchor.uids` | array | 9/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 6707136733 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 0 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 |  |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType | 150/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 |  |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 81/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 81/300 | 命中帖数 | 3 |
| `detail.bots.n_uids` | int | 81/300 | 涉及的搬运号个数 | 3 |
| `detail.bots.names` | array | 81/300 | 涉及的搬运号昵称（前 5 个） | 世界是一个巨大的提问箱 |
| `detail.bots.roster` | int | 81/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 81/300 | 命中帖占窗口帖数的比例 | 0.005 |
| `detail.bots.uids` | array | 81/300 | 涉及的搬运号 uid（前 8 个） | 6312570975 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 |  |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 |  |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 0 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 0 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 0 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 13/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 9 |
| `detail.formations[].coverage` | float | 13/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 13/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {'3624237334': '机构排期'} |
| `detail.formations[].names` | array | 13/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 圈内八叔 |
| `detail.formations[].posts` | int | 13/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 9 |
| `detail.formations[].score` | float | 13/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.8 |
| `detail.formations[].span_h` | float | 13/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].tag` | str | 13/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 辛芷蕾ELLE名利场大片 |
| `detail.formations[].unlabelled` | int | 13/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 8 |
| `detail.kinds.动作` | int | 132/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 16 |
| `detail.kinds.品牌` | int | 124/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 16 |
| `detail.kinds.标签墙` | int | 47/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 1 |
| `detail.kinds.零赞` | int | 129/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 16 |
| `detail.noise.n_raw` | int | 81/300 | 剔除前参与判定的帖数 | 578 |
| `detail.noise.platform_share` | int | 81/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 0 |
| `detail.noise.service_ads` | int | 81/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 81/300 | 剔除后保留比例（keep/n_raw） | 1.0 |
| `detail.repeaters[].name` | str | 81/300 | 昵称。 | 幸运的kky2026 |
| `detail.repeaters[].overlap` | float | 81/300 | 与其他议题/账号的重合度。 | 0.031 |
| `detail.repeaters[].posts` | int | 81/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 81/300 | 样例正文。 | 好受着漫画立刻改名叫男同性恋之家 |
| `detail.repeaters[].score` | float | 81/300 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 81/300 | 账号 uid。 | 7780480797 |
| `detail.samples[].mid` | str | 132/300 | 样例帖 mid。 | 5376532202916890 |
| `detail.samples[].score` | int | 132/300 | 该帖抽象分（模型分与词表分取大）。 | 4 |
| `detail.samples[].tags` | array | 132/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:链接 |
| `detail.samples[].text` | str | 132/300 | 前 80 字。 | [笑cry]被家狗双担拉进坤坤的抢票群发现这是纯抢票群🌚🙏完全gir… |
| `detail.batch.dup_groups[].low_n` | int | 9/300 | 同稿团里低粉/粉丝未知的号数。 | 3 |
| `detail.batch.dup_groups[].n_posts` | int | 9/300 | 同稿团里的帖数。 | 3 |
| `detail.batch.dup_groups[].n_uids` | int | 9/300 | 同稿团里的账号数。 | 3 |
| `detail.batch.dup_groups[].names` | array | 9/300 | 同稿团里的昵称（前 5 个）。 | 迷妹小卖部 |
| `detail.batch.dup_groups[].org_n` | int | 9/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 9/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 9/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 𝟑毛一片‼️薇尔卫生巾组合🉐𝟏𝟎𝟎片💰𝟑𝟒.𝟗补贴神🚗点击购买 |
| `detail.batch.dup_groups[].uids` | array | 9/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 6707136733 |
| `detail.batch.kinds.low` | int | 3/300 | 粉丝 0~99 的号数。 | 8 |
| `detail.batch.kinds.media` | int | 7/300 | 官方/机构号个数（verified 或名字像媒体）。 | 1 |
| `detail.batch.kinds.mid` | int | 9/300 | 其余（粉丝 ≥100 且非机构）。 | 5 |
| `detail.batch.kinds.none` | int | 7/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 3 |
| `detail.batch.near_cases[].bucket_at` | int | 28/300 | near-miss 那个桶的起点（unix 秒）。 | 1797681600 |
| `detail.batch.near_cases[].coverage` | float | 28/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 28/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 28/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 28/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.333 |
| `detail.coordination.clusters[].fans_median` | int | 70/300 | 簇内粉丝中位数。低=小号堆。 | 98 |
| `detail.coordination.clusters[].n` | int | 70/300 | 簇内账号数。 | 160 |
| `detail.coordination.clusters[].names` | array | 70/300 | 簇内账号昵称列表。 | 还有什么是爱能做到的吗 |
| `detail.coordination.clusters[].root` | str | 70/300 | 簇的代表账号（社区标签）。 | 9182511013 |
| `detail.coordination.clusters[].seeds` | int | 70/300 | 这簇共同转过的原帖条数。 | 1 |
| `detail.coordination.clusters[].uids` | array | 70/300 | 簇内账号 uid 列表。 | 6976508827 |
| `detail.coordination.cross[].fans` | int | 29/300 | 跨帖号粉丝数。 | 30 |
| `detail.coordination.cross[].name` | str | 29/300 | 跨帖号昵称。 | 拳即权权即拳 |
| `detail.coordination.cross[].seeds` | int | 29/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 29/300 | 跨帖号 uid。 | 7849795207 |
| `detail.formations[].labelled.3624237334` | str | 6/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 机构排期 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 22/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 22/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 22/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 22/300 | 该同稿团的昵称（前 5 个）。 | 春困小面 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 22/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 22/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 22/300 | 该同稿团的共同正文（前 50 字）。 | omg[泪奔][泪奔][泪奔] |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 22/300 | 该同稿团的账号 uid。 | 6658607254 |

## spam.20261221

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 888 条，抽样 300 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|
| `_det_day` | str | 300/300 | 检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。 | 20261221 |
| `_key` | str | 300/300 | 判据指纹：同一帖同一判据同内容只留一行（upsert）。 | b99c4005de0021027a43f1654739735860… |
| `at` | float | 300/300 | 写入时刻 unix 时间戳。 | 1797783388.0757096 |
| `at_iso` | str | 300/300 | 写入时刻可读形式。 | 2026-12-21 00:16:28 |
| `code` | str | 300/300 | 结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，会改措辞；`code` 给程序用，不改（2026-12-06） | no.signal |
| `detail` | object | 300/300 | 判据明细（结构随 module 变，见下面各 module 的子字段）。 | {'score': 0.0, 'alarm': False, 'si… |
| `hit` | bool | 300/300 | 这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。** | False |
| `mid` | str | 300/300 | 帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。 | __topic__彩礼 |
| `module` | str | 300/300 | 哪条判据写的这一行。同一集合里混着多条判据，按它过滤。 | spam |
| `score` | float | 300/300 | 该判据的分数。量纲随判据变，别跨判据比。 | 0.0 |
| `topic` | str | 300/300 | 议题名。 | 彩礼 |
| `verdict` | str | 300/300 | 结论文字。 | 无阵型 |
| `when_iso` | str | 300/300 | 原帖时间归一形式（旧记录可能为空）。 |  |
| `when_ts` | float | 300/300 | 原帖时间戳（0 = 解析失败）。 | 0.0 |
| `detail.alarm` | bool | 150/300 | 要不要推给人看（决策），与 `hit`（有证据，事实）分开。规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。 | False |
| `detail.anchor` | object | 150/300 | **这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。 | {} |
| `detail.anchor_offtopic` | bool | 1/300 | 锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。 | True |
| `detail.batch` | object | 150/300 | 批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。 | {'hit': False, 'hit_by': '', 'verd… |
| `detail.bots` | object | 150/300 | 已知搬运号对号结果：窗口里有多少帖是名单里的号发的 | {'n': 4, 'n_uids': 4, 'uids': ['28… |
| `detail.coordination` | object | 150/300 | 协同转发分析结果（`coordination()` 的输出）。 | {'n_seeds': 15, 'n_nodes': 127, 'c… |
| `detail.dense_thr` | float | 145/300 | 高度商业化阈值（≥ 判『推广话术密集』） | 0.6 |
| `detail.formations` | array | 150/300 | 识别出的阵型数组（空 = 没凑出阵型）。 |  |
| `detail.kinds` | object | 145/300 | 标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。 | {'动作': 12, '零赞': 11, '品牌': 9} |
| `detail.max_age_h` | float | 87/300 | 判定窗口上限（小时） | 168.0 |
| `detail.min_posts` | int | 150/300 | 最少帖数（不足只写『样本不足』） | 8 |
| `detail.n` | int | 150/300 | 进检测的帖数（议题结论行）。 | 400 |
| `detail.n_posts` | int | 150/300 | 窗口内帖数。 | 833 |
| `detail.n_promo` | int | 145/300 | 推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post） | 12 |
| `detail.n_raw` | int | 47/300 | 剔商业服务广告前的原始样本帖数（noise 段用） | 9 |
| `detail.n_uids` | int | 150/300 | 窗口内账号数。 | 771 |
| `detail.newest_age_h` | float | 99/300 | 近窗内最新一条的发布龄（小时） | 0.2 |
| `detail.noise` | object | 87/300 | 剔除计数对象：{"service_ads": n, "platform_share": n, "n_raw": n, "share": x} | {'service_ads': 0, 'platform_share… |
| `detail.note` | str | 145/300 | 口径提醒（软广判不出，需账号侧齐发证据） | 软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据 |
| `detail.ratio` | float | 145/300 | 推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。 | 0.03 |
| `detail.repeaters` | array | 150/300 | 重复账号数组（同一个人在多个议题里反复出现）。 | {'uid': '1553184325', 'name': 'zht… |
| `detail.sample_mids` | array | 150/300 | 判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。 | 5378308047114730 |
| `detail.samples` | array | 145/300 | 抽象分最高的帖（≤10 条），带 mid 可点回原文。 | {'mid': '5378318444005122', 'score… |
| `detail.score` | float | 150/300 | 该判据的分数。 | 0.0 |
| `detail.signals` | array | 150/300 | 命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。 |  |
| `detail.stale_dropped` | int | 99/300 | 因发布时间超窗被排除的帖数 | 17 |
| `detail.thin` | bool | 47/300 | 样本太薄标记（True = 可判性不足，结论不应被当判定） | True |
| `detail.thr` | float | 145/300 | 推广占比阈值（≥ 判『有推广痕迹』） | 0.35 |
| `detail.verdict` | str | 150/300 | 结论文字。 | 无阵型 |
| `detail.windows_posts` | int | 87/300 | 判定实际用到的近窗帖数 | 833 |
| `detail.anchor.kind` | str | 6/300 | 锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。 | dup |
| `detail.anchor.n_posts` | int | 6/300 | kind=text 时该号在本窗口发了多少条。 | 2 |
| `detail.anchor.n_uids` | int | 6/300 | kind=seed 时有多少个号转了这条。 | 2 |
| `detail.anchor.names` | array | 6/300 | 锚点那批号的昵称（与 detail.anchor.uids 对应） | 桃子捡漏 |
| `detail.anchor.text` | str | 6/300 | kind=text 时被复读的那段正文（剥过 `//@`）。 | 线下都还要25一包的[打脸]【3.8/包💥】淘淘氧棉卫生巾【3.8/… |
| `detail.anchor.uids` | array | 6/300 | kind=seed 时转这条的号列表（卡片按它取证据帖）。 | 5329511253 |
| `detail.batch.batch_names` | array | 150/300 | 连号段里的账号昵称。 |  |
| `detail.batch.batch_uids` | array | 150/300 | 连号段里的账号 uid。 |  |
| `detail.batch.bucket_at` | int | 150/300 | 命中的那个 30 分钟桶的起点（unix 秒）。 | 0 |
| `detail.batch.coverage` | float | 150/300 | 连号覆盖率：桶内落在同一个连号段里的账号占比。全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。 | 0.0 |
| `detail.batch.dispatch_groups` | array | 150/300 | 被判通稿分发的同稿组（不计入批次判据） |  |
| `detail.batch.dup_accounts` | int | 150/300 | 跨号同稿涉及的账号数。 | 0 |
| `detail.batch.dup_groups` | array | 150/300 | 同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。 |  |
| `detail.batch.dup_share` | float | 150/300 | 跨号同稿帖占桶内帖数的比例。 | 0.0 |
| `detail.batch.hit` | bool | 150/300 | 本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。 | False |
| `detail.batch.hit_by` | str | 150/300 | 哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。 |  |
| `detail.batch.kinds` | object | 150/300 | 桶内账号结构分布（media/low/none/mid 各自的个数）。 | {} |
| `detail.batch.long_span` | bool | 150/300 | 跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」； | False |
| `detail.batch.n_hit_buckets` | int | 150/300 | 窗口内命中桶的个数。 | 0 |
| `detail.batch.n_near` | int | 150/300 | near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。 | 4 |
| `detail.batch.near_cases` | array | 150/300 | near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。 | {'bucket_at': 1797208200, 'coverag… |
| `detail.batch.segments` | array | 150/300 | 连号段列表：[{start, end, n}]。 |  |
| `detail.batch.span_h` | NoneType | 150/300 | 这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身； |  |
| `detail.batch.span_unknown` | bool | 150/300 | 是否算不出跨度（缺 when）。算不出就不能说「一次齐发」； | False |
| `detail.batch.verdict` | str | 150/300 | 本地结论文字（固定字符串，数字都在下面的字段里）。 | 未见批次 |
| `detail.batch.vet` | object | 150/300 | 主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。 | {} |
| `detail.batch.vet_hit` | bool | 150/300 | **主页核验**（src/vetting.py）是否确认里面有自动化搬运号。同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。 | False |
| `detail.bots.hit` | bool | 87/300 | 是否够格报警（≥8 帖且占比 ≥15%） | False |
| `detail.bots.n` | int | 87/300 | 命中帖数 | 4 |
| `detail.bots.n_uids` | int | 87/300 | 涉及的搬运号个数 | 4 |
| `detail.bots.names` | array | 87/300 | 涉及的搬运号昵称（前 5 个） | 好人卡灰狼 |
| `detail.bots.roster` | int | 87/300 | 核验名单当前有多少个号 | 106 |
| `detail.bots.share` | float | 87/300 | 命中帖占窗口帖数的比例 | 0.005 |
| `detail.bots.uids` | array | 87/300 | 涉及的搬运号 uid（前 8 个） | 2848022412 |
| `detail.coordination.clusters` | array | 150/300 | 疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。 | {'root': '7644569430', 'n': 18, 'f… |
| `detail.coordination.cross` | array | 150/300 | 跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。 | {'uid': '7173112234', 'name': '马黛茶… |
| `detail.coordination.cross_low_n` | int | 150/300 | 其中粉丝 <100 的个数。2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。 | 0 |
| `detail.coordination.cross_n` | int | 150/300 | 跨帖号总数（不筛粉丝）。 | 4 |
| `detail.coordination.n_nodes` | int | 150/300 | 参与共转图的账号数。 | 127 |
| `detail.coordination.n_seeds` | int | 150/300 | 图里用到的原帖（seed）数。 | 15 |
| `detail.coordination.odd_accounts` | array | 150/300 | 异常号：粉少但跨多条原帖转发。 |  |
| `detail.formations[].accounts` | int | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.formations[].coverage` | float | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.0 |
| `detail.formations[].labelled` | object | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | {} |
| `detail.formations[].names` | array | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | S苏33 |
| `detail.formations[].posts` | int | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 9 |
| `detail.formations[].score` | float | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.4 |
| `detail.formations[].span_h` | float | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 0.6 |
| `detail.formations[].tag` | str | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 赵露思自由点全球品牌代言人 |
| `detail.formations[].unlabelled` | int | 11/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 4 |
| `detail.kinds.动作` | int | 125/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 12 |
| `detail.kinds.品牌` | int | 116/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 9 |
| `detail.kinds.标签墙` | int | 36/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 2 |
| `detail.kinds.零赞` | int | 119/300 | 按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。 | 11 |
| `detail.noise.n_raw` | int | 87/300 | 剔除前参与判定的帖数 | 836 |
| `detail.noise.platform_share` | int | 87/300 | 被判定为平台活动一键分享文案而剔除的帖数 | 3 |
| `detail.noise.service_ads` | int | 87/300 | 被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数 | 0 |
| `detail.noise.share` | float | 87/300 | 剔除后保留比例（keep/n_raw） | 0.996 |
| `detail.repeaters[].name` | str | 86/300 | 昵称。 | zhtttyzhttty |
| `detail.repeaters[].overlap` | float | 86/300 | 与其他议题/账号的重合度。 | 0.0 |
| `detail.repeaters[].posts` | int | 86/300 | 这个号在本议题里的帖数。 | 2 |
| `detail.repeaters[].sample` | str | 86/300 | 样例正文。 | #把试管婴儿当缺陷非蠢即坏#  确实蛮奇怪的，因为除非是本身有重大疾… |
| `detail.repeaters[].score` | float | 86/300 | 可疑分。 | 0.0 |
| `detail.repeaters[].uid` | str | 86/300 | 账号 uid。 | 1553184325 |
| `detail.samples[].mid` | str | 125/300 | 样例帖 mid。 | 5378318444005122 |
| `detail.samples[].score` | int | 125/300 | 该帖抽象分（模型分与词表分取大）。 | 3 |
| `detail.samples[].tags` | array | 125/300 | 该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。 | 动作:官宣 |
| `detail.samples[].text` | str | 125/300 | 前 80 字。 | 宝宝，我是真心想对你好的，彩礼的事情我们不急，对了，你爸妈那边婚礼资… |
| `detail.batch.dup_groups[].low_n` | int | 6/300 | 同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.dup_groups[].n_posts` | int | 6/300 | 同稿团里的帖数。 | 2 |
| `detail.batch.dup_groups[].n_uids` | int | 6/300 | 同稿团里的账号数。 | 2 |
| `detail.batch.dup_groups[].names` | array | 6/300 | 同稿团里的昵称（前 5 个）。 | 桃子捡漏 |
| `detail.batch.dup_groups[].org_n` | int | 6/300 | 同稿组内机构号数 | 0 |
| `detail.batch.dup_groups[].org_share` | float | 6/300 | 同稿组内机构号占比 | 0.0 |
| `detail.batch.dup_groups[].text` | str | 6/300 | 同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。 | 线下都还要25一包的[打脸]【3.8/包💥】淘淘氧棉卫生巾【3.8/… |
| `detail.batch.dup_groups[].uids` | array | 6/300 | 同稿团的账号 uid（monitor 用它做主页核验）。 | 5329511253 |
| `detail.batch.kinds.low` | int | 6/300 | 粉丝 0~99 的号数。 | 1 |
| `detail.batch.kinds.mid` | int | 6/300 | 其余（粉丝 ≥100 且非机构）。 | 1 |
| `detail.batch.kinds.none` | int | 5/300 | 粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。 | 7 |
| `detail.batch.near_cases[].bucket_at` | int | 22/300 | near-miss 那个桶的起点（unix 秒）。 | 1797208200 |
| `detail.batch.near_cases[].coverage` | float | 22/300 | 该桶的连号覆盖率。 | 0.0 |
| `detail.batch.near_cases[].dup_accounts` | int | 22/300 | 该桶的跨号同稿账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups` | array | 22/300 | 该桶的同稿团（结构同 detail.batch.dup_groups）。 | {'n_posts': 2, 'n_uids': 2, 'low_n… |
| `detail.batch.near_cases[].strength` | float | 22/300 | 像的程度 0~1（用于排序，不是概率）。 | 0.5 |
| `detail.coordination.clusters[].fans_median` | int | 71/300 | 簇内粉丝中位数。低=小号堆。 | 270 |
| `detail.coordination.clusters[].n` | int | 71/300 | 簇内账号数。 | 18 |
| `detail.coordination.clusters[].names` | array | 71/300 | 簇内账号昵称列表。 | 奇迹2006 |
| `detail.coordination.clusters[].root` | str | 71/300 | 簇的代表账号（社区标签）。 | 7644569430 |
| `detail.coordination.clusters[].seeds` | int | 71/300 | 这簇共同转过的原帖条数。 | 2 |
| `detail.coordination.clusters[].uids` | array | 71/300 | 簇内账号 uid 列表。 | 2185727472 |
| `detail.coordination.cross[].fans` | int | 16/300 | 跨帖号粉丝数。 | 15 |
| `detail.coordination.cross[].name` | str | 16/300 | 跨帖号昵称。 | 马黛茶圣徒 |
| `detail.coordination.cross[].seeds` | int | 16/300 | 它出现在多少条原帖下（≥2 才进这个列表）。 | 2 |
| `detail.coordination.cross[].uid` | str | 16/300 | 跨帖号 uid。 | 7173112234 |
| `detail.formations[].labelled.3624237334` | str | 5/300 | 阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段 | 机构排期 |
| `detail.batch.near_cases[].dup_groups[].low_n` | int | 17/300 | 该同稿团里低粉/粉丝未知的号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_posts` | int | 17/300 | 该同稿团的帖数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].n_uids` | int | 17/300 | 该同稿团的账号数。 | 2 |
| `detail.batch.near_cases[].dup_groups[].names` | array | 17/300 | 该同稿团的昵称（前 5 个）。 | 达克鸭唐 |
| `detail.batch.near_cases[].dup_groups[].org_n` | int | 17/300 | 近邻同稿组的机构号数 | 0 |
| `detail.batch.near_cases[].dup_groups[].org_share` | float | 17/300 | 近邻同稿组机构号占比 | 0.0 |
| `detail.batch.near_cases[].dup_groups[].text` | str | 17/300 | 该同稿团的共同正文（前 50 字）。 | 女子收420万元彩礼结婚不到一年就离婚，男方起诉返还，女方卡里仅90… |
| `detail.batch.near_cases[].dup_groups[].uids` | array | 17/300 | 该同稿团的账号 uid。 | 7519706333 |

## spam.cursors

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## spam.obs

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## spam.opinion

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## spam.post_stats

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## spam.posts

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## spam.runs

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## spam.seeds

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

## spam.verdicts

水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。

共 0 条，抽样 0 条统计字段。

| 字段 | 类型 | 覆盖率 | 含义 | 示例 |
|---|---|---|---|---|

