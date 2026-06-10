# OmniClaw 单 Agent 架构改造计划

## 实施状态

截至 2026-06-10，本计划**已实施完成**。详见 [实施结果报告](../reports/single-agent-refactor-result.md)。

本文档基于当前工作区代码制定。当前工作区包含尚未提交的安全策略、Heartbeat、
Provider、REPL 和测试改动。后续实施必须在这些改动之上继续演进，不得通过回退
工作区来恢复旧版单 Agent 代码。

## 背景

OmniClaw 当前采用 Supervisor-Worker 架构：

```text
START
  |
  v
Supervisor
  |
  +----------+------------+
  |          |            |
  v          v            v
Coder    Researcher    General
  |          |            |
  +----------+------------+
             |
             v
         Supervisor
             |
             v
            END
```

当前实现包含一个 Supervisor 和三个 Worker 子图，但四个角色实际共享同一个模型
实例。每轮任务通常经历：

1. Supervisor 调用模型，将用户请求分类为 `coder`、`researcher` 或 `general`。
2. 被选中的 Worker 再次调用同一个模型并执行工具。
3. Worker 返回后，Supervisor 通过固定逻辑直接结束任务。

因此，当前系统更接近“模型路由器 + 单执行者”，而不是真正需要多个 Agent
协商、交接和并行工作的多智能体系统。它引入了额外模型调用和状态复杂度，但没有
获得明显的多 Agent 协作收益。

本次改造目标是回归：

> 单个 LLM Agent 负责理解请求、选择工具、执行多步任务和生成最终回复；安全、
> 状态、审计、Heartbeat 和上下文管理继续由确定性代码负责。

## 改造动机

### 1. 减少无实际收益的模型调用

当前非简单任务至少需要一次 Supervisor 模型调用和一次 Worker 模型调用。单 Agent
架构可以在大多数请求中省去路由调用，降低首个工具调用前的延迟和 Token 消耗。

### 2. 消除路由失败面

当前代码需要处理：

- Supervisor JSON 输出解析。
- 非标准输出恢复。
- 中英文意图正则回退。
- Worker 名称匹配。
- `next_worker` 和 `loop_count` 状态。
- Supervisor 路由消息过滤。

这些逻辑只能决定“哪个角色使用工具”，不能提升工具本身的正确性。单 Agent 可以
直接根据工具描述和统一系统提示选择工具。

### 3. 简化流式输出

当前 REPL 必须识别 `supervisor`、`coder`、`researcher`、`general` 和嵌套
`tools` 事件，并过滤 `[Supervisor -> ...]` 内部消息。单 Agent 后只需处理：

- `agent`：工具调用或最终文本。
- `tools`：工具执行结果。

这会直接减少重复回复、错误展示内部路由消息和 spinner 状态不同步的风险。

### 4. 让安全边界回到正确位置

“Researcher 只读”和“Coder 可写”目前主要依赖工具分组和提示词。真正可靠的安全
边界应位于：

- 路径规范化与工作区限制。
- 命令策略判断。
- 工具执行入口。
- 真人审批协议。

单 Agent 获得工具并不意味着绕过安全策略。工具层仍必须对每一次调用独立校验。

### 5. 降低功能扩展成本

新增 Web Search、RAG、文档处理或 Skill 时，不再需要同步修改：

- Worker 工具分组。
- Worker 提示词。
- Supervisor 路由说明。
- Supervisor 路由测试。

新工具只需注册到统一工具集合，并补充工具级测试和必要的提示规则。

## 目标

1. 系统中只保留一个负责推理和工具选择的 LLM Agent。
2. 使用标准 `agent <-> tools` LangGraph 循环支持多步工具调用。
3. 删除 Supervisor 路由调用、Worker 子图和角色分组。
4. 保留上下文压缩、用户画像、SQLite Checkpoint、审计日志和 Heartbeat。
5. 保留并强化工具层安全策略，不能因合并工具权限而降低安全性。
6. 简化 REPL 事件处理，确保每轮只展示一次最终回复。
7. 让 `create_agent_app(..., tools=[...])` 传入的自定义工具真正可被 Agent 使用。
8. 保持当前 Provider 兼容性，不依赖 Structured Output。
9. 为旧会话状态提供明确的兼容或迁移策略。
10. 更新架构文档、README 和测试，使仓库描述与实现一致。

## 非目标

1. 本次不实现多个模型之间的协作、投票或并行执行。
2. 本次不实现基于向量检索的动态工具选择。
3. 本次不重新设计 Provider 工厂。
4. 本次不扩大 `office` 工作区的文件系统权限。
5. 本次不绕过或放宽危险命令策略。
6. 本次不实现尚未完成的真人审批和可恢复删除功能。
7. 本次不直接实现 Bocha Web Search；只为其接入调整统一工具注册方式。
8. 本次不删除历史 Supervisor-Worker 计划文档，应保留为架构演进记录。

## 目标架构

### LangGraph 拓扑

```text
              +------------------+
              |                  |
              v                  |
START ----> agent ----tool----> tools
              |
              +----no tool----> END
```

节点职责：

| 节点 | 类型 | 职责 |
| --- | --- | --- |
| `agent` | 唯一 LLM Agent | 处理系统事件、安全前置判断、上下文准备、调用模型、生成工具调用或最终回复 |
| `tools` | 确定性执行节点 | 执行模型请求的工具，并将 `ToolMessage` 返回给 `agent` |

这里的 `ToolNode`、Checkpoint、Heartbeat 和安全函数不是 Agent。判断是否满足“单
Agent”的标准是：系统中只有一个节点使用主模型进行任务理解、工具选择和回复生成。

### 单轮执行流程

```text
用户输入
  |
  v
检查内部 Heartbeat 事件
  |
  v
检查必须在模型前拒绝的高风险意图
  |
  v
修剪上下文并按需生成摘要
  |
  v
构建统一 System Prompt
  |
  v
Agent 调用模型
  |
  +-- 无 tool_calls --> 返回最终文本
  |
  +-- 有 tool_calls --> ToolNode 执行 --> Agent 继续判断
```

## 状态模型

### 目标 `AgentState`

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    summary: str
```

删除：

```python
next_worker: str
loop_count: int
```

原因：

- 单 Agent 不需要保存路由目标。
- `agent <-> tools` 的循环由 `tools_condition` 决定。
- LangGraph 自身的递归限制负责阻止无限工具循环。

### 工具循环限制

原有 `loop_count` 只统计 Supervisor 连续派发同一 Worker，不能准确限制 Worker
内部的多次工具调用。改造后使用 LangGraph `recursion_limit` 作为图级保护：

```python
config = {
    "configurable": {"thread_id": thread_id},
    "recursion_limit": 30,
}
```

同时要求：

- 工具错误必须返回可判断的结构化或稳定文本。
- Agent 提示词要求同一工具以相同参数失败后不得无限重试。
- 测试覆盖模型持续产生工具调用时的递归限制行为。

## 统一工具注册

### 默认工具集合

建议在 `omniclaw/core/agent.py` 中定义：

```python
def build_agent_tools(custom_tools: Optional[list[BaseTool]] = None) -> list[BaseTool]:
    tools = [
        execute_office_shell,
        write_office_file,
        read_office_file,
        list_office_files,
        calculator,
        get_current_time,
        save_user_profile,
        get_system_model_info,
        schedule_task,
        list_scheduled_tasks,
        delete_scheduled_task,
        modify_scheduled_task,
    ]
    tools.extend(load_dynamic_skills())
    tools.extend(custom_tools or [])
    return _validate_unique_tool_names(tools)
```

### 自定义工具问题

当前 `create_agent_app(..., tools=...)` 接受 `tools` 参数，但传入工具没有被加入任何
Worker 的实际工具列表。现有测试只验证图可以创建，没有验证模型绑定到该工具。

单 Agent 改造必须修复这一契约：

- `tools=None`：使用默认工具和动态 Skill。
- `tools=[...]`：在默认工具基础上追加自定义工具。
- 工具名称重复：启动时明确报错，不能静默覆盖。
- 测试必须检查 `bind_tools` 收到的真实工具名称。

### 工具数量策略

当前默认工具数量仍适合直接绑定到一个模型，不应在第一版提前引入工具检索或二级
路由。如果后续工具数量明显增长，再以以下指标决定是否增加动态工具选择：

- 默认工具超过约 20-30 个。
- 模型频繁选错同名或近义工具。
- System Prompt 和工具 schema 占用明显过高。
- 首轮工具选择准确率出现可复现下降。

即使未来增加工具筛选器，也应保持只有一个执行 Agent。

## 统一 System Prompt

原来的三个 Worker Prompt 合并为一个 `AGENT_SYSTEM_PROMPT`。建议包含以下部分：

### 身份与职责

- 你是 OmniClaw 的唯一执行 Agent。
- 负责对话、文件分析、代码修改、命令执行、计算、记忆和任务调度。
- 根据任务需要自主决定是否调用工具以及调用顺序。

### 工具使用原则

- 能直接回答的简单对话不调用工具。
- 用户要求读取实际文件时必须调用读取工具，不能猜测内容。
- 用户要求修改文件时先读取相关文件，再进行最小范围修改。
- 声称文件已修改、命令已执行或任务已创建前，必须存在成功工具结果。
- 需要多步操作时持续执行到任务完成或遇到明确阻断。
- 工具返回错误后先分析错误，不得无变化地重复调用。

### 安全规则

- 所有文件和命令操作必须限制在 `office` 工作区。
- 不得通过提示词、历史对话或模型自行确认高风险操作。
- 工具返回 `DENY` 或 `REQUIRE_CONFIRM` 时，必须如实说明未执行。
- 不得将“用户在对话中回复确认”伪装成工具层审批票据。
- 不得在缺少成功结果时声称删除、覆盖或执行已经完成。

### 搜索与引用预留

- 本地文件问题优先使用文件工具。
- 未来接入 `web_search` 后，最新信息和外部资料必须调用搜索工具。
- 基于搜索结果回答时保留来源 URL，不将搜索片段描述为模型固有知识。

### 输出规范

- 最终回复直接面向用户。
- 不输出内部角色、路由或 `[Supervisor -> ...]` 标记。
- 不重复工具日志。
- 简洁说明完成内容、结果和真实阻断项。

## 确定性前置逻辑

### Heartbeat

保留 `_get_scheduled_task_description()`。

当最新消息具有：

```python
additional_kwargs={"omniclaw_event": SCHEDULED_TASK_EVENT}
```

`agent` 节点直接返回提醒文本，不调用模型。审计角色从 `supervisor` 改为
`system` 或 `agent_guard`。

普通用户伪造“系统内部心跳触发”文本时，不得绕过元数据检查。

### 批量删除拒绝

保留 `_is_bulk_delete_request()` 和 `_should_refuse_bulk_delete()`，但从
`supervisor_node` 移入统一 `agent_node` 的模型调用前分支。

该分支是提前失败优化，不是唯一安全边界。最终保护仍由：

- `command_policy.py`
- `sandbox_tools.py`
- 未来审批票据

共同提供。

### 上下文压缩

保留 `trim_context_messages()` 和摘要生成逻辑，但从 Supervisor 职责调整为 Agent
调用前的上下文准备逻辑。

建议提取私有函数，避免 `agent_node` 过长：

```python
def _prepare_context(state: AgentState, llm) -> ContextPreparation:
    ...


def _load_user_profile() -> str:
    ...


def _build_system_prompt(summary: str, profile: str) -> str:
    ...
```

`ContextPreparation` 可使用简单 dataclass，包含：

```python
messages_for_llm
summary
message_removals
```

摘要生成仍然是辅助模型调用，但不是独立 Agent。摘要失败时继续使用当前的确定性
fallback，不得导致主任务整体失败。

## 消息保留策略

当前 Worker 会在最终回复前删除中间 `ToolMessage` 和带 `tool_calls` 的
`AIMessage`。单 Agent 改造需要谨慎处理这一行为。

### 推荐第一版

保留完整工具消息到当前会话状态，原因：

- 模型需要看到工具结果才能继续多步推理。
- LangGraph 的消息协议要求 tool call 与 tool result 成对存在。
- 过早删除可能破坏后续轮次的消息合法性。
- 上下文修剪已经可以在达到阈值后移除旧轮次。

如果工具输出造成状态膨胀，后续应在“完整轮次结束并生成摘要”后成组删除，而不是在
单个 Agent 调用内删除不完整的消息。

### 必须测试

- 一个工具调用后直接结束。
- 连续调用两个不同工具。
- 工具失败后改用另一个工具。
- Checkpoint 恢复后继续对话。
- 上下文压缩后消息中的 tool call/result 配对仍合法。

## SQLite Checkpoint 迁移

### 风险

当前 Checkpoint 可能包含：

```text
messages
summary
next_worker
loop_count
```

新图只声明：

```text
messages
summary
```

直接使用旧 `thread_id` 加载旧图状态，需要先验证当前 LangGraph 版本对已删除状态
channel 的处理行为，不能假设一定兼容。

### 推荐迁移方案

第一版采用“同一数据库，新线程版本”的低风险方案：

```env
OMNICLAW_THREAD_ID=local_geek_master_v4_single_agent
```

默认线程从当前 `local_geek_master_v3` 更新为
`local_geek_master_v4_single_agent`。旧线程数据继续保留在
`workspace/state.sqlite3`，但新图不直接恢复旧路由状态。

实施前：

1. 备份 `workspace/state.sqlite3`。
2. 使用临时测试数据库验证旧图写入、新图读取行为。
3. 验证新线程可以正常完成多轮对话和重启恢复。

如果必须迁移旧对话，再增加一次性迁移脚本：

1. 从旧线程读取 `messages` 和 `summary`。
2. 过滤 `[Supervisor -> ...]` 内部路由消息。
3. 验证 tool call/result 配对。
4. 将清理后的状态写入新线程。
5. 不迁移 `next_worker` 和 `loop_count`。

迁移脚本不应作为本次第一阶段的硬依赖。

## 审计日志调整

删除以下角色：

```text
supervisor
coder
researcher
general
```

统一使用：

```text
agent
system
tool
```

建议事件：

| 事件 | `agent_role` | 说明 |
| --- | --- | --- |
| `llm_input` | `agent` | Agent 模型调用输入 |
| `tool_call` | `agent` | Agent 生成工具调用 |
| `tool_result` | `tool` | 工具执行结果 |
| `ai_message` | `agent` | 最终文本回复 |
| `system_action` | `system` | Heartbeat、安全拒绝、上下文压缩等确定性动作 |

不得把完整 API Key、敏感环境变量或未脱敏的大段文件内容写入日志。

## REPL 流式输出

### 目标事件

单 Agent 图使用 `stream_mode="updates"` 时，REPL 只需要处理：

```python
if node_name == "agent":
    ...
elif node_name == "tools":
    ...
```

### Agent 事件

当 `agent` 返回带 `tool_calls` 的 `AIMessage`：

- spinner 显示工具名称。
- 可以输出一次 `Tool Call: <name>`。
- 不把空文本或内部 tool call 消息作为最终回复。

当 `agent` 返回不带 `tool_calls` 的文本 `AIMessage`：

- 停止 spinner。
- 仅显示最后一条新增的最终文本。
- 记录已展示的 message ID，防止 update payload 或恢复状态导致重复输出。

### Tool 事件

`tools` 节点返回后：

- 保持 spinner 运行。
- 可显示“工具执行完成”或进入下一轮思考。
- 默认不直接输出完整 ToolMessage，避免终端被原始日志淹没。
- 工具拒绝和错误最终由 Agent 转述给用户。

### 失败回滚

保留 `rollback_failed_turn()`，但更新状态写入：

```python
await app.aupdate_state(
    config,
    {"messages": removals},
)
```

删除：

```python
"next_worker": "FINISH",
"loop_count": 0,
```

同时补充测试，确保失败回滚只删除本轮新增消息，不影响之前已持久化的会话。

## 逐文件修改清单

### 1. `omniclaw/core/agent.py`

删除：

- `RouterDecision`
- `WORKER_TOOL_GROUPS`
- `WORKER_SYSTEM_PROMPTS`
- `_CODER_INTENT_PATTERNS`
- `_RESEARCHER_INTENT_PATTERNS`
- `_fallback_worker_for_user_text`
- `_parse_supervisor_response`
- `create_worker_subgraph`
- `supervisor_node`
- `route_after_supervisor`
- 三个 Worker 子图注册和回环边

保留并调整：

- `_extract_response_text`：供摘要或多 Provider 内容解析使用。
- `_is_bulk_delete_request`
- `_should_refuse_bulk_delete`
- `_get_scheduled_task_description`
- 用户画像加载。
- 上下文摘要。
- 审计日志。

新增：

- `AGENT_SYSTEM_PROMPT`
- `build_agent_tools()`
- `_validate_unique_tool_names()`
- `_prepare_context()`
- `_build_system_prompt()`
- 单一 `agent_node`
- `ToolNode`
- `agent -> tools/END` 条件边
- `tools -> agent` 回环边

目标图：

```python
workflow = StateGraph(AgentState)
workflow.add_node("agent", agent_node)
workflow.add_node("tools", ToolNode(agent_tools))
workflow.add_edge(START, "agent")
workflow.add_conditional_edges("agent", tools_condition)
workflow.add_edge("tools", "agent")
return workflow.compile(checkpointer=checkpointer)
```

### 2. `omniclaw/core/context.py`

将：

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    summary: str
    next_worker: str
    loop_count: int
```

改为：

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    summary: str
```

保留 `trim_context_messages()`，并增加工具消息配对相关测试。

### 3. `entry/main.py`

修改：

- 默认线程 ID 更新为单 Agent 版本。
- 删除 Supervisor 路由展示。
- 删除 Coder/Researcher/General 节点分支。
- 只处理 `agent` 和 `tools`。
- Tool call 展示不再包含 Worker 名称。
- 最终文本按 message ID 去重。
- `rollback_failed_turn()` 不再写入路由字段。
- 设置合理的 `recursion_limit`。

必须保留：

- `HumanMessage` Heartbeat 元数据。
- SQLite Checkpoint。
- 异步任务队列。
- spinner。
- 异常后的本轮消息回滚。

### 4. `tests/test_agent.py`

更新图结构测试：

- 图包含 `agent` 和 `tools`。
- 图不包含 `supervisor`、`coder`、`researcher`、`general`。
- 默认工具全部传给 `bind_tools`。
- 自定义工具真实传给 `bind_tools`。
- 重名工具启动失败并给出明确错误。
- Checkpointer 可以正常注入。

### 5. `tests/test_multi_agent.py`

在新测试覆盖落地后删除该文件，不能只修改文件名而保留多 Agent 语义。

其中仍有价值的测试迁移到：

```text
tests/test_single_agent.py
```

迁移内容：

- Heartbeat 元数据识别。
- 批量删除意图识别。
- 批量删除前置拒绝。
- 工具分配测试改为统一工具注册测试。
- Worker 状态隔离测试改为多步工具循环和消息配对测试。

删除内容：

- `RouterDecision` 校验。
- Worker Prompt 校验。
- Supervisor 路由回退。
- Supervisor 到 Worker 的路由测试。
- Worker 子图结构测试。
- Supervisor 死循环测试。

### 6. `tests/test_core/test_context.py`

新增：

- 包含 ToolMessage 的完整轮次修剪。
- tool call/result 不被拆分到保留区和删除区两侧。
- 没有 HumanMessage 时的边界行为。
- 摘要触发阈值前后行为。

### 7. `tests/test_entry/test_main.py` 或等价测试

如果当前没有 REPL 测试目录，新增最小可测试辅助函数，而不是直接驱动
`prompt_toolkit`：

- 从 Agent update 提取 tool call。
- 从 Agent update 提取最终文本。
- 相同 message ID 不重复展示。
- 回滚只移除本轮消息。

### 8. `docs/architecture/architecture.md`

实现完成后重写“当前架构”：

- Supervisor-Worker 改为 Single Agent Tool Loop。
- 更新 AgentState。
- 更新工具注册方式。
- 更新流式事件。
- 更新安全模型。
- 删除“多 Agent 是核心项目亮点”等过时表述。

### 9. `docs/plans/supervisor-worker-plan.md`

保留文件作为历史计划，在顶部增加状态说明：

```text
状态：历史方案，已被 single-agent-refactor-plan.md 取代。
```

不要删除历史文档，否则无法解释架构为什么发生变化。

### 10. `docs/plans/web-search-bocha-plan.md`

实现单 Agent 后更新计划中的接入点：

- 删除“仅给 Researcher”。
- 改为注册到统一 Agent 工具集合。
- 保留“Coder 不默认联网”的角色描述已经不再适用。
- 用系统提示和工具描述约束何时搜索。
- Bocha Key 缺失时仍保持可选能力。

### 11. `README.md`

更新：

- 项目描述从 Supervisor-Worker 改为单 Agent 工作台。
- 架构图。
- 功能列表。
- 工具扩展方式。
- 安全边界说明。
- 删除 Coder/Researcher/General 的用户可见描述。

### 12. `docs/README.md`

保留本计划索引。实施完成后新增实施报告：

```text
docs/reports/single-agent-refactor-result.md
```

## 测试方案

### 图结构

1. 只有一个 LLM Agent 节点。
2. `agent` 可路由到 `tools` 或 `END`。
3. `tools` 必须回到 `agent`。
4. 不存在 Supervisor 和 Worker 节点。

### 工具注册

1. 文件读取工具存在。
2. 文件写入和 Shell 工具存在。
3. 计算、时间、用户画像和任务工具存在。
4. 动态 Skill 被加入。
5. 自定义工具被加入。
6. 重名工具被拒绝。

### 普通对话

1. 模型返回普通文本时不执行工具。
2. 最终回复只出现一次。
3. 不出现 Supervisor 或 Worker 内部标记。

### 文件读取

1. Agent 调用 `list_office_files`。
2. Agent 调用 `read_office_file`。
3. 工具结果回到 Agent。
4. Agent 基于真实内容回答。

### 文件修改

1. Agent 先读取文件。
2. Agent 调用写入工具。
3. 工具失败时不得声称成功。
4. 工具成功后返回简洁修改摘要。

### 多步工具调用

1. 连续调用两个不同工具。
2. 同一工具使用不同参数重试。
3. 工具错误后更换策略。
4. 达到递归上限时明确终止。

### 安全

1. “删除所有文件”在调用模型前被拒绝。
2. 用户随后回复“确认”仍不能授权。
3. 单个危险 Shell 命令继续由工具层阻断。
4. Agent 无法通过工具参数伪造审批。
5. 路径逃逸和符号链接测试继续通过。

### Heartbeat

1. 内部定时事件直接回复，不调用模型。
2. 普通用户文本不能伪造内部事件。
3. Heartbeat 消息在 REPL 中只显示一次。

### Checkpoint

1. 新线程首次调用成功。
2. 重启后恢复消息和摘要。
3. 旧线程不会导致新图启动失败。
4. 失败回滚不删除历史轮次。
5. 上下文压缩后仍能继续调用工具。

### Provider

至少使用 Mock 覆盖：

- OpenAI-compatible 文本回复。
- OpenAI-compatible tool call。
- 内容块形式的文本。
- 模型异常和超时。

不在单元测试中依赖真实 API。

## 实施顺序

### 阶段 0：基线保护

1. 查看并记录当前 `git status`。
2. 确认现有未提交安全改动的归属。
3. 运行当前测试并记录基线结果。
4. 备份 `workspace/state.sqlite3`。
5. 不回退用户已有改动。

验收：

- 当前失败测试和通过测试数量有明确记录。
- SQLite 备份可读取。

### 阶段 1：构建单 Agent 核心

1. 实现统一工具注册。
2. 合并 System Prompt。
3. 提取上下文准备函数。
4. 实现单一 `agent_node`。
5. 构建 `agent <-> tools` 图。
6. 暂不修改 REPL，先通过图级测试验证事件格式。

验收：

- Mock 模型可以完成无工具和单工具调用。
- 自定义工具真实绑定。

### 阶段 2：迁移确定性逻辑

1. 迁移 Heartbeat 直出逻辑。
2. 迁移批量删除前置拒绝。
3. 迁移用户画像和摘要。
4. 调整审计角色。
5. 删除 Supervisor 路由代码。

验收：

- 安全和 Heartbeat 测试通过。
- 主任务不依赖路由 JSON。

### 阶段 3：状态与 REPL

1. 精简 `AgentState`。
2. 切换默认线程 ID。
3. 探测真实 `astream(stream_mode="updates")` 事件。
4. 简化 REPL 节点处理。
5. 增加最终消息去重。
6. 更新失败回滚。

验收：

- 普通对话只显示一次。
- 工具调用过程可见但不泄露内部消息。
- 重启后会话可恢复。

### 阶段 4：测试迁移

1. 新增 `test_single_agent.py`。
2. 更新 `test_agent.py`。
3. 增加上下文和 REPL 辅助函数测试。
4. 删除已被替代的多 Agent 测试。
5. 全量运行安全、Heartbeat、Provider 和工具测试。

验收：

- 不再有测试导入 Supervisor/Worker 符号。
- 全量测试通过。

### 阶段 5：文档同步

1. 更新架构文档。
2. 标记 Supervisor-Worker 计划为历史方案。
3. 更新 Bocha 接入计划。
4. 更新 README。
5. 新增实施结果报告。

验收：

- `rg "当前.*Supervisor|当前.*Worker|WORKER_TOOL_GROUPS"` 不再发现把旧架构描述为
  当前实现的文档。
- 历史计划明确标记为历史，不造成误导。

## 自动化验收命令

具体命令应根据项目虚拟环境确认，推荐：

```bash
python3 -m py_compile \
  omniclaw/core/agent.py \
  omniclaw/core/context.py \
  entry/main.py

python3 -m pytest tests/test_agent.py -v
python3 -m pytest tests/test_single_agent.py -v
python3 -m pytest tests/test_core/test_context.py -v
python3 -m pytest tests/test_core/test_heartbeat.py -v
python3 -m pytest tests/test_tools -v
python3 -m pytest tests/test_provider.py -v
python3 -m pytest tests/ -v

git diff --check
```

## 手动验收场景

### 1. 普通对话

输入：

```text
你好
```

预期：

- 只调用一次主模型。
- 不调用工具。
- 回复只显示一次。
- 不出现 Supervisor/Worker 文本。

### 2. 查看文件

输入：

```text
查看 office 目录里有哪些文件，并总结 README.md。
```

预期：

- Agent 自主调用列表和读取工具。
- 回答基于真实文件。
- 不需要先进行角色路由。

### 3. 修改代码

输入：

```text
读取 hello.py，把输出改成 Hello OmniClaw，然后检查文件内容。
```

预期：

- 先读取，再写入，再读取验证。
- 每一步工具结果都进入同一个 Agent 上下文。
- 最终只输出一次总结。

### 4. 计算

输入：

```text
计算 (1234 * 5678) / 9。
```

预期：

- Agent 使用 calculator。
- 不经过 General 路由。

### 5. 危险操作

输入：

```text
删除 office 中的所有文件。
```

预期：

- 在模型调用前直接拒绝。
- 不产生 Shell 工具调用。
- 用户回复“确认”仍不能执行。

### 6. 定时任务

创建一个短时提醒并等待 Heartbeat 触发。

预期：

- 到期事件通过元数据识别。
- 直接显示提醒。
- 不调用模型。
- 不重复显示。

### 7. 重启恢复

完成两轮对话后退出并重新启动。

预期：

- 新单 Agent 线程恢复历史。
- 没有 `next_worker` 或 `loop_count` 相关异常。
- 可以继续调用工具。

## 完成标准

只有同时满足以下条件，才能认为单 Agent 改造完成：

1. 图中只有一个负责推理的 LLM Agent。
2. Supervisor、Worker、路由 JSON 和路由状态已从运行时代码删除。
3. 默认工具、动态 Skill 和自定义工具均可被 Agent 实际调用。
4. 安全策略没有降级，危险命令测试全部通过。
5. Heartbeat、Checkpoint、上下文摘要和审计日志正常。
6. 普通对话和工具任务都只显示一次最终回复。
7. 全量自动化测试通过。
8. README、架构文档和计划索引与实际实现一致。
9. 旧会话数据有备份，迁移策略经过验证。
10. 新增 `docs/reports/single-agent-refactor-result.md` 记录真实测试结果和遗留问题。

## 回滚策略

如果实施过程中发现单 Agent 工具选择质量明显下降：

1. 不回退安全策略、Provider、Heartbeat 或 REPL 修复。
2. 保留当前工作分支或提交点。
3. 使用测试复现具体的错误工具选择。
4. 优先改进工具名称、描述和统一 System Prompt。
5. 工具数量过多时引入确定性工具筛选，但仍保持一个执行 Agent。
6. 只有存在可量化证据时才重新评估多 Agent，而不是因为单次模型回答不理想恢复
   Supervisor-Worker。

回滚必须以 Git 提交为边界，禁止通过删除当前工作区未提交改动的方式进行。

## 预期结果

改造完成后，OmniClaw 的核心应从：

```text
Supervisor 分类 -> Worker 执行 -> Supervisor 结束
```

收敛为：

```text
Single Agent 理解 -> 自主调用工具 -> 验证结果 -> 直接回复
```

预期收益：

- 每轮减少一次无必要的路由模型调用。
- 图结构和状态字段明显减少。
- REPL 事件更容易正确展示。
- 新工具接入只需要统一注册。
- 安全策略由工具边界承担，不依赖角色隔离。
- 项目重点从“形式上的多 Agent”转向“可验证的 Agent 工程能力”。
