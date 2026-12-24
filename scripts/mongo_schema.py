#!/usr/bin/env python
"""从库里实时读结构，生成字段说明文档。

    python -m scripts.mongo_schema              # 写到 docs/mongo_schema.md
    python -m scripts.mongo_schema --stdout     # 打到屏幕
    python -m scripts.mongo_schema --check      # 只检查、不写文件：有字段没登记就返回 1

## 为什么要「生成」而不是「手写」

手写的字段说明一定会烂：MongoDB 是 schemaless，加一个字段不用改任何声明，
文档不会报错、测试不会报错 —— 只是半年后没人知道 `detail.likes_floor` 是什么。
所以这里反过来：**结构从库里读**，含义从 `FIELD_DOC` 读，两边对不上就打 ⚠。

    ⚠ 表示「库里有、FIELD_DOC 里没登记」—— 加字段的人忘了写说明。
    出现 ⚠ 时 `--check` 返回 1，可以挂进自检。

## 语义说明的维护

`FIELD_DOC` 的键是 (库, 集合) 或 (库, "*")（按日期命名的集合，如 `whistle.20261114`）；
值是 {字段路径: 说明}。字段路径用 `.` 连接，数组里的对象用 `[]`，例如
`detail.evidence.target[].mid`。
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_uri        # noqa: E402

DBS = ("monitor", "whistle", "rumor", "spam")
SAMPLE = 300          # 每个集合最多看多少条来统计字段
SKIP_COLL = ("system.",)   # Mongo 自己给时序集合建的内部集合

# ---------------------------------------------------------------- 集合说明
# (库, 集合) → 这个集合是干什么的、谁写的
COLL_DOC: dict[tuple[str, str], str] = {
    ("monitor", "event_ids"):
        "事件 ID：同一「实体 + 动作」在 72 小时内算同一轮（`e:<sha1>`）。"
        "存在理由：一件事会被切成几百个热搜词条（梁杰财一案 7 天 267 个词条），"
        "按词条统计读者看到的是十几件不相干的事，这一层把说法压回事件（2026-12-10）",
    ("monitor", "causal_fams"):
        "解释族跨卡累积池：一张卡只抓 1 页、族要出现 ≥2 次才列，所以把每次算出的族"
        "累加到这里，第二张卡就能看到「累计」（零额外请求）",
    ("monitor", "card_cursors"): "出卡游标：每个词/议题的水位线（上一次出卡的最大发布时间），新卡只统计水位线之后的帖；连续 7 天无新增才出「无新增」台账（2026-12-01）",
    ("monitor", "evidence_queue"): "证据卡排队：窗口外产生的报警先登记，进窗口再出卡（一张都不能丢）",
    ("monitor", "hot_signal"): "词条连续采样：每个热榜词每轮一行的打榜/控评指标（时序，metaField meta.word）",
    ("monitor", "comments"): "评论区采样：按分钟级靠近「刚发出来、评论在涨」的帖，存评论原文（协同检测的原料）",
    ("monitor", "mood_hist"): "情绪读数的历史（每张卡一条）：负面占比、可判条数、引擎版本。够 3 条才能算「本议题常态」，卡上那句「与常态比」读的就是它（2026-12-08）",
    ("monitor", "comment_probe"): "评论区观测的每帖摘要：抓了几条、几个号、控评组、零赞占比、"
                                   "粉丝中位。`scripts/comment_probe.py` 每轮写一条，供卡片与查询直接用",
    ("monitor", "dup_vet"): "同稿核验留痕：每个议题每轮的同稿组 + 主页核验结论（matrix/batch/ambient/copy）",
    ("monitor", "demog_cache"):
        "号画像缓存（原来是一个 9.4 MB 的 `data/vet/demog.json`，2026-12-11 迁到库里）："
        "键 `d:<uid>` 存属性明细（性别/生日/属地/注册日）、`p:<uid>` 存领域画像。"
        "换成集合的理由：多进程同时补画像时整份读-整份写会互相抹掉（同 `accounts.json` 那类 bug），"
        "而且没法按 uid 查/按时间清。`src/evidence/demog_store.py` 读写，"
        "`scripts/migrate_demog.py` 做迁移。",

    ("monitor", "posts"): "抓到的帖（正文 + 互动数 + 作者属性）。唯一的事实来源，"
                          "所有检测都从它取数。`monitor.py` 的 `add_posts` 写。",
    ("monitor", "verdicts"): "逐帖检测结果，一条帖×一条判据一行，**可覆盖**（同一帖同一判据"
                             "重跑会更新而不是追加）。`save_verdict` 写。",
    ("monitor", "rounds"): "每轮每议题的结论流水（议题级），**不覆盖** —— 要看趋势就得留每一轮。",
    ("monitor", "runs"): "每轮运行的元信息：抓多少、检多少、命中多少、耗时、限速闸门状态。",
    ("monitor", "seeds"): "拉过转发链的种子帖，带冷却时间（同一个种子 6 小时内不重复拉）。",
    ("monitor", "watched"): "关注队列：哪些帖要定期回访攒热度点。热帖和检测命中的帖自动进。",
    ("monitor", "obs"): "**时序集合**。议题级指标每轮一条，不去重 —— 这是「议题怎么长起来的」的原料。",
    ("monitor", "post_stats"): "**时序集合**。单帖热度快照，一次回访一个点："
                               "转评赞 + 账号广度 + 账号属性。",
    ("monitor", "pics"): "图片感知哈希（dHash）：同图被换号重传时用来认出是同一张",
    ("monitor", "opinion"): "**时序集合**。舆情桶序列：每 30 分钟一格的「新增帖数/新号/褒贬占比」"
                            "外加和自身基线的偏离（z）。`scripts/opinion_series.py` 写。"
                            "和 `obs` 的区别：obs 是一轮的横截面（400 条窗口，只增不减），"
                            "opinion 是一格时间窗的新增（可增可减）。",
    ("monitor", "campaigns"): "战役台账：`(靶子, 叙事簇)` 跨天累积。账号是消耗品、战役才是资产 —— "
                               "对方每年换一批号，但「打谁、讲哪版」换不掉。`src/campaign.py` 写，"
                               "`scripts/campaign_watch.py` 与 monitor 第 ⑤ 段共用 `scan_ledger()`。",
    ("monitor", "hot_items"): "热搜榜快照：每 5 分钟一拍，一拍一行（`ts/word/rank/query`）。"
                               "榜面**没有热度数字**，热度只能用排名当代理。`hot_watch.py` 写。",
    ("monitor", "hot_posts"): "热榜词的搜帖结果（独立集合，不写 `posts` 以免污染议题统计）。"
                              "用来算「同一个号出现在多少个不相关的热搜词下」。",
    ("monitor", "hot_claim_leads"): "热词「待核线索」：从热榜词及邻近词语料里找纠正帖、"
                                     "身份组合分歧、事实字段分歧和对抗性说法对；只产出线索，"
                                     "不下谣言结论。`scripts/hot_claim_watch.py` 写。",
    ("monitor", "hot_claim_runs"): "热词线索的每轮运行记录（选词、lead/drop 统计、"
                                    "热词覆盖汇总）；`scripts/hot_claim_watch.py` 写。",
    ("monitor", "hot_claim_coverage"): "热词覆盖审计：每个热词在 hot_posts/posts/verdicts/"
                                        "hot_claim_leads 里各有多少覆盖，标出未覆盖原因。",
    ("monitor", "early_candidates"): "早期待核雷达候选：非热搜采集窗口内新颖、但尚未进入热榜/监测词的对象；"
                                      "按词聚合、同一批帖重叠聚簇，只用于排序，不下谣言结论。"
                                      "`scripts/early_watch.py` 写。",
    ("monitor", "early_alerts"): "早期待核雷达已发出的告警：每个代表词一条（按 term 去重），"
                                  "记录当日名额、分数、帖/号数和报告路径，防止重复出报告。",
    ("monitor", "early_runs"): "早期待核雷达的每轮运行记录（窗口/背景帖数、过滤原因、候选与预警统计）。"
                                 "`scripts/early_watch.py` 写。",
    ("monitor", "early_verifications"): "早期待核线索的 L2 核验单：抽出的具体断言、本地/现场证据、"
                                          "可执行核查动作与人工结论记录；`scripts/early_verify.py` 写。"
                                          "这是证据档位，不是自动谣言判定。",
    ("monitor", "early_labels"): "早期待核雷达的历史标签集：事后已核实/已复盘的条目及保守可知时刻，"
                                  "供无未来泄漏回放评估使用；`scripts/early_labels.py` 从 factlib、"
                                  "cases/early.yaml 和本地核验单导入；人工/盲审标注由 early_research 的 "
                                  "audit-label 写入，保留样本权重与可知时刻，不自动定性。",
    ("monitor", "early_audit_samples"): "早期风险预测研究线的无偏盲审样本：从 posts 的完整抓取窗口按 seed+mid 哈希抽样，"
                                       "保留 selection_prob/frame_n 供逆概率校正；不自动改变生产候选；"
                                       "`scripts/early_research.py audit-sample --write` 写。",
    ("monitor", "early_research_snapshots"): "早期风险预测研究线的 prediction-time 快照：只读 as-of 之前已经发布且已经抓取的"
                                            "帖子/评论/转发边/画像/热度点；不是生产卡，也不用于自动定性；"
                                            "`scripts/early_research.py snapshot --write` 写。",
    ("monitor", "early_label_links"): "研究线的 factlib 标签到帖子 mid 的严格链接：只接受 FactBase 严格命中且 "
                                      "fetched_at < label_at；软匹配不入库，供 baseline 构造无未来泄漏快照。",
    ("monitor", "script_usage"): "scripts/ 目录脚本的使用次数：每个规范化脚本路径一条，"
                                  "`src/script_usage.py` 在进程内缓冲后用批量 `$inc` upsert 写入；"
                                  "记录累计次数、首末使用时刻和最近上报 pid，不影响脚本结果。",

    ("monitor", "users"): "账号维表（慢变维）：uid → 最近一次核验到的粉丝数/微博数/发帖节奏/档位。"
                          "事实表 `posts` 里那份 `followers` 是采集时的快照，缺 24%；"
                          "判据要判断「这个号是不是低粉新号」时应以维表为准。"
                          "`src/vetting.py` 的 `apply_vet` 与 `scripts/backfill_followers.py` 写。",
    ("monitor", "login_check"): "登录态体检台账：每查一次写一行（`ok/age_days/left_days`）。"
                                "Cookie 失效不报错、只静默停摆，靠这张表提前发现。"
                                "`scripts/login_check.py` 写。",
    ("monitor", "heartbeat"): "**心跳台账**：每个常驻任务一行（`_id` = 任务名），每轮结束覆盖写。"
                              "存在的理由：`at` 一直新鲜**不等于**在干活 —— 抓取函数抛 NameError "
                              "空转两天、Cookie 失效空转 14.8 天，两次都是「活着但零产出」。"
                              "所以判异常有两条：太旧，或连续 N 轮 `items_out == 0`。"
                              "`src/heartbeat.py` 写，`bash scripts/sched.sh status` 看。",
    ("monitor", "cursors"): "每议题的增量游标（跑到第几轮、上次看到的 mid/页码）。",    ("monitor", "counters"): "全局自增计数（run id 之类）。",
    ("whistle", "*"): "狗哨线的检测明细，一个集合 = 一个检测日（`whistle.20261114`）。"
                      "`module` 区分四条判据：`whistle`（议题结论）/`presup`（逐帖预设）"
                      "/`irony`（逐帖反讽）/`attitude`（逐帖态度）。**不命中的也存。**",
    ("rumor", "*"): "谣言线的检测明细，一个集合 = 一个检测日。`module` 区分 `rumor`（断言核验）"
                    "和（历史遗留的）`early`（早期谣言）。",
    ("spam", "*"): "水军线的检测明细，一个集合 = 一个检测日。`module` 恒为 `spam`。",
}

# ---------------------------------------------------------------- 字段说明
FIELD_DOC: dict[tuple[str, str], dict[str, str]] = {
    ("monitor", "event_ids"): {
        "_id": "`e:` + sha1(实体|动作|首日)[:12]，可复现、不含随机。",
        "entity": "实体（目前来自榜单标签剥出的主体，`src/subject_extract.py`）。",
        "act": "动作（`src/eventid.ACTIONS` 词表，按严重度取主作用）。",
        "n": "这一轮累计帖数（`$inc`，不覆盖）。",
        "first_at": "这一轮最早的发布时间（unix）。",
        "last_at": "这一轮最近的发布时间；超过 72 小时没有新帖即视为闭合，再来新帖会开新轮。",
        "uids": "参与这一轮的账号（最多存 200 个，`$addToSet`）。",
        "examples": "示例正文（≤80 字，最多 3 条）。",
        "last_act_dt": "TTL 锚点（BSON UTC 日期）：每续一轮就推到当前时刻；"
                       "`ttl_last_act` 索引 30 天过期 —— 过期的是「30 天没再出现的轮次」，"
                       "不是老事件本身（2026-12-10 建）。",
    },
    ("monitor", "causal_fams"): {
        "_id": "词条|族键（归一化）",
        "word": "词条",
        "fam": "归一化的解释短语",
        "n": "累计出现次数",
        "first": "最早出现时间（发布时间，UTC）",
        "last": "最近出现时间",
        "example": "示例原句（≤80 字）",
        "day": "本次出卡日",
        "approx": "true = 该行时间是「我们首见它」的时刻（发布时刻读不出来时的兜底）",
        "c": "评论票（支持/反驳/追问合计）",
    },
    ("monitor", "topic_seen"): {
        "topic": "议题名",
        "last_at": "上一次被判定的 unix 时间（`pick_topics` 按它做最久未判优先）",
    },
    ("monitor", "nonhot_seen"): {
        "_id": "轮转键：`acct:<uid>` / `kw:<词>` / `tag:<议题>:<标签>`",
        "kind": "来源类型：acct / kw / tag",
        "uid": "账号轮转时的 uid（kind=acct）",
        "name": "账号显示名（kind=acct）",
        "word": "监测词（kind=kw）",
        "topic": "Hashtag 对应议题（kind=tag）",
        "tag": "话题标签，不含 #（kind=tag）",
        "last_at": "上一次成功抓取的 unix 时间；nonhot_watch 按它做最久未抓优先",
        "rounds": "累计成功抓取轮数（每成功一轮 +1）",
    },
    ("monitor", "nonhot_accounts"): {
        "_id": "账号 uid（字符串，同时是文档主键）",
        "uid": "账号 uid（与 _id 相同）",
        "name": "微博显示名（同步时更新）",
        "why": "来源：sources / experts / following:<采集号uid> / manual；"
               "nonhot_follows 只清理 following:<该采集号> 来源里已取关的条目",
        "added_at": "首次入库的 unix 时间",
        "updated_at": "最近一次同步或改名的 unix 时间",
    },
    ("monitor", "hot_claim_leads"): {
        "_id": "`<day>:<query>`（同一天同一热词覆盖写）",
        "day": "检测日 YYYYMMDD（CST）",
        "generated_at": "生成时刻（unix 秒）",
        "query": "热词查询词（剥掉 #）",
        "word": "热榜原文展示词",
        "best_rank": "窗口内最好名次；没有榜面记录时为空",
        "snapshots": "窗口内出现的榜面快照数",
        "hot_first_ts": "窗口内首次上榜的 unix 时间",
        "hot_last_ts": "窗口内最近上榜的 unix 时间",
        "boards": "出现过的榜单名列表",
        "neighbors": "同轮检索到的邻近热词列表",
        "n_posts": "参与分析的去重帖子数（热词 + 邻近词）",
        "n_uids": "参与分析的去重账号数",
        "n_clusters": "说法簇总数",
        "n_corrections": "纠正/否认/同名线索帖数",
        "n_pairs": "严格对抗性说法对数",
        "n_loose_pairs": "弱证据对抗性说法对数",
        "status": "`lead` 或 `dropped`",
        "drop_reason": "丢弃原因：no_posts/few_posts/few_uids/no_conflict_evidence",
        "lead": "true = 形成待核线索（不是谣言结论）",
        "lead_reasons": "触发的线索类型列表",
        "report_path": "写盘报告相对路径（仅 write 且 lead 时）",
        "clusters": "主要说法簇",
        "clusters[].cid": "簇 ID",
        "clusters[].rep": "代表句（截断）",
        "clusters[].n_posts": "簇内帖子数",
        "clusters[].n_uids": "簇内账号数",
        "clusters[].variants": "措辞变体数",
        "clusters[].first": "簇内最早发布时间",
        "clusters[].last": "簇内最近发布时间",
        "clusters[].words": "出现的来源词列表",
        "clusters[].sample_mid": "样例帖 mid",
        "clusters[].sample_link": "样例帖链接（由 endpoints 模板生成）",
        "identity": "身份组合分歧线索",
        "identity.ambiguous": "true = 至少两组身份组合或同帖两个强字段值",
        "identity.n_profiles": "身份组合数",
        "identity.profiles": "身份组合样例（最多 6 组）",
        "identity.profiles[].fields": "抽取到的事实字段（year/province/score/school/age/exam）",
        "identity.profiles[].fields.*": "某事实字段的取值列表",
        "identity.profiles[].n_posts": "该组合帖数",
        "identity.profiles[].n_uids": "该组合账号数",
        "identity.profiles[].mids": "该组合样例 mid 列表",
        "identity.profiles[].sample": "样例正文（截断）",
        "facets": "事实字段在不同帖子里的取值分布（最多 6 个字段）",
        "facets[].facet": "字段 key（year/province/score/school/age/exam）",
        "facets[].label": "字段中文名",
        "facets[].n_values": "不同取值数",
        "facets[].values": "取值分布（按频次）",
        "facets[].values[].value": "字段值",
        "facets[].values[].n": "出现帖数",
        "facets[].values[].n_uids": "出现账号数",
        "facets[].values[].mids": "样例 mid",
        "facets[].values[].sample": "样例正文（截断）",
        "pairs": "严格对抗性说法对（数字锚点 + 否定）",
        "pairs[].why": "判成对抗对的原因（否定词/贴近的锚点）",
        "pairs[].overlap": "两边文本相似度（Jaccard）",
        "pairs[].anchors": "共享数字锚点",
        "pairs[].pos": "未否定一侧的说法摘要",
        "pairs[].pos.rep": "代表句（截 80 字）",
        "pairs[].pos.n_posts": "该侧帖数",
        "pairs[].pos.n_uids": "该侧账号数",
        "pairs[].pos.first": "该侧最早帖时间",
        "pairs[].pos.names": "该侧样例昵称",
        "pairs[].neg": "否定一侧的说法摘要",
        "pairs[].neg.rep": "代表句（截 80 字）",
        "pairs[].neg.n_posts": "该侧帖数",
        "pairs[].neg.n_uids": "该侧账号数",
        "pairs[].neg.first": "该侧最早帖时间",
        "pairs[].neg.names": "该侧样例昵称",
        "loose_pairs": "弱证据对抗性说法对（句首否定）",
        "loose_pairs[].why": "判成弱证据对的原因",
        "loose_pairs[].overlap": "两边文本相似度",
        "loose_pairs[].anchors": "共享数字锚点",
        "loose_pairs[].pos": "未否定一侧摘要（字段同 pairs[].pos）",
        "loose_pairs[].pos.*": "字段同 pairs[].pos（rep/n_posts/n_uids/first/names）",
        "loose_pairs[].neg": "否定一侧摘要（字段同 pairs[].neg）",
        "loose_pairs[].neg.*": "字段同 pairs[].neg（rep/n_posts/n_uids/first/names）",
        "corrections": "纠正/否认/同名线索原帖样例",
        "corrections[].mid": "帖子 mid",
        "corrections[].uid": "作者 uid",
        "corrections[].name": "作者昵称",
        "corrections[].word": "来源词",
        "corrections[].text": "正文（截 280 字）",
        "corrections[].pub_ts": "发布时间",
        "corrections[].likes": "点赞数",
        "corrections[].link": "帖子链接",
    },
    ("monitor", "hot_claim_runs"): {
        "_id": "`<day>:<int(timestamp)>`",
        "day": "检测日 YYYYMMDD",
        "generated_at": "运行时刻（unix）",
        "since_hours": "热榜回看小时数",
        "hot_total": "窗口内热词总数",
        "selected": "本轮分析的热词数",
        "leads": "形成待核线索的数量",
        "dropped": "丢弃数量",
        "drop_reasons": "`{原因: 数量}`",
        "drop_reasons.*": "某丢弃原因的数量",
        "selected_queries": "本轮选中的热词列表",
        "seed_word": "--word 指定的种子词（没有则 null）",
        "coverage": "覆盖汇总",
        "coverage.hot_total": "热词总数",
        "coverage.with_hot_posts": "窗口内有热帖的热词数",
        "coverage.in_posts": "已进入 posts 的热词数",
        "coverage.in_verdicts": "已有检测判定的热词数",
        "coverage.claim_leads": "已有线索的热词数",
        "coverage.covered": "已有覆盖的热词数",
        "coverage.uncovered": "有热帖但未进入任何队列的热词数",
        "coverage.no_hot_posts": "窗口内没有热帖的热词数",
        "coverage_rows": "每个热词的覆盖行（字段同 hot_claim_coverage）",
        "coverage_rows[].query": "热词查询词",
        "coverage_rows[].best_rank": "最好名次",
        "coverage_rows[].snapshots": "榜面快照数",
        "coverage_rows[].boards": "榜单列表",
        "coverage_rows[].hot_posts_n": "窗口内 hot_posts 条数",
        "coverage_rows[].posts_n": "posts 里 topic == query 的条数",
        "coverage_rows[].verdicts_n": "verdicts 里 topic == query 的条数",
        "coverage_rows[].claim_lead": "是否已有线索",
        "coverage_rows[].selected": "本轮是否被选中分析",
        "coverage_rows[].status": "claim_lead/covered/uncovered/no_hot_posts",
    },
    ("monitor", "hot_claim_coverage"): {
        "_id": "`<day>:<query>`",
        "day": "检测日 YYYYMMDD",
        "generated_at": "生成时刻（unix）",
        "since_hours": "热榜回看小时数",
        "query": "热词查询词",
        "best_rank": "窗口内最好名次",
        "snapshots": "窗口内榜面快照数",
        "boards": "出现的榜单列表",
        "hot_posts_n": "窗口内 hot_posts 条数",
        "posts_n": "posts 里 topic == query 的条数",
        "verdicts_n": "verdicts 里 topic == query 的条数",
        "claim_lead": "是否已有待核线索",
        "selected": "本轮是否被选中分析",
        "status": "claim_lead/covered/uncovered/no_hot_posts",
    },
    ("monitor", "early_candidates"): {
        "_id": "代表词（term）；同簇覆盖写",
        "term": "候选代表词",
        "day": "候选生成日 YYYYMMDD（CST）",
        "generated_at": "最近一轮生成时刻（unix）",
        "first_seen": "最早一次在采集窗口里见到该词的抓取时刻（unix）",
        "first_pub": "该词最早出现帖的发布时间（unix），读不出时为 0",
        "last_seen": "最近一次见到该词的抓取时刻（unix）",
        "n": "窗口内该词代表簇的帖数",
        "uids": "窗口内该词代表簇的账号数",
        "bg": "背景窗口（去重后）该词出现帖数",
        "novelty": "新颖度（窗口/背景的极值归一化，0~1）",
        "score": "排序分数：novelty × min(uids,20) × (1 + min(n,20)/20)",
        "members": "同簇词列表（同一批帖重叠 ≥80% 聚类）",
        "n_members": "同簇词数量",
        "sources": "采集来源分布 `{来源: 帖数}`（nonhot_account/nonhot_word/nonhot_hashtag）",
        "sources.*": "某来源的帖数",
        "topics": "所属议题分布 `{议题: 帖数}`；空字符串为未归类",
        "topics.*": "某议题的帖数",
        "samples": "最多 3 条样例帖（按窗口内抓取时刻排序）",
        "samples[].mid": "帖子 mid",
        "samples[].uid": "作者 uid",
        "samples[].name": "作者昵称",
        "samples[].text": "正文（截 280 字）",
        "samples[].src": "采集来源",
        "samples[].topic": "对应议题（可空）",
        "samples[].fetched_at": "抓取时刻（unix）",
        "samples[].pub_ts": "发布时间（unix）",
        "status": "watch/alerted；只有 alert 模式命中且未被每日名额挡住才为 alerted",
        "alert_day": "最近一次发出告警的日期 YYYYMMDD；未告警为空",
        "report_path": "告警报告相对路径（仅 alerted 时）",
        "window_s": "本轮窗口秒数",
        "background_s": "本轮背景窗口秒数",
        "rounds": "累计看到并写入该候选的轮数",
        "hot_first_ts": "该词最近一次进入热榜的首见时刻（unix，可空）",
        "term_tag_hits": "该代表词在话题标签中出现的窗口帖数（代表词选择第一优先级）",
        "term_quality": "代表词质量分（拉丁品牌/事件实体加分，纯地名降分）",
        "representative_reason": "为什么同簇选它做代表词（可审计）",
        "verification": "最近一次 L2 核验摘要（`scripts/early_verify.py` 写）",
        "verification.claim_id": "断言内容哈希（subject+text），同一断言跨日期稳定",
        "verification.claim_title": "卡片的可读主体标题",
        "verification.status": "confirmed/refuted/conflicting/unverified/uncheckable",
        "verification.status_label": "证据档位中文标签",
        "verification.status_source": "human/local：人工结论优先，否则为本地证据档位",
        "verification.auto_status": "不看人工结论时的本地证据档位",
        "verification.stop_reason": "当前为何停止继续检索",
        "verification.web_status": "not_run/ok/failed：外部检索状态",
        "verification.web_hit_count": "外部检索返回的线索条数",
        "verification.checked_at": "最近核验时刻（unix）",
        "verification.claim_text": "核验单抽出的具体断言",
        "verification.claim_score": "断言核查价值分",
        "verification.report_path": "统一 claim 卡相对路径 article/evidence/<day>/claim/claim-早期线索-*.md",
        "verification.selection": "核验时雷达入选依据（代表词/窗口/新颖度/排序分/选择理由）",
        "verification.selection.term": "核验时的雷达代表词",
        "verification.selection.status": "候选状态 watch/alerted",
        "verification.selection.members": "同簇词列表",
        "verification.selection.n": "窗口帖数",
        "verification.selection.uids": "窗口账号数",
        "verification.selection.bg": "背景帖数",
        "verification.selection.novelty": "新颖度",
        "verification.selection.score": "雷达排序分",
        "verification.selection.first_seen": "首次抓取时刻（unix）",
        "verification.selection.first_pub": "最早发布时刻（unix）",
        "verification.selection.generated_at": "候选生成时刻（unix）",
        "verification.selection.term_tag_hits": "代表词 hashtag 命中数",
        "verification.selection.term_quality": "代表词质量分",
        "verification.selection.representative_reason": "代表词选择理由",
        "verification.selection.term_source": "代表词来源：radar 或 claim_correction（旧地名候选按断言主体修正）",
        "verification.selection.legacy_term": "已弃用的旧雷达代表词（term_source=claim_correction 时保留审计）",
        "verification.features": "断言级特征（断言分/谓词/可检验/样本/证据计数；不是概率）",
        "verification.features.claim_score": "断言核查价值分",
        "verification.features.claim_predicates": "可核查谓词列表",
        "verification.features.predicate_count": "谓词数量",
        "verification.features.checkable": "是否有可检验断言",
        "verification.features.claim_has_geo_subject": "断言主体是否纯地名",
        "verification.features.sample_count": "参与核验的样本数",
        "verification.features.unique_uids": "样本去重账号数",
        "verification.features.evidence_count": "本地证据条数",
        "verification.features.fact_hit_count": "事实库命中条数",
        "verification.features.web_hit_count": "外部检索相关线索条数",
        "verification.features.referent_count": "可检验指称数",
        "verification.features.is_rumor_verdict": "恒为 false：雷达与核验不是谣言判定",
        "verification.verdict": "人工结论 confirmed/refuted/conflicting/unresolved/uncheckable（空=未记录）",
        "verification.verdict_label": "人工结论中文标签",
        "verification.verdict_note": "人工结论说明",
        "verification.evidence_url": "人工结论的证据链接",
        "verification.verifier": "核验人",
        "verification.verdict_at": "人工结论记录时刻（unix）",
    },
    ("monitor", "early_alerts"): {
        "_id": "代表词 term（同一词只告警一次）",
        "term": "代表词",
        "day": "告警日 YYYYMMDD（CST）",
        "alerted_at": "告警时刻（unix）",
        "score": "告警分数",
        "n": "告警时窗口内帖数",
        "uids": "告警时窗口内账号数",
        "first_seen": "该词最早抓取时刻（unix）",
        "first_pub": "该词最早发布时刻（unix）",
        "report_path": "告警报告相对路径 article/evidence/<day>/claim/early-<term>.md",
        "window_s": "告警窗口秒数",
        "background_s": "告警背景窗口秒数",
    },
    ("monitor", "early_runs"): {
        "_id": "`<day>:<int(timestamp)>`",
        "day": "运行日 YYYYMMDD（CST）",
        "generated_at": "运行时刻（unix）",
        "mode": "shadow/alert",
        "window_s": "窗口秒数",
        "background_s": "背景窗口秒数",
        "docs_total": "window+background 去重后的帖子数",
        "docs_window": "窗口内帖子数",
        "docs_background": "背景窗口内帖子数",
        "terms_window": "窗口内抽出的候选词数",
        "terms_background": "背景窗口抽出的候选词数",
        "novel": "新颖度过滤后词数",
        "kept_terms": "通过榜单/词形过滤后的词数",
        "clusters": "最终簇数",
        "dropped": "过滤原因计数 `{原因: 数量}`",
        "dropped.*": "某过滤原因的计数（on_board/term_filter/on_board_context）",
        "dropped.on_board_context": "整簇与已上榜长实体共享 ≥50% 帖且该实体出现在标签中，判为旧热点碎片而丢弃",
        "max_score": "本轮最高候选分数",
        "write": "是否写库（true 表示非 dry）",
        "eligible": "达到 alert_score_min 的候选簇数",
        "alerts": "本轮实际发出的告警数",
        "alert_terms": "本轮实际发出告警的代表词列表",
        "deferred": "因每日名额/已告警而暂缓的候选词列表",
        "alerted_today": "本轮结束后当天累计告警数",
    },
    ("monitor", "early_verifications"): {
        "_id": "代表词 term（每个候选当前一份核验单；内容哈希另存 claim_id）",
        "term": "候选代表词",
        "claim_id": "断言内容哈希（归一化 subject+text 的 sha1 前 16 位）",
        "claim_title": "卡片的可读主体标题（不是代表词）",
        "day": "报告日期 YYYYMMDD（CST）",
        "checked_at": "核验时刻（unix）",
        "status": "confirmed/refuted/conflicting/unverified/uncheckable（人工结论优先）",
        "status_label": "证据档位中文标签",
        "status_source": "human/local：人工结论优先，否则为本地证据档位",
        "auto_status": "不看人工结论时的本地证据档位",
        "auto_status_label": "auto_status 的中文标签",
        "stop_reason": "当前为何停止继续检索（到达门槛、人工结论或未获证据）",
        "web_status": "not_run/ok/failed：外部检索状态",
        "web_error": "外部检索失败原因（失败不等于没有结果）",
        "web_plan": "查询计划（字符串列表）",
        "web_queries": "实际执行的查询及每条状态",
        "web_queries[].query": "查询式",
        "web_queries[].status": "ok/failed",
        "web_queries[].hits": "该查询原始返回条数",
        "web_queries[].kept": "经主体+事件词相关性过滤后保留的条数",
        "web_queries[].dropped": "相关性过滤剔除的条数",
        "web_queries[].deduped": "相关性通过但 URL 重复跳过的条数",
        "web_queries[].error": "该查询失败原因",
        "web_queries[].why": "为什么发这条查询",
        "web_raw_count": "所有查询原始返回总数（过滤前）",
        "web_dropped": "相关性过滤剔除总数",
        "web_deduped": "URL 去重跳过总数",
        "web_translate_status": "not_run/not_needed/ok/partial/failed：英文标题翻译状态（非 LLM）",
        "web_translate_error": "标题翻译失败原因",
        "web_hits": "相关性过滤后的证据线索（不是真伪结论）",
        "web_hits[].engine": "bing",
        "web_hits[].query": "命中的查询式",
        "web_hits[].rank": "台账排序",
        "web_hits[].title": "页面原标题",
        "web_hits[].title_zh": "英文搜索标题的中文翻译（非 LLM；翻译失败时缺省）",
        "web_hits[].page_title": "抓取页面的标题（可与搜索标题不同）",
        "web_hits[].page_title_zh": "抓取页面英文标题的中文翻译",
        "web_hits[].url": "结果链接",
        "web_hits[].snippet": "搜索摘要",
        "web_hits[].authority": "official/media/social/other/unknown（粗分，不决定结论）",
        "web_hits[].relevance": "命中的事件词数量（实体和事件都命中才保留）",
        "web_hits[].matched_terms": "命中的实体/事件词列表",
        "web_hits[].excerpt": "抓取页面的正文摘录",
        "web_hits[].page_ok": "页面是否抓取成功",
        "web_hits[].page_error": "页面抓取失败原因",
        "evidence_ledger": "合并后的证据台账（本地/微博/外部）",
        "evidence_ledger[].source": "local/weibo/web",
        "evidence_ledger[].kind": "证据类型",
        "evidence_ledger[].strength": "strong/medium/lead",
        "evidence_ledger[].detail": "证据说明",
        "evidence_ledger[].ref": "出处链接或事实 id",
        "selection": "雷达入选依据（代表词/窗口/新颖度/排序分/代表词选择理由；不是谣言概率）",
        "selection.term": "雷达代表词",
        "selection.status": "候选状态 watch/alerted",
        "selection.members": "同簇词列表",
        "selection.n": "窗口帖数",
        "selection.uids": "窗口账号数",
        "selection.bg": "背景帖数",
        "selection.novelty": "新颖度",
        "selection.score": "雷达排序分",
        "selection.first_seen": "首次抓取时刻（unix）",
        "selection.first_pub": "最早发布时刻（unix）",
        "selection.generated_at": "候选生成时刻（unix）",
        "selection.term_tag_hits": "代表词 hashtag 命中数",
        "selection.term_quality": "代表词质量分",
        "selection.representative_reason": "代表词选择理由",
        "selection.term_source": "代表词来源：radar 或 claim_correction（旧地名候选按断言主体修正）",
        "selection.legacy_term": "已弃用的旧雷达代表词（term_source=claim_correction 时保留审计）",
        "features": "断言级特征（断言分/谓词/可检验/样本/证据计数；不是概率）",
        "features.claim_score": "断言核查价值分",
        "features.claim_predicates": "可核查谓词列表",
        "features.predicate_count": "谓词数量",
        "features.checkable": "是否有可检验断言",
        "features.claim_has_geo_subject": "断言主体是否纯地名",
        "features.sample_count": "参与核验的样本数",
        "features.unique_uids": "样本去重账号数",
        "features.evidence_count": "本地证据条数",
        "features.fact_hit_count": "事实库命中条数",
        "features.web_hit_count": "外部检索相关线索条数",
        "features.referent_count": "可检验指称数",
        "features.is_rumor_verdict": "恒为 false：雷达与核验不是谣言判定",
        "checkable": "是否抽到了可检验的事实断言",
        "claim_text": "抽出的具体断言",
        "claim_subject": "断言主体",
        "claim_predicates": "可核查谓词列表",
        "claim_score": "claimspot 核查价值分（0~1）",
        "claim_why": "claimspot 打分理由列表",
        "samples": "用于核验的样例帖（最多 3 条）",
        "samples[].mid": "帖子 mid",
        "samples[].name": "作者昵称",
        "samples[].text": "正文（截 280 字）",
        "samples[].url": "原帖链接",
        "samples[].pub_ts": "发布时间（unix）",
        "fact_hits": "本地事实库命中条目",
        "fact_hits[].fact_id": "事实 id",
        "fact_hits[].subject": "事实主体",
        "fact_hits[].correct": "已核事实内容",
        "fact_hits[].source": "事实来源",
        "fact_hits[].matched": "命中的原文片段",
        "fact_hits[].known_at": "该事实公开可核时间",
        "live_status": "not_run/ok/failed",
        "live_error": "现场检索失败原因（不把失败写成 0 条）",
        "live_hits": "现场搜到的辟谣/否定帖",
        "live_hits[].name": "作者",
        "live_hits[].uid": "作者 uid",
        "live_hits[].when": "发布时间（展示）",
        "live_hits[].ts": "发布时间（unix）",
        "live_hits[].text": "正文",
        "live_hits[].url": "原帖链接",
        "live_hits[].neg": "命中的否定词",
        "live_hits[].strength": "strong/weak",
        "live_hits[].spread": "转评赞合计",
        "notes_status": "not_run/ok/failed",
        "notes_error": "#微博附注# 查询失败原因",
        "notes_count": "附注转成事实的条数",
        "evidence": "结构化证据列表",
        "evidence[].kind": "fact_conflict/internal_conflict/subject_drift 等",
        "evidence[].strength": "strong/medium",
        "evidence[].detail": "证据说明",
        "evidence[].ref": "出处链接或事实 id",
        "referents": "可检验指称（金额/日期/机构等）",
        "referents[].kind": "指称类型",
        "referents[].text": "指称原文",
        "referents[].how": "怎么查这条指称",
        "todo": "可执行的下一步核查动作",
        "queries": "可用于现场检索的查询式",
        "verdict": "人工结论 confirmed/refuted/conflicting/unresolved/uncheckable（空=未记录）",
        "verdict_label": "人工结论中文标签",
        "verdict_note": "人工结论说明",
        "evidence_url": "人工结论的证据链接",
        "verifier": "核验人",
        "verdict_at": "人工结论记录时刻（unix）",
        "report_path": "统一 claim 卡相对路径 article/evidence/<day>/claim/claim-早期线索-*.md",
    },
    ("monitor", "early_labels"): {
        "_id": "标签身份（由来源 id/序号生成；同一标签覆盖写，日期不属于身份）",
        "label_id": "标签身份（与 _id 相同，便于回测命中引用）",
        "term": "事后事件的可读主体",
        "claim": "事后已核实/已复盘的断言原文",
        "match_terms": "用于匹配候选簇的实体词列表（不是结论）",
        "patterns": "额外的正则模式（来自辟谣索引的 wrong_patterns）",
        "outcome": "refuted/misleading/confirmed/unconfirmed/unverified/uncheckable（事后结论）",
        "label_at": "保守可知时刻（unix）；回放只在此时刻之后把它当标签",
        "event_start": "事件开始时刻或窗口起点（unix，可空）",
        "hot_onset": "事后记录的热榜出现时刻（unix，可空）",
        "source_type": "factlib/case/verification/manual/audit",
        "source": "来源文件或集合",
        "source_url": "事后结论的一手/原始链接（可空；非未定结论必填）",
        "note": "来源说明/人工备注",
        "claim_id": "与 early_verifications.claim_id 对应的断言内容哈希（可空）",
        "mid": "与断言关联的原帖 mid（盲审标注可空，用于快照定位）",
        "sample_id": "盲审样本 id（仅 source_type=audit）",
        "annotator": "盲审标注人（仅人工标注，可空）",
        "selection_prob": "继承自盲审样本的抽样概率（逆概率校正用，非置信度）",
        "frame_n": "继承自盲审样本的合格抽样框大小（仅 audit）",
        "sample_n": "继承自盲审样本的实际抽样数（仅 audit）",
        "imported_at": "标签导入时刻（unix，不参与回放判定）",
        "harm_level": "人工可选危害等级（0=无/未标、1=低、2=中、3=高；未填为空，不是生产结论）",
        "harm_weight": "研究用危害权重（显式输入或 harm_level 的透明映射；未填为空）",
        "harm_weight_source": "harm_weight 来源：input/level（未填为空）",
        "review_cost": "人工可选复核成本（正数；缺省按研究配置 default_review_cost，非实测工时）",
    },
    ("monitor", "early_audit_samples"): {
        "_id": "样本身份 audit:<sha1(seed|start|end|mid)[:16]>，同一窗口可复现",
        "sample_id": "样本身份（与 _id 相同）",
        "mid": "帖子 mid",
        "uid": "作者 uid",
        "name": "作者昵称（采集时快照）",
        "text": "正文（研究抽样时截 1000 字，只作待标注原文）",
        "text_raw": "原始正文（未清洗，截 1000 字）",
        "src": "采集来源",
        "kw": "来源词",
        "topic": "采集议题（可空）",
        "seed": "抽样随机种子（int；不是帖子里的 seed 词）",
        "pub_ts": "发布时间（unix；缺失 0）",
        "fetched_at": "抓取时刻（unix）",
        "followers": "采集时的粉丝数快照（可缺）",
        "verified_type": "认证类型快照（可缺）",
        "hash_key": "seed+mid 的 sha1 前 16 位十六进制，用于确定性排序",
        "frame_n": "合格抽样框 N（本窗口去重、过滤短正文后的帖子数）",
        "sample_n": "实际抽到的样本数 n",
        "selection_prob": "抽样概率 min(1, n/N)；逆概率校正用，不是结论置信度",
        "window_start": "盲审抽样框起点（unix 抓取时间）",
        "window_end": "盲审抽样框终点（unix 抓取时间）",
        "stratum": "抽样分层（当前取采集来源 src）",
        "status": "pending/labeled（默认 pending，不自动定性）",
        "label_id": "人工标注后对应的 label id（可空）",
        "outcome": "事后结论（未标注为空；编码见 early_labels）",
        "label_at": "保守可知时刻（unix，未标注为 0）",
        "note": "标注人备注",
        "annotator": "盲审标注人（未标注为空）",
        "source_url": "盲审结论证据链接（未标注为空）",
        "term": "标注时确认的主体词（未标注为空）",
        "claim": "标注时确认的具体断言正文（未标注为空）",
        "claim_id": "标注后对应的 claim_id（未标注为空；audit 缺省 post:<mid>）",
        "labeled_at": "标注导入时刻（unix）",
        "sampled_at": "抽样时刻（unix）",
        "harm_level": "人工可选危害等级（0=无/未标、1=低、2=中、3=高；未标为空）",
        "harm_weight": "研究用危害权重（显式输入或 harm_level 映射；未标为空）",
        "harm_weight_source": "harm_weight 来源：input/level（未标为空）",
        "review_cost": "人工可选复核成本（正数；缺省用研究配置，非实测工时）",
    },
    ("monitor", "early_research_snapshots"): {
        "_id": "snapshot:<mid>:<int(as_of)>，同一帖同一 as-of 覆盖写",
        "mid": "帖子 mid",
        "claim_id": "对应断言内容哈希（可空）",
        "as_of": "预测截点（unix，严格只用时点之前已发布且已抓到的数据）",
        "status": "ok/unavailable（unavailable 不伪装成 0 条）",
        "reason": "不可用原因（未找到/发布时间未知/晚于 as-of/尚未抓取）",
        "generated_at": "生成时刻（unix，不参与特征）",
        "post": "帖子本体快照（只含已发布且已抓取的帖子）",
        "post.mid": "帖子 mid",
        "post.uid": "作者 uid",
        "post.name": "作者昵称",
        "post.text": "正文",
        "post.text_raw": "原始正文",
        "post.when": "发布时间原始字符串",
        "post.when_iso": "发布时间展示字符串",
        "post.when_ts": "发布时间解析值",
        "post.fetched_at": "抓取时刻（unix）",
        "post.src": "采集来源",
        "post.kw": "来源词",
        "post.topic": "采集议题",
        "post.seed": "来源 seed 词",
        "post.comments": "帖子字段 comments（采集快照）",
        "post.likes": "帖子字段 likes（采集快照）",
        "post.reposts": "帖子字段 reposts（采集快照）",
        "post.followers": "帖子字段 followers（采集快照）",
        "post.followers_src": "粉丝字段来源",
        "post.verified_type": "认证类型",
        "post.rel_why": "相关性理由",
        "post.topic_rel": "议题相关性",
        "post.pub_ts": "发布时间 unix（缺失 0）",
        "source": "来源维度的精简副本",
        "source.src": "采集来源",
        "source.kw": "来源词",
        "source.topic": "采集议题",
        "source.seed": "来源 seed 词",
        "diffusion": "转发边统计与明细",
        "diffusion.scanned": "扫描到的边数",
        "diffusion.visible": "as-of 时点可见边数",
        "diffusion.dropped_future": "事件时间或首次抓取时间晚于 as-of 的边数",
        "diffusion.dropped_unknown_time": "缺少 at 或 first_seen 的边数",
        "diffusion.truncated": "items 是否因 max_edges 截断",
        "diffusion.unique_uids": "可见转发者去重 uid 数",
        "diffusion.low_fans": "可见边中 fans<500 的条数",
        "diffusion.items": "可见转发边明细（最多 max_edges）",
        "diffusion.items[].uid": "转发者 uid",
        "diffusion.items[].name": "转发者昵称",
        "diffusion.items[].at": "转发时间（unix）",
        "diffusion.items[].first_seen": "首次抓到时间（unix）",
        "diffusion.items[].fans": "转发者粉丝数（可空）",
        "diffusion.items[].text": "转发正文",
        "comments": "评论统计与明细",
        "comments.scanned": "扫描到的评论数",
        "comments.visible": "as-of 时点可见评论数",
        "comments.dropped_future": "评论时间或抓取时间晚于 as-of 的条数",
        "comments.dropped_unknown_time": "缺少 at 或 fetched_at 的评论数",
        "comments.truncated": "评论是否因扫描/条数上限截断",
        "comments.unique_uids": "可见评论者去重 uid 数",
        "comments.likes_sum": "可见评论点赞合计",
        "comments.items": "可见评论明细（最多 max_comments）",
        "comments.items[].cid": "评论 id",
        "comments.items[].uid": "评论者 uid",
        "comments.items[].name": "评论者昵称",
        "comments.items[].text": "评论正文",
        "comments.items[].at": "评论时间（unix；BSON naive 按 UTC 解释）",
        "comments.items[].fans": "评论者粉丝数（可空）",
        "comments.items[].likes": "评论点赞数（可空）",
        "profile": "作者画像（慢变维也卡 fetched_at）",
        "profile.status": "ok/not_found/not_yet_fetched/fetched_unknown/not_checked",
        "profile.uid": "作者 uid",
        "profile.name": "画像昵称",
        "profile.followers": "画像粉丝数",
        "profile.following": "关注数",
        "profile.posts": "发帖数",
        "profile.verified": "是否认证",
        "profile.desc": "简介",
        "profile.fetched_at": "画像抓取时间（unix）",
        "latest_stats": "as-of 之前最新 post_stats 点（没有为 null）",
        "latest_stats.at": "该热度点时间（unix；BSON naive 按 UTC 解释）",
        "latest_stats.reposts": "转发数",
        "latest_stats.comments": "评论数",
        "latest_stats.likes": "点赞数",
        "latest_stats.n_reposters": "转发去重人数（若当时采到）",
        "latest_stats.n_commenters": "评论去重人数（若当时采到）",
        "latest_stats.n_both": "转评都参与人数（若当时采到）",
        "latest_stats.fans": "转发者粉丝结构（若当时采到）",
        "latest_stats.uid_kinds": "转发账号类型结构（若当时采到）",
        "features": "特征字典（仅由 as-of 可见数据算）",
        "features.age_s": "as_of - 发布时间（秒）",
        "features.post_fetched_at": "帖子首次抓取时间（unix）",
        "features.post_published_at": "发布时间（unix）",
        "features.post_likes": "帖子字段 likes（缺失 null）",
        "features.post_comments": "帖子字段 comments（缺失 null）",
        "features.post_reposts": "帖子字段 reposts（缺失 null）",
        "features.followers": "帖子字段 followers（缺失 null）",
        "features.verified_type": "认证类型（缺失 null）",
        "features.diffusion_n": "可见转发边数",
        "features.diffusion_uids": "可见转发者去重 uid 数",
        "features.diffusion_low_fans": "低粉转发边数",
        "features.comments_n": "可见评论数",
        "features.comment_uids": "可见评论者去重 uid 数",
        "features.comment_likes": "可见评论点赞合计",
        "features.profile_followers": "画像粉丝数（画像不可见为 null）",
        "features.profile_posts": "画像发帖数（画像不可见为 null）",
        "features.stats_points": "可见 post_stats 点数",
        "warnings": "截断等警告（不是结论）",
        "data_cut": "严格 as-of 可见性口径",
        "data_cut.as_of": "预测截点（unix）",
        "data_cut.rule": "严格 as-of 可见性规则说明",
    },
    ("monitor", "early_label_links"): {
        "_id": "标签身份（label_id；同一标签覆盖写）",
        "label_id": "被链接的 factlib 标签身份",
        "claim_id": "标签的 claim_id（factlib 默认事实库 id）",
        "term": "标签主体词",
        "mid": "FactBase 严格命中并满足时间约束的帖子 mid",
        "source_type": "链接来源（当前只接受 factlib）",
        "matched": "FactBase 命中的原始片段（含严格/软匹配标识）",
        "method": "接受方法（factlib_strict_regex）",
        "accepted": "是否进入 baseline（软匹配/未来数据不进入）",
        "reason": "拒绝/待审原因（软匹配候选有该字段）",
        "post_pub_ts": "帖子发布时间（unix；必须 <= fetched_at）",
        "post_fetched_at": "帖子抓取时间（unix；必须 < label_at）",
        "label_at": "标签保守可知时刻（unix）",
        "source": "链接产物集合",
        "note": "审计说明",
        "linked_at": "链接生成时刻（unix）",
    },
    ("monitor", "script_usage"): {
        "_id": "脚本身份（规范化后的 scripts/ 相对 POSIX 路径，如 scripts/early_watch.py）",
        "script": "同 `_id` 的规范化脚本路径",
        "module": "最后一次上报的 Python 模块名（直接运行时为 __main__）",
        "count": "累计使用次数（原子 `$inc`）",
        "first_used_at": "最早一次计数时刻（unix 秒）",
        "last_used_at": "最近一次计数时刻（unix 秒）",
        "last_pid": "最后一次上报的进程 pid",
    },
    ("rumor", "*"): {
        "term": "断言抽取口径（post=整帖前段 / sentence=句级断言）。2026-11-24 起默认 "
                "sentence：整帖前 60 字有 86.5% 是长文开头（科普/攻略/事件总结），"
                "按整帖聚类会把「这篇很火」误读成「这条说法被 206 个号传播」。",
    },
    ("monitor", "evidence_queue"): {
        "day": "检测日（whistle/rumor/spam 的日集合名）",
        "topic": "议题",
        "module": "判据模块（spam / whistle / rumor）",
        "verdict": "排队时的结论（出卡时以库里最新行为准）",
        "queued_at": "入队时刻",
        "due_at": "最早出卡时刻（下一个窗口起点）",
    },
    ("monitor", "pics"): {
        "txt": "OCR 文本指纹：图里文字的 4-gram MinHash 草图（int64，取最小 192 个）。"
               "dHash 抗不了裁剪/加框/再截图（实测差 10~41 位），文字能（包含率 0.54~0.97）；",
        "txt_len": "OCR 出的有效字数。0 = 图里没有字（照片/梗图），这条线看不见 —— 不是失败；",

        "url": "图片地址（按 url 唯一；同一张图换号重传后 url 会变，所以要比哈希不比 url）",
        "h": "dHash 十六进制（缩到 9×8 灰度后逐行比较相邻像素，得 64 位）",
        "w": "原图宽（<32 像素的不算，通常是表情）",
        "hh": "原图高",
        "bytes": "下载字节数（判断拿到的是不是缩略图）",
        "ok": "是否成功算出哈希（新浪图床缺 Referer 会 403，实测 120/120 全失败过）",
        "why": "失败原因（异常名 + 消息前 120 字）",
        "at": "计算时刻（UTC 存储）",
    },
    ("monitor", "hot_signal"): {
        "at": "采样时刻（UTC 存储）",
        "meta": "时序 metaField 容器",
        "meta.word": "词条（时序 metaField）",
        "n_posts": "这一轮实时页抓到的帖子数",
        "n_uids": "去重账号数",
        "low_fan": "粉丝 <500 的帖占比",
        "zero_like": "零赞帖占比",
        "tags": "出现最多的 3 个话题标签",
        "tag_share": "最高频标签的覆盖率（同标签齐发的程度）",
        "shill_hit": "打榜/控评信号是否命中（同标签栈 + 低粉 + 零赞 + 同一时间窗）",
        "shill_accounts": "命中的账号数",
        "shill_likes": "这些帖的赞合计",
        "shill_tags": "命中的标签栈",
        "shill_names": "命中的账号昵称（前几个，便于人工核对）",
    },
    ("monitor", "dup_vet"): {
        "at": "这一轮核验的时刻（UTC）",
        "topic": "议题名",
        "hours": "回看窗口（小时）",
        "n_groups": "同稿组总数（≥min_uids 个号的才进）",
        "n_bad": "被判成 matrix / batch 的组数",
        "groups": "组明细数组（见下）",
        "groups[].key": "组的身份键（组内 uid 排序拼接，用作证据卡 identity）",
        "groups[].text": "组内代表句（前 80 字）",
        "groups[].n_uids": "组里有多少个不同账号",
        "groups[].kinds": "主页核验结论分布（media_bot / media / normal / suspect 计数）",
        "groups[].verdict": "该组结论（matrix / batch / ambient / copy）",
        "groups[].mids": "组内帖子 mid（点回原文核对用）",
    },
    ("monitor", "watchwords"): {
        "kind": "对象类型（topic=采集议题 / sentinel=哨点词）",
        "role": "角色（unit=可独立出卡的观测单元 / filter=意图词或品类词，只做筛子不单独出卡）",
        "domain": "所属领域（游戏营销/影视娱乐/金融/商业/科技/文化/历史/议题）",
        "aliases": "同一对象的不同说法（搜索时逐个试）",
        "source": "从哪来（manual=手写 / sentinel_auto=域词表自动刷新 / rate=按帖量补）",
        "half_life_d": "半衰期（天）；0 表示不衰减（金融/历史这类长期词）",
        "rate_7d": "近 7 天日均帖量（按事件发布时间算，不是抓取时间）",
        "n_7d": "近 7 天的帖子条数（rate_7d 的分子）",
        "last_seen": "最后一次看到这个词条有帖的时间戳（epoch 秒）",
        "last_hit_at": "最后一次它命中的时间戳（epoch 秒）",
        "score": "排序分 = rate_7d × 0.5^(age_days/half_life_d) × conf（新词给一半基础分）",
        "conf": "置信度系数（手工 seed 1.0，自动取词按来源打折）",
        "state": "状态（active / aging / retired，按分位自动迁移）",
        "first_seen": "第一次进表的时间戳（epoch 秒），用于衡量词表漂移",
        "version": "词条记录版本号（每次 refresh 自增，便于回溯口径变化）",
    },
    ("monitor", "mood_hist"): {
        "topic": "议题或词条名（基线按它分组）",
        "day": "检测日 YYYYMMDD（同一天重出卡会覆盖，不重复计数）",
        "at": "写入时刻（naive UTC，读出 +8 小时）",
        "n": "参与判定的条数（评论/转发语，已丢 <8 字空壳）",
        "k": "有观点的条数（pos+neg），所有比例的真正分母",
        "neg_share": "负面占比 = neg / k",
        "recognized": "识别率 = k / n（作者表了态的条数占比）",
        "ver": "口径版本：model-v1+rule:<sha> 表示模型在用、词表哈希为兼容号",
    },
    ("monitor", "comment_probe"): {
        "mid": "被观测的帖（原帖 mid）",
        "at": "抓取时刻（naive UTC，读出 +8 小时）",
        "n": "本轮抓到多少条评论（只取前排 1~2 页）",
        "n_uids": "这些评论来自多少个不同账号",
        "n_dup": "控评组个数（同一句 + ≥3 个号 + 10 分钟内）",
        "dup_groups": "控评组明细：text / n_uids / n / span_min / likes_max / uids",
        "dup_groups[].text": "同一句话的正文（判重复用）",
        "dup_groups[].n": "这句话出现了几条",
        "dup_groups[].n_uids": "发这句话的不同账号数（≥3 才算控评组）",
        "dup_groups[].uids": "发这句话的账号列表",
        "dup_groups[].span_min": "这几条评论的时间跨度（分钟，>10 分钟不判控评）",
        "dup_groups[].likes_max": "这几条评论里的最高点赞",
        "zero_like_share": "零赞评论占比（前排没人点赞 = 不自然）",
        "fans_unknown": "粉丝数缺失的评论条数（缺失≠0 粉，R7）",
        "fans_median": "评论者粉丝中位（只算已知的）",
        "src": "这条观测的来源（anchor=案卷锚点帖 / domain=三域 / hot=热搜 / topic=议题），锚点优先：有组织评论最可能出现在被判定过的那条原帖底下",
        "words": "所属热搜词条（hot_posts 的 words）",
        "post_comments": "原帖当时的评论数",
        "post_likes": "原帖当时的点赞数",
        "profiles.ages.*": "年龄段键（19-24/25-29/30-34/35-39/40+/≤18/未知）的计数",
    "profiles.*": "画像子字段（见相邻条目）；值是动态键，用通配匹配",
    "profiles": "评论者画像汇总（只核控评组 + 高赞号，每帖 6 个）；键见下表",
},
    ("monitor", "card_outcomes"): {
        "card": "卡片标识（kind:subject 形式）",
        "kind": "卡片类型（subject/buzz/claim/...）",
        "claim": "说法（claim 卡才有）",
        "at": "回填时刻（naive UTC）",
        "hours": "观测窗口（小时）",
        "n_mids": "本次回填用到的 mid 数",
        "window": "窗口描述串",
        "hot_hit": "这些 mid 里有没有上过热搜",
        "reposts.base": "基线转发数",
        "reposts.now": "当前转发数",
        "reposts.d": "增量（now − base）",
        "comments.base": "基线评论数",
        "comments.now": "当前评论数",
        "comments.d": "增量",
        "likes.base": "基线点赞数",
        "likes.now": "当前点赞数",
        "likes.d": "增量",
    },
    ("monitor", "card_recheck_queue"): {
        "path": "卡片相对路径（article/evidence/<day>/<kind>/<name>.md）",
        "kind": "卡片类型（只收 buzz/claim；subject 就地重跑不进队列）",
        "args": "卡尾记录的生成参数；老卡没有时用文件名/目录反推",
        "args.kind": "卡型（与顶层 kind 同源，便于整体重放）",
        "args.word": "词条（buzz/claim 重建要它）",
        "args.day": "出卡日期（YYYYMMDD）",
        "state": "队列状态：queued / done / failed / skip",
        "tries": "已尝试次数（到 MAX_TRIES 转 failed，不再重试）",
        "at": "登记时刻（naive UTC）",
        "last_at": "最后一次尝试时刻（naive UTC）",
        "log": "夜间代跑的日志相对路径（data/recheck/<day>/<name>.log）",
    },
    ("monitor", "evidence_cards"): {
        "first_at": "首次登记时刻",
        "base": "基线快照：按 mid 存抓取时刻的 reposts/comments/likes",
        "base.*": "某条 mid 的基线快照",
        "base.*.reposts": "基线转发数",
        "base.*.comments": "基线评论数",
        "base.*.likes": "基线点赞数",
        "kind": "卡片类型",
        "subject": "对象名（议题/词条/说法）",
        "verdict": "卡片结论",
        "path": "落盘路径",
        "day": "检测日（YYYYMMDD）",
        "mids": "卡片引用的 mid 列表",
        "at": "注册时刻（naive UTC）",
    },
    ("monitor", "diffusion_edges"): {
        "seed_mid": "种子帖 mid（这条边属于哪条转发链）",
        "uid": "转发者 uid",
        "name": "转发者昵称",
        "fans": "转发者粉丝数",
        "gender": "转发者性别（m/f，来源 container/getIndex）",
        "at": "转发时刻（发布时间，不是抓取时刻）",
        "text": "转发时写的话（纯转发为空）",
        "claim": "这条边所属的说法（claim 卡写入时记）",
        "first_seen": "首次入库时刻",
    },
    ("monitor", "comments"): {
        "mid": "被采的帖（原帖 mid）",
        "topic": "所属议题（事件词则是「事件·xx」）",
        "cid": "评论 id（去重键之一，与 mid 组成 upsert 条件）",
        "uid": "评论者 uid",
        "name": "评论者昵称",
        "fans": "评论者粉丝数（接口有时给字符串，统一转 int）",
        "text": "评论原文（保留 HTML 里的表情标签，另存 norm 前先剥）",
        "at": "评论发布时刻（UTC 存储；接口给 epoch 秒，这里转成 datetime）",
        "fetched_at": "我们抓到它的时刻 —— 与 at 的差就是「晚了多久才看见这条评论」",
        "likes": "评论的赞数",
    },

    ("monitor", "campaigns"): {
        "kid": "战役 id（16 位 hash，首次出现时生成）",
        "is_new": "本轮是否为新战役（台账里没匹配上）",
        "match": "与台账匹配的包含率（≥0.5 认为同一战役；新战役为 0）",
        "target": "靶子实体（议题词表命中，取帖内最先出现的那个）",
        "sample": "代表句（组内最长那条，前 120 字）",
        "shingles": "代表句的 4-gram 列表，用于和台账匹配（不存原文全文）",
        "n_posts": "本轮窗口内该叙事命中多少帖",
        "n_uids": "这些帖涉及多少个账号",
        "days": "出现过的日期列表（跨天累积，用于判「复现」）",
        "uids": "累计见过的账号 id（跨轮累积）",
        "new_uids": "本轮回第一次出现的账号 id 列表",
        "n_new_uids": "本轮回第一次出现的账号数（轮换制的直接证据）",
        "uid_jaccard": "相邻两次出现之间账号集合的平均 Jaccard（-1 = 只有一天）",
        "low_fan_share": "低粉（<100 粉且核验过）账号占比",
        "bot_share": "已知搬运号（media_bot 名单）占比",
        "media_share": "官媒/机构号（核验为 media）占比；有它说明是新闻扩散",
        "verbatim_share": "与代表句几乎逐字相同（4-gram 包含率 ≥0.85）的占比",
        "first_seen": "首次入账的 unix 时间",
        "last_seen": "最近一次入账的 unix 时间",
    },
    # ============================ monitor.counters / cursors
    ("monitor", "counters"): {
        "n": "自增计数器的当前值（`start_run()` 每轮 +1）。",
    },
    ("monitor", "opinion"): "**时序集合**。舆情桶序列：每 30 分钟一格的「新增帖数/新号/褒贬占比」"
                            "外加和自身基线的偏离（z）。`scripts/opinion_series.py` 写。"
                            "和 `obs` 的区别：obs 是一轮的横截面（400 条窗口，只增不减），"
                            "opinion 是一格时间窗的新增（可增可减）。",
    ("monitor", "hot_items"): "热搜榜快照：每 5 分钟一拍，一拍一行（`ts/word/rank/query`）。"
                               "榜面**没有热度数字**，热度只能用排名当代理。`hot_watch.py` 写。",
    ("monitor", "hot_posts"): "热榜词的搜帖结果（独立集合，不写 `posts` 以免污染议题统计）。"
                              "用来算「同一个号出现在多少个不相关的热搜词下」。",
    ("monitor", "cursors"): {
        "topic": "议题名（一个议题一个游标）。",
        "rounds": "这个议题跑过多少轮。",
        "last_mid": "上一轮见到的最后一条 mid，用来续抓。",
        "last_page": "上一轮翻到第几页。",
        "last_at": "上次更新的 unix 时间戳。",
        "note": "备注（比如暂停原因）。",
        "fetched_at": "迁移标记。",
        "fetched_iso": "迁移标记。",
    },
    # ============================ monitor.users（账号画像缓存）
    ("monitor", "users"): {
        "uid": "账号 uid。",
        "profile": "画像：昵称/粉丝/关注/发博数/认证/简介。",
        "profile.name": "昵称。",
        "profile.followers": "粉丝数。",
        "profile.following": "关注数。",
        "profile.posts": "累计发博数（养号看「发博数 ÷ 粉丝数」）。",
        "profile.verified": "是否认证（认证号可疑度 −1）。",
        "profile.desc": "简介（空简介 +1 分「养号特征」）。",
        "fetched_at": "抓取时间（7 天过期后重取）。",
    },
    # ============================ monitor.posts
    ("monitor", "posts"): {
        "intent_src": "意图标签由谁给的：model（roberta 7 类）/ rule（词表版）",
        "mid": "博文 id（字符串，19 位）。全库唯一键，去重就是靠它。",
        "topic": "议题名。注意**不是搜索词** —— 一个议题可能有多个关键词（见 posts.kw）。",
        "kw": "这条帖是哪个搜索词搜来的。转发链带进来的帖这个字段为空。",
        "text_raw": "原始正文（含 HTML）—— 只在剥完与原文不同时才存，用来溯源。",
        "pics": "前 3 张图的 URL（`bmiddle` 档）。CLIP 判图形态用。",
        "pic_num": "配图张数（`statuses/show` 的权威值）。",
        "has_video": "是否视频（`page_info.type == video` 或带 media_info）。",
        "abstract_score": "**逐帖抽象度**：模型（v6 roberta-large）判「是整活」的概率 0~1。"
                          "检测时回写 + `scripts/backfill_abstract` 补存量帖。",
        "intent": "说话意图（规则版 src/intent.py）：flex/self_moralize/victim_credit/seek_validation/accuse/mock/assert/promo；只作排序，不定性",
        "intent_score": "意图得分 0~1（<0.45 不写 intent）",
        "intent_tags": "命中的词与结构标记（可复核）",
        "abstract_hit": "该帖是否 ≥ 阈值（默认 0.20）。**双通道**：正文分或截图分过一个就算。"
                        "**并且要过点赞门槛 `ABSTRACT_MIN_LIKES`(100)** —— 见 `abstract_lex`。",
        "detail.min_likes": "抽象判据的点赞门槛（词表命中要达此赞数才算 hit）",
        "detail.n_lex_only": "词表命中但未过点赞门槛的帖数（记进 abstract_lex）",
        "topic_rel": "**这条帖到底属不属于这个议题**（2026-11-28 新增）。"
                     "`posts.topic` 是「用哪个词抓到的」，不是「讲什么」：转发链会把父帖正文一起"
                     "带进来，实测 topic=留学生 的 1,758 条里正文含「留学/海归/出国」的只有 63.6%。"
                     "判据见 `src/relevance.py`（正文含关键词 / 话题标签含关键词 / 转发原帖含关键词，"
                     "任一成立即相关）。`posts_of()` 默认排除 `topic_rel=False`，老数据没这个字段时"
                     "视为相关（`$ne: False`），不会因为一次改动把历史分母清零。",
        "rel_why": "相关性的判定依据（给人看的一句话，例如「正文含「彩礼」」/「转发的原帖含「留学」」）。",
        "abstract_lex": "**候选池**：词表判定「像整活」，但点赞还没过 100（多半是刚发出来几十分钟的新帖）。"
                        "与 `abstract_hit` 互斥：lex=True 表示「现在还不能用，但值得等」。"
                        "涨赞之后下一轮检测会自动转正成 `abstract_hit`。"
                        "2026-11-25 前这两类混在一个字段里，导致 53% 的「命中」是 0 赞碎片。",
        "abstract_channel": "命中的是哪条通道：`正文`/`截图`/`正文+截图`/`人工`（override）。",
        "abstract_override": "人工改判（0=不是整活，1=是）。**优先级最高**，盖过模型分。",
        "followers_src": "作者粉丝数的来源：缺失 = 采集时搜索卡片给的（24% 缺失或为 0，是脏数据）；"
                         "`vet` = 主页核验回填的真值（`scripts/backfill_followers.py` / monitor 的核验环节写）。"
                         "**只有 `vet` 的值才配用来判「低粉新号」** —— 实测三个被判低粉的搬运号真实是 10.9 万~18.9 万粉。",
        "ocr_score": "**截图通道**的模型分：把 `ocr_text` 单独喂同一个模型得到的分。"
                     "和 `abstract_score`（正文分）分开存 —— 拼在一起会让分布偏移。",
        "abstract_kinds": "命中的词表类型（乐子人/抽象/梗图…），没有词表命中时为空。",
        "img_kind": "**图形态**（Chinese-CLIP 零样本）：梗图 / 截图 / 照片 / 其他。"
                    "实测 51 条带图帖里 44 条是截图 —— 微博上大量内容是别的平台的截图。",
        "img_sim": "图形态的置信度（top1 相似度）。低于 0.20 判「其他」。",
        "ocr_text": "截图里 OCR 出来的文字（前 300 字）。截图=别的平台的文字，"
                    "正文只有几个字时靠它判实体/断言/抽象。",
        "ocr_n": "OCR 出的字数（0 = 图里没字或识别失败）。",
        "text_truncated": "**正文是微博给的截断版**（长文只给前一段）。取全文："
                          "`bash mongo.sh fulltext <mid> --save`。",
        "text_full": "已用 `fulltext` 取过全文并写回。",
        "text": "正文原文，**不截断**（实测最长 3840 字），保留 HTML 标签和 `&quot;` 这类实体；当证据引用前先剥标签。",
        "uid": "作者 uid。",
        "name": "作者昵称。",
        "when": "原帖发布时间，微博原始字符串（`Fri Nov 06 22:56:19 +0800 2026`）。",
        "when_iso": "原帖发布时间归一成 `YYYY-MM-DD HH:MM:SS`（本机时区）。解析失败的帖这里是空串。",
        "when_ts": "原帖发布时间的 unix 时间戳。解析失败为 0 —— **0 不是 1970 年**，是「解析不了」。",
        "when_raw": "迁移时留下的原始时间串，等价于 when。",
        "reposts": "转发数（每次抓到都更新，不是首次快照）。",
        "comments": "评论数（同上）。",
        "likes": "点赞数（同上）。**采集门槛用的就是它**（`SEARCH_MIN_LIKES`，默认 100）。",
        "fetched_at": "抓取时刻 unix 时间戳。增量判断（`known_mids`）看的是它，不是 when。",
        "fetched_iso": "抓取时刻的可读形式。",
        "src": "来源：`keyword`=关键字搜索，`repost`=转发链，`comment`=评论区，"
               "`nonhot_account`=白名单账号时间线，`nonhot_word`=监测词搜索，`nonhot_hashtag`=话题标签搜索。",
        "seed": "如果是转发链带进来的，这里是种子帖的 mid。",
        "verified_type": "作者认证类型（-1/0=无认证，1=个人，2=企业，3=媒体，7=政府，220=达人）。"
                         "**采不到时字段不存在**，不要当 0 读。",
        "followers": "作者粉丝数。同样：采不到时不存在。",
        "_src": "迁移标记：这条是哪个旧 jsonl 文件搬过来的。",
        "at_iso": "迁移标记：旧库的写入时间。",
    },
    # ============================ monitor.verdicts
    ("monitor", "verdicts"): {
        "mid": "被检测的帖 mid；迁进来的旧记录里可能为空串。",
        "module": "哪条判据：whistle/presup/irony/attitude/rumor/early/spam。",
        "topic": "议题名。",
        "score": "该判据的分数（各判据量纲不同，不要跨判据比）。",
        "verdict": "结论文字（`狗哨`/`有预设`/`非反讽`/`不是断言`…）。",
        "cross": "是否是跨帖结论（不是针对单条帖）。",
        "detail": "判据自己的明细。**旧记录是 JSON 字符串，新记录是 dict** —— "
                  "读的时候两种都要处理（`detail.headline` 这类子字段只在 dict 里有）。",
        "at": "检测时刻 unix 时间戳。",
        "at_iso": "检测时刻可读形式。",
        "fetched_at": "这条帖被抓到的时刻。",
        "fetched_iso": "同上，可读形式。",
        "when": "原帖发布时间的原始字符串。",
        "when_iso": "原帖发布时间归一形式。",
        "when_ts": "原帖发布时间戳；0 = 解析失败。",
        "_key": "判据指纹（module+topic+mid+内容的哈希），upsert 去重就靠它。",
        "_src": "迁移标记。",
    },
    # ============================ monitor.rounds
    ("monitor", "rounds"): {
        "module": "判据名（议题级结论这里只有 whistle/rumor/early/spam 这类跨帖判据）。",
        "topic": "议题名。",
        "verdict": "这一轮这一判据的结论。",
        "score": "分数。",
        "run": "第几轮（`runs.id`）。",
        "at": "写入时刻（unix）。",
        "at_iso": "写入时刻可读形式。",
        "detail": "结论明细，字段随判据变化：狗哨看 target_share/targets/presup_share，"
                  "谣言看 n_claims/clusters，水军看 formations/repeaters。"
                  "各子字段含义见本页下的 detail.* 表。",
        "_key": "指纹（迁移记录带）。",
        "_src": "迁移标记。",
    },
    # ============================ monitor.runs
    ("monitor", "runs"): {
        "stats.evidence": "本轮落成的证据卡张数",
        "stats.evidence_fail": "本轮流成的证据卡失败次数（0 才算正常）",
        "stats.evidence_err": "最近一次证据卡失败的错误文本",

        "id": "轮次编号，自增。`rounds.run` 引用它。",
        "started": "开始时间（unix）。",
        "ended": "结束时间（unix）。",
        "fetched": "本轮抓到的帖数（含转发链）。",
        "checked": "本轮送进检测的条数（逐帖判据会乘判据数）。",
        "flagged": "本轮判定命中的条数。",
        "errors": "错误摘要（分号分隔）。",
        "stats": "运行统计：`secs` 耗时、`gate` 限速闸门状态（请求数/存活账号/熔断原因）。",
        "stats.secs": "本轮耗时（秒）。",
        "stats.gate": "限速闸门（FetchGate）的当轮状态。",
        "stats.gate.reqs": "本轮实际发出的请求数。",
        "stats.gate.alive": "还能用的账号数。",
        "stats.gate.total": "账号总数。",
        "stats.gate.trip_in": "熔断剩余秒数（0 = 没熔断）。",
        "stats.gate.trip_reason": "熔断原因。",
        "stats.gate.slots": "每个账号的数组。",
        "stats.gate.slots[]": "每个账号的使用情况：`uid`/`uses`（用过几次）/`fails`（失败几次）/"
                              "`cool`（冷却到何时）/`dead`（是否弃用）。",
        "stats.gate.slots[].uid": "账号 uid。",
        "stats.gate.slots[].uses": "本轮这个号发了几个请求。",
        "stats.gate.slots[].fails": "失败次数。",
        "stats.gate.slots[].cool": "冷却到期时间（unix）。",
        "stats.gate.slots[].dead": "弃用原因（空 = 正常）。",
        "stats.gate.slots[].total": "这个号历史总请求数。",
        "when": "迁移记录带的原帖时间串。",
        "when_iso": "同上。",
        "when_ts": "同上（0 = 无）。",
        "fetched_at": "迁移记录带的抓取时间。",
        "fetched_iso": "同上。",
        "at_iso": "迁移记录带的写入时间。",
        "_key": "迁移标记。",
        "_src": "迁移标记。",
    },
    # ============================ monitor.seeds
    ("monitor", "seeds"): {
        "mid": "被拉过转发链的种子帖 mid。",
        "topic": "议题名。",
        "src": "来源（`thread` = 转发链阶段）。",
        "n_got": "这个种子拉回来多少条转发。",
        "pulled": "上次拉它的时刻（unix）。冷却判断看这个。",
        "when": "种子帖发布时间串（迁移记录才有）。",
        "when_iso": "同上。",
        "when_ts": "同上（0 = 无）。",
        "fetched_at": "迁移标记。",
        "fetched_iso": "迁移标记。",
        "at_iso": "迁移标记。",
        "_src": "迁移标记。",
    },
    # ============================ monitor.watched
    ("monitor", "watched"): {
        "mid": "关注的帖 mid。",
        "topic": "议题名。",
        "why": "为什么进队列：`hot`（热度过线）/`hit`（检测命中）/`manual`（手工加）。只写第一次。",
        "hit": "被检测命中过的标记（布尔）。和 why 分开放，是因为 `$setOnInsert` 只能写一次 why。",
        "heat": "入队时的热度（转+评+赞）。回访按它降序排 —— 0 转发的帖回访十遍也画不出曲线。",
        "added": "入队时刻（unix）。",
        "last_at": "上次回访时刻（unix）。0 = 从没回访过。",
        "rounds": "回访过几次。",
    },
    # ============================ monitor.obs
    ("monitor", "obs"): {
        "at": "观测时刻。**时序集合按 UTC 存**，显示要 +8 小时。",
        "meta": "时序集合的分组键，只放不随时间变的字段。",
        "meta.topic": "议题名 —— 同一议题的观测归成一个序列。",
        "round": "这是第几轮。",
        "n_posts": "窗口内帖数（默认最近 400 条）。**受采集门槛影响**：只统计过点赞门槛的帖。",
        "n_uids": "窗口内不同作者数 —— 议题广度。",
        "n_uids_cum": "该议题**历史累计**账号数（只增不减），广度扩张看它的斜率。",
        "posts_per_uid": "人均发帖数 = n_posts / n_uids。刷屏迹象（>1.5 就要看）。",
        "uid_kinds": "作者认证类型分布（normal/person/org/media/gov/star/other）。",
        "uid_kinds.normal": "无认证的人数。",
        "uid_kinds.person": "个人认证。",
        "uid_kinds.org": "企业/机构认证。",
        "uid_kinds.media": "媒体认证。",
        "uid_kinds.gov": "政务认证。",
        "uid_kinds.star": "达人认证（微博 `verified_type=220`）。",
        "uid_kinds.other": "没见过的认证类型（真·未知，不是「无认证」）。",
        "fans": "作者粉丝数分档分布（0-99/100-999/1k-9.9k/10k-99k/100k+/未知）。",
        "img_kinds": "带图帖的图形态分布（截图/梗图/照片）。截图占比高 = 讨论发生在别处，这里只是搬运。",
        "img_kinds.截图": "截图（CLIP 判，其余平台的文字）。",
        "img_kinds.梗图": "梗图/表情包。",
        "img_kinds.照片": "照片。",
        "fans.0-99": "粉丝 <100 的作者数（路人/小号）。",
        "fans.100-999": "粉丝 100~999。",
        "fans.1k-9.9k": "粉丝 1k~1w。",
        "fans.10k-99k": "粉丝 1w~10w。",
        "fans.100k+": "粉丝 10w+。",
        "fans.未知": "**没采到粉丝数**，不是「0 粉丝」。",
        "followers": "作者粉丝数的统计量（sum/median/max/p90）。",
        "followers.sum": "粉丝数总和。",
        "followers.median": "中位数。",
        "followers.max": "最大值。",
        "followers.p90": "90 分位。",
        "reposts": "转发数的统计量（sum/median/max/p90）。",
        "reposts.sum": "窗口内转发总和。",
        "reposts.median": "中位数。",
        "reposts.max": "最高的一条。",
        "reposts.p90": "90 分位。",
        "comments": "评论数的统计量（同 reposts 四个子字段）。",
        "comments.sum": "评论总和。",
        "comments.median": "中位数。",
        "comments.max": "最大。",
        "comments.p90": "90 分位。",
        "likes": "点赞数的统计量（同 reposts 四个子字段）。",
        "likes.sum": "点赞总和。",
        "likes.median": "中位数。",
        "likes.max": "最大。",
        "likes.p90": "90 分位。",
        "src": "本窗口帖子的来源分布（keyword/repost/comment）。",
        "src.keyword": "关键字搜索来的条数。",
        "src.repost": "转发链带进来的条数（一个人转发一次就是一条）。",
        "src.comment": "评论区来的条数（很少，只有专门拉评论的路径才有）。",
        "search_likes_min": "这一轮采集用的点赞门槛（`SEARCH_MIN_LIKES`）。门槛改过之后 n_posts 会台阶式跳变。",
        "whistle": "狗哨判据的结论：score/verdict/hit。",
        "whistle.score": "分数 0~3。",
        "whistle.verdict": "结论（狗哨/疑似狗哨/单一信号/正常议题/样本不足）。"
                           "2026-11-23 重定：靶子(target_share>=0.30)是必要条件，褒贬(neg_ratio>=0.80)同中且双过严格线(0.35/0.85)才算「狗哨」，否则「疑似狗哨」；预设占比实测 p50=p90=1.00，已降为参考不计分。",
        "whistle.hit": "是否报警：靶子 + 褒贬双中（score>=2）。",
        "whistle.likes_floor": "**历史字段**：曾经在检测端做点赞门槛时记的。现在门槛在采集端，改看 search_likes_min。",
        "whistle.n_below_floor": "历史字段，同上：被门槛挡掉的条数。",
        "whistle.n_posts_checked": "历史字段，同上：过门槛后进检测的条数。",
        "presup": "预设判据结论（score/verdict/hit）。",
        "presup.score": "预设比例。",
        "presup.verdict": "结论（有预设/无明显预设）。",
        "presup.hit": "是否命中。",
        "irony": "反讽判据结论（score/verdict/hit）。",
        "irony.score": "反讽比例。",
        "irony.verdict": "结论。",
        "irony.hit": "是否命中。",
        "attitude": "态度判据结论（score/verdict/hit）：实体数 / 单向贬。",
        "attitude.score": "**实体个数**（不是 0~1 的分数）—— 这个判据是描述性的，"
                          "聚合后的「褒贬单向」看 whistle.neg_ratio。",
        "attitude.verdict": "结论（如「2 个实体 / 1 个贬」）。",
        "attitude.hit": "**恒为 False**：attitude 只给每条帖的实体和褒贬，不下结论。"
                        "别把它当「判据挂了」。",
        "rumor": "谣言判据结论（score/verdict/hit）。",
        "rumor.score": "核验分数。",
        "rumor.verdict": "结论（未核实说法/需核查/单一来源/正常讨论）。"
                         "2026-11-24 起措辞从「疑似谣言」改成「未核实说法」——"
                         "判的是形态（一条可核查说法在没出处的情况下被多人转述），不是真伪。"
                         "2026-11-23 重定：不再用 score 分档（score 在「有人复读+不给来源」时恒为 1.0，实测 84% 命中），改看簇的 spread（独立账号数，门槛随窗口缩放）与 cohesion（逐字复读度）。",
        "rumor.hit": "是否命中。",
        "early": "早期谣言判据结论。目前没有事实库（`factbase`），只会输出「不是断言」/「待核」。",
        "early.score": "分数。",
        "early.verdict": "结论。",
        "early.hit": "是否命中。",
        "spam": "水军判据结论（score/verdict/hit）。",
        "spam.score": "阵型/刷屏痕迹分数。",
        "spam.verdict": "结论（有阵型/无阵型/痕迹很弱）。",
        "spam.hit": "是否命中。",
        "abstract": "抽象度判据（描述性）：这条议题里多少帖在整活。",
        "abstract.score": "**抽象率**（去重口径，0~1）。≥0.25 算「抽象浓度高」。",
        "abstract.verdict": "结论（抽象浓度高 / 有零散整活 / 无整活）。",
        "abstract.hit": "抽象率是否过 `RATIO_THR`（0.30）门槛。",
        "whistle.abstract_ratio": "抽象率（参考值）：整活帖占比。**不计入 whistle 分数**，"
                                  "只在 2/3 且 ≥0.45 时把结论升级为狗哨。",
        "whistle.abstract_upgrade": "这次结论是否靠抽象率从 2/3 升到 3/3。",
        "whistle.target_share": "靶子集中度（obs 里也存一份，series 靠它画走势）。",
        "whistle.neg_ratio": "褒贬单向度（同上）。",
        "whistle.presup_share": "预设集中度（同上）—— 只存分数的话，"
                                "series 只能看到「2→2→2」，看不出靶子在聚拢。",
        "abstract.abstract_ratio": "原始抽象率（和 score 同值，留作历史字段兼容）。",
        "abstract.mean_score": "**均分**：窗口内每条帖的模型概率的平均。"
                               "比率随阈值跳，均分不会 —— 议题间比较用这个更稳。",
    },
    # ============================ monitor.opinion
    ("monitor", "opinion"): {
        "at": "桶边界（CST，对齐到 30 分钟）。**时序集合按 UTC 存**，显示要 +8 小时。",
        "meta.topic": "议题名 —— 同一议题的桶归成一个序列。",
        "n_posts": "这一格**新出现**的帖数（按 `fetched_at` 首次抓到算，不是发帖时间）。"
                   "和 `obs.n_posts` 不是一回事：那个是窗口总量。",
        "n_uids": "这一格的不同作者数。",
        "n_new_uids": "其中**历史上第一次**在这个议题下出现的号数。",
        "new_face_ratio": "新面孔占比 = n_new_uids / n_uids。水军轮换号会把这条压到低位。",
        "posts_per_uid": "人均发帖数。>1.5 说明这一格被少数号占满。",
        "followers_median": "这一格作者的粉丝中位数。骤降=小号涌入。",
        "likes_median": "这一格帖子的点赞中位数（**只算赞>0 的帖**；全是 0 时记 null）。",
        "likes_n": "带赞（>0）的帖数 —— `likes_median` 的分母。转发链碎片赞恒为 0，"
                   "全算进去会把中位数压成 0。",
        "likes_sum": "这一格帖子的点赞总和。",
        "n_fresh": "**真新帖**：发布时刻（`when`）就落在这一格里的帖数。"
                   "和 `n_posts` 的差 = 我们晚知道多久。搜索接口返回的多是历史热帖，"
                   "所以这一列多数是 0，正好说明「补采」占了多大比例。",
        "n_fresh_uids": "真新帖的不同作者数。",
        "dup_share": "同文占比：同格内正文前 60 字完全相同的帖占比（复读/刷屏的代理指标）。"
                     "**不用** `dup_n` —— 那是 `post_stats` 上的字段，`posts` 里没有。",
        "stale_share": "补采比例：这一格里「发布超过 24 小时之后才被我们抓到」的帖占比。"
                       "≥0.5 判为补采格（`backfill`）。",
        "backfill": "这一格是补采来的（`stale_share ≥ 0.5`）：数字涨的是「我们知道得晚」，"
                    "不是「舆情在涨」。",
        "shot_share": "截图帖占比。高=讨论发生在别处，这里只是搬运。",
        "abstract_share": "整活帖占比（`posts.abstract_hit`）。",
        "n_senti": "这一格里有褒贬判定（attitude）的帖数。0 时下面两个是 null，不是 0。",
        "neg_share": "贬多于褒的帖占比。",
        "pos_share": "褒多于贬的帖占比。",
        "z": "`{字段: z}`，对 n_posts / n_uids / n_new_uids 各算一个。"
             "用中位数/MAD，尺度为 0 时退回泊松 sqrt(中位数+1)。",
        "z.n_posts": "帖量偏离基线多少个尺度。",
        "z.n_uids": "账号数偏离。",
        "z.n_new_uids": "新号数偏离。",
        "meta": "时序集合的分组键，只放不随时间变的字段（这里只有 `meta.topic`）。",
        "base": "`{字段: slot|global|none}` —— 用的是同格基线还是全局基线。"
                "`global` 的可信度低一档（同格历史不足 3 个点），`none` = 历史不足 5 个点，没算。",
        "base.n_posts": "帖量用的是哪种基线。",
        "base.n_uids": "账号数用的是哪种基线。",
        "base.n_new_uids": "新号数用的是哪种基线。",
        "gap_min": "距上一格的分钟数。",
        "gap": "**采集断档**：间隔超过 90 分钟，且这段时间全库没有任何入库。"
               "只看同一议题分不清「停了」和「这议题没新帖」，所以拿全库活动当基准。",
        "z_peak": "三个 z 里绝对值最大的那个。",
        "after_gap": "断档后第一次采集仍报警（要求 `n_posts ≥ 8`，因为那格可能是积压。",
        "after_backfill": "补采格仍报警（同样要求 `n_posts ≥ 8`）。",
        "alarm": "报警：`z_peak ≥ 2.5` 且 `n_posts ≥ 3` 且既非断档也非补采；"
                 "断档/补采格要过 8 帖才报（见 after_gap / after_backfill）。",
    },
    # ============================ monitor.post_stats
    ("monitor", "post_stats"): {
        "at": "快照时刻（时序集合按 UTC 存，显示 +8 小时）。**严格递增**，同一毫秒撞车会 +1ms。",
        "meta": "分组键。",
        "meta.mid": "帖 mid —— 同一帖的所有点连成它的热度时间线。",
        "reposts": "累计转发数。",
        "comments": "累计评论数。",
        "likes": "累计点赞数。",
        "n_reposters": "转发链里**去重后的账号数**（翻 repost_pages 页）。不是转发条数。",
        "n_commenters": "评论区去重后的账号数（翻 comment_pages 页）。",
        "n_both": "既转发又评论的账号数。越高越像同一批人在两个动作里跟进。",
        "uid_kinds": "转发者的认证类型分布（和 obs.uid_kinds 同一套口径）。",
        "uid_kinds.normal": "无认证。",
        "uid_kinds.person": "个人认证。",
        "uid_kinds.org": "企业/机构。",
        "uid_kinds.media": "媒体。",
        "uid_kinds.gov": "政务。",
        "uid_kinds.star": "达人。",
        "uid_kinds.other": "没见过的认证类型。",
        "fans": "转发者粉丝数分档分布。",
        "fans.0-99": "粉丝 <100。",
        "fans.100-999": "100~999。",
        "fans.1k-9.9k": "1k~1w。",
        "fans.10k-99k": "1w~10w。",
        "fans.100k+": "10w+。",
        "fans.未知": "没采到粉丝数。",
        "genders": "转发者性别分布（m/f/u）。**评论者没有这个字段**，所以只有转发链那份。",
        "genders.m": "男。",
        "genders.f": "女。",
        "genders.u": "未知。",
        "repost_pages": "这次翻了转发链几页。**广度只在页数相同的点之间可比**（1 页→2 页会让转发者数凭空翻倍）。",
        "comment_pages": "这次翻了评论区几页。",
        "dup_n": "**同文簇大小**：这条帖所属议题窗口里，与它文本几乎相同的帖数（含自己）。"
                 "复读/刷屏信号，会随搬运长大。",
        "dup_uniq": "窗口里共有多少种说法（去重后）—— 和 dup_n 一起看传播集中度。",
        "img_kind": "这条帖的图形态（截图/梗图/照片）。跟着点存，能看「它一直是截图吗」。",
        "ocr_n": "这条帖截图的 OCR 字数（0/缺 = 图里没字）。",
    },
    # ============================ monitor.hot_items
    ("monitor", "hot_items"): {
        "ts": "快照时刻（unix）。同一拍的所有词共享一个 ts。",
        "word": "榜面文字（带 # 的按原文）。",
        "rank": "排名，1 = 第 1 位。**没有热度值**，只能拿它当代理。",
        "query": "从 scheme 里抠出来的搜索词（剥掉 #）—— `word` 常带修饰，搜的时候用这个。",
        "uid": "抓这一拍用的账号 uid。",
        "board": "所属榜单：realtimehot=主榜；tech/life/sport/city=分类榜（2026-11-27 接入，桌面端 s.weibo.com 抓的，条数少但领域独立）",
},
    # ============================ monitor.demog_cache
    ("monitor", "demog_cache"): {
        "_id": "缓存键：`d:<uid>` 属性明细 / `p:<uid>` 领域画像。",
        "at": "写入时刻（unix 秒）。",
        "v": "缓存值：`d:` 键存 detail() 的返回、`p:` 键存 profile() 的返回；"
             "子字段见下面 `v.*`（两套键的并集，读侧一律 `dict.get`）。",
        "v.uid": "号 uid（与 `_id` 的后半段相同，留着方便整条读）。",
        "v.ok": "这次抓取成不成功。`False` 是「问了但没拿到」（权限/删号/接口变了），不是「这个号没有属性」。",
        "v.gender": "性别（m/f，空 = 没填）。",
        "v.name": "昵称。",
        "v.fans": "粉丝数。",
        "v.posts": "微博数。",
        "v.verified": "是否认证。",
        "v.desc": "简介（截 60 字）。",
        "v.avatar": "头像 URL。",
        "v.default_avatar": "头像是不是默认图 —— 批量注册号最便宜的一个特征。",
        "v.birthday": "生日（detail 页给的原样字符串）。",
        "v.age": "按生日算的年龄。",
        "v.age_days": "生日距今天数（用来判断「生日字段是不是乱填的」）。",
        "v.ip": "属地。",
        "v.reg_day": "注册日。",
        "v.created_at": "注册时间戳（detail 页给的原值）。",
        "v.at": "这条缓存自身的抓取时刻（与顶层 `at` 同源，兼容旧格式）。",
        "v.top": "主领域名（`p:` 键）。",
        "v.share": "主领域占比 0~1（`p:` 键）。",
        "v.n": "参与分类的帖数（`p:` 键）。",
        "v.ns": "`{领域: 帖数}`（`p:` 键）。",
        "v.domains": "`{领域: 帖数}`，本地语料 + 主页文本合并后的分布（`p:` 键）。",
        "v.domains_like": "同上，只算他点赞/转发的那些（`p:` 键）。",
        "v.top_like": "点赞/转发里最多的领域（`p:` 键）。",
        "v.share_like": "点赞/转发主领域占比（`p:` 键）。",
        "v.n_like": "点赞/转发的样本条数（`p:` 键）。",
        "v.ns_like": "`{领域: 条数}`（`p:` 键）。",
    },
    # ============================ monitor.hot_posts
    ("monitor", "hot_posts"): {
        "ts": "入库时刻（unix）。",
        "word": "从哪个热榜词搜来的。",
        "mid": "帖 id。",
        "uid": "作者 uid。",
        "name": "作者昵称。",
        "followers": "作者粉丝数。",
        "likes": "点赞数（搜索那一刻）。",
        "reposts": "转发数。",
        "comments": "评论数。",
        "when": "原帖发布日。",
        "text": "正文（纯文本）。",
        "by_uid": "`{uid: 条数}` —— 这一个词下每个号发了几条，直接看刷屏。",
        "entity": "实体层采集写入：这一行是按哪个实体搜来的（`src=entity` 时才有）。",
        "event_id": "事件 ID（`e:<sha1>`，见 `monitor.event_ids`）。同一件事的不同说法落同一个值。",
        "event_act": "主作用（一个词，如 `身亡` / `判决` / `其它`）。",
        "event_acts": "命中的全部动作（按严重度，最多 3 个）；`event_id` 只按第一个算。",
    },
    # ============================ monitor.login_check
    ("monitor", "users"): {
        "_id": "历史行是 ObjectId 字符串，新行由 mongo 生成；**一律按 `uid` 查，别构造 `_id`**。",
        "uid": "账号 uid（普通字段，两条写入线都用它做键）。",
        "gap_median_s": "主页最近 10 帖的相邻发帖间隔中位数（秒）。搬运号 11~123 秒，真人 1400~74000 秒 —— "
                        "两组差两个数量级，所以 `media_bot` 阈值不敏感。仅核验线写。",
        "kind": "档位：media_bot / media / suspect / normal / unknown（见 `vetting.classify`）。仅核验线写。",
        "vet_at": "核验时刻（unix）。仅核验线写。",
        "src": "数据来源：`vet` = 主页接口核验（`fill` 粉丝真值）；缺省 = `user_profile` 的采集画像。",
        "profile": "画像：昵称/粉丝/关注/发博数/认证/简介（`user_profile` 与核验线共用这个子文档）。",
        "profile.name": "昵称。",
        "profile.followers": "粉丝数。**核验线写进来的是真值**（`27.2万` → 272000）；"
                             "采集线写的是搜索卡片上的值，可能缺失。",
        "profile.following": "关注数。",
        "profile.posts": "累计发博数（养号看「发博数 ÷ 粉丝数」）。",
        "profile.verified": "是否认证（认证号可疑度 −1）。",
        "profile.desc": "简介（空简介 +1 分「养号特征」）。",
        "fetched_at": "采集画像的抓取时间（7 天过期重取）。核验线不写这个字段，用 `vet_at`。",
    },
    ("monitor", "login_check"): {
        "ts": "体检时刻（unix）。一天一次就够。",
        "uid": "账号 uid。",
        "ok": "`/api/config` 里 `login` 是否为真 —— Cookie 失效时接口不报错，只返回 false。",
        "search_ok": "搜索探针是否可用：实际调用 `WeiboClient.search('微博', sort='hot')` 返回 ≥1 条为 true；登录字段正常但搜索失败也算不可用（2026-12-20 起写）。",
        "search_n": "搜索探针返回的博文数（0 表示失败或无结果）。",
        "search_err": "搜索探针失败原因（异常名/说明）；成功为空串。",
        "login_at": "登录时刻（从 `SSOLoginState` Cookie 直接读，比自己的元数据可靠）。",
        "age_days": "已登录多少天。实测寿命约 15 天（2026-11-06 登录 → 11-20 20:20 失效）。",
        "left_days": "估计还剩多少天（15 − age_days，负数表示超期但还活着）。",
        "crawl": "这个号是否承担抓取。",
        "act": "这个号是否承担互动。",
    },
    ("monitor", "cascade_slots"): {
        "first": "开始跟踪的时刻（epoch 秒）",
        "last": "最近一次成功采样的时刻（epoch 秒）",
        "n": "已经采到几个点（决定下次间隔，>24 退役）",
        "next_due": "下次必采的时刻（epoch 秒；0 = 已退役）。到点的帖在 _due 里排最前",
    },
    ("monitor", "heartbeat"): {
        "name": "任务名（也作为 `_id`）：monitor / cascade / hot_watch / cards / comments / stream / event / threads。",
        "at": "最后一次心跳的 unix 时间。**只有它新鲜不算正常**，还要看 `items_out`。",
        "ok": "这一轮业务是否正常结束（异常时 `err` 有原因）。",
        "err": "这一轮的异常摘要（出错才写）。",
        "items_out": "**这一轮产出了多少条**（monitor 是抓到的帖数、hot_watch 是快照条数）。"
                     "连续 `zero_streak` 轮为 0 → 判异常，这是抓「活着但空转」的唯一依据。",
        "prev_items_out": "上一轮的产出量，方便一眼看出「从 40 掉到 0」。",
        "zero_streak": "连续零产出的轮数。达到判据里的 `zero_rounds` 就报警。",
        "round_no": "第几轮（进程内计数；进程重启会归零）。",
        "took_s": "这一轮耗时（秒）。",
        "quota_wait_s": "这一轮花在等配额上的秒数 —— 变慢时先看它。",
        "pid": "进程 pid。**注意 PID 复用**：pid 相同不代表同一个进程，还要看 `started_at`。",
        "started_at": "进程启动时刻（unix），和 pid 一起用来识别「是不是同一个进程」。",
        "code_md5": "写心跳时 `src/*.py` + `scripts/*.py` 的 name+mtime 摘要。和 `daemons.sh` 的"
                    "「代码」列对不上，就说明这个常驻在跑旧代码。",
        "extra": "各任务自己的附加字段（monitor 写 `checked/failed/vet/hit`）。",
        "extra.checked": "这一轮判了多少条帖。",
        "extra.failed": "这一轮失败的请求数。",
        "extra.vet": "这一轮核验了多少个账号主页。",
        "extra.hit": "这一轮命中的判据条数。",
        "history": "最近 `KEEP=20` 轮的历史（`[{at, items_out, ok}]`），用来判断「是偶发还是持续」。",
        "history[].at": "那一轮的心跳时刻。",
        "history[].items_out": "那一轮的产出量。",
        "history[].ok": "那一轮是否正常结束。",
    },
    # ============================ 检测日集合（whistle / rumor / spam 共用一套骨架）
    ("*", "*"): {
        "detail.min_likes": "抽象判据的点赞门槛（词表命中要达此赞数才算 hit）",
        "detail.n_lex_only": "词表命中但未过点赞门槛的帖数",
        "detail.ablate": "本轮是否跑了消融（关掉某个判据看结论变化）",
        "extra.*": "心跳/观测附加字段（各进程自己塞的计数，如 cands/words/outcome）",
        "detail.formations[].*": "阵型元素字段（score/accounts/coverage/span_h/tag…），结构见 spam 段",
        # 锚点：一条判定必须能指出「指的是哪一件事」（2026-11-27 加）。
        # 判定与卡面共用同一份样本（2026-12-07 加）。
        "detail.sample_mids": "判定当时实际用到的帖（mid 列表，上限 SPAM_MAX_SAMPLE_MIDS=400，按发布时间取最早）。卡面按这些 mid 精确取回，不再按话题重查——两边才是同一份样本；老行没有这个键，卡面回落到重取并注明。",
        "detail.anchor_offtopic": "锚点与本议题不相关（true 表示这批号转的原帖与本议题无关，该行降级为「同批号转发与本议题无关」，hit=False）。",
        "detail.anchor": "**这条判定指的是哪一件事**。空 {} = 没有共同锚点，卡里只能写单点证据。",
        # promo 检测器（src/det_promo.py，2026-12-04）：kinds 的键是信号名，
        # samples 的元素带命中的信号标签，两者都是动态键，必须用 `*` 通配。
        "detail.ratio": "推广形态帖占比（0~1）：命中至少 3 个信号（动作/品牌/零赞/标签墙）的帖数 ÷ 样本帖数。",
        "detail.kinds.*": "按信号类型分的帖数（动作 / 品牌 / 零赞 / 标签墙）。",
        "detail.samples[]": "被判为推广形态的样帖（含 text/tags/uid）。",
        "detail.samples[].tags": "该帖命中的信号列表（动作 / 品牌 / 零赞 / 标签墙）。",
        "detail.anchor.kind": "锚点种类：`seed`=这批号共同转发的原帖；`text`=同一个号反复发的那段话。",
        "detail.anchor.seed": "kind=seed 时的原帖 mid。",
        "detail.anchor.text": "kind=text 时被复读的那段正文（剥过 `//@`）。",
        "detail.anchor.uid": "kind=text 时发这段的号。",
        "detail.anchor.name": "kind=text 时该号昵称。",
        "detail.anchor.n_posts": "kind=text 时该号在本窗口发了多少条。",
        "detail.anchor.overlap": "kind=text 时相邻两条的 4-gram 相似度中位。",
        "detail.anchor.n_uids": "kind=seed 时有多少个号转了这条。",
        "detail.anchor.uids": "kind=seed 时转这条的号列表（卡片按它取证据帖）。",
        "detail.anchor.bucket_at": "kind=seed 时那一分钟桶的起点（判「齐发」用）。",
        "rejudged": "被 `scripts.rejudge` 重算覆盖的时刻（判据改口径后回填历史行用）。",
        "detail.scores[].*": "逐帖评分元素字段（prob/hit/kinds/lex…），结构见 abstract 段",
        "mid": "帖 mid。**跨帖结论行是 `__topic__议题名`**（如 `__topic__女司机`），不是真帖。",
        "module": "哪条判据写的这一行。同一集合里混着多条判据，按它过滤。",
        "topic": "议题名。",
        "score": "该判据的分数。量纲随判据变，别跨判据比。",
        "verdict": "结论文字。",
        "hit": "这条是否命中。**只留命中会分不清「没检测出」和「检测器挂了」，所以全量也存。**",
        "detail": "判据明细（结构随 module 变，见下面各 module 的子字段）。",
        "text": "帖正文快照，**纯文本、不截断**（写库时剥 HTML）。带进来是为了能直接翻阅，不用回 posts 再查。",
        "text_rev": "清洗版本（1=首次回填、2=换成 HTMLParser 后重清洗）。",
        "text_raw": "剥 HTML 之前的原文，**只在真的被改动时才有这个字段**（2026-12-07 起写入）。"
                    "没有它就只能就地重洗且不可回滚，见 `scripts/backfill_text.py`。",
        "text_truncated": "**这条正文是微博给的截断版**（长文只给前一段）。"
                          "取全文：`bash mongo.sh fulltext <mid> --save`。",
        "uid": "发帖人 uid。",
        "name": "发帖人昵称。",
        "when": "原帖时间原始串。",
        "when_iso": "原帖时间归一形式（旧记录可能为空）。",
        "when_ts": "原帖时间戳（0 = 解析失败）。",
        "reposts": "抓这条帖时的转发数快照。",
        "comments": "评论数快照。",
        "likes": "点赞数快照。",
        "src": "帖的来源（keyword/repost）。",
        "at": "写入时刻 unix 时间戳。",
        "at_iso": "写入时刻可读形式。",
        "_det_day": "检测日 `YYYYMMDD`（和集合名一致，便于跨集合查）。",
        "_key": "判据指纹：同一帖同一判据同内容只留一行（upsert）。",
        "_src": "迁移标记：来自哪个旧 jsonl。",
        "fetched_at": "抓这条帖的时刻（迁移记录才带，新记录看 monitor.posts）。",
        "fetched_iso": "同上，可读形式。",
        "_migrated_from": "迁移标记：从哪个旧库搬来的。",
    },
}

# ── 二创发布线（2026-11-27 接入）──────────────────────────────────────────
# 这条线不进检测、不进证据卡：它消费 abstract 的判定结果，产出「点评 + 原帖图」。
# 单独写一份说明是因为字段名和证据线重叠（topic/style/risk 等在两边语义不同）。
FIELD_DOC.update({
    ("monitor", "card_cursors"): {
        "last_max_pub": "水位线：已出过卡的样本里最大的发布时间（epoch 秒）",
        "last_card_at": "上一张卡的出卡时刻（处理时间）",
        "n_cards": "累计出卡次数",
        "last_path": "上一张卡的文件路径",
        "last_day": "上一张卡的检测日",
        "last_pub_lo": "上一张卡样本的最早发布时间",
        "last_pub_hi": "上一张卡样本的最晚发布时间",
        "last_n": "上一张卡的样本条数",
        "last_n_known": "其中有发布时间的条数（缺失≠0）",
    },
    ("monitor", "talk_queue"): {
        "drop_at": "人工丢掉这条草稿的时刻（`article.sh drop`）。",
        "src_mid": "被二创的原帖 mid",
        "topic": "来源议题或热搜词",
        "text_orig": "原帖正文（卡片图里印的那段）",
        "name": "原帖作者昵称（卡片图里印）",
        "when": "原帖发布时间（卡片图里印）",
        "talk": "生成的点评/吐槽",
        "text_final": "实际发布的正文 = 点评 + 三个话题",
        "tags": "三个话题（微博格式 #话题#）",
        "style": "点评手法：顺推/排比/换算/反问/归谬",
        "stance": "态度：支持/反对/中立/反讽（模型自己标）",
        "risk": "风险档：低/中/高",
        "risk_why": "风险理由（一句话）",
        "card": "卡片图路径（article/publish/<日期>/<mid>.png）",
        "status": "ready=待发 / posted=已发 / dropped=放弃",
        "created_at": "生成时间戳",
        "posted_at": "发布时间戳（posted 时才有）",
        "post_mid": "发布成功后微博返回的 mid",
        "day": "生成日期 YYYYMMDD（= 目录名）",
        "review_at": "草稿进入待审队列的时刻（`article.sh draft` 写入）；超过 24 小时没 ok/drop 的，`patrol` 会报「草稿积压」",
    },
    ("monitor", "publish_log"): {
        "mid": "发布任务键：自动卡为 spam:<topic>:<fp[:16]>；旧记录为 spam:<day>:<topic>",
        "text": "实际发出的正文",
        "at": "发布时刻（UNIX 秒）",
        "ts": "发布时刻（UTC 秒）",
        "topic": "来源议题或热搜词",
        "style": "卡片类别/点评手法：spam=水军检测卡",
        "risk": "风险档",
        "tags": "带的三个话题",
        "card": "卡片图路径",
        "pic_id": "微博图片 ID（uploadPic 返回）",
        "post_mid": "发出去的微博 mid",
        "fans_before": "发布前粉丝数（拿不到为 None）",
        "fp": "spam 自动发布的报警锚点博文正文指纹（去空白 SHA-1）",
        "anchor_mid": "spam 报警锚点原帖 mid",
        "raw": "接口原始回包（排错用）",
        "day": "发布日期 YYYYMMDD",
    },
    ("monitor", "publish_outcomes"): {
        "_id": "发布 mid",
        "post_mid": "发出去的微博 mid",
        "src_mid": "被二创的原帖 mid",
        "kind": "卡片类别（这里是 post）",
        "style": "点评手法",
        "risk": "风险档",
        "tags": "带的三个话题",
        "fans_before": "发布前粉丝数",
        "fans_now": "回填时粉丝数",
        "fans_delta": "粉丝变化（缺失时为空，不记 0）",
        "reposts": "回填时的转发数",
        "comments": "回填时的评论数",
        "likes": "回填时的赞数",
        "score": "互动分 = 赞 + 2×评 + 3×转",
        "published_at": "发布时间戳",
        "at": "回填时间戳",
        "ok": "回填是否成功",
    },
    ("monitor", "cardid_cards"): {
        "_id": "Mongo 自动生成的 ObjectId（不参与业务语义）",
        "uid": "卡片身份证：sha1(kind|subject)[:12]，同一卡型同一对象永远不变",
        "kind": "卡片类型（subject/buzz/claim 等）",
        "subject": "卡片对象名（议题/词条/说法等）",
        "uids": "这张卡证据涉及的账号 uid 列表",
        "reposters": "补画像时从转发链补充的账号 uid 列表（可选）",
        "path": "卡片 Markdown 文件路径",
        "rebuild": "补画像后重建这张卡要跑的命令（可选）",
        "filled_at": "是否已经跑过画像补全（补全流程写回）",
        "missing_after": "补全后仍缺画像的账号 uid 列表",
        "saved_at": "记录保存时间（本地时间字符串，排错用）",
    },
})

# detail 的子字段：三条线（whistle/rumor/spam）和 monitor.rounds 共用一套语义，
# 所以单独放一份 —— 同一个字段名在三处各写一份说明，迟早会漂。
DETAIL_DOC: dict[str, str] = {
    "detail.shot_share": "截图帖（图内文字≥40 字）占带图帖的比例 —— 二手转述的强度；",
    "detail.shot_n": "截图帖条数；",
    "detail.shot_pic_n": "带图帖条数（分母）。图没抓到就为 0，不是「没有二手转述」；",
    "detail.batch.span_h": "这批号发帖的**发布时间**跨度（小时）。抓取时间是我们的采样节奏，发布时刻才是事件本身；",
    "detail.batch.span_unknown": "是否算不出跨度（缺 when）。算不出就不能说「一次齐发」；",
    "detail.batch.long_span": "跨度是否超过 BATCH_SPAN_MAX_H（6 小时）→ 判定改成「同批号长期搬运」；",
    "detail.patched": "这一行是事后批量修正过的（旧口径已废弃），值为修正说明；",

    "detail.bots": "已知搬运号对号结果：窗口里有多少帖是名单里的号发的",
    "detail.bots.n": "命中帖数",
    "detail.bots.n_uids": "涉及的搬运号个数",
    "detail.bots.uids": "涉及的搬运号 uid（前 8 个）",
    "detail.bots.names": "涉及的搬运号昵称（前 5 个）",
    "detail.bots.share": "命中帖占窗口帖数的比例",
    "detail.bots.roster": "核验名单当前有多少个号",
    "detail.bots.hit": "是否够格报警（≥8 帖且占比 ≥15%）",
    # ---- 软水军（2026-12-15；个人大号跨号同稿长文，不是低粉/连号那类硬信号）
    "detail.soft": "软水军判据：个人外观的大号跨号发同一篇 ≥60 字长文",
    "detail.soft.hit": "有没有达到 SOFT_MIN_UIDS 个个人大号的同稿长文组",
    "detail.soft.min_chars": "长文下限（SOFT_MIN_CHARS=60）",
    "detail.soft.min_fans": "个人大号粉丝下限（SOFT_MIN_FANS=10000）",
    "detail.soft.n_groups": "命中组数（全部）",
    "detail.soft.n_soft": "命中组里的个人大号数（求和）",
    "detail.soft.n_cross_month": "软水军同稿组里，组内发帖跨了 ≥2 个自然月（CST）的组数",
    "detail.soft.groups": "同稿组（最多 3 组）：{n_posts,n_uids,n_soft,org_share,uids,names,soft_names,text,cross_month,span_h,oldest_ts,newest_ts,n_months}",
    "detail.soft.groups[].uids": "该组账号 uid（前 10）",
    "detail.soft.groups[].n_posts": "该同稿组的帖子数",
    "detail.soft.groups[].n_uids": "该同稿组的账号数",
    "detail.soft.groups[].n_soft": "该同稿组里个人外观大号的账号数",
    "detail.soft.groups[].names": "该组账号昵称（前 5）",
    "detail.soft.groups[].soft_names": "其中个人大号的昵称（前 5）",
    "detail.soft.groups[].org_share": "该组政务/媒体/机构号占比（≥0.50 不算软水军）",
    "detail.soft.groups[].text": "该组共同正文（前 50 字）",
    "detail.soft.groups[].cross_month": "该同稿组是否跨了 ≥2 个自然月（旧稿隔月重发）",
    "detail.soft.groups[].span_h": "组内最早到最晚发帖的小时数",
    "detail.soft.groups[].oldest_ts": "组内最早发帖时间戳（秒）",
    "detail.soft.groups[].newest_ts": "组内最晚发帖时间戳（秒）",
    "detail.soft.groups[].n_months": "组内发帖覆盖的自然月数（CST）",
    # ---- 狗哨
    "detail.n": "进检测的帖数（议题结论行）。",
    "detail.n_ok": "**可判**帖数（剥掉转发空文、太短的之后）。分母要用它，别用 n。",
    "detail.target_share": "靶子集中度 top3 占比。**-1 = 测不了**（帖太少或靶子抽不出来），不是 0。",
    "detail.target_n_hit": "有靶子的帖数（分母 target_n 是可判帖数）。2026-11-29 起 whistle 的 share 用 n_hit/n 而不是 focus() 的 top3/全部实体提及；MIN_HIT_POSTS=15 挡小样本。",
    "detail.targets": "[(靶子, 次数)]，最多 5 个。",
    "detail.neg_ratio": "褒贬单向度：负面占比。",
    "detail.top_neg": "[(实体, 贬次数, 褒次数)]，最多 8 个（负向优先）。",
    "detail.entities": "实体链接结果：[[实体, 贬, 褒], ...] 最多 10 个。"
                       "按提及次数排序 —— 完整表在 `attitude` 逐帖行的 `detail.items` 里。",
    "detail.presup_share": "预设集中度：最多人共享的那个预设所占比例。",
    "detail.top_presup": "[(预设词, 次数)]，最多 5 个。",
    "detail.headline": "一句话结论（警报里显示的就是它）。",
    "detail.notes": "判据自己的备注（模块不可用、抽取出错等）。",
    "detail.kinds": "图形态分档（`{截图|梗图|照片|纯图/视频: 条数}`），来自 CLIP 判图。",
    "detail.kinds.纯图/视频": "既不是截图也不是梗图的图帖（照片/视频封面）。",
    "detail.n_short": "帖子太短（剥掉 @ 和转发链后不足判据门槛）而被跳过的条数。"
                      "它不是 0 的时候，`n_ok` 才有意义 —— 分母不是 `n`。",
    "detail.scores": "逐帖明细（`--ablate` 时才有）：每条的 mid/分数/命中/类型，"
                     "用来人工复核「这个结论是怎么来的」。",
    "detail.scores[].mid": "帖 id。",
    "detail.scores[].score": "这条帖的分数。",
    "detail.scores[].hit": "这条帖是否命中。",
    "detail.scores[].kinds": "命中的类型（词表/模型给出的标签）。",
    "detail.scores[].ocr_score": "截图通道的分数（有 OCR 文本时才有）。",
    # ---- 水军协同转发（detail.coordination）
    "detail.coordination": "协同转发分析结果（`coordination()` 的输出）。",
    "detail.coordination.n_nodes": "参与共转图的账号数。",
    "detail.coordination.n_seeds": "图里用到的原帖（seed）数。",
    "detail.coordination.clusters": "疑似协同簇列表（标签传播社区 + 低粉 + 跨多帖同时出现）。",
    "detail.coordination.odd_accounts": "异常号：粉少但跨多条原帖转发。",
    "detail.coordination.clusters[].root": "簇的代表账号（社区标签）。",
    "detail.coordination.clusters[].n": "簇内账号数。",
    "detail.coordination.clusters[].fans_median": "簇内粉丝中位数。低=小号堆。",
    "detail.coordination.clusters[].seeds": "这簇共同转过的原帖条数。",
    "detail.coordination.clusters[].uids": "簇内账号 uid 列表。",
    "detail.coordination.clusters[].names": "簇内账号昵称列表。",
    "detail.coordination.cross": "跨帖号：在 ≥2 条原帖下都出现过的账号（不要求彼此认识）。",
    "detail.coordination.cross[]": "跨帖号条目：[{uid, name, fans, seeds}]。",
    "detail.coordination.cross[].uid": "跨帖号 uid。",
    "detail.coordination.cross[].name": "跨帖号昵称。",
    "detail.coordination.cross[].fans": "跨帖号粉丝数。",
    "detail.coordination.cross[].seeds": "它出现在多少条原帖下（≥2 才进这个列表）。",
    "detail.coordination.cross_n": "跨帖号总数（不筛粉丝）。",
    "detail.coordination.cross_low_n": "其中粉丝 <100 的个数。"
                                     "2026-11-23 起要 ≥4 个且占原帖数 ≥15% 才判「疑似跨帖号协同」（原口径 ≥3 在 17% 的议题轮次上都命中）。",
    "detail.coordination.odd_accounts[].uid": "异常号 uid。",    "detail.coordination.odd_accounts[].name": "异常号昵称。",
    "detail.coordination.odd_accounts[].fans": "异常号粉丝数（<100）。",
    "detail.coordination.odd_accounts[].seeds": "它跨了几条原帖转发。",
    # ---- 水军：批次投放（src/cohort.py::batch_signal + src/vetting.py 主页核验）
    "detail.batch": "批次投放判据（水军线）：在 30 分钟桶上找「同一批号被同时唤起」的痕迹。",
    "detail.batch.hit": "本地判据是否命中（连号段 ≥3 个号，或跨号同稿 ≥3 个号）。",
    "detail.batch.hit_by": "哪条证据命中：`uid_segment`（uid 连号段）/ `dup_text`（跨号同稿）。",
    "detail.batch.verdict": "本地结论文字（固定字符串，数字都在下面的字段里）。",
    "detail.batch.coverage": "连号覆盖率：桶内落在同一个连号段里的账号占比。"
                             "全库 266 个 ≥8 帖桶的零分布 p99=0.167、max=0.25，"
                             "所以 0.20 门槛只放行 1 个桶（实测假阳性 0/266）。",
    "detail.batch.segments": "连号段列表：[{start, end, n}]。",
    "detail.batch.batch_uids": "连号段里的账号 uid。",
    "detail.batch.batch_names": "连号段里的账号昵称。",
    "detail.batch.batch_kinds": "连号段里账号的结构分档（media/low/none/mid）。",
    "detail.batch.dup_accounts": "跨号同稿涉及的账号数。",
    "detail.batch.dup_share": "跨号同稿帖占桶内帖数的比例。",
    "detail.batch.dup_groups": "同稿团：[{n_posts, n_uids, low_n, uids, names, text}]。",
    "detail.batch.dup_groups[].uids": "同稿团的账号 uid（monitor 用它做主页核验）。",
    "detail.batch.dup_groups[].low_n": "同稿团里低粉/粉丝未知的号数。",
    "detail.batch.dup_groups[].names": "同稿团里的昵称（前 5 个）。",
    "detail.batch.dup_groups[].text": "同稿团的共同正文（前 50 字）—— 人工一眼能看出是通稿还是品牌话术。",
    "detail.batch.dup_groups[].n_posts": "同稿团里的帖数。",
    "detail.batch.dup_groups[].n_uids": "同稿团里的账号数。",
    "detail.batch.bucket_at": "命中的那个 30 分钟桶的起点（unix 秒）。",
    "detail.batch.n_hit_buckets": "窗口内命中桶的个数。",
    "detail.batch.n_near": "near-miss 桶数：没到门槛但「像」（连号或同稿只差一点）。",
    "detail.batch.near_cases": "near-miss 明细：[{bucket_at, coverage, dup_accounts, dup_groups, strength}]。",
    "detail.batch.near_cases[].strength": "像的程度 0~1（用于排序，不是概率）。",
    "detail.batch.kinds": "桶内账号结构分布（media/low/none/mid 各自的个数）。",
    "detail.batch.kinds.media": "官方/机构号个数（verified 或名字像媒体）。",
    "detail.batch.kinds.low": "粉丝 0~99 的号数。",
    "detail.batch.kinds.none": "粉丝未知的号数（缺失值要和 0 分开，否则「低粉」判据吃脏数据）。",
    "detail.batch.kinds.mid": "其余（粉丝 ≥100 且非机构）。",
    "detail.batch.near_cases[].bucket_at": "near-miss 那个桶的起点（unix 秒）。",
    "detail.batch.near_cases[].coverage": "该桶的连号覆盖率。",
    "detail.batch.near_cases[].dup_accounts": "该桶的跨号同稿账号数。",
    "detail.batch.near_cases[].dup_groups": "该桶的同稿团（结构同 detail.batch.dup_groups）。",
    "detail.batch.vet_hit": "**主页核验**（src/vetting.py）是否确认里面有自动化搬运号。"
                            "同稿只是线索；核验出 media_bot 才算证据，monitor 据此把结论升级成「自动化搬运矩阵」。",
    "detail.batch.vet": "主页核验小结：{n, kinds, bots, n_bots, n_media, normal, hit}。",
    "detail.batch.vet.n": "本轮被核验的账号数（其余命中缓存，不重复请求）。",
    "detail.batch.vet.kinds": "各档账号数：media_bot（每 11 秒一帖的搬运号）/ media（官方机构）/ suspect（粉丝少、发得少）/ normal / unknown。",
    "detail.batch.vet.bots": "确认的搬运号：[{uid, name, fans, posts, gap_s}]，gap_s 是主页相邻发帖间隔中位数。",
    "detail.batch.vet.bots[].uid": "搬运号 uid。",
    "detail.batch.vet.bots[].name": "搬运号昵称。",
    "detail.batch.vet.bots[].fans": "真实粉丝数（**不是** posts.followers —— 那列经常缺失/为 0）。",
    "detail.batch.vet.bots[].posts": "微博总数。",
    "detail.batch.vet.bots[].gap_s": "主页最近 10 帖的相邻间隔中位数（秒）。实测搬运号 11~123 秒，真人 1400~74000 秒。",
    "detail.batch.vet.kinds.media_bot": "自动化搬运/聚合号个数。",
    "detail.batch.vet.kinds.media": "官方媒体/机构号个数。",
    "detail.batch.vet.kinds.suspect": "疑似人工养号个数。",
    "detail.batch.vet.kinds.normal": "真人个数。",
    "detail.batch.vet.kinds.unknown": "核验失败的个数（主页为空/受限）。",
    "detail.batch.near_cases[].dup_groups[].uids": "该同稿团的账号 uid。",
    "detail.batch.near_cases[].dup_groups[].text": "该同稿团的共同正文（前 50 字）。",
    "detail.batch.near_cases[].dup_groups[].low_n": "该同稿团里低粉/粉丝未知的号数。",
    "detail.batch.near_cases[].dup_groups[].n_posts": "该同稿团的帖数。",
    "detail.batch.near_cases[].dup_groups[].n_uids": "该同稿团的账号数。",
    "detail.batch.near_cases[].dup_groups[].names": "该同稿团的昵称（前 5 个）。",
    # ---- 水军：命中与报警分开
    "detail.alarm": "要不要推给人看（决策），与 `hit`（有证据，事实）分开。"
                    "规则：≥2 条独立信号，或单信号属硬证据（阵型 ≥0.55 / 跨帖号占比 ≥0.15 / 连号段 / 搬运号核验）。",
    "detail.signals": "命中的独立信号名数组：formation / repeater / cluster / odd / cross / batch。",
    "detail.batch.vet.n_bots": "搬运号个数。",
    "detail.batch.vet.n_media": "官方媒体号个数（德州新闻网 91664 帖、11 秒一帖，形态同搬运号但要单列）。",
    "detail.batch.vet.normal": "核验为真人的账号 uid。",
    "detail.batch.vet.hit": "有没有搬运号（= n_bots > 0）。",
    "detail.notes": "判据自己的备注（模块不可用、抽取出错等）。",
    "detail.evidence": "证据：`target`/`presup` 两类，每条带 mid + 抽到的实体 + 正文，能点回原文。",
    "detail.evidence.target": "靶子证据数组：[{mid, ents, text}]。",
    "detail.evidence.target[]": "靶子证据：[{mid, ents, text}]。",
    "detail.evidence.target[].mid": "证据帖 mid。",
    "detail.evidence.target[].ents": "这条帖里抽到的靶子。",
    "detail.evidence.target[].text": "证据帖正文（前若干字）。",
    "detail.evidence.presup": "预设证据数组：[{mid, ents, text}]。",
    "detail.evidence.presup[]": "预设证据：[{mid, ents, text}]。",
    "detail.evidence.presup[].mid": "证据帖 mid。",
    "detail.evidence.presup[].ents": "这条帖里抽到的预设。",
    "detail.evidence.presup[].text": "证据帖正文。",
    "detail.post_mids": "**这次判断实际用到的帖**（mid 数组，按传入顺序）。"
                        "复核一条结论时靠它把原帖逐条捞出来 —— 没有它，"
                        "「判过但没命中」的帖在库里查不到痕迹。",
    "detail.hit_mids": "命中的帖 mid，按判据分开：`target`/`presup`。**完整列表**，不受证据条数上限影响。",
    "detail.hit_mids.target": "抽到靶子的帖 mid。",
    "detail.hit_mids.presup": "判为有预设的帖 mid。",
    "detail.evidence_n": "证据条数：`target`/`presup` 各多少（含没存下正文的那部分）。",
    "detail.evidence_n.target": "靶子证据条数。",
    "detail.evidence_n.presup": "预设证据条数。",
    "detail.thr": "逐帖判据的阈值（presup/irony/attitude 用）。",
    "detail.kinds": "逐帖判据的细分类，如 `['贬']`。",
    "detail.items": "逐帖判据的实体级明细（attitude）：[{e=实体, p=褒贬, s=分数, o=对象}]。",
    "detail.items[].e": "实体。",
    "detail.items[].p": "褒贬极性（pos/neg）。",
    "detail.items[].s": "该实体的判定分数。",
    "detail.items[].o": "指向的对象（有的判据没有）。",
    "detail.chars": "正文长度（early/谣言判据用它挡太短的帖）。",
    "detail.skip": "为什么没测（`不是断言`/`太短`/`低风险`）—— 逐帖流水里最常见的字段。",
    "detail.why": "同上，另一批记录用的键名。",
    "detail.likes_floor": "历史字段：检测端做点赞门槛时记的门槛值（已废弃，门槛移到采集端）。",
    "detail.n_below_floor": "历史字段：被门槛挡掉的条数。",
    "detail.n_posts_checked": "历史字段：过门槛后进检测的条数。",
    # ---- 谣言
    "detail.score": "该判据的分数。",
    "detail.verdict": "结论文字。",
    "detail.n_posts": "窗口内帖数。",
    "detail.n_claims": "抽出的断言数。",
    "detail.n_uids": "窗口内账号数。",
    "detail.gate": "句级断言分类器的过闸统计（rumor 线）：{n_considered, n_kept, n_dropped, n_refill, floor}；",
    "detail.gate.n_considered": "切出多少句候选（关闸时等于 n_kept）；",
    "detail.gate.n_kept": "实际进聚类的句数；",
    "detail.gate.n_dropped": "被分类器挡掉的句数；",
    "detail.gate.n_refill": "过闸后不足下限、按下限补回的句数（>0 说明结论权重应打折）；",
    "detail.gate.floor": "每议题过闸下限（env RUMOR_CLAIM_FLOOR，默认 8）；",
    "detail.clusters": "断言簇数组（每个簇一个对象）。",
    "detail.clusters[]": "断言簇：{claim, posts, spread, hedge, material, cohesion, score}。",
    "detail.clusters[].claim": "断言原文。",
    "detail.clusters[].posts": "同一断言出现在多少条帖上。",
    "detail.clusters[].spread": "跨多少账号。",
    "detail.clusters[].hedge": "模糊限定词数（「据说」「听说」）。",
    "detail.clusters[].material": "是否带材料（图/视频/链接）。",
    "detail.clusters[].cohesion": "簇内文本相似度。",
    "detail.clusters[].score": "该簇的谣言分。",
    "detail.facts": "事实库命中情况（factbase 未接，基本为空）。",
    "detail.referents": "指代消解结果（基本为空）。",
    "detail.stance": "立场判定（基本为空）。",
    "detail.todo": "待人工核验的项。",
    # ---- 水军
    "detail.formations": "识别出的阵型数组（空 = 没凑出阵型）。",
    "detail.formations[]": "识别出的阵型（同一批号在多个议题里同步出现）。",
    "detail.repeaters": "重复账号数组（同一个人在多个议题里反复出现）。",
    "detail.repeaters[]": "重复账号：{uid, name, posts, overlap, score, sample}。",
    "detail.repeaters[].uid": "账号 uid。",
    "detail.repeaters[].name": "昵称。",
    "detail.repeaters[].posts": "这个号在本议题里的帖数。",
    "detail.repeaters[].overlap": "与其他议题/账号的重合度。",
    "detail.repeaters[].score": "可疑分。",
    "detail.repeaters[].sample": "样例正文。",
    # ---- 抽象度
    "detail.abstract": "命中「抽象」的帖数（不去重）。",
    "detail.weird": "命中「奇葩」的帖数（短 + 无数字 + 分够）。",
    "detail.mean_score": "窗口内模型概率的均分（连续分数，比比率稳定）。",
    "detail.abstract_ratio": "抽象率，**去重口径**：同一条说法被多个号复制只算一次。",
    "detail.weird_ratio": "奇葩率，去重口径。",
    "detail.abstract_ratio_raw": "抽象率，不去重口径（按帖算）。两个口径差越大，复读越多。",
    "detail.weird_ratio_raw": "奇葩率，不去重口径。",
    "detail.n_uniq": "去重后剩几种说法。",
    "detail.n_model_only": "只有模型判抽象、词表没命中的条数（词表漏掉的那部分）。",
    "detail.abstract_hit": "抽象率是否过「升级线」0.45（只在 2/3 且过线时把结论升级为狗哨）。",
    "detail.abstract_upgrade": "这次是否靠抽象率从 2/3 升到 3/3。",
    "detail.model_thr": "模型判定阈值（训练时在留出议题上扫出来的，默认 0.30）。",
    "detail.model_used": "这一轮模型是否可用。false 时只剩词表口径。",
    "detail.kinds": "标记类型分布：乐子人/抽象/反讽句式/情绪爆点/纯梗短帖/纯情绪。",
    "detail.kinds.乐子人": "「看乐子/图一乐/笑死」这类。",
    "detail.kinds.抽象": "「抽象/整活/魔幻/离谱/典」这类。",
    "detail.kinds.反讽句式": "命中 RE_IRONY（你们可真行/好一个/不愧是）。",
    "detail.kinds.情绪爆点": "连续感叹号/问号堆叠/4 个以上「哈」/emoji 连发。",
    "detail.kinds.纯梗短帖": "长度 <15 且带梗。",
    "detail.kinds.纯情绪": "整条几乎只有「哈/！/？/emoji」，没有实际内容。",
    "detail.kinds.模型": "只有模型判抽象、词表没命中的那部分（词表漏检）。",
    "detail.kinds.梗图": "配图被 CLIP 判成梗图，且文本本身已有信号。",
    "detail.kinds.截图": "配图是截图（别的平台的文字）。",
    "detail.kinds.截图文字": "OCR 出的截图文字本身命中了整活特征。",
    "detail.samples": "抽象分最高的帖（≤10 条），带 mid 可点回原文。",
    "detail.samples[].mid": "样例帖 mid。",
    "detail.samples[].score": "该帖抽象分（模型分与词表分取大）。",
    "detail.samples[].model_score": "该帖的模型概率。",
    "detail.samples[].lex_score": "该帖的词表分。",
    "detail.samples[].kinds": "该帖命中的标记类型。",
    "detail.samples[].text": "前 80 字。",
}

# ---------------------------------------------------------------- 读取

def _walk(doc, prefix=""):
    """展开文档的字段路径，数组里的对象用 `[]` 标。"""
    for k, v in (doc or {}).items():
        if k == "_id":
            continue
        path = f"{prefix}{k}"
        if isinstance(v, dict):
            yield path, "object"
            yield from _walk(v, path + ".")
        elif isinstance(v, list):
            yield path, "array"
            if v and isinstance(v[0], dict):
                yield from _walk(v[0], path + "[].")
            elif v and isinstance(v[0], list) and v[0] and isinstance(v[0][0], dict):
                yield from _walk(v[0][0], path + "[][].")
        else:
            yield path, type(v).__name__


def _docs_for(db: str, coll: str) -> dict[str, str]:
    out = dict(FIELD_DOC.get(("*", "*"), {}))
    if (db in ("whistle", "rumor", "spam")
            or (db, coll) in (("monitor", "rounds"), ("monitor", "verdicts"))):
        out.update(DETAIL_DOC)
    out.update(FIELD_DOC.get((db, "*"), {}))
    out.update(FIELD_DOC.get((db, coll), {}))
    return out


def _lookup(doc: dict, path: str) -> str | None:
    """按路径找说明，支持 `a.*` 通配。

    有些字段天生是「map 里再放对象」——例如 `evidence_cards.base.<mid>.reposts`
    （基线快照按 mid 存）。给每个 mid 单独登记说明没有意义，所以允许登记一层
    `base.*` 通配（2026-11-26：78 个动态键把 --check 顶成失败）。
    """
    if path in doc:
        return doc[path]
    parts = path.split(".")
    for i in range(len(parts) - 1, 0, -1):
        k = ".".join(parts[:i]) + ".*"
        if k in doc:
            return doc[k]
    return None


def _coll_doc(db: str, coll: str) -> str:
    return (COLL_DOC.get((db, coll)) or COLL_DOC.get((db, "*"))
            or "（未登记）")


def _sample(value, limit: int = 34) -> str:
    if value is None:
        return ""
    s = value if isinstance(value, str) else repr(value)
    s = s.replace("\n", " ").replace("|", "\\|")
    return s[:limit] + ("…" if len(s) > limit else "")


def survey(db, sample: int = SAMPLE) -> list[dict]:
    rows = []
    for dbn in DBS:
        if dbn not in db.client.list_database_names():
            continue
        d = db.client[dbn]
        ts_names = {c["name"] for c in d.list_collections() if c.get("type") == "timeseries"}
        for cn in sorted(d.list_collection_names()):
            if any(cn.startswith(p) for p in SKIP_COLL):
                continue
            coll = d[cn]
            total = coll.estimated_document_count()
            docs = list(coll.find({}).limit(sample))
            types: dict[str, Counter] = defaultdict(Counter)
            example: dict[str, object] = {}
            for doc in docs:
                for path, t in _walk(doc):
                    types[path][t] += 1
                    if path not in example:
                        example[path] = _dig(doc, path)
            rows.append({
                "db": dbn, "coll": cn, "total": total,
                "sampled": len(docs),
                "timeseries": cn in ts_names,
                "fields": types, "example": example,
            })
    return rows


def _dig(doc, path: str):
    cur = doc
    for part in path.replace("[][]", "").replace("[]", "").split("."):
        if isinstance(cur, list):
            cur = cur[0] if cur else None
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    if isinstance(cur, list):
        cur = cur[0] if cur else None
    return cur


# ---------------------------------------------------------------- 输出

def render(rows: list[dict]) -> tuple[str, list[str]]:
    out: list[str] = []
    missing: list[str] = []
    out.append("# MongoDB 字段说明（自动生成）")
    out.append("")
    out.append("由 `python -m scripts.mongo_schema` 从**库里实时读取**结构生成，"
               "含义来自脚本里的 `FIELD_DOC`。")
    out.append("")
    out.append("`⚠` = 库里有这个字段、`FIELD_DOC` 里没登记 —— 说明加字段时忘了写含义。"
               "`--check` 模式下出现 ⚠ 会返回非零。")
    out.append("")

    # 总览
    out.append("## 总览")
    out.append("")
    out.append("| 库 | 集合 | 条数 | 类型 | 说明 |")
    out.append("|---|---|---:|---|---|")
    for r in rows:
        doc = _coll_doc(r["db"], r["coll"]).replace("\n", " ")
        out.append("| %s | %s | %d | %s | %s |" % (
            r["db"], r["coll"], r["total"],
            "时序" if r["timeseries"] else "普通", doc))
    out.append("")
    out.append("> `system.buckets.*` / `system.views` 是 MongoDB 给时序集合自动建的内部集合，"
               "不要直接读写。")
    out.append("")
    out.append("## 怎么读这份数据（九个坑）")
    out.append("")
    out.append("| # | 坑 | 正确读法 |")
    out.append("|---|---|---|")
    out.append("| 1 | **时区** | `obs` / `post_stats` 是时序集合，`at` 按 UTC 存 —— 显示要 +8 小时。"
               "其余集合的 `at` 是 unix 时间戳（float），配套的 `at_iso` 才是可读本地时间。 |")
    out.append("| 2 | **缺失 ≠ 0** | `verified_type` / `followers` / `n_reposters` 采不到时**字段不存在**，"
               "不是 0；`followers=0` 是「0 粉」，缺失是「没采到」。`target_share = -1` 是「测不了」，"
               "不是「很分散」。 |")
    out.append("| 3 | **两种 mid** | `mid` 为 `__topic__女司机` 的行是**议题级结论**，不是真帖 —— "
               "按 mid 回查 posts 会查不到。 |")
    out.append("| 4 | **detail 两种类型** | 新记录是 dict，迁移进来的旧记录是 **JSON 字符串**。"
               "读之前先 `isinstance(detail, dict)`，否则静默取到空。 |")
    out.append("| 5 | **谁去重** | `verdicts` 按指纹**覆盖**（同一帖同一判据只留最新）；"
               "`{线}.{日}` 也按指纹覆盖（不命中的也存）；`obs` / `post_stats` **不去重** —— "
               "时间线就是靠多点连出来的。 |")
    out.append("| 6 | **抽样深度** | `post_stats.n_reposters` 来自转发链前 N 页。"
               "**只在 `repost_pages` 相同的两个点之间可比**，1 页→2 页会让数字凭空翻倍。 |")
    out.append("| 7 | **采集门槛** | `SEARCH_MIN_LIKES` 会挡掉低赞帖：`posts` 里没有它们，"
               "`obs.n_posts` 也不含。门槛改过之后曲线会台阶式跳变 —— 对照 `obs.search_likes_min`。 |")
    out.append("| 8 | **正文是截断的** | `posts.text` 截到 300 字且**保留 HTML 标签**，"
               "`&quot;` 这类实体也没解。当证据引用前先剥标签。 |")
    out.append("| 9 | **when_ts = 0** | 表示时间解析失败，不是 1970 年。这类帖的 `when_iso` 是空串。 |")
    out.append("")
    out.append("### 自查")
    out.append("")
    out.append("```bash")
    out.append("bash mongo.sh dbs                          # 库/集合/条数/时间跨度")
    out.append("bash mongo.sh hits                         # 各线每天：条数 / 命中几条")
    out.append("bash mongo.sh series 女司机                 # 议题级时间线（obs）")
    out.append("bash mongo.sh post 5311164159625869        # 单帖热度时间线（post_stats）")
    out.append("bash mongo.sh evidence whistle 女司机        # 结论能点回原文吗")
    out.append("bash mongo.sh watch                        # 回访队列")
    out.append("python -m scripts.mongo_schema --check     # 只检查、不写文件；有字段没登记就报错")
    out.append("```")
    out.append("")

    # 逐集合
    for r in rows:
        doc = _docs_for(r["db"], r["coll"])
        out.append("## %s.%s" % (r["db"], r["coll"]))
        out.append("")
        out.append(_coll_doc(r["db"], r["coll"]))
        out.append("")
        out.append("共 %d 条，抽样 %d 条统计字段。" % (r["total"], r["sampled"]))
        out.append("")
        out.append("| 字段 | 类型 | 覆盖率 | 含义 | 示例 |")
        out.append("|---|---|---|---|---|")
        for path in sorted(r["fields"], key=lambda p: (p.count("."), p)):
            cnt = r["fields"][path]
            t = "\\|".join(k for k, _ in cnt.most_common())
            n = cnt.most_common(1)[0][1]
            text = _lookup(doc, path)
            if text is None:
                text = "⚠ 未登记"
                missing.append("%s.%s → %s" % (r["db"], r["coll"], path))
            out.append("| `%s` | %s | %d/%d | %s | %s |" % (
                path, t, n, r["sampled"], text.replace("|", "\\|"),
                _sample(r["example"].get(path))))
        out.append("")
    return "\n".join(out) + "\n", missing


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stdout", action="store_true", help="打到屏幕，不写文件")
    ap.add_argument("--check", action="store_true", help="只检查、不写文件；有未登记字段就返回 1")
    ap.add_argument("--out", default=str(ROOT / "docs" / "mongo_schema.md"))
    a = ap.parse_args(argv)

    try:
        db = MongoStore(default_uri(), "monitor")
    except RuntimeError as e:
        print(e)
        return 2
    rows = survey(db)
    text, missing = render(rows)

    if a.stdout:
        print(text)
    elif a.check:
        print("检查模式：不写 %s" % a.out)
    else:
        p = Path(a.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print("已写入 %s（%d 个集合，%d 行说明）" % (
            p, len(rows), text.count("\n")))
    if missing:
        print("\n未登记的字段 %d 个：" % len(missing))
        for m in missing[:40]:
            print("  ⚠ " + m)
        if len(missing) > 40:
            print("  … 还有 %d 个" % (len(missing) - 40))
        if a.check:
            return 1
    else:
        print("\n所有字段都有说明 ✓")
    return 0


# 所有检测线的检测行都有 code（`detectors.Detection.code`，2026-12-06）。
for _line in ("whistle", "rumor", "presup", "irony", "attitude", "early", "abstract"):
    FIELD_DOC.setdefault((_line, "*"), {})["code"] = (
        "结构化判词（与 spam 同一机制）；`verdict` 是文案，会被改写，`code` 不变")
FIELD_DOC.setdefault(("spam", "*"), {})["detail.n_raw"] = "剔商业服务广告前的原始样本帖数（noise 段用）"
FIELD_DOC.setdefault(("spam", "*"), {})["detail.thin"] = "样本太薄标记（True = 可判性不足，结论不应被当判定）"

FIELD_DOC.setdefault(("spam", "*"), {})["code"] = (
    "结构化判词（`sync.formation`/`sync.batch`/`sync.move`/`sync.repeater`/`no.stale`/"
    "`no.thin`/`no.comparable`/`no.noise`/`no.offtopic`/`no.signal`）。`verdict` 是给人看的文案，"
    "会改措辞；`code` 给程序用，不改（2026-12-06）")
FIELD_DOC.setdefault(("spam", "*"), {})["detail.stale_dropped"] = "因发布时间超过窗口被排除的帖数（判定只用近窗内，不是看不到）"
FIELD_DOC.setdefault(("spam", "*"), {})["detail.windows_posts"] = "判定实际使用的近窗帖数"
FIELD_DOC.setdefault(("spam", "*"), {})["detail.n_promo"] = "推广形态帖数（单帖 ≥3 分算，见 src/promo.py::per_post）"
FIELD_DOC.setdefault(("spam", "*"), {})["detail.thr"] = "推广占比阈值（≥ 判『有推广痕迹』）"
FIELD_DOC.setdefault(("spam", "*"), {})["detail.dense_thr"] = "高度商业化阈值（≥ 判『推广话术密集』）"
FIELD_DOC.setdefault(("spam", "*"), {})["detail.min_posts"] = "最少帖数（不足只写『样本不足』）"
FIELD_DOC.setdefault(("spam", "*"), {})["detail.note"] = "口径提醒（软广判不出，需账号侧齐发证据）"

for _coll in (("spam", "*"), ("monitor", "verdicts")):
    FIELD_DOC.setdefault(_coll, {}).update({
        "detail.max_age_h": "判定窗口上限（小时）",
        "detail.newest_age_h": "近窗内最新一条的发布龄（小时）",
        "detail.stale_dropped": "因发布时间超窗被排除的帖数",
        "detail.windows_posts": "判定实际用到的近窗帖数",
    })

FIELD_DOC[("monitor", "debunk_items")] = {
    "_id": "条目主键（汇总帖文案哈希:序号）",
    "text": "辟谣条目正文（从官方日汇总里拆出的一句话）",
    "mid": "来源汇总帖 mid",
    "name": "来源账号名（天津辟谣/全国网络辟谣…）",
    "when_ts": "来源帖发布时间（epoch 秒）",
    "day": "解析当时的话题日（YYYYMMDD）",
    "at": "写入时间（ISO，东八区）",
}
COLL_DOC[("monitor", "debunk_items")] = "官方辟谣条目：由 scripts.debunk_scan 从 #联合辟谣# 日汇总拆出，用于和热搜说法配对"

# ── monitor.events（事件族台账，2026-12-05 建）────────────────────────────
FIELD_DOC.setdefault(("monitor", "events"), {}).update({
    "key": "事件键（实体词或骨架指纹）",
    "first_seen": "该事件第一次出现在库里（UTC datetime）",
    "last_seen": "最近一次出现（UTC datetime）",
    "updated_at": "这条记录被刷新时刻（UTC datetime）",
    "n_posts": "累计帖数",
    "n_uids": "累计不同账号数",
    "n_words": "关联词条数（同一事件被切成几个热搜词）",
    "words": "关联词条列表（按帖数降序）",
    "per_day.*": "按天帖数（键是 MM-DD）",
    "low_share": "低粉号（<500 或未知）占比",
    "batch_share": "批次信号命中帖占比",
    "formation_share": "阵型信号命中帖占比",
    "repeater_share": "同号复读命中帖占比",
    "sig": "六信号原始读数（嵌套，见 src/signals.py）",
    "sig.n_posts": "样本帖数",
    "sig.n_uids": "样本账号数",
    "sig.repeater": "同号复读信号（True/False/None）",
    "sig.repeater_n": "同号复读：同号发帖数",
    "sig.repeater_uids": "同号复读：账号数",
    "sig.formation": "阵型信号值",
    "sig.formation_n": "阵型信号涉及的账号数",
    "sig.coord": "共转簇信号",
    "sig.coord_seeds": "共转簇涉及的原帖数",
    "sig.cross": "跨帖号信号",
    "sig.cross_share": "跨帖号占低粉号比例",
    "sig.batch": "批次信号（True/False/None）",
    "sig.batch_by": "批次判据来源（uid_segment / dup_text 等）",
    "sig.batch_groups": "批次分组数",
    "sig.batch_seed": "批次命中的锚点 mid",
    "sig.batch_seed_n": "锚点下命中的帖数",
    "sig.bots": "已核验自动化号信号",
    "sig.bots_n": "名单内命中帖数",
    "sig.bots_uids": "名单内命中账号数",
    "sig.low_share": "低粉号占比（分母只算已知粉丝的号）",
    "sig.low_n": "低粉号个数",
    "sig.low_known": "粉丝已知的号个数",
    "sig.low_share_src": "低粉占比的来源（cohort / fans_master / unknown）",
    "sig.suppressed": "被抑制的信号及理由（如 dup_text 低粉不足）",
})

COLL_DOC[("monitor", "policy")] = (
    "政策原文语料：国务院政策文件库（sousuo.www.gov.cn/zhengcelibrary_gw）按标题/正文"
    "检索到的文件条目。用途是给「官方到底说没说、怎么说的」提供可直接引用的一手文本，"
    "替代过去从微博政务号转述里读口径的做法（2026-12-07 建）。")
FIELD_DOC.setdefault(("monitor", "policy"), {}).update({
    "_key": "主键：**文号优先**（`doc:国办发〔2026〕28号`），没文号退回 `gw:<文件 id>`（2026-12-07 改，抄 CELEX/DOI：同一文件被多源转发时不会重复入库）",
    "sources": "见过这条的源标识列表（`源:id`），跨源合并时累加——只合并标识相同的条目，标题不同不合并",
    "status": "pub=发布 / revise=修订或修改 / repeal=废止（只按标题判；判不出就是 pub）",
    "series": "粗比较键：去掉机关名、标点、年份后的标题核心，用来把同一条规范的多个版本串成时间轴（scripts.policy_fetch --timeline）",
    "id": "政策库内部文件 id",
    "title": "文件标题（已剥 <em> 高亮标签）",
    "doc_no": "发文字号（国发〔2026〕23号 这类），没给就空串",
    "pubtime": "发布日期 YYYY-MM-DD（源站字段 pubtimeStr）",
    "dept": "发文/转发单位（源站 fwdw，缺则 source）",
    "summary": "摘要（源站截断文本，不是全文）",
    "url": "原文地址（gov.cn /zhengce/content/…）",
    "q": "哪次检索词命中的（同一文件可被多个词命中，后写覆盖）",
    "src": "来源标识，当前固定 gov.cn/zhengcelibrary",
    "fetched_at": "我们抓取的时刻（UTC）——与 pubtime 不是一回事",
    "body": "正文纯文本（`fetch_body` 抓 UCAP-CONTENT 剥标签；上限 20000 字）",
    "body_truncated": "正文是否被上限截断（True 时「动了 0 部规范」可能是没读到附件，不代表没有）",
    "affects": "这条决定动了哪些规范：[{title, action}]，action=repeal|revise；来源是 parse_affects 的解析结果，未经人工核验前不进结论",
    "affects[].title": "被改/被废止的规范名（书名号里的原文）",
    "affects[].action": "repeal=废止/失效 / revise=修改/删去条款（「删去下列…中的部分条款」算 revise 不算 repeal）",
    "affects[].from": "来源：title=标题点名（只认这个才上卡）/ body=正文解析（批量决定的清单，不可靠）",
    "affects_verified": "人工抽样核验通过（L2 上卡的硬闸门，默认缺省=未核验）",
    "affects_verified_at": "核验时间（ISO8601）",
    "repealed_by": "这条规范是被哪份决定废止/修改的（`_key`）；只在骨架行与连回的行上写",
})

COLL_DOC[("monitor", "policy_runs")] = (
    "政策增量常驻的**运行记录**（2026-12-12 建）：每天一行，`_id` 是东八区日期。"
    "存在的理由是「空与失败必须可区分」——政策库只覆盖国务院层面，"
    "`--hot` 命中 0 个词是常态，这时 `policy.fetched_at` 不会变，"
    "拿它当探针会把「跑了但今天没有新政」误报成停摆。所以另记这份运行记录，"
    "`sched` 的 policy 探针查它的 `at`（36 小时没有 = 真的没跑）。")
FIELD_DOC.setdefault(("monitor", "policy_runs"), {}).update({
    "_id": "东八区日期 YYYY-MM-DD（一天一行，同日重跑覆盖）",
    "at": "这一轮跑完的时刻（UTC naive）",
    "hits": "`--hot` 命中的词数（0 是正常：只到国务院层面）",
    "n_words": "这一轮实际检索的词数",
    "ins": "入库/更新条数（走 upsert，重复命中也会计数）",
    "bodies": "成功抓到正文的条数",
    "n_bodies": "这一轮计划抓正文的条数（`--bodies N`）",
    "repeals": "连回废止/修改决定的条数（`--link-repeals`）",
})

COLL_DOC[("monitor", "events")] = "事件档：一条事件 = 一批词条的集合（2026-12-05 建）"
FIELD_DOC.setdefault(("monitor", "events"), {}).update({
    "_id": "事件键（实体名，如 厉娜 / 黄仁勋）",
    "key": "同上，便于按字段查",
    "words": "这个事件下面的词条列表（词条是切片）",
    "n_words": "词条数",
    "n_posts": "合并去重后的帖数",
    "n_uids": "去重后的账号数",
    "first_seen": "事件最早一条帖的发布时间（epoch 秒）",
    "last_seen": "事件最新一条帖的发布时间（epoch 秒）",
    "per_day": "按日帖数 {mm-dd: n}",
    "repeater_share": "复读账号数 / 总账号数（与规模无关，事件级只用比值）",
    "batch_share": "连号段组数 / 总账号数",
    "low_share": "低粉号（<500）占已知粉丝号的比例；未知不当 0",
    "formation_share": "阵型账号数 / 总账号数",
    "sig": "六信号的原始读数快照（与 signals() 同源）",
    "updated_at": "本行重算时间（UTC）",
})

# `sig` 是六信号快照（嵌套 dict），字段名与 src/signals.py 一一对应。
# 2026-12-05：不逐条手写，按同一份清单一起登记，避免以后加信号又漏。
_SIG_KEYS = ("n_posts", "n_uids", "repeater", "repeater_n", "repeater_uids",
             "formation", "formation_n", "coord", "coord_seeds", "cross",
             "cross_share", "low_n", "low_known", "low_share", "low_share_src",
             "batch", "batch_by", "batch_seed", "batch_seed_n", "batch_groups",
             "bots", "bots_n", "bots_uids")
for _k in _SIG_KEYS:
    FIELD_DOC.setdefault(("monitor", "events"), {})["sig." + _k] = (
        "六信号快照：%s（含义见 src/signals.py 同名键）" % _k)

# `sig` 是六信号快照（嵌套 dict），字段名与 src/signals.py 一一对应。
# 2026-12-05：按同一份清单一起登记，避免以后加信号又漏（此前手工登记 15 个顶层键，
# 嵌套的 sig.* 全漏，preflight 因此红了两次）。
_SIG_KEYS = ("n_posts", "n_uids", "repeater", "repeater_n", "repeater_uids",
             "formation", "formation_n", "coord", "coord_seeds", "cross",
             "cross_share", "low_n", "low_known", "low_share", "low_share_src",
             "batch", "batch_by", "batch_seed", "batch_seed_n", "batch_groups",
             "bots", "bots_n", "bots_uids")
for _k in _SIG_KEYS:
    FIELD_DOC.setdefault(("monitor", "events"), {})["sig." + _k] = (
        "六信号快照：%s（含义见 src/signals.py 同名键）" % _k)


FIELD_DOC.setdefault(("monitor", "family_pool"), {}).update({
    "family": "族键（如 厉娜）", "mid": "微博 mid", "text": "正文（截 600 字）",
    "when_ts": "发布时间（epoch 秒）", "name": "发帖人昵称",
    "shared": "与同族正文的最高 4-gram 相似度", "beacons": "命中的同族实体词",
    "added": "入池时刻", "consumed": "是否已并入子事件词条", "word": "子事件词条名",
})

FIELD_DOC.setdefault(("spam", "*"), {}).update({
    "detail.anchor.names": "锚点那批号的昵称（与 detail.anchor.uids 对应）",
    "detail.batch.dispatch_groups": "被判为通稿分发的同稿组（机构号占比 ≥50%，不计入批次判据）",
    "detail.batch.dispatch_groups[].text": "这一组共用的话术片段",
    "detail.batch.dispatch_groups[].uids": "组内账号 uid",
    "detail.batch.dispatch_groups[].names": "组内账号昵称",
    "detail.batch.dispatch_groups[].n_uids": "组内账号数",
    "detail.batch.dispatch_groups[].n_posts": "组内帖数",
    "detail.batch.dispatch_groups[].low_n": "组内低粉号数（粉丝 <100）",
    "detail.batch.dispatch_groups[].org_n": "组内机构/政务/媒体号数",
    "detail.batch.dispatch_groups[].org_share": "组内机构号占比（≥0.5 判分发）",
    "detail.batch.dup_groups[].org_n": "同稿组内机构号数",
    "detail.batch.dup_groups[].org_share": "同稿组内机构号占比",
    "detail.batch.near_cases[].dup_groups[].org_n": "近邻案件同稿组的机构号数",
    "detail.batch.near_cases[].dup_groups[].org_share": "近邻案件同稿组的机构号占比",
})

FIELD_DOC.setdefault(("spam", "*"), {}).update({
    "detail.batch.dispatch_groups": "被判通稿分发（机构占比 ≥50%）的同稿组，不计入批次判据",
    "detail.batch.near_cases[].dup_groups[].org_n": "近邻案件同稿组里的机构号数",
    "detail.batch.near_cases[].dup_groups[].org_share": "近邻案件同稿组机构号占比",
    "detail.clusters[].center": "簇代表句（簇内最常见的那句话）",
    "detail.clusters[].mids": "簇内帖 mid 列表",
})

FIELD_DOC.setdefault(("rumor", "*"), {}).update({
    "detail.clusters[].center": "簇代表句（谣言线：簇内最常见的说法）",
    "detail.clusters[].mids": "簇内帖 mid 列表",
    "detail.clusters[].n_anchor": "簇内带锚点（数字/机构/引语）的断言句数",
})

FIELD_DOC.setdefault(("monitor", "verdicts"), {}).update({
    "detail.batch.dispatch_groups": "被判通稿分发（机构占比 ≥50%）的同稿组，不计入批次判据",
    "detail.batch.near_cases[].dup_groups[].org_n": "近邻案件同稿组里的机构号数",
    "detail.batch.near_cases[].dup_groups[].org_share": "近邻案件同稿组机构号占比",
})

# 共用 detail 键：多条线都会写这些嵌套字段（cluster / batch / anchor），
# 一次登记所有出现的 (db, coll) 组合，避免「补一处又漏一处」(2026-12-06)。
_COMMON_DETAIL = {
    "detail.clusters[].center": "簇代表句",
    "detail.clusters[].mids": "簇内帖 mid 列表",
    "detail.clusters[].n_anchor": "簇内带锚点的断言句数",
    "detail.batch.dispatch_groups": "被判通稿分发的同稿组（不计入批次判据）",
    "detail.batch.near_cases[].dup_groups[].org_n": "近邻同稿组的机构号数",
    "detail.batch.near_cases[].dup_groups[].org_share": "近邻同稿组机构号占比",
    "noise": "剔除计数：判定前剔掉的商业服务广告/平台活动分享（split_noise 的结果）；"
             "用来解释「规模为什么比原始帖数小」",
    "noise.service_ads": "被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数",
    "noise.platform_share": "被判定为平台活动一键分享文案而剔除的帖数（系统生成，逐字相同不代表人工复制）",
    "noise.n_raw": "剔除前参与判定的帖数",
    "noise.share": "剔除后保留比例（keep/n_raw），越小说明广告/分享污染越重",
}
for _k in (("spam", "*"), ("rumor", "*"), ("whistle", "*"),
           ("monitor", "verdicts")):
    FIELD_DOC.setdefault(_k, {}).update(_COMMON_DETAIL)


# 2026-12-06 补登：split_noise 的三个明细键（显式写，不依赖 _COMMON_DETAIL 展开）
for _c in ("spam", "rumor", "whistle", "monitor"):
    FIELD_DOC.setdefault((_c, "*"), {}).update({
        "detail.noise": "剔除计数对象：{\"service_ads\": n, \"platform_share\": n, \"n_raw\": n, \"share\": x}",
        "detail.noise.n_raw": "剔除前参与判定的帖数",
        "detail.noise.service_ads": "被判定为代肝/代练/陪玩/卖号等商业服务广告而剔除的帖数",
        "detail.noise.platform_share": "被判定为平台活动一键分享文案而剔除的帖数",
        "detail.noise.share": "剔除后保留比例（keep/n_raw）",
    })

if __name__ == "__main__":
    raise SystemExit(main())


# 2026-12-06：补登 家族回采池（family_pool）与新加的 dispatch/anchor 字段

FIELD_DOC.setdefault(("spam", "*"), {}).update({
    "detail.anchor.names": "锚点那批号的昵称",
    "detail.batch.dispatch_groups": "被判为通稿分发的同稿组（不计入批次判据）",
    "detail.batch.dispatch_groups[].low_n": "组内低粉号数",
    "detail.batch.dispatch_groups[].n_posts": "组内帖数",
    "detail.batch.dispatch_groups[].n_uids": "组内账号数",
    "detail.batch.dispatch_groups[].names": "组内账号昵称",
    "detail.batch.dispatch_groups[].org_n": "组内机构号数",
    "detail.batch.dispatch_groups[].org_share": "组内机构号占比",
})
