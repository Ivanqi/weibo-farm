' 计划任务的无窗口启动器（2026-12-01）
'
' 为什么需要它
' ------------
' `schtasks /SC MINUTE` 直接在交互会话里启动 `bash.exe`，而 bash 是控制台程序，
' Windows 会给它分配一个可见的控制台窗口；`daemons.sh` 里每个 `nohup ... &`
' 拉起一个常驻进程，实测一次 ensure 会闪 **5 个黑窗口**（monitor / cascade /
' hot / event / threads 各一个）。这些窗口不影响功能，但每 10 分钟弹一次很烦。
'
' 关键区分（别再走弯路）：
'   `python x.py > /dev/null 2>&1 &`  只丢弃 **stdout/stderr**，管不到窗口 ——
'   窗口是 CreateProcess 时由 Windows 分配的控制台，不是输出流。
'   而本仓库的常驻进程**本来就各自重定向到日志**
'   （`daemons.sh` 里 `nohup "$PY" ... >> "$LOG" 2>&1`），
'   所以再加 `> /dev/null` 不但不消窗口，还会把能排查问题的那份日志覆盖掉。
'
' 用法
' ----
'   schtasks /Create /TN "WeiboFarmDaemons" /TR "wscript.exe //B //Nologo \"D:\代码\talk\weibo-farm\scripts\ensure_daemons.vbs\"" /SC MINUTE /MO 10 /F
'
' `//B` = 批处理模式（脚本本身不弹错窗），`0` = 隐藏窗口，`False` = 不等它结束。

Option Explicit

Dim sh, cmd
Set sh = CreateObject("WScript.Shell")

' -lc 后面整段用双引号包裹；VBS 里双引号要写成两个。
cmd = """C:\Program Files\Git\bin\bash.exe"" -lc ""/d/代码/talk/weibo-farm/scripts/ensure_daemons.sh"""

' 0 = 隐藏窗口；False = 不等待返回（计划任务立刻就结束，不会挂住）
sh.Run cmd, 0, False
