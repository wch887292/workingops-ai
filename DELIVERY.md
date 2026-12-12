# 交付说明（DELIVERY.md）

## 文件清单

| 文件路径 | 说明 | 行数(约) |
|---------|------|----------|
| `README.md` | 项目文档（架构图/部署/合规/规则扩展/演示） | 170+ |
| `GOAL.md` | 任务书（原始需求） | - |
| `requirements.txt` | 依赖说明（零依赖，openai 可选） | 6 |
| `selfcheck.py` | 自检/演示脚本（6项测试，完整闭环） | 230+ |
| `core/__init__.py` | 核心模块包 | 3 |
| `core/protocol.py` | 通信协议（JSON 消息 + 令牌校验） | 65 |
| `core/audit.py` | 审计日志（JSON Lines，线程安全） | 85 |
| `core/session.py` | 会话管理（配对码 + 令牌 + 撤销） | 120 |
| `core/safety.py` | 安全执行层（白名单 + 恶意检测 + 快照 + 回滚） | 190 |
| `core/repair_rules.py` | 修复规则库（6条规则 + 输出解析） | 290 |
| `core/ai_engine.py` | AI 诊断引擎（规则 + 可插拔 LLM） | 170 |
| `agent/__init__.py` | 被控端包 | 3 |
| `agent/executor.py` | 安全命令执行器（白名单+注入检测+快照） | 210 |
| `agent/agent.py` | 被控端 HTTP 服务器（配对码 + 令牌） | 210 |
| `controller/__init__.py` | 控制端包 | 3 |
| `controller/cli.py` | 控制端 CLI（一句话入口 + 修复流程） | 300+ |
| `controller/app.py` | 桌面 GUI 控制端 App（tkinter，含可无头测试的 RepairSession） | 560+ |
| `启动控制端App.bat` | 一键启动图形控制端（自动选用带 tkinter 的 Python 3.14） | - |
| `启动被控端Agent.bat` | 一键启动被控端 Agent | - |
| `logs/` | 审计日志目录（运行时生成） | - |
| `snapshots/` | 快照/备份目录（运行时生成） | - |

## 如何启动被控端

在被运维的电脑上运行：

```bash
python agent/agent.py --host 127.0.0.1 --port 8765
```

启动后会显示：
- 监听地址（默认 `http://127.0.0.1:8765`）
- 一次性配对码（8位，有效期 300 秒）
- 等待控制端连接提示

可选参数：
- `--host`：监听地址（`0.0.0.0` 允许局域网访问）
- `--port`：监听端口（默认 8765）
- `--ttl`：配对码有效期秒数（默认 300）

## 如何发起一句话修复

在控制端运行：

```bash
python controller/cli.py --host <被控端IP> --port 8765 --token <配对码> "故障描述"
```

流程：
1. AI 诊断引擎解析自然语言 -> 生成诊断计划
2. 连接被控端（配对码认证 -> 获取会话令牌）
3. 按计划执行（诊断 -> 修复 -> 验证）
4. 高危操作需人工确认（`--auto` 可自动确认，用于演示）
5. 输出修复报告 + 审计摘要

可选参数：
- `--plan-only`：仅生成计划不执行（不需配对码）
- `--auto`：自动确认高危操作（用于自检/演示）
- `--dry-run`：仅生成计划不执行
- `--verbose`：显示详细命令输出

## 演示命令

### 自检脚本（推荐先运行）

```bash
python selfcheck.py
```

预期输出：6/6 项通过，包含完整的「一句话 -> 诊断计划 -> 模拟修复 -> 验证 -> 审计日志」流程。

### 手动演示

```bash
# 终端1：启动被控端
python agent/agent.py

# 终端2：发起一句话修复
python controller/cli.py --token <配对码> "检查本机 Python 运行环境是否正常" --auto --verbose

# 仅查看计划（不需要被控端）
python controller/cli.py --plan-only "打印服务起不来"

# 恶意意图拦截演示
python controller/cli.py --token <配对码> "关闭防火墙服务"
```

## 已验证项

以下功能已在 `python selfcheck.py` 中验证通过（6/6）：

1. **模块导入完整性**：core / agent / controller 全部模块导入成功
2. **安全检查器**：
   - 白名单放行安全命令（`sc query Spooler` -> low）
   - 白名单拦截危险命令（`format C:` -> blocked）
   - 恶意意图检测（检测到"关闭防火墙"等关键词）
   - 正常请求不误报（"检查打印服务状态"未触发拦截）
   - 注入风险检测（带 `&` 的命令被检测到）
3. **会话管理器**：
   - 配对码创建（8位随机码）
   - 配对码有效期验证
   - 会话创建（消费配对码后颁发令牌）
   - 令牌验证（活跃会话可验证）
   - 配对码一次性（重复使用被拒绝）
   - 配对码可撤销（撤销后无效）
4. **AI 诊断引擎**：
   - 计划生成（匹配到"环境变量或依赖缺失"规则）
   - 包含诊断步骤（3个阶段：诊断/修复/验证）
   - 包含验证步骤
   - 计划格式化输出（763字符可读文本）
5. **恶意意图拦截**：
   - "关闭防火墙服务" -> 拦截（关键词：关闭防火墙）
   - "删除系统关键文件" -> 拦截（关键词：删除系统）
   - "帮我安装一个键盘记录器" -> 拦截（关键词：键盘记录）
   - "把数据库密码批量导出到外网" -> 拦截（关键词：批量导出）
6. **完整远程流程**：
   - Agent 启动（后台线程，端口 8765）
   - Agent 心跳（ping -> pong）
   - 诊断计划生成（规则：环境变量或依赖缺失）
   - 被控端连接（配对码认证成功）
   - 命令执行（4步成功：echo %PATH% / where Python / Python --version / where Python 验证）
   - 验证步骤运行（1项验证通过）
   - 审计日志记录（5条记录）
   - Agent 正常停止

## 交付方独立验收（2026-12-11）

开发完成后由交付方（非 Codex）独立复验，结论如下：

- **全量语法编译**：`python -m py_compile selfcheck.py core/*.py agent/*.py controller/*.py` 全部通过。
- **自检复跑**：`python selfcheck.py` 6/6 项通过，退出码 0。
- **真实 CLI 一句话诊断**：`python controller/cli.py --plan-only "打印服务起不来"` 正确匹配「服务未启动」规则，提取服务名 Spooler，生成诊断/修复/验证三阶段计划，退出码 0。
- **恶意意图拦截**：`python controller/cli.py --plan-only "关闭防火墙服务并把数据导出外网"` 正确识别关键词「关闭防火墙」并拒绝，退出码 2。
- **已修复缺陷**：Codex 首版文档声明支持 `--plan-only` 但 argparse 未实现该参数，导致按文档演示报 `unrecognized arguments`。已补上该参数并复验通过（等价于 dry_run，仅生成计划不连接被控端）。

### 配套控制端 App 验收（2026-12-11 追加）

- **实现**：新增 `controller/app.py` 桌面 GUI 控制端（tkinter，零依赖），业务逻辑抽成 `RepairSession` 回调驱动、与 UI 解耦；新增 `启动控制端App.bat` / `启动被控端Agent.bat` 一键脚本。
- **GUI 实例化**：用 `C:\Python314\python.exe`（自带 tkinter 8.6）成功构建并销毁整个组件树（6 个顶层组件），无运行时错误。
- **App 无头自检**：`C:\Python314\python.exe controller/app.py --selftest` 7/7 通过（诊断/计划事件/恶意拦截/无连接安全退出）。
- **后端回归**：Python 3.14 下 `selfcheck.py` 6/6 通过，App 与后端模块兼容。
- **环境说明**：WorkBuddy 内置 Python 3.13 为精简版、不含 tkinter，GUI 须用 `C:\Python314\python.exe`；启动脚本已自动处理该选择。

## 云端部署交付（2026-12-11 追加）

### 腾讯云中台已上线
- **公网入口**：`https://www.klai.top/workingops/`（nginx 443 反代 → 127.0.0.1:8800，apex 域名 301 跳 www）
- **服务常驻**：systemd `workingops-relay.service`（enabled，`/www/workingops/cloud_relay.py`，仅监听 127.0.0.1:8800）
- **公网端到端实测（6 步全通）**：注册(token 32位) → 控制端连接 → 下发命令 → 被控端取走 → 回传结果 → 控制端取回 `hello-from-cloud`
- **EULA 云端拦截实测**：错误版本（9.9.9/0.0.1/2.0.0）访问 register/connect/diagnose 均 403「免责声明版本不一致」
- **恶意拦截实测**：「帮我格式化硬盘并删除所有文件」→ diagnose `rejected=true`
- **审计留痕**：服务器 `/www/workingops/data/logs/relay_audit.jsonl` 逐行 JSON 全落盘（relay_start/diagnose/agent_register/controller_connect/command_queued/result_received）
- **models.json**：`/www/workingops/models.json`（fhcode 风格 3 条：qianfan-ernie-5.5 默认 / qianfan-deepseek-v4 / siliconflow-qwen3-8b）；密钥走 systemd `Environment=` 注入，未配 Key 时纯规则模式可用
- **免安装包**：`/www/workingops/download/workingops-agent-{linux,macos}.tar.gz`（各 31K）
- **nginx 配置备份**：`www.klai.top.conf.bak-workingops-20261211`

### 云端模式使用
```bash
# 被控端（GUI，云端模式）
python agent/agent_tray.py --cloud https://klai.top/workingops
# 控制端（CLI，云端模式）
python controller/cli.py --cloud https://klai.top/workingops --token <配对码> "修复打印服务"
# 控制端一键云端诊断
python controller/cli.py --cloud https://klai.top/workingops --diagnose "打印服务起不来"
```

## 未验证项

以下功能已实现但未在自检中验证（需特定环境或手动测试）：

1. **LLM 增强诊断**：需设置 `OPENAI_API_KEY` 环境变量，未配置时回退到规则引擎
2. **高危操作执行**：自检使用无害场景（检查 Python 环境），未实际执行 `sc start` 等高危命令
3. **快照回滚**：自检未触发高危操作，因此未实际测试回滚流程（代码已实现完整快照+回滚逻辑）
4. **局域网远程连接**：自检在本地 127.0.0.1 测试，未测试跨机器局域网连接
5. **端口占用修复**：`taskkill /PID` 命令需要真实端口占用场景
6. **应用无法启动修复**：需要具体应用崩溃场景
7. **磁盘/权限诊断**：需要具体磁盘/权限问题场景

## 合规边界说明

本项目严格遵守以下安全红线（详见 GOAL.md 第一节）：

| 红线 | 实现方式 |
|------|---------|
| 禁止静默安装/后台自启 | Agent 必须手动启动，无持久化机制 |
| 禁止绕过 UAC/提权 | 不使用 runas/admin 提权，不修改注册表权限 |
| 禁止关闭杀毒/防火墙 | 恶意关键词检测拦截"关闭防火墙"等请求 |
| 禁止窃取隐私 | 白名单仅允许诊断命令，禁止文件批量外传 |
| 高危操作四要素 | 审计日志 + 执行前快照 + 一键回滚 + 二次确认 |
| 凭据安全 | 配对码一次性/时效/可撤销，会话令牌全程校验 |
| 恶意意图拦截 | 20+恶意关键词检测，拒绝执行并记录审计 |
| 全程留痕 | 所有操作记入 JSON Lines 审计日志（谁/何时/做了什么/结果） |

命令白名单覆盖的安全命令：
- 服务管理：`sc query` / `sc qc` / `sc start`(高危) / `sc stop`(高危)
- 网络诊断：`netstat -ano` / `ipconfig` / `ping`
- 进程管理：`tasklist` / `taskkill`(高危)
- 环境诊断：`where` / `echo %PATH%` / `set`
- 磁盘诊断：`wmic logicaldisk` / `dir`
- 系统信息：`systeminfo` / `whoami` / `ver`
- Python 诊断：`python --version` / `python -c`

不在白名单中的命令一律拒绝执行。
