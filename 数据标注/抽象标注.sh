#!/usr/bin/env bash
# 抽象标注启动器（300 条）。
#
# 为什么需要这个文件：本机 PATH 里的 `python` 是 WindowsApps 的假壳 ——
# 跑起来不报错、不输出、直接退出，看起来像「执行没反应」。
# 必须用 harness 自带的那个（scripts/env.sh 里的 $PY）。
#
# 用法：
#   bash 抽象标注.sh               从中断处接着标（推荐）
#   bash 抽象标注.sh --stat        进度 + 分布 + 节奏
#   bash 抽象标注.sh --eval        标完算三者的真实 P/R/F1（这是唯一目的）
#   bash 抽象标注.sh --guide       看判断规范
#   bash 抽象标注.sh --all         从头重标
#   bash 抽象标注.sh --limit 30    先标 30 条试手感
#
# 五个键：1 不抽象  2 不太像  3 证据不足  4 弱抽象  5 强抽象
#         s 保存退出   u 回退上一条   k 看规范
#
# 标完的文件：article/abstract/val_labels.jsonl
# 每 10 条自动落盘，Ctrl-C 不会丢。
cd "/d/代码/talk/weibo-farm" || exit 1
source scripts/env.sh

# 任务文件在 article/abstract/tasks.tsv（scripts/make_val_set.py 生成）
exec "$PY" -u -m scripts.label_abstract "$@"
