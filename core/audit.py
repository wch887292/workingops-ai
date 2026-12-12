# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
审计日志模块。

所有操作（诊断、执行、修复、回滚）均记录到审计日志。
审计日志采用 JSON Lines 格式，追加写入。
每条记录包含：谁(actor)、何时(timestamp)、做了什么(action)、
目标(target)、详情(detail)、结果(result)、风险等级(risk_level)。
"""

import json
import os
import time
import threading

from core.runtime_paths import get_logs_dir

# 默认审计日志目录（源码=项目根/logs，打包=%APPDATA%/RemoteOpsAI/logs）
_DEFAULT_LOG_DIR = get_logs_dir()

_lock = threading.Lock()


class AuditLogger:
    """审计日志记录器，线程安全。"""

    def __init__(self, log_dir=None, log_file="audit.jsonl"):
        self.log_dir = log_dir or _DEFAULT_LOG_DIR
        os.makedirs(self.log_dir, exist_ok=True)
        self.log_path = os.path.join(self.log_dir, log_file)

    def log(self, action, actor="system", target="", detail="", result="", risk_level="low"):
        """记录一条审计日志，返回日志条目字典。"""
        entry = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "epoch": time.time(),
            "actor": actor,
            "action": action,
            "target": target,
            "detail": detail,
            "result": result,
            "risk_level": risk_level,
        }
        with _lock:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def read_all(self):
        """读取全部审计日志，返回列表。"""
        entries = []
        if not os.path.exists(self.log_path):
            return entries
        with _lock:
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        entries.append(json.loads(line))
        return entries

    def clear(self):
        """清空审计日志（仅用于自检/演示重置）。"""
        with _lock:
            open(self.log_path, "w", encoding="utf-8").close()

    def summary(self):
        """返回审计日志摘要统计。"""
        entries = self.read_all()
        return {
            "total": len(entries),
            "high_risk": sum(1 for e in entries if e.get("risk_level") == "high"),
            "actions": list(set(e.get("action", "") for e in entries)),
        }


# 全局默认实例
_default_logger = None
_default_lock = threading.Lock()


def get_logger():
    """获取全局默认审计日志实例（单例）。"""
    global _default_logger
    with _default_lock:
        if _default_logger is None:
            _default_logger = AuditLogger()
        return _default_logger
