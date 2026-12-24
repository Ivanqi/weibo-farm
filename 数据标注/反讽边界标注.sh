#!/usr/bin/env bash
# 反讽「边界」标注入口 —— 专门标三类说不清的情况（反问 / 转述 / 脏话质问）。
#
# 与 反讽标注.sh 的区别：那个标的是「整帖是不是反讽」（313 条事件集），
# 这个标的是「这三类边界算不算反讽」，用来决定 mock 判据要不要放行它们。
#
# 用法：
#   bash 反讽边界标注.sh            继续标
#   bash 反讽边界标注.sh --stat     进度 + 分组阳性率
#   bash 反讽边界标注.sh --guide    判定标准
#   bash 反讽边界标注.sh --limit 30 先标 30 条试手感
#
# 五个键：1 不是反讽  2 不太像  3 证据不足  4 反讽（弱）  5 反讽（强）
#         s 跳过  u 撤销  q 保存退出
#
# 任务在 data/intent/mock_tasks.tsv，标签写 data/intent/mock_labels.jsonl。
# 没有任务文件时自动生成（反问 50 / 转述 50 / 脏话 50 / 对照 25）。
set -e
cd "/d/代码/talk/weibo-farm" || exit 1
source scripts/env.sh

if [ ! -f "data/intent/mock_tasks.tsv" ] && [ "$1" != "--guide" ]; then
  echo "生成任务…"
  "$PY" -u -m scripts.build_mock_tasks
fi

exec "$PY" -u -m scripts.label_mock "$@"
