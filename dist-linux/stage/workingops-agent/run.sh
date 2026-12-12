#!/bin/sh
# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
# WorkingOps 被控端一键运行（Linux）
# 用法：./run.sh [--cloud https://klai.top/workingops] [--ttl 300]
# 无需安装客户端：纯 Python 标准库，解压即运行。

set -e

# 找 Python 3（优先 python3）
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
    echo "[WorkingOps] 未找到 Python 3。请先安装："
    echo "  Ubuntu/Debian : sudo apt install -y python3"
    echo "  CentOS/RHEL   : sudo yum install -y python3"
    echo "  Fedora        : sudo dnf install -y python3"
    exit 1
fi

echo "[WorkingOps] 使用 $PY ($( $PY --version 2>&1 ))"
echo "[WorkingOps] 首次运行会弹出免责声明，必须同意才能使用。"
echo ""

# 切到脚本目录（保证模块导入正确）
cd "$(dirname "$0")"

# 被控端命令行模式（无 GUI，终端显示配对码）
exec "$PY" agent/agent.py --host 0.0.0.0 --port 8765 "$@"
