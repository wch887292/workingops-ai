#!/bin/bash
# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
# WorkingOps 被控端一键运行（macOS 双击版）
# 双击本文件即可运行（终端会打开并显示配对码）。
# 首次使用请在终端执行一次：chmod +x "WorkingOps Agent.command"

# 切到脚本所在目录
cd "$(dirname "$0")"

# 找 Python 3
PY=""
for CAND in python3 python; do
    if command -v "$CAND" >/dev/null 2>&1; then
        VER=$("$CAND" -c 'import sys; print(sys.version_info[0])' 2>/dev/null || echo 0)
        if [ "$VER" = "3" ]; then
            PY="$CAND"
            break
        fi
    fi
done

if [ -z "$PY" ]; then
    echo "[WorkingOps] 未找到 Python 3。"
    echo "  请安装：brew install python3  或从 https://www.python.org 下载安装。"
    echo ""
    echo "按回车关闭窗口..."
    read -r
    exit 1
fi

echo "[WorkingOps] macOS 被控端启动中..."
echo "[WorkingOps] 首次运行会要求同意免责声明（必须同意才能使用）。"
echo ""

# 云端模式运行（终端显示配对码；Ctrl+C 停止）
"$PY" workingops_agent_cloud.py "$@"

# 结束后等待用户回车，避免窗口立即关闭
echo ""
echo "按回车关闭窗口..."
read -r
