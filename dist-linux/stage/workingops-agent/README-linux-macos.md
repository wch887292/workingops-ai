# WorkingOps AI 远程运维助手 —— Linux / macOS 被控端

晋江市虹启智信息咨询工作室 · 飞扬研发中心 · 负责人 吴赐虹

## 免安装一键运行（无需安装客户端）

本包**不需要安装**，解压即用，纯 Python 标准库（Python 3.8+，零第三方依赖）。

### Linux

```bash
tar -xzf workingops-agent-linux.tar.gz && cd workingops-agent
chmod +x run.sh
./run.sh --cloud https://klai.top/workingops
```

- 终端会显示**配对码**，把它告诉运维人员即可，其余无需操作。
- 若提示缺 Python 3：`sudo apt install -y python3`（Ubuntu/Debian）或 `sudo yum install -y python3`（CentOS）。

### macOS

1. 解压：双击 tar.gz（或 `tar -xzf workingops-agent-macos.tar.gz`）
2. 首次授权（只需一次）：终端执行
   ```bash
   chmod +x "WorkingOps Agent.command"
   ```
   或：右键 `WorkingOps Agent.command` → 打开（绕过 Gatekeeper 提示）
3. **双击 `WorkingOps Agent.command`** —— 终端自动打开并显示配对码

### 云端模式（推荐）

```bash
python3 workingops_agent_cloud.py --cloud https://klai.top/workingops
```

- 被控端**主动外连**云端中台（出站连接，无需公网 IP、无需开端口、NAT/防火墙不影响）
- 控制端凭配对码经云端连接，可跨任意网络远程运维
- 本机 8765 端口监听保留：局域网内仍可用直连模式

### 直连模式（局域网）

```bash
./run.sh            # 或 python3 agent/agent.py --host 0.0.0.0 --port 8765
```

## 免责声明

首次运行会弹出/显示**免责声明**，必须同意才能使用；不同意程序直接退出。
AI 可能误判误操作造成损失，请在**自己拥有管理权或已获书面授权**的设备上使用。

## 安全边界

- 配对码一次性 + 300 秒时效 + 自动换新（被控端零操作）
- 命令白名单 + 高危二次确认 + 快照回滚
- 全程审计留痕（本地 + 云端双份）
- 禁止未授权使用；停止：终端 Ctrl+C 即可
