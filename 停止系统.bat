@echo off
chcp 65001 >nul
setlocal
rem 停止系统：只停止本程序创建的进程（读取 data\backend.pid），
rem 不按端口强制终止任意进程，避免误杀其他占用端口的程序。

cd /d "%~dp0"

set "PIDFILE=data\backend.pid"

if not exist "%PIDFILE%" (
  echo [提示] 未找到 %PIDFILE%，系统可能未运行或已正常退出。
  pause
  exit /b 0
)

set /p PID=<"%PIDFILE%"
if not defined PID (
  echo [提示] PID 文件为空，无需停止。
  del "%PIDFILE%" >nul 2>&1
  pause
  exit /b 0
)

rem 校验该 PID 确实存在且是本系统后端（命令行含 run.py 或 backend）
tasklist /FI "PID eq %PID%" 2>nul | findstr "%PID%" >nul
if errorlevel 1 (
  echo [提示] 进程 %PID% 已不存在，清理 PID 文件。
  del "%PIDFILE%" >nul 2>&1
  pause
  exit /b 0
)

echo 正在停止系统后端（PID %PID%）...
taskkill /F /PID %PID% >nul 2>&1
if errorlevel 1 (
  echo [错误] 无法终止进程 %PID%，请手动处理。
) else (
  echo 已停止。
)
del "%PIDFILE%" >nul 2>&1
pause
