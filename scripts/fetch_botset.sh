#!/usr/bin/env bash
# 拉 Cresci-2017（带标注的 Twitter 水军数据集），用于验证「机械节奏」
# 和「注册时间集中度」两个特征。见 scripts/probe_botset.py 的 docstring。
#
# 为什么是 Cresci-2017 而不是 TwiBot-20/22：
#   - TwiBot-20 官方发布在 Google Drive，本机不可达
#   - TwiBot-22 的 user.json 在 Zenodo 上 782MB，实测限速 17KB/s（要 13 小时）
#   - Cresci-2017 在 Kaggle 公开 API 上无需认证即可下载（实测 HTTP 200），
#     而且它的 user.csv 带 created_at、tweets.csv 带时间戳，两个特征都能验
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
source scripts/env.sh

DEST="data/botset"
mkdir -p "$DEST"
cd "$DEST"

URL="https://www.kaggle.com/api/v1/datasets/download/hashemalsalmi/cresci-2017"

if [ ! -f cresci.zip ]; then
  echo "下载 Cresci-2017（约 335MB）..."
  curl -L --max-time 3600 -o cresci.zip "$URL"
fi
ls -lh cresci.zip

if [ ! -d cresci ]; then
  echo "解压..."
  "$PY" - <<'EOF'
import zipfile, pathlib
z = zipfile.ZipFile("cresci.zip")
names = z.namelist()
print(f"  压缩包内 {len(names)} 个文件")
# 顶层目录可能是 cresci-2017/ 也可能是散开的，统一落到 cresci/
tops = {n.split("/")[0] for n in names if "/" in n}
print(f"  顶层目录: {sorted(tops)[:8]}")
z.extractall("_raw")
root = pathlib.Path("_raw")
inner = [p for p in root.iterdir() if p.is_dir()]
src = inner[0] if len(inner) == 1 else root
if pathlib.Path("cresci").exists():
    print("  cresci/ 已存在，跳过移动")
else:
    src.rename("cresci")
print("  就绪:", src)
EOF
fi

echo
echo "跑分析："
"$PY" -u scripts/probe_botset.py
