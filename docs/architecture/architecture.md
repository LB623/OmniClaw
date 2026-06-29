# OmniClaw 架构设计

## 概述

OmniClaw 是一个手写 Agent Loop 驱动的单 Agent AI 工作台。系统保留 LangChain
message/tool/provider 抽象，但不再依赖 LangGraph 图执行、`ToolNode` 或 LangGraph
checkpoint；唯一 LLM Agent 负责理解请求、选择工具、执行多步任务和生成最终回复。

> 历史：v2 版本曾采用 Supervisor-Worker 多智能体架构。2026-06 经过评估后回归单 Agent 架构，
> 原因详见 [single-agent-refactor-plan.md](../plans/single-agent-refactor-plan.md)。

## 当前架构 (v4 — Manual Single Agent Tool Loop)

### 图拓扑

```
              +------------------+
              |                  |
              v                  |
USER ----> agent ----tool----> tools
              |
              +----no tool----> FINAL
```

- 2 个确定性阶段：`agent_step`、`tool_step`
- 1 条条件分支：`agent_step` 有 `tool_calls` 时进入 `tool_step`，否则结束本轮
- 1 条回环：`tool_step` 追加 `ToolMessage` 后回到 `agent_step`
- 循环、状态合并、事件输出和持久化由 `ManualAgentApp` 显式控制

### Agent 节点

`agent_step` 是系统中唯一使用 LLM 进行推理的阶段，负责：

1. **内部事件处理**：定时任务到期提醒通过 metadata 识别，直接输出不调用模型
2. **安全前置拒绝**：批量删除工作区请求在模型调用前被阻断
3. **上下文准备**：Token Budget 修剪 + LLM 摘要生成
4. **用户画像注入**：从 `memory/user_profile.md` 加载上下文
5. **System Prompt 构建**：统一的 AGENT_SYSTEM_PROMPT，覆盖所有工具使用规则和安全约束
6. **模型调用**：同步 `invoke` 与异步 `ainvoke` 双入口；异步入口带超时并可取消
7. **结果路由**：工具调用 → ToolExecutor 执行 → 回到 agent；文本回复 → 结束本轮

### AgentState

```python
class AgentState(TypedDict):
    messages: list[BaseMessage]  # 手写 loop 追加、删除和持久化
    summary: str                 # 压缩的上下文摘要
```

`ManualAgentApp` 负责合并新消息和 `RemoveMessage`，`summary` 在上下文触发修剪阈值时更新。

### 统一工具注册

所有工具由一个 Agent 直接使用，不再按角色分区：

| 工具 | 类别 | 说明 |
|------|------|------|
| `execute_office_shell` | 沙盒 | 执行策略校验后的 Shell 命令（shell=False + 参数数组） |
| `write_office_file` | 沙盒 | 限长、备份并原子写入文件 |
| `read_office_file` | 沙盒 | 读取文件 |
| `list_office_files` | 沙盒 | 列出目录 |
| `calculator` | 内置 | AST 白名单计算基础表达式 |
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
4. **执行层**：`ExecutionBackend` 接收参数数组；默认本地受限执行，可切换到禁网、只读根文件系统和资源受限的 Docker 后端
5. **Skill 层**：`skill.json` 只允许声明受支持权限和结构化参数；旧版自由命令默认禁用

### 上下文窗口管理

- 消息按 "轮次" 分组（一个 `HumanMessage` 到下一个 `HumanMessage`），tool call/result 在轮次内被整体保留
- 使用 `OMNICLAW_CONTEXT_TOKEN_BUDGET` 控制发送给模型的历史预算，默认 12,000 Token
- 使用 `OMNICLAW_MODEL_CONTEXT_WINDOW` 表示模型完整窗口；历史预算会受系统提示词、工具 schema、输出预留和安全余量共同约束
- 从最新轮次向前保留，达到预算时丢弃最旧的完整轮次，不拆散工具调用链
- 如果最新完整轮次本身仍超过预算，仅压缩发送给模型的消息副本；消息类型、tool call ID 和 tool result 关联保持不变
- 丢弃的消息通过 LLM 生成不超过 1,200 字符的结构化 `summary`
- 旧消息先写入同一 SQLite 的 `context_archive_segments` 归档表并记录 SHA256；归档成功后才通过 `RemoveMessage` 从活动 state 中移除
- 归档段可以按 `segment_id` 完整恢复；当前阶段尚未启用自动召回、Snip 和 Autocompact
- 超过阈值的工具结果完整写入 `workspace/artifacts/`，模型上下文只保留预览和 Artifact 路径

### 工具预算治理

- 每个用户轮次同时受调用次数、HTTPS 抓取次数和加权单位约束
- 普通读取与计算工具成本为 1，网页抓取和写入类操作通常为 2，Shell、Python 与删除类操作为 3
- 剩余预算达到软阈值时，System Prompt 注入实时预算状态并要求减少低信息增益探索
- 最后的收尾预算只绑定读取、计算和状态检查工具，写入、执行、删除和新抓取不可用
- 任一硬上限耗尽后切换到未绑定工具的 LLM，确定性剥夺工具调用能力
- 降级回答携带 `tool_call_limit_exhausted`、`https_fetch_limit_exhausted` 或
  `tool_unit_budget_exhausted` 等终止原因，并强制区分已确认事实、未确认事项、结论和当前限制

### Skill 清单

新 Skill 可在目录中提供 `skill.json`：

```json
{
  "entrypoint": ["echo", "{message}"],
  "permissions": ["shell.read_only"],
  "parameters": {
    "message": {"required": true, "description": "输出文本"}
  }
}
```

模型调用 `run` 时只能提交 `arguments`。未知参数、缺少必填参数、未知权限和清单占位符都会被拒绝。
未提供清单的旧 Skill 仍可读取 `help`，但自由 `command` 默认不能执行。

### LLM 提供商层

`provider.py` 工厂模式支持：
- OpenAI 兼容（OpenAI、阿里云、腾讯云、智谱 AI 等）
- Anthropic
- Ollama（本地）

通过 `DEFAULT_PROVIDER` + `DEFAULT_MODEL` 环境变量选择。默认 `max_retries=4, timeout=60s`。

### 持久化与日志

- **SQLite State Store**：`ManualAgentApp` 使用 `state.sqlite3.manual` 按 `thread_id` 持久化 `messages` 与 `summary`
- **JSONL 审计日志**：单例 + 后台守护线程，记录 `llm_input`、`tool_call`、`tool_result`、`ai_message`、`system_action`
- **Scheduled Task Store**：独立 `tasks.sqlite3` 使用事务保存任务，并对到期时间建立索引
- **Heartbeat**：`pacemaker_loop` 查询最近任务并动态等待到精确截止时间；任务增删改通过线程安全 `asyncio.Event` 立即唤醒调度器重新计算，不使用固定频率轮询

### REPL（entry/main.py）

- 基于 `prompt_toolkit` 的异步 REPL
- 用户输入 → `asyncio.Queue` → agent worker → `AgentSession.stream()`
- `AgentSession` 将手写 loop 更新转换为类型化运行时事件，并负责异常回滚
- `/cancel` 可取消当前异步模型或工具节点，不终止后续 worker
- `/new` 生成并持久化新的 `thread_id`，获得空白消息与摘要状态；用户画像、文件和定时任务继续共享
- Monitor 轮询当前线程指针；线程变化后清空旧面板状态并跟随新线程 JSONL 日志
- 主程序写入 `runtime_started` / `runtime_stopped` 生命周期事件及 PID 状态文件；Monitor 通过 PID 存活性校验，将日志可读状态与主程序在线状态分开展示
- `recursion_limit=30` 作为工具循环保护
- LLM 与工具执行阶段分别受独立超时配置约束

---

## 关键设计决策

- **单 Agent 而非多 Agent**：当前任务不需要多个 Agent 并行或协商，多 Agent 路由调用带来额外延迟和 Token 消耗而无实际收益
- **确定性安全边界**：安全判断位于工具执行边界，不下放给 LLM
- **手写运行时循环**：使用 `agent ↔ tools` 模式，但状态管理、流式事件、预算拦截和工具执行前控制均由项目代码显式实现
- **统一工具注册**：新工具接入只需一次注册，无需同步修改 Worker 分组、提示词和路由
- **完整消息保留**：工具调用和结果在轮次内整体保留，上下文压缩时统一修剪
- **Python 3.11+**：现代类型提示和性能改进
