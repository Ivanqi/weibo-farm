#!/usr/bin/env bash
# 反讽标注启动器（313 条）。
#
# 为什么需要这个文件：本机 PATH 里的 `python` 是 WindowsApps 的假壳 ——
# 跑起来不报错、不输出、直接退出，看起来像「执行没反应」。
# 必须用 harness 自带的那个（scripts/env.sh 里的 $PY）。
#
# 用法：
#   bash 反讽标注.sh               从中断处接着标（推荐）
#   bash 反讽标注.sh --stat        进度 + 分布 + 节奏
#   bash 反讽标注.sh --eval        标完算无偏 F1（这是唯一目的）
#   bash 反讽标注.sh --guide       看判断规范
#   bash 反讽标注.sh --all         从头重标
#   bash 反讽标注.sh --limit 50    先标 50 条试手感
#
# 五个键：1 不反讽  2 不太可能  3 证据不足  4 弱反讽  5 强反讽
#         s 保存退出   u 回退上一条   k 看规范
#
# 标完的文件：data/irony/labels_events.jsonl
# 每 10 条自动落盘，Ctrl-C 不会丢。
cd "/d/代码/talk/weibo-farm" || exit 1
source scripts/env.sh

# 不传 --tasks：scripts/label_irony.py 默认就读 data/irony/tasks_events.tsv，
# 标完写 data/irony/labels_events.jsonl。
# 显式传 --tasks 会把 LABELS 改成「任务文件名_labels.jsonl」—— 那是为了换数据集用的，
# 日常标注别传，否则 --stat 会看到 0 条。
exec "$PY" -u -m scripts.label_irony "$@"
