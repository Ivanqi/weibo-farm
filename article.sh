#!/usr/bin/env bash
# 「点评 + 原帖截图」二创线：选帖 → 写点评 → 出图 → 定时发布
#
#   bash article.sh draft -n 3      出 3 条草稿，等你过目（每天 11:40 自动跑）
#   bash article.sh queue           看队列：draft 是待审、ready 是已放行
#   bash article.sh ok <mid>        放行一条草稿（→ ready，到点才发）
#   bash article.sh drop <mid>      扔掉一条草稿
#   bash article.sh make            选一条、写点评、出图（直接 ready，人工临时用）
#   bash article.sh make --dry      只看会选谁
#   bash article.sh queue           看队列（ready / posted）
#   bash article.sh post            按档位发一条（含防封闸门）
#   bash article.sh post --dry      只看发什么
#   bash article.sh log             看今天发了几条
#
# 小红书（同一份内容，改写成小红书口径：标题 ≤20 字、标签 5~10 个、3:4 竖图）：
#   bash article.sh xhs             给最近一条生成图文包（文案 + 1.png 封面 + 2.png 原帖）
#   bash article.sh xhs-post        填进小红书创作页（默认只填，加 --publish 才点发布）
#
# 发布节奏由 Windows 计划任务 WeiboFarmPost 触发（12:30 / 21:00 / 22:00），
# 单条闸门在 scripts/post_slot.py 的 guard()：每天 ≤3、间隔 ≥40 分钟、
# 健康分 ≥60、登录态必须有效、连吃两次 403 就收工。
set -uo pipefail
cd "$(dirname "$0")" || exit 1
source scripts/env.sh
export WF_LANE="${WF_LANE:-other}"
export PYTHONIOENCODING=utf-8

cmd="${1:-make}"
shift || true

case "$cmd" in
  make)  exec "$PY" -u -m scripts.make_post "$@" ;;
  draft) exec "$PY" -u -m scripts.make_post --draft "$@" ;;
  ok)    exec "$PY" -u -m scripts.post_slot --ok "$@" ;;
  drop)  exec "$PY" -u -m scripts.post_slot --drop "$@" ;;
  post)  WF_LANE="${WF_LANE_ACT:-act}" exec "$PY" -u -m scripts.post_slot "$@" ;;
  queue) exec "$PY" -u -m scripts.post_slot --list "$@" ;;
  log)   exec "$PY" -u -m scripts.post_slot --log "$@" ;;
  outcome) exec "$PY" -u -m scripts.backfill_publish "$@" ;;
  xhs)   exec "$PY" -u -m scripts.xhs_pack --latest 1 "$@" ;;
  mdimg|长图)
      exec "$PY" -m scripts.md_image "$@"
      ;;
  buzz|热搜) exec "$PY" -u -m scripts.evidence_buzz --word "$@" ;;
  claim|说法) exec "$PY" -u -m scripts.claim_card "$@" ;;
  xhs-login) exec "$PY" -u -m scripts.xhs_login "$@" ;;
  xhs-post | xhspost) exec "$PY" -u -m scripts.xhs_post "$@" ;;
  *)
    echo "用法：bash article.sh {make|post|queue|log|outcome|buzz|claim|xhs|xhs-login|xhs-post} [参数]"
    exit 2
    ;;
esac
