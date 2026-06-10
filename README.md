# OmniClaw

基于 LangGraph 的 Supervisor-Worker 多智能体 AI 终端。作为个人 Agent 架构研究平台，探索多智能体协作、工具编排和上下文管理等技术方向。

## 特性

- **Supervisor-Worker 多智能体架构** — Supervisor 负责意图理解与任务分发，Coder / Researcher / General 三个专职 Worker 子图各司其职，支持结构化路由和死循环保护
- **12 个内置工具** — 计算器、时间查询、用户画像记忆、文件读写、Shell 执行、定时任务管理等
- **安全沙盒** — 路径穿越防护，所有文件/Shell 操作限制在 `workspace/office/` 内
- **外部技能加载** — 支持 `workspace/office/skills/` 目录下的技能插件，两阶段调用（help → run）
- **异步 REPL 终端** — 基于 prompt_toolkit，动态 spinner 动画、工具调用可视化、实时审计日志
- **多模型支持** — OpenAI / Anthropic / 阿里云 / 腾讯云 / Z.AI / Ollama 等多种后端
- **定时任务系统** — 后台心跳协程，支持一次性提醒和周期性任务
- **上下文管理** — 滑动窗口 + 自动摘要，超过阈值轮次后自动压缩旧消息
- **SQLite 持久化** — LangGraph 对话状态持久化，REPL 重启后可继续对话
- **JSONL 审计日志** — 记录每次 LLM 调用、工具调用和结果，可通过 `omniclaw monitor` 实时查看

## 快速开始

### 1. 环境要求

- Python 3.11+
- 至少一个 LLM API Key（OpenAI / 阿里云 / Anthropic / Ollama 等）

### 2. 安装

```bash
cd OmniClaw
pip install -e .
```

### 3. 配置

配置 LLM 密钥和模型信息：

```bash
omniclaw config
```

交互式向导会引导你完成：选择提供商 → 填写模型名 → 输入 API Key → 填写 Base URL（可选）。

你也可以直接复制并编辑 `.env.example`：

```bash
cp .env.example .env
vim .env
```

`.env` 文件内容示例：

```env
DEFAULT_PROVIDER=aliyun
DEFAULT_MODEL=glm-5
OPENAI_API_KEY=sk-your-api-key-here
OPENAI_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
```

### 4. 启动

```bash
# 方式一：通过 CLI 入口启动（推荐）
omniclaw run

# 方式二：直接运行
python3 entry/main.py
```

启动后将看到 OmniClaw Banner，之后输入自然语言指令即可与多智能体系统交互。

### 5. 监视日志（可选）

在另一个终端窗口中实时查看审计日志：

```bash
omniclaw monitor
```

## 使用示例

```
  ❯ 帮我写一个计算斐波那契数列的 Python 脚本

  ● [supervisor] Supervisor → Coder
  ● [coder] Tool Call: write_office_file
  ● [coder] Tool Call: execute_office_shell
  ● [coder] 斐波那契脚本已创建并验证通过，输出前 10 项：0 1 1 2 3 5 8 13 21 34

  ❯ 我的 office 目录下有哪些文件？

  ● [supervisor] Supervisor → Researcher
  ● [researcher] Tool Call: list_office_files
  ● [researcher] office 目录包含 3 个文件：fib.py、data.csv、notes.md

  ❯ 帮我算一下 12345 * 6789

  ● [supervisor] Supervisor → General
  ● [general] Tool Call: calculator
  ● [general] 12345 × 6789 = 83,810,205
```

## 项目结构

```
OmniClaw/
├── omniclaw/core/              # 核心 Agent 与工具系统
│   ├── agent.py                # Supervisor-Worker 多智能体图定义
│   ├── context.py              # AgentState + 上下文修剪
│   ├── provider.py             # LLM 提供商工厂
│   ├── skill_loader.py         # 外部技能懒加载
│   ├── heartbeat.py            # 定时任务心跳循环
│   ├── logger.py               # JSONL 审计日志
│   ├── config.py               # 配置常量与路径
│   ├── bus.py                  # 消息队列
│   └── tools/
│       ├── base.py             # 工具基类
│       ├── builtins.py         # 内置工具（计算器、时间、画像、任务）
│       └── sandbox_tools.py    # 文件 I/O + Shell 沙盒
├── entry/                      # CLI + REPL 入口
│   ├── cli.py                  # Typer CLI（config / run / monitor 命令）
│   ├── main.py                 # 异步 REPL 主循环
│   └── monitor.py              # 实时日志查看器
├── tests/                      # pytest 测试套件（74 个测试）
│   ├── conftest.py             # 共享 fixtures
│   ├── test_agent.py           # Agent 图结构测试
│   ├── test_multi_agent.py     # 多智能体集成测试
│   ├── test_core/              # 核心模块测试
│   └── test_tools/             # 工具层测试
├── docs/
│   ├── architecture.md         # 架构设计文档
│   └── supervisor-worker-plan.md  # 多智能体改造方案
├── workspace/office/           # 沙盒工作区（文件操作限制在此目录）
├── memory/                     # 用户画像 + 上下文记忆持久化目录
├── .env.example                # 环境变量配置示例
├── setup.py                    # 安装脚本
└── requirements.txt            # 依赖列表
```

## 架构概览

OmniClaw 采用 **Supervisor-Worker** 多智能体架构：

```
用户输入 → Supervisor ──路由决策──→ Coder (沙盒工具)
                ↑                     Researcher (只读分析)
                │                     General (计算/记忆/任务)
                └──────── Worker 返回结果 ←──────┘
                                 ↓
                          任务完成 → FINISH → 回复用户
```

- **Supervisor**：使用结构化输出（`RouterDecision`）进行路由决策，内置死循环保护（连续 3 次派发同一 Worker 自动终止）
- **Coder Worker**：独立的 agent+tool 子图，负责编写代码、执行 Shell 命令、文件操作
- **Researcher Worker**：只读角色，查找、读取、分析文件内容
- **General Worker**：计算器、时间查询、用户画像管理、定时任务、外部技能调用

详见 [系统架构](docs/architecture/architecture.md)。其他设计、指南和复盘文档见
[文档索引](docs/README.md)。

## 运行测试

```bash
# 运行全部测试
python3 -m pytest tests/ -v

# 仅运行多智能体集成测试
python3 -m pytest tests/test_multi_agent.py -v

# 仅运行工具层测试
python3 -m pytest tests/test_tools/ -v
```

## 许可证

MIT
