# 返工复盘：为什么同一类错会反复犯（2026-11-28 ~ 11-29）

这份文档只回答一个问题：**哪些错是可以被机器挡住的，为什么之前没挡住。**
不写"下次注意"，因为"注意"已经失效过 5 次。

## 一、事实清点（两天内，按会话记录逐条数）

| 类 | 次数 | 典型实例 | 代价 |
|---|---|---|---|
| A 改错位置 | 5 | `str.replace(旧片段, 新, 1)` 打在改名保留的 `_render_legacy` 上，`render_case` 没变 → 卡照旧、测试照过 | 每次白改 1~2 轮 |
| B 异常被吞 | 8 | `card.py` 注册块里 `time.time()` 的 `NameError` 被 `except: pass` 吞 → 注册表整天空；`as_db` 的 import 没落进去 → 「锚点永远空」；`int("18.5万")` → 对账段静默消失 | 数据空洞，且日志说"正常" |
| C 字段/结构假设错 | ≥9 | `pics`（真字段 `pic_num`）、`words`（真字段 `word`）、`at`（真字段 `when`/`when_ts`）、`n_uids`（`_stat()` 里根本没有）、`c_media`（占比当计数→"媒体 200%"）、`burst.n_posts`（当号数用）、`Mark.text`（不存在）、`cluster` 返回 `posts` 不是 `rows`、`case.pick` 没有 `anchor_uids` | 每类都要重跑一次才发现 |
| D 时间语义 | 4 | 抓取时间 `ts` 当发布时间（首发时差 825 天）；UTC 存储未补时区（偏 8 小时，两次）；`bucket_at`（发帖）与转发 `at` 不在一条轴（同一分钟恒 0）；`when` 是秒级 float 却被当字符串 strptime | 数字错了但不报错 |
| E 同一产物两条构造路径 | 3 | 手跑 `evidence_buzz` 没传 `contrast` / 没带 `--layers --demog` / 两入口 `evidence_key` 相同互相覆盖 → 同一张卡两种内容 | 用户三次打回"这张卡还是不行" |
| F 单元/主键选错 | 5 | 词条当事件（济南医保时间线混进董明珠直播）；`topic` 字段只有 41% 可信；战役把"话题下 13 个说法"当"13 场同一门生意"；`repeater` 用整个 `text` 而不是 `own_text`；商品卡可得率 3.6% | 结论方向错，比 bug 更贵 |
| G 运维/环境 | 8 | `other` 车道 0.024 qps 饿死一次性任务；`.stop` 残留导致"进程停了"假象；`LOG_DIR` 写成 `LOGDIR`；URL 里 `%3D` 被 `%` 格式化；`article.sh` 重复 `shift`；heredoc 吞换行；`login:false` 被当成字段缺失；pidfile PID 复用 | 每次 20~40 分钟 |
| H 改了没重载 / 没验证就报完成 | ≥6 | 常驻跑旧代码是最频事故源；卡"生成成功"但整段为空也报完成 | 用户替我发现了 3 次 |

代码层面的量化（`grep` 实测）：`except Exception:` **406 处**，其中紧跟 `pass` 的 **77 处**；
`src/evidence/sources/*.py` 里 `def render*` **13 个**，其中 `subject.py` 一个文件里就有三套
（`_render_legacy` 799 行 / `render_case` 1341 行 / `render_ledger` 1645 行）；
时间字段引用 `when_ts` 10 处、`ts` **192 处** —— 两种语义混在一个词上。

## 二、共同根因（只有四条，其余都是症状）

**根因 1：同一个概念有多个实现，且没有"唯一出口"。**
`R4 概念一处实现` 只管了"口径函数"，没管"产物"。于是：同稿判据两套（骨架 vs 4-gram 包含率，
一个得 18 簇一个得 0 组）、卡有两种构造路径、渲染器三套、分母四把尺。
→ 只要有两条路径，就一定有一天天不一致，而且不一致的那天没人知道。

**根因 2：契约靠记忆，不靠机器。**
字段名、时间语义、单位（占比 vs 计数）、缺失值（-1 / 0 / None）全靠"我记得它是 `when_ts`"。
记忆失效的频率就是 C/D 两类的次数。而 `mongo_schema --check` 只检查**写进文档的字段有没有说明**，
不检查**代码里引用的字段存不存在**。

**根因 3：失败模式是"安静地给出错误结果"。**
`except: pass` + 默认值兜底 + 空列表当"没有数据"，三件套让"我坏了"长得像"这里没有"。
`R19` 只治了"观测设施与业务字符串耦合"，没治这个更普遍的模式。

**根因 4：验证只到 `exit 0`。**
命令跑通 ≠ 卡里有数。用户三次退回的卡，全部是"生成成功、某段为空"。

## 三、沉淀（可执行，不是口号）

### 3.1 新规则（已写入 `docs/rules.md` R20–R26）

| 编号 | 规则 |
|---|---|
| R20 | 改渲染器/长函数必须按**函数边界**替换，禁止 `str.replace(..., 1)` 首命中 → 工具 `scripts/patch_fn.py` |
| R21 | `except` 不许裸 `pass`：要么计数（`bad += 1` 并打日志），要么 `raise`；观测设施必须有"失败计数"字段 |
| R22 | 引用 mongo 字段前先确认它存在：新字段先进 `mongo_schema.py` 再写代码；时间字段只许用 `when_ts`（发布）/ `ts`（抓取）两个名字，且变量名带语义（`pub_ts` / `fetched_ts`） |
| R23 | 同一**产物**（卡、报表、台账）只许一个构造出口；两条路径必须共用同一个 `build()`，参数由入口统一给默认值 |
| R24 | "改完了"的定义 = `bash scripts/preflight.sh` 通过（语法 + 字段登记 + 卡内容 + 是否在跑旧代码），不是"命令 exit 0" |
| R25 | 卡片改动后必须看**内容断言**：小节在不在、表格填充率、有没有死链接 → 工具 `scripts/card_verify.py` |
| R26 | 新增独立脚本如果会触发全部常驻 stale，先说明"它们不 import 它"，再决定要不要 reload |

### 3.2 三个工具（已落地并验证）

- `scripts/patch_fn.py` —— 按函数边界打补丁。`patch(path, func, old, new)`：
  函数体里必须恰好命中 1 次，否则报错并列出"OLD 实际落在哪些函数里"。**专治 A 类。**
- `scripts/card_verify.py` —— 卡内容体检：①结构（各卡型必有小节）②密度（表格非空单元格 ≥35%）
  ③指向（`article/evidence/*.md` 链接必须存在）④明显坏数字（>1000 小时的首发时差）。
  负向测试过：故意做一张缺段 + 死链的卡，它报 2 条问题并 `exit 1`。**专治 E/H 类。**
- `scripts/preflight.sh` —— 出门检查：语法 → 字段登记 → 今日卡内容 → 是否在跑旧代码
  （`--full` 再加全量 961 项测试）。**这是 R24 的执行体。**

### 3.3 已经落地的"结构性"修法（不是工具，是去掉了犯错机会）

- 单位/字段：`_num()` 统一处理 `"18.5万"` 这类字符串粉丝数（`evidence_buzz.py`），
  `as_db()` 统一把 `MongoStore` 变成 database（不再各处 `db["x"]` 下标）。
- 时间：`load_posts` 里明确 `when → t_pub`，`ts` 只当抓取时间；`_ts_of()` 兼容 float 与 `when` 字符串。
- 产物：卡头自印「**本卡主键**」与「本版与上一版相比改了什么」（`card.diff_note`），
  读者不必 diff 两个文件。
- 判据：`alone` 不报警（repeater 单信号 → 「同号复读（单账号）」；batch 单信号 → 不 alarm），
  把"看起来可疑"和"能说出口的结论"分开。

## 三·补、2026-11-30 补齐的两条

- **H 类（改完没验证 / 没重载）→ `scripts/edit_guard.py`**
  `preflight.sh --full` 通过后记 `data/.preflight_stamp.json`（499 个文件的 mtime）；
  之后 `edit_guard --check` 直接回答「上次通过之后你又改了哪些文件」，有改动返回 1。
  **快速模式（不带 `--full`）不记戳** —— 它不含测试，只算体检，不能冒充「验证过」。
- **77 处裸 `except: pass` → `scripts/except_audit.py`**
  按「出过静默错误的模块优先」排了 11 个优先批模块（`src/evidence/{card,subject,pipeline}.py`、
  `src/evidence/sources/{buzz,claim,contrast}.py`、`scripts/{evidence_buzz,evidence_words,claim_card,case_card,cards_watch}.py`），
  这批已清零，`--check` 常驻 preflight 第 6 步。清掉的两处：
  - `src/evidence/card.py::rebuild_index` 的 `json.loads` 坏行原本静默跳过 → 复现表缺行
    看起来像「没有复现」；改成计数后打印「⚠ … 有 N 行无法解析」；
  - `scripts/cards_watch.py::main` 删 `.cards_stop` 失败 `pass` → 打印原因（删不掉会连环空退出）。
  全仓仍有 230 处（多为一次性 probe 脚本），按批次继续过。

## 四、还没做的（诚实清单）

1. **R23 只做到"提醒"**：卡的两条构造路径仍在（`scripts/evidence_buzz` 手跑 vs `evidence_words` 定时）。
   彻底解需要 `src/evidence/pipeline.py`（段注册表 + 唯一出口），半天工作量，等拍板。
2. **R22 没有检查器**：现在靠 preflight 的 `mongo_schema --check`（文档侧）。
   代码侧检查器（扫描 `db["x"].find({...})` 里的键是否在 schema 里）还没写。
3. **H 类没有自动化**：改完必须 reload 这件事仍靠巡检；`preflight` 只能提醒。
4. 少数 `except: pass` 是合理的（缓存不可写等），没有逐条 review，77 处里可能还有真隐患。

## 三·补二、2026-11-30 R23 收口：`Card(` 归零

### 做了什么

1. `pipeline` 扩到 13 个有渲染模块的卡型（原 12 + `heat`），另加 `RENDER_FN`
   映射（`render_chart` / `render_pool` / `render_reuse` / `render_comments` /
   `render_aliases` / `render_screenshot`）——「唯一出口」不等于「唯一函数名」。
2. 新增 `pipeline.raw(kind, subject, body, verdict, scale, mids, **kw)`：
   正文在脚本里拼的卡型（`dup` / `reg` / `tagstuff` / `uids` / `gen` / `matrix`）
   也走这里，`LEGACY_KINDS` 登记它们不参与 render 分发。
3. **18 处直接 `Card(...)` 全部改完**：`evidence.py`、`evidence_words.py`、
   `evidence_buzz.py`、`evidence_extra.py`、`evidence_other.py`、`case_card.py`、
   `domain_card.py`、`actor_card.py`、`cards_watch.py`、`monitor.py`（两处内联）、
   `heat.py`、`vet_dups.py`、`vet_regdays.py`、`tagstuff.py`（两处）、
   `spam_uids.py`、`generator_scan.py`、`matrix_scan.py`。
4. 护栏 `tests/test_card_single_exit.py`：AST 扫 `src/` + `scripts/`，除
   `pipeline.py` / `card.py` 外出现 `Card(` 就失败；另测两条出口都在、未登记卡型报错。
5. 冒烟：`buzz` / `subject` / `chart` / `comments` 四张真卡重生成成功。

### 顺带抓到的三个真问题

| 问题 | 表现 | 修法 |
|---|---|---|
| `int("103.4万")` | `actor` 卡直接 ValueError 崩 | 新建 `src/nums.py::to_int()`（万/亿/千/逗号），`evidence_buzz._num`、`actor.py`、`subject.py` 全部委托 |
| `preflight` 用大写的 `FAIL` | 第 7 步「✗ 19 个未声明键」之后仍打印「preflight 通过」 | `FAIL=1` → `fail=1`（变量名统一小写） |
| `heat` 加进 `KINDS` 后契约为空 | `render_contract` 报 19 个未声明键 | `EXTRA["heat"]` 登记并注明「来自 `heat.build()` 返体」 |

**教训（新增一条）**：护栏脚本自己也会犯「安静地给出错误结果」——`preflight`
从来没在断言失败时真的失败过，因为变量名大小写不匹配。凡「检查器」，必须先
用一次负向样本证明它会失败（`card_verify` 当时就是这么做的，`preflight` 漏了）。
