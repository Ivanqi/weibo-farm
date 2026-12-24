#!/usr/bin/env bash
# 被 Windows 计划任务调用：保证六个常驻进程活着（幂等，只读 pidfile + 按需拉起）。
#
# 为什么需要它
# ------------
# `daemons.sh` 用 nohup 脱离了 harness 会话（会话重启不会带走），但**机器重启后
# 什么都不会自动起来**。Git Bash 里没有 systemd / supervisor，最接近的替代是
# Windows 计划任务：登录时 + 每 10 分钟各跑一次本脚本，效果等于 supervisor 的
# autorestart，且不引入额外依赖。
#
# 注册方式见 docs/daemons.md；手动跑一次就是 `bash scripts/ensure_daemons.sh`。
set -u

ROOT="/d/代码/talk/weibo-farm"
cd "$ROOT" || exit 1
# shellcheck disable=SC1091
source scripts/env.sh

# 日志按天轮转，避免计划任务每次追加把文件撑大
LOG="$ROOT/data/daemons/supervisor.log"
mkdir -p "$ROOT/data/daemons"
if [ -f "$LOG" ] && [ "$(wc -c <"$LOG" 2>/dev/null || echo 0)" -gt 200000 ]; then
  mv -f "$LOG" "$LOG.1"
fi

{
  echo "=== $(date '+%F %T') ==="
  bash "$ROOT/scripts/daemons.sh" ensure 2>&1
} >>"$LOG" 2>&1
