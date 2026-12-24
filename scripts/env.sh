#!/usr/bin/env bash
# 项目环境 —— 仅限 Git Bash 使用。
#
# 调用约定（唯一正确形式）：
#   & $bash -lc @'
#   cd "/d/代码/talk/weibo-farm"
#   source scripts/env.sh
#   "$PY" -u scripts/xxx.py
#   '@
#
# 禁止用 PowerShell / pwsh 跑本项目任何命令：引号、$ 展开、路径分隔符、编码都会出问题。
# 详见 D:\代码\talk\AGENTS.md 第 0 节。

# 本机没有可用系统 python（PATH 里只有 WindowsApps stub），固定用 harness 自带这份
export PY="C:/Users/dell/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe"
export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1

# 项目根（脚本放在哪都能 cd 回根）
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

# 让直接执行 scripts/xxx.py 时也能 import src，并让 sitecustomize 自动加载脚本计数钩子
case ":${PYTHONPATH:-}:" in
  *":$PWD:"*) ;;
  *) export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}" ;;
esac

# 自检：PY 不存在时立刻报错，不要等到 import 失败
if [ ! -f "$PY" ]; then
  echo "[env.sh] 找不到 python: $PY" >&2
  return 1 2>/dev/null || exit 1
fi

# shell 入口计数：被 scripts/*.sh 脚本 source 时记录调用者一次。
# env.sh 自身是环境库，不计数；同一 shell 进程只记一次；计数失败不影响脚本。
_wf_usage_caller="${BASH_SOURCE[1]:-}"
if [ -n "$_wf_usage_caller" ] && [ -z "${_WF_USAGE_SHELL_RECORDED:-}" ] \
   && [ "${WF_USAGE_DISABLE:-}" != "1" ]; then
  case "$(basename "$_wf_usage_caller")" in
    env.sh) ;;
    *)
      # 不 export：子 shell/子进程各自执行新脚本时仍应分别计数。
      _WF_USAGE_SHELL_RECORDED=1
      "$PY" -c 'import sys; from src.script_usage import record_shell_entry; record_shell_entry(sys.argv[1])' \
        "$_wf_usage_caller" >/dev/null 2>&1 || true
      ;;
  esac
fi
unset _wf_usage_caller
