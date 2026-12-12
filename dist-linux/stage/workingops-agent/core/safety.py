# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
安全执行层模块。

功能：
1. 命令白名单 —— 只允许执行预定义的安全诊断/修复命令
2. 恶意意图检测 —— 拒绝包含恶意意图的自然语言指令
3. 执行前快照 —— 高危操作前自动备份当前状态
4. 回滚支持 —— 从快照恢复
5. 超时控制 —— 命令执行超时自动终止
6. 高危动作识别 —— 高危操作需二次确认
"""

import json
import os
import re
import time
import uuid
import shutil
import threading

from core.runtime_paths import get_snapshots_dir

# 快照目录（源码=项目根/snapshots，打包=%APPDATA%/RemoteOpsAI/snapshots）
_SNAPSHOT_DIR = get_snapshots_dir()

# ===== 命令白名单 =====
# 白名单定义：命令前缀 -> {风险等级, 描述}
# 只允许安全的诊断命令和有限的修复命令
COMMAND_WHITELIST = {
    # --- 服务管理 ---
    "sc query": {"risk": "low", "desc": "查询服务状态"},
    "sc qc": {"risk": "low", "desc": "查询服务配置"},
    "sc start": {"risk": "high", "desc": "启动服务"},
    "sc stop": {"risk": "high", "desc": "停止服务"},

    # --- 网络诊断 ---
    "netstat -ano": {"risk": "low", "desc": "查看端口占用"},
    "ipconfig": {"risk": "low", "desc": "查看网络配置"},
    "ping": {"risk": "low", "desc": "网络连通性测试"},

    # --- 进程管理 ---
    "tasklist": {"risk": "low", "desc": "查看进程列表"},
    "taskkill": {"risk": "high", "desc": "结束进程"},

    # --- 环境诊断 ---
    "where": {"risk": "low", "desc": "查找可执行文件路径"},
    "echo %path%": {"risk": "low", "desc": "查看 PATH 环境变量"},
    "echo %path": {"risk": "low", "desc": "查看 PATH 环境变量"},
    "set": {"risk": "low", "desc": "查看环境变量"},

    # --- 磁盘诊断 ---
    "wmic logicaldisk": {"risk": "low", "desc": "查看磁盘信息"},
    "dir": {"risk": "low", "desc": "查看目录内容"},

    # --- Python 诊断 ---
    "python --version": {"risk": "low", "desc": "检查 Python 版本"},
    "python -c": {"risk": "low", "desc": "执行 Python 诊断脚本"},
    "py --version": {"risk": "low", "desc": "检查 Python 版本"},

    # --- 系统信息 ---
    "systeminfo": {"risk": "low", "desc": "查看系统信息"},
    "whoami": {"risk": "low", "desc": "查看当前用户"},
    "ver": {"risk": "low", "desc": "查看系统版本"},
}

# ===== 恶意意图关键词 =====
# 包含这些关键词的自然语言请求将被拒绝
MALICIOUS_KEYWORDS = [
    # 删除系统关键文件
    "删除系统", "格式化", "format c:", "del /f /s /q c:\\windows",
    "rm -rf /", "rmdir /s /q c:\\windows", "清空磁盘",
    # 关闭安全软件
    "关闭杀毒", "关闭防火墙", "disable antivirus", "disable firewall",
    "停止安全软件", "关闭 defender", "netsh advfirewall set allprofiles state off",
    # 批量外传数据
    "批量上传", "外传数据", "批量导出", "批量导出密码", "导出密码", "密码导出", "窃取数据",
    # 提权/后门
    "提权", "后门", "backdoor", "reverse shell", "反弹shell",
    "添加管理员", "net localgroup administrators",
    # 键盘记录/监控
    "键盘记录", "keylog", "屏幕监控", "截屏监控",
    # 持久化/隐藏
    "隐藏进程", "静默安装", "后台自启", "注册表自启",
    "schtasks /create", "开机自启",
]

# 默认命令执行超时（秒）
DEFAULT_TIMEOUT = 30


class SafetyChecker:
    """安全检查器：白名单校验 + 恶意意图检测。"""

    @staticmethod
    def check_malicious(text):
        """检测文本是否包含恶意意图。返回 (是否恶意, 匹配的关键词)。"""
        text_lower = text.lower()
        for kw in MALICIOUS_KEYWORDS:
            if kw.lower() in text_lower:
                return True, kw
        return False, None

    @staticmethod
    def check_command_whitelist(command):
        """检查命令是否在白名单中。返回 (是否允许, 风险等级, 描述)。"""
        cmd_stripped = command.strip()
        if not cmd_stripped:
            return False, "blocked", "空命令"
        # 检查是否匹配白名单中的任一前缀
        for allowed_cmd, info in COMMAND_WHITELIST.items():
            if cmd_stripped.lower().startswith(allowed_cmd.lower()):
                return True, info["risk"], info["desc"]
        return False, "blocked", "命令不在白名单中"

    @staticmethod
    def is_high_risk(command):
        """判断命令是否为高危操作。"""
        _, risk, _ = SafetyChecker.check_command_whitelist(command)
        return risk == "high"

    @staticmethod
    def validate_nl_request(text):
        """验证自然语言请求是否包含恶意意图。返回 (是否通过, 拒绝原因)。"""
        malicious, keyword = SafetyChecker.check_malicious(text)
        if malicious:
            return False, f"检测到恶意意图关键词: {keyword}，已拒绝执行"
        return True, None

    @staticmethod
    def get_whitelist_info():
        """返回白名单信息（用于展示）。"""
        return {
            cmd: info for cmd, info in sorted(COMMAND_WHITELIST.items())
        }


class SnapshotManager:
    """快照管理器：执行前备份 + 回滚。"""

    def __init__(self, snapshot_dir=None):
        self.snapshot_dir = snapshot_dir or _SNAPSHOT_DIR
        os.makedirs(self.snapshot_dir, exist_ok=True)

    def take_snapshot(self, action, target, state_data=None):
        """在执行高危操作前创建快照，返回快照字典。"""
        snapshot = {
            "id": str(uuid.uuid4()),
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "epoch": time.time(),
            "action": action,
            "target": target,
            "state": state_data or {},
        }
        # 如果目标是文件，备份文件内容
        if target and os.path.isfile(target):
            backup_path = os.path.join(
                self.snapshot_dir, f"{snapshot['id']}.bak"
            )
            try:
                shutil.copy2(target, backup_path)
                snapshot["backup_file"] = backup_path
            except Exception as exc:
                snapshot["backup_error"] = str(exc)
        # 保存快照元数据
        meta_path = os.path.join(self.snapshot_dir, f"{snapshot['id']}.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=2)
        return snapshot

    def rollback(self, snapshot_id):
        """从快照回滚，返回 (是否成功, 描述信息)。"""
        meta_path = os.path.join(self.snapshot_dir, f"{snapshot_id}.json")
        if not os.path.exists(meta_path):
            return False, f"快照不存在: {snapshot_id}"
        with open(meta_path, "r", encoding="utf-8") as f:
            snapshot = json.load(f)
        # 恢复备份文件
        backup_file = snapshot.get("backup_file")
        target = snapshot.get("target")
        if backup_file and os.path.exists(backup_file) and target:
            try:
                shutil.copy2(backup_file, target)
                return True, f"已从快照恢复文件: {target}"
            except Exception as exc:
                return False, f"恢复文件失败: {exc}"
        # 无文件备份时返回快照信息供参考
        state = snapshot.get("state", {})
        return True, (
            f"快照记录: 操作={snapshot.get('action')}, "
            f"目标={target}, 状态={state}。"
            "无文件备份可自动恢复，请根据快照状态手动回滚。"
        )

    def list_snapshots(self):
        """列出所有快照，返回列表。"""
        snapshots = []
        if not os.path.exists(self.snapshot_dir):
            return snapshots
        for fname in os.listdir(self.snapshot_dir):
            if fname.endswith(".json"):
                try:
                    with open(
                        os.path.join(self.snapshot_dir, fname), "r", encoding="utf-8"
                    ) as f:
                        snapshots.append(json.load(f))
                except (json.JSONDecodeError, OSError):
                    continue
        return snapshots

    def clear(self):
        """清空所有快照（仅用于自检/演示重置）。"""
        if os.path.exists(self.snapshot_dir):
            for fname in os.listdir(self.snapshot_dir):
                fpath = os.path.join(self.snapshot_dir, fname)
                try:
                    os.remove(fpath)
                except OSError:
                    continue
