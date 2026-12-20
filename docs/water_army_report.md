# 水军监控技术报告（2026-11-30）

> 目的：把「现在到底在跑什么、用什么判、数据落在哪、卡片怎么生成」写清楚，供逐条挑错。
> 每节都给**文件:函数**，代码为准，本文只是索引。所有数字取自库内实测，不是设计值。

---

## 0. 一张图看懂数据流

```
微博（m.weibo.cn / s.weibo.com）
   │
   ├─ monitor.py            议题线：16 个议题的关键词搜索（每轮 6 个，按最久没判过轮换）
   │     └→ monitor.posts           帖（text / when / when_ts / uid / seed / topic / topic_rel）
   │           └→ 六个判据 detectors.py ─→ spam.<检测日> / whistle.<检测日> / rumor.<检测日>
   │
   ├─ hot_all.py            热搜线：拍榜（15 分钟） + 抓帖（5 分钟）
   │     ├→ monitor.hot_items       热搜榜快照（60 主榜 + 4 分类榜 ×30 = 179 条/张）
   │     └→ monitor.hot_posts       榜上词条的帖（word / dom_src / 各判据回写字段）
   │
   ├─ scavenge_domains.py   三域关键词直搜（6 小时一轮）→ monitor.hot_posts（dom_src="kw:…"）
   ├─ comment_probe.py      评论区抽样（10 分钟 3 帖）→ monitor.comments / monitor.comment_probe
   ├─ cascade_watch.py      热度采样（120 秒，8 帖）→ monitor.post_stats
   │
   └─ cards_watch.py        出卡调度 → article/evidence/<日>/*.md
        ├─ subject/案卷   来自 spam/whistle/rumor 的判定行（detail.alarm 为真才出）
        ├─ buzz          来自 hot_items 的候选词条 + 现抓搜索/转发链/主页
        ├─ claim         来自 posts+hot_posts 的说法簇 + 现抓转发链
        └─ 其余（heat/young/outcome/mature/domain/actor/ledger）
```

---

## 1. 水军监控：运行条件

### 1.1 入口与频率

| 项 | 值 | 代码 |
|---|---|---|
| 入口 | `scripts/monitor.py`（常驻，单进程） | `daemons.sh::start_monitor` |
| 轮间隔 | `--interval 60`（**轮末 sleep**，不是周期；一轮约 17 分钟） | `monitor.py:1827` `asyncio.wait_for(stop.wait(), timeout=args.interval)` |
| 每轮议题 | `TOPICS_PER_ROUND=6`，按「最久没判过」轮换；0 = 全跑 | `monitor.py:194` `pick_topics()` |
| 议题表 | 16 个：彩礼 / 全职妈妈 / 留学生 / 月经 / 宠物动保 / 打拳 / 同性恋 / GHG / 全女 / 激女 / 大女主 / 女权主义 / 卫生巾 / 隐形家务 / 生孩子警告 / 隐形弟弟 | `monitor.py:133` `DEFAULT_TOPICS` |
| 采集量 | 每议题每关键词 3 页（`--pages`），每页 15~20 条；`SEARCH_MIN_LIKES=100` **只作用于狗哨那一路** | `fetch_topic(..., min_likes=)` |
| 请求预算 | 全站 0.40 qps 跨进程令牌桶；monitor 车道权重 0.23（≈0.092 qps） | `src/ratelimit.py::WEIGHTS` |

### 1.2 判据的输入窗口（关键：不是「最近 400 条」）

```python
# src/detectors.py:516
class SpamDetector(BaseDetector):
    name = "spam"
    window_h = float(os.environ.get("SPAM_WINDOW_H", "168"))   # 7 天
```

`monitor.py:1112 window_of(d)` 按时间取窗口：

```python
if wh not in timed:
    timed[wh] = db.posts_of(topic, limit=100000, since=time.time() - wh * 3600.0)
```

`posts_of()` 默认只取相关帖（`topic_rel != False`），见 `src/mongo_store.py`。
→ 水军判据的样本是「**该议题 × 近 7 天**」，实测 300~1,800 帖/议题。

### 1.3 落库位置

| 库 | 集合 | 说明 |
|---|---|---|
| `spam` | `spam.<YYYYMMDD>` | 检测日一集合；`module="spam"`，跨帖行 `mid="__topic__<topic>"` |
| `monitor` | `posts` | 帖本体（判据输入） |
| `monitor` | `hot_posts` | 热搜词条的帖（**不进水军判据**，只进 buzz/claim/ledger） |
| 文件 | `data/vet/demog.json` | 主页核验缓存（性别/生日/属地/注册日/领域） |

`LINES`（`mongo_store.py:80`）决定模块落哪条线：`spam → spam`，`whistle/presup/irony/attitude/abstract → whistle`，`rumor/early → rumor`。

---

## 2. 水军判据：六个信号 + 一个总闸

### 2.1 六个信号（各自独立，`judge()` 里合取）

| # | 信号 | 它在找什么 | 函数 | 关键阈值 |
|---|---|---|---|---|
| 1 | **刷屏号**（repeater） | 同一个号反复发同一段**他自己写的话** | `det_spam.repeaters()` | `SELF_MIN_CHARS=15`、`MIN_SELF_OVERLAP=0.55`、`MAX_UID_SAMPLE=60` |
| 2 | **阵型**（formation） | 多个号在同一时间窗推同一组话题标签 | `det_spam._formations()` | 打分 ≥0.40 且 `unlabelled>=3` 才算硬 |
| 3 | **共转簇**（coordination） | 多号共转同一 seed 组成的图，标签传播找社区 | `det_spam.coordination()` | `MIN_CLUSTER=12`、`FANS_MEDIAN=50`、`MIN_SEEDS_PER_CLUSTER=2`、`MIN_SEEDS_FOR_VERDICT=5` |
| 4 | **跨帖号**（cross） | 低粉号出现在 ≥3 条不同原帖下 | `cross_signal()` | `MIN_CROSS_LOW=5`、`MIN_CROSS_SEEDS=3`、`MIN_CROSS_COUNT=2`、`MIN_CROSS_SHARE=0.10`（cross_low/低粉号数） |
| 5 | **批次**（batch） | 连号段（同批注册）+ 跨号同稿（5-gram 并查集） | `src/cohort.py::batch_scan/batch_signal` | `MIN_SEG=3`、`MIN_UIDS_FOR_COV=8`、`MIN_COVERAGE=0.20`、`BATCH_SPAN_MAX_H=6`、`_dup_text_groups(min_shared=3)` |
| 6 | **核验名单**（bots） | 主页核验出的自动化搬运号出现在窗口里 | `known_bot_share()` + `src/vetting.py` | `BOT_MIN_POSTS=8`、`BOT_SHARE_MIN=0.05`、`BOT_MIN_UIDS=8` |

### 2.2 总闸：`judge()` 的判定阶梯

`src/det_spam.py:684 judge(posts)`（节选，注释是原码里的）：

```python
best = max([f.score for f in fms] + [r.score for r in rps] + [0.0])
if   best >= 0.55: v = "疑似水军阵型"
elif best >= 0.30: v = "疑似协同投放"
else:              v = "痕迹很弱"

# 硬证据 vs 软信号（2026-11-23 定）：软信号单独出现不下结论
hard = bool(bt.get("hit") or bs.get("hit") or best >= 0.40)

if bt.get("hit") and v in ("无阵型", "痕迹很弱"):
    n_bt = len(bt.get("batch_uids") or [])
    v = ("自动化搬运矩阵" if (bt.get("hit_by") == "uid_segment" and n_bt >= 5) or bt.get("vet_hit")
         else "疑似批次投放")
if cl and hard and v in ("无阵型", "痕迹很弱"):
    v = "疑似协同转发"
if cross_signal(coord)[2] and v in ("无阵型", "痕迹很弱"):
    v = "疑似跨帖号协同" if (hard and not bt.get("hit")) else "无阵型（跨帖号=跟热点）"
if bs.get("hit") and v not in ("自动化搬运矩阵", "疑似批次投放"):
    v = "自动化账号搬运（背景）"
if v in ("疑似水军阵型", "疑似协同投放"):      # 单账号复读不是阵型（2026-11-27 用户纠正）
    if rps and not _fm and not cl and not bt.get("hit"):
        v = "同号复读（单账号）"
```

### 2.3 报警（不是「命中」）：`alarm_from_detail()`

`det_spam.py:413 alarm_from_detail(d)` —— 模块级纯函数，`Verdict.alarm` 委托它（R4 一处实现）：

```python
bots.hit → True
len(signals) >= 2 → True
formation.score >= 0.55 → True
cross 且 cross_low/low_n >= 0.15 → True
batch 且 hit_by == "uid_segment" → 仅当 cross_low>=3 或 dup_groups>=2
其余 → 回落 batch.vet_hit
```

**出卡只用 `alarm`**（`scripts/evidence.py:79` `rows = [r for r in rows if r["alarm"]]`）。

### 2.4 锚点：把「这一批号在转哪一条」

`det_spam._anchor_of(v)`：优先 `kind="seed"`（这批号共同转发的原帖），其次 `kind="text"`（同一个号反复发的那段）。
`tag_topic(v, topic, keywords)`：锚点正文/作者里**没有本议题关键词**时，判定改「同批号转发与本议题无关」且 `hit=False`、`detail.anchor_offtopic=True`。

---

## 3. 热搜：频率、广度、关键词

### 3.1 频率

| 任务 | 间隔 | 代码 |
|---|---|---|
| 拍榜（主榜 + 4 分类榜） | `HOT_SLEEP=900`（15 分钟），节流下限 `MIN_GAP=900`、落库下限 `MIN_STORE_GAP=840` | `daemons.sh::start_hot`、`hot_watch.py` |
| 抓帖（按榜上词条收帖） | `HOT_STREAM_EVERY=300`（5 分钟），每次 `--top 12` 个词 | `hot_all.py`、`hot_stream.py::_hot_words` |
| 三域关键词直搜 | `scavenge_domains` 6 小时一轮（电商 20 词 / 影视 9 / 游戏 8，每词 3 页） | `cards_watch --scavenge-every 21600` |

两者合并进 `scripts/hot_all.py`（一个进程两个节奏，2026-11-27 从 10 进程收到 9）。

### 3.2 广度（一次拍榜）

- 主榜：`containerid=106003type%3D25%26t%3D3%26disable_hot%3D1%26filter_type%3Drealtimehot`，60 条；
- 分类榜：`s.weibo.com/top/summary?cate=tech|life|sport|city`（桌面端 HTML），各 30 条；
- **实测一次快照 179 条**（60+30+30+30+29），全部共用一个 `ts`（否则一次快照被拆成五个时刻，踩过）。

拿不到的：小时榜 / 昨日 / 前日 / 周榜 / 男榜 / 女榜（`s.weibo.com` 静默回退成主榜；`weibo.com/ajax/statuses/hot_band` 返回 403）。

### 3.3 关键词从哪来

1. 热搜榜本身就是词条来源（`hot_items`）——`hot_stream` 取主榜优先、分类榜补位的前 12 个词；
2. 议题线另有 `TOPIC_KEYWORDS`（`monitor.py`）：如 月经→[月经, 月经羞耻]、打拳→[打拳, 拳师]、女权主义→[女权主义, 女权, 厌女, 父权制]；
3. 三域关键词表 `scripts/scavenge_domains.py::KEYWORDS`（电商带货：领券/好价/百亿补贴/任选3件/凑单/跨店满减/内部券…）。

### 3.4 落库

| 集合 | 粒度 | 关键字段 |
|---|---|---|
| `monitor.hot_items` | 每榜每条每次快照一行 | `word/rank/board/ts/items` |
| `monitor.hot_posts` | 词条下的帖 | `word/uid/name/text/when/when_ts/likes/reposts/comments/dom/dom_src/abstract_*` |

**坑（已修）**：三域行曾缺 `when_ts`（只有 `when` 字符串），下游一律读 `when_ts` → 「同一分钟齐发」恒 0；回填 1,759 行后才有真实读数。

---

## 4. spam 卡（议题案卷 / 议题台账）

### 4.1 出卡条件

```
cards_watch.py（每 900 秒一轮）
  └─ scripts.evidence --alarms --days 1 --module spam --prof N
       ├─ 读 spam.<今天> 的判定行，筛 detail.alarm == True        evidence.py:79
       ├─ 每个 (day, topic) 一条：evidence.build() → 拿 detail/锚点/样本
       ├─ evidence.render() 按有无锚点分流：
       │     有 anchor.seed 或 anchor.kind == "text" → render_case()（案卷）
       │     没有                                    → render_ledger()（台账）
       └─ Card("subject", ...).write()   ← 唯一出口在 pipeline.build()
```

实测（2026-11-29）：`spam.20261129` 51 行 / alarm 3 行 / 议题只有「留学生」→ 当天只出 1 张议题卡。

### 4.2 卡里的每一段对应哪份代码

| 段 | 内容 | 代码 |
|---|---|---|
| `## 0 这条链是什么` | 锚点原帖（作者 + 正文 + 链接）+「被这一批 N 个号转发」+ 自动嵌 §0.6 两拨人对照 | `subject.py::_anchor_gen_block` / `contrast.section` |
| `## 1 这一分钟发生了什么` | 齐发那一分钟（1 分钟窗口）逐条：时间/账号/uid/粉丝/赞/正文/链接 | `subject.py::render_case` + `c["anchor_posts"]` |
| 　`### 批次证据` | 六列可点表 | 同上 |
| 　`### 节奏` | 间隔中位与抖动（「每隔 60 秒一条 → 排队发，不是人在刷」） | `_gap_stats()` |
| `## 1.6 战役` | 按**同一个 seed** 分轮次（不是话题桶里的簇），逐日表 + 相邻重合 | `_campaign_of()` |
| `## 2 判断依据` | 六判据表（批次/ bots/跨帖号/共转簇/阵型/同号复读）+「有迹象 ≠ 报警」 | `_judge_table()` |
| `## 3 这些号是谁` | 文案模板（锚点内骨架簇）/ 战役 / 批次号画像（性别·粉丝档·属地·注册日·无头像·领域） | `_anchor_gen_block` / `_profiles_from_cache` / `_domain_rows` |
| `## 3.5 评论区` | 锚点帖的评论文本（有则列） | `evidence/sources/comments.py` |
| `## 4 反证` | 结构好也解释得通的三种情形 | `render_case` |
| `## 5 怎么复核` | 可直接跑的命令 | 同上 |
| `## 6 能证明什么/不能` | 边界 | 同上 |

---

## 5. buzz 卡（词条卡）

### 5.1 出卡条件

```
hot_items（近 N 小时）→ evidence_words.candidates() 打分
    分数 = 小号占比 / 零赞占比 / 打榜命中 / 同稿组数（三域另有保底名额）
  → 每轮 --limit 3（定时 words_watch 每 1800 秒；手跑 evidence_buzz）
  → 每词：现抓搜索 2~4 页（hot_probe.probe）+ 锚点链（diffusion.fetch_chain）
         + 转发者主页（people.verify）+ 评论（demand）
  → pipeline.build("buzz", data) → Card.write()
```

`--limit`、`--reg-budget`（注册日核验预算）都在 `scripts/words_watch.py:99-104`。

### 5.2 分段与实现

| 段 | 内容 | 代码 |
|---|---|---|
| `## 0 结论` / `## 0.5 侧重` | 判定 + 按领域选侧重（明星/商业 vs 社会/时政） | `buzz.render` + `_domain_of` |
| `## 0.6 两拨人并排` | 机构/媒体/认证 vs 其余，七行指标（由 pipeline 统一计算） | `pipeline._contrast_text` → `contrast.render` |
| `## 0.7 同一件事的案卷` | 案卷路径 + 锚点 + **对账表**（重合号数/链上最挤一分钟/最早 12 条跨度） | `_reconcile` + `_anchor_of` |
| `## 1.5 在推什么` | 主体与利益方（实体 + 认证类型） | `target_infer` 家族 |
| `## 2 首发时序（同一件事）` | events 骨架聚类后**最大簇**的时间线；其他说法单列且**不参与** | `src/events.py::cluster` |
| `## 2.5 扩散分层` | 按距原帖发布时长分四层（0~10 分钟 / 10~60 / 1~6 小时 / >6 小时）；**优先用锚点链的边** | `_spread_from_edges` |
| `## 2.6 转发者画像` | 性别/粉丝中位/<500 粉占比/**账号类型（带货号·股评号·饭圈号…）** | `audience` + `domains.lines` |
| `## 2.75 互动者画像` | 评论区号的性别/生日/属地 | `demog.summarize` |
| `## 2.7 钱味` | 评论区交易词/意愿指数 | `demand` |
| `## 2.8 触达三层` | 发帖层/转发层/评论层的人数与重合 | `audience.layers` |
| `## 3 打榜/控评信号` | 同标签栈、同分钟齐发 | `cohort.shill_scan` |
| `## 4 同稿` | 4-gram 包含率 ≥0.5 的号 | `cohort._dup_text_groups` |
| `## 5 复核与局限` | 命令 + 边界 | `buzz.render` |

### 5.3 样本口径（容易误读的地方）

- buzz 的样本是**现抓**的（每词 2~4 页 ≈ 30~80 条），不是库里全量；
- 「首发时差」有护栏：样本跨度 >7 天或差值 >7 天 → 印「不可用」；
- 与案卷的样本不同源，卡里明写「别指望数字对得上」，唯一共用的是锚点原帖。

---

## 6. claim 卡（说法扩散）

### 6.1 出卡条件

```
claim_card --days 1 --min-uids 8 --seeds 1 --pages 6 --demog 8 --comments 2
  ├─ 数据源：优先 hot_posts（word），没有该词则退回 posts（topic）
  ├─ claims.cluster(posts) 4-gram Jaccard ≥0.55 合并成「说法簇」，cid=sha1(rep[:120])[:12]
  ├─ 取账号数 ≥ min-uids 的簇，按帖数排序
  ├─ 种子 = 锚点（anchor.find）优先，其次簇内最热帖
  └─ diffusion.fetch_chain 抓转发链（≤200 转翻完，>200 分层抽样）
```

定时：`cards_watch --claims-every 7200`（2 小时）。

### 6.2 分段

| 段 | 内容 |
|---|---|
| `## 0 结论：谁在推` | 低粉占比（带 Wilson CI）、首发、放大器 |
| `## 0.0 同日分母` | 同一天所有说法簇的账号数中位（「号多」本身有多稀有） |
| `## 0.05 历史兑现率` | 同类卡近 90 天：多少张后来上热榜/转发增长 |
| `## 0.1 分母、抽样与不确定性` | 覆盖率、抽样方式、CI、首发区间 |
| `## 0.2 联合特征` | 低粉 × 新号 × 无头像 × 同质文本 |
| `## 0.25 两拨人并排` | 同 buzz §0.6（pipeline 统一算） |
| `## 1 说法与变体` | 说法的 N 个改写版本 |
| `## 1.5 说法轨迹` | 同一句话换词条/换天再次出现（buzz 做不到） |
| `## 2 首发时序` | 最早 10 条转发；链没取全时写「可及最早」 |
| `## 3 扩散分层` / `## 4 转发者` / `## 5 互动者` / `## 6 触达三层` | 同 buzz |
| `## 7 放大器与源头` | 单号贡献 >5% 增量的放大器 |
| `## 8 复核 + 局限` | 命令与边界 |

---

## 7. `abstract_hit` 复核：为什么还会检出广告

### 7.1 实测（近 7 天，`posts.abstract_hit=True` 共 72 条）

| 类型 | 条数 | 判断依据 |
|---|---|---|
| 其他（真整活） | 45 | 例：「我认识一个大姨，47 了，跳广场舞认识一个霸总，彩礼给了 99 万」 |
| 短文本 | 23 | 例：「我以为那个谁又发大女主文案了」（确实整活，但短） |
| **广告/带货** | **3** | 同一段京东/淘宝券文案（`拍下秒成立`、`𝟏𝟔.𝟗💰`、`网页链接`） |
| 纯标签/空壳 | 1 | 只有 `#体坛天霸离谱操作#` |

正文长度中位 47 字，带图 45.8%。

### 7.2 根因（三层，代码为准）

1. **词表通道没有「商业意图」这一维**：`src/abstract.py` 的 `LEZI/ABSTRACT` 词表是「乐子人/绷不住/离谱」这类**语气词**，券文案里的「不用凑单/拍下秒成立/抢」在词表里也有近似词，分数就能过 0.45。
2. **`PROMO` 折价只作用在「可吐槽度」上，不在命中判定上**：`src/material.py` 的推广折价是给排序用的，`abstract_hit` 本身不看它 → 广告能进 `abstract_hit`，只是在排序里被压下去。
3. **`MIN_LIKES=100` 只挡低赞**：券帖常有人「求链接」点赞到 200+，这条门槛对它们无效。

### 7.3 症状还是原因

- 用户的需求不是「把广告从 abstract 里抠掉」，而是「**我发出去的二创素材不能是把广告当奇葩**」。
- 所以更值得解决的是**出卡前的素材闸门**（`make_post` 已经有 `risky`/`promo` 两道，但它只看 `tags` 与关键词），而不是继续调 `abstract_hit` 阈值——阈值再调，广告与整活在词表层面仍然同构。
- 具体落点（建议）：`abstract_hit` 保留「形态」，新增 `ad_like=True` 标记（命中 `promo` 词 ≥2 且无「人」的主语/无引述），`material.score()` 遇到 `ad_like` 直接淘汰；同时把 `PROMO` 从「折价」升级成「一票否决」。

### 7.4 跨领域参照

- 内容审核里的「商业意图识别」与「有害内容识别」是两条独立模型（广告 ≠ 违规）；
- 推荐系统的「素材质量闸」通常用**白名单式规则**（有券码/有购买链接/有「链接」字样 → 直接不进内容池），而不是靠语义模型判断「够不够抽象」。

---

## 8. 已知缺口（诚实清单）

1. 水军判据**依然只能看见原帖层**：`posts` 里今天指向热搜的转发行是 0，评论区靠 `cprobe` 抽样（每 10 分钟 3 帖），覆盖率个位数。
2. spam 卡的「批次号画像」依赖 `data/vet/demog.json` 缓存（当前覆盖 1,500+ 号），新批次要现核（1.2 秒/号）。
3. buzz / claim 的样本是**现抓**的，与案卷不同源；对账只在锚点层做，没做到「同一份样本」。
4. `hot_posts` 的 `followers` 字段大量为 0（搜索页不带粉丝数），账号身份判据要靠主页核验补。
5. 三域（电商/影视/游戏）目前**报警 0**：域内零赞率 65~89%，单看零赞无效；组合判据（齐发≥4 且骨架≥4 且媒体<30%）在 224 个单元上全不报警，这是负结论，不是没跑。
6. `abstract_hit` 的广告污染见 §7，尚未落地 `ad_like`。
