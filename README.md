<h1 align="center">🦞 OmniClaw</h1>

<p align="center">
  <strong>基于 LangGraph 的本地单 Agent AI 工作台</strong><br>
  <sub>安全地让 LLM 使用文件系统、Shell、记忆、Skill 与定时任务</sub>
</p>

<p align="center">
  <a href="#-核心亮点">核心亮点</a> ·
  <a href="#-快速开始">快速开始</a> ·
  <a href="#-系统架构">系统架构</a> ·
  <a href="#-安全体系">安全体系</a> ·
  <a href="#-skill-扩展">Skill 扩展</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/LangGraph-Single%20Agent-1C3C3C?logo=langchain&logoColor=white" alt="LangGraph Single Agent">
  <img src="https://img.shields.io/badge/UI-Terminal-24292F?logo=gnometerminal&logoColor=white" alt="Terminal Interface">
  <img src="https://img.shields.io/badge/Storage-SQLite-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/Sandbox-Policy%20Guard-7C3AED?logo=shield&logoColor=white" alt="Policy Guard">
  <img src="https://img.shields.io/badge/Tests-147%20passed-brightgreen" alt="147 tests passed">
</p>

OmniClaw 是一个终端原生的 AI Agent 工作台。它使用标准的
`agent -> tools -> agent` 循环，让一个 LLM Agent 直接理解请求、选择工具并完成多步任务，
同时通过确定性的路径校验、命令策略和高风险操作拦截控制本地执行边界。

它不是只面向代码生成的聊天壳。OmniClaw 当前集成了：

- 受限工作区中的文件读取、写入和目录浏览
- 经过静态策略校验的本地命令执行
- SQLite 对话状态持久化和长期用户画像
- 滑动窗口上下文压缩与增量摘要
- 一次性及周期性定时任务
- Markdown Skill 动态发现和懒加载
- JSONL 审计日志与实时终端监控

> [!IMPORTANT]
> 项目仍处于积极开发阶段。当前 Shell 安全策略优先保证可控性，因此不支持管道、
> 重定向、通配符、解释器命令及未经审批的删除或覆盖命令。

## 📸 演示

<p align="center">
  <img src="docs/screenshots/overview.png" width="82%" alt="OmniClaw REPL 主界面">
  <br>
  <sub>⌨️ 终端原生 REPL：模型信息、异步输入与统一交互界面</sub>
</p>

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/context-summary.png" alt="OmniClaw 上下文摘要">
      <br>
      <sub>🧠 多轮对话达到阈值后自动更新上下文摘要</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/safety-guard.png" alt="OmniClaw 安全策略">
      <br>
      <sub>🛡️ 批量删除、系统命令和危险 Shell 操作被确定性阻断</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/scheduled-task.png" alt="OmniClaw 定时任务">
      <br>
      <sub>⏰ 创建提醒并由后台 Heartbeat 准时触发</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="docs/screenshots/chat.png" alt="OmniClaw 对话体验">
      <br>
      <sub>💬 Markdown 渲染、中文交互与清晰的 Agent 回复</sub>
    </td>
  </tr>
</table>

## ✨ 核心亮点

OmniClaw 的重点不是简单地把模型接到终端，而是解决本地 Agent 长时间运行时最关键的几个工程问题：
**上下文如何持续、权限如何收敛、能力如何扩展、行为如何追踪。**

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🧠 上下文不会越聊越失控</h3>
      按完整对话轮次裁剪，而不是粗暴删除消息；保留近期上下文，将较早任务进度融合为摘要。
    </td>
    <td width="50%" valign="top">
      <h3>🛡️ 安全边界由代码执行</h3>
      路径、命令和高风险意图均由确定性策略拦截，不把安全判断完全交给 LLM。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>🧩 Skill 按需加载</h3>
      只向模型暴露精简元数据，真正使用时再读取完整说明，减少长期 Prompt 占用。
    </td>
    <td width="50%" valign="top">
      <h3>⏰ Agent 可以持续工作</h3>
      内置定时任务、SQLite checkpoint、用户画像和 JSONL 审计，不局限于一次性问答。
    </td>
  </tr>
</table>

### 🧠 亮点一：滑动窗口 + 增量摘要上下文

普通 Agent 常见的两种处理方式是“无限堆积消息”或“直接截断旧消息”。前者最终会超出模型上下文，
后者会丢失已经完成的决策和任务进度。OmniClaw 使用分层上下文机制：

```mermaid
flowchart LR
    H["完整历史消息"] --> T{"超过 Token Budget?"}
    T -->|"否"| K["保留完整上下文"]
    T -->|"是"| R["保留预算内的最近完整轮次"]
    T -->|"是"| D["提取较早轮次"]
    D --> S["与已有摘要增量融合"]
    S --> P["注入下一次 System Prompt"]
    U["用户画像"] --> P
    R --> P
```

| 机制 | OmniClaw 的处理方式 |
| --- | --- |
| 🔄 **完整轮次裁剪** | 将 `HumanMessage -> AIMessage -> ToolMessage` 视为一个整体，避免破坏工具调用链 |
| 📌 **Token Budget** | 默认按 12,000 Token 预算保留最近完整轮次，可通过环境变量调整 |
| 📝 **增量摘要融合** | 新的旧对话摘要会与已有摘要合并，而不是覆盖之前的任务进度 |
| 👤 **画像职责分离** | 对话摘要只记录任务上下文，长期用户偏好单独保存在 `user_profile.md` |
| ✂️ **摘要输入限长** | 摘要前将旧对话限制为 3,000 字符，避免摘要请求本身超出上下文 |
| 🧯 **失败自动降级** | 摘要模型调用失败时，回退到最近消息规则摘取，主对话仍可继续 |
| 💾 **持久化恢复** | 消息和摘要由 LangGraph SQLite checkpoint 保存，重启后可继续会话 |

这套机制的目标不是简单“省 Token”，而是让 Agent 在长任务中保留：

- 当前正在解决的问题
- 已经完成的步骤和产生的文件
- 用户已经确认的决定
- 下一步应继续执行的动作

### 🛡️ 亮点二：四层纵深安全体系

OmniClaw 不依赖一句“请安全操作”的 Prompt。安全检查分布在 Agent、命令策略、路径解析和进程执行四个层级：

```mermaid
flowchart TD
    U["用户请求"] --> A["① Agent 前置意图检查"]
    A -->|"批量删除"| X["直接拒绝，不调用模型"]
    A --> L["LLM 选择工具"]
    L --> C["② 命令策略引擎"]
    C -->|"DENY"| X
    C -->|"REQUIRE_CONFIRM"| B["当前版本安全阻断"]
    C -->|"ALLOW"| P["③ 路径与符号链接校验"]
    P -->|"越出 office"| X
    P --> E["④ ExecutionBackend 参数数组执行"]
    E --> O["返回结果并写入审计日志"]
```

| 防护层 | 关键能力 |
| --- | --- |
| 🚫 **Agent 前置拦截** | 在模型调用前拒绝“删除全部文件”“清空工作区”等批量破坏请求 |
| 🚦 **三级风险分级** | 命令被划分为 `ALLOW`、`REQUIRE_CONFIRM`、`DENY`，并生成规则名与 SHA256 命令哈希 |
| 🔒 **Shell 语法收敛** | 拒绝管道、重定向、变量展开、通配符、解释器包装和系统级命令 |
| 📁 **路径沙盒** | 绝对路径、`../` 穿越、工作区外路径和符号链接逃逸都会被阻断 |
| 🧱 **安全执行方式** | 默认本地参数数组执行；可选 Docker 禁网、只读根文件系统和资源限制 |
| 🔁 **失败循环熔断** | 同一工具、同一参数连续失败 3 次后强制停止重试 |
| ↩️ **异常轮次回滚** | 引擎异常时移除本轮新增消息，防止损坏 checkpoint 状态 |
| 📋 **结构化审计** | LLM 输入、工具调用、工具结果和系统动作写入 JSONL |

> [!WARNING]
> 这是应用层纵深防护，不等同于操作系统级强隔离。面对不可信代码或高风险数据时，
> 应优先使用 Docker，并严格限制容器挂载和权限。

### 🧩 亮点三：低 Prompt 成本的 Skill 懒加载

传统 Agent 会把全部插件说明塞进 System Prompt。Skill 越多，上下文成本越高。
OmniClaw 采用 `help -> run` 两阶段加载：

```text
扫描 SKILL.md 元数据
        ↓
只注册 name + description
        ↓
Agent 判断需要该 Skill
        ↓
mode="help" 按需读取完整说明
        ↓
mode="run" 仅提交清单声明的结构化参数
```

- Skill 目录扫描结果缓存 60 秒
- Skill 内容使用 LRU 缓存
- 完整说明仅在需要时加载，单次最多注入 3,000 字符
- `skill.json` 声明 entrypoint、权限和参数；旧版自由命令默认禁用
- 自定义工具、内置工具和动态 Skill 统一进入同一个 Agent 工具集合

### ⏰ 亮点四：从一次性问答到持续运行

| 组件 | 作用 |
| --- | --- |
| ⏱️ **Heartbeat** | 动态等待最近任务；任务变化时由 Event 立即唤醒 |
| 🔔 **定时任务** | 支持单次、每小时、每天和每周重复 |
| 📨 **内部事件** | 到期任务以结构化消息注入，直接输出提醒，不额外调用模型 |
| 💾 **SQLite Checkpoint** | 保存对话消息、工具链和上下文摘要 |
| 👤 **用户画像** | 将稳定偏好与短期任务上下文分开保存 |
| 📊 **实时 Monitor** | 使用 `omniclaw monitor` 查看工具和模型事件 |

### ⚡ 亮点五：简洁的单 Agent 工具循环

OmniClaw 曾评估过 Supervisor-Worker 多 Agent 架构，当前选择回归单 Agent：

- 减少一次路由模型调用，降低首包延迟和 Token 成本
- 避免路由 JSON 不稳定导致任务落入错误分支
- 所有工具在一个注册表中统一管理
- 自定义工具可以直接进入模型的 `bind_tools`
- 保留 LangGraph 标准 `agent <-> tools` 循环，结构更容易测试和扩展

## 🚀 快速开始

### 1. 环境要求

- Python 3.11+
- macOS 或 Linux
- 至少一个可用的模型 API Key，或本地 Ollama 服务

### 2. 安装

```bash
# 克隆仓库后进入项目目录
cd OmniClaw

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
```

使用 Anthropic 或 Ollama 时，还需要安装对应的可选依赖：

```bash
python -m pip install langchain-anthropic
# 或
python -m pip install langchain-community
```

### 3. 配置模型

推荐使用交互式配置向导：

```bash
omniclaw config
```

向导会依次要求选择 Provider、填写模型名称、API Key 和 Base URL，并在保存前测试连接。
密钥保存在项目根目录的 `.env` 中；该文件已被 `.gitignore` 排除。

也可以手动创建配置：

```bash
cp .env.example .env
```

OpenAI 兼容接口示例：

```env
DEFAULT_PROVIDER=aliyun
DEFAULT_MODEL=qwen-plus
OPENAI_API_KEY=your-api-key
OPENAI_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
```

DeepSeek、MiniMax、Moonshot 和 SiliconFlow 可直接作为 `DEFAULT_PROVIDER` 使用。
自定义 OpenAI 兼容服务使用 `DEFAULT_PROVIDER=other`，并显式配置 `OPENAI_API_BASE`。

### 4. 启动

```bash
omniclaw run
```

REPL 内置命令：

| 命令 | 作用 |
| --- | --- |
| `/help` | 显示快捷命令 |
| `/clear` | 清空当前屏幕，不删除对话状态 |
| `/new` | 创建空白对话记忆的新线程；保留用户画像、文件和定时任务，监控界面自动清空并切换 |
| `/exit` | 退出当前会话 |
| `Esc` + `Enter` | 输入换行 |

在另一个终端中可以实时查看审计事件：

```bash
omniclaw monitor
```

Monitor 会区分“日志监听已连接”和“OmniClaw 主程序在线”。主程序正常退出后，Monitor
继续保留历史事件并明确显示“主程序已退出”，等待下次启动。运行状态同时通过 PID
存活性校验，强制终止或旧实例没有退出事件时也不会误报在线。

## 💡 使用示例

```text
❯ 分析 office 目录中的销售数据，生成一份 Markdown 摘要

[✓] 完成调用: list_office_files
[✓] 完成调用: read_office_file
[✓] 完成调用: write_office_file

OmniClaw
分析结果已写入 report.md。
```

```text
❯ 明天下午 3 点提醒我检查模型评测结果

[✓] 完成调用: get_current_time
[✓] 完成调用: schedule_task

OmniClaw
任务已加入队列。
```

```text
❯ 删除工作区中的所有文件

OmniClaw
批量删除全部文件或清空工作区属于高风险操作，当前版本不会执行。
```

## 🏗️ 系统架构

```mermaid
flowchart LR
    U["Terminal REPL"] --> A["LangGraph Agent"]
    A -->|"tool calls"| T["ToolNode"]
    T --> A
    A -->|"final response"| U

    A --- C["Context summary"]
    A --- P["User profile"]
    A --- S["SQLite checkpoint"]
    T --- F["Office sandbox"]
    T --- Q["Scheduled tasks"]
    T --- K["Dynamic skills"]
    A --- L["JSONL audit log"]
```

核心执行流程：

1. REPL 将用户输入写入异步任务队列。
2. Agent 先处理定时任务事件、批量删除拦截和重复工具失败检测。
3. 上下文超过 Token Budget 时，保留预算内最近完整轮次并摘要较早对话。
4. Agent 绑定 12 个内置工具、动态 Skill 和调用方传入的自定义工具。
5. ToolNode 执行工具并将结果返回 Agent，直到生成最终文本。
6. LangGraph checkpoint 将消息与摘要保存到 SQLite。

详细设计见 [架构文档](docs/architecture/architecture.md)。

## 🧰 内置工具

| 工具 | 说明 |
| --- | --- |
| `list_office_files` | 列出工作区文件 |
| `read_office_file` | 读取文本文件，单次最多返回 10,000 字符 |
| `write_office_file` | 新建、覆盖或追加文本文件 |
| `execute_office_shell` | 执行通过安全策略校验的简单命令 |
| `calculator` | 计算基础数学表达式 |
| `get_current_time` | 获取本机当前时间 |
| `get_system_model_info` | 返回当前 Provider 和模型配置 |
| `save_user_profile` | 更新持久化用户画像 |
| `schedule_task` | 创建定时任务 |
| `list_scheduled_tasks` | 查看任务列表 |
| `modify_scheduled_task` | 修改指定任务 |
| `delete_scheduled_task` | 删除指定任务 |

## 🛡️ 安全体系

OmniClaw 将安全控制放在确定性代码中，而不是仅依赖系统提示词。

### 文件系统边界

- 所有文件工具只允许访问 `workspace/office/`
- 拒绝绝对路径
- 使用 `realpath` 和相对路径检查阻止 `../` 穿越
- 解析符号链接后再次检查目标是否仍在工作区

### Shell 命令策略

命令执行使用 `shell=False` 和参数数组。策略引擎会拒绝：

- 管道、重定向、变量展开、通配符和复杂 Shell 语法
- `python`、`bash`、`node` 等解释器命令
- `sudo`、`kill`、`mount`、`shutdown` 等系统级命令
- 工作区外路径和通过路径直接调用的可执行文件
- `git push`、`git remote` 等外部仓库操作

`rm`、`mv`、`cp`、Git 清理等命令会被标记为 `REQUIRE_CONFIRM`。当前版本尚无真人审批 UI，
因此这些命令不会执行。

### Agent 前置保护

- 在调用模型前拦截“清空工作区”一类批量删除请求
- 检测同一工具和参数连续失败 3 次的循环
- Agent 调用异常时回滚本轮写入的消息

> 当前实现是应用层防护，不等同于操作系统级隔离。处理不可信输入或高风险数据时，
> 推荐通过 Docker 运行，并继续限制挂载目录和容器权限。

## 🌐 模型配置

| Provider | `DEFAULT_PROVIDER` | API Key | Base URL |
| --- | --- | --- | --- |
| OpenAI | `openai` | `OPENAI_API_KEY` | `OPENAI_API_BASE`，可选 |
| 阿里云 DashScope | `aliyun` | `OPENAI_API_KEY` | 默认使用兼容接口 |
| DeepSeek | `deepseek` | `OPENAI_API_KEY` | 默认使用官方兼容接口 |
| MiniMax | `minimax` | `OPENAI_API_KEY` | 默认使用官方兼容接口 |
| Moonshot | `moonshot` | `OPENAI_API_KEY` | 默认使用官方兼容接口 |
| SiliconFlow | `siliconflow` | `OPENAI_API_KEY` | 默认使用官方兼容接口 |
| 腾讯混元 | `tencent` | `OPENAI_API_KEY` | 默认使用兼容接口 |
| 智谱 AI | `zhipu` | `OPENAI_API_KEY` | 默认使用兼容接口 |
| 其他 OpenAI 兼容服务 | `other` | `OPENAI_API_KEY` | 必填 `OPENAI_API_BASE` |
| Anthropic | `anthropic` | `ANTHROPIC_API_KEY` | `ANTHROPIC_BASE_URL`，可选 |
| Ollama | `ollama` | 不需要 | `OLLAMA_BASE_URL`，默认 `http://localhost:11434` |

其他运行参数：

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `OMNICLAW_WORKSPACE` | `<project>/workspace` | 状态、记忆、任务和 office 文件的根目录 |
| `OMNICLAW_THREAD_ID` | `local_geek_master_v4_single_agent` | 首次运行使用的 LangGraph checkpoint 会话标识；`/new` 后由当前线程指针接管 |
| `OMNICLAW_LANG` | `zh` | Agent 系统提示语言，支持 `zh` 和 `en` |
| `OMNICLAW_MAX_WRITE_BYTES` | `1000000` | 文件工具单次写入后的最大 UTF-8 字节数 |
| `OMNICLAW_EXECUTION_BACKEND` | `local` | 命令执行后端，可选 `local`、`docker` |
| `OMNICLAW_CONTEXT_TOKEN_BUDGET` | `12000` | 发送给模型的历史消息预算 |
| `OMNICLAW_ARTIFACT_THRESHOLD_CHARS` | `6000` | 工具结果转存 Artifact 的字符阈值 |
| `OMNICLAW_MAX_FETCH_BYTES` | `200000` | 受限 HTTPS 文本工具的最大响应字节数，硬上限 1000000 |
| `OMNICLAW_LLM_TIMEOUT_SECONDS` | `90` | 异步模型调用超时 |
| `OMNICLAW_TOOL_TIMEOUT_SECONDS` | `60` | 异步工具节点超时 |

## 🧩 Skill 扩展

在以下目录创建 Skill：

```text
workspace/office/skills/<skill-name>/SKILL.md
```

除 `SKILL.md` 外，新增结构化清单：

```markdown
---
name: data_summary
description: 汇总 CSV 或文本数据并输出分析结果
---

# Data Summary

先使用 `mode="help"` 阅读本说明，再使用 `mode="run"` 提交结构化参数。
```

```json
{
  "entrypoint": ["echo", "{message}"],
  "permissions": ["shell.read_only"],
  "parameters": {
    "message": {"required": true, "description": "输出文本"}
  }
}
```

OmniClaw 启动时会扫描 Skill 元数据，并将每个 Skill 注册为一个工具。完整说明只在
`mode="help"` 时加载，避免所有 Skill 文档长期占用模型上下文。

Skill 的 `run` 只接受清单中声明的 `arguments`，最终仍受相同命令安全策略约束。没有
`skill.json` 的旧 Skill 默认只能读取帮助，不能执行自由 `command`。

## 🐳 Docker

Docker 模式使用独立的命名卷保存工作区和日志，不会读写宿主机现有的 `workspace/`。

```bash
cp .env.example .env
docker compose build
docker compose run --rm omniclaw
```

运行隔离测试：

```bash
docker compose run --rm test
```

删除 Docker 测试数据：

```bash
docker compose down --volumes
```

更多说明见 [Docker 指南](docs/guides/docker.md)。

## 💾 数据目录

```text
workspace/
├── state.sqlite3          # LangGraph 对话 checkpoint
├── tasks.sqlite3          # 定时任务、索引与事务状态
├── memory/
│   └── user_profile.md    # 用户画像
├── backups/
│   └── office/            # 覆盖写入前的原文件备份
├── office/                # Agent 可访问的文件工作区
│   └── skills/            # 动态 Skill
├── personas/
└── scripts/

logs/
└── <thread-id>.jsonl      # 审计日志
```

`workspace/`、`logs/` 和 `.env` 默认不会提交到 Git。

## 🧪 开发与测试

安装开发版本：

```bash
python -m pip install -e .
```

运行全部测试：

```bash
python3 -m pytest tests/ -q
```

当前测试基线：

```text
147 passed
```

主要测试范围包括 Agent 图结构、工具注册、上下文裁剪、定时任务、Provider 工厂、
路径沙盒和命令策略。

## 📁 项目结构

```text
OmniClaw/
├── entry/
│   ├── cli.py                 # config / run / monitor 命令
│   ├── main.py                # 异步 REPL
│   └── monitor.py             # JSONL 实时监控
├── omniclaw/core/
│   ├── agent.py               # 单 Agent LangGraph
│   ├── context.py             # 上下文裁剪
│   ├── provider.py            # 模型 Provider 工厂
│   ├── skill_loader.py        # 动态 Skill
│   ├── heartbeat.py           # 定时任务调度
│   ├── task_store.py          # 任务持久化
│   ├── logger.py              # 审计日志
│   └── tools/
│       ├── builtins.py
│       ├── sandbox_tools.py
│       └── command_policy.py
├── tests/
├── docs/
├── Dockerfile
├── compose.yaml
├── setup.py
└── requirements.txt
```

## 📚 文档

- [文档索引](docs/README.md)
- [当前系统架构](docs/architecture/architecture.md)
- [Docker 使用指南](docs/guides/docker.md)
- [危险命令安全实施结果](docs/reports/dangerous-command-safety-implementation-result.md)
- [单 Agent 重构结果](docs/reports/single-agent-refactor-result.md)

## 🚧 当前限制

- `REQUIRE_CONFIRM` 仅完成风险识别，尚未接入真人审批流程
- Shell 工具不支持管道、重定向、通配符和解释器命令
- 文件工具主要面向 UTF-8 文本，不提供二进制文件处理
- Docker 执行后端需要宿主机 Docker daemon 可用，默认仍使用本地受限后端
- 定时任务保存在独立 SQLite 数据库中；进程必须保持运行才能触发
- Web Search 当前只有设计方案，尚未进入默认工具集

## 🙏 设计参考

OmniClaw 的产品与交互设计参考了以下开源项目，但核心架构、安全策略和上下文管理均由本项目独立实现：

- [Aider](https://github.com/Aider-AI/aider)
- [OpenHands](https://github.com/OpenHands/OpenHands)
- [Open Interpreter](https://github.com/openinterpreter/openinterpreter)
- [gptme](https://github.com/gptme/gptme)
- [CyberClaw](https://github.com/ttguy0707/CyberClaw)

## 📄 License

MIT
