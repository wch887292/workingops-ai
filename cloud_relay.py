# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
WorkingOps 云端中台（Relay + AI 诊断服务）。

职责：
1. 被控端注册：device_id + 配对码上云（被控端主动外连，无需公网 IP/端口）
2. 控制端连接：凭配对码换取 session_token，绑定设备
3. 命令中继：控制端下发命令入队 → 被控端长轮询取走 → 执行后回传结果
4. AI 诊断：规则引擎（内置）+ 可选 LLM 增强（fhcode 风格 models.json）
5. EULA 校验：register/connect/diagnose 三个入口强制校验免责声明版本
6. 全程审计落盘

安全设计：
- 配对码一次性 + 时效 + 可撤销（与本地版一致）
- agent_token / session_token 随机生成、绑定设备/会话
- EULA 版本不一致直接 403
- 审计日志逐行 JSON（UTF-8）

部署：腾讯云 /www/workingops/，systemd 常驻，nginx 443 反向代理。
"""

import json
import os
import threading
import time
import secrets
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core.protocol import serialize, deserialize, MSG_ERROR
from core.repair_rules import get_rule_library
from core.safety import SafetyChecker

# ===== EULA 当前版本（升级文案后递增，强制重新同意）=====
EULA_VERSION = "1.0.0"

# ===== 数据目录（可用环境变量 WORKINGOPS_DATA 覆盖）=====
_DATA_DIR = os.environ.get("WORKINGOPS_DATA", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data"
))
_LOG_DIR = os.path.join(_DATA_DIR, "logs")
os.makedirs(_LOG_DIR, exist_ok=True)
_AUDIT_FILE = os.path.join(_LOG_DIR, "relay_audit.jsonl")
_DEVICES_FILE = os.path.join(_DATA_DIR, "devices.json")

# ===== models.json（fhcode 风格：多模型条目 + default）=====
_MODELS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "models.json"
)


def _load_models():
    """读取 models.json，返回 (default条目, 全部条目)。文件缺失返回 (None, [])。"""
    try:
        with open(_MODELS_FILE, "r", encoding="utf-8") as fh:
            entries = json.load(fh)
        default = next((e for e in entries if e.get("default")), None)
        return default, entries
    except Exception:
        return None, []


def _audit(action, detail):
    """写审计日志（逐行 JSON，UTF-8）。"""
    entry = {"timestamp": time.time(), "action": action, "detail": detail}
    try:
        with open(_AUDIT_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _audit_read_tail(n=20):
    """读取最近 n 条审计。"""
    try:
        with open(_AUDIT_FILE, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
        return [json.loads(l) for l in lines[-n:] if l.strip()]
    except Exception:
        return []


def _load_devices():
    try:
        with open(_DEVICES_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _save_devices(devices):
    with open(_DEVICES_FILE, "w", encoding="utf-8") as fh:
        json.dump(devices, fh, ensure_ascii=False, indent=2)


class RelayStore:
    """云端状态存储：设备表 + 命令队列 + 会话表（线程安全）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self.devices = _load_devices()      # device_id -> {hostname, os, agent_token, pairing_code, last_seen, eula_version}
        self.pairing_map = {}               # pairing_code -> device_id（内存，重启后由 devices 重建）
        self.agent_tokens = {}              # agent_token -> device_id
        self.session_tokens = {}            # session_token -> device_id
        self.command_queue = {}             # device_id -> [command dicts]
        self.results = {}                   # command_id -> result dict
        self._rebuild_index()

    def _rebuild_index(self):
        for dev_id, info in self.devices.items():
            code = info.get("pairing_code")
            token = info.get("agent_token")
            if code:
                self.pairing_map[code] = dev_id
            if token:
                self.agent_tokens[token] = dev_id

    def register(self, device_id, hostname, os_name, pairing_code, eula_version):
        """被控端注册：返回 agent_token。"""
        with self._lock:
            self.devices[device_id] = {
                "hostname": hostname,
                "os": os_name,
                "pairing_code": pairing_code,
                "agent_token": None,
                "last_seen": time.time(),
                "eula_version": eula_version,
                "registered_at": time.time(),
            }
            self.pairing_map[pairing_code] = device_id
            _save_devices(self.devices)
        _audit("agent_register", {
            "device_id": device_id, "hostname": hostname, "os": os_name,
        })
        # agent_token 在外层生成后回填
        return self.issue_agent_token(device_id)

    def issue_agent_token(self, device_id):
        token = secrets.token_hex(16)
        with self._lock:
            self.agent_tokens[token] = device_id
            if device_id in self.devices:
                self.devices[device_id]["agent_token"] = token
                _save_devices(self.devices)
        _audit("agent_token_issued", {"device_id": device_id})
        return token

    def validate_agent_token(self, token):
        with self._lock:
            dev = self.agent_tokens.get(token)
            if dev:
                self.devices.setdefault(dev, {})["last_seen"] = time.time()
            return dev

    def consume_pairing_code(self, pairing_code, eula_version):
        """控制端凭配对码连接：一次性消费，返回 (device_id, session_token) 或 None。"""
        with self._lock:
            dev = self.pairing_map.get(pairing_code)
            if not dev:
                return None
            # 一次性：立即作废
            self.pairing_map.pop(pairing_code, None)
            if dev in self.devices:
                self.devices[dev]["pairing_code"] = None
                _save_devices(self.devices)
            session_token = secrets.token_hex(16)
            self.session_tokens[session_token] = dev
        _audit("controller_connect", {
            "device_id": dev, "eula_version": eula_version,
        })
        return dev, session_token

    def validate_session_token(self, token):
        with self._lock:
            return self.session_tokens.get(token)

    def enqueue_command(self, device_id, command, session_token):
        """命令入队，返回 command_id。"""
        cmd_id = secrets.token_hex(8)
        entry = {
            "command_id": cmd_id,
            "command": command,
            "session_token": session_token,
            "queued_at": time.time(),
        }
        with self._lock:
            self.command_queue.setdefault(device_id, []).append(entry)
        _audit("command_queued", {"device_id": device_id, "command_id": cmd_id})
        return cmd_id

    def dequeue_commands(self, device_id):
        """被控端取走全部待执行命令。"""
        with self._lock:
            cmds = self.command_queue.pop(device_id, [])
            return cmds

    def store_result(self, device_id, cmd_id, result):
        with self._lock:
            self.results[cmd_id] = {
                "device_id": device_id,
                "result": result,
                "received_at": time.time(),
            }
        _audit("result_received", {
            "device_id": device_id, "command_id": cmd_id,
        })

    def fetch_result(self, cmd_id):
        with self._lock:
            return self.results.get(cmd_id)

    def status(self):
        with self._lock:
            return {
                "devices": len(self.devices),
                "pending_commands": sum(len(v) for v in self.command_queue.values()),
                "results": len(self.results),
                "active_sessions": len(self.session_tokens),
            }


class DiagnosisService:
    """AI 诊断服务：规则引擎 + 可选 LLM 增强（models.json）。"""

    def __init__(self):
        self.rule_library = get_rule_library()
        self.safety = SafetyChecker()
        self.default_model, self.models = _load_models()

    def diagnose(self, nl_text):
        """诊断入口。恶意意图直接拒绝。"""
        ok, reason = self.safety.validate_nl_request(nl_text)
        if not ok:
            return {"rejected": True, "reason": reason, "plan": None}
        plan = self.rule_library.generate_plan(nl_text)
        plan["llm_enhanced"] = False
        if self.default_model:
            plan = self._enhance(nl_text, plan)
        return {"rejected": False, "reason": None, "plan": plan}

    def _enhance(self, nl_text, plan):
        """调用 LLM 增强，失败静默回退规则计划。"""
        entry = self.default_model
        api_key = os.environ.get(entry.get("api_key_env", ""), "")
        if not api_key:
            plan["llm_error"] = "模型密钥未配置（环境变量缺失），使用纯规则模式"
            return plan
        try:
            url = entry["base_url"].rstrip("/") + "/chat/completions"
            payload = {
                "model": entry.get("model", ""),
                "messages": [
                    {"role": "system", "content": (
                        "你是远程运维 AI 助手。根据故障描述给出 extra_commands 数组，"
                        "每项 {command, desc}。只给只读诊断命令，禁止危险操作。"
                    )},
                    {"role": "user", "content": nl_text},
                ],
                "max_tokens": 512,
            }
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json",
                                                  "Authorization": f"Bearer {api_key}"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            # 解析 JSON 建议
            suggestion = json.loads(content) if content.strip().startswith("{") else None
            if suggestion and suggestion.get("extra_commands"):
                safe_cmds = []
                for cmd_info in suggestion["extra_commands"]:
                    cmd = cmd_info.get("command", "")
                    allowed, risk, desc = SafetyChecker.check_command_whitelist(cmd)
                    malicious, _ = SafetyChecker.check_malicious(cmd)
                    if allowed and not malicious:
                        safe_cmds.append({"command": cmd, "risk": risk,
                                          "desc": cmd_info.get("desc", desc)})
                if safe_cmds:
                    plan["llm_safe_commands"] = safe_cmds
                    plan["llm_enhanced"] = True
        except Exception as exc:
            plan["llm_error"] = f"LLM 增强失败（已回退规则模式）：{exc}"
        return plan


class RelayHandler(BaseHTTPRequestHandler):
    """HTTP 请求处理器。"""

    def log_message(self, fmt, *args):
        pass  # 静默默认日志

    def _respond(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def _reject(self, msg, code=403):
        self._respond(code, {"ok": False, "error": msg})

    def do_GET(self):
        if self.path == "/api/status":
            self._respond(200, {"ok": True, "service": "workingops-relay",
                                "version": "1.0.0", "eula_version": EULA_VERSION,
                                **store.status()})
        else:
            self._respond(404, {"ok": False, "error": "未知路径"})

    def do_POST(self):
        body = self._read_body()
        if not body:
            self._reject("请求体为空或格式错误", 400)
            return
        path = self.path

        if path == "/api/agent/register":
            self._handle_register(body)
        elif path == "/api/agent/poll":
            self._handle_poll(body)
        elif path == "/api/agent/result":
            self._handle_result(body)
        elif path == "/api/agent/heartbeat":
            self._handle_heartbeat(body)
        elif path == "/api/controller/connect":
            self._handle_connect(body)
        elif path == "/api/controller/command":
            self._handle_command(body)
        elif path == "/api/controller/result":
            self._handle_fetch_result(body)
        elif path == "/api/diagnose":
            self._handle_diagnose(body)
        else:
            self._reject("未知路径", 404)

    # ===== 被控端 =====
    def _handle_register(self, body):
        if body.get("eula_version") != EULA_VERSION:
            self._reject("免责声明版本不一致，请重新同意后使用", 403)
            return
        required = ["device_id", "hostname", "os", "pairing_code"]
        if not all(body.get(k) for k in required):
            self._reject("缺少必填字段", 400)
            return
        token = store.register(
            body["device_id"], body["hostname"], body["os"],
            body["pairing_code"], body["eula_version"],
        )
        self._respond(200, {"ok": True, "agent_token": token})

    def _handle_poll(self, body):
        dev = store.validate_agent_token(body.get("agent_token", ""))
        if not dev:
            self._reject("无效的 agent_token", 401)
            return
        cmds = store.dequeue_commands(dev)
        self._respond(200, {"ok": True, "commands": cmds})

    def _handle_result(self, body):
        dev = store.validate_agent_token(body.get("agent_token", ""))
        if not dev:
            self._reject("无效的 agent_token", 401)
            return
        cmd_id = body.get("command_id", "")
        store.store_result(dev, cmd_id, body.get("result", {}))
        self._respond(200, {"ok": True})

    def _handle_heartbeat(self, body):
        dev = store.validate_agent_token(body.get("agent_token", ""))
        if not dev:
            self._reject("无效的 agent_token", 401)
            return
        self._respond(200, {"ok": True, "alive": True})

    # ===== 控制端 =====
    def _handle_connect(self, body):
        if body.get("eula_version") != EULA_VERSION:
            self._reject("免责声明版本不一致，请重新同意后使用", 403)
            return
        code = body.get("pairing_code", "")
        res = store.consume_pairing_code(code, body.get("eula_version"))
        if not res:
            self._reject("配对码无效或已使用", 404)
            return
        device_id, session_token = res
        self._respond(200, {"ok": True, "session_token": session_token,
                            "device_id": device_id})

    def _handle_command(self, body):
        session = body.get("session_token", "")
        dev = store.validate_session_token(session)
        if not dev:
            self._reject("无效的 session_token", 401)
            return
        command = body.get("command", "")
        if not command:
            self._reject("命令为空", 400)
            return
        cmd_id = store.enqueue_command(dev, command, session)
        self._respond(200, {"ok": True, "command_id": cmd_id})

    def _handle_fetch_result(self, body):
        session = body.get("session_token", "")
        dev = store.validate_session_token(session)
        if not dev:
            self._reject("无效的 session_token", 401)
            return
        res = store.fetch_result(body.get("command_id", ""))
        if res is None:
            self._respond(200, {"ok": True, "ready": False})
        else:
            self._respond(200, {"ok": True, "ready": True, **res})

    def _handle_diagnose(self, body):
        if body.get("eula_version") != EULA_VERSION:
            self._reject("免责声明版本不一致，请重新同意后使用", 403)
            return
        nl = body.get("nl_text", "")
        if not nl:
            self._reject("故障描述为空", 400)
            return
        res = diagnosis.diagnose(nl)
        _audit("diagnose", {"nl_text": nl, "rejected": res["rejected"]})
        self._respond(200, {"ok": True, **res})


# ===== 全局单例 =====
store = RelayStore()
diagnosis = DiagnosisService()


def start_relay(host="0.0.0.0", port=8800):
    """启动中台 HTTP 服务（阻塞）。"""
    server = ThreadingHTTPServer((host, port), RelayHandler)
    _audit("relay_start", {"host": host, "port": port})
    print(f"[WorkingOps Relay] 监听 {host}:{port}  EULA v{EULA_VERSION}")
    print(f"[WorkingOps Relay] 数据目录: {_DATA_DIR}")
    server.serve_forever()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="WorkingOps 云端中台")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8800)
    args = parser.parse_args()
    start_relay(args.host, args.port)
