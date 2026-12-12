# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
PyInstaller 打包入口桩。

打包后为 windowed 模式（无控制台黑框），直接启动被控端 GUI。
所有 stdout/stderr 重定向到 %APPDATA%/RemoteOpsAI/agent.log，便于排错。
"""
import os
import sys
import traceback

# 打包后把项目根加入 sys.path
if getattr(sys, "frozen", False):
    _bundle = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    if _bundle not in sys.path:
        sys.path.insert(0, _bundle)

# 重定向输出到持久化日志（windowed 模式无控制台）
try:
    from core.runtime_paths import get_data_dir
    _log_path = os.path.join(get_data_dir(), "agent.log")
    sys.stdout = open(_log_path, "a", encoding="utf-8")
    sys.stderr = sys.stdout
except Exception:
    pass


def _excepthook(exc_type, exc_value, exc_tb):
    """全局异常钩子：frozen 下错误必须落盘，否则 windowed 无声失败。"""
    try:
        sys.stderr.write("UNCAUGHT_EXCEPTION:\n")
        traceback.print_exception(exc_type, exc_value, exc_tb, file=sys.stderr)
        sys.stderr.flush()
    except Exception:
        pass


def main():
    sys.excepthook = _excepthook
    try:
        from agent.agent_tray import main as tray_main
        tray_main()
    except Exception:
        try:
            traceback.print_exc()
            sys.stdout.flush()
        except Exception:
            pass


if __name__ == "__main__":
    main()
