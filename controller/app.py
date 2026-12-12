# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
控制端桌面 App（GUI）。

一款配套的图形化远程运维控制台，让运维人员用一句话即可完成远程诊断修复。
复用 core 诊断引擎 与 ControllerClient 通信层，零第三方依赖（tkinter 标准库）。

功能：
1. 连接配置：被控端地址/端口/配对码，一键连接并检测在线状态
2. 一句话修复：输入自然语言故障描述，生成结构化诊断计划
3. 计划展示：分诊断/修复/验证三阶段显示步骤、命令、风险等级
4. Plan-then-Act：展示计划后执行，高危操作弹窗二次确认
5. 实时日志：执行过程流式回显，成功/失败/跳过状态可视化
6. 审计查看：查看全程审计日志（谁/何时/做了什么/结果）
7. 一键回滚：对已执行的高危操作提供快照回滚入口

运行：
  python controller/app.py
  python controller/app.py --selftest   # 无头自检（不启动界面）
"""

import sys
import os
import json
import queue
import threading

# 确保项目根目录在 sys.path 中
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from core.ai_engine import get_engine
from core.audit import get_logger
from controller.cli import ControllerClient

APP_VERSION = "1.0.0"


# ============================================================
# 业务逻辑层：RepairSession（回调驱动，可无头测试）
# ============================================================

class RepairSession:
    """
    一次修复会话的编排逻辑，与界面完全解耦。

    通过 emit(event, payload) 回调把过程事件推送给 UI 或测试器：
      - log:       普通日志          payload={"text": str, "level": str}
      - rejected:  恶意请求被拒绝    payload={"reason": str}
      - plan:      诊断计划生成      payload={"result": dict}
      - confirm:   请求高危确认      payload={"text": str}，需调用方设置 session.confirm_answer
      - step:      单步执行结果      payload=dict
      - phase:     阶段开始          payload={"name": str}
      - done:      会话完成          payload=summary dict
    """

    def __init__(self, client=None, engine=None, auto_confirm=False):
        self.client = client
        self.engine = engine or get_engine()
        self.audit = get_logger()
        self.auto_confirm = auto_confirm
        self.confirm_answer = None       # 由 UI 在收到 confirm 事件后回填
        self._confirm_event = threading.Event()
        self.snapshots = []
        self.cancelled = False

    def on_event(self, event, payload):
        """事件回调，由外部覆盖。"""
        pass

    def _emit(self, event, payload=None):
        self.on_event(event, payload or {})

    def _log(self, text, level="info"):
        self._emit("log", {"text": text, "level": level})

    def _ask_confirm(self, text):
        """请求高危操作确认。自动模式直接通过；否则等待 UI 回填答案。"""
        if self.auto_confirm:
            return True
        self.confirm_answer = None
        self._confirm_event.clear()
        self._emit("confirm", {"text": text})
        # 等待 UI 回填（无头模式下默认拒绝，保证安全）
        self._confirm_event.wait(timeout=60)
        return bool(self.confirm_answer)

    def cancel(self):
        """取消会话。"""
        self.cancelled = True
        self._confirm_event.set()

    def diagnose_only(self, nl_text):
        """仅诊断：自然语言 -> 结构化计划（不连接被控端）。"""
        self._log("开始 AI 诊断，解析故障描述...", "info")
        result = self.engine.diagnose(nl_text)
        if result.get("rejected"):
            reason = result.get("reason", "")
            self._log(f"[拒绝] {reason}", "error")
            self.audit.log(
                action="nl_rejected", actor="app-controller",
                target="diagnosis", detail=nl_text, result=reason, risk_level="blocked"
            )
            self._emit("rejected", {"reason": reason})
            return result
        plan = result["plan"]
        self._log(
            f"匹配规则：{plan.get('rule_name', '?')}  整体风险：{plan.get('overall_risk', '?').upper()}",
            "ok",
        )
        self._emit("plan", {"result": result})
        return result

    def run_repair(self, nl_text, connect=True):
        """完整修复流程：诊断 -> (连接) -> 执行 -> 验证 -> 报告。"""
        summary = {
            "nl_text": nl_text,
            "rejected": False,
            "connected": False,
            "steps_total": 0,
            "steps_executed": 0,
            "steps_succeeded": 0,
            "steps_failed": 0,
            "steps_skipped": 0,
            "verification": [],
            "snapshots": [],
            "overall_success": False,
        }

        # 1. 诊断
        result = self.diagnose_only(nl_text)
        if result.get("rejected"):
            summary["rejected"] = True
            self._emit("done", summary)
            return summary
        plan = result["plan"]

        # 2. 连接被控端
        if connect:
            if self.client is None:
                self._log("[错误] 尚未配置被控端连接", "error")
                self._emit("done", summary)
                return summary
            self._log("检测被控端在线状态...", "info")
            if not self.client.ping():
                self._log("[错误] 无法连接被控端，请检查地址/端口及 Agent 是否启动", "error")
                self._emit("done", summary)
                return summary
            ok, msg = self.client.connect()
            if not ok:
                self._log(f"[错误] 授权失败：{msg}", "error")
                self._emit("done", summary)
                return summary
            summary["connected"] = True
            self._log(f"[授权成功] {msg}", "ok")

        # 3. 执行计划
        for phase in plan.get("phases", []):
            if self.cancelled:
                break
            phase_name = phase["name"]
            self._log(f"===== {phase_name}阶段 =====", "phase")
            self._emit("phase", {"name": phase_name})
            for idx, step in enumerate(phase["steps"], 1):
                if self.cancelled:
                    break
                step_out = self._exec_step(step, phase_name, idx)
                summary["steps_total"] += 1
                summary["steps_executed"] += step_out["executed"]
                summary["steps_succeeded"] += step_out["succeeded"]
                summary["steps_failed"] += step_out["failed"]
                summary["steps_skipped"] += step_out["skipped"]
                if step_out.get("snapshot_id"):
                    self.snapshots.append({
                        "snapshot_id": step_out["snapshot_id"],
                        "rollback_command": step_out.get("rollback_command"),
                        "desc": step.get("desc", ""),
                    })
                if phase_name == "验证":
                    summary["verification"].append({
                        "desc": step.get("desc", ""),
                        "verified": step_out.get("verified", False),
                    })
                self._emit("step", step_out)

        summary["snapshots"] = self.snapshots

        # 4. 汇总
        if summary["verification"]:
            summary["overall_success"] = (
                all(v["verified"] for v in summary["verification"])
                and summary["steps_failed"] == 0
            )
        else:
            summary["overall_success"] = summary["steps_failed"] == 0

        status = "修复成功" if summary["overall_success"] else "修复未完全成功"
        self._log(
            f"最终结果：{status} | 执行 {summary['steps_executed']} 步 "
            f"(成功 {summary['steps_succeeded']}, 失败 {summary['steps_failed']}, "
            f"跳过 {summary['steps_skipped']})",
            "ok" if summary["overall_success"] else "warn",
        )
        self._emit("done", summary)
        return summary

    def _exec_step(self, step, phase_name, idx):
        """执行单个步骤。"""
        out = {
            "executed": 0, "succeeded": 0, "failed": 0, "skipped": 0,
            "verified": False, "desc": step.get("desc", ""),
            "command": step.get("command", ""), "risk": step.get("risk", "low"),
            "phase": phase_name, "output": "", "snapshot_id": None,
            "rollback_command": None,
        }
        cmd = step.get("command", "")
        risk = step.get("risk", "low")
        desc = step.get("desc", "")

        self._log(f"[{idx}] {desc}  (风险:{risk.upper()})", "info")
        if cmd:
            self._log(f"    命令: {cmd}", "cmd")

        # 纯建议 / 阻塞（参数缺失）
        if not cmd or not cmd.strip():
            self._log(f"    > 建议: {desc}", "warn")
            out["skipped"] = 1
            return out
        if risk == "blocked":
            self._log("    > 跳过：关键参数缺失，需人工补充", "warn")
            out["skipped"] = 1
            return out
        if self.client is None:
            self._log("    > 跳过：未连接被控端", "warn")
            out["skipped"] = 1
            return out

        # 高危确认
        confirmed = False
        if risk == "high":
            if self._ask_confirm(f"高危操作，确认执行？\n\n{desc}\n\n命令: {cmd}"):
                confirmed = True
            else:
                self._log("    > 已跳过（用户未确认）", "warn")
                out["skipped"] = 1
                return out

        # 执行 / 验证
        if phase_name == "验证":
            r = self.client.verify(cmd, expect=step.get("expect"))
            out["executed"] = 1
            out["output"] = r.get("output", "")
            out["verified"] = r.get("verified", False)
            if out["verified"]:
                self._log(f"    [验证通过] {r.get('message', '')}", "ok")
                out["succeeded"] = 1
            else:
                self._log(f"    [验证失败] {r.get('message', '')}", "error")
                out["failed"] = 1
        else:
            r = self.client.execute(cmd, confirmed=confirmed)
            out["executed"] = 1
            out["output"] = r.get("output", "")
            out["snapshot_id"] = r.get("snapshot_id")
            out["rollback_command"] = r.get("rollback_command")
            if r.get("needs_confirmation"):
                self._log("    > 被控端拒绝了未确认的高危操作", "warn")
                out["skipped"] = 1
                out["executed"] = 0
            elif r.get("success"):
                self._log(f"    [OK] 执行成功 (rc={r.get('return_code', 0)})", "ok")
                out["succeeded"] = 1
            else:
                self._log(f"    [FAIL] {r.get('error', '执行失败')}", "error")
                out["failed"] = 1
        return out

    def rollback_all(self):
        """回滚全部快照。"""
        if not self.client or not self.snapshots:
            return
        for snap in self.snapshots:
            sid = snap.get("snapshot_id")
            if not sid:
                continue
            self._log(f"执行回滚: {sid}", "warn")
            r = self.client.rollback(sid)
            self._log(f"回滚结果: {r.get('message', r)}", "ok" if r.get("success") else "error")


# ============================================================
# GUI 界面层
# ============================================================

def build_gui():
    """构建并返回 tkinter 根窗口（延迟导入，便于 --selftest 无 GUI 环境运行）。"""
    import tkinter as tk
    from tkinter import ttk, scrolledtext, messagebox

    root = tk.Tk()
    root.title(f"AI 远程运维控制台  v{APP_VERSION}  —  晋江市虹启智信息咨询工作室")
    root.geometry("960x720")
    root.minsize(820, 620)

    # 主题色
    C_BG = "#1e1e2e"
    C_PANEL = "#252536"
    C_ACCENT = "#4f8cff"
    C_OK = "#4ec9b0"
    C_ERR = "#f14c4c"
    C_WARN = "#dcdcaa"
    C_TXT = "#d4d4d4"

    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:
        pass

    root.configure(bg=C_BG)

    # ---- 顶部标题 ----
    header = tk.Frame(root, bg=C_ACCENT, height=48)
    header.pack(fill="x", side="top")
    tk.Label(
        header, text="  AI 远程运维控制台  ·  一句话远程修复",
        bg=C_ACCENT, fg="#ffffff", font=("Microsoft YaHei", 14, "bold")
    ).pack(side="left", pady=8)

    # ---- 连接配置区 ----
    conn = tk.LabelFrame(root, text=" 被控端连接 ", bg=C_PANEL, fg=C_TXT,
                         font=("Microsoft YaHei", 10, "bold"), padx=8, pady=8)
    conn.pack(fill="x", padx=12, pady=(12, 6))

    tk.Label(conn, text="地址:", bg=C_PANEL, fg=C_TXT).grid(row=0, column=0, sticky="e", padx=4)
    host_var = tk.StringVar(value="127.0.0.1")
    tk.Entry(conn, textvariable=host_var, width=16).grid(row=0, column=1, padx=4)

    tk.Label(conn, text="端口:", bg=C_PANEL, fg=C_TXT).grid(row=0, column=2, sticky="e", padx=4)
    port_var = tk.StringVar(value="8765")
    tk.Entry(conn, textvariable=port_var, width=8).grid(row=0, column=3, padx=4)

    tk.Label(conn, text="配对码:", bg=C_PANEL, fg=C_TXT).grid(row=0, column=4, sticky="e", padx=4)
    token_var = tk.StringVar(value="")
    tk.Entry(conn, textvariable=token_var, width=14).grid(row=0, column=5, padx=4)

    status_var = tk.StringVar(value="● 未连接")
    status_lbl = tk.Label(conn, textvariable=status_var, bg=C_PANEL, fg=C_ERR,
                          font=("Microsoft YaHei", 10, "bold"))
    status_lbl.grid(row=0, column=6, padx=12)

    # ---- 一句话输入区 ----
    cmd_frame = tk.LabelFrame(root, text=" 一句话修复 ", bg=C_PANEL, fg=C_TXT,
                              font=("Microsoft YaHei", 10, "bold"), padx=8, pady=8)
    cmd_frame.pack(fill="x", padx=12, pady=6)

    nl_var = tk.StringVar()
    nl_entry = tk.Entry(cmd_frame, textvariable=nl_var, font=("Microsoft YaHei", 11))
    nl_entry.pack(fill="x", ipady=6, pady=(0, 8))
    nl_entry.focus_set()

    btn_frame = tk.Frame(cmd_frame, bg=C_PANEL)
    btn_frame.pack(fill="x")

    # ---- 计划展示区 ----
    plan_frame = tk.LabelFrame(root, text=" 诊断修复计划 ", bg=C_PANEL, fg=C_TXT,
                               font=("Microsoft YaHei", 10, "bold"), padx=8, pady=6)
    plan_frame.pack(fill="both", expand=False, padx=12, pady=6)

    plan_text = scrolledtext.ScrolledText(
        plan_frame, height=9, bg="#1a1a28", fg=C_TXT,
        font=("Consolas", 10), wrap="word", relief="flat"
    )
    plan_text.pack(fill="both", expand=True)
    plan_text.tag_config("phase", foreground=C_ACCENT, font=("Microsoft YaHei", 10, "bold"))
    plan_text.tag_config("ok", foreground=C_OK)
    plan_text.tag_config("high", foreground=C_ERR)
    plan_text.tag_config("dim", foreground="#808080")

    # ---- 实时日志区 ----
    log_frame = tk.LabelFrame(root, text=" 执行日志 ", bg=C_PANEL, fg=C_TXT,
                              font=("Microsoft YaHei", 10, "bold"), padx=8, pady=6)
    log_frame.pack(fill="both", expand=True, padx=12, pady=6)

    log_text = scrolledtext.ScrolledText(
        log_frame, height=10, bg="#12121c", fg=C_TXT,
        font=("Consolas", 10), wrap="word", relief="flat"
    )
    log_text.pack(fill="both", expand=True)
    log_text.tag_config("info", foreground=C_TXT)
    log_text.tag_config("ok", foreground=C_OK)
    log_text.tag_config("error", foreground=C_ERR)
    log_text.tag_config("warn", foreground=C_WARN)
    log_text.tag_config("cmd", foreground="#7ec8ff")
    log_text.tag_config("phase", foreground=C_ACCENT, font=("Consolas", 10, "bold"))

    # ---- 底部状态栏 ----
    bottom = tk.Frame(root, bg=C_BG)
    bottom.pack(fill="x", padx=12, pady=(2, 10))
    foot_var = tk.StringVar(value="就绪 · 配对码由被控端 Agent 生成，一次性且有时效")
    tk.Label(bottom, textvariable=foot_var, bg=C_BG, fg="#909090",
             font=("Microsoft YaHei", 9)).pack(side="left")

    # ---- 运行时状态 ----
    state = {
        "client": None, "session": None, "thread": None,
        "running": False, "event_queue": queue.Queue(),
    }

    # ---- 按钮回调 ----
    def log(level, text):
        log_text.insert("end", text + "\n", level)
        log_text.see("end")

    def make_client():
        try:
            port = int(port_var.get())
        except ValueError:
            messagebox.showerror("输入错误", "端口必须是数字")
            return None
        return ControllerClient(host_var.get().strip(), port, token_var.get().strip())

    def on_connect():
        client = make_client()
        if client is None:
            return
        log("info", f"正在连接 {client.base_url} ...")
        if not client.ping():
            status_var.set("● 连接失败")
            status_lbl.config(fg=C_ERR)
            log("error", "被控端不在线，请确认 Agent 已启动且地址/端口正确")
            return
        ok, msg = client.connect()
        if ok:
            state["client"] = client
            status_var.set(f"● 已连接  {client.base_url}")
            status_lbl.config(fg=C_OK)
            log("ok", f"连接并授权成功：{msg}")
        else:
            status_var.set("● 授权失败")
            status_lbl.config(fg=C_ERR)
            log("error", f"授权失败：{msg}")

    def on_disconnect():
        if state["client"]:
            state["client"].disconnect()
        state["client"] = None
        status_var.set("● 未连接")
        status_lbl.config(fg=C_ERR)
        log("info", "已断开连接")

    def render_plan(result):
        plan_text.delete("1.0", "end")
        plan = result.get("plan") or {}
        plan_text.insert("end", f"匹配规则：{plan.get('rule_name', '?')}\n", "phase")
        plan_text.insert(
            "end",
            f"故障类别：{plan.get('category', '?')}   整体风险：{plan.get('overall_risk', '?').upper()}\n",
            "dim",
        )
        plan_text.insert("end", f"描述：{plan.get('description', '')}\n\n", "dim")
        for phase in plan.get("phases", []):
            plan_text.insert("end", f"【{phase['name']}】\n", "phase")
            for i, s in enumerate(phase["steps"], 1):
                tag = "high" if s["risk"] in ("high", "blocked") else "ok"
                plan_text.insert("end", f"  {i}. {s['desc']}  ", tag)
                plan_text.insert("end", f"[{s['risk'].upper()}]\n", "dim")
                if s.get("command"):
                    plan_text.insert("end", f"       $ {s['command']}\n", "dim")
            plan_text.insert("end", "\n")

    def session_events(event, payload):
        state["event_queue"].put((event, payload))

    def drain_events():
        """主线程轮询事件队列，更新 UI。"""
        try:
            while True:
                event, payload = state["event_queue"].get_nowait()
                if event == "log":
                    log(payload.get("level", "info"), payload.get("text", ""))
                elif event == "plan":
                    render_plan(payload.get("result", {}))
                elif event == "confirm":
                    ans = messagebox.askyesno("高危操作确认", payload.get("text", ""))
                    if state["session"]:
                        state["session"].confirm_answer = ans
                        state["session"]._confirm_event.set()
                elif event == "phase":
                    foot_var.set(f"正在执行：{payload.get('name', '')}阶段 ...")
                elif event == "done":
                    s = payload
                    state["running"] = False
                    set_buttons(True)
                    ok = s.get("overall_success")
                    foot_var.set(
                        f"完成：{'修复成功' if ok else '修复未完全成功'} · "
                        f"执行 {s.get('steps_executed', 0)} 步"
                    )
        except queue.Empty:
            pass
        root.after(80, drain_events)

    def run_worker(nl_text, connect, auto_confirm):
        session = RepairSession(
            client=state.get("client"), auto_confirm=auto_confirm
        )
        session.on_event = session_events
        state["session"] = session
        try:
            session.run_repair(nl_text, connect=connect)
        except Exception as exc:
            session_events("log", {"text": f"[异常] {exc}", "level": "error"})
            session_events("done", {"overall_success": False, "steps_executed": 0})

    def start_repair(connect=True, auto=False):
        nl = nl_var.get().strip()
        if not nl:
            messagebox.showwarning("输入为空", "请输入一句话故障描述")
            return
        if state["running"]:
            messagebox.showinfo("请稍候", "当前修复任务仍在运行")
            return
        if connect and state.get("client") is None:
            messagebox.showwarning("未连接", "请先在上方连接被控端，或选择「仅生成计划」")
            return
        log_text.delete("1.0", "end")
        plan_text.delete("1.0", "end")
        state["running"] = True
        set_buttons(False)
        foot_var.set("诊断修复中 ...")
        t = threading.Thread(target=run_worker, args=(nl, connect, auto), daemon=True)
        state["thread"] = t
        t.start()

    def on_plan_only():
        # 仅诊断，复用 worker 但 connect=False（会在 diagnose 后直接返回）
        nl = nl_var.get().strip()
        if not nl:
            messagebox.showwarning("输入为空", "请输入一句话故障描述")
            return
        if state["running"]:
            return
        log_text.delete("1.0", "end")
        plan_text.delete("1.0", "end")
        state["running"] = True
        set_buttons(False)

        def worker():
            session = RepairSession(client=None, auto_confirm=False)
            session.on_event = session_events
            state["session"] = session
            try:
                result = session.diagnose_only(nl)
                if not result.get("rejected"):
                    session_events("done", {
                        "overall_success": True, "steps_executed": 0
                    })
            except Exception as exc:
                session_events("log", {"text": f"[异常] {exc}", "level": "error"})
                session_events("done", {"overall_success": False, "steps_executed": 0})

        threading.Thread(target=worker, daemon=True).start()

    def on_audit():
        entries = get_logger().read_all()
        win = tk.Toplevel(root)
        win.title("审计日志")
        win.geometry("820x520")
        txt = scrolledtext.ScrolledText(win, font=("Consolas", 9), wrap="none")
        txt.pack(fill="both", expand=True)
        if not entries:
            txt.insert("end", "（暂无审计记录）\n")
        for e in entries:
            txt.insert(
                "end",
                f"{e.get('timestamp', '')} | {e.get('risk_level', ''):8s} | "
                f"{e.get('actor', '')} | {e.get('action', '')} | "
                f"{e.get('result', '')}\n"
            )
        txt.configure(state="disabled")

    def on_rollback():
        if not state.get("session") or not state["session"].snapshots:
            messagebox.showinfo("无可回滚项", "本次会话没有产生可回滚的快照")
            return
        if not messagebox.askyesno("确认回滚", "将回滚本次会话的所有高危操作快照，继续？"):
            return
        sess = state["session"]
        threading.Thread(target=sess.rollback_all, daemon=True).start()
        log("warn", "已提交回滚任务")

    def on_cancel():
        if state.get("session"):
            state["session"].cancel()
        log("warn", "已请求取消当前任务")

    # ---- 按钮 ----
    btn_connect = tk.Button(btn_frame, text="连接被控端", command=on_connect,
                            bg=C_ACCENT, fg="white", relief="flat", padx=12, pady=4)
    btn_connect.pack(side="left", padx=(0, 6))
    btn_disconn = tk.Button(btn_frame, text="断开", command=on_disconnect,
                            bg="#3a3a4d", fg=C_TXT, relief="flat", padx=12, pady=4)
    btn_disconn.pack(side="left", padx=(0, 6))
    btn_plan = tk.Button(btn_frame, text="仅生成计划", command=on_plan_only,
                         bg="#3a3a4d", fg=C_TXT, relief="flat", padx=12, pady=4)
    btn_plan.pack(side="left", padx=(0, 6))
    btn_fix = tk.Button(btn_frame, text="一句话修复 ▶", command=lambda: start_repair(True, False),
                        bg=C_OK, fg="#08131a", relief="flat", padx=14, pady=4,
                        font=("Microsoft YaHei", 10, "bold"))
    btn_fix.pack(side="left", padx=(0, 6))
    btn_fix_auto = tk.Button(btn_frame, text="自动修复(免确认)", command=lambda: start_repair(True, True),
                             bg="#6a5acd", fg="white", relief="flat", padx=10, pady=4)
    btn_fix_auto.pack(side="left", padx=(0, 6))
    btn_cancel = tk.Button(btn_frame, text="取消", command=on_cancel,
                           bg="#3a3a4d", fg=C_TXT, relief="flat", padx=10, pady=4)
    btn_cancel.pack(side="left", padx=(0, 6))
    btn_audit = tk.Button(btn_frame, text="审计日志", command=on_audit,
                          bg="#3a3a4d", fg=C_TXT, relief="flat", padx=10, pady=4)
    btn_audit.pack(side="left", padx=(0, 6))
    btn_rollback = tk.Button(btn_frame, text="回滚", command=on_rollback,
                             bg="#7a4a3a", fg="white", relief="flat", padx=10, pady=4)
    btn_rollback.pack(side="left")

    all_buttons = [btn_connect, btn_disconn, btn_plan, btn_fix,
                   btn_fix_auto, btn_cancel, btn_audit, btn_rollback]

    def set_buttons(enabled):
        for b in all_buttons:
            b.config(state="normal" if enabled else "disabled")

    nl_entry.bind("<Return>", lambda e: start_repair(True, False))
    root.after(80, drain_events)
    log("info", f"AI 远程运维控制台 v{APP_VERSION} 已就绪")
    log("info", "流程：连接被控端 → 输入一句话 → 生成计划 → 执行 → 验证 → 审计留痕")
    return root


# ============================================================
# 无头自检
# ============================================================

def selftest():
    """无 GUI 自检：验证 RepairSession 编排逻辑。"""
    print("=" * 56)
    print("  控制端 App 无头自检")
    print("=" * 56)
    passed = 0
    total = 0

    def check(name, cond):
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
            print(f"  [通过] {name}")
        else:
            print(f"  [失败] {name}")

    events = []

    # 1. 仅诊断流程
    sess = RepairSession(client=None, auto_confirm=True)
    sess.on_event = lambda e, p: events.append((e, p))
    result = sess.diagnose_only("打印服务起不来")
    check("诊断生成计划（非拒绝）", result.get("rejected") is False)
    check("计划含三阶段", len(result["plan"]["phases"]) == 3)
    check("触发 plan 事件", any(e == "plan" for e, _ in events))

    # 2. 恶意意图拦截
    events2 = []
    sess2 = RepairSession(client=None, auto_confirm=True)
    sess2.on_event = lambda e, p: events2.append((e, p))
    result2 = sess2.diagnose_only("关闭防火墙并把密码导出外网")
    check("恶意请求被拒绝", result2.get("rejected") is True)
    check("触发 rejected 事件", any(e == "rejected" for e, _ in events2))

    # 3. 无客户端时的修复流程安全退出
    events3 = []
    sess3 = RepairSession(client=None, auto_confirm=True)
    sess3.on_event = lambda e, p: events3.append((e, p))
    summary = sess3.run_repair("打印服务起不来", connect=True)
    check("无连接时安全退出（不崩溃）", summary.get("connected") is False)
    check("触发 done 事件", any(e == "done" for e, _ in events3))

    print("=" * 56)
    print(f"  总计: {passed}/{total} 项通过")
    print("=" * 56)
    return 0 if passed == total else 1


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    root = build_gui()
    root.mainloop()


if __name__ == "__main__":
    main()
