# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
AI 诊断引擎模块。

核心职责：将自然语言故障描述解析为结构化的「诊断步骤 + 修复动作 + 风险等级」计划。

工作流程（plan-then-act）：
1. 安全检查 —— 拦截恶意意图
2. 规则匹配 —— 用内置规则库匹配故障类型并提取参数
3. LLM 增强（可选）—— 若配置了 API Key，调用 LLM 补充建议
4. 生成计划 —— 输出结构化计划供控制端展示与执行

LLM 接口通过环境变量读取密钥，不硬编码：
- OPENAI_API_KEY：API 密钥（必须）
- OPENAI_BASE_URL：自定义接口地址（可选，默认 https://api.openai.com/v1）
- OPENAI_MODEL：模型名称（可选，默认 gpt-4o-mini）
"""

import json
import os
import urllib.request

from core.safety import SafetyChecker
from core.repair_rules import get_rule_library


class AIDiagnosisEngine:
    """AI 诊断引擎：规则 + 可插拔 LLM。"""

    def __init__(self):
        self.rule_library = get_rule_library()
        self.safety = SafetyChecker()
        self.llm_enabled = self._check_llm_config()

    def _check_llm_config(self):
        """检查是否配置了 LLM API Key。"""
        return bool(os.environ.get("OPENAI_API_KEY"))

    def diagnose(self, nl_text):
        """
        诊断入口：自然语言 -> 结构化计划。
        返回字典：{rejected, reason, plan}
        - rejected=True 时 plan 为 None，reason 说明拒绝原因
        - rejected=False 时 plan 为完整计划字典
        """
        # 第一步：安全检查 —— 拦截恶意意图
        ok, reason = self.safety.validate_nl_request(nl_text)
        if not ok:
            return {"rejected": True, "reason": reason, "plan": None}

        # 第二步：规则匹配 + 参数提取 + 计划生成
        plan = self.rule_library.generate_plan(nl_text)

        # 第三步：LLM 增强（可选）
        if self.llm_enabled:
            plan = self._enhance_with_llm(nl_text, plan)
        else:
            plan["llm_enhanced"] = False

        return {"rejected": False, "reason": None, "plan": plan}

    def _enhance_with_llm(self, nl_text, rule_plan):
        """调用 LLM 增强诊断计划。失败时回退到规则计划。"""
        try:
            suggestion = self._call_llm(nl_text, rule_plan)
            if suggestion:
                rule_plan["llm_suggestion"] = suggestion
                rule_plan["llm_enhanced"] = True
                # LLM 建议的命令仍需通过安全检查
                extra_cmds = suggestion.get("extra_commands", [])
                safe_cmds = []
                for cmd_info in extra_cmds:
                    cmd = cmd_info.get("command", "")
                    if not cmd:
                        continue
                    allowed, risk, desc = SafetyChecker.check_command_whitelist(cmd)
                    malicious, _ = SafetyChecker.check_malicious(cmd)
                    if allowed and not malicious:
                        safe_cmds.append({
                            "command": cmd,
                            "risk": risk,
                            "desc": cmd_info.get("desc", desc),
                            "expect": cmd_info.get("expect"),
                        })
                if safe_cmds:
                    rule_plan.setdefault("llm_safe_commands", safe_cmds)
            else:
                rule_plan["llm_enhanced"] = False
        except Exception as exc:
            rule_plan["llm_enhanced"] = False
            rule_plan["llm_error"] = str(exc)
        return rule_plan

    def _call_llm(self, nl_text, rule_plan):
        """调用 LLM API，返回建议字典或 None。"""
        api_key = os.environ.get("OPENAI_API_KEY")
        base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

        system_prompt = (
            "你是远程运维诊断助手。根据用户描述和规则匹配结果，提供额外建议。\n"
            "安全红线：不得建议删除系统文件、关闭安全软件、提权、后门等恶意操作。\n"
            "所有建议命令必须是 Windows 安全诊断命令。\n"
            "返回 JSON，格式：{\"summary\": \"一句话总结\", "
            "\"extra_commands\": [{\"command\": \"...\", \"desc\": \"...\", \"expect\": \"...\"}]}"
        )
        user_prompt = (
            f"故障描述：{nl_text}\n"
            f"已匹配规则：{rule_plan.get('rule_name', '未知')}\n"
            f"已提取参数：{rule_plan.get('params', {})}\n"
            f"缺失参数：{rule_plan.get('missing_params', [])}\n"
            "请提供额外诊断建议。只返回 JSON。"
        )

        body = json.dumps({
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.3,
        }).encode("utf-8")

        url = f"{base_url.rstrip('/')}/chat/completions"
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Bearer {api_key}")

        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            content = result["choices"][0]["message"]["content"]
            # 尝试提取 JSON（LLM 可能返回带 markdown 代码块的内容）
            content = content.strip()
            if content.startswith("```"):
                lines = content.splitlines()
                json_lines = [l for l in lines if not l.startswith("```")]
                content = "\n".join(json_lines)
            return json.loads(content)

    def format_plan(self, result):
        """将诊断结果格式化为可读文本，供 CLI 展示。"""
        if result.get("rejected"):
            lines = [
                "=" * 60,
                "  诊断请求被拒绝",
                "=" * 60,
                f"  原因：{result.get('reason', '未知')}",
                "=" * 60,
            ]
            return "\n".join(lines)

        plan = result.get("plan", {})
        lines = [
            "=" * 60,
            "  AI 诊断计划",
            "=" * 60,
            f"  匹配规则：{plan.get('rule_name', '未知')}",
            f"  故障类别：{plan.get('category', '未知')}",
            f"  描述：{plan.get('description', '')}",
            f"  整体风险：{plan.get('overall_risk', 'unknown').upper()}",
            f"  参数：{plan.get('params', {})}",
        ]
        if plan.get("missing_params"):
            lines.append(f"  缺失参数：{plan.get('missing_params')}")
        if plan.get("llm_enhanced"):
            lines.append("  LLM 增强：已启用")
            suggestion = plan.get("llm_suggestion")
            if suggestion:
                lines.append(f"  LLM 建议：{suggestion.get('summary', '')}")
        else:
            lines.append("  LLM 增强：未启用（仅规则引擎）")
        lines.append("-" * 60)

        for phase in plan.get("phases", []):
            lines.append(f"  【{phase['name']}】")
            for i, step in enumerate(phase["steps"], 1):
                risk_tag = f"[{step['risk'].upper()}]" if step["risk"] != "low" else "[LOW]"
                lines.append(f"    {i}. {step['desc']}")
                if step.get("command"):
                    lines.append(f"       命令: {step['command']}")
                lines.append(f"       风险: {risk_tag}")
                if step.get("expect"):
                    lines.append(f"       期望: 包含 '{step['expect']}'")
            lines.append("")

        lines.append("=" * 60)
        return "\n".join(lines)


# 全局引擎实例
_engine = None


def get_engine():
    """获取全局诊断引擎实例（单例）。"""
    global _engine
    if _engine is None:
        _engine = AIDiagnosisEngine()
    return _engine
