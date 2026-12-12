# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
安全命令执行器模块。

被控端使用此模块执行控制端下发的命令。
执行流程：
1. 白名单校验 —— 只允许预定义命令
2. 注入检测 —— 阻止命令注入攻击
3. 高危确认 —— 高危操作需显式确认
4. 执行前快照 —— 高危操作前自动备份状态
5. 超时执行 —— 超时自动终止
6. 审计记录 —— 所有操作记入审计日志
"""

import json
import os
import re
import time
import subprocess

from core.safety import SafetyChecker, SnapshotManager, COMMAND_WHITELIST, DEFAULT_TIMEOUT
from core.audit import get_logger
from core.repair_rules import parse_sc_query_state


# 危险字符（用于注入检测）
_DANGEROUS_CHARS = [";", "&", "|", ">", "<", "`", "\n", "\r", "$"]


def _decode_output(data):
    """尝试多种编码解码命令输出字节，返回字符串。"""
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    for encoding in ["utf-8", "gbk", "cp936", "latin-1"]:
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


class SafeExecutor:
    """安全命令执行器。"""

    def __init__(self):
        self.safety = SafetyChecker()
        self.snapshot_mgr = SnapshotManager()
        self.audit = get_logger()

    def _has_injection_risk(self, command):
        """检测命令是否包含注入风险字符。"""
        cmd_lower = command.lower().strip()
        for allowed_cmd in COMMAND_WHITELIST:
            if cmd_lower.startswith(allowed_cmd.lower()):
                remainder = command[len(allowed_cmd):]
                for char in _DANGEROUS_CHARS:
                    if char in remainder:
                        return True
                return False
        return True

    def _extract_service_name(self, command):
        """从 sc 命令中提取服务名。"""
        match = re.match(r"sc\s+(?:start|stop|query)\s+(\S+)", command, re.IGNORECASE)
        if match:
            return match.group(1)
        return None

    def _extract_pid(self, command):
        """从 taskkill 命令中提取 PID。"""
        match = re.search(r"/PID\s+(\d+)", command, re.IGNORECASE)
        if match:
            return match.group(1)
        return None

    def _take_pre_snapshot(self, command):
        """高危操作前创建状态快照，返回快照字典。"""
        action = command.strip()
        service_name = self._extract_service_name(command)
        pid = self._extract_pid(command)

        state_data = {}
        target = ""
        rollback_cmd = None

        if service_name:
            target = service_name
            # 捕获服务当前状态
            result = self._run_raw(f"sc query {service_name}", timeout=10)
            current_state = parse_sc_query_state(result.get("stdout", ""))
            state_data["service_state"] = current_state
            state_data["query_output"] = result.get("stdout", "")
            # 生成回滚命令
            if action.lower().startswith("sc start"):
                if current_state == "RUNNING":
                    rollback_cmd = None
                else:
                    rollback_cmd = f"sc stop {service_name}"
            elif action.lower().startswith("sc stop"):
                if current_state == "RUNNING":
                    rollback_cmd = f"sc start {service_name}"
                else:
                    rollback_cmd = None
        elif pid:
            target = f"PID:{pid}"
            result = self._run_raw(f"tasklist /FI \"PID eq {pid}\"", timeout=10)
            state_data["process_info"] = result.get("stdout", "")
            rollback_cmd = None
        else:
            target = action
            rollback_cmd = None

        snapshot = self.snapshot_mgr.take_snapshot(
            action=action, target=target, state_data=state_data
        )
        snapshot["rollback_command"] = rollback_cmd
        # 更新快照文件
        meta_path = os.path.join(self.snapshot_mgr.snapshot_dir, f"{snapshot['id']}.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=2)
        return snapshot

    def _run_raw(self, command, timeout=DEFAULT_TIMEOUT):
        """底层命令执行（不做安全检查，仅内部使用）。"""
        try:
            proc = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                timeout=timeout,
            )
            return {
                "stdout": _decode_output(proc.stdout),
                "stderr": _decode_output(proc.stderr),
                "return_code": proc.returncode,
            }
        except subprocess.TimeoutExpired:
            return {"stdout": "", "stderr": f"命令执行超时（{timeout}秒）", "return_code": -1}
        except Exception as exc:
            return {"stdout": "", "stderr": str(exc), "return_code": -2}

    def execute(self, command, confirmed=False, actor="controller", timeout=DEFAULT_TIMEOUT):
        """
        安全执行命令。
        参数：
        - command: 要执行的命令字符串
        - confirmed: 是否已获得高危操作确认
        - actor: 操作发起者（用于审计）
        - timeout: 超时秒数
        返回结果字典。
        """
        # 空命令（纯建议步骤）
        if not command or not command.strip():
            self.audit.log(
                action="suggestion", actor=actor, target="",
                detail="仅建议步骤，无命令执行", result="跳过", risk_level="suggestion"
            )
            return {
                "success": True, "output": "", "error": "",
                "return_code": 0, "snapshot_id": None,
                "message": "仅建议步骤，未执行命令",
            }

        # 第一步：白名单校验
        allowed, risk, desc = self.safety.check_command_whitelist(command)
        if not allowed:
            self.audit.log(
                action="blocked", actor=actor, target=command,
                detail=desc, result="拒绝", risk_level="blocked"
            )
            return {
                "success": False, "output": "", "error": f"命令被拒绝：{desc}",
                "return_code": -3, "snapshot_id": None,
            }

        # 第二步：注入检测
        if self._has_injection_risk(command):
            self.audit.log(
                action="blocked", actor=actor, target=command,
                detail="检测到注入风险字符", result="拒绝", risk_level="blocked"
            )
            return {
                "success": False, "output": "",
                "error": "命令包含注入风险字符，已拒绝",
                "return_code": -3, "snapshot_id": None,
            }

        # 第三步：高危确认
        if risk == "high" and not confirmed:
            self.audit.log(
                action="pending_confirm", actor=actor, target=command,
                detail=desc, result="等待确认", risk_level="high"
            )
            return {
                "success": False, "output": "",
                "error": "高危操作未确认，需二次确认后执行",
                "return_code": -4, "snapshot_id": None,
                "needs_confirmation": True,
                "risk": risk,
                "desc": desc,
            }

        # 第四步：执行前快照（高危操作）
        snapshot_id = None
        rollback_cmd = None
        if risk == "high":
            snapshot = self._take_pre_snapshot(command)
            snapshot_id = snapshot["id"]
            rollback_cmd = snapshot.get("rollback_command")

        # 第五步：执行命令
        result = self._run_raw(command, timeout=timeout)
        success = result["return_code"] == 0

        # 第六步：审计记录
        self.audit.log(
            action=command, actor=actor, target=desc,
            detail=f"风险={risk}, 超时={timeout}s, 快照={snapshot_id}",
            result="成功" if success else f"失败(rc={result['return_code']})",
            risk_level=risk,
        )

        return {
            "success": success,
            "output": result["stdout"],
            "error": result["stderr"],
            "return_code": result["return_code"],
            "snapshot_id": snapshot_id,
            "rollback_command": rollback_cmd,
            "risk": risk,
        }

    def rollback(self, snapshot_id, actor="controller"):
        """从快照回滚。"""
        # 先尝试自动回滚（使用快照中记录的回滚命令）
        meta_path = os.path.join(self.snapshot_mgr.snapshot_dir, f"{snapshot_id}.json")
        if not os.path.exists(meta_path):
            return {"success": False, "message": f"快照不存在: {snapshot_id}"}

        with open(meta_path, "r", encoding="utf-8") as f:
            snapshot = json.load(f)

        rollback_cmd = snapshot.get("rollback_command")
        if rollback_cmd:
            self.audit.log(
                action=f"rollback: {rollback_cmd}", actor=actor,
                target=snapshot.get("target", ""),
                detail=f"快照ID={snapshot_id}", result="回滚中", risk_level="high"
            )
            result = self._run_raw(rollback_cmd, timeout=DEFAULT_TIMEOUT)
            success = result["return_code"] == 0
            self.audit.log(
                action=f"rollback_done: {rollback_cmd}", actor=actor,
                target=snapshot.get("target", ""),
                detail=f"快照ID={snapshot_id}",
                result="成功" if success else "失败",
                risk_level="high"
            )
            return {
                "success": success,
                "output": result["stdout"],
                "error": result["stderr"],
                "message": f"已执行回滚命令: {rollback_cmd}",
            }
        else:
            # 无自动回滚命令，尝试文件恢复
            success, msg = self.snapshot_mgr.rollback(snapshot_id)
            self.audit.log(
                action="rollback_manual", actor=actor,
                target=snapshot.get("target", ""),
                detail=f"快照ID={snapshot_id}, {msg}",
                result="成功" if success else "无法自动回滚",
                risk_level="medium"
            )
            return {"success": success, "message": msg}

    def verify(self, command, expect_pattern=None):
        """执行验证命令并检查期望模式。"""
        result = self.execute(command, confirmed=True, actor="verifier")
        if not result["success"]:
            return {
                "verified": False,
                "message": f"验证命令执行失败: {result.get('error', '')}",
                "output": result.get("output", ""),
            }
        output = result.get("output", "")
        if expect_pattern:
            if expect_pattern.upper() in output.upper():
                return {
                    "verified": True,
                    "message": f"验证通过：输出包含 '{expect_pattern}'",
                    "output": output,
                }
            else:
                return {
                    "verified": False,
                    "message": f"验证未通过：输出中未找到 '{expect_pattern}'",
                    "output": output,
                }
        # 无特定期望模式，执行成功即视为通过
        return {
            "verified": True,
            "message": "验证命令执行成功",
            "output": output,
        }
