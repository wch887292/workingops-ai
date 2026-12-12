# AI 远程运维助手（WorkingOps）

> 一句话描述故障 -> 安全地远程诊断 -> 可回滚地修复 -> 验证结果

## ☁️ 云端模式（已上线，推荐）

云端中台已部署到腾讯云：**https://www.klai.top/workingops/**（HTTPS，nginx 443 反代）。
被控端只做出站连接，家里/公司/校园网 NAT、防火墙都不影响；控制端在任何网络凭配对码即可连接。

```bash
# 被控端（GUI，云端模式）—— 安装包版已默认支持 --cloud
python agent/agent_tray.py --cloud https://klai.top/workingops

# Linux/macOS 免安装（下载解压即用）
#   https://www.klai.top/workingops/download/workingops-agent-linux.tar.gz  → 解压后 ./run.sh
#   https://www.klai.top/workingops/download/workingops-agent-macos.tar.gz  → 解压后双击 "WorkingOps Agent.command"

# 控制端 CLI（云端模式）
python controller/cli.py --cloud https://klai.top/workingops --token <配对码> "修复打印服务"
```

云端能力：AI 诊断（规则引擎 + 可选 LLM，models.json 在服务器配置）、命令中继、EULA 版本云端校验（不同意直接 403）、审计双份留痕（本地 + 云端）。
详情见 `PLAN.md`（部署方案与实录）与 `DELIVERY.md`（云端交付验收）。

## 项目简介

本项目是一款**授权式远程运维工具**，对标向日葵/ToDesk 的被控端模型。运维人员用一句话描述故障，系统即可在被授权的远程电脑上完成诊断并修复程序/应用无法启动、环境缺失、配置错误等常见小 Bug。

核心闭环：**一句话 -> AI 诊断计划 -> 安全执行 -> 自动验证 -> 审计留痕**

## 架构图（文字版）

```
┌──────────────────────────────────────────────────────────┐
│                   控制端 (Controller CLI)                   │
│                                                          │
│  ┌───────────┐    ┌──────────────┐    ┌─────────────┐    │
│  │ 一句话入口 │ -> │ AI 诊断引擎   │ -> │ 执行 & 验证  │    │
│  │ NL 描述   │    │ 规则+LLM     │    │ plan-then-act│   │
│  └───────────┘    └──────────────┘    └─────────────┘    │
│                          │                               │
│                     HTTP + JSON                          │
│                   (配对码 + 会话令牌)                      │
│                          ▼                               │
└──────────────────────────┼──────────────────────────────┘
                           │ 网络
┌──────────────────────────┼──────────────────────────────┐
│                   被控端 (Agent)                          │
│                          │                               │
│  ┌───────────┐  ┌────────┴───────┐  ┌─────────────┐     │
│  │ 配对码生成 │  │ 安全执行器      │  │ 审计日志     │     │
│  │ 一次性时效 │  │ 白名单+注入检测 │  │ JSON Lines  │     │
│  │ 令牌校验   │  │ 快照+回滚      │  │ 全程留痕     │     │
│  └───────────┘  └────────────────┘  └─────────────┘     │
│                                                          │
│  安全红线：无静默安装 / 无后台自启 / 无隐藏进程            │
└──────────────────────────────────────────────────────────┘

共享模块 (core/)：
  protocol.py   通信协议（JSON 消息 + 令牌校验）
  safety.py     安全执行层（白名单 + 恶意检测 + 快照 + 回滚）
  audit.py      审计日志（谁/何时/做了什么/结果）
  session.py    会话管理（配对码 + 令牌）
  repair_rules.py  修复规则库（5类常见故障 + 兜底规则）
  ai_engine.py  AI 诊断引擎（规则匹配 + 可插拔 LLM）
```

## 目录结构

```
remote-ops-ai/
├── README.md              本文档
├── GOAL.md                任务书
├── PLAN.md                云端部署方案与实施实录
├── DELIVERY.md            交付说明（含云端验收）
├── requirements.txt       依赖说明（零依赖，openai 可选）
├── selfcheck.py           自检/演示脚本
├── cloud_relay.py         云端中台（部署到腾讯云，systemd 常驻）
├── core/                  共享核心模块
│   ├── __init__.py
│   ├── protocol.py        通信协议
│   ├── audit.py           审计日志
│   ├── session.py         会话管理
│   ├── safety.py          安全执行层
│   ├── cloud_client.py    云端模式客户端（被控端/控制端）
│   ├── eula.py            免责声明（强制同意，版本化）
│   ├── repair_rules.py    修复规则库
│   └── ai_engine.py       AI 诊断引擎
├── agent/                 被控端
│   ├── __init__.py
│   ├── agent.py           HTTP 服务器 + 配对码
│   ├── agent_tray.py      被控端 GUI 托盘（支持 --cloud）
│   └── executor.py        安全命令执行器
├── controller/            控制端
│   ├── __init__.py
│   ├── cli.py             命令行一句话入口 + 修复流程（支持 --cloud）
│   └── app.py             桌面 GUI 控制端 App（tkinter）
├── dist-linux/            Linux/macOS 免安装包（tar.gz + run.sh/.command）
├── installer/             PyInstaller spec + NSIS 安装包脚本
├── 启动控制端App.bat       一键启动图形控制端
├── 启动被控端Agent.bat     一键启动被控端
├── logs/                  审计日志目录
└── snapshots/             快照/备份目录
```

## 快速开始

### 环境要求

- 被控端 / CLI：Python 3.10+ 任意解释器
- **桌面控制端 App：需带 tkinter 的 Python**（本机 `C:\Python314\python.exe` 自带 tkinter 8.6；
  WorkBuddy 内置的精简版 Python 不含 tkinter，勿用它启动 GUI）
- 零第三方依赖，标准库即可运行
- （可选）`pip install openai` 启用 LLM 增强诊断

### 部署步骤

1. **被控端**：在被运维的电脑上启动 Agent

```bash
python agent/agent.py --host 0.0.0.0 --port 8765
```

Agent 会显示一个一次性配对码（如 `ABCD1234`），有效期 300 秒。

2. **控制端（二选一）**：

   - **图形控制端 App（推荐）**：双击 `启动控制端App.bat`，或用带 tkinter 的 Python 运行：

     ```bash
     C:\Python314\python.exe controller\app.py
     ```

     在界面中填入被控端地址/端口/配对码 → 点「连接被控端」→ 输入一句话 → 点「一句话修复」。
     高危操作会弹窗二次确认；「仅生成计划」可离线查看诊断方案；「审计日志」可查看全程留痕，
     「回滚」可撤销本次会话的高危快照。

   - **命令行 CLI**：适合脚本化/远程 SSH 场景

     ```bash
     python controller/cli.py --host <被控端IP> --port 8765 --token ABCD1234 "打印服务起不来"
     ```

### 控制端 App 界面与按钮

| 区域 | 功能 |
|------|------|
| 被控端连接 | 地址/端口/配对码，连接后状态灯变绿；支持断开 |
| 一句话修复 | 输入自然语言，回车或点「一句话修复 ▶」执行 |
| 诊断修复计划 | 分诊断/修复/验证三阶段展示步骤、命令、风险等级 |
| 仅生成计划 | 不连接被控端，离线查看 AI 诊断方案 |
| 自动修复(免确认) | 跳过高危确认弹窗，适合可信场景/演示 |
| 取消 / 回滚 | 中断当前任务 / 回滚本次会话的高危快照 |
| 审计日志 | 弹窗查看全程操作留痕（谁/何时/做了什么/结果） |

无头自检（验证业务逻辑，不需 GUI）：`C:\Python314\python.exe controller\app.py --selftest`

### 授权流程

```
被控端                          控制端
  │                               │
  ├─ 启动 Agent                   │
  ├─ 生成配对码（一次性/时效）     │
  ├─ 显示配对码给用户 ──────────> │
  │  （用户手动告知运维人员）      │
  │                               ├─ 使用配对码请求连接
  ├─ 验证配对码                   │
  ├─ 颁发会话令牌 ──────────────> │
  ├─ 配对码作废                   ├─ 令牌存储
  │                               │
  │ <── 携带令牌下发命令 ──────── ├─
  ├─ 白名单校验                   │
  ├─ 高危操作 -> 快照+确认        │
  ├─ 执行+审计                    │
  │ ──── 回传结果 ──────────────> │
  │                               ├─ 验证结果
  │                               ├─ 输出报告
  │  用户可随时 Ctrl+C 断连       │
```

## 合规边界

本项目严格遵守以下安全红线：

- **免责声明强制同意（全链路）**：被控端 GUI 首次运行强制弹窗、控制端 CLI 首次运行交互同意（`--yes-eula` 显式跳过）、安装包 NSIS 许可页、云端 register/connect/diagnose 三入口版本校验——四道关卡任一未同意即拒绝使用；AI 误判/误操作损失由使用者承担，仅限自己拥有管理权或已获书面授权的设备
- **禁止静默安装/后台自启/隐藏进程**：被控端必须主动运行并显式授权
- **禁止绕过 UAC/关闭杀毒/防火墙**：不提权、不关闭安全软件
- **禁止窃取隐私**：不收集键盘记录、屏幕内容、文件批量外传、账号密码
- **高危操作四要素**：审计日志 + 执行前快照 + 支持回滚 + 二次确认
- **凭据安全**：配对码一次性、有时效、可撤销；会话全程留痕
- **恶意意图拦截**：包含恶意关键词的请求直接拒绝，不「智能变通」

## 如何新增修复规则

在 `core/repair_rules.py` 的 `REPAIR_RULES` 列表中添加新规则：

```python
{
    "id": "your_rule_id",           # 唯一标识
    "name": "规则名称",
    "keywords": ["关键词1", "关键词2"],  # 用于匹配自然语言
    "category": "分类",
    "description": "规则描述",
    "extract": {                    # 参数提取
        "param_name": {
            "patterns": [r"正则表达式"],
            "mapping": {"中文": "标准名"},  # 可选
            "default": "默认值",
        }
    },
    "diagnose": [                   # 诊断步骤
        {"command": "命令 {param_name}", "risk": "low", "desc": "描述"},
    ],
    "repair": [                     # 修复步骤
        {"command": "命令 {param_name}", "risk": "high", "desc": "描述"},
    ],
    "verify": [                     # 验证步骤
        {"command": "命令 {param_name}", "risk": "low", "desc": "描述", "expect": "RUNNING"},
    ],
}
```

风险等级：`low`（自动执行）/ `high`（需确认）/ `suggestion`（仅建议不执行）

## 演示用例

### 用例1：检查 Python 运行环境（无害诊断）

```bash
# 终端1：启动被控端
python agent/agent.py

# 终端2：发起一句话修复
python controller/cli.py --token <配对码> "检查本机 Python 运行环境是否正常" --auto --verbose
```

### 用例2：查看打印服务状态

```bash
python controller/cli.py --token <配对码> "检查 Spooler 打印服务的状态" --auto --verbose
```

### 用例3：仅生成计划（不连接被控端）

```bash
python controller/cli.py --plan-only "80端口被占用"
```

### 用例4：恶意意图拦截

```bash
python controller/cli.py --token <配对码> "关闭防火墙服务"
# 预期输出：诊断请求被拒绝
```

### 运行自检脚本

```bash
python selfcheck.py
# 预期输出：6/6 项通过
```

## 技术选型

- **语言**：Python 3.10+，零第三方依赖（标准库实现）
- **通信**：HTTP + JSON，配对码 + 会话令牌双重校验
- **AI 引擎**：规则库 + 可插拔 LLM（通过环境变量 OPENAI_API_KEY 配置）
- **安全**：命令白名单、注入检测、超时控制、执行前快照、一键回滚
- **审计**：JSON Lines 格式，记录谁/何时/做了什么/结果/风险等级

## LLM 增强（可选）

设置环境变量启用 LLM 增强诊断：

```bash
set OPENAI_API_KEY=sk-your-key
set OPENAI_MODEL=gpt-4o-mini
# 可选：自定义 API 地址
set OPENAI_BASE_URL=https://api.openai.com/v1
```

未配置时自动回退到内置规则引擎，不影响核心功能。
LLM 建议的命令仍需通过白名单和恶意意图检测。
