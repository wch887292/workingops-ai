# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
云端模式客户端：被控端（Agent）与控制端（Controller）的云端通信层。

被控端（CloudAgentClient）：
- 生成/持久化 device_id
- register（device_id + 配对码上云）→ agent_token
- poll 长轮询取命令 → 本地 SafeExecutor 执行 → result 回传
- heartbeat 保活；指数退避重连

控制端（CloudControllerClient）：
- connect（配对码换 session_token）
- send_command → fetch_result 轮询

EULA：register/connect 均携带 eula_version，云端 403 拦截不一致版本。
"""

import json
import os
import platform
import socket
import threading
import time
import urllib.request
import urllib.error
import uuid

from core.eula import EULA_VERSION
from core.runtime_paths import get_data_dir

DEFAULT_RELAY = "https://klai.top/workingops"


def _device_file():
    """device_id 持久化文件。"""
    return os.path.join(get_data_dir(), "device.json")


def load_or_create_device_id():
    """读取或生成 device_id（持久化，重装不变）。"""
    path = _device_file()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            dev = json.load(fh)
            if dev.get("device_id"):
                return dev["device_id"]
    except Exception:
        pass
    device_id = uuid.uuid4().hex[:16]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"device_id": device_id, "created_at": time.time()}, fh,
                  ensure_ascii=False, indent=2)
    return device_id


def _post_json(url, payload, timeout=10):
    """POST JSON，返回 (status, dict)。HTTPError 也返回解析后的 body。"""
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}
    except Exception as exc:
        return 0, {"ok": False, "error": str(exc)}


class CloudAgentClient:
    """被控端云端客户端。"""

    def __init__(self, relay_url, executor, audit_logger,
                 pairing_provider, on_command_executed=None):
        """
        pairing_provider: 可调用对象，返回当前配对码字符串（用于注册/续期上报）。
        on_command_executed: 可选回调 (command, result)，供 GUI 更新界面。
        """
        self.relay_url = relay_url.rstrip("/")
        self.executor = executor
        self.audit = audit_logger
        self.pairing_provider = pairing_provider
        self.on_command_executed = on_command_executed
        self.device_id = load_or_create_device_id()
        self.agent_token = None
        self.running = False
        self._thread = None
        self._last_error = ""
        self.connected = False

    def register(self):
        """注册到云端，返回 (ok, msg)。"""
        code = self.pairing_provider() or ""
        if not code:
            return False, "本地配对码未生成"
        status, resp = _post_json(f"{self.relay_url}/api/agent/register", {
            "device_id": self.device_id,
            "hostname": socket.gethostname(),
            "os": platform.platform(),
            "pairing_code": code,
            "eula_version": EULA_VERSION,
        })
        if status == 200 and resp.get("ok"):
            self.agent_token = resp["agent_token"]
            self.connected = True
            self._last_error = ""
            return True, "注册成功"
        self._last_error = resp.get("error", f"HTTP {status}")
        return False, self._last_error

    def refresh_registration(self, new_code):
        """配对码续期后重新注册（云端替换映射）。"""
        old = self.agent_token
        ok, msg = self.register()
        if ok:
            self.audit.log(action="cloud_re_register", actor="cloud",
                           target="relay", detail=f"新配对码已上报",
                           result="成功", risk_level="low")
        return ok, msg

    def poll_once(self):
        """取一次命令并执行+回传。返回取到的命令数。"""
        if not self.agent_token:
            return 0
        status, resp = _post_json(f"{self.relay_url}/api/agent/poll",
                                  {"agent_token": self.agent_token})
        if status != 200 or not resp.get("ok"):
            self.connected = False
            return 0
        self.connected = True
        cmds = resp.get("commands", [])
        for entry in cmds:
            self._execute_and_report(entry)
        return len(cmds)

    def _execute_and_report(self, entry):
        """本地白名单执行 + 结果回传。"""
        cmd_id = entry.get("command_id", "")
        command = entry.get("command", "")
        result = self.executor.execute(command, confirmed=True, actor="cloud-relay")
        status, resp = _post_json(f"{self.relay_url}/api/agent/result", {
            "agent_token": self.agent_token,
            "command_id": cmd_id,
            "result": result,
        })
        if self.on_command_executed:
            try:
                self.on_command_executed(command, result)
            except Exception:
                pass

    def heartbeat(self):
        """心跳保活。"""
        if not self.agent_token:
            return
        _post_json(f"{self.relay_url}/api/agent/heartbeat",
                   {"agent_token": self.agent_token}, timeout=5)

    def start_polling(self, interval=3.0):
        """启动长轮询循环（后台线程）。"""
        self.running = True

        def _loop():
            backoff = 1
            while self.running:
                try:
                    if not self.agent_token:
                        ok, _ = self.register()
                        if not ok:
                            time.sleep(min(backoff, 15))
                            backoff += 2
                            continue
                        backoff = 1
                    n = self.poll_once()
                    if n == 0:
                        self.heartbeat()
                    backoff = 1
                except Exception as exc:
                    self._last_error = str(exc)
                    self.connected = False
                time.sleep(interval if self.running else 0)

        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()

    def stop_polling(self):
        self.running = False

    def status_text(self):
        """状态描述（GUI 显示）。"""
        if self.connected and self.agent_token:
            return "云端已连接"
        if self._last_error:
            return f"云端异常：{self._last_error[:40]}"
        return "云端未连接"


class CloudControllerClient:
    """控制端云端客户端。"""

    def __init__(self, relay_url):
        self.relay_url = relay_url.rstrip("/")
        self.session_token = None
        self.device_id = None

    def connect(self, pairing_code):
        """凭配对码连接。返回 (ok, msg)。"""
        status, resp = _post_json(f"{self.relay_url}/api/controller/connect", {
            "pairing_code": pairing_code,
            "eula_version": EULA_VERSION,
        })
        if status == 200 and resp.get("ok"):
            self.session_token = resp["session_token"]
            self.device_id = resp.get("device_id", "")
            return True, "连接成功"
        return False, resp.get("error", f"HTTP {status}")

    def send_command(self, command):
        """下发命令，返回 (ok, command_id, msg)。"""
        if not self.session_token:
            return False, "", "未连接"
        status, resp = _post_json(f"{self.relay_url}/api/controller/command", {
            "session_token": self.session_token,
            "command": command,
        })
        if status == 200 and resp.get("ok"):
            return True, resp["command_id"], ""
        return False, "", resp.get("error", f"HTTP {status}")

    def fetch_result(self, command_id, wait=True, timeout=60):
        """轮询取结果。返回 result dict（未就绪/失败返回含 error 的 dict）。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            status, resp = _post_json(f"{self.relay_url}/api/controller/result", {
                "session_token": self.session_token,
                "command_id": command_id,
            })
            if status == 200 and resp.get("ok"):
                if resp.get("ready"):
                    return resp.get("result", {})
                if not wait:
                    return None
            time.sleep(1.0)
        return {"success": False, "error": "等待结果超时"}

    def diagnose(self, nl_text, relay_url=None):
        """调用云端 AI 诊断。返回 plan dict 或 None。"""
        status, resp = _post_json(f"{self.relay_url}/api/diagnose", {
            "nl_text": nl_text,
            "eula_version": EULA_VERSION,
        })
        if status == 200 and resp.get("ok"):
            if resp.get("rejected"):
                return {"rejected": True, "reason": resp.get("reason", "")}
            return resp.get("plan", {})
        return None
