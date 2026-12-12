@echo off
chcp 65001 >nul
REM 晋江市虹启智信息咨询工作室 / 飞扬研发中心 / 负责人 吴赐虹
title AI 远程运维控制台 - 控制端 App
cd /d "%~dp0"

REM 优先选用带 tkinter 的 Python 3.14；找不到则回退到 PATH 中的 python
set "PY=C:\Python314\python.exe"
if not exist "%PY%" set "PY=python"

echo 正在启动 AI 远程运维控制台（控制端 App）...
echo 使用的解释器: %PY%
echo.
"%PY%" controller\app.py
if errorlevel 1 (
  echo.
  echo [启动失败] 若提示缺少 tkinter，请改用 C:\Python314\python.exe 运行。
  pause
)
