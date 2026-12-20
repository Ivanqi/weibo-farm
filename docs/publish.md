# 二创发布线：点评 + 原帖截图

用户定的形式：**一条有观点的点评 + 一张原帖截图**，用养号号（`5619922226 三寸知息_十面洞心`）发，
每天 3 条，12:30 / 21:00 / 22:00。

## 为什么是「卡片图」而不是直接转原文

- 转发会带上原作者头像与昵称，等于把人挂出去二次围攻，容易吃投诉；截图是「引述」。
- 截图是我们自己排版的，可以隐去原帖的点赞/转发数，避免「给爆帖导流」的反向效果；
  也可以避免读者点进原帖后发现我们在断章取义 —— 图里只放正文。
- 一条微博的正文是 2000 字上限，但时间线上超过 3 行就被折叠；点评 + 图正好落在折叠线附近。

## 四段流水线（分开是为了能单独重跑）

| 段 | 在哪 | 失败原因 | 需要网络 |
|---|---|---|---|
| 选帖 | `scripts/make_post.py::candidates/rank` | 素材不合适 | 否 |
| 写点评 | `src/talk.py::generate` | 模型不合格/超时 | 是（DeepSeek） |
| 画卡片 | `src/cardimg.py::render` | 字体缺失/超长 | 否 |
| 发布 | `scripts/post_slot.py` | 登录态/风控/配额 | 是（微博） |

```bash
bash article.sh make              # 选一条 + 写点评 + 出图（不发）
bash article.sh make --dry        # 只看会选谁（零请求）
bash article.sh queue             # 队列（ready / posted）
bash article.sh post --dry        # 只看会发什么
bash article.sh post              # 真发（含闸门与抖动）
bash article.sh log               # 今天发了几条
```

## 选帖：四道硬过滤（每条都对应一次翻车）

1. **`text_truncated` 跳过** —— 正文被截断的帖，图里会出现「…全文」，读者一眼看出是半截截图。
2. **正文 < 40 字跳过** —— 接不住话，写出来只能复述。
3. **`tags` 含「推广/汇总」跳过** —— 第一次试跑就选到一条卫生巾推广贴：满是数字与产品名，
   `roast` 分虚高，但写出来是给广告做注解。
4. **高危词跳过**（词表在 `src/risktags.py`：司法 / 性·未成年·自伤 / 政治 / 挂人 / 缩写五类）
   —— 防封优先于流量。试跑时就选到一条把「JM 事件 + 举报」当素材的帖，直接剔掉。
   词表与结论词表（`evidence/verdicts.py`）分开：那边回答「这批号在干什么」，这边回答
   「贴上去会不会直接出事」。清单故意短——长清单会让人误以为「没命中就是安全」。

打分：`0.50*roast + 0.30*material + 0.20*freshness`。
`roast` 来自 `src/material.py`（绝对化/群体归因/双标/事实锚点 + 态度闸门），
`material` 是素材完整度（带图/带视频/正文够长，截断扣分），`freshness` 是
`1 - 发布龄/窗口`——三周前的热帖再翻出来，观众早忘光了。

去重：`talk_queue` 记录用过的 mid；另用 4-gram Jaccard ≥0.60 挡「同一段话换个号再发一遍」。

## 写点评：给的是手法，不是情绪

`src/talk.py` 的 `SYSTEM` 列了五种可复制的手法（顺着推演 / 排比递进 / 换算 / 反问 / 归谬），
因为用户给的样板（羽绒服 500 元那条）好笑在**结构**：把「按价格分级」的隐含前提推到荒谬处，
自己不下结论。few-shot 三条都标了 risk 与 risk_why。

`lint()` 是本地硬检查（不联网、可测试）：30~160 字、不含 @、不含链接、
不含 `BAD_PAT`（据说/网传/肯定…）、不含 `GROUP_PAT`（男人都/某地人…）、`#` 成对。
不合格就把上一版带上让模型改（`temperature` 从 1.0 降到 0.6），最多 3 次。

## 话题标签（每条 3 个）

`src/topictags.py`。微博一半的流量在话题页，纯文字只进粉丝时间线；但标签挂多了会被判蹭流量
（`tagstuff` 判据量的正是「帖均话题 ≥2.5 的是运营模板」），所以固定 3 个：**议题相关 + 领域 + 泛社会**。

- 原文自带的话题优先（读者已经在那个语境里）；
- 再按 `topic` 从 `TOPIC_TAGS` 取（女权主义 → 女性主义/性别平等/女性成长；彩礼 → 彩礼/婚恋观/婚姻…）；
- 还不够就用 `FALLBACK`（今日话题/社会观察/网友热议）。

话题只进**微博正文**，不进卡片图 —— 图是「原帖截图」，挂话题就露馅了。
拼接在 `make_post.build()` 里完成，落库字段 `text_final`（正文+标签）与 `tags`；
发布时 `post_slot` 优先用 `text_final`。

## 卡片图

`src/cardimg.py`：1080 宽、淡黄底（253,247,232）、黑字 40px、行高 1.62、
顶部是**默认头像 + 昵称 + 时间**（用户要求的「看起来像截图」），底部分隔线 + 「图源微博 · 原文截图 · 侵删」。
同一份文字生成的图是确定的（便于去重比对）。

## 发布闸门（`scripts/post_slot.py::guard`）

| 变量 | 默认 | 含义 |
|---|---|---|
| `PUBLISH_DAILY_MAX` | 3 | 每天最多 3 条 |
| `PUBLISH_MIN_GAP_S` | 2400 | 两条至少隔 40 分钟（21:00 与 22:00 靠抖动错开） |
| `PUBLISH_JITTER_S` | 600 | 到点后再等 0~600 秒随机 |
| `PUBLISH_MIN_HEALTH` | 60 | 账号健康分低于此不发 |

另外：`api_config` 的 `login` 必须为真（不真就扫码，而不是盲发）；连吃两次 403 直接收工。

**抖动是必须的**：整点 0 秒发布是最容易被识别的机器特征之一。定时任务只负责「到点唤起」，
真正的发布时刻由抖动决定。

## 发布链路的技术细节

1. 上传图：`https://m.weibo.cn/api/statuses/uploadPic`，multipart 字段 `pic`，
   必须带 `csrf_token` + `X-XSRF-TOKEN`（**`.m.weibo.cn` 域那一份**）+ `_sina_uid`，
   返回 `{"data":{"pic_id":"…"}}`。少了 token 会返回 `403 errno 100006 请求非法`——看着像封禁，其实只是缺 token。
2. 发博：`/api/statuses/update`，`content` + `picId`，`success_url` 指回 compose 页。
3. 回执：`publish_log` 存 `raw`（服务端原样回包，含 `pic_ids`），别只看 `ok:1`。

**已废弃的路子（别再试）**：`picupload.weibo.com/interface/pic_upload.php` 全参数组合返回
`ret=-8`；`upload.api.weibo.cn/2/upload*`、`/api/statuses/upload`、`weibo.com/ajax/statuses/upload` 全是 404。

## 定时

Windows 计划任务三个（每档一个任务，因为 `schtasks` 一条命令只能给一个时间）：

```
WeiboFarmPost-noon  12:30
WeiboFarmPost-night 21:00
WeiboFarmPost-late  22:00
```

动作都是 `bash -lc "cd /d/代码/talk/weibo-farm && bash article.sh post >> data/daemons/publish.log 2>&1"`。
查：`schtasks //Query //TN "WeiboFarmPost*" //FO LIST`。

## 效果回填

```bash
bash article.sh outcome           # 回填 24h 后的赞/评/转/涨粉，并出表
bash article.sh outcome --report  # 只看表
```

- 量什么：`reposts / comments / likes`（24h 累计）+ `fans_delta`（发布时在 `publish_log` 记了
  `fans_before`）+ `score = 赞 + 2×评 + 3×转`（转发的传播价值最高）。
- 阅读数拿不到（`m.weibo.cn` 不给），记 None 而不是 0（R7 缺失≠0）。
- 落在 `monitor.publish_outcomes`，`_id = post_mid`，重复回填幂等。

## 还没做的

- **复盘到「手法」这一层**：现在只按条记分，还没有「顺推 / 排比 / 换算」哪种手法的平均分对比
  （样本太少，一天 3 条，两周才 42 条）。
- **素材池预热**：现在是到点才现场生成，可以每档提前 30 分钟生成 2 条备选。
- **图片风格 A/B**：淡黄底 vs 纯白截图风。

## 小红书（2026-11-27 接入）

同一份素材投两个平台：微博发「点评 + 原帖图」，小红书要改口径——标题 ≤20 字、标签 5~10 个、
3:4 竖图（1080×1440）。

```bash
bash article.sh xhs-login            # 扫码登录（桥接浏览器，登录态留在 Chrome 里）
bash article.sh xhs --mid <mid>      # 生成图文包：article/xhs/<日期>/<mid>/
bash article.sh xhs-post --mid <mid> # 填进创作页（默认只填；加 --publish 才点发布）
```

### 三条踩出来的硬规矩

1. **不能用 CDP 塞文件**（`DOM.setFileInputFiles` / `cb upload`）：小红书的上传 input 被塞了
   文件后，页面会自己调起原生选择框，渲染进程整个卡死（实测三次：`Runtime.evaluate` 15 秒
   无响应、截图 `Internal error`、只能关标签页）。可行做法是在页面里造 `DataTransfer`：
   ```js
   const f = new File([bytes], "1.jpg", {type: "image/jpeg"});
   const dt = new DataTransfer(); dt.items.add(f);
   inp.files = dt.files; inp.dispatchEvent(new Event("change", {bubbles: true}));
   ```
2. **base64 不能挂在命令行参数上**（115KB 会触发 Windows `WinError 206 文件名或扩展名太长`），
   要分块塞进 `window.__b64`（每块 30KB）。
3. **发布按钮不在 DOM 的文本里**：全页 `textContent === '发布'` 找不到它（它只有图标 + 文字节点
   在自定义容器里），实测靠「底部 110px 内、背景是小红书红」这一条能稳定选中；兜底坐标是
   `(0.525 × 视口宽, 视口高 − 40)`。发布成功的判据是跳到 `/publish/success` 或出现「发布成功」。

### 内容口径

- 标题：`xhs.title_of()` 先剥开场连接词（按这逻辑/顺着这个思路），取第一分句；不足 8 字并第二分句。
- 正文：引子（四条随机）+ 点评 + 「原帖那句：…」60 字 + 「图源微博 · 侵删」+ 标签行。
- 封面（1.png）**必须用剥过 `#话题#` 的那一份文本**：微博话题和小红书标签是两套东西，
  露在封面上一眼就是搬运（第一版漏了，13:43 发出去那条封面底部还挂着三个微博话题）。
- 原帖图（2.png）复用 `cardimg.render()`，再补成 3:4；emoji 走 Segoe UI Emoji 回退，
  否则 `😂🆘` 全是豆腐块。

## 先审后发（2026-11-27 起）

规矩是用户定的：**12:30 前没有 `ok` 任何一条，当天就不发**。所以：

- `post_slot.pick()` 只发 `status=ready` **且带 `review_at`**（`bash article.sh ok <mid>` 写下的过审时间）**且创建于今天零点之后**的稿子；
- 没有就打印「→ 本档不发（没有过审的稿子）」直接退出，不做「自动挑一条发」的兜底；
- 草稿/ready 超过 3 天自动 `expired`（素材有时效，两周前那波舆情贴出去就是过气段子）；
- 旧版本兜底逻辑留下的、没有 `review_at` 的 ready，一律不算过审（11-26 那条 A 股 ready 就是这么被拦下的）。

日常操作：`bash article.sh draft -n 3`（11:40 计划任务自动跑）→ `bash article.sh queue` 过目 → `bash article.sh ok <mid>` / `drop <mid>`。

## markdown → 长图（`bash article.sh mdimg`）

`scripts/md_image.py`：把任意 markdown 渲染成淡黄底黑字长图，宽度固定 1080、高度自适应。

```bash
bash article.sh mdimg article/evidence/20261127/subject-彩礼-spam.md -o article/_img/x.png
python -m scripts.md_image x.md --width 900
```

支持的块：`#/##/###` 标题（字号 48/38/32）、段落（30，行高 1.72）、表格（26，按列坐标对齐、
表头底色、超列宽自动折行）、`>` 引用（左竖条）、`-`/`1.` 列表（悬挂缩进）、`---` 分隔线、行内 `**粗体**`。

三处踩过的坑（都在代码注释里）：①表格**不能用全角空格补位**，会差几个像素把右侧顶出画布 ——
改成算好列宽、按 x 坐标逐列画；②列宽要按表头实际像素定下限，否则「判据」「命中」被截成「判…」；
③微软雅黑没有 `⟨⟩`（证据卡里的占位符），会画成空框，`GLYPH_MAP` 统一换成 `〈〉`。

## spam 卡自动发布（2026-12-15 起）

`scripts/spam_publish.py` 读取当天 `spam.<day>` 里已报警的命中行（排除软水军线索、同批号转发
与本议题无关），取最新一条 spam 卡：

```bash
python -m scripts.spam_publish --day 20261215 --topic 留学生 --live
python -m scripts.spam_publish --day 20261215 --no-fill       # 只预演渲染图片与正文
```

流程：`card_fill --path <卡> --cap 30` 补画像 → 清洗卡面（去掉本版与上一版、卡片编号/补画像命令、
样本口径/判定行数、消融/「有迹象」、这一段回答什么/别把…/口径提示、§5 怎么复核、§6 能证明什么、
口径与局限、定义 A、读完能做什么、快照哈希）→ `scripts.md_image` 渲染
`article/_img/subject-<议题>-<fp[:8]>-spam.png` → `post_slot.publish` 上传图片并发微博。

- 正文：`#水军检测# #<议题># <结论>` + `判据(按spam的判断依据来):` 三条（连号段或跨号同稿、
  ≥12 个低粉号共转同一批原帖、同一个号反复发同一段）。
- 去重：锚点原帖正文去空白取 SHA-1，同一 `topic + fp` 只发一次；`publish_log` 记录
  `style="spam"`、`fp`、`anchor_mid`、`topic`、`card`、`post_mid`，后续复盘按 style 区分卡种。
- 触发：`cards_watch` 在 `drain_queue()` 补队列与 `scripts.evidence` 出卡两步**之后立即调用**
  （`SPAM_PUBLISH_CARDS=0` 关闭）；每次处理当日全部未发报警 spam 卡（`--limit` 默认 0=全部），
  不再走 `post_slot.guard` 的每日 3 条/40 分钟闸门；同一 topic+锚点指纹已发过会跳过，
  所以重复调用不会重复发博文。
  **发博账号只用采集号**（`act=True` 且 `crawl=True` 的账号，`spam_publish.pick_account` 在采集号里按健康分选），
  保留健康分 ≥60 与登录态检查。
