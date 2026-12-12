# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹

# WorkingOps 云端部署方案（PLAN）

> 版本：2026-12-11.2 ｜ 状态：**已部署上线**（2026-12-11 完成）
> 目标：AI 能力上云 + 跨网远程运维 + Linux/macOS 免安装被控端 + 全链路免责声明

## ✅ 部署实录（2026-12-11 已完成）

| 项 | 实际结果 |
|---|---|
| 中台服务 | `/www/workingops/cloud_relay.py`，systemd `workingops-relay.service`（enabled + active，127.0.0.1:8800，仅内网监听） |
| nginx 反代 | `/www/server/panel/vhost/nginx/www.klai.top.conf` 插入 `location /workingops/` → 127.0.0.1:8800（备份 `.bak-workingops-20261211`） |
| 公网入口 | `https://www.klai.top/workingops/api/status` → **200**（apex `klai.top` 301 跳 www，客户端跟随即可） |
| EULA 拦截 | 公网实测：错误版本 register/connect/diagnose 均 **403**「免责声明版本不一致」 |
| 端到端 6 步 | 公网实测全通：注册(token 32位)→连接→下发→被控端取→回传→控制端取结果 `hello-from-cloud` |
| 恶意拦截 | 「帮我格式化硬盘并删除所有文件」→ diagnose `rejected=true`（关键词：格式化） |
| 审计留痕 | `/www/workingops/data/logs/relay_audit.jsonl` 逐行 JSON：relay_start/diagnose/agent_register/token_issued/controller_connect/command_queued/result_received 全部落盘 |
| models.json | `/www/workingops/models.json`（fhcode 风格 3 条：qianfan-ernie-5.5 默认 / qianfan-deepseek-v4 / siliconflow-qwen3-8b），密钥走 systemd `Environment=` 注入（unit 内已留注释模板，**未配 Key 时纯规则模式可用**） |
| 免安装包 | `/www/workingops/download/workingops-agent-{linux,macos}.tar.gz`（各 31K）已上服务器 |
| 测试残留 | e2e 测试 devices.json/审计/日志已清理，服务重启后 devices=0 干净状态 |

**注意**：apex `https://klai.top/workingops/...` 会 301 跳到 `https://www.klai.top/workingops/...`，`core/cloud_client.py` 的 `DEFAULT_RELAY` 已用 `https://klai.top/workingops`（urllib 自动跟随 301，实测可用）；也可直接填 `https://www.klai.top/workingops`。

---

## 一、总体架构：云端中台模式（Agent 主动外连）

```
┌──────────────┐   主动外连(出站)   ┌──────────────────────┐   HTTPS(443)   ┌──────────────┐
│  被控端 Agent  │ ───────────────► │  腾讯云中台 (klai.top) │ ◄──────────── │  控制端 App/CLI │
│  Win/Linux/Mac│   注册/长轮询/回传  │  cloud_relay.py       │  连接/下发/取结果 │  任何网络均可    │
└──────────────┘                   │  · 设备注册表          │                └──────────────┘
                                   │  · 配对码→设备 映射     │
                                   │  · 命令队列 + 结果回传  │
                                   │  · AI 诊断引擎(规则+LLM)│
                                   │  · EULA 版本校验        │
                                   │  · 全程审计落盘          │
                                   └──────────────────────┘
```

**为什么用中台模式（而不是直连）**：
1. 被控端**只做出站连接**——家里/公司/校园网有 NAT、防火墙拦入站都不影响，彻底解决「跨机连不上」。
2. 控制端和被控端**互不需要知道对方 IP**，只需同一个云端 + 配对码。
3. AI 诊断放云端：被控端不需要任何 API Key，密钥只存服务器，安全且统一升级。
4. 审计日志云端+本地双份，可追溯。

**云端落点**：腾讯云 `111.229.190.132`（klai.top），部署 `/www/workingops/`，systemd 常驻，**走 nginx 反向代理复用 443 HTTPS**（`https://klai.top/workingops/...`），不开新端口、不暴露明文。

---

## 二、云端中台设计（cloud_relay.py，纯标准库）

### API 端点（挂 /workingops/ 前缀）
| 端点 | 方法 | 请求 | 响应 | 说明 |
|---|---|---|---|---|
| `/api/agent/register` | POST | device_id, hostname, os, pairing_code, eula_version | agent_token | 被控端注册，配对码上云 |
| `/api/agent/poll` | POST | agent_token | commands[] 或空 | 长轮询取命令 |
| `/api/agent/result` | POST | agent_token, command_id, result | ok | 回传执行结果 |
| `/api/agent/heartbeat` | POST | agent_token | ok | 心跳保活 |
| `/api/controller/connect` | POST | pairing_code, eula_version | session_token, device_id | 控制端凭配对码连接 |
| `/api/controller/command` | POST | session_token, command | command_id | 下发命令入队 |
| `/api/controller/result` | GET | session_token, command_id | result | 取执行结果 |
| `/api/diagnose` | POST | nl_text, eula_version | plan | AI 诊断（规则引擎+LLM 增强） |
| `/api/status` | GET | - | 健康信息 | 监控 |

### 安全设计
- 配对码一次性 + 时效（300s）+ 可撤销，与本地版一致
- agent_token / session_token 均为随机 32 位，绑定设备/会话
- 命令队列每条带 command_id，结果带执行者、耗时、审计 id
- EULA 版本校验：register / connect / diagnose 三个入口都要求 `eula_version == 当前版本`，拒绝则 403
- 审计：`/www/workingops/logs/audit.jsonl`（UTF-8，逐行 JSON）
- 数据持久化：`devices.json`（设备表）+ 内存队列（重启清空队列，设备表保留）

### AI 诊断（fhcode 风格 models.json）
- 服务器放 `/www/workingops/models.json`：`[{"name","base_url","api_key_env","model","default"}]`
- 密钥一律走环境变量（systemd `Environment=`），**绝不落盘明文**
- 默认用规则引擎（零成本、离线可用），LLM 增强失败自动回退规则计划
- 未配 Key 时 `/api/diagnose` 纯规则也能用

---

## 三、被控端改造（agent 云端模式）

- `agent/agent.py` / `agent_tray.py` 增加 `--cloud <中台URL>` 模式：
  1. 本地生成 device_id（首次生成存 `%APPDATA%/RemoteOpsAI/device.json`，Linux/macOS 存 `~/.workingops/`）
  2. 生成配对码（本地 GUI 依旧大字显示）→ 注册到云端
  3. 长轮询云端取命令 → 本地 SafeExecutor 白名单执行 → 回传结果
  4. 心跳保活；掉线自动重连（指数退避）
- 直连模式保留（局域网内更快），云端模式与直连模式二选一
- GUI 托盘显示：云端已连接 / 配对码 / 自动续期（零操作不变）

## 四、控制端改造（controller 云端模式）

- `controller/cli.py` / `app.py` 增加 `--cloud <中台URL>`：
  - 凭配对码 connect → session_token
  - 下发命令 → 轮询结果 → 展示（流程与直连完全一致，仅通信层换云）
- 控制端同样强制 EULA 同意

## 五、Linux / macOS 被控端：免安装一键运行

**原则：不打包 exe、不装服务，下载即运行，纯 Python 标准库。**

| 系统 | 形态 | 运行方式 | 说明 |
|---|---|---|---|
| Linux | `workingops-agent-linux.tar.gz` | 解压 → `./run.sh` | run.sh 自动找 python3，缺则提示一键安装命令 |
| macOS | `workingops-agent-macos.tar.gz` | 解压 → **双击 `WorkingOps Agent.command`** | .command 双击即开终端运行；首次需 `chmod +x`（readme 一行命令）或右键-打开 |

- 包内含：core/ + agent/ + run.sh / .command + README + EULA
- 终端里直接显示配对码（Linux/macOS 无托盘，终端即界面）
- 同样支持 `--cloud` 模式；`--help` 有完整说明
- 服务器上尝试 PyInstaller 出 Linux 单文件二进制（可选加速项，失败不影响 tar.gz 方案）

## 六、免责声明（全链路强制同意）

**文案核心**：本工具借助 AI 自动诊断与执行修复命令，AI 可能误判/误操作导致数据损失或系统异常；使用者须自行承担在**自己拥有管理权或已获书面授权**的设备上使用的责任；禁止用于未授权设备；重要数据请先备份。

### 四道关卡（任一未同意 → 拒绝服务）
1. **Windows 安装包**：NSIS 许可页展示完整免责声明，必须点「我同意」才能继续安装（不同意直接退出）
2. **被控端 GUI（Windows 托盘 / macOS .command）**：首次运行弹窗全文，必须点「同意并继续」；记录 `%APPDATA%/RemoteOpsAI/eula.json`（版本+时间）；版本升级后重新弹
3. **控制端 CLI**：首次运行交互式同意（`--yes-eula` 可跳过交互但必须显式传）；同意记录本地
4. **云端校验**：register / connect / diagnose 三个入口都校验 `eula_version`，不同意直接 403 —— 即使有人绕过本地弹窗，云端也拦住

## 七、实施顺序与验收

| 步骤 | 内容 | 验收 |
|---|---|---|
| 1 | cloud_relay.py 中台（本机可跑） | 本机起服务，register/connect/command/result 全通 |
| 2 | agent/controller 云端模式 + EULA 模块 | 本机双端连同一中台端到端跑通；拒绝 EULA 被拦 |
| 3 | Linux/macOS 包 + 一键脚本 | tar.gz 解压 run.sh 跑通（本机 WSL 或服务器验证） |
| 4 | 腾讯云部署（备份 nginx → 上传 → systemd → 反代） | `https://klai.top/workingops/api/status` 200 |
| 5 | 真机端到端：本机被控端连云 → 控制端连云 → 执行命令 | 全链路审计两侧落盘 |
| 6 | 文档 + 工作日志 | README/DELIVERY/PLAN 同步 |

## 八、风险与边界（如实声明）

- 云端是**明文 HTTP 服务**，靠 nginx 443 反代套 HTTPS；若直接暴露 8765 端口则明文（部署时不开）
- 服务器 1.9G 内存小，中台纯 stdlib 单进程足够（并发 ≤ 数十设备无压力）
- LLM Key 配置在服务器环境变量，代码零硬编码；未配 Key 时纯规则模式可用
- 本方案不改变合规红线：授权式运维，配对码+EULA+审计三重授权边界，禁止未授权控制
