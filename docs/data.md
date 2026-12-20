# `data/` 目录说明

总计 **6.2 GB**，其中约 **6.1 GB 是 2026-11-06 ~ 11-13 那批早期探索的产物**（一次性采集/实验数据 + 1.3 GB 的 Kuzu 图库文件），
真正被当前常驻链路（monitor / cascade_watch / hot_watch / hot_stream / 证据卡 / 标注）读写的大约 **20 MB**。

判别方法：看**最后更新时间**。11-16 之后还在变的目录属于现行链路；停在 11-06~11-13 的是历史包袱。

---

## 一、运维状态与凭证（当前链路直接依赖）

| 路径 | 大小 | 是什么 |
|---|---|---|
| `accounts.json` | 6 KB | 账号池：cookie、指纹、档位、健康分、配额计数。`src/antiban.py::AccountStore` 读写 |
| `last_cookies.json` | 1 KB | 最近一次登录拿到的 cookie 快照（扫码后落盘） |
| `qr_login.png` | 5 KB | `login-qr` 生成的二维码图；扫过一次就过期 |
| `qrid.json` / `qrid.txt` | <1 KB | 二维码 id（轮询扫码状态用） |
| `.ratelimit.json` / `.ratelimit.lock` | <1 KB | 跨进程请求配额状态与锁（`src/ratelimit.py`）。**别手动删**，删了等于所有人重新蓄满令牌 |
| `.crawl.lock` | 16 B | 采集互斥锁（同一时刻只允许一个抓取者） |
| `.safe_skips.jsonl` | < 4 MB | `src/safe.py::skip()` 的跨进程台账：每次「这里跳过一条」追加一行 `{t,k,e}`，超 4MB 轮转成 `.1`。日报用 `file_lines()` 汇总近 7 天，`gc(30)` 清 30 天前。**只增不改**，别手动编辑 |
| `daemons/` | 3.9 MB | 三个以上常驻进程的日志 + pidfile：`monitor.log`、`cascade.log`、`hot.log`、`hot_stream.log`，以及 `*.pid` |
| `hot_runs.log` / `mon_runs.log` | 80 KB | 热搜快照每拍一行（含 pid/ppid/条数）、早期 monitor 轮次记录 |
| `commented.jsonl` | 4 KB | 养号发过的评论台账（mid、文案、博主、时间、链接）——查重用 |
| `credit.jsonl` | 136 B | 阳光信用检查点（2026-11-19 02:55 记的 420） |
| `fill_comments.log` / `backfill_1211.log` | 20 KB | 补评论脚本、粉丝数回填的跑批日志 |

## 二、当前检测线的产物（活跃）

| 路径 | 大小 | 是什么 |
|---|---|---|
| `evidence/<YYYYMMDD>/` | 124 KB | **证据卡**（`src/evidence/`）：`spam-彩礼.md`、`buzz-成毅.md`、`chart-榜单进场.md`… + `index.md` 索引；卡片头带快照哈希 |
| `gallery/` | 28 KB | 搬运号图鉴（`scripts/bot_gallery.py`）：149 个 media_bot 按发帖节奏分三档 |
| `probe/` | 60 KB | 词条探测底稿（`scripts/hot_probe.py`）：账号档位、标签栈、首发时序、同稿分组 |
| `near_miss/` | 24 KB | 批次判据的「差一点」清单：`review.tsv`（待人工填 1/0）、`variants.jsonl`（三套门槛并排） |
| `vet/` | 300 KB | 账号核验缓存 `users.json`：uid → 粉丝/微博数/发帖间隔中位/档位（media_bot / media / suspect / normal） |
| `labels/` | 5.3 MB | 人工标注队列与 LLM 缓存：`posts.jsonl`、`llm_cache_v*.jsonl`、`archive/` |
| `abstract/` | 3.9 MB | 抽象度线的标注资产：`labels.jsonl`（伪标签）、`tasks.tsv`/`val_labels.jsonl`（校验集）、`human_negatives.jsonl`（人工否定 48 条） |
| `whistle/` | 604 KB | 狗哨线早期的按议题样本（`彩礼.jsonl`、`留学生.jsonl`…），检测器本身已不读它 |
| `rumor/` | 20 KB | 谣言簇标注（`tasks_clusters.tsv`、`gold_clusters.jsonl`） |
| `_scratch/` | 60 KB | 临时件：`real_comments.json`（100 条真实评论，用来定评论文体）等 |

## 三、早期探索产物（历史包袱，约 5.5 GB）

这些是 11-06 ~ 11-13 做「水军识别 / 谣言判定 / 图分析 / 标注」时的中间数据。
现在**没有任何常驻进程读写它们**，只有对应的历史脚本（`scripts/collect_*.py`、`scripts/probe_*.py`）会用到。

| 路径 | 大小 | 是什么 |
|---|---|---|
| `botset/` | **2.2 GB** | Cresci 水军数据集（意大利政客 bots）+ 我们自己的对照集；`baseline.json`、`cresci/`、`verify_form.json` |
| `spammersd/` | **1.5 GB** | 水军号数据集：`reposts_by_mid.jsonl`、`coact_full.json`、`cadence.json`、105 个分片文件 |
| `media/` | **523 MB** | 截图文字（OCR 中间产物）：`screentext.jsonl`、`index.jsonl` |
| `imperative/` | **242 MB** | 祈使/命令句实验：`negation_full.json`、`baseline.json`、`ngram.json` |
| `graphcsv/` | **190 MB** | 图数据库导入用的 CSV：`reposted.csv` |
| `experts/` | 106 MB | 领域专家/词表：`depth.json`、`pool.jsonl`、`fp.json` |
| `attitude/` | 68 MB | 态度判据的标注集（6 个版本）：`labels_5k_old/new.jsonl` |
| `follow/` | 31 MB | 关注关系边 `edges.jsonl`（含 `_copy/`） |
| `chains/` | 26 MB | 转发链边 `edges.jsonl` |
| `target/` | 24 MB | 目标实体标注任务（`tasks3.jsonl`、`llm2.jsonl`） |
| `corpus/` | 23 MB | 早期语料与画像：`accounts.jsonl`、`archetype.json`、`burst.json` |
| `irony/` | 17 MB | 反讽标注（Ciron 迁移）：`labels_events.jsonl`、`ciron_metrics.json` |
| `presup/` | 6.2 MB | 预设判据标注（4k/6k 两版） |
| `zyj/` | 6.2 MB | 某事件（张雨绮线）的专项采集：`media.jsonl`、`ocr_cache.jsonl` |
| `factlib/` | 404 KB | 事实库：`facts.json`、`claims_auto.jsonl` |
| `events/` | 169 KB | 早期事件样本（按 mid 一个文件） |
| `debunkers/`、`dispute/`、`dogwhistle/`、`source_pair/`、`stance/`、`triad/`、`sense/` | 共 ~6 MB | 辟谣号、争议对、狗哨样本、信源对、立场标注、三元组试验、LLM 语义标注 |
| `papers/`、`external/` | 11 MB | 论文原文/文本（水军研究、Tree-Transformer）、外部数据集（Ciron、SexHateLex） |
| `hotspot/`、`review/`、`community/`、`bench/`、`chain/`、`comment/` | ~1.5 MB | 早期热点报告、漏检复盘、社区摘要、压测、链对、评论序列探针 |
| `rumors/`、`rumors_early/`、`rumors_history/`、`watch/` | ~1.3 MB | 早期按事件名建的谣言目录（`yuan_chengjie_laolai/verdict.json` 等）与监控判定 |
| `profile/` | 3.8 MB | 账号画像缓存：`fp_cache.jsonl`、`birthrate.md`（历史画像回填） |
| `drafts/` | 39 KB | 草稿与 AB 测试文案 |
| `douyin/` | 3.0 MB | 抖音图文内容包（`make_douyin_pack.py` 产出，按 mid 建目录，含 9:16 卡片 PNG） |

## 四、备份与归档

| 路径 | 大小 | 是什么 |
|---|---|---|
| `_archive/` | 2.9 MB | 库重置/议题删除前的 tar 快照：`mongo-reset-*.tar.gz`、`purge-女司机-考公-*.tar.gz`、`purge-全女-*.tar.gz`、`whistle_4criteria_*.bak` |
| `graph.kuzu` / `.bak` / `.pre_follow` / `.pre_mention` | 合计 **1.29 GB** | Kuzu 图数据库文件（共转图/关注图），11-08~11-13 的四个版本，已不再被服务使用 |
| `graph_l2_backup.kuzu` / `graphtest2.kuzu.wal` | 27 MB | 同上，试验残留 |
| `config.yaml.bak`、`targets.txt.bak` | 6 KB | 配置与目标词的历史备份 |

## 五、可以清理的部分（建议）

按「最后更新 < 2026-11-14 且无现行引用」筛，可回收约 **5.5 GB**：

```bash
# 先看会删掉什么（不删）
du -sh data/botset data/spammersd data/media data/imperative data/graphcsv \
       data/experts data/attitude data/follow data/chains data/target data/corpus \
       data/irony data/presup data/zyj data/*.kuzu* 2>/dev/null | sort -h
```

要保留的是：`daemons/ evidence/ gallery/ probe/ near_miss/ vet/ labels/ abstract/ _archive/`
以及所有 `*.json` / `*.log` 顶层文件（凭证、台账、日志）。

> 注意：`data/*.kuzu*` 合计 1.29 GB，删之前确认没有脚本在跑 Kuzu（`ps -ef | grep -i kuzu`）。
> `botset/cresci/` 是公开数据集，删了以后要重新下载才能复现早期实验。
