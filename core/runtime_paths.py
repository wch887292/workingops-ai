# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
运行时路径解析模块。

源码运行时：数据目录 = 项目根目录（便于开发调试、自检）。
PyInstaller 打包后：数据目录 = %APPDATA%/RemoteOpsAI（持久化，退出不丢）。

这是 exe 化的关键适配：打包后 __file__ 指向临时解压目录 _MEIPASS，
若继续用它定位日志/快照，程序退出即被系统清理，审计留痕会全部丢失。
"""
import os
import sys


def is_frozen():
    """是否运行在 PyInstaller 打包环境中。"""
    return getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS")


def get_data_dir():
    """返回可持久化的数据根目录，并确保其存在。"""
    if is_frozen():
        # 打包运行：写入用户AppData，无需管理员权限，卸载时可单独清理
        if sys.platform == "win32":
            base = os.environ.get("APPDATA") or os.path.expanduser("~")
        else:
            base = os.path.expanduser("~")
        data_dir = os.path.join(base, "RemoteOpsAI")
    else:
        # 源码运行：项目根目录
        data_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(data_dir, exist_ok=True)
    return data_dir


def get_logs_dir():
    """审计日志目录。"""
    d = os.path.join(get_data_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    return d


def get_snapshots_dir():
    """快照/备份目录。"""
    d = os.path.join(get_data_dir(), "snapshots")
    os.makedirs(d, exist_ok=True)
    return d
