# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
控制端 CLI 模块。

运维人员通过一句话描述故障，控制端完成：
1. 自然语言 -> AI 诊断计划（plan-then-act）
2. 连接被控端（配对码认证）
3. 按计划逐步执行（高危动作人工确认）
4. 自动验证修复结果
5. 输出修复报告 + 审计摘要

用法：
  python controller/cli.py --host 127.0.0.1 --port 8765 --token ABCD1234 "远程那台机器的打印服务起不来"
  python controller/cli.py --plan-only "检查本机 Python 环境"
"""

import sys
import os
import json
import argparse
import urllib.request
import urllib.error

# 确保项目根目录在 sys.path 中
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from core.protocol import (
    make_message, serialize, deserialize,
    MSG_AUTH, MSG_AUTH_RESULT, MSG_EXECUTE, MSG_EXEC_RESULT,
    MSG_VERIFY, MSG_VERIFY_RESULT, MSG_ROLLBACK, MSG_ROLLBACK_RESULT,
    MSG_PING, MSG_PONG, MSG_ERROR,
)
from core.ai_engine import get_engine
from core.audit import get_logger
from core.eula import ensure_agreed_cli
from core.cloud_client import CloudControllerClient, DEFAULT_RELAY


class CloudControllerAdapter:
    """把云端客户端适配成与 ControllerClient 相同的接口（ping/connect/
    execute/verify/rollback/disconnect），供 RepairRunner 直接使用。"""

    def __init__(self, relay_url):
        self.cloud = CloudControllerClient(relay_url)
        self.connected = False
        self.token = None

    def ping(self):
        # 云端模式：中台可达即可（用 diagnose 端点轻探）
        status, _ = _post_json_status(f"{self.cloud.relay_url}/api/status")
        return status == 200

    def connect(self):
        return self.cloud.connect(self._pairing_code)

    def execute(self, command, confirmed=False):
        ok, cmd_id, msg = self.cloud.send_command(command)
        if not ok:
            return {"success": False, "error": msg}
        result = self.cloud.fetch_result(cmd_id, wait=True, timeout=90)
        if result is None:
            return {"success": False, "error": "结果未就绪"}
        return result

    def verify(self, command, expect=None):
        # 云端模式：验证命令同样走 execute（结果含 verified 字段由 agent 端补齐）
        ok, cmd_id, msg = self.cloud.send_command(command)
        if not ok:
            return {"verified": False, "message": msg}
        result = self.cloud.fetch_result(cmd_id, wait=True, timeout=90)
        if result is None:
            return {"verified": False, "message": "结果未就绪"}
        return {
            "verified": result.get("success", False),
            "message": "验证完成" if result.get("success") else result.get("error", "验证失败"),
            "output": result.get("output", ""),
        }

    def rollback(self, snapshot_id):
        ok, cmd_id, msg = self.cloud.send_command(f"__rollback__:{snapshot_id}")
        if not ok:
            return {"success": False, "message": msg}
        result = self.cloud.fetch_result(cmd_id, wait=True, timeout=90)
        return result or {"success": False, "message": "结果未就绪"}

    def disconnect(self):
        self.connected = False
        self.token = None


def _post_json_status(url):
    """轻量 GET 状态检查。"""
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status
    except Exception:
        return 0


class ControllerClient:
    """控制端 HTTP 客户端，与被控端 Agent 通信。"""

    def __init__(self, host="127.0.0.1", port=8765, pairing_code=""):
        self.base_url = f"http://{host}:{port}"
        self.pairing_code = pairing_code
        self.token = None
        self.connected = False

    def _post(self, path, msg_type, data, token=None, timeout=60):
        """发送 POST 请求到 Agent。"""
        url = f"{self.base_url}{path}"
        body = serialize(make_message(msg_type, data))
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json; charset=utf-8")
        if token:
            req.add_header("X-Session-Token", token)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return deserialize(resp.read())
        except urllib.error.HTTPError as exc:
            try:
                error_body = exc.read()
                return deserialize(error_body)
            except Exception:
                return {"type": MSG_ERROR, "data": {"message": f"HTTP {exc.code}"}}
        except urllib.error.URLError as exc:
            return {"type": MSG_ERROR, "data": {"message": f"连接失败: {exc.reason}"}}
        except Exception as exc:
            return {"type": MSG_ERROR, "data": {"message": str(exc)}}

    def _get(self, path, timeout=10):
        """发送 GET 请求到 Agent。"""
        url = f"{self.base_url}{path}"
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return deserialize(resp.read())
        except Exception as exc:
            return {"type": MSG_ERROR, "data": {"message": str(exc)}}

    def ping(self):
        """检测 Agent 是否在线。"""
        resp = self._get("/ping")
        return resp.get("type") == MSG_PONG

    def connect(self):
        """使用配对码认证并建立会话。"""
        resp = self._post("/auth", MSG_AUTH, {
            "pairing_code": self.pairing_code,
        })
        data = resp.get("data", {})
        if data.get("success"):
            self.token = data.get("token")
            self.connected = True
            return True, data.get("message", "授权成功")
        return False, data.get("message", "授权失败")

    def execute(self, command, confirmed=False):
        """请求 Agent 执行命令。"""
        resp = self._post("/execute", MSG_EXECUTE, {
            "command": command,
            "confirmed": confirmed,
        }, token=self.token)
        return resp.get("data", {})

    def verify(self, command, expect=None):
        """请求 Agent 执行验证命令。"""
        resp = self._post("/verify", MSG_VERIFY, {
            "command": command,
            "expect": expect,
        }, token=self.token)
        return resp.get("data", {})

    def rollback(self, snapshot_id):
        """请求 Agent 回滚快照。"""
        resp = self._post("/rollback", MSG_ROLLBACK, {
            "snapshot_id": snapshot_id,
        }, token=self.token)
        return resp.get("data", {})

    def disconnect(self):
        """断开会话。"""
        self.connected = False
        self.token = None


class RepairRunner:
    """修复流程执行器：计划生成 -> 逐步执行 -> 验证 -> 报告。"""

    def __init__(self, client=None):
        self.client = client
        self.engine = get_engine()
        self.audit = get_logger()

    def run(self, nl_text, auto=False, dry_run=False, verbose=False):
        """
        执行完整修复流程。
        参数：
        - nl_text: 自然语言故障描述
        - auto: 自动确认高危操作（用于自检/演示）
        - dry_run: 仅生成计划不执行
        - verbose: 显示详细输出
        返回修复摘要字典。
        """
        summary = {
            "nl_text": nl_text,
            "rejected": False,
            "reject_reason": None,
            "plan": None,
            "connected": False,
            "steps_total": 0,
            "steps_executed": 0,
            "steps_succeeded": 0,
            "steps_failed": 0,
            "steps_skipped": 0,
            "verification_results": [],
            "snapshots": [],
            "rollback_available": False,
            "overall_success": False,
        }

        # 第一步：AI 诊断
        print("\n" + "=" * 56)
        print("  第一步：AI 诊断 —— 解析自然语言故障描述")
        print("=" * 56)
        result = self.engine.diagnose(nl_text)

        if result.get("rejected"):
            summary["rejected"] = True
            summary["reject_reason"] = result.get("reason", "")
            print(f"\n  [拒绝] {result['reason']}")
            self.audit.log(
                action="nl_rejected", actor="controller",
                target="diagnosis", detail=nl_text,
                result=result.get("reason", ""), risk_level="blocked"
            )
            self._print_footer(summary)
            return summary

        plan = result["plan"]
        summary["plan"] = plan
        print(self.engine.format_plan(result))

        if dry_run:
            print("  [Dry-Run] 仅生成计划，未执行。")
            summary["overall_success"] = True
            self._print_footer(summary)
            return summary

        # 第二步：连接被控端
        if self.client:
            print("\n" + "=" * 56)
            print("  第二步：连接被控端")
            print("=" * 56)
            if not self.client.ping():
                print("  [错误] 无法连接被控端 Agent，请确认 Agent 已启动。")
                self._print_footer(summary)
                return summary

            ok, msg = self.client.connect()
            if not ok:
                print(f"  [错误] {msg}")
                self._print_footer(summary)
                return summary
            summary["connected"] = True
            print(f"  [成功] {msg}")

        # 第三步：执行计划
        print("\n" + "=" * 56)
        print("  第三步：执行诊断修复计划")
        print("=" * 56)

        snapshots = []
        for phase in plan.get("phases", []):
            phase_name = phase["name"]
            print(f"\n  --- 【{phase_name}阶段】 ---")
            summary["steps_total"] += len(phase["steps"])

            for idx, step in enumerate(phase["steps"], 1):
                step_result = self._execute_step(
                    step, phase_name, idx, auto=auto, verbose=verbose
                )
                summary["steps_executed"] += step_result["executed"]
                summary["steps_succeeded"] += step_result["succeeded"]
                summary["steps_failed"] += step_result["failed"]
                summary["steps_skipped"] += step_result["skipped"]

                if step_result.get("snapshot_id"):
                    snapshots.append({
                        "snapshot_id": step_result["snapshot_id"],
                        "rollback_command": step_result.get("rollback_command"),
                        "step_desc": step.get("desc", ""),
                    })

                if phase_name == "验证":
                    summary["verification_results"].append({
                        "step": step.get("desc", ""),
                        "verified": step_result.get("verified", False),
                        "output": step_result.get("output", ""),
                    })

        summary["snapshots"] = snapshots
        summary["rollback_available"] = len(snapshots) > 0

        # 第四步：验证总结
        print("\n" + "=" * 56)
        print("  第四步：修复验证结果")
        print("=" * 56)
        verify_results = summary["verification_results"]
        if verify_results:
            for vr in verify_results:
                status = "通过" if vr["verified"] else "未通过"
                tag = "[OK]" if vr["verified"] else "[FAIL]"
                print(f"  {tag} {vr['step']} -> {status}")
            all_verified = all(vr["verified"] for vr in verify_results)
            summary["overall_success"] = all_verified and summary["steps_failed"] == 0
        else:
            summary["overall_success"] = summary["steps_failed"] == 0
            print("  (无验证步骤，以执行结果为准)")

        # 回滚提示
        if snapshots and not summary["overall_success"]:
            print("\n  [提示] 有可回滚的快照，可执行回滚恢复修复前状态。")
            if auto:
                for snap in snapshots:
                    if snap.get("rollback_command"):
                        print(f"  [回滚] 执行: {snap['rollback_command']}")
                        if self.client:
                            rb = self.client.rollback(snap["snapshot_id"])
                            print(f"    结果: {rb.get('message', rb)}")

        # 第五步：审计摘要
        print("\n" + "=" * 56)
        print("  第五步：审计日志摘要")
        print("=" * 56)
        audit_summary = self.audit.summary()
        print(f"  总操作数: {audit_summary['total']}")
        print(f"  高危操作: {audit_summary['high_risk']}")
        actions_str = ", ".join(audit_summary["actions"][:8])
        print(f"  操作类型: {actions_str}")

        self._print_footer(summary)

        if self.client:
            self.client.disconnect()

        return summary

    def _execute_step(self, step, phase_name, idx, auto=False, verbose=False):
        """执行单个步骤，返回结果字典。"""
        result = {
            "executed": 0, "succeeded": 0, "failed": 0, "skipped": 0,
            "snapshot_id": None, "rollback_command": None,
            "verified": False, "output": "",
        }
        command = step.get("command", "")
        risk = step.get("risk", "low")
        desc = step.get("desc", "")
        expect = step.get("expect")

        print(f"\n  [{phase_name} {idx}] {desc}")
        if command:
            print(f"  命令: {command}")
        print(f"  风险: {risk.upper()}")

        # 无命令（纯建议）
        if not command or not command.strip():
            print(f"  > 建议: {desc}")
            result["skipped"] = 1
            return result

        # 高危操作需确认
        if risk == "high" and not auto:
            if self.client is None:
                print("  > 跳过：未连接被控端，无法执行高危操作")
                result["skipped"] = 1
                return result
            try:
                confirm = input(f"  > 确认执行此高危操作？(y/n): ").strip().lower()
            except EOFError:
                confirm = "n"
            if confirm != "y":
                print("  > 已跳过（用户未确认）")
                result["skipped"] = 1
                return result
            confirmed = True
        elif risk == "blocked":
            print("  > 跳过：参数缺失，无法执行")
            result["skipped"] = 1
            return result
        else:
            confirmed = auto

        # 执行命令
        if self.client is None:
            print("  > 跳过：未连接被控端")
            result["skipped"] = 1
            return result

        if phase_name == "验证":
            verify_result = self.client.verify(command, expect=expect)
            result["executed"] = 1
            result["output"] = verify_result.get("output", "")
            result["verified"] = verify_result.get("verified", False)
            if result["verified"]:
                print(f"  [OK] {verify_result.get('message', '验证通过')}")
                result["succeeded"] = 1
            else:
                print(f"  [FAIL] {verify_result.get('message', '验证未通过')}")
                result["failed"] = 1
        else:
            exec_result = self.client.execute(command, confirmed=confirmed)
            result["executed"] = 1
            result["snapshot_id"] = exec_result.get("snapshot_id")
            result["rollback_command"] = exec_result.get("rollback_command")
            output = exec_result.get("output", "")
            result["output"] = output

            if exec_result.get("needs_confirmation"):
                print(f"  [需确认] {exec_result.get('error', '高危操作需确认')}")
                result["skipped"] = 1
                result["executed"] = 0
            elif exec_result.get("success"):
                print(f"  [OK] 执行成功 (rc={exec_result.get('return_code', 0)})")
                result["succeeded"] = 1
            else:
                print(f"  [FAIL] 执行失败: {exec_result.get('error', '')}")
                result["failed"] = 1

            if verbose and output:
                self._print_output(output)

        return result

    def _print_output(self, output, max_lines=20):
        """打印命令输出（截断显示）。"""
        lines = output.strip().splitlines()
        if len(lines) > max_lines:
            print(f"  输出（前 {max_lines} 行）:")
            for line in lines[:max_lines]:
                print(f"    {line}")
            print(f"  ... (共 {len(lines)} 行)")
        else:
            print("  输出:")
            for line in lines:
                print(f"    {line}")

    def _print_footer(self, summary):
        """打印修复总结。"""
        print("\n" + "=" * 56)
        if summary["rejected"]:
            tag = "[REJECTED]"
            status = "请求被拒绝"
        elif summary["overall_success"]:
            tag = "[OK]"
            status = "修复成功"
        else:
            tag = "[PARTIAL]"
            status = "修复未完全成功"
        print(f"  最终结果: {tag} {status}")
        print(f"  执行步骤: {summary['steps_executed']} "
              f"(成功 {summary['steps_succeeded']}, "
              f"失败 {summary['steps_failed']}, "
              f"跳过 {summary['steps_skipped']})")
        if summary["verification_results"]:
            passed = sum(1 for v in summary["verification_results"] if v["verified"])
            total = len(summary["verification_results"])
            print(f"  验证结果: {passed}/{total} 通过")
        if summary["rollback_available"]:
            print(f"  可回滚快照: {len(summary['snapshots'])} 个")
        print("=" * 56 + "\n")


def main():
    """命令行入口。"""
    parser = argparse.ArgumentParser(
        description="AI 远程运维助手 —— 控制端 CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python controller/cli.py --token ABC12345 打印服务起不来\n"
            "  python controller/cli.py --plan-only 检查本机Python环境\n"
            "  python controller/cli.py --host 192.168.1.100 --port 8765 --token ABC12345 80端口被占用\n"
        ),
    )
    parser.add_argument("nl_text", help="自然语言故障描述（一句话）")
    parser.add_argument("--host", default="127.0.0.1", help="被控端地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765, help="被控端端口（默认 8765）")
    parser.add_argument("--token", default="", help="配对码（不提供则仅生成计划）")
    parser.add_argument("--auto", action="store_true", help="自动确认高危操作（用于自检/演示）")
    parser.add_argument("--dry-run", action="store_true", help="仅生成计划不执行")
    parser.add_argument("--plan-only", action="store_true", help="仅生成诊断计划，不连接被控端、不执行")
    parser.add_argument("--verbose", action="store_true", help="显示详细输出")
    parser.add_argument("--cloud", default=None,
                        help=f"云端中台地址（如 {DEFAULT_RELAY}），启用云端模式（配对码经云端中继）")
    parser.add_argument("--yes-eula", action="store_true", help="跳过免责声明交互（等价于显式同意，仍会记录）")
    args = parser.parse_args()

    # 免责声明：强制同意（云端入口还会二次校验版本）
    if not ensure_agreed_cli(auto_yes=args.yes_eula):
        sys.exit(3)

    # 安全检查自然语言请求
    if not args.nl_text:
        print("错误：请提供故障描述")
        sys.exit(1)

    # --plan-only 等价于 dry_run：仅生成计划，不连接被控端
    plan_only = args.plan_only or args.dry_run

    # 创建客户端（如果有配对码）
    client = None
    if args.cloud:
        # 云端模式：通信经云端中继，AI 诊断也走云端
        if args.token and not plan_only:
            adapter = CloudControllerAdapter(relay_url=args.cloud)
            adapter._pairing_code = args.token
            client = adapter
    elif args.token and not plan_only:
        client = ControllerClient(
            host=args.host, port=args.port, pairing_code=args.token
        )

    # 运行修复流程
    runner = RepairRunner(client=client)
    summary = runner.run(
        nl_text=args.nl_text,
        auto=args.auto,
        dry_run=plan_only,
        verbose=args.verbose,
    )

    # 退出码
    if summary["rejected"]:
        sys.exit(2)
    elif summary["overall_success"]:
        sys.exit(0)
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
