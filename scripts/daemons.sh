#!/usr/bin/env bash
# 五个常驻进程的管家：status / start / stop / ensure
# monitor / cascade_watch / hot_all / event_sweep / deep_threads / comments / cards / words / policy / nonhot / hotclaim / early
#
# 为什么需要它：这些进程用 `exec ...` 或 bash 循环挂在 harness 的 job 下面，
# 一旦会话重启（实测 2026-11-21 00:09 与 11:22 各一次），job 全部被带走，
# 采集静默断掉 8 小时 40 分。用 `nohup` 脱离会话后，它们就不再跟着
# job 一起死；再由 `ensure` 兜底补启（定时任务每 30 分钟跑一次）。
#
# 用法：
#   bash scripts/daemons.sh status
#   bash scripts/daemons.sh start      # 缺谁启谁
#   bash scripts/daemons.sh stop
#   bash scripts/daemons.sh ensure     # 只补缺的，输出一行结论（定时任务用这个）

set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC1091
source scripts/env.sh

LOG_DIR="data/daemons"
mkdir -p "$LOG_DIR"

MON_LOG="$LOG_DIR/monitor.log"
CARD_LOG="$LOG_DIR/cards.log"
CPROBE_LOG="$LOG_DIR/cprobe.log"
WORD_LOG="$LOG_DIR/words.log"
CAS_LOG="$LOG_DIR/cascade.log"
HOT_LOG="$LOG_DIR/hot.log"
STR_LOG="$LOG_DIR/stream.log"
EVT_LOG="$LOG_DIR/event.log"
THR_LOG="$LOG_DIR/threads.log"
CMT_LOG="$LOG_DIR/comments.log"
POL_LOG="$LOG_DIR/policy.log"
NON_LOG="$LOG_DIR/nonhot.log"
CLAIM_LOG="$LOG_DIR/hotclaim.log"
EARLY_LOG="$LOG_DIR/early.log"

pid_of() {   # pid_of <pattern>
  ps -ef | grep -a -F "$1" | grep -av grep | grep -av "daemons.sh" | awk '{print $2}' | head -1
}

# 用 pidfile 判断活着，比 pgrep 可靠：hot_watch 的循环体 bash -c '...' 里
# 虽然含 "scripts.hot_watch"，但引号/空格在不同 shell 下会被改写，pgrep 会漏。
pidfile() { echo "data/daemons/$1.pid"; }
# 2026-12-01：patrol 用 DETACHED_PROCESS 起（脱离父 shell 才不会被 harness 一起带走），
# 这种进程 **`kill -0` 看不见**（MSYS 的 kill 只认同会话的 pid），于是每 10 分钟的计划任务
# 都以为它停了 → 再起一个 → 实测堆到 **11 个 patrol 同时跑**，每个都去重启常驻，
# 顺带每轮弹 5 个黑窗口。判断改用 Windows 自己的进程表（tasklist），与哪个 shell 起无关。
_win_alive() {
  local pid="$1"
  [ -n "$pid" ] || return 1
  tasklist //FI "PID eq $pid" //NH 2>/dev/null | grep -q "$pid"
}

pid_alive() {
  local f; f="$(pidfile "$1")"
  [ -f "$f" ] || return 1
  local pid; pid="$(cat "$f" 2>/dev/null)"
  [ -n "$pid" ] || return 1
  _win_alive "$pid" || kill -0 "$pid" 2>/dev/null
}

alive_monitor() { pid_alive monitor || [ -n "$(pid_of 'scripts/monitor.py')" ]; }

# 进程起跑之后有没有 .py 被改过。>0 = 常驻还挂着旧代码。
# 这个坑踩过三次：改完阈值只重启了 cascade，monitor 继续用老判据写库，
# 看到「16 议题 11 个疑似狗哨」才发现；后来 det_spam 又重演一次。
# 判断依据：pidfile 的 mtime ≈ 进程启动时刻（start 时先写文件再 nohup）。
code_age() {
  local name="$1" pidf
  pidf="$(pidfile "$name")"
  [ -f "$pidf" ] || { echo "-"; return; }
  local n
  n=$(find src scripts -name "*.py" -newer "$pidf" 2>/dev/null | wc -l | tr -d " ")
  if [ "$n" = "0" ]; then echo "最新"; else echo "⚠ ${n} 个文件更新"; fi
}
alive_cascade() { pid_alive cascade || [ -n "$(pid_of 'scripts.cascade_watch')" ]; }
alive_hot()     { pid_alive hot; }
# event 的 pidfile 记的是 nohup 那一层的 pid，实测 pid 会与真实的 bash 包装层错开
# （诊断时 pidfile 56602 而包装层 56614、子进程 56625），所以再按命令行兜一次。
alive_event()   { pid_alive event || [ -n "$(pid_of 'scripts/event_sweep.sh')" ] || [ -n "$(pid_of 'scripts.sample_events')" ]; }
# 深挖转发链：给协同判据补「同一批号在同一议题下出现」的密度
alive_threads() { pid_alive threads || [ -n "$(pid_of 'scripts.hot_threads')" ]; }
alive_comments() { pid_alive comments || [ -n "$(pid_of 'scripts.comment_watch')" ]; }
# 证据卡与账号核验：每个对象 40~80 个请求，不能待在 monitor 主循环里
# （实测 monitor 排队占一轮 60~80%）。单独一个进程，按自己的节奏补。
alive_cards()   { pid_alive cards || [ -n "$(pid_of 'scripts.cards_watch')" ]; }
alive_cprobe()  { pid_alive cprobe || [ -n "$(pid_of 'scripts.comment_probe')" ]; }
alive_words()   { pid_alive words || [ -n "$(pid_of 'scripts.words_watch')" ]; }
# 政策语料每日增量（2026-12-12 从「每天 23:10 的定时任务」改成常驻）：
# 定时任务没跑没人知道 —— `monitor.policy` 的 fetched_at 实测停在 12-07 五天没动。
alive_policy()  { pid_alive policy || [ -n "$(pid_of 'scripts.policy_all')" ]; }
# 非热搜定时采集（2026-12-20）：白名单账号时间线 + 监测词轮转 + Hashtag。
alive_nonhot()  { pid_alive nonhot || [ -n "$(pid_of 'scripts.nonhot_watch')" ]; }
# 热词说法线索（2026-12-21）：只读库做待核线索/覆盖审计，不发网络请求。
alive_hotclaim() { pid_alive hotclaim || [ -n "$(pid_of 'scripts.hot_claim_watch')" ]; }
# 早期待核雷达（2026-12-21）：从非热搜采集池找“刚冒出、未在榜”的新词，只读库，不发请求。
alive_early() { pid_alive early || [ -n "$(pid_of 'scripts.early_watch')" ]; }

# 名字 → 命令行片段。给「进程还活着但 pidfile 丢了」补 pidfile 用。
# 2026-12-08 实测：cards / cprobe 被外层循环 nohup 拉起，pidfile 没写，
# status 的「代码」列就永远是「-」，于是「跑着旧代码」这件事彻底看不见 ——
# 正好是 code_age 写这段注释时想防的那个事故。
pattern_of() {
  case "$1" in
    monitor)  echo "scripts/monitor.py" ;;
    cascade)  echo "scripts.cascade_watch" ;;
    hot)      echo "scripts.hot_all" ;;
    event)    echo "scripts/sample_events" ;;
    threads)  echo "scripts.hot_threads" ;;
    comments) echo "scripts/comment_watch" ;;
    cards)    echo "scripts.cards_watch" ;;
    cprobe)   echo "scripts.comment_probe" ;;
    words)    echo "scripts.words_watch" ;;
    policy)   echo "scripts.policy_all" ;;
    nonhot)   echo "scripts.nonhot_watch" ;;
    hotclaim) echo "scripts.hot_claim_watch" ;;
    early)    echo "scripts.early_watch" ;;
    *)        echo "" ;;
  esac
}

# 活着但没 pidfile → 把 pid 补上；返回 0 表示「补了」。
adopt_pid() {
  local name="$1" pat p pf
  pf="$(pidfile "$name")"
  [ -f "$pf" ] && return 1
  pat="$(pattern_of "$name")"; [ -n "$pat" ] || return 1
  p="$(pid_of "$pat")"; [ -n "$p" ] || return 1
  echo "$p" > "$pf"
  echo "已补 pidfile：$name → $p"
}
# 巡检服务：把「每小时人工看一遍」变成后台进程（scripts/patrol.py 自己管 pidfile）
# patrol 自己的 pidfile 在 data/.patrol.pid（不是 data/daemons/patrol.pid），
# 原来按通用路径找 → status 永远显示「停了」，而它其实在跑（2026-12-01 第三次踩）。
alive_patrol()  {
  local f="data/.patrol.pid" pid
  if [ -f "$f" ]; then
    pid="$(cat "$f" 2>/dev/null)"
    if [ -n "$pid" ] && { _win_alive "$pid" || kill -0 "$pid" 2>/dev/null; }; then
      return 0
    fi
  fi
  [ -n "$(pid_of 'scripts.patrol')" ]
}

# 词条级连续采样：热榜每 5 分钟只告诉我们「谁第几」，看不到「榜上那一刻话题页里发生什么」。
# 买榜在榜单层面是黑盒（没有热度值、没有付款方），唯一拿得到证据的是上榜之后的内容工程：
# 一批没粉的号在几分钟内发同一套标签栈。一次抓不到不代表不存在，所以要连着采。
alive_stream()  { pid_alive stream || [ -n "$(pid_of 'scripts.hot_stream')" ]; }

start_patrol() {
  # patrol 自己 fork 成后台进程并写 pidfile；这里只负责把它叫起来。
  rm -f data/.patrol_stop
  "$PY" -u -m scripts.patrol --start 2>&1 | tail -1
}

start_monitor() {
  rm -f data/.hot_stop
  # TOPICS_PER_ROUND：每轮只跑 6 个议题，按「最久没判过」轮换。
  # 配比按用户定的「采集预算 60% 跟榜 / 40% 守议题」：16 议题跑 6 个 ≈ 40%，
  # 其余预算给 hot_watch / hot_stream（跟榜）。一轮 16 议题实测 58~65 分钟
  # （43% 长帖补全文 / 23% 关键词搜索 / 18% 实时通道），砍到 6 个约 20 分钟，
  # 判定频次翻三倍；单议题覆盖周期不变（约两轮走一圈）。设 0 恢复全量。
  TOPICS_PER_ROUND="${TOPICS_PER_ROUND:-6}" \
  RUMOR_SENT_CLF="${RUMOR_SENT_CLF:-1}" \
  ABSTRACT_GATE="${ABSTRACT_GATE:-1}" \
  nohup "$PY" -u scripts/monitor.py --interval 60 --pages 2 \
    >> "$MON_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile monitor)"
  echo "  → monitor 已启动（pid $!，log $MON_LOG）"
}

start_cascade() {
  # 2026-11-27「窄而深」：不再每轮撒 25 条（实测每帖每小时只有 1 个点），
  # 改成盯住最热的 8 条（发布 ≤2 小时）。
  #
  # 2026-11-28「砍掉预测定位」：Hawkes 三次实证都输给线性外推
  # （MAE 1.542 vs 0.720、Spearman 0.608 vs 0.709、n 在 0.69~1.00 之间漂），
  # 预测这条支线停用。但 `post_stats` 还有别的用处（点赞斜率、成熟度回填、
  # cprobe 的 minute_peak），所以**保留采样、频率减半**（120s → 300s）。
  nohup "$PY" -u -m scripts.cascade_watch --loop --every 300 --n 8 --gap 120 \
    --window 6 --young 3 --max-age-h 6 --focus 8 --focus-age-h 2 \
    >> "$CAS_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile cascade)"
  echo "  → cascade_watch 已启动（pid $!，log $CAS_LOG，focus=8 / 300s，仅采样不预测）"
}

start_hot() {
  rm -f data/.hot_stop
  # 2026-11-27：hot_watch 与 hot_stream 合并成一个进程（scripts/hot_all.py）。
  # 两条通道本来就是一件事的两半：拍榜（15 分钟）+ 抓词下实时帖（5 分钟），
  # 各自还都往 hot_posts 写同一批 mid（24h 35,389 行 / 唯一 mid 18,207，重复 49%）。
  # 合并后一个进程、一个节流表、一个退出文件；子任务仍各起独立 python，
  # 一个 403 不会把另一个拖死。进程数 10 → 9。
  # 2026-11-26：热搜容器接口开始按 IP/账号 403（连 weibo.com/hot_band 也 403，
  # 而 m.weibo.cn/api/config 正常），拍榜默认间隔从 4 分钟拉到 15 分钟。
  HOT_SLEEP="${HOT_SLEEP:-900}"
  HOT_STREAM_EVERY="${HOT_STREAM_EVERY:-300}"
  HOT_MIN_GAP="${HOT_MIN_GAP:-900}"
  # 2026-12-05：拍榜周期 HOT_SLEEP=900，而存库门槛原来设 840 —— 只差 60 秒余量，
# 某轮触发稍早就被 skip、白等 15 分钟（当天实测空窗 42 分钟）。门槛必须显著小于周期。
HOT_MIN_STORE_GAP="${HOT_MIN_STORE_GAP:-720}"
  export HOT_SLEEP HOT_STREAM_EVERY HOT_MIN_GAP HOT_MIN_STORE_GAP
  WF_LANE=hot nohup "$PY" -u -m scripts.hot_all >> "$HOT_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile hot)"
  echo "  → hot_all 已启动（pid $!，log $HOT_LOG，拍榜 ${HOT_SLEEP}s / 抓帖 ${HOT_STREAM_EVERY}s）"
}

start_stream() {
  # 2026-11-27 起 hot_stream 已并入 hot_all（见 start_hot），这里保留空实现
  # 只是让 `daemons.sh start stream` 这类旧命令不至于报错。
  echo "  → hot_stream 已并入 hot_all，无需单独启动"
}

start_threads() {
  rm -f data/.threads_stop
  # 深挖转发链：给协同判据补「同一批号在同一议题下出现」的密度
  # （热榜帖并进议题这条路已被实测否掉：24h 168 个词条命中议题关键词 0 个）
  nohup bash -c '
    cd "'"$PWD"'" || exit 1
    source scripts/env.sh
    export WF_LANE=hot
    for i in $(seq 1 5000); do
      if [ -f data/.threads_stop ]; then rm -f data/.threads_stop; break; fi
      timeout 420 "$PY" -u -m scripts.hot_threads --n 6 --pages 3 --hours 12 2>&1
      "$PY" -m scripts.sched beat threads >/dev/null 2>&1
      echo "--- $(date "+%m-%d %H:%M:%S") 睡 900 秒"
      sleep 900
    done
  ' >> "$THR_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile threads)"
  echo "  → deep_threads 已启动（日志 $THR_LOG）"
}

start_comments() {
  rm -f data/.comments_stop
  nohup bash -c '
    cd "'"$PWD"'" || exit 1
    source scripts/env.sh
    while true; do
      if [ -f data/.comments_stop ]; then rm -f data/.comments_stop; break; fi
      timeout 420 "$PY" -u -m scripts.comment_watch --once --n 12 --pages 1 2>&1
      sleep 540
    done
  ' >>"$CMT_LOG" 2>&1 &
  echo $! > "$(pidfile comments)"
  echo "  → 评论采样已启动（日志 $CMT_LOG）"
}

start_event() {
  rm -f data/.event_stop
  # 事件/灾害采样：给「旧素材复用 / 截图转述」这条证据线补采样面。
  # 以前靠定时任务每半小时跑一趟 —— 会话一重启就断，且两次任务会叠在一起
  # （实测同一小时内跑了 3 次，收了 3 批重复帖）。改成常驻循环，带 .event_stop。
  nohup bash -c '
    cd "'"$PWD"'" || exit 1
    source scripts/env.sh
    for i in $(seq 1 5000); do
      if [ -f data/.event_stop ]; then rm -f data/.event_stop; break; fi
      # 不要接 `| grep ... | tail`：tail 会把输出憋到管道结束才吐，日志里
      # 看着像「跑完了但什么都没记」。event_sweep 自己只输出几行，直接落文件。
      timeout 600 bash scripts/event_sweep.sh 2>&1
      sleep 1800
    done' >> "$EVT_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile event)"
  echo "  → 事件采样 已启动（pid $!，log $EVT_LOG）"
}

start_nonhot() {
  # 非热搜采集：不走热搜榜，不抢 monitor/hot 的配额（独立 WF_LANE=nonhot）。
  rm -f data/.nonhot_stop
  WF_LANE=nonhot nohup "$PY" -u -m scripts.nonhot_watch >> "$NON_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile nonhot)"
  echo "  → nonhot（非热搜采集）已启动（pid $!，log $NON_LOG）"
}

start_hotclaim() {
  # 热词说法线索：只读库（hot_items/hot_posts/posts），不发请求，不占 WF_LANE。
  rm -f data/.hotclaim_stop
  nohup "$PY" -u -m scripts.hot_claim_watch --loop >> "$CLAIM_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile hotclaim)"
  echo "  → hotclaim（热词说法线索）已启动（pid $!，log $CLAIM_LOG）"
}

start_early() {
  # 早期待核雷达：从非热搜采集池看“刚冒出、未在榜”的新词，只读库，不发请求，不占 WF_LANE。
  rm -f data/.earlywatch_stop
  nohup "$PY" -u -m scripts.early_watch --loop >> "$EARLY_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile early)"
  echo "  → early（早期待核雷达）已启动（pid $!，log $EARLY_LOG）"
}

start_cards() {
  rm -f data/.cards_stop
  nohup bash -c '
    cd "'"$PWD"'" || exit 1
    source scripts/env.sh
    for i in $(seq 1 5000); do
      if [ -f data/.cards_stop ]; then rm -f data/.cards_stop; break; fi
      timeout 1500 "$PY" -u -m scripts.cards_watch --once 2>&1
      echo "--- $(date "+%m-%d %H:%M:%S") 睡 900 秒"
      sleep 900
    done
  ' >> "$CARD_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile cards)"
  echo "  → cards（证据卡 + 核验）已启动（日志 $CARD_LOG）"
}

start_words() {
  rm -f data/.words_stop
  nohup bash -c '
    cd "'"$PWD"'" || exit 1
    source scripts/env.sh
    for i in $(seq 1 5000); do
      if [ -f data/.words_stop ]; then rm -f data/.words_stop; break; fi
      timeout 1700 "$PY" -u -m scripts.words_watch --once --hours 12 --limit 3 --reg-budget 12 2>&1
      echo "--- $(date "+%m-%d %H:%M:%S") 睡 1800 秒"
      sleep 1800
    done
  ' >> "$WORD_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile words)"
  echo "  → words（词条卡 · 热点覆盖）已启动（日志 $WORD_LOG）"
}

start_policy() {
  # 政策语料每日增量（2026-12-12）：原来靠 DSH 定时任务每天 23:10 触发一次，
  # 后果是「没跑没人知道」—— monitor.policy 最新 fetched_at 停在 12-07（五天）。
  # 常驻后自带心跳（policy）+ 运行记录（monitor.policy_runs），sched 的探针
  # 查运行记录而不是 fetched_at：0 命中时 fetched_at 本来就不该变（R2）。
  rm -f data/.policy_stop
  nohup "$PY" -u -m scripts.policy_all >> "$POL_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile policy)"
  echo "  → policy_all 已启动（pid $!，log $POL_LOG，每天 ${POLICY_AT:-23:10} 一轮）"
}

start_cprobe() {
  rm -f data/.cprobe_stop
  nohup bash -c '
    cd "'"$PWD"'" || exit 1
    source scripts/env.sh
    for i in $(seq 1 5000); do
      if [ -f data/.cprobe_stop ]; then rm -f data/.cprobe_stop; break; fi
      WF_LANE=card timeout 900 "$PY" -u -m scripts.comment_probe --n 3 --prof 4 2>&1
      echo "--- $(date "+%m-%d %H:%M:%S") 睡 600 秒"
      sleep 600
    done
  ' >> "$CPROBE_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile cprobe)"
  echo "  → cprobe（评论区观测）已启动（日志 $CPROBE_LOG）"
}

cmd_status() {  printf "%-14s %-6s %s\n" "" "状态" "代码"
  printf "%-14s %-6s %s\n" "monitor" "$(alive_monitor && echo 在跑 || echo 停了)" "$(code_age monitor)"
  printf "%-14s %-6s %s\n" "cascade_watch" "$(alive_cascade && echo 在跑 || echo 停了)" "$(code_age cascade)"
  printf "%-14s %-6s %s\n" "hot_all" "$(alive_hot && echo 在跑 || echo 停了)" "$(code_age hot)"
  printf "%-14s %-6s %s\n" "  ↑ 含拍榜+抓帖" "" ""
  printf "%-14s %-6s %s\n" "event_sweep" "$(alive_event && echo 在跑 || echo 停了)" "$(code_age event)"
  printf "%-14s %-6s %s\n" "deep_threads" "$(alive_threads && echo 在跑 || echo 停了)" "$(code_age threads)"
  printf "%-14s %-6s %s\n" "comments" "$(alive_comments && echo 在跑 || echo 停了)" "$(code_age comments)"
  printf "%-14s %-6s %s\n" "cards" "$(alive_cards && echo 在跑 || echo 停了)" "$(code_age cards)"
  printf "%-14s %-6s %s\n" "words" "$(alive_words && echo 在跑 || echo 停了)" "$(code_age words)"
  # 政策增量（2026-12-12 从定时任务改常驻）：一天一轮，别因为「刚起来还没跑」看着像空的
  printf "%-14s %-6s %s\n" "policy" "$(alive_policy && echo 在跑 || echo 停了)" "$(code_age policy)"
  printf "%-14s %-6s %s\n" "nonhot" "$(alive_nonhot && echo 在跑 || echo 停了)" "$(code_age nonhot)"
  printf "%-14s %-6s %s\n" "hotclaim" "$(alive_hotclaim && echo 在跑 || echo 停了)" "$(code_age hotclaim)"
  printf "%-14s %-6s %s\n" "early" "$(alive_early && echo 在跑 || echo 停了)" "$(code_age early)"
  printf "%-14s %-6s %s\n" "cprobe" "$(alive_cprobe && echo 在跑 || echo 停了)" "$(code_age cprobe)"
  printf "%-14s %-6s %s\n" "patrol" "$(alive_patrol && echo 在跑 || echo 停了)" "$(code_age patrol)"
  echo "---- 请求配额（跨进程共用） ----" 2>/dev/null || true
"$PY" -m src.ratelimit 2>/dev/null | tail -5
echo "---- 数据水位 ----" 2>/dev/null || true
  "$PY" -u - <<'PYEOF'
import sys, datetime
sys.path.insert(0, ".")
from src.mongo_store import MongoStore, default_uri, default_db
db = MongoStore(default_uri(), default_db()).db
CST = datetime.timezone(datetime.timedelta(hours=8))
def fmt(t):
    if isinstance(t, (int, float)):
        return datetime.datetime.fromtimestamp(t, CST).strftime("%m-%d %H:%M")
    if isinstance(t, datetime.datetime):
        if t.tzinfo is None:
            t = t.replace(tzinfo=datetime.timezone.utc)
        return t.astimezone(CST).strftime("%m-%d %H:%M")
    return "-"
p = list(db["posts"].find({}, {"fetched_at": 1}).sort("fetched_at", -1).limit(1))
s = list(db["post_stats"].find({}, {"at": 1}).sort("at", -1).limit(1))
try:
    print("posts     最新 %s" % (fmt(p[0]["fetched_at"]) if p else "-"))
    print("post_stats 最新 %s" % (fmt(s[0]["at"]) if s else "-"))
except OSError:
    # 输出被 `| head -3` 之类提前关掉时，Windows 上是 Errno 22 而不是 BrokenPipe，
    # 不管它 —— 状态查询本身已经完成，别让 traceback 盖住前面的结论。
    pass
PYEOF
  echo "热搜快照     $(tail -1 data/hot_runs.log 2>/dev/null)"
}

cmd_stop() {
  # 可以只停指定的：`stop cascade`。不传就是全停。
  local only="${1:-}"
  if [ -n "$only" ]; then
    if pid_alive "$only"; then
      kill "$(cat "$(pidfile "$only")")" 2>/dev/null && echo "  已停 $only"
      rm -f "$(pidfile "$only")"
    fi
    case "$only" in
      cascade) for pid in $(ps -ef | grep -a -F "scripts.cascade_watch" | grep -av grep | awk '{print $2}'); do kill "$pid" 2>/dev/null; done ;;
      monitor) for pid in $(ps -ef | grep -a -F "scripts/monitor.py" | grep -av grep | awk '{print $2}'); do kill "$pid" 2>/dev/null; done ;;
      patrol) "$PY" -m scripts.patrol --stop ;;
      hot) touch data/.hot_stop; echo "  → hot_watch 收到 .hot_stop，本轮结束后退出" ;;
      event) touch data/.event_stop; echo "  → 事件采样收到 .event_stop，本轮结束后退出" ;;
      threads) touch data/.threads_stop; echo "  → 深挖转发链收到 .threads_stop，本轮结束后退出" ;;
      comments) touch data/.comments_stop; echo "  → 评论采样收到 .comments_stop，本轮结束后退出" ;;
      cards) touch data/.cards_stop; echo "  → 证据卡进程收到 .cards_stop，本轮结束后退出" ;;
      words) for pid in $(ps -ef | grep -a -F "scripts.words_watch" | grep -av grep | awk '{print $2}'); do kill "$pid" 2>/dev/null; done
             touch data/.words_stop; echo "  → 词条卡进程已停（.words_stop 会在下轮清掉）" ;;
      policy) touch data/.policy_stop; echo "  → 政策增量收到 .policy_stop，本轮结束后退出" ;;
      nonhot) for pid in $(ps -ef | grep -a -F "scripts.nonhot_watch" | grep -av grep | awk '{print $2}'); do kill "$pid" 2>/dev/null && echo "  已停 nonhot ($pid)"; done ;;
      hotclaim) touch data/.hotclaim_stop; echo "  → 热词说法线索收到 .hotclaim_stop，本轮结束后退出" ;;
      early) touch data/.earlywatch_stop; echo "  → 早期待核雷达收到 .earlywatch_stop，本轮结束后退出" ;;
      stream) for pid in $(ps -ef | grep -a -F "scripts.hot_stream" | grep -av grep | awk '{print $2}'); do kill "$pid" 2>/dev/null && echo "  已停 hot_stream ($pid)"; done ;;
    esac
    sleep 3
    return 0
  fi
  for name in monitor cascade hot stream event threads comments cards words policy nonhot hotclaim early; do
    if pid_alive "$name"; then
      kill "$(cat "$(pidfile "$name")")" 2>/dev/null && echo "  已停 $name"
    fi
    rm -f "$(pidfile "$name")"
  done
  for pat in 'scripts/monitor.py' 'scripts.cascade_watch' 'scripts.hot_stream' 'scripts.nonhot_watch' 'scripts.hot_claim_watch' 'scripts.early_watch'; do
    for pid in $(ps -ef | grep -a -F "$pat" | grep -av grep | awk '{print $2}'); do
      kill "$pid" 2>/dev/null && echo "  已停 $pat ($pid)"
    done
  done
  touch data/.hot_stop data/.event_stop
  echo "  → hot_watch / 事件采样 收到 stop 文件，本轮结束后退出"
  # 等进程真的退出：kill 只是发信号，紧接着 ensure 会看到「还活着」而跳过补启，
  # 结果 restart 之后 cascade 反而没了（2026-11-23 踩过）。
  sleep 3
}

# 代码比进程新 → 该进程跑的是旧逻辑（import 时已经绑定，改文件不会生效）
is_stale() {
  case "$(code_age "$1")" in
    "⚠"*) return 0 ;;
    *) return 1 ;;
  esac
}

# monitor 正在一轮里（三分钟内有日志）就别重载，否则这一轮的抓取白费
monitor_busy() {
  # 「忙」= 正在一轮里。判据不能只看日志 mtime：一轮 20~30 分钟、每抓一个议题都写日志，
  # 而两轮之间只 sleep 60 秒 —— 只看 mtime 会让 monitor 永远「忙」，重载无限推迟（2026-11-25 踩到，
  # 连续两次巡检都被推迟，monitor 一直跑旧代码）。
  # 现在看尾部：最近一次「本轮完成」之后没再出现「本轮开始」= 在轮间窗口，可以安全重载。
  local d="logs/monitor/$(date +%Y%m%d)"
  [ -d "$d" ] || return 1
  local f
  f="$(ls -t "$d"/*.log 2>/dev/null | head -1)"
  [ -n "$f" ] || return 1
  # 日志 15 分钟没动 = 进程虽然活着但没在跑（崩溃/卡住），不算忙
  [ -n "$(find "$d" -name '*.log' -newermt '-15 minutes' 2>/dev/null | head -1)" ] || return 1
  local tailtxt
  tailtxt="$(tail -40 "$f" 2>/dev/null)"
  if echo "$tailtxt" | grep -q "本轮完成"; then
    return 1        # 已经完成，在 sleep 窗口里 → 不忙
  fi
  # 兜底：连续被推迟 2 次就强制重载（宁可丢一轮，也不能让判据一直跑旧代码）
  local cnt="data/daemons/monitor.defer"
  local n=0; [ -f "$cnt" ] && n="$(cat "$cnt" 2>/dev/null || echo 0)"
  if [ "${n:-0}" -ge 1 ]; then
    echo "  （monitor 上轮巡检被推迟过 ${n} 次，强制重载：宁可丢一轮，也不让它继续跑旧代码）"
    return 1
  fi
  return 0
}

stop_one() {
  # 停一个并等它真的退出（进程没退就 start，ensure 会判「还活着」跳过 —— 踩过）
  cmd_stop "$1" >/dev/null 2>&1 || true
  sleep 3
  while pid_alive "$1" && [ -f "$(pidfile "$1")" ]; do sleep 1; done
}

is_stale_proc() {
  local name="$1"
  case "$name" in
    monitor) alive_monitor || return 1 ;;
    cascade) alive_cascade || return 1 ;;
    hot)     alive_hot     || return 1 ;;
    stream)  alive_stream  || return 1 ;;
    event)   alive_event   || return 1 ;;
    threads) alive_threads || return 1 ;;
    comments) alive_comments || return 1 ;;
    cards)   alive_cards   || return 1 ;;
    cprobe)  alive_cprobe  || return 1 ;;
    words)   alive_words   || return 1 ;;
    policy)  alive_policy  || return 1 ;;
    nonhot)  alive_nonhot  || return 1 ;;
    hotclaim) alive_hotclaim || return 1 ;;
    early)   alive_early || return 1 ;;
    patrol)  alive_patrol  || return 1 ;;
  esac
  is_stale "$name"
}

cmd_ensure() {
  local reload="${1:-}" n=0 m=0 skipped=""
  alive_monitor || { start_monitor; n=$((n+1)); }
  alive_cascade || { start_cascade; n=$((n+1)); }
  alive_hot     || { start_hot;     n=$((n+1)); }
  # 2026-11-27：stream 已并入 hot_all，不再单独守护
  alive_event   || { start_event;   n=$((n+1)); }
  alive_threads || { start_threads; n=$((n+1)); }
  alive_comments || { start_comments; n=$((n+1)); }
  alive_cards    || { start_cards;    n=$((n+1)); }
  alive_cprobe   || { start_cprobe;   n=$((n+1)); }
  alive_words    || { start_words;    n=$((n+1)); }
  alive_policy   || { start_policy;   n=$((n+1)); }
  alive_nonhot   || { start_nonhot;   n=$((n+1)); }
  alive_hotclaim || { start_hotclaim; n=$((n+1)); }
  alive_early   || { start_early;   n=$((n+1)); }
  alive_patrol   || { start_patrol;   n=$((n+1)); }

  # --reload：把「代码比进程新」的常驻重载掉。
  # 这是本项目最贵的一类事故：改完判据只重启了 cascade，monitor 用旧代码
  # 继续写库，事后谁也分不清哪几行是旧口径（11-24 出卡去重失效就是这么来的）。
  if [ "$reload" = "--reload" ]; then
    if alive_monitor && is_stale monitor; then
      if monitor_busy; then
        # 每小时巡检只有一次机会，落在轮中就得等下一小时 —— 那等于一整天都在跑旧代码。
        # 这里主动等一小段（默认 420 秒），盯「本轮完成」出现就立刻重载。
        wait_s="${WF_RELOAD_WAIT:-420}"
        echo "  monitor 正在一轮里，等它这轮结束（最多 ${wait_s}s）…"
        w=0
        while [ "$w" -lt "$wait_s" ] && monitor_busy; do sleep 10; w=$((w+10)); done
      fi
      if monitor_busy; then
        skipped="monitor"
        mkdir -p data/daemons
        echo $(( $(cat data/daemons/monitor.defer 2>/dev/null || echo 0) + 1 )) > data/daemons/monitor.defer
      else
        stop_one monitor; start_monitor; m=$((m+1))
        echo 0 > data/daemons/monitor.defer
      fi
    fi
    for pair in "cascade:cascade_watch" "hot:hot_watch" "stream:hot_stream" "event:event_sweep" "threads:hot_threads" "comments:scripts.comment_watch" "cards:cards_watch" "words:words_watch" "policy:policy_all" "nonhot:nonhot_watch" "hotclaim:hot_claim_watch" "early:early_watch"; do
      name="${pair%%:*}"; label="${pair##*:}"
      if is_stale_proc "$name"; then stop_one "$name"; "start_${name}"; m=$((m+1)); fi
    done
  fi

  local hot="$(_age_min data/hot_runs.log)"
  local msg=""
  [ "$n" -gt 0 ] && msg="补启 ${n} 个"
  [ "$m" -gt 0 ] && msg="${msg}${msg:+；}重载 ${m} 个（代码比进程新）"
  [ -n "$skipped" ] && msg="${msg}${msg:+；}${skipped} 正在一轮里，下轮再重载"
  if [ -z "$msg" ]; then
    echo "五个常驻都在、代码都是最新（热搜日志 ${hot} 分钟前）"
  else
    echo "${msg}；热搜日志 ${hot} 分钟前"
  fi
}

_age_min() {   # 文件最后修改距今多少分钟
  [ -f "$1" ] || { echo "?"; return; }
  echo $(( ( $(date +%s) - $(stat -c %Y "$1") ) / 60 ))
}

case "${1:-status}" in
  status) cmd_status ;;
  # start 带名字时只启那一个（2026-11-30：原来 `start cards` 根本不看名字，
  # 只跑一遍 ensure，pidfile 丢了但进程还活着的孤儿完全不会被处理，
  # 结果 status 里四行一直是「-」，而它们其实在跑，还出现了两个 cards 并行）。
  start)
    _d="${2:-}"
    if [ -z "$_d" ]; then
      cmd_ensure
    elif "alive_${_d}" >/dev/null 2>&1; then
      adopt_pid "$_d"          # 活着但 pidfile 丢了 → 补上，否则「代码」列永远 "-"
      echo "$_d 已在跑"
    elif "start_${_d}" >/dev/null 2>&1; then
      echo "$_d 已启动"
    else
      echo "没有 ${_d} 这个常驻（可选：monitor cascade hot event threads comments cards words cprobe nonhot hotclaim early）"
    fi
    cmd_status ;;
  ensure) cmd_ensure "${2:-}"; cmd_status ;;
  stop) cmd_stop "${2:-}" ;;   # 必须把名字传进去：漏了的话 `stop hot` 会把三个全停
  restart) cmd_stop "${2:-}"; sleep 2; cmd_ensure ;;
  *) echo "用法: bash scripts/daemons.sh {status|start|ensure|stop|restart}"; exit 2 ;;
esac
