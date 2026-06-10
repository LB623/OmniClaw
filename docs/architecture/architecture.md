# OmniClaw 架构设计

## 概述

OmniClaw 是一个基于 LangGraph 的单 Agent AI 工作台。采用标准 `agent ↔ tools` 循环架构，由唯一 LLM Agent 负责理解请求、选择工具、执行多步任务和生成最终回复。

> 历史：v2 版本曾采用 Supervisor-Worker 多智能体架构。2026-06 经过评估后回归单 Agent 架构，
> 原因详见 [single-agent-refactor-plan.md](../plans/single-agent-refactor-plan.md)。

## 当前架构 (v3 — Single Agent Tool Loop)

### 图拓扑

```
              +------------------+
              |                  |
              v                  |
START ----> agent ----tool----> tools
              |
              +----no tool----> END
```

- 2 个节点：`agent`、`tools`
- 1 条条件边：`agent` → `tools`（有 tool_calls）或 `END`（无 tool_calls）
- 1 条回环边：`tools` → `agent`
- 使用 LangGraph `ToolNode` + `tools_condition` 标准模式

### Agent 节点

`agent_node` 是系统中唯一使用 LLM 进行推理的节点，负责：

1. **内部事件处理**：定时任务到期提醒通过 metadata 识别，直接输出不调用模型
2. **安全前置拒绝**：批量删除工作区请求在模型调用前被阻断
3. **上下文准备**：滑动窗口修剪 + LLM 摘要生成
4. **用户画像注入**：从 `memory/user_profile.md` 加载上下文
5. **System Prompt 构建**：统一的 AGENT_SYSTEM_PROMPT，覆盖所有工具使用规则和安全约束
6. **模型调用**：绑定了所有工具的单次 LLM invoke
7. **结果路由**：工具调用 → ToolNode 执行 → 回到 agent；文本回复 → END

### AgentState

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]  # LangGraph reducer
    summary: str                                           # 压缩的上下文摘要
```

`add_messages` reducer 自动追加消息并按 ID 去重。`summary` 在上下文触发修剪阈值时更新。

### 统一工具注册

所有工具由一个 Agent 直接使用，不再按角色分区：

| 工具 | 类别 | 说明 |
|------|------|------|
| `execute_office_shell` | 沙盒 | 执行策略校验后的 Shell 命令（shell=False + 参数数组） |
| `write_office_file` | 沙盒 | 写入文件 |
| `read_office_file` | 沙盒 | 读取文件 |
| `list_office_files` | 沙盒 | 列出目录 |
| `calculator` | 内置 | 安全沙盒计算表达式 |
| `get_current_time` | 内置 | 获取当前时间 |
| `save_user_profile` | 内置 | 保存用户画像 |
| `get_system_model_info` | 内置 | 系统模型信息 |
| `schedule_task` | 内置 | 创建定时任务 |
| `list_scheduled_tasks` | 内置 | 列出定时任务 |
| `delete_scheduled_task` | 内置 | 删除定时任务 |
| `modify_scheduled_task` | 内置 | 修改定时任务 |

自定义工具通过 `create_agent_app(tools=[...])` 追加，与默认工具一起注册到 Agent。

### 安全模型

安全由确定性代码在多层级实现，不下放给模型：

1. **Agent 层**：批量删除意图在模型调用前被 `_should_refuse_bulk_delete()` 拒绝
2. **工具层**：`command_policy.py` 对所有 Shell 命令进行 ALLOW / REQUIRE_CONFIRM / DENY 分级
3. **路径层**：`_get_safe_path()` 使用 `os.path.realpath` + `commonpath` 封堵符号链接逃逸和路径穿越
4. **执行层**：Shell 命令通过 `shell=False` + `shlex.split()` 参数数组执行，消除注入面

### 上下文窗口管理

- 消息按 "轮次" 分组（一个 `HumanMessage` 到下一个 `HumanMessage`），tool call/result 在轮次内被整体保留
- `total_turns >= trigger_turns`（默认 12）时，丢弃最旧的轮次
- 丢弃的消息通过 LLM 摘要压缩为 <150 字的 `summary` 存储
- 旧消息通过 `RemoveMessage` 从 LangGraph 状态中物理删除

### LLM 提供商层

`provider.py` 工厂模式支持：
- OpenAI 兼容（OpenAI、阿里云、腾讯云、Z.AI 等）
- Anthropic
- Ollama（本地）

通过 `DEFAULT_PROVIDER` + `DEFAULT_MODEL` 环境变量选择。默认 `max_retries=4, timeout=60s`。

### 持久化与日志

- **SQLite Checkpointing**：通过 `langgraph-checkpoint-sqlite` + `AsyncSqliteSaver` 持久化 LangGraph 状态
- **JSONL 审计日志**：单例 + 后台守护线程，记录 `llm_input`、`tool_call`、`tool_result`、`ai_message`、`system_action`
- **Heartbeat**：后台 `pacemaker_loop` 协程每 10s 检查定时任务，到期事件通过结构化 `HumanMessage` metadata 注入

### REPL（entry/main.py）

- 基于 `prompt_toolkit` 的异步 REPL
- 用户输入 → `asyncio.Queue` → agent worker → `app.astream()` 流式输出
- 只处理 `agent` 和 `tools` 两个节点事件，最终消息按 message ID 去重
- `recursion_limit=30` 作为图级工具循环保护
- 异常时自动回滚本轮消息

---

## 关键设计决策

- **单 Agent 而非多 Agent**：当前任务不需要多个 Agent 并行或协商，多 Agent 路由调用带来额外延迟和 Token 消耗而无实际收益
- **确定性安全边界**：安全判断位于工具执行边界，不下放给 LLM
- **LangGraph 标准循环**：使用 `agent ↔ tools` 模式，状态管理与流式输出由 LangGraph 处理
- **统一工具注册**：新工具接入只需一次注册，无需同步修改 Worker 分组、提示词和路由
- **完整消息保留**：工具调用和结果在轮次内整体保留，上下文压缩时统一修剪
- **Python 3.11+**：现代类型提示和性能改进
