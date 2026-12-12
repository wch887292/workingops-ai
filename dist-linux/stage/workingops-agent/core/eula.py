# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
免责声明（EULA）模块：全链路强制同意。

四道关卡：
1. Windows 安装包：NSIS 许可页（installer.nsi 已实现）
2. 被控端 GUI：首次运行弹窗（agent_tray.py 调用本模块）
3. 控制端 CLI/App：首次运行交互同意（controller 调用本模块）
4. 云端校验：register/connect/diagnose 校验 eula_version（cloud_relay.py）

同意记录落盘：{data_dir}/eula.json = {version, agreed_at}
版本升级后必须重新同意。
"""

import json
import os
import time
from datetime import datetime

from core.runtime_paths import get_data_dir

# ===== EULA 当前版本（升级文案后递增）=====
EULA_VERSION = "1.0.0"

EULA_TEXT = """【WorkingOps AI 远程运维助手 · 免责声明与使用协议】

一、工具性质
本工具为「授权式远程运维助手」，仅可在您本人拥有管理权限、或已获得
设备所有人书面授权的设备上使用。禁止用于任何未经授权的设备。

二、AI 自动执行风险
本工具借助 AI 技术自动诊断故障并执行修复命令。AI 可能出现误判、
误操作，导致程序异常、数据丢失、系统故障等后果。使用前请备份
重要数据。您理解并同意：因 AI 误判或误操作造成的损失，由使用者
自行承担，开发者不承担由此产生的任何责任。

三、合规底线
禁止利用本工具实施任何未授权访问、入侵、破坏、窃取数据等违法行为。
所有操作均记录审计日志，可追溯。

四、数据与隐私
本工具不收集、不上传您的个人隐私数据。诊断与执行记录仅用于
故障修复与安全审计。

五、接受
点击「同意并继续」即表示您已完整阅读并接受上述全部条款。
不同意者请点击「拒绝」，工具将退出且不可使用。

版本：""" + EULA_VERSION + """

晋江市虹启智信息咨询工作室 · 飞扬研发中心 · 负责人 吴赐虹
"""


def _eula_file():
    """同意记录文件路径。"""
    return os.path.join(get_data_dir(), "eula.json")


def load_agreement():
    """读取同意记录。返回 dict 或 None。"""
    try:
        with open(_eula_file(), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def is_agreed():
    """检查当前版本是否已同意。"""
    rec = load_agreement()
    return bool(rec) and rec.get("version") == EULA_VERSION


def record_agreement():
    """记录同意（版本 + 时间）。"""
    path = _eula_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rec = {
        "version": EULA_VERSION,
        "agreed_at": time.time(),
        "agreed_at_str": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False, indent=2)
    return rec


def ensure_agreed_gui(parent=None):
    """GUI 场景：弹窗强制同意。返回 True=已同意，False=拒绝。"""
    import tkinter as tk
    from tkinter import messagebox

    if is_agreed():
        return True

    root = tk.Tk() if parent is None else tk.Toplevel(parent)
    root.withdraw()

    result = {"agreed": False}
    dlg = tk.Toplevel(root)
    dlg.title("免责声明与使用协议")
    dlg.geometry("560x420")
    dlg.grab_set()
    dlg.attributes("-topmost", True)

    txt = tk.Text(dlg, wrap="word", font=("微软雅黑", 10))
    txt.insert("1.0", EULA_TEXT)
    txt.config(state="disabled")
    txt.pack(fill="both", expand=True, padx=10, pady=(10, 5))

    def on_agree():
        result["agreed"] = True
        record_agreement()
        dlg.destroy()

    def on_reject():
        dlg.destroy()

    btn_frame = tk.Frame(dlg)
    btn_frame.pack(pady=8)
    tk.Button(btn_frame, text="同意并继续", width=14, command=on_agree,
              font=("微软雅黑", 10, "bold")).pack(side="left", padx=8)
    tk.Button(btn_frame, text="拒绝退出", width=12, command=on_reject,
              font=("微软雅黑", 10)).pack(side="left", padx=8)

    dlg.protocol("WM_DELETE_WINDOW", on_reject)
    dlg.wait_window(dlg)
    root.destroy()
    return result["agreed"]


def ensure_agreed_cli(auto_yes=False):
    """CLI 场景：交互式同意。返回 True=已同意，False=拒绝。

    auto_yes=True 时跳过交互（等价于 --yes-eula 显式传参）。
    """
    if is_agreed():
        return True
    print("=" * 60)
    print(EULA_TEXT)
    print("=" * 60)
    if auto_yes:
        record_agreement()
        print("[EULA] 已记录同意（--yes-eula）")
        return True
    ans = input("是否同意以上条款？(yes/no): ").strip().lower()
    if ans in ("y", "yes"):
        record_agreement()
        print("[EULA] 已记录同意")
        return True
    print("[EULA] 未同意，工具退出。")
    return False
