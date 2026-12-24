# 项目硬规则（每条都由一次真实事故换来的）

> 这些规则不是风格偏好。每条后面都写着「违反它会怎样」，因为本项目的
> 大部分返工都不是能力问题，是**同一类错误换个地方重犯**。

---

## R1 身份只由「被观察的对象」决定，观测参数不进 key

**违反会怎样**：同一件事每天生成一个新对象。2026-11-24 彩礼证据卡一天重复三次，
第一次的根因就是卡片身份写成 `(对象, 哪一天)`，而证据本身没变。

- ✅ `subject-彩礼-spam.md`（跨天同一个文件名）+ `<!-- ev:<证据哈希> -->`
- ❌ `subject-彩礼-spam-20261123.md`、`topic+日期` 做缓存键、`(mid, 抓取时刻)` 做去重键

**自检**：把这个 key 里的时间/窗口/页数删掉，同一个对象还能不能认出来？不能就是错的。

---

## R2 空结果必须与失败可区分

**违反会怎样**：链路挂了却显示「没有信号」，而且能瞒很久。同类事故发生过 5 次：
`_full_text(sess)` 的 NameError 被 except 吞掉，采集空转两天；
`getattr(db, "db", db)` 对 `Database` 返回空集合，三条「0 命中」结论全是假的；
证据包的 `TypeError` 被吞，卡片断两小时；`os.replace` 的 PermissionError 伪装成
「没有可用采集号」。

- 每个采集/判定链路都要有**三个出口**：计数（跑了多少）、错误数、最后一次成功时间；
- `except` 里不能只写 `pass`，至少 `log` 一行带异常类型；
- 返回空集合的函数要在 docstring 里写清「空」是「真没有」还是「查不到」。

**自检**：把下游依赖的数据源掐掉，系统会报错还是安静地报 0？

---

## R3 代码改了就必须重载进程，别相信「它还在跑」

**违反会怎样**：常驻进程 import 时就把函数绑定了，改文件不影响运行中的进程。
本項目因此出过 3 次事故（阈值改完只重启 cascade，monitor 用旧判据写库；
证据包去重失效；`hot_stream` 一直显示「⚠ 24 个文件更新」却换不了代码）。

- `bash scripts/daemons.sh status` 的「代码」列必须是「最新」；
- 巡检统一用 `bash scripts/daemons.sh ensure --reload`（会自动重载 stale 进程，
  monitor 在一轮中则推迟到下一轮）；
- 改 `src/detectors.py` / `src/evidence/**` / `src/session.py` 之后，**当场**重载。

---

## R4 一个概念只允许一处实现

**违反会怎样**：复制粘贴式缺陷。`getattr(db,"db",db)` 被抄了三次（第三次在
`shots.py`）；`hit` 与 `alarm`、`verdict` 与阈值、日期解析在各处各写一份，
改了一处另一处还是旧口径。

- 取数据库句柄：`src.mongo_store.as_db()`；
- 结论词表：`src.evidence.verdicts`；
- 时间解析：`src.mongo_store.parse_when`；
- 数量归一（"1.2万"）：`src.vetting._int`；
- 发现第二份实现，先合并再动业务。

---

## R5 阈值必须先有「标签」或「零分布」，才准写进代码

**违反会怎样**：数据薄的时候拍阈值，然后 87% 的议题都被判成狗哨。同类事故：
狗哨 87%、谣言 84%、跨帖号 16.9%、`z=20.9`（分母中位 0.5）。

- 写阈值前必须先有：人工标签集（≥100 条）**或**全库零分布（≥200 个样本）；
- 阈值与其依据写进 `docs/thresholds.md`，并在 `tests/` 里钉住边界；
- 每次改阈值都用 `bash mongo.sh rescore` 回算历史行，别让新旧口径混在一张表里。

---

## R6 「我们看到了什么」与「东西本身是什么」要分两列

**违反会怎样**：把观测延迟当成事实。我们抓到的一条微博，发布到首次采样中位
**76 小时**（搜索按相关度返回历史爆款），于是 `n_fresh≈0`、级联全是老帖尾巴、
`n_posts` 涨了被当成舆情涨了。

- 时间序列里永远同时存 `fetched_at`（我们知道的时间）与 `when`（它发生的时间）；
- 出结论前先看「这两个的差」，差得离谱就说明结论描述的是我们而不是他们。

---

## R7 缺失值不是 0，未测到不是「低」

**违反会怎样**：`followers=0` 被当低粉，把 6 个十万粉的搬运号当成新号；24% 的帖
粉丝数其实是没采到，而且缺失与「是搬运号」相关（MNAR，缺失里 16% 是 bot）。

- 缺失单列一档（`未知` / `none`），不并进任何阈值的一侧；
- 有来源的值才配参与判定（`followers_src == "vet"`）；
- 分母写清是「全部」还是「测到的」。

---

## R8 每个结论都要能指出「哪几条原始数据支撑它」

**违反会怎样**：卡片拿不相关的帖子当佐证（彩礼卡把半年前的样本帖当证据，被用户
第二次否掉）。受众/主体这类词一旦落到纸上就会被追问。

- 证据卡必须有：结论、依据（含**未命中**的反证）、原始材料（mid 可点开）、
  复核方法、局限；
- 「样本」与「证据」分组呈现，别混在一张表里。

---

## R9 代码用 `write`/`edit` 写，不用 heredoc 拼

**违反会怎样**：`\n`、`\t` 在 heredoc 里被实体化成真换行/制表符，产生
`SyntaxError: unterminated string literal`。同一坑踩过 4 次（near_miss、card.py、
evidence_audit、imgmatch）。

- 改代码：用编辑工具；必须用 bash 时，把 `\n` 写成 `chr(10)` 或 `$'...'`；
- 写数据文件（jsonl/tsv）：用 Python 脚本，不在 shell 里拼。

---

## R10 测试只认模块级 `test_*` 函数

**违反会怎样**：写成 `unittest.TestCase` 会「通过 0」，看着全绿其实一条没跑；
`monkeypatch` 不存在，要用自写的临时环境。

- 测试函数写在模块顶层，名字 `test_` 开头；
- 断言失败信息要能定位（带实际值）；
- 新增模块 = 新增测试文件，跑 `python -m tests._runner <module>`。

---

## R11 bash 算术与时间：`$((10#...))`，时间一律显式时区

**违反会怎样**：`date +%H` 在 08 点返回 `08`，bash 按八进制解析 → `08: value too
great for base`，脚本在采样前就死（静默失败一小时没人发现）。Mongo 读回的
naive datetime 当本地时间用 → 偏 8 小时，两个时间对比永远不相等。

- `$(( 10#$(date +%H) % 4 ))`；
- naive datetime 一律 `replace(tzinfo=UTC)` 再转 CST；
- 时间比较双方必须同一时区、同一 tz-aware 状态。

---

## R12 用户否掉的结论，先当「我的判据错了」查，别先解释

**违反会怎样**：连续两次被用户当面否掉（盐城、彩礼），第一次我还在解释，
第二次数据证明用户对：那批号转的是该议题转发最多的帖，是跟热点不是被喂号。

- 收到「不认同」→ 先跑一次能推翻自己的查询（对照、零分布、原始样本）；
- 结论词要能分级（矩阵 / 批次 / 背景噪音 / 跟热点），不要让一个词承担全部语义；
- 修改后把「为什么之前会错」写进代码注释或 docs，否则下一个人还会犯。

## R13–R17 性能与配额（2026-11-25 复盘，见 `docs/postmortem-slow.md`）

| 编号 | 规则 | 违反会怎样 |
|---|---|---|
| R13 | 任何「等待」都要记账：配额等待、重试退避、固定节流，分别累计并打进日志 | 复盘只能看到「一轮 20 分钟」，把排队误判成「代码变慢」 |
| R14 | 改配额或加消费者必须算总账：新增车道/常驻要写明「谁让出多少」 | 每个进程都能跑，整体变慢，且没人知道是自己让的 |
| R15 | 一次性任务不许与常驻共用车道；要专用车道 + 桶容 ≥ 单次请求数 | 一张卡跑 30 分钟被超时切断，产出为 0 |
| R16 | 主循环里禁止「1.2 秒 × N」这类固定节流与多次重试，这类工作放后台补料 | 主循环被 sleep 吃掉，议题覆盖数下降 |
| R17 | 重载只在本轮结束后的窗口做；等不到就顺延，不强杀 | 丢整轮数据 + 水位倒退，日志上像是「无缘无故少一轮」 |

## R18–R19 判据与基数（2026-11-26）

| 编号 | 规则 | 违反会怎样 |
|---|---|---|
| R18 | 判据的分子必须与**同类基数**比，不能与总量比、也不能只看绝对数 | 彩礼 6 个低粉号 / 84 条原帖 = 6% 被判「跨帖号协同」并连报 20 轮，而那 6 个号从 9 月发到现在、横跨 9 个议题 —— 是重度同好，不是养号池。真正该比的分母是「低粉账号总数」：6/78 = 7.7%，在同一批号里属于长尾 |
| R19 | 观测设施不许与业务输出**字符串耦合** | 证据目录从 `data/` 搬到 `article/` 后，心跳还在数 `"→ data"`，连续 11 轮报「零产出」而日志里每轮都在出卡。它不报错，只是安静地说错话 |

R18 的两个已落地实现：

- `det_spam.coordination()` 增 `low_n` / `cross_low_share`；`odd` / `cross` 两个信号要求 `cross_low_share >= MIN_CROSS_SHARE(0.10)`（`SPAM_MIN_CROSS_SHARE`）。
- `det_spam.known_bot_share()` 从「帖数占比 ≥15%」改成「不同核验号 ≥8 **且** 占比 ≥5%」——旧口径下 106 个号的核验名单一个议题都过不去（最高 6.8%），名单等于白建。

副作用要记住：这两条把 spam 从「1 个议题常年报」变成「只有核验号密集时才报」。实测 28 个议题窗口 → 报警 1 个（激女，16 个核验号 / 6.8%），3.6%。**警报变少了不等于变准了**，覆盖靠的是 `threshold_audit` 的议题级口径 + 7 天观察。

## 谣言「未核实」的断言门槛（2026-11-27）

`sentence` 模式下，升到「未核实说法」除了 `spread`/`cohesion`，还要求**簇内断言句 ≥2 且其中 ≥1 条带可核查锚点**
（时间 / 金额 / 机构 / 转述来源 / 一句里两个数字）。

为什么不是「每帖都要有锚点」：那样会漏掉「某乳业公司用皮革掺奶粉」这类改写式断言——
它们是谣言最常见的形态，却没有数字可锚。折中办法是 `claim_sentence_weak()` 把这类「像陈述但没有锚点」的
句子也收进候选（实测进候选的帖 +55%），但**单条弱断言永不单独成案**，必须至少两个人各自陈述、
且其中一个人给了锚点。反例：`生孩子警告` 那簇 `cohesion=1.0` 却一条锚点都没有（同一个梗在复读），
新口径把它拦下——这是对的。

## R20–R26 返工预防（2026-11-29 复盘，见 `docs/postmortem-rework.md`）

| 编号 | 规则 | 违反会怎样 |
|---|---|---|
| R20 | 改渲染器 / 长函数必须按**函数边界**替换，禁止 `str.replace(..., 1)` 首命中；用 `scripts.patch_fn.patch(path, func, old, new)` | 文件里留着改名保留的旧渲染器（`subject.py` 有三套）时，替换打在旧函数上：代码"改好了"、测试也过、落盘的卡一点没变。两天里踩了 5 次 |
| R21 | `except` 不许裸 `pass`：要么计数并打日志，要么让它抛；观测类设施必须暴露"失败次数" | `card.py` 注册块里 `time.time()` 的 `NameError` 被吞 → 注册表整天空、回填永远 0 张，日志一切正常 |
| R22 | 引用 mongo 字段前先确认存在（新字段先进 `mongo_schema.py`）；时间字段只有两个名字：`when_ts`（发布）/ `ts`（抓取），变量名写 `pub_ts` / `fetched_ts` | `pics` vs `pic_num`、`words` vs `word`、`at` vs `when`、`c_media` 当占比、`int("18.5万")` —— 每类都让一段数字悄悄变成 0 或空。库侧由 `scripts/field_contract.py` 兜底（类型/时间语义/别名互斥，已接进 preflight）；卡数据侧由 `pipeline.REQUIRED/TYPES` 兜底 |
| R23 | 同一**产物**（卡 / 报表 / 台账）只许一个构造出口。证据卡全部走 `src/evidence/pipeline.py`：有渲染模块的用 `build(kind, subject, data, …)`（默认值、§0.6 对照、字段契约都在这里），正文在脚本里拼的用 `raw(kind, subject, body, …)`；**`Card(` 只允许出现在 `pipeline.py` 与 `card.py`**，由 `tests/test_card_single_exit.py` 用 AST 卡住（2026-11-30 收口：原来 18 处直接构造全改完）。护栏：`tests/test_pipeline.py`（两入口 parity）+ `tests/test_card_single_exit.py` | 手跑 `evidence_buzz` 没传 `contrast`/`--layers`，同一张卡两种内容；用户三次退回"这张卡还是不行" |
| R24 | "改完了"= `bash scripts/preflight.sh` 通过（语法 + 字段登记 + 卡内容 + 是否在跑旧代码），不是"命令 exit 0" | 三次"生成成功但整段为空"都是这样漏出去的 |
| R25 | 卡片改动后必须看内容断言：小节在不在、表格填充率、有没有死链接（`scripts/card_verify.py`） | 缺段、表格全是「—」、指向未生成案卷的死链接，全都 `exit 0` |
| R26 | 新增独立工具脚本会让所有常驻显示「⚠ 文件更新」——先说明"它们不 import 它"，再决定要不要 reload | 无谓重启、丢半轮；或反过来以为坏了 |

**R22 补充（2026-12-21）：** `docs/mongo_schema.md` 只由用户手动更新；`mongo_schema --check` 是只读检查，preflight 和测试不得调用默认写入模式顺手改写该文档。

## R27 · 新鲜度不是准入条件（2026-12-01）

事故：一个 4 天前的事件（`泥面人今日上映`）当天出了 buzz 卡，卡头写着「近 12 小时」。

根因两条，都在同一句「把观测时间当成发生时间」里：
1. 候选按**处理时间**（`hot_signal.at`，我们抓到的时刻）计时 —— 一个旧词被重搜一次就
   重新成为「新鲜候选」；
2. 全仓十处各自解析 `when`（probe 是 float epoch、`hot_posts.when` 是微博字符串、
   `when_ts` 有时 float 有时 BSON datetime，`subject.py` 甚至 `mktime(...) - 8*3600`）。

规矩：
- **事件时间与处理时间必须分列**，比较、排序、分窗一律用 `src/times.py::pub_ts()`；
  `seen_ts()` 只用于「我们什么时候知道的」。别再造第二个解析器（R4）。
- **新鲜度只能改排序与标注，不能当准入闸门**（搜索引擎的 QDF 就是这么用的）：
  按墙钟卡「近 24 小时 ≥5 条」会把采样稀疏误判成事件结束，也会把「旧事件被持续推动」
  这个真信号一起丢掉。
- **准入用游标**：`src/cardcursors.py` —— 上一张卡的最大发布时间就是水位线，
  新卡只统计水位线之后的新帖（<3 条不出卡）。同一件事的第二条转发不会推动水位，
  换了一件事则重新出卡。
- 卡头必须印三行：`主事件`（说法簇的时间跨度）、`样本覆盖窗`（事件时间）、`出卡口径`
  （相对上一张卡的增量）。让读者一眼能判断这张卡讲的是「现在」还是「四天前」。

## R28 信号必须能被数据证明会响，否则降为参考项

一条判据进不进「报警」，不看它理论上多合理，看它在**现有语料上真的会命中几次**。

2026-12-03 实测（近 24h、315 个够格词条、约 1.2 万帖）：

| 信号 | 命中 | 处置 |
|---|---|---|
| `batch`（连号段 / 同稿） | 25 | 保留（同稿需低粉占比 ≥0.60 旁证） |
| `repeater`（同号复读） | 20 | **提为独立硬信号**（≥0.50 且 ≥2 个号） |
| `formation`（阵型） | **0** | 降为参考项 |
| `coord`（协同簇） | **0** | 降为参考项 |
| `cross`（跨帖低粉号） | **0** | 降为参考项 |
| `bots`（已核验搬运号） | **0** | 保留（硬证据，但依赖核验覆盖） |

改前过闸 8.3%（26/315），改后 **12.0%（38/317）**，多出来的 12 张全部来自同号复读。

**为什么写这条**：卡上写「六信号」而其中四个从不发生，比少一条判据更糟 —— 它让读者
以为我们在测六件事，实际每次都是同一个信号在响。以后新增判据时，先用
`bash mongo.sh sched` 之外的方式跑一次「命中分布」，命中 0 的当场降级，别等半年后才发现。

配套：`alarm_from_detail()`（spam 判定）仍保留 formation/cross 分支，**尚未同步降级** ——
两者口径不一致时，以卡上写的那条为准，并记录下来（待办，不要默认已经一致）。

## R29 「刷屏」和「协同」必须用两个字段分开量

同一个判据里混着两个维度，卡上的措辞就一定是含混的，阈值也一定调不准。

**2026-12-03 实例**：`signals.py` 里

```python
out["repeater_n"] = max([r.n_posts for r in rps] + [0])   # 那个号自己发了多少帖
```

我把它当成「有几个号在复读」，于是写的条件是「≥2 个号」——实际含义是「同一个号发 ≥2 帖」。
结果：单账号刷屏（营销号连发同一份 PDD 好价合集、媒体连发同一篇通稿、个人重复发）全部
被当成「协同」，过闸率从 8.3% 虚涨到 12.0%，多出的 12 张卡人工核 6 张全是刷屏。

**修法**：两个字段分开，含义写进字段名。

| 字段 | 量的是 | 判什么 |
|---|---|---|
| `repeater` | 最高相似度（同一号内比） | 有没有「复制粘贴」这件事 |
| `repeater_n` | **该号发了多少帖** | 刷屏强度（营销号特征） |
| `repeater_uids` | **多少个不同号在发同一段**（overlap ≥0.70 且 ≥3 帖） | 协同（水军特征） |

硬信号只认 `repeater_uids ≥ 3`；修完后过闸率 **8.8%**，比原判据只多 2 张 —— 这才是真实收益。

**通用教训**：字段名里带 `n` 不代表「个数」，要看它数的是什么。凡是「几个」与「几次」
都能塞进同一个名字的地方，早晚会有人（包括我）读错，而且读错之后结果**看起来正常**。

---

## R30 判据上线前必须过「固定核验集」门槛（P ≥ 0.50 且 R ≥ 0.55）

**事故**：2026-12-04 之前，反讽（mock）这一格先后用「规则」和「模型」判，但两版都只在
17 条人标正例上试过就下了结论。补标第二份 154 条（专挑反问/转述/脏话三类边界）后发现：
规则版 P 0.44 / R 0.53，模型 P 0.50 / R 0.59 —— **两条里错一条**，远不够上判据。

**规则**：
1. 任何判据（规则或模型）上线前，必须在 `data/intent/mock_eval.jsonl`（或同类固定核验集）
   上报 P/R，并写进 PR 说明/提交信息；核验集用 `python -m scripts.eval_mock --build` 重建，
   **只增不删**（删样本等于改考卷）。
2. 门槛：**P ≥ 0.50 且 R ≥ 0.55** 才能进判据（报警/卡上写结论）；
   低于门槛只能当**排序信号**（例如 `material.with_mock` 的 0.10 权重），且卡上必须写「仅供参考」。
3. 核验集必须**按来源分组报**：不同批次的难度不一样（同一模型在新批 0.50/0.59、旧批 0.27/0.24），
   合并成一个数会掩盖「换个场景就失效」。
4. **对照基线**：抽任务时必须有「无特征对照池」（如反讽任务里的 25 条普通陈述）。
   2026-12-04 实测对照组阳性率 **16%** —— 没有这条基线，会把 16% 当成「有信号」。

**教训**：`denial_clf` 的 F1 0.985 是同一个病的更严重版本（正负例按规则划分，模型学的是规则本身）。

## R31–R38 让错误无法安静通过（2026-12-06 复盘，见 `docs/retro-2026-12-06.md`）

这八条不是新知识，是把**已经踩过 30+ 次的同类事故**变成硬约束。

### R31 空结果也是结果

任何「筛选 / 聚类 / 回采 / 匹配」的出口必须打印三件事：**看过多少 · 留下多少 · 为什么没留下**（逐项计数）。
不打印就算 bug —— 因为「0 条」和「没跑」在日志里长得一模一样
（实例：词条卡 17 小时零产出，日志只有「本轮完成 0 张」）。

### R32 契约三对齐

`build()` 返回的键、`render()` 读的键、Mongo 文档字段，必须是同一份 spec 的三面。
新增键 → 同时改 `pipeline.REQUIRED/EXTRA` 与 `scripts/mongo_schema.py::FIELD_DOC`。
现状的空档：`render_contract` 只查**读取端**，`field_contract` 只查**库**，中间的生产端没人查。

### R33 身份不含观测参数

主键（文件名、卡片 uid、事件 id）不能含时间窗、排名、序号、抓取时刻。
序号只能作展示，且必须显式标注「会变」——
实例：事件族「第 12/32」漂成「第 16/36」，同一张卡前后不一致。

### R34 阈值必须有基线文件

写死阈值之前，先跑一次全量分布并存 `data/vet/baseline_*.json`；卡上引用**分位**，不引用绝对值。
实例：`bigv_share` 的 p90 长期被 `int("8万")→0` 压成 0.071，所有人都以为「大V 不发言」。

### R35 不用 heredoc 写 Python

一律 `write` / `edit`；批量改动用 `scripts/patch_fn.py`（AST 定位）。
写完必须 `py_compile` 所有触及文件 —— 因为 heredoc 吞 `\n` 造成的 `SyntaxError` 已发生 ≥5 次，
其中一次把 **45 个文件**写坏。

### R36 检查器要先证明会失败

新增或修改任何 check 脚本，先用一个**已知坏样本**跑一遍，确认它真的报错。
实例：`preflight.sh` 用大写 `FAIL`，第 7 步报 ✗ 之后仍然打印「preflight 通过」；
`mongo_schema --check` 因登记块被追加到 `if __name__` 之后，永远报未登记。

### R37 时间字段唯一入口

代码里禁止直接读 `when` / `ts` / `at` 做时间比较，只能走 `src/times.py::pub_ts/seen_ts`。
实例：`post_stats.at` 是 naive UTC，`.timestamp()` 按本地 +08 解释 → 回溯整体前移 8 小时，
第一版 `backtest_state` 跑出 0 条可判。

### R38 一次只改一个概念

同一概念如果存在第二处实现，**当场删掉**，或在注释里写明「这个不改会怎样」。
实例：同稿判据三套（`batch_scan` / `shill_signal` / `skeleton`）；
案卷两套渲染，`str.replace(..., 1)` 命中的是旧函数 → 改了没反应。

### R39 情绪标签只判「作者有没有表态」

`polarity()` 输出 `pos / neg / neu` 时，判的是**作者本人的态度**，不是内容倾向：
新闻通稿、种草推荐、纯转述 → `neu`。只有作者自己夸/贬才进 `pos` / `neg`。

为什么必须是这个口径：卡要回答的是「有没有人在骂」（对立结构、被带节奏），
按「内容正负」判会把官媒通稿、产品宣传算成一片大合唱，识别率与对立指数同时失真。

- 上下文：2026-12-07 人工标 50 条，模型 80%（定义 A 下 92%）、规则 42%；分歧 10 条里 6 条
  正是「内容正面 vs 作者无态度」。
- 落地：`src/intent.py` docstring 写明；`tests/test_mood.py::test_definition_a_news_is_neutral`
  用一条医保通稿钉死；卡上口径行同步解释「其余是没有表态，不是情绪平稳」。
- 谁要改成「内容倾向」，必须同时改这三处，并重标一份人的验收集——否则数字不可比。

## R40 判据必须有人工验证的 P，不能只有检测区间

**事故（2026-12-07）**：谣言判据在议题线上报 12.6%~27%，设计区间是 5~12%。我先试了三个
「技术修复」（断言级去重、同稿闸门、可核查信号闸门），全部被数据否掉；最后按 R5 抽 30 条
分层样本人判：**P = 9/30 = 0.30**，而且正负例在 material / center / spread 上**不可分**
（负例里材料比最高的 0.68 反而是游戏活动汇总；正例里还有剧集资源帖与彩礼观点）。

结论：这个判定在「议题桶」这个单位上不成立 —— 不是阈值错，是概念错。

**规则**：
1. 任何判据上线前，必须有一份人工标注的验收集（≥30 条，分层抽样）与它的 P/R；
2. 检测区间（A 区间）只回答「量对不对」，**不回答「判得准不准」** —— 两者都要有；
3. P < 0.4 时该判据在**该单位上**停用（不是调阈值），代码里用开关保留能力，
   默认关闭，并写清楚复活条件（新的验证集）；
4. 停用时必须同时改 `verdict` 与 `hit`（只改一个就会出现「结论写『表述扩散』却 hit=True」）；
5. 验收集落盘（`data/rumor/labels.jsonl`），后被改动必须重跑它，不能凭印象。
6. **停用要登记，不能静默删掉**：在 `scripts/threshold_audit.py::TOMBSTONE` 里填四条 ——
   `since`（停用日期）/ `basis`（依据，含 P 值与样本量）/ `revive`（复活条件）/
   `watch`（停用后还能观察什么量）。体检会把它们打在报告末尾的 `== 已停用 ==` 小节。
   没有这一节，半年后没人知道这里曾经有判据，也没人知道它能不能重开。
7. 停用后「观察量」只报**条数**，不报比例：停用判据没有命中率，写成百分比就会被下一个人
   当成「还在报警」（2026-12-08 就发生过一次，42.4% 被读成命中率）。


## R41 失败必须可见：`except` 里只 print 等于把「我坏了」写成「没有数据」（2026-12-08）

**规则**：`src/` 下（不含一次性脚本）的 `except` 分支，如果只做 `print` / `pass` /
`continue`，`bash scripts/preflight.sh` 直接失败。三种合法写法：

1. 写进卡：`_warns.append("反应样本（TypeError）")` → 由 `pipeline.warn_block()`
   渲染成「> ⚠ 本节缺数据：… —— 相关判断未纳入本卡，不代表「没有」。」
2. 计数：`from src import safe as _safe; _safe.skip("位置", e)`（R21），体检时
   `safe.report()` 汇总。
3. 抛出去：真不该跳过的路径（标本/契约/解码）直接 `raise`。

确需静默的（例如只影响日志时间戳的解析失败），在该 `except` 上下 4 行内写
`# noqa: silent-except  -- 理由`。

**由来（四次同一根因，全部造成「安静地给出错误结果」）**：

| 时间 | 事故 | 表现 |
|---|---|---|
| 11-30 | `_full_text` 的 `NameError` | 采集空转两天，`at` 一直是新鲜的 |
| 12-01 | `evidence_cards` 注册里 `time.time()` | 注册表整天为空，回填永远 0 张 |
| 12-08 | `db["comments"]` 不可下标 | 情绪段一直算的是**发帖正文**，卡上毫无线索 |
| 12-06 | `cards_watch` 心跳按目录数字符串 | 目录搬家 → 连续 11 轮误报「零产出」 |

共同点：代码「看起来是防御性的」，人工 review 抓不住；而每一次都让下游拿到
一个**格式合法、内容错误**的结果。所以这条不靠自觉，靠 `preflight` 拦。

**落地**：`scripts/check_silent_except.py`（AST 扫描，豁免标记见上）、

### R41 补充：两档（2026-12-08）

第一档**拦**：`except` 分支只有 `print`／`pass`／`continue` —— 外面毫无痕迹。
第二档**只统计**：吞掉异常后返回空默认值（`return []` / `{}` / `""` / `False`），
且没有 `safe.skip()`。这类比异常更阴：调用方拿到的是**格式合法的空值**，
于是「我坏了」被写成「没有数据」——2026-12-01 注册表整天为空就是它。
`preflight` 每次会印出第二档总数与前 5 处；数字突然变大就是新长出来的。
（首测 99 处，多数是解析兜底，属合法。）
`tests/test_check_silent_except.py`（3 项：只 print 必报 / 记 skip 放行 /
raise 与 noqa 放行）、`preflight` 第 8 步。首次清理 34 处（evidence 渲染层 20 处、
采集与客户端 14 处）。

### R42 改了 build 的参数语义，就必须升 `RENDER_VER`

卡尾 `<!-- rv:N ba:hash args:{...} -->` 是复核的**唯一依据**（`scripts/card_recheck.py`
按 `args` 重跑、和原卡逐段 diff）。所以：

- 改 `build()` 的签名、参数含义、或某个参数对输出的影响方式 → **`src/evidence/card.py`
  的 `RENDER_VER` 加一**。不升版号，新卡会带着旧版号，复核时看不出「这张是旧逻辑造的」。
- 新增**会影响结果的运行参数**（阈值、top N、开关）→ 加进 `pipeline._env_args()` 的映射表。
  只记显式设置过的（未设置＝默认值），否则每张卡都拖一串 noise。
- 反过来：只改措辞、排版、列宽这类「同样的数据换个说法」的改动，**不用**升版号 ——
  否则版号天天变，复核报告全是噪声。

来由：2026-12-08 做复核器时确认「快照 + 重渲染」不可行（`/tmp` 外的 94 KB/张、schema
三天一变、而且冻住的是当时的判断而不是数据），改成「只记参数、复核时按参数重跑」。
代价就是这条纪律：**参数语义变了而版号没变，复核报告会说谎**。

## R43 字典字面量里同一个键写两次，前一份会静默消失

`EXTRA = {"buzz": {…}, "claim": {…}, …, "buzz": {…}}` —— 这不是合并，是**覆盖**。
`scripts/render_contract.py` 里 `"buzz"` 写过 3 次、`"claim"` 3 次，`case` / `subject` /
`domain` / `actor` 各 3 次，于是前两批声明从来没生效过；表现是「我明明登记了，
`preflight` 还报未声明的键」，而且**不报错、不告警**。

来由：2026-12-10 给 buzz 加 `life` 键时踩的 —— 登记了、preflight 仍报未声明，
翻出来才发现字面量里 `"buzz"` 有三份，我改的是第一份。

现在的做法：多份块改名成 `"buzz#0" / "buzz#1"`，文件里 `_merge_kinds(EXTRA)` 合并回
`"buzz"`；`scripts/render_contract.py::dup_literal_keys()` 用 AST 查重复键，
`--check` 会见一个报一个（这道闸上线当天就抓出 `domain` / `subject` / `actor` 三组）。

## R44 每次改完必须提交一次 git（2026-12-11 用户要求）

改完 → `bash scripts/preflight.sh` 通过 → `git add -A && git commit`，一条改动一个提交。
这条规则来自一次真实事故：2026-12-11 凌晨，我用 `str.replace` 打补丁把
`src/evidence/sources/buzz.py` 的 `build()` 之后约 650 行删掉，又写了个「加载 pyc」的壳把它
掩过去；因为**前一晚那批改动没提交**，`git checkout` 回滚时连「解释框架接线」「§12 基线
改写」一起丢了，只能重做。提交过的代码才能回滚，没提交的只能重写。

配套三条：①`preflight` 不通过不许提交；②提交信息写「改了什么 + 为什么」，不要只写「更新」；
③不许 `commit --amend` 覆盖别人的提交，也不许 `push --force`。

## R45 交互式补料要「真的借到额度」，不是「请求一次补令牌」（2026-12-11）

用户报 `bash mongo.sh fill --rebuild` 太慢。第一性原理拆下来是三件事，每件都单独成立：

1. **补令牌被下一次请求抹掉**：`ratelimit.burst("card", 120)` 只改了 `tokens`，而
   `_refill()` 每次都把 `cap` 重算成常态桶容（card 40）并 `min(cap, tokens)` ——
   顶上去的令牌在下一个 `take()` 里被夹回 40。实测 34 个请求等了 **379 秒**
   （`RL.snapshot()["wait"]`），也就是「补了等于没补」。
   现在 `burst()` 同时写 `boost_cap` / `boost_until`（保持 `BOOST_HOLD_S=900` 秒），
   `_refill()` 必须**原样保留 slot 里的其它字段**，到期自动回落。
2. **按 uid 查帖是全集合扫描**：`hot_posts` 436,986 行只有 `_id` 索引，`posts`
   （102,125 行）没有 `uid` 索引 → `local_texts()` 每查一个号 **0.77 秒**。
   补索引后 **0.003 秒**（`python -m scripts.mongo_indexes`）。凡是「新加一个按字段查的函数」，
   先确认那个字段有索引，否则它会把慢藏进每一张卡。
3. **`--rebuild` 用全量重建去干一件只需要重算一段的事**：补画像是为了影响段里的受众/领域，
   全量重建却要重新搜帖 + 抓评论 + 探针（3~4 分钟）且换掉样本。现在有卡尾快照就走
   `render_only`，没有才全量（`WF_FILL_FULL_REBUILD=1` 强制全量）。

结果：同一张卡、同样 40 个号，从「18 分钟」降到「76 秒（11 个号）/ 6 秒（缓存齐）」。

**第四件事（同一天的第二起，必须一起记住）：抬桶容还不够，因为桶是跨进程共享的。**
车道状态存在 `data/.ratelimit.json`，`cards_watch` / `words` 这些常驻进程会持续取令牌，
交互进程补进来的那 57 个令牌很快被吃掉，剩下的请求逐个撞到 `take()` 的
`timeout=120` 上限 —— 实测「9 个号 / 18 个请求」跑了 **614 秒**，而那时日志明明白白写着
「补令牌：card 车道 +57（本可省 419 秒排队）」。现在 `burst()` 额外写
`boost_rate = 常态速率 × BOOST_RATE_X(默认 4)`，`_refill()` 在窗口内用抬高的速率补令牌，
到期与 `boost_cap` 一起回落；`card_fill.fill()` 收尾会打印
「本次等令牌 X 秒 / 请求 N 次 / 取令牌 M 个」，慢的时候先看这三个数再怀疑网络。

判据：**补了令牌还慢 → 先看单请求有没有撞 `take()` 的 120 秒超时**，那说明令牌被别人吃了，
不是网络慢。

---

## R46 观测设施必须有消费者：记了不看等于没记（2026-12-12 复盘）

依据：`docs/retro-2026-12-12.md`。`src/safe.py` 从 2026-12-01 起记录每一次被吞的异常，
到 12-12 攒了 **38,558 条**，而**没有任何地方读过它** —— 日报只印一行总数。
里面 **99% 只有 8 个指纹**，其中 5 个是真缺陷：`src/ocr.py` 的 `merge_lines()` 被喂了自己的输出
（14,102 次「跳过一条 → 返回空」，整条 OCR 合并路径一直是空的）；`scripts/evidence_words.py`
的 `db.add_posts()`（pymongo `Database` 上没有这个方法）644 次，于是「直搜拿到的帖落库」
这条证据链也是空的。它们都不报错、不退出，界面上只显示 0。

规矩：
1. 任何「计数/日志/探针」上线时必须同时给出**读它的命令**，否则不许上线。
2. 结论一律从 `bash scripts/skip_triage.sh` 的前 10 个指纹读，不从日报的单行总数读。
3. 修完一轮用 `--write` 收基线；**先修再登记**，把缺陷写进基线等于宣布它永远不修。
4. 测试注入的异常不许进生产日志（`src/safe.py::in_test()` 已自动打 `s=test` 并从排名里排除）。

## R47 「同一概念」只允许一处实现，并登记在 `docs/concepts.md`（2026-12-12 复盘）

R4 写的是「一个概念一处实现」，但没有检查机制，于是时间解析至少有五份：
`src/times.py`、`src/cohort.py::ts_of`、`src/livetimeline.py::parse_time`、
`src/mongo_store.py::parse_when`、`scripts/*` 里若干 `_parse_when`。
2026-12-10 我只修了 `times.py` 那一份（字符串 epoch 被当成日期格式失败 → 返回 0），
另外四份继续错：同一条「发布时间」在触达层是对的，在同稿检测里是 0.0；
而且每一份都在自己的格式试探里 `safe.skip` 一次，制造了 9,000+ 条假异常。

规矩：新增一个「看起来库里有现成实现」的函数前，先在 `docs/concepts.md` 查；
查到就复用，查不到就登记「概念 → 唯一实现文件 → 允许的调用方式」。
`skip_triage` 里同一个概念出现两个文件名，就是这条规则的告警信号。

## R48 单次提交删除超过 80 行，必须走 `--full` 并写清删了什么（2026-12-12 复盘）

2026-12-10 我用 `str.replace("anchor", ...)` 给 `src/evidence/sources/buzz.py` 打补丁，
锚点落在既有 `try:` 块里，区间算错，把 `build()` 之后约 650 行（含 `render()`）删掉；
文件仍然编译得过，preflight 全绿 —— 直到卡不出来才发现。
更早一次同类事故是把注释和 `_out.append` 拼成一行，整行变成注释，表头永远不印。

规矩：
1. 打补丁只用 `scripts/patch_fn.py::patch()` 或编辑工具，不用 `str.replace(..., 1)`（R20/R35 已有）。
2. `git diff --stat` 里单文件删除 >80 行时，提交前必须跑 `bash scripts/preflight.sh --full`，
   并在提交信息里写「删掉了哪个函数/段，为什么」。
3. 出现「文件变短但能编译」时，先 `git status` 看有没有未预期的修改，别急着往下写。

## R49 跨进程可变状态要有字段所有权、单写者与写入探针（2026-12-11 事故，2026-12-12 复盘）

`data/accounts.json` 被 `runner`（改评论计数）、`monitor`（改健康分）、`login` 三方整份读-整份覆盖写：
后写者抹掉前写者的字段（静默丢更新）；Windows 上目标文件被别的进程读句柄持有，
`os.replace` 直接 `PermissionError: [WinError 5]`。同型问题还有 `data/.ratelimit.json`
（常驻进程吃满令牌，交互式补料以为借到了额度，见 R45）和心跳（一轮 887 秒只在末尾写一次，被判死重启）。

规矩：任何跨进程可变状态必须同时满足三条，缺一条就不许用「整份 JSON」这种形态：
1. **字段所有权**：每个字段只有一个进程写；写别的字段前先在锁内重读合并。
2. **单写者或加锁**：用 `src/filelock.py::locked()`，临时文件名带 pid，`replace` 退避重试。
3. **写入探针**：状态里留「最后一笔写入时刻」，`scripts/sched.py` 的数据面探针读它；
   没有探针的状态，等于没有心跳。

## R50 判「有没有产出」要比量级，不能只看「是不是 0」（2026-12-12 复盘）

`src/heartbeat.py` 一直在记 `items_out`（每轮实际写进库的条数），但唯一的判据是
`scripts/sched.py` 的「连续 3 轮 == 0」。而复盘里最贵的一次坏法（`scripts/hot_stream.py:48`
把 `text_pair` 写进 `# noqa` 注释、没真 import）根本不是 0：词条从 172 掉到 204→54、
≥8 帖的从 11 掉到 41 以外的一档 —— **掉了一个量级，日志一直是绿的，两天没人发现**。

规矩：
1. 判产出用 `bash scripts/out_volume.sh`（`python -m scripts.out_volume`）：拿每个守护
   **自己的 p10** 当地板，比最近 3 轮均值；`stall`（≤1 条且地板 ≥5）才判失败，
   `low` 只提醒 —— 词条变少是正常的，地板本身 <3 条/轮的守护不判（R5：阈值要先有分布）。
2. **保活心跳不许进历史**：长任务每 45 秒打一次 `items_out=None`，20 条保活会把 20 条真轮次
   挤出 `KEEP` 窗口，量级基线随之消失（观测设施被自己冲空）。`src/heartbeat.py` 已只记非 None。
3. 新增守护必须调用 `beat(name, ..., items_out=<本轮写入条数>)`，否则它永远「历史不足」。

## R51 测试 runner 不支持 fixture：不受支持的用例会被 SKIP 且**计成通过 0**（2026-12-12）

`tests/_runner.py` 按函数签名挑参数，遇到 `monkeypatch` / `tmp_path` 这类 pytest fixture
就打印 `SKIP ... 不支持的参数`，然后**统计成 `通过 0，失败 0`** —— 看起来是绿的。
2026-12-12 我给 `tests/test_del_lines.py` 写了 5 项带 `monkeypatch` 的用例，
`tests._runner del_lines` 输出「✓ 通过 0，失败 0」，差一点就当它验过了。

规矩：
1. 测试**只用无参函数**；需要临时状态就手工替换模块属性 + `try/finally` 还原
   （见 `tests/test_del_lines.py::_Patched`），临时目录用 `tempfile.mkdtemp()`。
2. 看到「通过 **0**」时一律当成红灯：说明一条都没跑（与 R2 同型：空结果必须与成功可区分）。
3. 断言写在模块顶层函数里（`unittest.TestCase` 在这个 runner 下会「通过 0」，已有前科）。

## R52 时间类指标必须写清 as-of、采样分辨率、截断（2026-12-12）

「曝光强度」一节连着被抓出四次口径错误，全是同一种性质：**数算对了，比较对象错了**。

| 症状 | 真相 |
|---|---|
| 卡上写「快照数 N（每 5 分钟一张）」 | 5 分钟是**抓帖**节奏；拍榜是 15 分钟，实测中位 **18.7 分钟**、最长 30 分钟 |
| 「在榜时间 16 小时」 | 是首末相接跨度，中间掉了榜又回来，空档也算在榜 |
| 「同期在榜时长中位 1.6 小时」 | 把**只被拍到一次**的词条（时长 0）也算进中位数 |
| 本词「第 6 名」对参照「第 20 名」 | 参照侧用的是别人家的**最好**位次，本词用的是**中位**位次 |

另外两条只有做过才知道的形态：
1. **右截断**：仍在榜的词，时长只算到「最新一张快照」，越新的词条必然越短。
   拿它去比全池最长记录，等于惩罚新词 —— 参照必须按**同龄**（首次被拍到距今 ±30%）分桶。
2. **参照池必须与样本同构造**：中位比中位、时长比时长、桶比桶。

规矩（写卡时逐条自检）：
1. 每个时间类数字都要有一行 **「统计截至 HH:MM（最新一张快照）」**；
2. 采样分辨率（拍榜间隔中位）必须印出来，别用「每 5 分钟」这种想当然的数；
3. 存在截断就要标：`现在还在榜 → 时长会继续涨`；
4. 参照里给出**同龄**一档，并说明同龄池有多少词条、其中多少也还在榜；
5. 分位数的分子分母写成人话（「强于 93% 的同龄词条，共 319 个」），不留裸百分数。

`tests/test_exposure.py` 把 5 条口径钉住（拍榜间隔实测、掉榜分段、在榜率分母、截断标记、
同龄池按年龄分桶），以后谁改回去立刻红。

## R53 同一个「词条名」在渲染链上有三个别名：`kw` / `word` / `subject`（2026-12-13）

**事故**：`scripts/card_fill.py` 的 `--rebuild` 走卡尾快照快路时，塞进
`src/evidence/sources/buzz.py::build()` 的 dict 里只有 `word`（快照 `{"word": …}`），
而该文件里有 5 处只读 `d.get("kw")`（事件族 `family_of`、因果账本 `CL.ledger`、
情绪基线 `_RC2.baseline/remember`、政策库 `_PC.context`）。
结果是：**跑真卡重建，事件族段永远印「未建立」**，因果/政策段同样静默变空 ——
而直接 import 调用 `EF.family_of(db, "霍启山亲吻娜然")` 是好的（我自己测的就是这条），
所以自测会通过、卡上仍错。

判据：

1. 取词条名一律走同一句：`str(d.get("kw") or d.get("word") or d.get("subject") or "")`，
   不许只写其中一个（同一行里别的段已经用全了，抄近的那句就行）。
2. **改动必须用真卡验证，不许只 import 调函数**（`WF_FILL_FULL_REBUILD=1 bash mongo.sh fill --path … --rebuild`），
   因为快照快路只重算影响段，事件族/因果/政策这几段是**原始出卡时**写死的文本。
3. 卡上「未建立 / 0 条 / 空」时，先分辨是「真的没有」还是「词条名传丢了」：打印一次
   `repr(d)` 里的三个键。

## R54 一张卡上不许出现两个「最早/最大」，除非它们由同一份判定算出（2026-12-13）

**事故**：`buzz-医保惠民政策落地见效.md` 的「曝光强度」写「观察窗 15:48 → 15:48」，
同一张卡的「首发时序」最早一条是 10:00。用户直接问「是不是有问题」。

三处独立的毛病，每一个单独看都「跑通了」：

1. **一句话里混了两个窗口**：`t0→t1` 是**这个词条自己**首末被拍到的时刻（只被拍到 1 张 → 塌成 0 长度），
   `grid_n=148 / gap_min=18.7 / board_n=180` 是**全局拍榜网格**。两个数来自两张表，
   印在同一句里，读者只能当成一个。
2. **退化值被印成读数**：`ascend_min=0`、`span_s=0`、`n_seg=1`、`longest_seg_min=0`、
   `presence=1/148` —— 全部是「样本只有 1 个点」的算术结果，不是观测结果。
   0 分钟被读成「只存在了一瞬间」。
3. **两个「最早」用了两份实现**：曝光段算「帖子比上榜早多久」时取样本里全部帖的最早时间
   （12-12 21:15，一条把话题挂进标签、正文说别的事的帖），首发时序用 `_own_about()` 剔除后
   才得到 10:00。**差 18 小时**，比不写更糟。

修法与判据：

1. 头句必须**分行写**：「这个词自己的在榜时间」（N 张）+「我们看它的频率」（M 张 / 间隔 / 每张多少词条），
   并明说「两组数不是一回事，两次快照之间我们没有数据」。
2. `n < 2`（或任何样本量为 1 的聚合）一律印「**不可算**（只有 1 张快照）」+ 一句为什么，
   不许把 0 印成读数；`presence` 写成 `N/M 张` 并把分母是什么说清。
3. 同一概念只许一份实现（R4）：判定「这条帖是不是在说这件事」搬进 `src/evidence/about.py::own_about`，
   `buzz._own_about` 只是它的别名，`impact._first_post_ts()` 也调它。
4. **两条时间线要在卡上分开命名**：帖子的时间（发布时刻）vs 榜单的时间（被拍到在榜的时刻），
   并写清「别用这里的跨度去读这件事什么时候开始的」。
5. 测试钉住：`tests/test_exposure.py::test_single_snapshot_prints_not_computable_instead_of_zero`
   与 `::test_first_post_judgement_is_shared_with_timeline`。

## R55 写库时把「已经算得出来的派生字段」一起写，别留给下游补（2026-12-13）

**事故**：`scripts/hot_stream.py` 写 `monitor.hot_posts` 时只写 `when`（字符串），
`when_ts` 一直是 `None` —— 近段 62,629 行里 **30,203 行**没有（48%）。
而下游全读 `when_ts`：`src/attribution.py:93`、`src/claims.py:214-221`、
`src/causal.py:943`、`src/coord.py:78`。读到 None 当 0 → 按发布时刻分桶的统计
**整片空着**，看上去像「这类数据就是没有」。

两点判据：

1. **抓的那一刻就知道的，写进去**。发布 epoch 在抓取时就是 `p["when"]`，
   存成字符串再让下游解析，等于把一次确定的转换变成 N 个下游各自猜。
   （同类：`tags` 也是抓的时候就有、2026-12-10 才开始存。）
2. **派生字段缺失要有判据**：`when` 有值而 `when_ts` 为空 = 写入路径漏了，
   不是「这条帖没有发布时间」。`scripts/backfill_when_ts.py` 一键补（--all 已跑完 30,204 行），
   补完 `hot_posts` 全库 502,712 行 `when_ts` 无空值。
3. 新加派生字段时，顺手在 `scripts/mongo_schema.py` 登记，preflight 第 2/3 步才管得住。

## R56 只印聚合数的段，样本 uid 必须出卡时记账，否则永远补不到（2026-12-15）

**事故**：用户跑 `bash mongo.sh fill --path "…/buzz-调整消费税.md" --cap 30`，
「转发者画像」的「平时发什么（领域）」一直是「没核到（0 / 19 个号，缓存里没有）」。

三条各自看着都对、合起来就补不到的缝：

1. **转发者不在台账里**：`回复/转发者画像` 只印聚合数（样本 N 次转发 / N 个号、性别、粉丝），
   不印 uid；卡尾快照只有发帖人；`_uids_from_text` 捞不到。
   `evidence_words`（cards_watch 那条路）也不写 `data/evidence/.cards/<uid>.json` 台账。
   → 出卡时把 `spread.items` 的 uid 记进台账的 `reposters` 键（`evidence_words.py`、
   `evidence_buzz.py`、`card_fill._reposter_uids` 三处），且排在待补队列最前。
2. **判据只看 `u:`**：`cardid.missing()` 认的是资料卡（性别/粉丝），一个号有 `u:`
   没有 `p:`（领域）不算缺 → 永远不进队列。→ `card_fill._rep_domain_todo()` 另判 `p:`。
3. **只重算影响段**：`card_fill.render_only` 只换「曝光强度…一个人」那几段；
   「转发者画像」的领域表是出卡时印的 → 补完缓存卡上不变。
   → `card_fill._refresh_domains()` 用缓存在原地重画那一行（只动领域块、别动样本/团建表）；
   `evidence_words` 出卡前也按需补 12 个转发者的领域（与 `evidence_buzz._topup_domains` 同口径）。

判据：
- 卡片里**只印聚合数不印 uid** 的段（转发者、评论者、互动者…），出卡时必须把样本 uid
  写进台账（`reposters` / 对应键），否则事后任何 `fill` 都补不到这一批。
- 「补到了没」要能**在卡上看到**：判据改了必须真卡验证，且配 `tests/test_reposter_domains.py`
  钉住「有 u: 无 p: 也进队列」「重画只换领域块」「幂等」。
- 老卡（出卡时没记账）只能重出一次才拿得到样本 —— `fill --rebuild` 不会凭空知道那批号是谁。

## R57 连接词不是因果证据：抽因果句先证明「这句在说这件事」（2026-12-15）

**事故**：会宁 5.8 级地震卡的「他们在说为什么」印的是
「因为这边土地上的人，也在用力地活着。」—— 一句被 `因为` 连到上一句的抒情帖，
和震因无关。`src/causal.py::scan()` 只问句子有没有连接词，从不问它在不在说这件事。

判据：
1. **有词条名就先过滤行**：`ledger(rows, word=word)` 先过 `_rel_rows()` ——
   正文/标签含词条，或 `evidence.about.own_about(word, text)` 为真（R4 同一份判定）。
   word 为空不过滤（老调用与单测口径不变）。
2. **剔除了多少要记账**：`n_conn_dropped`（过滤前 scan 条数 − 过滤后条数）写进 ledger，
   `lines()` 在 0 条时印「不等于没人解释」，有条目时附「另有 N 条…已剔除不计」。
   删掉的句子不许无声无息（R2）。
3. **口语解释词要能被抽到**：`CONN` 加 `主要是|主要与|归因于|源于|主因|因素`；
   `R_CAUSE_TAIL` 加 `主要是|源于|归因于` 与 `主要与…有关[：:]` 分支（取「有关」后面那段）。
   不改这条时，会宁卡里真解释（「主要是当地多有老人」「主要与三个因素有关：…」）全被漏掉，
   卡上会从 1 条错句变成 0 条。
4. **已知误杀**：纯字面双字闸门会丢掉不共享词形的真解释（浙BA 卡的「胆囊息肉并非都要手术…」），
   所以印出剔除数、别把它读成「没人解释」。
5. 因果段在 `buzz.build()` 里算，旧卡不会自己变：零抓取刷新用
   `"$PY" -u -m scripts.causal_fill --day YYYYMMDD`（从卡尾快照重算、`--dry` 先看、
   `--audit` 对账；`scripts/causal_fill.py`）。`WF_FILL_FULL_REBUILD=1 … card_fill --rebuild`
   走 `scripts.evidence_buzz --word`，会按当前时间写卡（写到今天而不是原日目录），
   刷新旧日卡别用它；`--render-only` 只换影响段、更不碰因果段。

## R58 共享词形不是「同一件事」的证据：只算名字，不算泛词/类型词/纯数字（2026-12-15）

**事故**：20261215 的事件分组里「事件族【vivo S70】」下挂着
「会宁5.8级地震61遇难121伤」。`_link_ok` 的共享词形路吃的是全部双字片段：
泛词词条「发布会」靠「发布」「布会」连上 `vivo发布会` 与 `甘肃发布会为地震遇难者默哀`，
把 vivo 簇和地震簇焊成一个 60 条巨族；「地震」也把不同城市的地震并族，
纯数字「70」把 `vivo S70` 与 `花370万…` 连上。

判据：
1. 共享词形只认「名字」：`_bigram_set_content` = 双字片段去掉 `_GENERIC_FRAGS`
   （STOP/GENERIC/ROLE_NOUNS/ACTION_NOUNS + `lexicon.GENERIC` + `buckets.BUCKETS["民生"]`）
   与**纯数字**片段（`g.isdigit()`）。只丢纯数字：含数字的型号片段（`S7`）是名字的一部分。
2. 改词表/判据后必须跑 `scripts.eval_event_family --days 3 --min-posts 4` 看精确率/召回，
   数字写进 `docs/thresholds.md`（R5）；抓 `tests/test_eventfamily_graph.py` 的桥/数字/类型词用例。
3. 族行是出卡时预算的：改完跑 `scripts/family_fill --day YYYYMMDD` 刷旧卡，再
   `card.rebuild_index(YYYYMMDD)` 重出索引（与 R56 同一个「段不会自己变」的坑）。

## R59 没问过的号不算失败：截断掉的「未尝试」≠ 接口「没问到」（2026-12-15）

**事故**：跑 `mongo.sh fill --path "article/evidence/20261215/buzz/buzz-家长群里一句精神疾病致孩子被迫休学.md" --cap 40`，
输出突然多一行「补画像失败队列：31 个号待重试… · 已注销 1 个」。这 31 个不是这张卡的号，
是前一天 `孙颖莎夺冠` 那一趟（`--cap 0`，todo=91）留下的：`DP.verify` 处理了 91 个（`p:` 写 91 条），
`DG.harvest` 不传 cap 时默认 `cap=60` 静默截断，只问了前 60 个；`fill()` 又用
`[u for u in todo if u in still]` 当失败 → 31 个**从没交给接口**的号被写成 reason fallback
「资料卡没返回」，排到 1/3/7/30 天后。打印的又是全局队列，于是第二天的无关卡也被读成本次失败。

判据：
1. 失败只由「接口问过 + 仍缺」定义（`scripts/card_fill.py::_split_tried`）：
   `done / fail / untried` 三列；未尝试的不进失败队列、不增加 tries、不推后重试时间。
2. 调 `DG.harvest` / `DG.harvest_details` 必须显式传 `cap=len(todo)`（`fill()` 自己的
   `--cap` 已经在更早处截过 todo）—— 别让函数默认 `CAP=60` 再截一次。
3. 自证行把「这一趟：补上 / 问过没问到 / 未尝试」与「全程累计 —— 补画像失败队列：…」
   分开印；本次没有新增失败时写明「上面是历史累计队列（与这一趟无关）」（R2/R31）。
4. 历史脏数据：用 `PF.resolve` 清掉「从未尝试」的伪失败行；真实终态（账号已注销）保留。
5. 单测：`tests/test_card_fill_queue.py` 3 项（`_split_tried` 三分、`DG.harvest` 默认截断 vs
   显式 cap、`fill` 传 `cap=len(todo)` 且不 record 未尝试）。

## R60 软水军是「个人外观的大号跨号同稿」，不是「收钱 / 被组织」的证据（2026-12-15）

> 2026-12-15 起本判据已迁至 claim 卡（`src/claim_soft.py` + `scripts/claim_watch.py`），
> spam 卡不再判「软水军」；见 R62。以下为迁移前实现记录。

**事故**：12-14 的「1000 日元」故事有两个大号各发了一篇 381 字长文（4-gram Jaccard 0.94），
现有 spam 判据只认低粉号同稿（dup_low）和账号结构（连号段 / 批次 / 共转 / 同号复读），
这类「没有物理痕迹、账号外观像真人」的同稿被直接漏掉；更早 `judgeable` 还因 9 帖 9 号
说「样本太薄，判不了」。

判据：
1. 软水军判据放 `src/det_spam.py::_soft_groups`（`SOFT_MIN_CHARS=60 / SOFT_MIN_UIDS=2 /
   SOFT_MIN_FANS=10000 / SOFT_ORG_SHARE=0.50 / SOFT_VT_PERSON=(-1, 0, 220)`），
   账号外观 = `account_kind.kind_of(name)=="person"` + vt 白名单 + 粉丝（未知按个人大号）。
   粉丝门槛 / 认证白名单拿全库零分布定：只认粉丝 ≥10000 的 r5 命中 0（粉丝没采到的全漏）；
   + 未知也算的 r6 命中 7/301，才采用。
2. 判决词 / 信号 / code 必须同一处出：verdict 含「软水军（个人号跨号同稿长文）」、
   `signals=["soft"]`、`code_of → sync.soft`、`alarm_from_detail` 单信号报警；
   `subject.py` 的 `CRIT_LABEL` / `_judge_table` / 锚点 / 「同稿证据」标题同步，
   `mongo_schema.FIELD_DOC` 登记 `detail.soft.*`（否则卡上不显示，R32）。
3. 卡上必须印反证：「朋友互转、品牌合作稿、正常转载也会同形 —— 它没有证明收钱或受组织指挥。」
   文案写「个人号跨号同稿长文」，不写「水军已确认」。
4. 复用 `cohort._dup_text_groups(..., full=True)`，不另写查重；`full=True` 归集全部 uids
   （原来的 `uids` 只留前 10，大组会被截断）。
5. 判据改完跑 judge 口径的全库零分布（无跨月旧帖时 `fresh` + `split_noise` 后再 `_soft_groups`；
   跨月场景见 R61，须在 `fresh` 前算），数字写 `docs/thresholds.md`；跑 `tests._runner soft_spam spam cohort`
   与 `preflight --full`；旧 spam 行没有 `detail.soft` 的，用 `scripts.rejudge --day --topic --module spam --write`
   重判后 `scripts/evidence` 出卡才带「软水军」行（与 R56 同一个「段不会自己变」的坑）。

## R61 跨月同文要留旧帖：软水军在 fresh 前算，非热搜故事按需入口（2026-12-15）

> 2026-12-15 迁移后：软水军线索由 `src/claim_soft.py`（全量样本、不先 `fresh`）算，
> `scripts/story_scan.py` 只出 claim 卡；见 R62。以下为迁移前实现记录。

**事故**：`_judge_impl` 先 `fresh(rows)` 丢 >168h 旧帖，只留近窗；跨月同稿组被拆开，
`judge` 报「证据过期：最近的帖在 44 小时前（上限 168 小时），近窗内只 1 帖」。
另：12-14「1000 日元」故事的两条 381 字长文原文都没进 `monitor.posts` / `hot_posts`,
`hot_posts` 该话题只有 9 条短评 → `det_spam.judgeable` 直接判「样本太薄」，
软水军判据再好也看不到。

判据：
1. `_soft_groups(_all_rows)` 在 `fresh()` **之前**算；`sf.hit` 时 `rows` 保留全量原始样本，
   并跳过「样本不足 / 证据过期」两条早退（近窗只剩 1 帖也要判）。无跨月旧帖时结果与旧口径一致。
2. 跨月属性由 `cohort._dup_text_groups(full=True)` 每组给出 `oldest_ts / newest_ts / span_h /
   n_months / cross_month`（`times.pub_ts`、自然月按 CST、`cross_month = n_months >= 2`）；
   `det_spam._soft_groups` 汇总 `n_cross_month`；verdict 在 `n_cross_month > 0` 时写
   「软水军（个人号跨月同稿长文）」，判据表加「跨月 N 组」。字段进
   `scripts/mongo_schema.py` FIELD_DOC（`detail.soft.n_cross_month` / `groups[].*`）。
3. 非热搜故事入口 `scripts/story_scan.py`（只按需触发，不进常驻循环）：URL/mid →
   `status_show` 取全文（含 `retweeted_status` 链）→ 用正文派生 topic/关键词 →
   `client.search`（综合 + 实时）逐条补 `isLongText` 长文 → `db.add_posts` →
   `detect_all(["spam"])` 写 `spam.<day>` → 命中才调 `scripts.evidence` 出既有 subject 卡。
   不新增卡型（延续 R60）。
4. 文本用 `plain_text` 不用 HTML；`verified_type` / `followers` 缺失不写 0（`nums.to_int` +
   `_opt_int` 的语义，沿用 R7/R59）；`搜索` 返回的 `text` 是截断版，长文必须逐条 `status_show` 补全。
   卡面 dup 锚点证据表只留正文包含锚点片段（4-gram 覆盖率 ≥0.40）的帖，不再用
   `uid in uids or sim` 兜进该号所有旧帖（旧口径把 11 月旧帖印进同稿证据、跨度 646.3h）。
5. 单测 `tests/test_story_scan.py` 5 项 + `tests._runner story_scan soft_spam spam cohort`；
   判据改完跑 `preflight --full`；旧 spam 行要 `scripts.rejudge --day --topic --module spam --write`
   才带 `detail.soft.n_cross_month`。

## R62 软水军 / 谣言 / 早期谣言归 claim 卡：spam 只做硬信号，claim 三来源常驻（2026-12-15）

**事故**：把「软水军」当 spam 卡判决词，等于用「账号外观像个人 + 同稿」推断收钱/受组织；卡面
`subject` 的 §6 还硬编码「小批次」与依据表打架。用户决定：把软水军、谣言监测、早期谣言统一放到
**claim 卡**，并启动 claim 卡。

判据：
1. 判据唯一实现：软水军线索在 `src/claim_soft.py`（`soft_account` / `soft_groups`，复用
   `cohort._dup_text_groups(min_chars=60, full=True)`）；`src/det_spam.py` 不再有 `soft` 字段/信号/
   `sync.soft`/`judgeable` 放行；`src/evidence/subject.py` 不再有「软水军」行/同稿证据特判/反证行。
   **spam 卡只认同号复读、阵型、批次、共转等硬信号。**
2. claim 卡三来源统一出口 `scripts/claim_watch.py`：
   - soft：`build_soft(db, topic, rows=None, ...)`，verdict=`claim_soft`（词表「跨号同稿长文线索（非结论）」）；
     只陈述「同一篇 ≥60 字长文被 N 个个人外观账号发出（跨月）」，卡面写明朋友互转/品牌合作稿/正常转载
     也会同形，不是收钱或受组织指挥的证据。
   - rumor：从 `rumor.<day>` 的 `module=="rumor"` 行 `detail.clusters` 取 `表述扩散/需核查` 簇，
     verdict=`claim_rumor`（「说法扩散（未判真伪）」）；只描述扩散形态，不是事实核查结论。
   - early：从同集合的 `module=="early"` 行按 mid 去重取最高 `score`（默认 `score>=0.2`），
     verdict=`claim_early`（「早期线索（待核）」）；写明优先级不是概率、`无法对撞` 不等于假。
3. 卡面契约：三来源都用 `PL.raw("claim", subject, body, verdict=..., scale=..., mids=..., at=..., card_args=...)`
   并 `card.write(db=as_db(db), mids=...)`（禁止走 `PL.build`：会用 claim 自带渲染器覆盖正文）。
   正文必须包含 `## 0. 结论`、`## 2. 首发时序`、`## 8. 怎么复核` 与 `## 局限`
   （`scripts/card_verify.py::REQUIRED["claim"]`）；verdict 必须登记进 `src/evidence/verdicts.py`。
4. 启动：`scripts/cards_watch.py` 的 `claims` 分支默认 `CLAIM_WATCH_CARDS=1` 调
   `scripts.claim_watch --day <今天> --write --limit 4`（`=0` 才关）；每来源最多 `limit` 张。旧
   `CLAIM_EVENT_CARDS` / `CLAIM_CLUSTER_CARDS` 开关保留、默认关。
5. 非热搜入口 `scripts/story_scan.py` 改为只出 claim 卡：收集并入 `monitor.posts` 后调
   `claim_watch.build_soft`；`--no-write` 不写库不出卡；不再调用 spam 检测/evidence。
6. 验证：`tests/test_soft_spam.py`（12 项）与 `tests/test_story_scan.py`（5 项）通过；
   真跑 `python -u scripts/claim_watch.py --day 20261215 --write --limit 1` 出 3 张 claim 卡，
   `python -m scripts.card_verify <三张卡>` 0 问题；改完跑 `automated tests._runner` 全量、
   `bash scripts/preflight.sh --full`，并 `bash scripts/daemons.sh ensure --reload`。
7. 文档：阈值/迁移落点见 `docs/thresholds.md`「软水军线索」与「跨月同文指纹」；概念登记见
   `docs/concepts.md`；旧 `detail.soft` 的 `scripts/mongo_schema.py` FIELD_DOC 保留用于兼容旧行。
8. 对抗性（2026-12-15 补）：soft/rumor claim 卡的正文在 `## 0. 结论` 后必须带
   `## 0.5 对抗性对照：同题其他说法` 与 `## 0.6 能不能排除（还差什么）` 两段；
   `claim_watch.soft_body/rumor_body` 的 `context_rows` 由 `build_soft/build_rumor` 以
   `db.posts_of(topic, limit=100000, include_offtopic=True)` 取全量上下文（含 `topic_rel=False` 的质疑帖）；
   同题其他说法用 `claims.cluster` 对照，质疑/旧帖线索是关键词召回（不是立场判定）。
   单测 `tests/test_soft_spam.py::test_claim_soft_body_restores_adversarial_contrast`。

## R63 spam 卡自动发布到微博：锚点文本指纹去重、图片去辅助信息、publish_log 记 style=spam（2026-12-15）

**目标**：已报警的 spam 卡自动发微博（`scripts/spam_publish.py`），由常驻 `scripts/cards_watch.py`
在**报警卡刚写出时**立即触发（`SPAM_PUBLISH_CARDS=0` 关闭，默认开；紧接着补队列与
`scripts.evidence` 出卡两步；无每日 3 条/40 分钟闸门）。发布前先补画像
（`scripts.card_fill --path <卡> --cap 30`），然后清洗卡面并渲染图片。

规则：
1. **话题与判据**：正文格式固定为
   `#水军检测# #<议题># <结论>` + `判据(按spam的判断依据来):` 三行
   `① 连号段（同批注册）或跨号同稿`、`② ≥12 个低粉号共转同一批原帖（养号池）`、
   `③ 同一个号反复发同一段（推广号/内容农场）`，值逐条从 spam 卡 §2 判据表抓取；
   抓不到判据就不发。
2. **去重指纹**：用 `detail.anchor` 指向的原帖正文（`anchor.text`；缺失时按 `anchor.seed`
   查 `posts`/`hot_posts`，再退 `sample_mids` 前 3 条）去空白后做 SHA-1；同一
   `topic + fp` 只发一次，与日期无关。`publish_log` 查 `{style:"spam", topic, fp}`；
   兼容未带 `fp` 的旧记录。禁止只按 `day+topic` 或标题去重（同一议题会有多篇不同博文）。
3. **发布记录**：沿用 `scripts/post_slot.py::publish` 的 `upload_pic`+`create_post`；
   spam 侧按事件驱动触发（出卡即尝试，无 `post_slot.guard` 的 3 条/40 分钟限制；
   保留采集号健康分 ≥60 与登录态检查）。**必须用采集号发**（`antiban.AccountStore` 里
   `act=True` 且 `crawl=True` 的账号，`pick_account` 只在这类号里按健康分选）；
   `rec` 必须带 `style="spam"`、`fp`、`anchor_mid`、`topic`、`text_final`、`card`（png 路径）。
   `publish_log` 字段说明登记在 `scripts/mongo_schema.py`：`mid/text/at/style/fp/anchor_mid`。
   同一 topic 同一锚点指纹只发一次；新锚点/新卡片可再次发布。
4. **图片去辅助信息**：发给微博的图片由清洗后的 md 渲染（`scripts.md_image` 或 `article.sh mdimg`），
   删除：本版与上一版、卡片编号/补画像命令、样本口径/判定行数、消融/「有迹象」、这一段回答什么/
   别把…/口径提示、§5 怎么复核、§6 能证明什么不能证明什么、口径与局限、口径（定义 A…）、
   读完能做什么、快照哈希与 HTML 注释。保留结论、判据、批次证据、反证、反应样本、情绪结构、
   评论区实测与事实表。
5. **图片命名**：`article/_img/subject-<议题>-<fp[:8]>-spam.png`（`image_path(topic, fp)`），
   中间 md 放 `data/spam_publish/<day>/subject-<议题>-<fp[:8]>.md`。
6. **测试**：`tests/test_spam_publish.py` 覆盖清洗、三段判据抓取、正文格式、最新报警过滤、
   指纹归一化、图片命名、锚点回退与旧记录兼容；改完跑 `tests._runner spam_publish` 与
   `bash scripts/preflight.sh --full`，再 `bash scripts/daemons.sh ensure --reload`。
7. **并发去重**：`_publish_locked()` 在真正 `PS.publish` 前用 `data/spam_publish.lock`
   跨进程锁重新查 `_already_posted`，拿不到锁就跳过，绝不在 fill 前查一次就照发；
   2026-12-16 故宫双发事故是手动命令与常驻 daemon 并发通过检查后各发一条。
   检查与 `upload_pic`+`create_post`+写 `publish_log` 必须留在同一个锁内；锁外的
   fill/渲染可以做，真正发博这一段必须原子（锁等待 60 秒拿不到就跳过，不放弃去重）。

## R64 接口地址配置化：运行时代码不写 http(s)://，统一从 config/endpoints.yaml 读取（2026-12-20）

**目标**：站点、接口、登录入口、外部服务地址等不再散落在 `src/` 与 `scripts/`
的字符串里。唯一来源是 `config/endpoints.yaml`，统一读取入口是 `src/endpoints.py`
的 `E`（`E.base` / `E.api` / `E.paths` / `E.templates` / `E.login` / `E.external` /
`E.probe` / `E.schemes` / `E.weibo`；支持 `E.get("templates.detail_m", mid=...)` /
`E.fmt(...)`）。配置缺文件、缺 section、值不是非空字符串、路径不是 `/` 开头时
加载阶段直接抛错，不静默退回空串。

规则：
1. **运行时代码禁止 URL 字面量**：`src/` 与 `scripts/` 里参与运行的字符串常量、
   f-string 片段不得包含 `http://` 或 `https://`；需要 URL 时用
   `E.base.<host>` 加路径，或直接使用 `E.api.<name>` / `E.templates.<name>`。
   docstring、注释、测试与 `scripts/url_audit.py` 自身的正则模式不算运行时 URL。
2. **新增/修改地址先改配置**：新接口或新站点先加进 `config/endpoints.yaml` 的
   对应 section，再在代码里引用；不要在业务代码里临时拼 host。只迁移来源、不改
   URL 的实际值；`fetch_experts.py` 保留 `config/endpoints.yaml` 的
   `weibo.user_search`/`weibo.profile_info` 结构（测试断言依赖它）。
3. **审计与回归**：`"$PY" -u -m scripts.url_audit --check` 必须输出
   `URL 硬编码：0 个文件 / 0 行`。该步已接入 `scripts/preflight.sh` 的
   `[14] URL 硬编码（R64）`；`tests/test_endpoints.py` 验证配置加载、缺键报错、
   模板格式化与全仓库审计为 0。
4. **不要破坏既有接口**：迁移只替换 URL 来源。`WeiboClient._write` 仍接收
   `E.paths.*` 的相对路径；`Session` 的 `M_WEIBO`/`WEIBO_COM`/`PASSPORT` 保留为
   兼容常量但值来自 `E`；修改后至少跑 `tests._runner endpoints config_files`、
   `bash scripts/preflight.sh`，涉及常驻代码时 `bash scripts/daemons.sh ensure --reload`。

验证记录（2026-12-20）：`src/` 与 `scripts/` 的可执行 URL 字面量迁移前为
125 个文件 / 258 行，迁移后 `url_audit --check` 为 0 个文件 / 0 行；核心模块
导入检查通过，`compileall` 通过。

## R65 非热搜定时采集：白名单账号 + 监测词轮转 + Hashtag（2026-12-20）

**目标**：让不在热搜上的议题仍有固定样本面。新增独立常驻 `scripts/nonhot_watch.py`
（`WF_LANE=nonhot`，配额 0.05，monitor 0.19→0.17、hot 0.27→0.24，权重合计仍 1.00），
每 15 分钟轮转三类来源：账号池时间线（每轮 23 个，按最久未抓轮转）、6 个监测词（按 `topic_seen` 最久未抓优先）、
2 个 Hashtag（如 `#全女空间#`、`#卫生巾#`）；结果写入 `monitor.posts`，后续走与 monitor
相同的 `detect_all`、`add_detections`、`evidence_queue` 出卡流程。

**配置与数据来源**：`config/nonhot.yaml` 只放规则（周期、配额、每类上限、`max_age_h`、监测词、
Hashtag 目标），缺键/坏类型在加载时直接报错；**账号池的运行时唯一来源是 MongoDB
`monitor.nonhot_accounts`**（`src/nonhot_pool.py`，字段 `_id/uid/name/why/added_at/updated_at`）。
`config/nonhot_accounts.yaml` 只保留 23 个初始种子的首次导入用途，常驻进程不读它。
轮转状态存 `monitor.nonhot_seen`（键 `acct:<uid>` / `kw:<词>` / `tag:<议题>:<标签>`）。
不允许把账号、监测词或 Hashtag 列表写回 `scripts/nonhot_watch.py`。

**关注账号同步**：`scripts/nonhot_follows.py` 用采集号走 PC 接口
`weibo.com/ajax/friendships/friends`（`page` / `next_cursor` 翻页）拉真实关注
（m.weibo.cn 的 `231051_-_friends_-_{uid}` 是「推荐/好友」，不是「他的关注」，已弃用），
按 uid 去重写入 `monitor.nonhot_accounts`，`why=following:<采集号uid>`。已有种子号保留原
`why` 只更新 `name`；只清理同一 `following:<采集号uid>` 来源里已取关的条目，不碰其它来源。
`--dry` 只抓取并报告，不写数据库；`--no-prune` 保留取关条目。接口被隐藏/返回错误必须抛错，
不得当成「关注 0 人」。接口声明的 `total_number` 与可见用户数不一致（如 368 vs 321）时报告
`complete=False`，只写入实际返回的关注。

**实现约束**：
1. 复用 `scripts/monitor.py` 的 `_do_search`、`_client_of`、`load_accounts`、`detect_all`、
   `_is_alarm`、`keywords_of`；Hashtag 用 `E.api.m_container_get`，containerid
   `231522type=1&t=10&q=#<标签>#`，不新增硬编码 URL。
2. 账号时间线成功拉取才标记 seen；失败保留给下一轮；抓到的行按关键词匹配议题，
   未匹配议题的行 `topic=""`、仍走帖级检测（不丢样本）。
3. 监测词/账号帖的 `src` 分别记 `nonhot_word` / `nonhot_account`，Hashtag 记
   `nonhot_hashtag`；去重按 mid，不重复入已见帖。
4. 守护接入 `scripts/daemons.sh`：`start_nonhot`/status/stop/ensure/reload 全链路；
   日志 `data/daemons/nonhot.log`；`bash scripts/daemons.sh ensure --reload` 后应为「最新」。
5. 验证：`tests/test_nonhot_watch.py`（配置加载、坏配置、映射、轮转、seen、spam 降级）、
   `tests/test_nonhot_follows.py`（DB 同步、种子保留、只清理同源 following、YAML 迁移）
   与 `tests/test_ratelimit.py`（权重合计 1.00）通过；改完跑 `py_compile`、
   `bash scripts/preflight.sh --full`、`bash scripts/daemons.sh ensure --reload`。
6. 实跑记录（2026-12-20）：账号 1 个抓 10 帖、监测词 1 个抓 10 帖，均成功入库并进入检测；
   本轮无 alarm，属正常（报警需达到 spam/whistle 判据）。

## R66 热词说法线索（claim lead）：热榜词独立分诊，不冒充谣言结论（2026-12-21）

**目标**：热搜词里的具体说法（如「36岁文科状元被妈妈催婚」）不再因为未命中固定监测议题就
整条漏掉。新增只读库的 `scripts/hot_claim_watch.py` 与 `src/hot_claims.py`：
从 `hot_items`/`hot_posts`/`posts` 聚合同一热词及低相似邻近词的帖，产出**待核线索**
（纠正/否认/同名线索、身份组合分歧、事实字段分歧、严格/弱对抗性说法对），写
`article/evidence/<day>/claim/lead-*.md`（另写 `lead-coverage.md`）与
`monitor.hot_claim_leads`，并做全热词覆盖审计
（`monitor.hot_claim_runs` / `monitor.hot_claim_coverage`）。`lead` 只表示「值得人工核查」，
不是谣言或真假判定；不改变 `RUMOR_ALARM` 的停用状态，也不给热帖批量写 `posts.topic`。

**实现约束**：
1. **入口与配置**：常驻命令 `python -u -m scripts.hot_claim_watch --loop`，规则只在
   `config/hot_claim.yaml`（周期、回看窗口、每轮词数、最小帖/号数、最大样本/对数、是否写库、
   停止标记）；配置缺键/越界/坏类型在加载时抛错。默认 `interval_s=900`、`top=12`、
   `since_hours=24`，常驻不联网、不占 `WF_LANE`，因此不改 `src/ratelimit.py` 权重。
2. **身份消歧**：身份组合与字段分歧只处理 `is_identity_text` 命中的帖或纠正帖，避免普通
   新闻里的年份/省份差异制造假线索；热词邻居只能用低相似、非同名扩展词，避免无关人物串入。
3. **复用单一实现**：说法聚类与对抗对复用 `src/claims.py::cluster`、`src/rebut.py::pairs`/
   `pairs_loose`；时间统一用 `src/times.py`；链接用 `src/endpoints.py`，运行时代码不得写
   `http(s)://` 字面量（R64）。
4. **空结果可区分**：`status/lead/drop_reason` 必写（`no_posts/few_posts/few_uids/
   no_conflict_evidence`）；`hot_claim_watch` 每轮日志打印热词总数、选中数、lead/dropped
   原因计数、覆盖汇总；查询失败直接抛错并打印，不写成空覆盖。`--dry` 不落库不写报告。
5. **schema 与测试**：新集合 `hot_claim_leads/hot_claim_runs/hot_claim_coverage` 已在
   `scripts/mongo_schema.py` 登记字段；`tests/test_hot_claims.py` 覆盖身份语境/字段分歧/
   纠正/对抗对/覆盖率，`tests/test_hot_claim_watch.py` 覆盖配置校验、slug 与 claim 目录命名；
   `lead-*.md` 属于 claim 类待核线索而非正式证据卡，通用卡索引/体检/复核/日报必须通过
   `src/evidence/card.py::is_claim_lead_report` 排除，避免把没有 ev/rv/结论头的线索报告
   当正式卡统计。
6. **守护与验证**：`scripts/daemons.sh` 已接入 `hotclaim`（日志 `data/daemons/hotclaim.log`）；
   改完跑 `py_compile`、相关测试、`bash scripts/preflight.sh --full`、`smoke_cards`、
   清理临时 `_probe_*` 后提交，并执行 `bash scripts/daemons.sh ensure --reload`；常驻应显示
   「最新」。`hotclaim` 只做线索与覆盖，不替代 `claim_watch` 的正式 claim 卡，也不自动发布。

## R67 早期待核雷达（early_watch）：先看早期信号，不下结论（2026-12-21）

**目标**：`hot_claim_watch` 依赖热榜或已入库的纠正/对抗材料，通常只能在说法已经热起来之后
才出待核线索。新增只读库的 `scripts/early_watch.py`，从非热搜采集池中找「窗口内开始出现、
背景里少见、尚未进入热榜/监测词」的新词，只输出排序信号和人工核查入口。它不联网、不占
`WF_LANE`、不改 `RUMOR_ALARM`，也不把候选词写进 `posts.topic`。

**实现约束**：
1. **数据范围与基线**：只读 `monitor.posts` 中 `src` 为 `nonhot_account/nonhot_word/nonhot_hashtag`
   的帖（按 `fetched_at` 取窗口与背景，按 mid 去重保留最早抓取）；与 `monitor.watchwords`、
   `src.entities` 已知议题以及近 24h `hot_items/hot_posts` 词做排除。词候选用 `src.cand.candidates`
   的词性/命名实体过滤，复用 `src.entities.novel`，同批帖重叠 ≥80% 的词聚簇。不能把原始 n-gram
   当候选直接告警（实测满是「建造的体/部的星舰」碎片）。
2. **规则集中**：`config/early_watch.yaml` 管周期、窗口/背景、最小帖/号数、新颖度、最大样本/候选、
   `daily_k`、`alert_score_min`、`shadow|alert`、是否写库、停止标记；缺键/越界/坏类型加载即抛错。
   默认 `mode=shadow`（只写候选、不写报告），切 `alert` 才按每日名额写
   `article/evidence/<day>/claim/early-<term>.md` 和 `monitor.early_alerts`。
3. **分数不是概率**：`score = novelty × min(uids,20) × (1 + min(n,20)/20)`；日志必须打印窗口/
   背景帖数、词数/novel 数、过滤 `on_board/term_filter` 计数、簇数和最高分；每个未告警候选打印
   `shadow/below_threshold/already/cap` 原因。空窗口照实记为 0，不能伪装成“没有风险”。
   阈值与 24h 零分布/基线一起写进 `docs/thresholds.md`（R5）；改阈值先重跑基线。
4. **不抢 claim 的职责**：early 报告只说“早期待核线索、不是谣言判定”，不要求自动判真假；
   告警按代表词去重、每日最多 `daily_k` 条；报告的 `early-*.md` 与 `lead-*.md` 都通过
   `src/evidence/card.py::is_claim_lead_report` 排除在正式证据卡索引之外。与
   `hot_claim_watch`/正式 claim 的联动只记来源词与样本，不复制一套说法聚类。
5. **字段与测试**：新集合 `monitor.early_candidates`、`monitor.early_alerts`、`monitor.early_runs`
   在 `scripts/mongo_schema.py` 登记；`tests/test_early_watch.py` 覆盖配置校验、窗口去重、
   已监测/已上榜排除、shadow 写候选、每日名额与去重、报告措辞、claim/early 报告跳过卡索引。
6. **守护与回归**：`scripts/daemons.sh` 接入 `early`（日志 `data/daemons/early.log`，停止标记
   `data/.earlywatch_stop`）；改完跑 `py_compile`、相关测试、`bash scripts/preflight.sh --full`、
   `smoke_cards`、`url_audit --check`，提交后执行 `bash scripts/daemons.sh ensure --reload` 并确认
   `early` 状态「最新」。
7. **L2 核验与唯一 claim 卡**：`scripts/early_verify.py` 从候选样本抽一条具体断言（`claimspot`），
   用 `EarlyDetector/FactBase` 查本地事实，可选 `livefact.live_check`、`notes.fetch`、`websearch` 做
   现场/外部检索；按 `confirmed/refuted/conflicting/unverified/uncheckable` 给出证据状态，列出
   `verify_todo`、指称、查询式和“什么证据才够下什么结论”的门槛。**没查到==未获证据，不得写成
   谣言**；现场/外部失败写 `*_status=failed` 与错误原因，不能报成 0 条。人工
   `--verdict confirmed/refuted/conflicting` 必须带 `--evidence-url`，且人工结论覆盖 `auto_status`；
   不再输出 `early-verify-*.md`，统一写 `article/evidence/<day>/claim/claim-早期线索-*.md`，并把
   `report_path` 指向该卡；写 `monitor.early_verifications` 与 `early_candidates.verification`。
   `claim_watch.early_candidates` 只读 `early_verifications`，`build_early` 复用同一个卡构造器。
8. **检索证据与停止规则**：`src/websearch.py` 的 Bing/裁判文书站限定结果是证据线索，不自动下结论；
   查询式要用短主体 + 具体事件词/编号（不得把整句事件标题硬拼进查询），结果必须同时命中主体实体和
   本次事件词才算相关（泛词“发射/试飞”不能单独过关）；原始条数、过滤数、去重数写入卡片。查询计划要
   带官方站（案件加文书网），失败显式记录；卡片把相关外部线索与本地事实、现场检索分开列。完成第 4 节
   “什么证据才够下什么结论”的门槛检查后写出 `stop_reason` 并停止继续搜索；未获证据只能写“未获证据”，
   不得改写为已证伪或已排除。`early_verify` 按需运行、不常驻。外部结果的英文标题用非 LLM 翻译
   （MyMemory，失败用公开翻译端点兜底）生成 `title_zh`，翻译失败保留原题并记录状态；卡片中的结果
   必须写成 `[中文标题](<URL>)` 可点击链接，页面摘录同样带链接，不能让用户只能复制括号里的 URL。
9. **代表词精度与上下文过滤**：话题标签里的实体（`src.subject_extract` 去事件谓语后）必须参与候选；
   代表词按 `hashtag 命中数 > 词质量 > 账号数 > 帖数` 选，纯地名/泛词不能压过实体；若同簇样本的
   长实体话题标签已被 `hot_items` 收录（`DO._on_board`），该簇是在蹭已在榜事件，必须计入
   `dropped.on_board_context`，不得残留成“美国得克萨斯州”式表征。旧候选没有新选择字段时不得伪造；
   `early_verify` 把旧地名代表词标为已弃用、在卡面展示按断言主体修正后的核验主体，并保留旧词审计。
10. **历史标签与无未来泄漏回放**：`src/early_eval.py` 从 factlib、复盘案例、核验单汇入
    `monitor.early_labels`，保留 `outcome/label_at/source/source_url/claim_id` 等；`early_watch._hot_terms`
    必须限制 `ts <= asof`，`_known_terms(asof)` 只读 `first_seen <= asof` 的 watchword，窗口/背景
    读取按各自时间边界。回放只匹配区间内 `label_at`，计算提前/滞后命中、P@K、漏检和覆盖限制；
    未匹配标签不是自动误报，空窗/缺失覆盖不得包装成有效预测能力。
11. **断言级特征与语义**：`monitor.early_verifications.selection/features` 与候选 `verification`
    记录入选依据（代表词、窗口/背景、新颖度、排序分、词质量）和断言特征（谓词、核查分、可检验、
    样本/账号/证据计数），卡面明确“只是待核依据，不是谣言概率”；`is_rumor_verdict` 恒为 false。

## R68 早期风险预测研究线：先过数据门槛，再训练（2026-12-23）

1. **研究线与生产隔离**：`src/early_research.py` 只做标签、就绪度、盲审抽样/标注导入和预测时点快照；
   不输出生产谣言概率，不改 `early_watch` 候选、告警或 claim 卡，不读入 `early_verifications` 的生产
   结论当实时特征。研究写入只允许 `monitor.early_audit_samples`、`monitor.early_labels`、
   `monitor.early_research_snapshots`、`monitor.early_label_links`。
2. **标签本体**：正类只含 `refuted`/`misleading`，阴性只含 `confirmed`；`unverified`/
   `uncheckable` 及认不出的结论归 unknown，不能充当负例。每条标签保留可知时刻 `label_at`、
   `claim_id`、来源类型和来源链接；没有可知时刻的标签不进时间外回放。人工/盲审标签还须保留
   `annotator`，正/负/误导结论须提供 `source_url`；`mid` 可空，但进入快照前必须能解析到原帖。
3. **就绪门槛**：`config/early_research.yaml` 中的正类/阴性各 100、不同主体词 100、时间跨度 30 天、
   `label_at` 覆盖 100%、`claim_id` 覆盖 80%、来源链接覆盖 80%、盲审已标 200 是规划门槛，
   不是生产阈值；未通过时 `readiness` 必须报 `not_ready` 并列出阻塞项，不进入基线、不训练。
4. **盲审抽样**：随机抽样框是 `monitor.posts` 的完整抓取窗口，按 `SHA1(seed:mid)` 取前 n 并记录
   `frame_n`、`sample_n`、`selection_prob`、截断与丢弃；不得只挑可疑帖。抽样单位是帖，进入基线前
   须按断言归并并保留抽样权重。
5. **无未来泄漏**：prediction-time 快照的帖子、转发边、评论、用户画像和统计点均须满足事件时间与
   抓取时间 `<= as_of`；BSON 读回的 naive datetime 是 UTC，用 `_bson_ts`，不能按北京时间解释。
   不可见/未抓到返回 `unavailable` 并说明原因，不伪装成 0 条；计数截断、丢弃数和 `data_cut`
   必须写入输出。
6. **入口唯一**：就绪度、抽样/标注、快照只通过 `scripts/early_research.py` 调用；
   本地交互盲审只是 `scripts/label_early_research.py` 的前端，逐条写入
   `data/early_audit_labels.jsonl`，仍须经 `audit-label` 全量校验后入库；研究结论须带门槛与
   覆盖限制，禁止把便利样本上的命中包装成预测能力。`audit-label` 全量校验，有任一错误时不写
   任何标签/样本；`label_at` 缺省取导入时刻，不能伪装成历史时刻。人工/盲审标签的入库通过
   `config/early_labels.yaml` 的 `sources.stored` 进入就绪度和回放。规则说明见
   `docs/early_research.md`，研究门槛记录在 `docs/thresholds.md`。
7. **基线的输入边界**：只有 `readiness` 为 `ready_for_baseline` 时才能调用
   `src/early_baseline.py`；只使用二分类可判别标签，未核实/不可核查不计入正负例。每条样本必须有
   可解析的 mid（标签自带、`early_label_links` 的 accepted 链接或可解析 claim）；`at_ts` 取帖子
   首次抓取 `fetched_at`，且要求 `fetched_at < label_at`（否则视为标签泄漏并跳过）。特征只来自
   `snapshot_claim` 的 as-of 快照；标签的 `outcome/source_url/note/claim` 不得作为特征。跳过原因
   （no_mid、fetch_after_label 等）必须留下计数。
8. **基线的评估边界**：按预测时点排序做时间外切分；缺失值中位数、标准化、文本词表/IDF、
   TF-IDF 和 logistic 权重只能在训练侧拟合；必须报告样本量、正负例、切点和 AP/ROC-AUC/Brier/
   校准/P@K/Recall 等指标，并写明单一窗口、小测试集、缺失画像、来源覆盖等限制。替代时间切点与
   时间块 bootstrap 只是同一样本内的敏感性/区间，不能冒充独立复现或跨窗口外推。
   基线只证明流程可复现，不能据此上线或对外发布概率；单次切分结果不得包装成稳定能力。
   CLI 只通过 `scripts/early_baseline.py` 运行，输出只到 `data/`，不写生产集合、不改 claim 卡。
9. **事实库链接必须严格**：`src/early_link.py` 只处理 factlib 可判别标签，复用 `FactBase.check`
   的辟谣过滤与严格/软匹配区分；只有严格命中且 `pub_ts <= fetched_at < label_at` 才能接受，取
   最早抓取帖。软匹配只能列为待审候选，不得写入 accepted 或冒充 mid；`link-mids` 默认只预览，
   `--write` 只保存 accepted 到 `monitor.early_label_links`。严格链接为 0 时须如实报告 0，
   不得把 0 条包装成覆盖改善。
10. **雷达对照与区间口径**：`compare_early_watch` 按每个唯一 `at_ts` 以 as-of 方式回放
    `early_watch.discover`，用 cluster `mids` 对照样本；未覆盖记 0 并单列覆盖率、来源覆盖和
    top-k 的 TP/FP/Recall。候选分是排序分，不是校准概率，不计算 Brier；覆盖率过低（如 0）时
    不得判断雷达排序优劣。所有区间必须注明是固定模型、仅测试集、同窗口时间块 bootstrap。
11. **校准与弃权边界**：Platt 等校准参数只能在训练期内拟合（可用训练期时间向前交叉拟合分数），
    测试集只读评估，禁止把测试标签/结论用于拟合。阈值/预算筛选下的未选中样本记为弃权，报告
    覆盖率、precision/recall、漏报正类与 FP/TP；没有危害等级/核查工时/误报成本标注时
    `harm_measured=False`，不得声称已实现危害优先或最优资源配置。默认 `review_threshold`/
    `review_budget` 只是研究配置，不是生产阈值；只有独立时间/事件 holdout、校准与 shadow
    评审通过才讨论接入。
12. **可选危害/成本字段与代理 holdout**：`harm_level`（0-3）、`harm_weight`、`review_cost`
    只是研究标签的可选字段，不得由模型自动填写或伪造；`audit-label` 全量校验，非法字段整批拒绝。
    `harm_measured=True` 只在测试集全部正类都有正权重时成立，透明映射（默认 0/1/3/6）须在报告
    中标为研究假设，不是实测危害。成本预算曲线按风险排序贪心累计 `review_cost`，缺省成本必须
    明示。分组 holdout 只能按 `term/claim_id` 代理事件并验证无组交叠，不得称为人工事件级 holdout；
    时间窗 holdout 来自同一抓取窗口，不得称为独立窗口复现。

## R69 scripts/ 脚本使用计数：继承接口、内存聚合、批量原子写（2026-12-25）

1. **唯一集合与入口**：脚本使用次数只写 `monitor.script_usage`，`_id` 为规范化后的
   `scripts/<相对路径>`（必须是项目 `scripts/` 下的路径；Python 与 shell 脚本分别保留扩展名）。写入统一走
   `src/script_usage.py::ScriptUsageInterface` 或 `record_script_usage`，不要在业务脚本里直接
   拼 `$inc` 或另建计数集合。
2. **继承即用**：脚本类继承 `ScriptUsageInterface`，显式设置 `script_path` 或由 `scripts.*`
   模块名 / `__main__` 的 `argv[0]` 推导路径；调用 `MyScript.record_usage(n)` 记录任意非负整数
   使用数（`0` 为空操作；非整数/负数直接报错，不写库）。`n` 表示合并后的调用次数，不是一次
   请求必须逐条写库。
3. **高效与不阻塞业务**：计数先进入进程内线程安全缓冲；默认阈值为 64（环境变量
   `WF_USAGE_FLUSH_THRESHOLD` 可调）、显式 `flush=True` 或 atexit 时，用 `bulk_write` 批量
   `UpdateOne(upsert=True)` 写入：`$inc.count`、`$min.first_used_at`、`$max.last_used_at`、
   `$set.script/module/last_pid`。数据库连接必须懒建立，空缓冲不连库；写失败只能通过
   `safe.skip` 留痕，并把整批计数放回缓冲，不得向业务脚本抛异常或改变其结果。
4. **可测试性**：`record_script_usage/flush_usage/usage_count` 接受可注入的 pymongo Database
   或测试假库；测试禁止依赖真实 Mongo，必须覆盖批量聚合、阈值/显式 flush、失败回滚重试和
   非法计数。
5. **观测入口**：`scripts/script_usage.py top/get` 只读查询；CLI 自身也通过同一接口计数。
   批次阈值只是运行参数，不是质量阈值；登记在 `docs/thresholds.md`，字段说明登记在
   `scripts/mongo_schema.py`，不得让计数失败影响生产采集、判定或证据卡。
6. **全量入口覆盖**：`scripts/` 下任意 Python 入口无需逐个改写；根目录 `sitecustomize.py` 与
   `scripts/sitecustomize.py` 在 `scripts/env.sh` 导出根目录 `PYTHONPATH` 后自动安装 atexit 钩子，
   进程退出时识别 `-m scripts.*` 或 `scripts/*.py` 并补记一次。`scripts/` 下可执行 shell 包装器
   在 source `scripts/env.sh` 时由 `record_shell_entry` 补记调用者一次（`env.sh` 是环境库，自身不计数；
   同一 shell 进程重复 source 不重复计）；识别不到的入口、`-c`、普通
   `import`、`WF_USAGE_DISABLE=1` 不写计数；已被 `ScriptUsageInterface.record_usage` 显式记过的
   同一进程同一脚本不得再加 1。
7. **启动钩子隔离**：sitecustomize 只安装计数回调，不在启动阶段连接 Mongo；任何导入、识别或
   写库失败都不得阻断被统计脚本的启动/退出。入口计数以“进程启动的入口脚本”为单位，不把被 import
   的模块或其他进程的运行算到同一脚本上。
