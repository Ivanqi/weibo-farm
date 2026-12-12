#!/usr/bin/env bash
# 改动后的出门检查（Preflight）。
#
# 为什么有这个东西：2026-11-28~29 两天里，"命令 exit 0 但结果错"的事故反复出现
# （整段静默变空、字段名写错、str.replace 打在改名保留的旧函数上、改了代码没重载）。
# 这些都不是靠"下次小心"能解决的，必须有一个固定的、可执行的出口检查。
#
# 用法：
#   bash scripts/preflight.sh              # 快速：语法 + schema + 今日卡内容
#   bash scripts/preflight.sh --full       # 再加全量测试（约 6~10 分钟）
#   bash scripts/preflight.sh --card a.md  # 只体检指定卡
set -u

cd "$(dirname "$0")/.." || exit 1
# shellcheck disable=SC1091
source scripts/env.sh

DAY="$(date +%Y%m%d)"
FULL=0
CARDS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --full) FULL=1 ;;
    --card) shift; CARDS+=("$1") ;;
    --day) shift; DAY="$1" ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
  shift
done

fail=0
step() { printf '\n=== %s ===\n' "$1"; }

step "1/6 语法（所有 .py 能编译）"
if "$PY" - <<'EOF'
import compileall, sys
ok = compileall.compile_dir("src", quiet=2) and compileall.compile_dir("scripts", quiet=2)
sys.exit(0 if ok else 1)
EOF
then echo "✓ 语法通过"; else echo "✗ 语法失败"; fail=1; fi

step "2/6 字段登记（mongo_schema --check）"
if "$PY" -u scripts/mongo_schema.py --check 2>&1 | tail -2 \
   | grep -q "所有字段都有说明" ; then
  echo "✓ 字段都有登记"
else
  echo "✗ 有未登记字段（上面是 --check 的尾部）"
  fail=1
fi

step "3/6 字段契约（R22 库侧：类型 / 时间语义 / 别名互斥）"
_fc_log="$(mktemp)"
if WF_LANE=other "$PY" -u -m scripts.field_contract >"$_fc_log" 2>&1; then
  _nd=$(grep -c "^  – " "$_fc_log" 2>/dev/null | tr -d "
"); echo "✓ 字段契约通过（无数据 ${_nd:-0} 条，不算错）"
else
  echo "✗ 字段契约有问题："
  grep -E "^  ✗|^字段|^契约" "$_fc_log" | head -12
  fail=1
fi
rm -f "$_fc_log"

step "4/6 卡片内容（结构 / 密度 / 死链接）"
if [ ${#CARDS[@]} -gt 0 ]; then
  "$PY" -u -m scripts.card_verify "${CARDS[@]}" || fail=1
else
  "$PY" -u -m scripts.card_verify --day "$DAY" || fail=1
fi

step "5/6 常驻是否在跑旧代码"
if bash scripts/daemons.sh status 2>&1 | grep -qE "⚠"; then
  # 注意：新增一个**独立工具脚本**（比如本次的 patch_fn.py）也会让 code_md5 变，
  # 全部常驻都会显示「⚠ N 个文件更新」，但它们其实不 import 那个文件。
  # 所以这里只提醒、不判失败；要不要重载交给 `daemons.sh ensure --reload`。
  echo "⚠ 有进程显示文件更新（新增独立脚本也会触发）—— 跑一次 ensure --reload 再上线"
  bash scripts/daemons.sh status 2>&1 | grep -E "⚠" | head -4
  CARDS=()
else
  echo "✓ 没有进程在跑旧代码"
fi

step "6/6 裸 except: pass（优先批 11 个模块，R21）"
if "$PY" -u -m scripts.except_audit --check 2>&1 | tail -3; then
  echo "✓ 优先批没有裸 except: pass"
else
  fail=1
fi

# ── 7/7 渲染层字段契约（R23）─────────────────────────────────────────────
echo "[7/7] 渲染层字段契约"
"$PY" -u -m scripts.render_contract --check || fail=1

# ── 8/8 静默降级检查（R41）───────────────────────────────────────────────
# except 里只 print = 失败被吞，卡照出、数据没进来。2026-11-30~12-08 栽了四次。
echo "[8/8] 静默降级检查"
"$PY" -u -m scripts.check_silent_except --path src || fail=1   # 注意是 fail（小写）：大写的 FAIL 从来没人读，于是「✗ 19 个未声明键」也会打印「preflight 通过」
"$PY" -m scripts.check_silent_except --resident || fail=1   # 同一行注释：大写的 FAIL 没人读，所以这里用 fail

# ── 9/9 被吞异常指纹（R46）───────────────────────────────────────────────
# 记了不看等于没记：38,558 条被吞异常里 99% 只有 8 个指纹，最老的一个躺了 3 天
# 才被发现（OCR 合并路径一直是空）。这里只对「近 24h 新出现的指纹」报警，
# 存量缺陷在 docs/skip_baseline.json 里登记，不会天天红。
echo "[9/9] 被吞异常指纹（R46）"
# 注意：不能写成 `... | tail -6 || fail=1` —— 管道的退出码是 tail 的，永远 0。
if _st=$("$PY" -u -m scripts.skip_triage --check --days 1 --min-n "${SKIP_MIN_N:-200}" 2>&1); then
  printf '%s\n' "$_st" | tail -3
else
  printf '%s\n' "$_st" | tail -10
  fail=1
fi

if [ "$FULL" = "1" ]; then
  step "附加：全量测试"
  "$PY" -m tests._runner 2>&1 | tail -2 || fail=1
fi

printf '\n'
if [ "$fail" = "0" ]; then
  echo "preflight 通过"
  # 只有「全量」（含测试）才算验证过：快速模式只是体检，不记戳（H 类：改完没验证）
  if [ "$FULL" = "1" ]; then
    "$PY" -u -m scripts.edit_guard --stamp --note "preflight --full" || true
  else
    echo "（快速模式不记验证戳；要清掉 H 类提醒请跑 --full）"
  fi
else
  echo "preflight 未通过 —— 上面的 ✗ 是必须修掉的，不是风格问题"
fi
exit "$fail"

# img 清洗只许一处（R4）：除 mongo_store.py 外任何 .py 出现 "<img" 都说明有人另写了一份
_bad_img=$(grep -rl "<img" src scripts --include="*.py" 2>/dev/null | grep -v "src/mongo_store.py" || true)
if [ -n "$_bad_img" ]; then
  echo "✗ img 清洗分散在多处：$_bad_img"
else
  echo "✓ img 清洗只许一处"
fi
