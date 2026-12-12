# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
被控端 Agent 模块。

被控端必须主动运行此程序并显式授权（分享配对码）才能建立会话。
功能：
1. 生成一次性、有时效的配对码并展示给用户
2. 启动 HTTP 服务器等待控制端连接
3. 验证配对码后颁发会话令牌
4. 接收控制端指令，通过安全执行器执行并回传结果
5. 支持回滚操作
6. 全程记审计日志

安全特性：
- 无静默安装、无后台自启、无隐藏进程
- 配对码一次性、有时效、可撤销
- 所有命令经白名单校验
- 高危操作需二次确认
- 全程审计留痕
"""

import sys
import os
import time
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 确保项目根目录在 sys.path 中
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from core.protocol import (
    make_message, serialize, deserialize,
    MSG_AUTH, MSG_AUTH_RESULT, MSG_EXECUTE, MSG_EXEC_RESULT,
    MSG_VERIFY, MSG_VERIFY_RESULT, MSG_ROLLBACK, MSG_ROLLBACK_RESULT,
    MSG_PING, MSG_PONG, MSG_ERROR, MSG_STATUS,
)
from core.session import SessionManager
from core.audit import get_logger
from agent.executor import SafeExecutor


class _AgentHandler(BaseHTTPRequestHandler):
    """HTTP 请求处理器。"""

    # 关闭默认日志输出（避免污染控制台）
    def log_message(self, format, *args):
        pass

    def _respond(self, code, msg_type, data=None):
        """发送 JSON 响应。"""
        body = serialize(make_message(msg_type, data))
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        """读取并解析请求体。"""
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length == 0:
            return {}
        raw = self.rfile.read(content_length)
        try:
            return deserialize(raw)
        except Exception:
            return {}

    def _get_token(self):
        """从请求头获取会话令牌。"""
        return self.headers.get("X-Session-Token", "")

    def _validate_session(self):
        """验证会话令牌，返回 Session 或 None。"""
        token = self._get_token()
        agent = self.server.agent
        return agent.session_mgr.validate_token(token)

    def _client_ip(self):
        """获取客户端 IP 地址。"""
        return self.client_address[0] if self.client_address else "unknown"

    def do_GET(self):
        """处理 GET 请求。"""
        agent = self.server.agent
        if self.path == "/ping":
            self._respond(200, MSG_PONG, {"alive": True, "time": time.time()})
        elif self.path == "/" or self.path == "/status":
            self._respond(200, MSG_STATUS, {
                "agent": "remote-ops-agent",
                "version": "1.0.0",
                "pairing_required": True,
                "active_sessions": agent.session_mgr.active_session_count(),
                "pairing_code_valid": (
                    agent.pairing_code is not None and agent.pairing_code.is_valid()
                ),
            })
        else:
            self._respond(404, MSG_ERROR, {"message": f"未知路径: {self.path}"})

    def do_POST(self):
        """处理 POST 请求。"""
        msg = self._read_body()
        data = msg.get("data", {})

        if self.path == "/auth":
            self._handle_auth(data)
        elif self.path == "/execute":
            self._handle_execute(data)
        elif self.path == "/verify":
            self._handle_verify(data)
        elif self.path == "/rollback":
            self._handle_rollback(data)
        else:
            self._respond(404, MSG_ERROR, {"message": f"未知路径: {self.path}"})

    def _handle_auth(self, data):
        """处理认证请求：验证配对码，颁发会话令牌。"""
        agent = self.server.agent
        pairing_code = data.get("pairing_code", "").strip()
        client_ip = self._client_ip()

        session = agent.session_mgr.create_session(pairing_code)
        if session:
            agent.audit.log(
                action="auth_success", actor=f"controller@{client_ip}",
                target="session", detail=f"配对码={pairing_code}",
                result=f"令牌已颁发 session={session.session_id[:8]}",
                risk_level="low"
            )
            print(f"  [授权] 控制端 {client_ip} 已连接 (会话: {session.session_id[:8]})")
            self._respond(200, MSG_AUTH_RESULT, {
                "success": True,
                "token": session.token,
                "session_id": session.session_id,
                "message": "授权成功",
            })
        else:
            agent.audit.log(
                action="auth_failed", actor=f"controller@{client_ip}",
                target="session", detail=f"配对码={pairing_code}",
                result="授权失败：配对码无效或已过期",
                risk_level="low"
            )
            self._respond(401, MSG_AUTH_RESULT, {
                "success": False,
                "message": "配对码无效或已过期",
            })

    def _handle_execute(self, data):
        """处理命令执行请求。"""
        session = self._validate_session()
        if not session:
            self._respond(401, MSG_ERROR, {"message": "未授权或会话已失效"})
            return

        agent = self.server.agent
        command = data.get("command", "")
        confirmed = data.get("confirmed", False)
        actor = f"controller@{self._client_ip()}"

        result = agent.executor.execute(command, confirmed=confirmed, actor=actor)
        session.add_operation(f"execute: {command}")
        self._respond(200, MSG_EXEC_RESULT, result)

    def _handle_verify(self, data):
        """处理验证请求。"""
        session = self._validate_session()
        if not session:
            self._respond(401, MSG_ERROR, {"message": "未授权或会话已失效"})
            return

        agent = self.server.agent
        command = data.get("command", "")
        expect_pattern = data.get("expect")
        actor = f"verifier@{self._client_ip()}"

        result = agent.executor.verify(command, expect_pattern=expect_pattern)
        session.add_operation(f"verify: {command}")
        self._respond(200, MSG_VERIFY_RESULT, result)

    def _handle_rollback(self, data):
        """处理回滚请求。"""
        session = self._validate_session()
        if not session:
            self._respond(401, MSG_ERROR, {"message": "未授权或会话已失效"})
            return

        agent = self.server.agent
        snapshot_id = data.get("snapshot_id", "")
        actor = f"controller@{self._client_ip()}"

        result = agent.executor.rollback(snapshot_id, actor=actor)
        session.add_operation(f"rollback: {snapshot_id}")
        self._respond(200, MSG_ROLLBACK_RESULT, result)


class AgentServer:
    """被控端 Agent 服务器。"""

    def __init__(self, host="127.0.0.1", port=8765, ttl=300):
        self.host = host
        self.port = port
        self.ttl = ttl
        self.session_mgr = SessionManager()
        self.executor = SafeExecutor()
        self.audit = get_logger()
        self.pairing_code = None
        self._httpd = None
        self._thread = None

        # 创建 HTTP 服务器
        self._httpd = ThreadingHTTPServer((host, port), _AgentHandler)
        self._httpd.agent = self

    def _generate_pairing_code(self):
        """生成新的配对码。"""
        if self.pairing_code:
            self.session_mgr.revoke_pairing_code(self.pairing_code.code)
        self.pairing_code = self.session_mgr.create_pairing_code(ttl=self.ttl)
        return self.pairing_code

    def get_pairing_code(self):
        """获取当前配对码字符串。"""
        if self.pairing_code and self.pairing_code.is_valid():
            return self.pairing_code.code
        return None

    def get_status(self):
        """获取 Agent 状态。"""
        return {
            "host": self.host,
            "port": self.port,
            "pairing_code": self.get_pairing_code(),
            "pairing_remaining": (
                self.pairing_code.remaining_seconds() if self.pairing_code else 0
            ),
            "active_sessions": self.session_mgr.active_session_count(),
        }

    def ensure_pairing_code(self, min_remaining=60):
        """确保始终有可用配对码：失效/被消费/即将过期时自动续期。

        GUI 被控端定时调用，实现"安装后零操作"：屏幕上的码被运维用掉后
        自动换新，无需被控机的人点击。已建立的会话不受影响（token 独立）。

        返回 (配对码字符串, 剩余秒数, 是否续期)。
        """
        with self.session_mgr._lock:
            pc = self.pairing_code
            need_refresh = (
                pc is None
                or not pc.is_valid()
                or pc.remaining_seconds() <= min_remaining
            )
        if need_refresh:
            self._generate_pairing_code()
        code = self.get_pairing_code()
        remaining = self.pairing_code.remaining_seconds() if self.pairing_code else 0
        return code, remaining, need_refresh

    def start(self):
        """启动服务器（阻塞模式）。"""
        self._generate_pairing_code()
        self._print_banner()
        try:
            self._httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n\n  正在关闭 Agent...")
        finally:
            self.stop()

    def start_background(self):
        """启动服务器（后台线程模式，非阻塞）。"""
        self._generate_pairing_code()
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.get_pairing_code()

    def stop(self):
        """停止服务器。"""
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread:
            self._thread.join(timeout=5)
        # 关闭所有活跃会话
        self.audit.log(
            action="agent_stop", actor="local", target="agent",
            detail=f"host={self.host}, port={self.port}",
            result="已停止", risk_level="low"
        )

    def _print_banner(self):
        """打印启动横幅。"""
        code = self.pairing_code.code if self.pairing_code else "N/A"
        ttl = self.pairing_code.ttl if self.pairing_code else 0
        print()
        print("=" * 56)
        print("       AI 远程运维助手 —— 被控端 Agent")
        print("=" * 56)
        print(f"  监听地址 : http://{self.host}:{self.port}")
        print(f"  配对码   : {code}")
        print(f"  有效期   : {ttl} 秒（一次性，用后失效）")
        print("-" * 56)
        print("  请将配对码告知运维人员以建立连接。")
        print("  按 Ctrl+C 可随时断开连接并停止 Agent。")
        print("-" * 56)
        print("  等待控制端连接...")
        print("=" * 56)
        print()


def main():
    """命令行入口。"""
    import argparse

    parser = argparse.ArgumentParser(
        description="AI 远程运维助手 —— 被控端 Agent"
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    parser.add_argument("--ttl", type=int, default=300, help="配对码有效期秒数（默认 300）")
    args = parser.parse_args()

    server = AgentServer(host=args.host, port=args.port, ttl=args.ttl)
    server.start()


if __name__ == "__main__":
    main()
