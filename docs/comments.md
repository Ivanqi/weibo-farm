# 评论区观测（cprobe）

## 为什么有这条线

2026-11-26 核出来的结构性事实：`monitor.comments` 只覆盖 **49 个 mid**，与当天热搜
**交集 0**。原因不是接口不行，而是评论**只在出卡那一下现抓**
（`src/evidence/sources/comments.py`），抓完算完就扔——库里没有底稿。

于是「小号的主战场在评论区和转发层」这句话，我们其实**从来没验过**：不是判据不行，
是没看过。这条线就是把「看过」变成常态。

## 做什么

`scripts/comment_probe.py`（常驻 `cprobe`，每 10 分钟一轮，每轮 3 帖，走 `other` 车道）：

1. 从 `monitor.hot_posts` 里挑**近 12 小时、评论 ≥50、6 小时内没抓过**的帖，按评论数降序；
2. 抓前排 **1 页**（20 条）评论——前排才是控评的位置，深翻页拿的是别人的对话；
3. 按 `(mid, cid)` 幂等 upsert 进 `monitor.comments`，字段与既有文档一致
   （`mid/cid/uid/name/text/likes/fans/at/fetched_at/topic`）；
4. 当场算控评形态，写 `monitor.comment_probe`（每 mid 一条）。

## 口径

| 项 | 口径 |
|---|---|
| `at` | **评论时间**（微博 `created_at`），不是我们抓的时刻 |
| `fetched_at` | 抓取时刻。两者分列（R6：观测时间与发生时间分开） |
| `fans` | 缺失记 0，同时在 `fans_unknown` 里单列条数（R7：缺失≠0） |
| 控评组 | 同一句（去表情/@/话题/URL/标点后 4-gram 相同或包含率 ≥0.8）+ **≥3 个不同 uid** + 时间跨度 ≤10 分钟 |
| 不算控评 | 两个号说同一句（可能是互关对话）、跨小时各说一遍（正常讨论）、「6」「哈哈哈」这类短句 |

## 看

```bash
bash mongo.sh cmt 20                # 最近 20 条观测
python -m scripts.comment_probe --show 5
bash scripts/sched.sh status        # cprobe 心跳：产出量 + 两次零产出就报异常
```

## 2026-11-26 23:40 「还没做的」四条里做了三条

| 条目 | 处置 | 落点 |
|---|---|---|
| 只在热搜帖上采 | 已加议题帖（`posts`），门槛逐级降 `50→20→8`、窗口 24h（`CP_TIER_MIN`/`CP_TOPIC_WINDOW_H`） | `_cands()` 第二段；`posts` 的发布时间字段是 **`when_ts`**（不是 `ts`），必须服务端筛，否则按评论数排序取前几十条全是老爆帖、进 Python 全被窗口滤掉 → **恒返回 0 候选** |
| 只抓 1 页 | 已经可调：`--pages N` 或 `CP_PAGES` | `main()` |
| 评论者画像没接 | 已接：每帖核 `--prof`（默认 6）个号，优先「控评组里的号 + 高赞号」，写 `profiles{n_prof, female_share, fans_median, default_avatar, ip_top, reg_day_top}` | `_profiles()` |
| 控评还没人工标签 | 留了通道，没标：`--mark <mid>=0\|1` 写 `label`，`--labels` 出 2×2 与精确率/召回 | `mark()` / `labels()` |

两个坑写在这里，别再踩：

1. **`Session.request()` 收的是 `referer=` / `extra_headers=`**，传 `headers=` 会 `TypeError`；错误被 `except` 吞掉时表现成「这批号没有主页」。
2. **`demog.profile()` 原来把失败也写进缓存**（`data/vet/demog.json`），于是后面每次调用都拿同一条失败 → 画像连续几轮 `n_prof=0`。已改成「只有 `ok` 才缓存」，并清掉 16 条失败条目。
3. cprobe 从 `WF_LANE=other`（0.024 qps，一个请求 ~40 秒）换到 `card` 车道，否则一轮 8 个请求要 5 分钟以上、`timeout 900` 常被切断。

## 还没做的

- **控评还没有人工标签**：`--mark`/`--labels` 通道已通，但一条都没标。没有标签就只报形态、不给定性（R5）。
- **画像只核 6 个号/帖**：够看「这批人的性别/属地是不是同一撮」，不够算「评论区的整体画像」。要算就得全量核，那是每帖 20 个请求。
- **没有基线**：目前不知道「正常帖」的 `zero_like_share`/`dup` 分布长什么样，所以「控评 0 组」只能说没看到模板句，不能说「没有控评」。

