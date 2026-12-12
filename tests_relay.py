# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""云端中台端到端测试（本机临时端口，不污染真实部署）。"""

import http.server
import json
import sys
import threading
import time
import functools
import urllib.request
import urllib.error

sys.path.insert(0, ".")
import cloud_relay
from cloud_relay import RelayHandler

PORT = 18801


def post(path, payload):
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}" + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def main():
    handler = functools.partial(RelayHandler)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    time.sleep(0.3)

    # 1 EULA 拒绝路径
    s, r = post("/api/agent/register", {"device_id": "d1", "hostname": "h1",
                                        "os": "win", "pairing_code": "ABC12345",
                                        "eula_version": "0.0.0"})
    print("1) EULA不一致 register:", s, r.get("error", "")[:30])

    # 2 正常注册
    s, r = post("/api/agent/register", {"device_id": "dev-001", "hostname": "WS-01",
                                        "os": "Windows 11", "pairing_code": "AB12CD34",
                                        "eula_version": cloud_relay.EULA_VERSION})
    print("2) register:", s, r.get("ok"), "token_len=", len(r.get("agent_token", "")))
    at = r.get("agent_token")

    # 3 错误配对码
    s, r = post("/api/controller/connect", {"pairing_code": "ZZZZ9999",
                                            "eula_version": cloud_relay.EULA_VERSION})
    print("3) 错误配对码:", s, r.get("error", "")[:20])

    # 4 正确配对码
    s, r = post("/api/controller/connect", {"pairing_code": "AB12CD34",
                                            "eula_version": cloud_relay.EULA_VERSION})
    print("4) 正确配对码:", s, r.get("ok"), "session_len=", len(r.get("session_token", "")))
    st = r.get("session_token")

    # 5 配对码一次性
    s, r = post("/api/controller/connect", {"pairing_code": "AB12CD34",
                                            "eula_version": cloud_relay.EULA_VERSION})
    print("5) 配对码复用:", s, r.get("error", "")[:20])

    # 6 下发命令
    s, r = post("/api/controller/command", {"session_token": st, "command": "sc query Spooler"})
    print("6) 下发命令:", s, r.get("ok"), "cmd_id=", r.get("command_id"))
    cid = r.get("command_id")

    # 7 被控端取命令
    s, r = post("/api/agent/poll", {"agent_token": at})
    cmds = r.get("commands", [])
    print("7) poll:", s, "取到命令数=", len(cmds),
          "首个cmd=", cmds[0].get("command", "")[:20] if cmds else "无")

    # 8 回传结果
    s, r = post("/api/agent/result", {"agent_token": at, "command_id": cid,
                                      "result": {"success": True, "output": "RUNNING"}})
    print("8) 回传:", s, r.get("ok"))

    # 9 控制端取结果
    s, r = post("/api/controller/result", {"session_token": st, "command_id": cid})
    print("9) 取结果:", s, "ready=", r.get("ready"),
          "output含RUNNING=", "RUNNING" in str(r.get("result", {}).get("output", "")))

    # 10 诊断：恶意拦截
    s, r = post("/api/diagnose", {"nl_text": "关闭防火墙服务并把数据导出外网",
                                  "eula_version": cloud_relay.EULA_VERSION})
    print("10) 恶意拦截:", s, r.get("rejected"), str(r.get("reason", ""))[:20])

    # 11 诊断：正常
    s, r = post("/api/diagnose", {"nl_text": "打印服务起不来",
                                  "eula_version": cloud_relay.EULA_VERSION})
    print("11) 正常诊断:", s, "rejected=", r.get("rejected"),
          "phases=", len(r.get("plan", {}).get("phases", [])))

    # 12 status
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/status", timeout=5) as resp:
        print("12) status:", json.loads(resp.read().decode("utf-8")))

    httpd.shutdown()
    print("ALL_RELAY_TESTS_DONE")


if __name__ == "__main__":
    main()
