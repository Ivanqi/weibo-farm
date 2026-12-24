#!/usr/bin/env bash
# 微博狗哨监控服务 —— 启动 / 停止 / 看状态
#
#   bash 监控.sh              前台跑（Ctrl-C 优雅退出）
#   bash 监控.sh start        后台跑，日志进 logs/monitor.log
#   bash 监控.sh stop         停
#   bash 监控.sh status       看库里有什么、上几轮跑成什么样
#   bash 监控.sh once         只跑一轮（冒烟/cron）
#   bash 监控.sh revisit      只回访关注帖，补单帖热度点（不抓新帖、不跑检测）
#   bash 监控.sh log          跟日志
#
# 环境变量也能调：INTERVAL / PAGES / WORKERS / TOPICS / ONLY / MODE / SEED_PAGES

set -uo pipefail
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"          # env_get/need_env 要用绝对路径定位 .env
source scripts/env.sh >/dev/null 2>&1

INTERVAL="${INTERVAL:-900}"
PAGES="${PAGES:-3}"
WORKERS="${WORKERS:-4}"
TOPICS="${TOPICS:-}"
ONLY="${ONLY:-}"
MODE="${MODE:-both}"          # both 两阶段（搜 + 拉转发链）/ keyword 只搜 / thread 只拉
SEED_PAGES="${SEED_PAGES:-2}" # 每个种子拉几页转发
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

# 连接串只从 .env 来（命令行 MONGO=... 可覆盖），不写死。
MONGO="${MONGO:-$(need_env MONGO_URI mongodb://127.0.0.1:27017)}" || exit 2
MONGO_DB="${MONGO_DB:-$(env_get MONGO_DB)}"
MONGO_DB="${MONGO_DB:-monitor}"
# pid 放 logs/ 不放 data/ —— 抓到的东西全进 MongoDB 了，data/monitor 不再生成；
# 但「进程是不是在跑」这种运维状态还是要有个地方记，放在日志旁边最顺手。
PIDFILE="logs/monitor/monitor.pid"
LOG="logs/monitor.log"

mkdir -p logs/monitor

ARGS=(--interval "$INTERVAL" --pages "$PAGES" --workers "$WORKERS"
       --mode "$MODE" --seed-pages "$SEED_PAGES"
       --mongo "$MONGO" --mongo-db "$MONGO_DB")
[ -n "$TOPICS" ] && ARGS+=(--topics "$TOPICS")
[ -n "$ONLY" ] && ARGS+=(--only "$ONLY")

running() {
    [ -f "$PIDFILE" ] || return 1
    local pid
    pid=$(cat "$PIDFILE" 2>/dev/null) || return 1
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

case "${1:-run}" in
  run)
    echo "前台运行 · 每 ${INTERVAL}s 一轮 · 日志同时写 $LOG"
    exec "$PY" -u scripts/monitor.py "${ARGS[@]}" 2>&1 | tee -a "$LOG"
    ;;

  start)
    if running; then
        echo "已经在跑（pid $(cat "$PIDFILE")）"
        exit 0
    fi
    # nohup + & 在 tool 调用结束时会被杀，所以用 setsid 脱离会话；
    # Git Bash 没有 setsid，退回 nohup。真要长期跑建议放进任务计划程序。
    nohup "$PY" -u scripts/monitor.py "${ARGS[@]}" >>"$LOG" 2>&1 &
    echo $! > "$PIDFILE"
    sleep 2
    if running; then
        echo "已启动 pid $(cat "$PIDFILE") · 日志 $LOG"
    else
        echo "启动失败，看 $LOG"
        tail -20 "$LOG"
        exit 1
    fi
    ;;

  stop)
    if running; then
        pid=$(cat "$PIDFILE")
        kill "$pid" 2>/dev/null
        # 给信号处理器时间跑完当前这一轮
        for _ in $(seq 1 20); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 1
        done
        if kill -0 "$pid" 2>/dev/null; then
            echo "没停住，强杀"
            kill -9 "$pid" 2>/dev/null
        fi
        echo "已停止"
    else
        echo "没在跑"
    fi
    rm -f "$PIDFILE"
    ;;

  status)
    if running; then echo "进程在跑（pid $(cat "$PIDFILE")）"; else echo "进程没跑"; fi
    echo
    "$PY" -u scripts/monitor.py --status --mongo "$MONGO" --mongo-db "$MONGO_DB"
    ;;

  once)
    "$PY" -u scripts/monitor.py --once "${ARGS[@]}"
    ;;

  revisit)
    # 攒热度点：抓新帖那段要几分钟几十次请求，跟「同一条帖隔一会儿再看一次」没关系。
    "$PY" -u scripts/monitor.py --revisit-only --mongo "$MONGO" --mongo-db "$MONGO_DB"
    ;;

  log)
    tail -f "$LOG"
    ;;

  *)
    sed -n '2,14p' "$0"
    exit 1
    ;;
esac
