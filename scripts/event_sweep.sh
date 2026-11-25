#!/usr/bin/env bash
# 事件采样一趟：抓 3 个事件词（按小时轮换）+ 给新图算感知哈希。
#
# 为什么要合并成一趟：事件词是「素材库」的入口，图和文必须一起长，
# 否则「同图复用」永远缺分母（图没哈希 = 比不了）。
#
# 用法：
#   bash scripts/event_sweep.sh              # 正常跑
#   bash scripts/event_sweep.sh --dry        # 只看抓什么
set -u
cd "$(dirname "$0")/.." || exit 1
source scripts/env.sh

WORDS=(火灾 爆炸 坍塌 塌方 车祸 溺水 中毒 燃气 失联 跳楼 山体滑坡 触电 掉落 窒息)
# date +%H 在 00~09 点会返回 "08" 这种带前导零的串，bash 的 $(( )) 会把它当八进制
# 解析，于是 08/09 直接报 "value too great for base"（实测 2026-11-23 08:05 这趟直接没跑）。
# 10# 前缀强制按十进制读。
H=$(( 10#$(date +%H) % 4 ))        # 0..3，每组 3~4 个词，四小时覆盖全部
IDX=$(( H * 3 ))
PICK="${WORDS[$IDX]},${WORDS[$((IDX+1))]},${WORDS[$((IDX+2))]}"

echo "[$(date '+%m-%d %H:%M:%S')] 事件采样 · $PICK"
"$PY" -u -m scripts.sample_events --words "$PICK" 2>&1 | tail -5
"$PY" -m scripts.sched beat event >/dev/null 2>&1

echo "[$(date '+%m-%d %H:%M:%S')] 图片哈希"
# --ocr：新图要同时算 dHash 与 OCR 文字指纹。只算 dHash 的话，新采的事件图
# 进不了「截图转述」的比对（那条线按图内文字聚类），等于采样白采一半。
"$PY" -u -m scripts.hash_pics --days 3 --limit 80 --ocr --write 2>&1 | tail -3
