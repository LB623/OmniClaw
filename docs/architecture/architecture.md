# OmniClaw 架构设计

## 概述

OmniClaw 是一个基于 Supervisor-Worker 模式的多智能体 AI 终端。当前架构使用 LangGraph 嵌套子图实现多 Agent 协作。

## 当前架构 (v2 — Supervisor-Worker 多智能体)

### 顶层图

```
START → [supervisor] ──路由决策──→ [coder]       ──┐
                ↑                    [researcher] ──┤
                │                    [general]    ──┤
                │                                   │
                └─────── Worker 返回结果 ←──────────┘
                             ↓
                        FINISH → END
```

- 5 个节点，1 条条件边，3 条回环边
- Supervisor 是唯一的入口和决策点
- 每个 Worker 是独立编译的子图（agent + tools 双节点闭环）
- Worker 完成后回到 Supervisor，由 Supervisor 决定下一步或 FINISH

### Supervisor

- 使用 `with_structured_output(RouterDecision)` 强约束 LLM 输出
- 路由决策包含：下一个 Worker 名称、推理过程、任务指令
- 内置死循环保护：连续 3 次派发同一 Worker 自动 FINISH
- 负责上下文修剪、用户画像注入、审计日志记录

### AgentState

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]  # LangGraph reducer
    summary: str                                           # 压缩的上下文摘要
    next_worker: str                                       # 当前路由目标 Worker
    loop_count: int                                        # 连续派发同一 Worker 计数
```

`add_messages` reducer 自动追加消息并按 ID 去重。`next_worker` 和 `loop_count` 是 Supervisor 内部使用的路由状态字段。

### Worker 子图

每个 Worker 是独立的 `StateGraph`（agent + tools 双节点）：

```
START → [agent] ──(有 tool_calls?)──→ [tools] → [agent]
              \                            /
               └────────(无)──→ END ←──────┘
```

- `agent` 节点：绑定 Worker 专属工具，调用 LLM
- `tools` 节点：LangGraph `ToolNode` 执行工具调用
- `tools_condition` 自动路由：有 tool_calls → 继续调用工具，无 → 返回父图
- 返回父图前清理中间 `ToolMessage` 和带 `tool_calls` 的 `AIMessage`（RemoveMessage），保持状态隔离

### 工具分区

| Worker | 分配工具 | 职责 |
|--------|---------|------|
| **Coder** | `execute_office_shell`, `write_office_file`, `read_office_file`, `list_office_files` | 编写代码、执行命令、文件操作 |
| **Researcher** | `read_office_file`, `list_office_files` | 只读角色，查找、分析文件 |
| **General** | `calculator`, `get_current_time`, `save_user_profile`, 定时任务工具, 动态技能 | 计算、记忆管理、任务调度 |

### Worker 系统提示

每个 Worker 有角色特定的系统提示（`WORKER_SYSTEM_PROMPTS`）：
- **Coder**：强调沙盒约束、多步调试循环
- **Researcher**：强调只读限制、不能修改文件
- **General**：强调精确执行指令、简洁汇报

### 上下文窗口管理

- 消息按 "轮次" 分组（一个 `HumanMessage` 到下一个 `HumanMessage`）
- `total_turns >= trigger_turns`（默认 40）时，丢弃最旧的轮次
- 丢弃的消息通过 LLM 摘要压缩为 <150 字的 `summary` 存储
- 旧消息通过 `RemoveMessage` 从 LangGraph 状态中物理删除

### 沙盒安全

所有文件 I/O 和 Shell 执行限制在 `workspace/office/` 内。命令过滤包括：
- `..`（父目录穿越）
- 绝对路径（Unix `/`、Windows `\` 和 `C:`）
- 家目录快捷方式（`~`）

### LLM 提供商层

`provider.py` 工厂模式支持：
- OpenAI 兼容（OpenAI、阿里云、腾讯云、Z.AI 等）
- Anthropic
- Ollama（本地）

通过 `DEFAULT_PROVIDER` + `DEFAULT_MODEL` 环境变量选择。

### 持久化与日志

- **SQLite Checkpointing**：通过 `langgraph-checkpoint-sqlite` + `AsyncSqliteSaver` 持久化 LangGraph 状态，REPL 重启后可恢复对话
- **JSONL 审计日志**：单例 + 后台守护线程，记录事件包括 `llm_input`、`tool_call`、`tool_result`、`ai_message`、`system_action`，通过 `omniclaw monitor` 实时查看

### REPL（entry/main.py）

- 基于 `prompt_toolkit` 的异步 REPL
- 用户输入 → `asyncio.Queue` → agent worker → `app.astream()` 流式输出
- 后台 `pacemaker_loop` 协程每 10s 检查定时任务
- 动态 spinner 显示 Supervisor 路由信息和 Worker 工具调用

---

## 关键设计决策

- **LangGraph 而非自定义循环**：利用 LangGraph 内置的 checkpointing、streaming 和状态管理
- **Supervisor-Worker 而非 Peer-to-Peer**：路由语义清晰，易于调试，面试叙述更清晰
- **工具分区而非共享**：减少每个 Worker 的工具选择空间，提高 LLM 决策可靠性
- **结构化输出路由**：`with_structured_output(RouterDecision)` 保证 Supervisor 输出格式，避免解析错误
- **子图状态隔离**：Worker 返回前清理中间工具消息，保持 Supervisor 视角干净
- **Python 3.11+**：现代类型提示和性能改进
