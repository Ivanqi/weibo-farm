#!/usr/bin/env bash
# 狗哨人工判定（验证三判据准不准）。
#
# 为什么需要：现在「狗哨 3/3」「疑似狗哨 2/3」全是未经验证的统计量 ——
# 三判据量的是「大家是不是在骂同一批人、用同一套前提」，
# 分不出「自发众怒」和「有人组织的引导」。判完 50 条才有 precision。
#
# 用法：
#   bash 狗哨判定.sh             从中断处接着判
#   bash 狗哨判定.sh --stat      进度 + 分布
#   bash 狗哨判定.sh --eval      系统判据 vs 人工判定（precision / recall）
#   bash 狗哨判定.sh --guide     看判断规范
#   bash 狗哨判定.sh --all       从头重判
#   bash 狗哨判定.sh --limit 5   先判 5 条试手感
#
# 五个键：1 不是  2 说不清  3 证据不足  4 像有人在带  5 明显在带
#         s 保存退出   u 回退上一条   k 看规范
#
# 判定结果：data/whistle/labels.jsonl（每 5 条自动落盘）
cd "/d/代码/talk/weibo-farm" || exit 1
source scripts/env.sh

exec "$PY" -u -m scripts.label_whistle "$@"
