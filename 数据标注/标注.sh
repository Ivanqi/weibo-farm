#!/usr/bin/env bash
# 帖级标注启动器。
#
# 为什么需要这个文件：本机 PATH 里的 `python` 是 WindowsApps 的假壳
# （/c/Users/dell/AppData/Local/Microsoft/WindowsApps/python）——
# 跑起来不报错、不输出、直接退出，看起来像「执行没反应」。
# 必须用 harness 自带的那个：
#   C:/Users/dell/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe
#
# 用法：
#   bash "/d/代码/talk/weibo-farm/标注.sh"            默认标 pool.jsonl（3,000 条）
#   bash "/d/代码/talk/weibo-farm/标注.sh" --stat     看分布和节奏
#   bash "/d/代码/talk/weibo-farm/标注.sh" --guide    看判断规范
#   bash "/d/代码/talk/weibo-farm/标注.sh" --all      从头重标
#   bash "/d/代码/talk/weibo-farm/标注.sh" --tasks data/labels/tasks_posts.jsonl
#   bash "/d/代码/talk/weibo-farm/标注.sh" --limit 30   这一轮只标 30 条（试手感 / 分批标）
#
# 五个键：1 在传  2 在辟  3 只提到  4 无关  5 拿不准  s 保存退出
cd "/d/代码/talk/weibo-farm" || exit 1
source scripts/env.sh

# 没显式给 --tasks 就默认用扩充后的 3,000 条池子
has_tasks=0
for a in "$@"; do
  [ "$a" = "--tasks" ] && has_tasks=1
done
# --stat / --guide / --eval 不需要任务文件；其余情况（含只给 --limit）都补上默认池子
mode_ok=0
for a in "$@"; do
  case "$a" in
    --stat|--guide|--eval|--all) mode_ok=1 ;;
  esac
done
if [ "$has_tasks" -eq 0 ] && [ "$mode_ok" -eq 0 ]; then
  set -- --tasks data/labels/pool.jsonl "$@"
fi

exec "$PY" -u -m scripts.label_posts "$@"
