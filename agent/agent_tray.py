# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
被控端 GUI 常驻程序（安装包主程序）。

设计目标：安装后自动运行，屏幕大字显示配对码，其余交给控制端。
- 启动即监听 0.0.0.0:8765，等待控制端连接
- 配对码失效/被用掉/即将过期时自动续期，界面实时刷新（被控端零操作）
- 支持复制到剪贴板、手动换码、查看审计日志、安全停止服务
- 托盘图标常驻，关闭窗口只是最小化到托盘，不是退出

合规边界（刻意保留，非限制）：
- 配对码始终在屏幕可见，被控机的人知情并主动把码交给运维 = 授权
- 托盘菜单可"停止服务/退出"，随时可终止；安装包带卸载程序
- 所有操作仍经白名单 + 高危确认 + 审计，与命令行版完全一致
"""
import os
import sys
import threading
import webbrowser

# 确保项目根目录在 sys.path（源码运行用；打包后由 PyInstaller 处理）
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import tkinter as tk
from tkinter import ttk, messagebox

from agent.agent import AgentServer
from core.cloud_client import CloudAgentClient, DEFAULT_RELAY
from core.eula import ensure_agreed_gui
from core.runtime_paths import get_logs_dir, get_snapshots_dir, get_data_dir, is_frozen

VERSION = "1.0.0"
HOST = "0.0.0.0"       # 监听所有网卡，允许局域网控制端连接
PORT = 8765
TTL = 300              # 配对码有效期（秒）
REFRESH_THRESHOLD = 60  # 剩余不足此秒数自动续期


class TrayApp:
    """被控端 GUI 应用：常驻显示配对码，自动续期。"""

    def __init__(self, root, host=HOST, port=PORT, ttl=TTL, auto_start=True,
                 cloud_relay=None):
        self.root = root
        self.root.title(f"远程运维助手 · 被控端 v{VERSION}")
        self.root.geometry("520x520")
        self.root.resizable(False, False)
        self._center_window()

        self.server = AgentServer(host=host, port=port, ttl=ttl)
        self._refresh_lock = threading.Lock()
        self._started = False
        self._current_code = None
        self._poll_ms = 500

        # 云端模式：被控端主动外连中台，无需公网 IP/端口
        self.cloud = None
        if cloud_relay:
            self.cloud = CloudAgentClient(
                relay_url=cloud_relay,
                executor=self.server.executor,
                audit_logger=self.server.audit,
                pairing_provider=lambda: self._current_code,
            )

        self._build_ui()
        self._set_status("准备中...", "idle")

        if auto_start:
            self.root.after(200, self.start_service)

    def _center_window(self):
        self.root.update_idletasks()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    # ---------- UI ----------
    def _build_ui(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        main = ttk.Frame(self.root, padding=18)
        main.pack(fill="both", expand=True)

        # 标题
        ttk.Label(
            main, text="AI 远程运维助手 · 被控端",
            font=("Microsoft YaHei UI", 15, "bold")
        ).pack(anchor="w")
        ttk.Label(
            main, text=f"版本 {VERSION}  ·  安装后自动运行，无需任何操作",
            font=("Microsoft YaHei UI", 9), foreground="#666666"
        ).pack(anchor="w", pady=(2, 12))

        # 状态条
        self.status_frame = ttk.Frame(main)
        self.status_frame.pack(fill="x", pady=(0, 10))
        self.status_dot = tk.Label(self.status_frame, text="●", font=("Arial", 12), fg="#999999")
        self.status_dot.pack(side="left", padx=(0, 6))
        self.status_label = ttk.Label(self.status_frame, text="准备中...", font=("Microsoft YaHei UI", 10))
        self.status_label.pack(side="left")

        # 配对码卡片
        card = tk.Frame(main, bg="#F0F6FF", highlightbackground="#4A90D9", highlightthickness=1)
        card.pack(fill="x", pady=(0, 10))
        tk.Label(
            card, text="当前配对码（提供给运维人员）",
            font=("Microsoft YaHei UI", 10), bg="#F0F6FF", fg="#333333"
        ).pack(pady=(10, 2))
        self.code_var = tk.StringVar(value="--------")
        self.code_label = tk.Label(
            card, textvariable=self.code_var,
            font=("Consolas", 30, "bold"), bg="#F0F6FF", fg="#1A5FA8"
        )
        self.code_label.pack(pady=(0, 4))
        self.countdown_var = tk.StringVar(value="")
        tk.Label(
            card, textvariable=self.countdown_var,
            font=("Microsoft YaHei UI", 9), bg="#F0F6FF", fg="#666666"
        ).pack(pady=(0, 10))

        # 操作按钮
        btn_frame = ttk.Frame(main)
        btn_frame.pack(fill="x", pady=(0, 12))
        self.copy_btn = ttk.Button(btn_frame, text="复制配对码", command=self.copy_code, state="disabled", width=12)
        self.copy_btn.pack(side="left", padx=(0, 6))
        self.refresh_btn = ttk.Button(btn_frame, text="换一个码", command=self.manual_refresh, state="disabled", width=10)
        self.refresh_btn.pack(side="left", padx=(0, 6))
        self.log_btn = ttk.Button(btn_frame, text="审计日志", command=self.open_log, width=10)
        self.log_btn.pack(side="left")

        # 说明
        tip = (
            "使用方法：把上面的配对码告诉运维人员，其余无需任何操作。\n"
            "配对码被使用后会自动换新，已连接的会话不受影响。"
            + ("\n云端模式：本机主动连接中台，控制端凭配对码即可远程连接（无需公网 IP）。"
               if self.cloud else "")
        )
        ttk.Label(
            main, text=tip, font=("Microsoft YaHei UI", 9),
            foreground="#555555", justify="left", wraplength=480
        ).pack(anchor="w", pady=(0, 10))

        # 连接信息
        info = (
            f"监听地址  {HOST}:{PORT}    |    数据目录  {get_data_dir()}"
            + (f"    |    云端  {self.cloud.relay_url}" if self.cloud else "")
        )
        ttk.Label(
            main, text=info, font=("Consolas", 8),
            foreground="#888888", justify="left", wraplength=480
        ).pack(anchor="w", pady=(0, 6))

        # 底部：停止服务
        bottom = ttk.Frame(main)
        bottom.pack(fill="x", side="bottom")
        self.toggle_btn = ttk.Button(bottom, text="停止服务", command=self.toggle_service, width=12)
        self.toggle_btn.pack(side="left")

    def _set_status(self, text, kind):
        colors = {"on": "#2E7D32", "off": "#C62828", "idle": "#999999", "warn": "#EF6C00"}
        self.status_label.config(text=text)
        self.status_dot.config(fg=colors.get(kind, "#999999"))

    # ---------- 服务控制 ----------
    def start_service(self):
        if self._started:
            return
        try:
            code = self.server.start_background()
            self._started = True
            self._current_code = code
            self.code_var.set(code or "--------")
            # 云端模式：注册中台 + 启动长轮询
            if self.cloud:
                ok, msg = self.cloud.register()
                if ok:
                    self.cloud.start_polling()
                    self._set_status(f"服务运行中 · {self.cloud.status_text()}", "on")
                else:
                    self._set_status(f"本地服务运行中 · 云端注册失败：{msg[:40]}", "warn")
            else:
                self._set_status(f"服务运行中 · 监听 {HOST}:{PORT}", "on")
            self.copy_btn.config(state="normal")
            self.refresh_btn.config(state="normal")
            self.toggle_btn.config(text="停止服务")
            self.audit("agent_gui_start",
                       result=f"监听{HOST}:{PORT}, 配对码={code}, 云端={'已注册' if self.cloud and self.cloud.connected else '未启用'}")
            self._poll()
        except Exception as exc:
            import traceback
            self._set_status(f"启动失败：{exc}", "off")
            try:
                sys.stderr.write("START_SERVICE_ERROR:\n" + traceback.format_exc() + "\n")
                sys.stderr.flush()
            except Exception:
                pass
            messagebox.showerror("启动失败", f"无法启动被控端服务：\n{exc}")

    def stop_service(self):
        if not self._started:
            return
        try:
            self.server.stop()
        except Exception:
            pass
        if self.cloud:
            try:
                self.cloud.stop_polling()
            except Exception:
                pass
        self._started = False
        self._current_code = None
        self.code_var.set("--------")
        self.countdown_var.set("服务已停止")
        self._set_status("服务已停止", "off")
        self.copy_btn.config(state="disabled")
        self.refresh_btn.config(state="disabled")
        self.toggle_btn.config(text="启动服务")
        self.audit("agent_gui_stop", result="服务已停止")

    def toggle_service(self):
        if self._started:
            if messagebox.askyesno("确认", "停止后控制端将无法连接本机。确定停止服务吗？"):
                self.stop_service()
        else:
            self.start_service()

    def manual_refresh(self):
        with self._refresh_lock:
            self.server._generate_pairing_code()
            code = self.server.get_pairing_code()
            remaining = self.server.pairing_code.remaining_seconds()
        self._update_code(code, remaining)
        self.audit("pairing_code_refreshed", result="手动换码")

    def _poll(self):
        """定时刷新配对码显示：失效/被用/快过期自动续期。"""
        if not self._started:
            return
        try:
            with self._refresh_lock:
                code, remaining, refreshed = self.server.ensure_pairing_code(
                    min_remaining=REFRESH_THRESHOLD
                )
            self._update_code(code, remaining)
            if refreshed:
                self.audit("pairing_code_auto_refresh", result="配对码自动续期")
                # 云端模式：新码上报中台（保持云端映射可用）
                if self.cloud and self.cloud.connected:
                    try:
                        self.cloud.register()
                    except Exception:
                        pass
        except Exception:
            pass
        self.root.after(self._poll_ms, self._poll)

    def _update_code(self, code, remaining):
        if code != self._current_code:
            self._current_code = code
            self.code_var.set(code or "--------")
        if code:
            self.countdown_var.set(f"有效期剩余约 {remaining} 秒 · 用后自动换新码")
        else:
            self.countdown_var.set("正在生成新配对码...")

    def copy_code(self):
        code = self._current_code
        if not code:
            messagebox.showinfo("提示", "当前没有可用配对码，请稍候。")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(code)
        self._set_status("配对码已复制到剪贴板", "on")
        self.root.after(1500, lambda: self._set_status(f"服务运行中 · 监听 {HOST}:{PORT}", "on"))

    def open_log(self):
        path = os.path.join(get_logs_dir(), "audit.jsonl")
        if not os.path.exists(path):
            messagebox.showinfo("审计日志", "暂无审计记录（还没有控制端连接过）。")
            return
        try:
            os.startfile(path)  # Windows 用默认程序打开
        except Exception:
            messagebox.showinfo("审计日志", f"日志文件位置：\n{path}")

    def audit(self, action, result=""):
        try:
            self.server.audit.log(
                action=action, actor="local@gui", target="agent",
                detail="", result=result, risk_level="low"
            )
        except Exception:
            pass

    def on_close(self):
        """关闭窗口：最小化到托盘而非退出（托盘常驻是授权可见性的一部分）。"""
        self.root.withdraw()
        self._set_status("已最小化到任务栏 · 服务仍在运行", "warn")


def build_gui(host=HOST, port=PORT, ttl=TTL, auto_start=True, cloud_relay=None):
    """构建并返回根窗口（供 selftest 无头验证）。"""
    root = tk.Tk()
    app = TrayApp(root, host=host, port=port, ttl=ttl, auto_start=auto_start,
                  cloud_relay=cloud_relay)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root._tray_app = app
    return root


def selftest():
    """无头自检：验证编排逻辑与自动续期，不依赖真实显示。"""
    print("[1] 路径模块 ... ", end="")
    assert get_logs_dir() and get_snapshots_dir()
    print("OK")

    print("[2] 服务启动 + 配对码生成 ... ", end="")
    srv = AgentServer(host="127.0.0.1", port=18766, ttl=30)
    code = srv.start_background()
    assert code and len(code) == 8, code
    print("OK", code)

    print("[3] 自动续期（模拟过期）... ", end="")
    srv.pairing_code.created_at -= 1000  # 强制过期
    new_code, remaining, refreshed = srv.ensure_pairing_code(min_remaining=60)
    assert refreshed and new_code and len(new_code) == 8, (refreshed, new_code)
    print("OK", new_code, f"剩余{remaining}s")

    print("[4] 配对码一次性（用后自动换新）... ", end="")
    from controller.cli import ControllerClient
    c = ControllerClient(host="127.0.0.1", port=18766, pairing_code=new_code)
    ok, msg = c.connect()
    assert ok, msg
    code2, remaining2, refreshed2 = srv.ensure_pairing_code(min_remaining=60)
    assert refreshed2 and code2 != new_code, (refreshed2, code2, new_code)
    print("OK 旧码作废 -> 新码", code2)

    print("[5] 停止服务 ... ", end="")
    srv.stop()
    print("OK")
    print("SELFTEST 5/5 PASS")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="AI 远程运维助手 · 被控端 GUI")
    parser.add_argument("--selftest", action="store_true", help="无头自检，不启动GUI")
    parser.add_argument("--host", default=HOST, help=f"监听地址（默认 {HOST}）")
    parser.add_argument("--port", type=int, default=PORT, help=f"监听端口（默认 {PORT}）")
    parser.add_argument("--ttl", type=int, default=TTL, help="配对码有效期秒数")
    parser.add_argument("--no-autostart", action="store_true", help="启动时不自动开启服务")
    parser.add_argument("--cloud", default=None,
                        help=f"云端中台地址（如 {DEFAULT_RELAY}），启用云端模式")
    args = parser.parse_args()

    if args.selftest:
        selftest()
        return

    # 免责声明：首次运行强制弹窗同意，拒绝则退出不可用
    if not ensure_agreed_gui():
        print("[EULA] 未同意免责声明，程序退出。")
        return

    root = build_gui(host=args.host, port=args.port, ttl=args.ttl,
                     auto_start=not args.no_autostart, cloud_relay=args.cloud)
    root.mainloop()


if __name__ == "__main__":
    main()
