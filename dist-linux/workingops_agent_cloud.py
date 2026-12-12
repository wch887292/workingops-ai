# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
Linux/macOS 被控端云端模式一键运行（终端版）。

设计：免安装客户端，纯 Python 标准库。终端直接显示配对码，
被控端主动外连云端中台，控制端凭配对码即可远程连接。

用法：
  python3 workingops_agent_cloud.py --cloud https://klai.top/workingops
  python3 workingops_agent_cloud.py --cloud https://klai.top/workingops --once-selftest
"""

import sys
import os
import time
import threading
import argparse

# 确保项目根目录（本文件的上级目录）在 sys.path
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.eula import ensure_agreed_cli, EULA_VERSION
from core.cloud_client import CloudAgentClient, DEFAULT_RELAY
from agent.agent import AgentServer
from core.audit import get_logger


def _banner(code, cloud_url):
    """打印被控端横幅（终端即界面）。"""
    print()
    print("=" * 60)
    print("       WorkingOps AI 远程运维助手 —— 被控端（云端模式）")
    print("=" * 60)
    print(f"  云端中台   : {cloud_url}")
    print(f"  本机监听   : 0.0.0.0:8765（局域网直连仍可用）")
    print(f"  配对码     : {code}")
    print(f"  有效期     : 300 秒（一次性，用后自动换新）")
    print("-" * 60)
    print("  请将配对码告知运维人员，其余无需任何操作。")
    print("  云端模式：本机主动连接中台，无需公网 IP / 端口。")
    print("  按 Ctrl+C 可随时停止。")
    print("=" * 60)
    print()


def main():
    parser = argparse.ArgumentParser(description="WorkingOps 被控端（云端模式，Linux/macOS）")
    parser.add_argument("--cloud", default=DEFAULT_RELAY, help=f"云端中台地址（默认 {DEFAULT_RELAY}）")
    parser.add_argument("--host", default="0.0.0.0", help="本地监听地址")
    parser.add_argument("--port", type=int, default=8765, help="本地监听端口")
    parser.add_argument("--ttl", type=int, default=300, help="配对码有效期秒数")
    parser.add_argument("--yes-eula", action="store_true", help="跳过免责声明交互（显式同意）")
    parser.add_argument("--selftest", action="store_true", help="自检后退出")
    args = parser.parse_args()

    if args.selftest:
        print("[SELFTEST] 导入与模块检查 ...")
        assert AgentServer and CloudAgentClient
        srv = AgentServer(host="127.0.0.1", port=18769, ttl=30)
        code = srv.start_background()
        assert code and len(code) == 8
        srv.stop()
        print("[SELFTEST] PASS")
        return

    # 免责声明：必须同意才能运行
    if not ensure_agreed_cli(auto_yes=args.yes_eula):
        print("[EULA] 未同意免责声明，程序退出。")
        return

    audit = get_logger()
    server = AgentServer(host=args.host, port=args.port, ttl=args.ttl)
    code = server.start_background()

    # 云端客户端
    cloud = CloudAgentClient(
        relay_url=args.cloud,
        executor=server.executor,
        audit_logger=audit,
        pairing_provider=lambda: server.get_pairing_code(),
    )
    ok, msg = cloud.register()
    if ok:
        cloud.start_polling()
    else:
        print(f"[云端] 注册失败：{msg}（本地直连模式仍可用）")

    _banner(code, args.cloud)

    # 主线程：定时续期配对码 + 上报云端 + 显示状态
    try:
        while True:
            time.sleep(5)
            prev = server.get_pairing_code()
            new_code, remaining, refreshed = server.ensure_pairing_code(min_remaining=60)
            if refreshed:
                audit.log(action="pairing_code_auto_refresh", actor="local@terminal",
                          target="agent", detail="", result="自动续期", risk_level="low")
                if cloud.connected:
                    try:
                        cloud.register()
                    except Exception:
                        pass
            if new_code != prev:
                print(f"[配对码已更新] {new_code}（剩余 {remaining}s）")
    except KeyboardInterrupt:
        print("\n[WorkingOps] 正在停止...")
        cloud.stop_polling()
        server.stop()
        print("[WorkingOps] 已停止。")


if __name__ == "__main__":
    main()
