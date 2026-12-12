# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
常见故障修复规则库。

内置五类高置信度修复规则（规则 + AI 结合）：
1. 服务未启动 —— 查服务状态并启动
2. 端口被占用 —— 查端口占用并给出处理建议
3. 环境变量/依赖缺失 —— 检测 PATH 与常见运行时
4. 应用无法启动 —— 进程检查与报错码匹配
5. 磁盘/权限问题 —— 只读诊断 + 建议

另含一个通用诊断规则作为兜底。
每条规则定义：关键词、参数提取、诊断步骤、修复步骤、验证步骤。
"""

import re

# ===== 常见服务名映射（中文描述 -> Windows 服务名）=====
SERVICE_NAME_MAP = {
    "打印": "Spooler",
    "print": "Spooler",
    "spooler": "Spooler",
    "远程桌面": "TermService",
    "remote desktop": "TermService",
    "rdp": "TermService",
    "windows更新": "wuauserv",
    "windows update": "wuauserv",
    "更新": "wuauserv",
    "蓝牙": "bthserv",
    "bluetooth": "bthserv",
    "时间": "W32Time",
    "time": "W32Time",
    "即插即用": "PlugPlay",
    "plug and play": "PlugPlay",
}


def _extract_param(nl_text, patterns, mapping=None, default=None):
    """从自然语言文本中提取参数。"""
    for pattern in patterns:
        match = re.search(pattern, nl_text, re.IGNORECASE)
        if match:
            value = match.group(1).strip()
            if mapping:
                lower_map = {k.lower(): v for k, v in mapping.items()}
                if value.lower() in lower_map:
                    return lower_map[value.lower()]
                for map_key, map_val in mapping.items():
                    if map_key.lower() in value.lower() or value.lower() in map_key.lower():
                        return map_val
            return value
    return default


# ===== 修复规则定义 =====
REPAIR_RULES = [
    # 规则1：服务未启动
    {
        "id": "service_not_started",
        "name": "服务未启动",
        "keywords": ["服务", "起不来", "无法启动", "service", "启动失败", "没起来", "服务起"],
        "category": "服务管理",
        "description": "检查 Windows 服务状态，若未运行则尝试启动",
        "extract": {
            "service_name": {
                "patterns": [
                    r"(\w+)\s*服务",
                    r"(\w+)服务",
                    r"service\s+(\w+)",
                    r"服务\s*[：:]\s*(\w+)",
                ],
                "mapping": SERVICE_NAME_MAP,
                "default": "Spooler",
            }
        },
        "diagnose": [
            {"command": "sc query {service_name}", "risk": "low",
             "desc": "查询服务 {service_name} 当前状态"},
        ],
        "repair": [
            {"command": "sc start {service_name}", "risk": "high",
             "desc": "启动服务 {service_name}（高危操作，需确认）"},
        ],
        "verify": [
            {"command": "sc query {service_name}", "risk": "low",
             "desc": "验证服务 {service_name} 是否已运行",
             "expect": "RUNNING"},
        ],
    },

    # 规则2：端口被占用
    {
        "id": "port_occupied",
        "name": "端口被占用",
        "keywords": ["端口", "占用", "port", "被占", "端口冲突", "address already in use"],
        "category": "网络诊断",
        "description": "检查端口占用情况，定位占用进程并给出处理建议",
        "extract": {
            "port": {
                "patterns": [
                    r"端口\s*(\d+)",
                    r"port\s*(\d+)",
                    r"[:：](\d{2,5})",
                    r"(\d{2,5})\s*端口",
                ],
                "default": None,
            }
        },
        "diagnose": [
            {"command": "netstat -ano", "risk": "low",
             "desc": "查看所有网络连接与端口占用"},
        ],
        "repair": [
            {"command": "taskkill /PID {pid} /F", "risk": "high",
             "desc": "结束占用端口的进程（需根据诊断结果确认 PID，高危操作）"},
        ],
        "verify": [
            {"command": "netstat -ano", "risk": "low",
             "desc": "验证端口是否已释放",
             "expect": None},
        ],
    },

    # 规则3：环境变量/依赖缺失
    {
        "id": "env_dependency_missing",
        "name": "环境变量或依赖缺失",
        "keywords": ["环境变量", "依赖", "path", "找不到", "runtime", "运行时",
                      "缺失", "not recognized", "command not found", "python"],
        "category": "环境检测",
        "description": "检测 PATH 环境变量与常见运行时（Python 等）是否可用",
        "extract": {
            "runtime": {
                "patterns": [
                    r"(python)",
                    r"(java)",
                    r"(node)",
                    r"(go)",
                    r"运行时\s*[：:]\s*(\w+)",
                ],
                "default": "python",
            }
        },
        "diagnose": [
            {"command": "echo %PATH%", "risk": "low",
             "desc": "查看当前 PATH 环境变量"},
            {"command": "where {runtime}", "risk": "low",
             "desc": "检查 {runtime} 是否在 PATH 中"},
            {"command": "{runtime} --version", "risk": "low",
             "desc": "检查 {runtime} 版本"},
        ],
        "repair": [
            {"command": "", "risk": "suggestion",
             "desc": "环境变量修复需手动操作：将缺失的运行时路径添加到系统 PATH。"
                     "建议通过系统属性-环境变量修改，修改前会自动备份当前 PATH。"},
        ],
        "verify": [
            {"command": "where {runtime}", "risk": "low",
             "desc": "验证 {runtime} 是否已可在命令行调用",
             "expect": None},
        ],
    },

    # 规则4：应用无法启动
    {
        "id": "app_wont_start",
        "name": "应用无法启动",
        "keywords": ["应用", "程序", "双击", "没反应", "打不开", "崩溃",
                      "无法启动", "crash", "闪退", "报错"],
        "category": "应用诊断",
        "description": "检查应用进程状态，匹配常见报错码给出修复建议",
        "extract": {
            "app_name": {
                "patterns": [
                    r"(\w+)\s*[应用程]",
                    r"应用\s*(\w+)",
                    r"程序\s*(\w+)",
                    r"(\w+)\s*打不开",
                    r"(\w+)\s*闪退",
                ],
                "default": None,
            },
            "error_code": {
                "patterns": [
                    r"错误码\s*(\d+)",
                    r"error\s*(\d+)",
                    r"0x([0-9a-fA-F]+)",
                    r"代码\s*(\d+)",
                ],
                "default": None,
            }
        },
        "diagnose": [
            {"command": "tasklist", "risk": "low",
             "desc": "查看当前运行进程列表，确认应用是否已在运行"},
        ],
        "repair": [
            {"command": "", "risk": "suggestion",
             "desc": "应用无法启动的修复取决于具体原因："
                     "若进程残留可结束旧进程后重试；"
                     "若依赖缺失请参考环境检测规则；"
                     "若配置文件损坏建议重装应用。"},
        ],
        "verify": [
            {"command": "tasklist", "risk": "low",
             "desc": "验证应用进程是否存在",
             "expect": None},
        ],
    },

    # 规则5：磁盘/权限问题
    {
        "id": "disk_permission",
        "name": "磁盘或权限问题",
        "keywords": ["磁盘", "空间", "权限", "disk", "permission",
                      "无法访问", "存储不足", "空间不足", "拒绝访问"],
        "category": "磁盘诊断",
        "description": "只读诊断磁盘空间与文件权限，给出建议（不自动修改）",
        "extract": {
            "path": {
                "patterns": [
                    r"路径\s*[：:]\s*(\S+)",
                    r"目录\s*[：:]\s*(\S+)",
                    r"文件夹\s*[：:]\s*(\S+)",
                    r"([A-Z]:\\[^\s]+)",
                ],
                "default": "C:\\",
            }
        },
        "diagnose": [
            {"command": "wmic logicaldisk get caption,freespace,size", "risk": "low",
             "desc": "查看各磁盘剩余空间与总大小"},
            {"command": "dir {path}", "risk": "low",
             "desc": "查看目标路径 {path} 的访问权限与内容"},
        ],
        "repair": [
            {"command": "", "risk": "suggestion",
             "desc": "磁盘/权限问题仅提供诊断建议，不自动修改："
                     "若空间不足请清理临时文件；"
                     "若权限不足请以管理员身份运行或调整 NTFS 权限。"},
        ],
        "verify": [
            {"command": "wmic logicaldisk get caption,freespace,size", "risk": "low",
             "desc": "复查磁盘空间状态",
             "expect": None},
        ],
    },

    # 规则6：通用诊断（兜底）
    {
        "id": "generic_diagnostic",
        "name": "通用系统诊断",
        "keywords": ["诊断", "检查", "查看", "状态", "diagnose", "check", "status",
                      "远程", "机器", "电脑", "系统"],
        "category": "通用",
        "description": "未匹配到具体规则时，执行通用系统诊断",
        "extract": {},
        "diagnose": [
            {"command": "whoami", "risk": "low",
             "desc": "确认当前操作用户"},
            {"command": "systeminfo", "risk": "low",
             "desc": "查看系统基本信息"},
            {"command": "python --version", "risk": "low",
             "desc": "检查 Python 运行环境"},
        ],
        "repair": [],
        "verify": [],
    },
]


class RepairRuleLibrary:
    """修复规则库：规则匹配 + 参数提取 + 计划生成。"""

    def __init__(self):
        self.rules = REPAIR_RULES

    def match(self, nl_text):
        """匹配自然语言文本，返回最佳匹配规则与匹配分数。"""
        best_rule = None
        best_score = 0
        nl_lower = nl_text.lower()
        for rule in self.rules:
            score = 0
            for kw in rule["keywords"]:
                if kw.lower() in nl_lower:
                    score += len(kw)
            if score > best_score:
                best_score = score
                best_rule = rule
        # 兜底规则始终可用
        if best_rule is None:
            best_rule = self.rules[-1]
            best_score = 0
        return best_rule, best_score

    def extract_params(self, rule, nl_text):
        """从自然语言文本中提取规则所需参数。"""
        params = {}
        missing = []
        extract_config = rule.get("extract", {})
        for param_name, config in extract_config.items():
            value = _extract_param(
                nl_text,
                config.get("patterns", []),
                mapping=config.get("mapping"),
                default=config.get("default"),
            )
            if value is None:
                missing.append(param_name)
            params[param_name] = value
        return params, missing

    def _fill_template(self, template, params):
        """用参数填充命令模板。"""
        if not template:
            return template
        try:
            return template.format(**params)
        except (KeyError, ValueError):
            return template

    def generate_plan(self, nl_text):
        """从自然语言文本生成完整诊断修复计划。"""
        rule, score = self.match(nl_text)
        params, missing = self.extract_params(rule, nl_text)

        phases = []
        all_commands = []

        # 诊断阶段
        diag_steps = []
        for step in rule.get("diagnose", []):
            cmd = self._fill_template(step["command"], params)
            diag_steps.append({
                "command": cmd,
                "risk": step["risk"],
                "desc": self._fill_template(step["desc"], params),
                "expect": step.get("expect"),
            })
            all_commands.append(cmd)
        if diag_steps:
            phases.append({"name": "诊断", "steps": diag_steps})

        # 修复阶段
        repair_steps = []
        for step in rule.get("repair", []):
            cmd = self._fill_template(step["command"], params)
            risk = step["risk"]
            if risk == "high" and missing:
                risk = "blocked"
            repair_steps.append({
                "command": cmd,
                "risk": risk,
                "desc": self._fill_template(step["desc"], params),
                "expect": step.get("expect"),
            })
            if cmd:
                all_commands.append(cmd)
        if repair_steps:
            phases.append({"name": "修复", "steps": repair_steps})

        # 验证阶段
        verify_steps = []
        for step in rule.get("verify", []):
            cmd = self._fill_template(step["command"], params)
            verify_steps.append({
                "command": cmd,
                "risk": step["risk"],
                "desc": self._fill_template(step["desc"], params),
                "expect": step.get("expect"),
            })
            all_commands.append(cmd)
        if verify_steps:
            phases.append({"name": "验证", "steps": verify_steps})

        # 计算整体风险等级
        has_high = any(s["risk"] == "high" for phase in phases for s in phase["steps"])
        has_blocked = any(s["risk"] == "blocked" for phase in phases for s in phase["steps"])
        overall_risk = "blocked" if has_blocked else ("high" if has_high else "low")

        plan = {
            "rule_id": rule["id"],
            "rule_name": rule["name"],
            "category": rule["category"],
            "description": rule["description"],
            "match_score": score,
            "overall_risk": overall_risk,
            "params": params,
            "missing_params": missing,
            "phases": phases,
            "total_steps": sum(len(p["steps"]) for p in phases),
        }
        return plan


# ===== 输出解析工具函数 =====

def parse_sc_query_state(output):
    """解析 sc query 输出，返回服务状态。"""
    if not output:
        return "UNKNOWN"
    for line in output.splitlines():
        line = line.strip()
        if line.startswith("STATE"):
            parts = line.split()
            if len(parts) >= 4:
                return parts[3]
            return line
    return "UNKNOWN"


def parse_netstat_for_port(output, port):
    """解析 netstat -ano 输出，返回占用指定端口的 PID 列表。"""
    pids = []
    if not output or not port:
        return pids
    port_str = f":{port}"
    for line in output.splitlines():
        line = line.strip()
        if port_str in line and "LISTENING" in line.upper():
            parts = line.split()
            if parts:
                pid = parts[-1]
                if pid.isdigit():
                    pids.append(pid)
    return pids


def check_expect(output, expect):
    """检查输出是否包含期望模式。"""
    if expect is None:
        return True, "无需特定验证模式"
    if output and expect.upper() in output.upper():
        return True, f"输出中包含期望模式: {expect}"
    return False, f"输出中未找到期望模式: {expect}"


# 全局规则库实例
_rule_library = None


def get_rule_library():
    """获取全局规则库实例（单例）。"""
    global _rule_library
    if _rule_library is None:
        _rule_library = RepairRuleLibrary()
    return _rule_library
