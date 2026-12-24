# 概念登记表（R47）

每个「概念」在这里登记**唯一实现**。新增函数前先查；查到就复用，查不到就加一行。
出现第二份实现时，唯一的合法理由是「不能 import」（循环依赖 / 无第三方依赖的独立脚本），
否则必须先合并。

| 概念 | 唯一实现 | 说明 / 允许的调用方式 |
|---|---|---|
| 相关线索（内容相近 + 账号重合） | `src/evidence/xevent.py`（`related` / `clue`） | 一张卡两小节：**相关词条（内容相近）** = 本族帖子 vs 别的词条帖子的中文双字片段 TF-IDF 余弦（门槛 `REL_MIN_COS=0.12`，零分布 max 0.045；相关≠同一件事）；**跨事件账号重合** = 本族低粉号（<1000 粉）并集 vs 别的词条低粉号，度校正 `E=|A||B|S2/E_total²`，门槛 `shared≥3`、`|B|≥5`、`lift≥2`，与主题无关。**两者都是线索不是判定**，thresholds.md「相关线索」一节有分布；`buzz.build` 产出 `xevent`，`render` 印段，`scripts/xevent_fill.py` 回填 |
| 软水军线索（claim 卡：个人外观大号跨号同稿长文） | `src/claim_soft.py`（`soft_account` / `soft_groups`） | 长文同稿复用 `cohort._dup_text_groups(min_chars=60, full=True)`，账号外观 = `account_kind.kind_of(name)=="person"` + `verified_type∈(-1,0,220)` + `followers≥10000`（或未知）+ 组内 gov/media/org 占比 <0.50；结果是 claim 卡的「跨号同稿长文线索（非结论）」（`verdict="claim_soft"`，由 `scripts/claim_watch.py::build_soft` 出卡），**不是**收钱或受组织指挥的证据；`det_spam` / `subject` 已不再判「软水军」。阈值与零分布见 `docs/thresholds.md` |
| 跨月同文指纹 | `src/cohort.py::_dup_text_groups(full=True)` + `src/claim_soft.py` | 组内 `oldest_ts/newest_ts/span_h/n_months/cross_month`（`times.pub_ts`、CST 自然月、≥2 月即 `cross_month`）；`claim_soft.soft_groups` 对传入样本全量算（不先做 `fresh` 丢弃）；`n_cross_month>0` 时 claim 卡写「跨月」并单列跨度。非热搜入口 `scripts/story_scan.py`（status_show 全文 + search → add_posts → claim_watch.build_soft → claim 卡） |
| claim 卡三来源（软水军线索 / 说法扩散 / 早期线索核验） | `scripts/claim_watch.py`（`run` / `build_soft` / `build_rumor` / `build_early`） | claim 卡唯一常驻出口：读 `rumor.<day>` 的 `module=rumor`，读 `early_verifications.<day>`（不再读旧 `module=early`），另扫近 48h 议题的跨号同稿长文；`verdict` 分别是 `claim_soft` / `claim_rumor` / `claim_early`（已进 `src/evidence/verdicts.py` 词表）。`scripts/cards_watch.py` 默认 `CLAIM_WATCH_CARDS=1`，每轮调 `claim_watch --day <today> --write --limit 4`；旧 `event_claim_card`/`claim_card` 仍由旧 env 开关手动触发。soft/rumor 卡在 §0 后带 `## 0.5 对抗性对照：同题其他说法` 与 `## 0.6 能不能排除（还差什么）`，`build_soft`/`build_rumor` 以 `db.posts_of(..., include_offtopic=True)` 取全量上下文 |
| 事件时间 / 处理时间 | `src/times.py`（`pub_ts` / `seen_ts` / `ts_of`） | 库字段可能是 float、`"1796896541.5"`、BSON datetime、微博 `when` 串。**不要自己 `strptime`**；`cohort.ts_of`、`livetimeline.parse_time` 自 2026-12-12 起委托这里 |
| 微博时间串解析（→ datetime） | `src/mongo_store.py::parse_when` | 返回 **CST aware**（2026-12-12 修）；只给需要 datetime 对象的地方用，要 epoch 用 `times.ts_of` |
| 令牌桶 / 限速 | `src/ratelimit.py` | 车道名见 `LANES`；跨进程状态在 `data/.ratelimit.json`；交互式补料用 `burst()`（R45） |
| 库 / 集合访问 | `src/mongo_store.py::as_db`、`MongoStore` | `as_db(x)` 拿 `Database`（**只能读**）；写要用 `MongoStore` 实例的方法（`add_posts` 等）。`Database` 上没有 `add_posts`（2026-12-12 抓到的 644 次静默失败） |
| 资料卡缓存 | `src/evidence/demog_store.py` | 集合 `monitor.demog_cache`，键 `u:<uid>` 资料卡 / `d:<uid>` 明细（生日/注册日）/ `p:<uid>` 领域画像（`src/domain_profile.py` 写）。**三个前缀不许复用**（2026-12-11 撞键事故） |
| 主页画像抓取 | `src/evidence/demog.py`（`profile` / `detail`） | 只走 `load_cache()`/`save_cache()`，不许直接读文件 |
| 词条 → 事件族 | `src/eventfamily.py` | 族由「两条词条之间有可核对的边」并查集而成，判据 `_link_ok`：标题共享双字片段 + 标签共现，或共用标签里有 ≥2 个提到这对词条之一。**主实体（`entity_norm`）只是没有标签时的保底**——2026-12-13 前把主实体当族键，动宾式标题（`霍启山亲吻娜然`）切不出标记 → 每条自成一族，卡上永远「事件族：未建立」 |
| 品牌 / 场地实体识别 | `src/lexicon.py` | 后缀（汽车/大学/赛道/地铁/耐力赛…）+ 片段在当天标签里重复 ≥2 次 → 认成品牌或场地。**只用于说明「族内像两件事」，不切族**；四版纯统计判据全失败，记录在 `docs/thresholds.md` |
| 卡的名字 / 落盘日 | `src/evidence/card.py`（`slug` / `write`） | subject 卡按天一份；法卷卡按「对象+结论+正文」去重（R1） |
| 段序 / 段号 | `src/evidence/pipeline.py::render`（对 buzz 调 `sources.buzz.reorder`） | **只允许一处排**；`reorder()` 幂等，单独调用者（`card_fill.render_only`）可以调，但不要新增第二个出口 |
| 卡片里「谁被转/谁在买」 | `src/evidence/impact.py::ben_lines` + `src/evidence/sources/buzz.py` §2.7 | 一处算、两处用（`skip_ben=True` 时由 buzz 自己印） |
| 粉丝数 → 档位 | `src/evidence/reach.py::_fan_of` | 按**号**（uid）收敛后再分档，不按行 |
| 情绪 / 立场判定 | `src/evidence/reactions.py` | 三份样本（评论 / 转发自带 / 发帖正文）取最大，层次只打破平手（2026-12-11 修） |
| 解释框架份额 | `src/framework.py` + `src/evidence/frameworks.py` | 规则版 71%；`none` 召回偏高，份额抖动按卡上区间读 |
| 论点对 / 比喻 | `src/arguments.py` / `src/metaphor.py` / `src/evidence/debate.py` | 要求 62%、挡回 75% 上卡；论证链 27% 默认不印；比喻只印重复 ≥3 次 |
| 被吞异常 | `src/safe.py` | 记录 + `scripts/skip_triage.py` 读它（R46）。**格式试探的「不匹配」不是异常，不许 skip** |
| 测试是否在跑 | `src/safe.py::in_test` | 测试注入打 `s=test`，triage 默认排除 |
| 账号状态 | `src/antiban.py::AccountStore` + `src/filelock.py` | 字段所有权 + 锁内重读合并（R49） |
| 时间解析 | `src/times.py::parse_when`（另 `ts_of` 收 datetime/epoch/str） | **唯一实现**；`cohort.py` / `livetimeline.py` / `mongo_store.py` 均已委托它（R47）。新代码不许再写 `_parse_when` |
| 重复实现判定 | `scripts/dup_impl.py` | AST 同名/同形状扫描，`--check` 有未登记就红（R47 的判据） |
| 产出量级判定 | `scripts/out_volume.py` | 各守护自己的 p10 当地板，比最近 3 轮；`stall` 才判失败（R50） |
| 删行数判定 | `scripts/del_lines.py` | 一次删 >80 行要 `--allow "理由"`（R48） |
| 测试入口 | `tests/_runner.py` | 只认**无参函数**；fixture 用例会被 SKIP 并计成「通过 0」（R51） |
| 「这条帖是不是在说这件事」 | `src/evidence/about.py::own_about` | 剥掉 `#…#` 后正文还提不提。首发时序剔除借标签帖、曝光段算「帖子早于上榜」都用它（R54） |
| 接口地址 / URL 模板 | `src/endpoints.py` → `config/endpoints.yaml`（读取入口 `E`） | **唯一来源**：运行时代码里不写 `http://`/`https://`；用 `E.base.*`、`E.api.*`、`E.templates.*`、`E.paths.*` 等。审计 `scripts/url_audit.py --check`，规则见 R64 |
| 非热搜定时采集 | `scripts/nonhot_watch.py` + `src/nonhot_pool.py` + `config/nonhot.yaml` | 账号池时间线、监测词、Hashtag 三类来源按最久未抓轮转，写 `monitor.posts` 后走原检测/队列流程；**账号池运行时唯一来源 `monitor.nonhot_accounts`**（`_id/uid/name/why/added_at/updated_at`，当前 342 个），`config/nonhot_accounts.yaml` 仅保留 23 个初始种子供首次 `--import-accounts` 导入；`scripts/nonhot_follows.py` 从采集号 PC 真实关注接口同步（`why=following:<uid>`，只清理同源取关），轮转状态 `monitor.nonhot_seen`（acct/kw/tag 键），独立车道 `nonhot`（权重 0.05），常驻 `nonhot`；规则 R65 |
| 热词说法线索 | `src/hot_claims.py` + `scripts/hot_claim_watch.py` + `config/hot_claim.yaml` | 只读 `hot_items`/`hot_posts`/`posts`，按热词及低相似邻近词聚合说法簇，复用 `claims.cluster`/`rebut.pairs` 找纠正、同名/身份组合、事实字段分歧与对抗性说法对；**只产出待核线索，不是谣言结论**。写 `article/evidence/<day>/claim/lead-*.md`、`article/evidence/<day>/claim/lead-coverage.md`、`monitor.hot_claim_leads/hot_claim_runs/hot_claim_coverage`，常驻 `hotclaim`，规则 R66；`lead-*.md` 是 claim 类待核线索，不算正式证据卡（通用卡索引/体检/复核会跳过） |
| 早期待核雷达 | `scripts/early_watch.py` + `config/early_watch.yaml` | 只读 `monitor.posts` 的非热搜来源（`nonhot_account/nonhot_word/nonhot_hashtag`），用 `src.cand.candidates` 抽词并补充话题标签主体、`src.entities.novel` 比背景、同批帖重叠聚簇，排除已知议题/watchwords 与近 24h 在榜词；代表词按话题标签命中/词质量/账号数选，长实体已在榜的上下文簇会被过滤，窗口/热榜/watchwords 读取卡在 `asof`；写 `monitor.early_candidates/early_alerts/early_runs`，`alert` 模式写 `article/evidence/<day>/claim/early-*.md`（每日最多 `daily_k` 条）；默认 `shadow` 只看不告警。**只输出早期信号与人工核查入口，不是谣言判定**；常驻 `early`，规则 R67；`early-*.md` 通过 `is_claim_lead_report` 排除在正式证据卡索引外 |
| 早期线索核验 | `scripts/early_verify.py` + `src/early.py` + `src/livefact.py` + `src/websearch.py` | L2 按需核验：从候选样本抽一条具体断言，跑 `FactBase`，可选 `live_check`/`#微博附注#`/Bing（含裁判文书站限定），外部结果按“主体实体 + 本次事件词”过滤（记录原始/过滤/去重数），英文标题经非 LLM 翻译服务转中文（失败保留原题），卡片用可点击 Markdown 链接；卡面列雷达入选依据（旧地名代表词标为已弃用并展示按断言主体修正）和断言级特征，均只是待核依据、不是谣言概率；按 `confirmed/refuted/conflicting/unverified/uncheckable` 输出证据档位、指称、检索式、下一步动作和判定门槛；搜索结果是线索。写 `monitor.early_verifications` 与 `early_candidates.verification`，统一输出 `article/evidence/<day>/claim/claim-早期线索-*.md`（不再是 `early-verify-*.md`），`claim_watch` 只读这张表。人工结论必须有证据链接；规则 R67 |
| 历史标签集与无泄漏回放 | `src/early_eval.py` + `scripts/early_labels.py` + `scripts/early_backtest.py` + `config/early_labels.yaml` | 把 factlib 辟谣记录、已复盘案例、本地核验单及人工/盲审入库标签（`sources.stored`）汇入 `monitor.early_labels`（保留结论、可知时刻、来源、样本权重）；回放按 `asof` 逐窗运行 `early_watch.discover`，只匹配 `label_at` 在区间的标签，报告提前/滞后命中、P@K、漏检、标签覆盖限制。未匹配不是自动误报；规则 R67 |
| 早期风险预测研究线 | `src/early_research.py` + `src/early_link.py` + `src/early_baseline.py` + `scripts/early_research.py` + `scripts/early_baseline.py` + `config/early_research.yaml` | 独立于生产雷达/核验卡：标签本体（未核实不算负例）、数据就绪门槛、SHA1 确定性无偏盲审抽样/模板导出/标注导入（全量校验通过才写库）、严格 as-of 的 prediction-time 快照（BSON naive datetime 按 UTC）、factlib 标签用 `FactBase` 严格正则+辟谣过滤并限 `pub<=fetched<label_at` 链到 mid（软匹配只待审，accepted 写 `monitor.early_label_links`）；门槛通过后只用快照做时间外简单基线（训练先验/数值/字符 n-gram/组合 logistic），报告 AP/ROC-AUC/Brier/P@K、训练期时间交叉拟合 Platt 校准、阈值/预算/成本弃权曲线与核查资源模拟，另做替代切点、时间块 bootstrap、term/claim_id 代理分组与同窗口时间窗 holdout，并按唯一 `at_ts` 用 as-of `early_watch.discover` 对照覆盖/警报；标签支持可选 harm_level/harm_weight/review_cost（透明权重只是研究假设），无有效正类危害权重时明确拒绝声称危害优先，不改候选/告警/claim 卡，不接生产；规则 R68，说明见 `docs/early_research.md` |
| 脚本使用计数 | `src/script_usage.py` + `src/script_usage_auto.py` + `scripts/script_usage.py` | 脚本入口继承 `ScriptUsageInterface`（可设 `script_path`，否则按模块名/`argv[0]` 推导）后调用 `record_usage(n)`；`scripts/` 下 Python 入口另由 sitecustomize 在进程退出自动补计一次，显式已计不双计；shell 包装器由 `scripts/env.sh` 被 source 时补计（`env.sh` 环境库自身不计）；进程内聚合计数，达到阈值（默认 64，可用 `WF_USAGE_FLUSH_THRESHOLD` 覆盖）、显式 `flush=True` 或 atexit 时批量 `UpdateOne` upsert 到 `monitor.script_usage`（`$inc.count`、`$min.first_used_at`、`$max.last_used_at`）；数据库懒连接，写失败 `safe.skip` 并把计数放回缓冲，不影响业务；CLI 为 `top/get`，规则 R69 |
