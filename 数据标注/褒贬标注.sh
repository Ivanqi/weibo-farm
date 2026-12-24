#!/usr/bin/env bash
# 「夸 / 骂」二选一标注入口（比反讽五分判定稳，见 docs/rules.md R30）。
#
# 用法：
#   bash 褒贬标注.sh              继续标
#   bash 褒贬标注.sh --stat       进度 + 分组（夸/骂/反问/对照 各被判成骂的比例）
#   bash 褒贬标注.sh --guide      判定标准
#   bash 褒贬标注.sh --limit 30   先标 30 条
#
# 键位：1 夸  2 骂  3 证据不足  0 判不出  s 跳过  u 撤销  q 保存退出
# 任务 data/intent/praise_tasks.tsv，标签 data/intent/praise_labels.jsonl。
set -e
cd "/d/代码/talk/weibo-farm" || exit 1
source scripts/env.sh

if [ ! -f "data/intent/praise_tasks.tsv" ] && [ "$1" != "--guide" ]; then
  echo "生成任务…"
  "$PY" -u -m scripts.build_praise_tasks --per 60
fi

exec "$PY" -u -m scripts.label_praise "$@"
