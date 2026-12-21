# 常驻进程怎么管（为什么不是 supervisor）

## 现状：三层

| 层 | 做什么 | 在哪 |
|---|---|---|
| 1. 进程本身 | `nohup` 脱离会话跑，写 pidfile 到 `data/daemons/*.pid` | `scripts/daemons.sh start` |
| 2. 兜底拉起 | 幂等检查各常驻，缺的就补 | `scripts/daemons.sh ensure` |
| 3. 系统级定时 | **每 10 分钟**跑一次 `ensure`（等于 autorestart） | Windows 计划任务 `WeiboFarmDaemons` |

现有常驻：`monitor` / `nonhot_watch` / `cascade_watch` / `hot_watch` / `hot_stream` / `event_sweep` / `deep_threads`（以及 cards/words/policy/cprobe 等，以 `daemons.sh status` 为准）。

## 为什么不用 supervisor / systemd

这套代码跑在 Windows + Git Bash 上，`systemd` 不存在；`supervisord` 依赖 Python 2/3 的
daemon 化，在 Git Bash 下拿到的 PID 是 MSYS 的，跟 Windows 任务管理器里那个不是一回事
（踩过：`taskkill //PID <MSYS pid>` 杀不掉，必须用 `ps -ef` 第 5 列）。

所以选了「pidfile + 计划任务」这条最土的路线，理由是**可观测**：
`bash scripts/daemons.sh status` 一眼能看出谁在跑、跑的是不是最新代码、请求配额多少。

## 走过的三个坑（都在代码注释里）

1. **进程挂在 harness job 下**会被会话重启一起带走（2026-11-21 断过 8 小时 40 分）→ 改 `nohup`。
2. **`setsid` 在 Git Bash 里不存在** → 只能用 `nohup`，别改回去。
3. **`stop` 写停止文件、`start` 要清掉它**，否则新循环启动第一眼看到停止文件就退出
   （`restart hot` 之后表现为「刚启就停」）。

## 计划任务怎么注册（一次性，需管理员）

```bash
BASH="C:/Program Files/Git/bin/bash.exe"
schtasks //Create //TN "WeiboFarmDaemons" \
  //TR "\"$BASH\" -lc \"/d/代码/talk/weibo-farm/scripts/ensure_daemons.sh\"" \
  //SC MINUTE //MO 10 //F
schtasks //Query //TN "WeiboFarmDaemons" //FO LIST
```
powershell:admin 版本（**会弹黑窗**，见下节改用 VBS 启动器）
```bash
schtasks.exe --% /Create /TN "WeiboFarmDaemons" /TR "\"C:\Program Files\Git\bin\bash.exe\" -lc \"/d/代码/talk/weibo-farm/scripts/ensure_daemons.sh\"" /SC MINUTE /MO 10 /F
```

### 弹黑窗怎么办（2026-12-01）

`bash.exe` 是控制台程序，计划任务在交互会话里起它，Windows 就分配一个可见的控制台窗口；
`daemons.sh` 里每个 `nohup ... &` 再拉起一个常驻进程，于是**一次 ensure 连闪好几个黑窗**。

两条别踩的坑：

1. **`python x.py > /dev/null 2>&1 &` 不解决窗口问题** —— 它丢的是 stdout/stderr，
   窗口是 `CreateProcess` 时分配的控制台，跟输出流无关。
2. **而且会毁日志**：本仓库的常驻进程本来就各自重定向（`nohup "$PY" ... >> "$LOG" 2>&1`），
   在后面再追一个 `> /dev/null`，按 shell「后者胜」的规则会把日志覆盖掉
   （`cmd >> log 2>&1 > /dev/null` 时 stdout 进 /dev/null，只剩 stderr 进 log）。

**正确做法**：用 `scripts/ensure_daemons.vbs`（`WScript.Shell.Run(cmd, 0, False)`，0 = 隐藏窗口）：

```bash
schtasks.exe --% /Create /TN "WeiboFarmDaemons" /TR "wscript.exe //B //Nologo \"D:\代码\talk\weibo-farm\scripts\ensure_daemons.vbs\"" /SC MINUTE /MO 10 /F
```

日志一分不少：`ensure_daemons.sh` 把整段输出追加进 `data/daemons/supervisor.log`，
各常驻进程仍写自己的 `data/daemons/<名字>.log`。

**同日查出的隐藏原因**：`alive_patrol` 原来用 `kill -0` 判断，而 patrol 用 `DETACHED_PROCESS`
起、`kill -0` 看不见它 → 每 10 分钟都当它死了再起一个，实测堆到 **11 个 patrol 同时跑**，
每个都去重启常驻，窗口一茬接一茬。判断已改成 `tasklist //FI "PID eq <pid>"`（与哪个 shell 起无关）。

`ONLOGON` 触发器需要管理员权限（实测 `Access is denied`），所以开机自启目前靠
「登录后 10 分钟内第一次触发」兜住；要立刻生效就手动跑一次
`bash scripts/ensure_daemons.sh`。

## 什么时候该换 NSSM

现在的方案在「崩溃后最多 10 分钟才拉起」和「拿不到退出码」这两点上不如真 supervisor。
如果要满足下面任一条，就装 [NSSM](https://nssm.cc/) 把它注册成 Windows 服务：

- 要求崩溃后**秒级**重启；
- 要求开机未登录也跑（服务 vs 计划任务的交互式会话）；
- 要按退出码做不同处置。

NSSM 注册示例（每个常驻一个服务）：

```
nssm install WeiboMonitor "C:\Program Files\Git\bin\bash.exe" -lc "cd /d/代码/talk/weibo-farm && exec \"$PY\" -u scripts/monitor.py --interval 60 --pages 2"
nssm set WeiboMonitor AppStdout D:\代码\talk\weibo-farm\data\daemons\monitor.log
nssm set WeiboMonitor AppExit Default Restart
nssm start WeiboMonitor
```

注意 `$PY` 是 `scripts/env.sh` 里定义的，NSSM 里要写绝对路径
（`C:/Users/dell/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe`）。

---

## 词条卡常驻（words）——2026-11-26

「热点覆盖」这件事从 `cards_watch` 里独立出来，单独一个进程。

| 项 | 值 |
|---|---|
| 入口 | `scripts/words_watch.py`（每轮 fork 一次 `scripts.evidence_words`） |
| 参数 | `--hours 12 --limit 3 --reg --reg-budget 12`，单轮 `timeout 1700` |
| 周期 | 一轮跑完睡 **1800 秒**（实测一轮 4~7 分钟，受 card 车道 0.10 qps 限速） |
| 日志 | `data/daemons/words.log`（每轮：候选词 → 每个词的帖数/小号/大V/零赞/打榜/同稿 → 出卡数 → 耗时） |
| 心跳 | `monitor.heartbeat` 的 `words`，`items_out` = 本轮出卡数；`bash mongo.sh sched` 可见 |
| 停止 | `bash scripts/daemons.sh stop words`（杀 python + 留 `.words_stop` 兜底） |

**为什么单独一个进程**：议题卡跟报警走（15 分钟一轮、几十秒出完），词条卡要抓 3 个词的
转发链/评论/主页（40~80 请求一个词）。放同一个循环里，词条卡那 15 分钟会把议题卡顶成
30 分钟一轮；而且 card 车道是一个桶，两边同时跑时 20 个令牌要等 811 秒（实测）。

**日志只写一份**：`_setup_log()` 在 `sys.stdout.isatty()` 为真时才加 StreamHandler——
常驻模式下 bash 已把 stdout 重定向到同一个文件，再加一个 handler 每行会出现两遍
（2026-11-26 首跑踩到）。

**它不做什么**：不判协同（那是 `matrix_scan` 与 `det_spam` 的事），只负责「哪些热搜词值得看、
帖子结构长什么样」，出的是 `buzz-*.md` 卡片，结论只有三档：粉丝团控评／商业投放迹象／未发现协同。

## 非热搜采集常驻（nonhot）——2026-12-20

| 项 | 值 |
|---|---|
| 入口 | `scripts/nonhot_watch.py`（`WF_LANE=nonhot`） |
| 配置 | `config/nonhot.yaml`（周期/上限/监测词/Hashtag 目标）；账号池运行时唯一来源是 MongoDB `monitor.nonhot_accounts`（`config/nonhot_accounts.yaml` 只留 23 个初始种子供首次导入） |
| 来源 | DB 账号池时间线（当前 342 个，每轮 23 个按最久未抓轮转）、6 个监测词、2 个 Hashtag |
| 周期 | 每轮跑完睡 `interval_s=900` 秒；单轮请求约 31 次，车道配额 0.05（实测不会把 monitor 顶掉） |
| 落库 | `monitor.posts`（`src=nonhot_account/nonhot_word/nonhot_hashtag`），状态在 `monitor.nonhot_seen`；随后走同一套检测与 `evidence_queue` |
| 日志 | `data/daemons/nonhot.log`（每轮来源成功数、新帖、检测命中、报警登记） |
| 停止 | `bash scripts/daemons.sh stop nonhot`（或 `stop all`） |

**为什么单独一个进程**：非热搜采集不需要赶热搜节奏，但需要稳定轮转账号/监测词/Hashtag；
独立车道（0.05）与独立周期可以观测是否断流，也不会改 monitor 的议题轮转节奏。监测词和
Hashtag 规则改 `config/nonhot.yaml`；账号池直接写 MongoDB（采集号关注用
`scripts/nonhot_follows.py` 同步，`why=following:<采集号uid>`）。`tests/test_nonhot_watch.py`
与 `scripts/nonhot_watch.py --once --dry` 可先预演。

## 热词说法线索常驻（hotclaim）——2026-12-21

| 项 | 值 |
|---|---|
| 入口 | `scripts/hot_claim_watch.py --loop`（只读库，不发网络请求，不占 `WF_LANE`） |
| 配置 | `config/hot_claim.yaml`（周期/回看窗口/每轮词数/最小帖号数/最大样本/是否写库/停止标记） |
| 做什么 | 从 `hot_items` + `hot_posts` + `posts` 找热词及低相似邻近词的纠正帖、身份组合分歧、事实字段分歧、对抗性说法对；输出待核线索卡与全热词覆盖审计 |
| 周期 | 默认 `interval_s=900`，每轮最多 12 个热词、回看 24 小时 |
| 落库/落盘 | `monitor.hot_claim_leads`（每词一条，含 dropped）、`monitor.hot_claim_runs`（每轮统计）、`monitor.hot_claim_coverage`（每词覆盖行）；报告 `article/evidence/<day>/claim/lead-<热词>.md` 与 `lead-coverage.md`（`lead-*.md` 不算正式证据卡，通用卡索引/体检会跳过） |
| 日志 | `data/daemons/hotclaim.log`（选词、lead/dropped 原因计数、覆盖汇总） |
| 停止 | `bash scripts/daemons.sh stop hotclaim`（或 `stop all`） |

**边界**：`lead` 只表示「值得人工核查」，不是谣言结论；不改 `RUMOR_ALARM`，不把热帖批量写进
`monitor.posts.topic`。覆盖审计会明确区分 `no_hot_posts / uncovered / covered / claim_lead`，
不能把查询失败写成 0 覆盖。先预演：`"$PY" -u -m scripts.hot_claim_watch --dry --word "36岁文科状元被妈妈催婚"`。

## 早期待核雷达常驻（early）——2026-12-21

| 项 | 值 |
|---|---|
| 入口 | `scripts/early_watch.py --loop`（只读库，不发网络请求，不占 `WF_LANE`） |
| 配置 | `config/early_watch.yaml`（周期/窗口/背景/最小帖号数/新颖度/每日名额/告警阈值/shadow|alert/停止标记） |
| 做什么 | 从 `monitor.posts` 的非热搜来源找窗口内新出现、背景里少见、尚未上榜/未监测的词；词性候选 + 话题标签主体 + 词质量选代表 + `entities.novel` + 共同帖聚类，过滤已上榜长实体的上下文簇，窗口/背景/热榜/watchwords 只读到本轮 `asof`，输出早期待核信号 |
| 周期 | 默认 `interval_s=300`（5 分钟一轮）、窗口 1h、背景 6h |
| 落库/落盘 | `monitor.early_candidates`（每词一条）、`monitor.early_alerts`（已告警词）、`monitor.early_runs`（每轮统计）；`alert` 模式才写 `article/evidence/<day>/claim/early-*.md`；`shadow` 默认只写候选 |
| 日志 | `data/daemons/early.log`（窗口/背景帖数、on_board/term/context 过滤、簇分数、shadow/below_threshold/already/cap） |
| 停止 | `bash scripts/daemons.sh stop early`（或 `stop all`） |

**边界**：early 只表示「最近有人在非热搜源里开始提到」，不是谣言判定、也不代表已扩散。分数是
排序信号不是概率；`shadow` 模式用于先积累候选，确定阈值后再切 `alert`。先预演：
`"$PY" -u -m scripts.early_watch --dry`；手动告警：
`"$PY" -u -m scripts.early_watch --day 20261221 --mode alert --write`。它不替代
`hot_claim_watch` 的晚期待核线索和正式 claim 卡；`early-*.md` 与 `lead-*.md` 均不算正式证据卡。
按需核验用 `scripts/early_verify.py`（不常驻、不占 `WF_LANE`）：它抽具体断言、查事实/辟谣/附注，可选
Bing/裁判文书站限定检索，更新 `monitor.early_verifications`（含 `selection/features`）与
`early_candidates.verification`，并统一写 `article/evidence/<day>/claim/claim-早期线索-*.md`
（`claim_watch` 复用同一卡构造器）。卡面把旧地名代表词显示为“已弃用”并给出按断言主体修正后的核验主体；
入选依据与断言级特征只作待核依据，不是谣言概率。`--live`/`--notes`/`--web` 才会发外部请求，搜索结果
只作为证据线索，不能自动下谣言结论。历史标签和回放分别是 `scripts/early_labels.py`、`scripts/early_backtest.py`。
