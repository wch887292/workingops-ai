@echo off
chcp 65001 >nul
REM 晋江市虹启智信息咨询工作室 / 飞扬研发中心 / 负责人 吴赐虹
title AI 远程运维助手 - 被控端 Agent
cd /d "%~dp0"

REM 被控端无需 GUI，任意 Python 3.10+ 均可
set "PY=C:\Python314\python.exe"
if not exist "%PY%" set "PY=python"

echo 正在启动被控端 Agent...
echo 使用的解释器: %PY%
echo 启动后请记下屏幕显示的配对码，提供给运维人员。
echo 随时可按 Ctrl+C 断开并停止。
echo.
"%PY%" agent\agent.py --host 0.0.0.0 --port 8765
pause
