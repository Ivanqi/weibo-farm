#!/usr/bin/env bash
# 查 MongoDB 里的采集数据。
#
#   bash mongo.sh                       # 有哪些库、集合、条数、时间跨度
#   bash mongo.sh import [目录]          # 从旧目录导（默认 data/monitor；
#                                       #   monitor 已改成直接写库，这条只用于恢复
#                                       #   data/_archive/monitor-*.tar.gz 解出来的备份）
#   bash mongo.sh import --drop         # 先清空同名集合再导
#   bash mongo.sh days presup 20261113  # 按**原帖日期**分组
#   bash mongo.sh days monitor posts
#   bash mongo.sh topics                # 每个议题帖数、时间跨度
#   bash mongo.sh timeline monitor posts 女司机
#   bash mongo.sh show presup 20261113            # 头 10 条
#   bash mongo.sh show presup 20261113 '{"hit":true}'
#   bash mongo.sh hits                          # 各线每天：条数 / 命中几条
#   bash mongo.sh evidence whistle 女司机        # 翻出一条狗哨结论的证据帖原文
#   bash mongo.sh recent whistle 女司机 5         # 最新抓取的 5 条
#   bash mongo.sh post 5311164159625869         # 单条帖的热度时间线：
#                                               #   转评赞 + 账号广度（几个号在转/在评）
#                                               #   + 账号属性（认证/粉丝/性别）
#   bash mongo.sh watch                         # 关注列表：哪些帖在被回访攒热度
#   bash mongo.sh watch 5311164159625869         # 手工把一条帖加进关注
#   bash mongo.sh prune-likes 100                # 试算：老库里点赞<100 的搜索帖有多少
#   bash mongo.sh prune-likes 100 --yes          # 真删（对齐采集门槛 SEARCH_MIN_LIKES）
#   bash mongo.sh judge 女司机                    # 回放一条议题结论：当时判了哪些原帖
#   bash mongo.sh mids --from 女司机               # 按 mid 取原帖（跨库：whistle → monitor.posts）
#   bash mongo.sh mids 5365114071154748 5365166520926628
#   bash mongo.sh fulltext 5365114071154748    # 取完整正文（搜索接口只给截断版）
#   bash mongo.sh entity 5365536407421342      # 按 mid 查实体/褒贬（obs 里没有 mid）
#   bash mongo.sh report 5314749187492532      # 一条帖的完整档案（帖+热度+判定+议题+谣言）
#   bash mongo.sh abstract                      # 抽象率总览：哪些议题在被玩梗（按均分排序）
#   bash mongo.sh abstract 激女                  # 单议题：抽象率趋势 + 模型分最高的样例帖
#   bash mongo.sh abstract -n 20                # 点数 / 样例数
#   bash mongo.sh weird                         # 单帖奇葩榜：能发微博的帖（跨议题 Top N）
#   bash mongo.sh pick                          # 二创素材榜：按「能吐槽的程度」排（不是好笑程度）
#   bash mongo.sh pick -n 20 --explain           # 打四分项：吐槽/对象/素材/传播
#   bash mongo.sh angle -n 10                    # 给前 10 条配「可反驳点 + 不能碰的地方」
#   bash mongo.sh words --hours 12 --limit 3      # 词条卡手动跑一轮（常驻见 daemons.sh）
#   bash mongo.sh matrix --min-uids 6 --non-media 0.6 --vet 6 --write 3   # 账号矩阵：谁在发同一段
#   bash mongo.sh weird 激女 -n 15               # 某议题的奇葩榜
#   bash mongo.sh weird --min-whistle 3          # 只看「狗哨 3/3」的议题
#   bash mongo.sh weird --min-whistle 0          # 关掉议题门槛（不过滤）
#   bash mongo.sh seed 隐形弟弟                   # 靶子词溯源：谁先抛出、怎么扩散
#   bash mongo.sh why 激女 --latest               # 归因：这一格是谁推上去的（原帖/放大器/跨帖号）
#   bash mongo.sh why 激女 --at "2026-11-18 19:30"  # 归因指定格
#   bash mongo.sh sched                             # 调度视图：谁在跑、有没有空转
#   bash mongo.sh trend                         # 舆情序列：各议题最近一格 vs 自身基线（z）
#   bash mongo.sh trend 全女                     # 单议题逐格：帖量/新号/褒贬/z/断档
#   bash mongo.sh trend --write                 # 把最近 7 天的桶落进 monitor.opinion
#   bash mongo.sh trend --alerts                # 只看 |z|≥2.5 的异常格
#   bash mongo.sh cascade --real                # 级联拟合（Hawkes）：背景流/自激/分支比
#   bash mongo.sh cascade --eval --h-obs 3      # 只看前 3 小时，预测 24 小时总量，对比基线
#   bash mongo.sh cascade --synthetic 120       # 合成自检：参数能不能估回来
#
# 选项：LIMIT=n 条数  FULL=1 打印完整文档  URI=mongodb://...  DB_PREFIX=wb_
set -uo pipefail
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"          # env_get/need_env 要用绝对路径定位 .env

# shellcheck disable=SC1091
source scripts/env.sh >/dev/null 2>&1 || true
PY="${PY:-python}"

# 从 .env 取一个键。不用 `source .env` —— 值里带 @ : # 和空格，
# source 进去会被 shell 拆坏，或者 # 之后被当注释吃掉。
env_get() {
    local k="$1" f="$ROOT/.env"
    [ -f "$f" ] || return 0
    grep -E "^[[:space:]]*${k}=" "$f" 2>/dev/null |
        tail -1 |
        cut -d= -f2- |
        tr -d '\r' |
        sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e "s/^['\"]//" -e "s/['\"]$//"
}

need_env() {
    local k="$1" v=""
    v=$(env_get "$k")
    if [ -z "$v" ]; then
        echo "缺 $k —— 写进 $ROOT/.env：" >&2
        echo "  $k=${2:-}" >&2
        return 1
    fi
    printf '%s' "$v"
}

# 连接串只从 .env 来（命令行 URI=... 可覆盖），不写死。
URI="${URI:-$(need_env MONGO_URI mongodb://127.0.0.1:27017)}" || exit 2
MONGO_DB="${MONGO_DB:-$(env_get MONGO_DB)}"
MONGO_DB="${MONGO_DB:-monitor}"
LIMIT="${LIMIT:-10}"
EXTRA=(--uri "$URI" --limit "$LIMIT")
[ "${FULL:-0}" = "1" ] && EXTRA+=(--full)
[ -n "${DB_PREFIX:-}" ] && EXTRA+=(--db-prefix "$DB_PREFIX")

cmd="${1:-dbs}"
shift || true

case "$cmd" in
  import|to_mongo)
    # to_mongo 不认 --limit（它是全量导），只把 --uri / --db-prefix 递过去
    IMP=(--uri "$URI")
    [ -n "${DB_PREFIX:-}" ] && IMP+=(--db-prefix "$DB_PREFIX")
    exec "$PY" -u -m scripts.to_mongo "${IMP[@]}" "$@"
    ;;
  dbs|hits|days|timeline|topics|show|recent|find|evidence|series|post|watch|prune-likes|judge|mids|fulltext|entity|report|abstract|weird|seed)
    exec "$PY" -u -m scripts.mongo_q "${EXTRA[@]}" "$cmd" "$@"
    ;;
  cascade)
    # 级联动力学（Hawkes）：拟合 / 早期预测评估 / 合成自检，三个子脚本都在一个脚本里
    exec "$PY" -u -m scripts.cascade_fit "$@"
    ;;
  fill|补画像)
    # 给已出好的卡补画像（领域/性别/属地/注册日），补完可 --rebuild 重建同一张卡
    exec "$PY" -u -m scripts.card_fill "$@"
    ;;
  article|成文)
    # 证据卡 -> 「现象+方法+口径」三段式文章草稿（打码、不写昵称/链接）
    exec "$PY" -u -m scripts.article_from_card "$@"
    ;;
  pick|二创)
    # 二创素材排序：按「能吐槽的程度」排，不是按好笑程度排（那是 abstract 的口径）
    exec "$PY" -u -m scripts.pick_material "$@"
    ;;
  angle|角度)
    # 给素材配「可反驳点 + 不能碰的地方」（调 DeepSeek，一条一次调用）
    exec "$PY" -u -m scripts.pick_angles "$@"
    ;;
  words|词条卡)
    # 词条级证据卡：手动跑一轮（常驻是 scripts/words_watch.py，日志 data/daemons/words.log）
    exec "$PY" -u -m scripts.evidence_words "$@"
    ;;
  outcome|兑现)
    # 卡片结果回填：出卡 24h 后这条帖长了多少、有没有上热榜（--report 看兑现率）
    exec "$PY" -u -m scripts.backfill_outcomes "$@"
    ;;

  mature|成熟度)
    # 热搜抽象帖成熟度回填：判形态时大多 0 赞（发布龄中位 0.7h），12~24h 后看真实互动
    #   bash mongo.sh mature            # 回填一批
    #   bash mongo.sh mature --report   # 只看分布，不发请求
    exec "$PY" -u -m scripts.mature_hot "$@"
    ;;

  cmt|评论观测)
    # 评论区观测：每一行是一条热搜帖的前排评论抓取结果（含控评组）
    exec "$PY" -u -m scripts.comment_probe --show "${2:-20}"
    ;;
  claims|说法列表)
    # 说法簇列表：说法是主键（不是词条、不是单帖）
    exec "$PY" -u -m scripts.claims_list "$@"
    ;;
  young|年轻链)
    # 趁转发还少时把转发链抓全（等涨到几万转，接口只给最近几十条）
    exec "$PY" -u -m scripts.young_chain "$@"
    ;;
  claim|说法)
    # 说法卡：谁在推、用哪些号、推什么（转发链落库到 monitor.diffusion_edges）
    exec "$PY" -u -m scripts.claim_card "$@"
    ;;
  ev|event|事件)      exec "$PY" -u -m scripts.event_list "$@" ;;
  promo|推广)
    # 推广占比：哪几个议题的广告成分最重（promo 检测器写的议题级判定）
    exec "$PY" -u -m scripts.promo_view "$@"
    ;;
  uidtime|号线|时间线)
    # 账号时间线：一个号在哪些议题/词条上出现过（跨 7 天）。
    # 「自重复率高 + 跨词条多 + 非媒体名」这批号，是单议题窗口里永远看不到的一层（P1）
    exec "$PY" -u -m scripts.uid_timeline "$@"
    ;;
  gen|生成器)
    # 生成器指纹：同一套文案骨架被多少个不同账号用过（换号换不掉模板）
    exec "$PY" -u -m scripts.generator_scan "$@"
    ;;
  uids|同文号)
    # 跨词条同文号：spam 判据换主键（uid 为主、议题为维度）。纯读库聚合，零请求
    exec "$PY" -u -m scripts.spam_uids "$@"
    ;;
  matrix|矩阵)
    # 账号矩阵：同一段文字被哪些号发过 + 主页核验（注册日/属地）；--write 出证据卡
    exec "$PY" -u -m scripts.matrix_scan --by-text "$@"
    ;;
  trend)
    # 舆情序列单独一个脚本（不在 mongo_q 里）：它要算桶、要写时序集合，
    # 和「查库」不是一类事。参数原样透传。
    exec "$PY" -u -m scripts.opinion_series "$@"
    ;;
  why)
    # 归因：把报警格拆成「哪几条原帖 + 谁在转」
    exec "$PY" -u -m scripts.attribute "$@"
    ;;
  case|案卷)
    exec "$PY" -m scripts.case_card "$@" ;;
  rel|相关性)
    exec "$PY" -u -m scripts.backfill_rel "$@"
    ;;
  product|商品)   exec "$PY" -u -m scripts.product_scan "$@" ;;
  scav|搜券词)   exec "$PY" -u -m scripts.scavenge_domains "$@" ;;
  domain|领域扫描)   exec "$PY" -u -m scripts.domain_scan "$@" ;;
  ledger|每日账)
    exec "$PY" -m scripts.ledger "$@" ;;
  lint|体检卡)
    # 找「一眼就能看出来的坏文本」（dict 残片 / 未闭合表格 / 旧渲染器产物）；--fix 就地修
    exec "$PY" -u -m scripts.card_lint "$@" ;;
  recheck|复核卡)
    # 按卡尾记录的生成参数重跑一遍，写到旁边的 .recheck.md（不覆盖原卡）
    exec "$PY" -u -m scripts.card_recheck "$@" ;;
  eclaim|事件说法)
    # 事件说法卡：单位是「事件」不是「一条帖被转了多少次」；--list 看哪些族够格
    exec "$PY" -u -m scripts.event_claim_card "$@" ;;
  sched|调度)
    # 调度视图：一张表看清谁在跑、干出了什么、有没有空转
    exec "$PY" -u -m scripts.sched "$@"
    ;;
  -h|--help|help)
    sed -n '2,38p' "$0" | sed 's/^# \{0,1\}//'
    ;;
  *)
    echo "不认识的命令：$cmd" >&2
    sed -n '2,38p' "$0" | sed 's/^# \{0,1\}//' >&2
    exit 2
    ;;
esac
