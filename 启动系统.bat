@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
rem 一键启动：工业图像异常检测与智能复核系统 V4.1
rem 自动探测 Python 环境，不再硬编码本机绝对路径。

cd /d "%~dp0"

rem ---- 1. 探测 Python 解释器 ----
set "PYTHON="
for %%e in ("D:\miniconda\envs\industrial-ad\python.exe" "C:\ProgramData\miniconda3\envs\industrial-ad\python.exe" "%USERPROFILE%\miniconda3\envs\industrial-ad\python.exe" "%USERPROFILE%\anaconda3\envs\industrial-ad\python.exe") do (
  if not defined PYTHON if exist %%e set "PYTHON=%%~e"
)
if not defined PYTHON (
  where python >nul 2>&1 && (set "PYTHON=python") || (set "PYTHON=")
)

if not defined PYTHON (
  echo [错误] 未找到可用的 Python 环境。
  echo   1^) 请先安装 Python 3.11 并执行：python -m pip install -r requirements.txt
  echo   2^) 或创建 conda 环境 industrial-ad 并安装依赖后重试。
  echo   （也可用文本编辑器修改本脚本的探测路径。）
  pause
  exit /b 1
)
echo [信息] 使用 Python：%PYTHON%

rem ---- 2. 检查依赖 ----
"%PYTHON%" -c "import starlette, uvicorn, numpy, PIL" >nul 2>&1
if errorlevel 1 (
  echo [错误] 缺少后端依赖，请先安装：
  echo   "%PYTHON%" -m pip install -r requirements.txt
  pause
  exit /b 1
)

rem ---- 3. 检查模型目录（相对路径 ..\03_演示系统\ICLRA）----
"%PYTHON%" -c "import sys;sys.path.insert(0,'.');from backend import config;config.ensure_model_root()" >nul 2>&1
if errorlevel 1 (
  echo [错误] 模型目录缺失或配置错误。
  echo   请检查 models_config\config.json 中 model_root 是否正确指向原工程 ICLRA 目录
  echo   （默认相对路径 ..\03_演示系统\ICLRA）。
  echo   缺失文件：demo\adapter.npy、demo\reference.npy、backbone 权重、src 源码。
  pause
  exit /b 1
)

echo ============================================
echo   工业图像异常检测与智能复核系统 V4.1
echo ============================================
echo 正在启动后端服务（http://127.0.0.1:8797）...
echo 首次推理会自动加载模型，请稍候数秒。
echo 浏览器将自动打开；如未打开请手动访问上述地址。
start "" http://127.0.0.1:8797
"%PYTHON%" run.py
pause
