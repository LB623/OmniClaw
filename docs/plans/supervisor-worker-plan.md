# Supervisor-Worker Multi-Agent 改造计划 v2

> **状态：历史方案，已被 [single-agent-refactor-plan.md](single-agent-refactor-plan.md) 取代。**
> 实施时间：2026-05 | 淘汰时间：2026-06-10
> 淘汰原因：Supervisor-Worker 引入额外模型调用和路由复杂度但无实际多 Agent 协作收益，
> 详见 [架构评估报告](../reviews/single-agent-refactor-plan-review.md)。

> v2 更新说明：吸收外部技术评审意见，补入子图状态隔离、结构化路由、死循环保护、流式探测四项关键设计。

## Context

OmniClaw v1 是单 Agent + 2 节点 LangGraph（agent ↔ tools），所有 12 个工具混在一起由一个 agent 调用。改造目标是引入 Supervisor-Worker 多 Agent 架构，将工具按职责分割给 3 个专业 Worker，由 Supervisor 统一路由。这是找 AI Agent 实习的核心项目亮点。

## 目标架构

```
User → Supervisor ──决定派谁──→ Coder Worker ────(最终结论)────┐
          ↑                       Researcher Worker ─────────────┤
          │                       General Worker ────────────────┘
          └────────── 汇总 Worker 结论 → 继续派 or 回复用户 → END
```

**关键设计决策：子图状态隔离**

Worker 内部的消息（tool call 细节、raw shell output）**不写回父图**。Worker 编译时定义 `output_schema`，只返回最终结论（一条 AIMessage）给 Supervisor。这样：
- 父图 `messages` 只记录 `HumanMessage` + `Supervisor's Routing` + `Worker's Final Answer`
- 上下文修剪的 40-turn 阈值对应真正的对话轮数，不会被内部碎片消息快速填满
- Supervisor 不会被 Coder 的 raw shell output 干扰路由判断

## 三个 Worker 的工具分配

| Worker | 工具 | 角色定位 |
|--------|------|------|
| **Coder** | `execute_office_shell`, `write_office_file`, `read_office_file`, `list_office_files` | 代码编写与执行者：读文件为了写代码，写完就跑测试验证 |
| **Researcher** | `read_office_file`, `list_office_files` | 信息检索与分析者：只读不写，安全地深度分析文件内容。未来扩展 `web_search` |
| **General** | `calculator`, `get_current_time`, `save_user_profile`, `get_system_model_info`, `schedule_task`, `list_scheduled_tasks`, `delete_scheduled_task`, `modify_scheduled_task` + 动态技能 | 通用助手：计算、记忆管理、任务调度、技能调用 |

**Coder vs Researcher 的职责边界：**
- Coder 读文件是手段（为了修改/执行），Researcher 读文件是目的（为了回答用户问题）
- 用户问"这个文件里有什么"→ Researcher；用户说"帮我改这个文件"→ Coder
- 未来 Researcher 会接入 web search / RAG，成为真正的知识检索者

## AgentState 扩展

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]  # 不变
    summary: str                                           # 不变
    next_worker: str                                       # 新增: supervisor 路由目标
    # 可选值: "coder" | "researcher" | "general" | "FINISH"
    loop_count: int                                        # 新增: 防止路由死循环
```

## Supervisor 结构化路由

不使用文本 + 正则匹配，改用 LLM 的 `with_structured_output()` 强约束：

```python
from pydantic import BaseModel, Field
from typing import Literal

class RouterDecision(BaseModel):
    next_worker: Literal["coder", "researcher", "general", "FINISH"]
    reason: str = Field(description="为什么选择这个 Worker")
    instructions: str = Field(description="给该 Worker 的具体任务指令")
```

这样：
- 路由结果格式 100% 可靠，不会出现 LLM 输出 "coder" vs "Coder" vs "code" 的不一致
- 日志和终端可以展示 `reason` 和 `instructions`，提升可观测性
- 面试时可展示"使用了 Structured Output 确保路由可靠性"

## 路由死循环保护

在 supervisor 节点中：
- 检查 `state["loop_count"]`，如果同一 Worker 连续被派发 >= 3 次，强制 FINISH 并向用户报错
- 如果 Worker 不是同一个，重置计数器
- 这个成本极低但能防止 Token 被瞬间烧光

## 改动文件清单

### 1. `omniclaw/core/context.py` — 微调

- `AgentState` 新增 `next_worker: str` 和 `loop_count: int`

### 2. `omniclaw/core/agent.py` — 重写

**新增内容**:
- `RouterDecision` Pydantic schema
- `WORKER_TOOLS` 工具分组字典
- `create_worker_subgraph(worker_name, tools, llm)` — 工厂函数，创建独立的 agent+tool 双节点子图，定义 `output_schema` 只返回最终结论
- Supervisor 节点 — 使用 `with_structured_output(RouterDecision)` 的路由 Agent，含 loop_count 保护
- `create_supervisor_graph()` — 顶层图：supervisor + 3 个 worker 子图节点 + 条件路由
- 更新 `create_agent_app()` 入口

**复用**:
- `context.py` 的 `AgentState`, `trim_context_messages`
- `provider.py` 的 `get_provider`
- `logger.py` 的 `audit_logger`
- `skill_loader.py` 的 `load_dynamic_skills`
- `config.py` 的 `MEMORY_DIR`

**不变**: 用户画像注入、上下文修剪、审计日志记录、沙盒安全约束

### 3. `entry/main.py` — 微调

**前置探测步骤**（在修改 main.py 之前）:
- 编写临时脚本探测定稿图 `app.astream(stream_mode="updates")` 的实际 event 格式
- 确认嵌套子图产生的事件 key 结构（是 `{"supervisor": ...}` 还是嵌套格式）
- 基于真实格式写 main.py 的流式处理逻辑

**改动**:
- `agent_worker()` 适配多节点名：`supervisor` / `coder_worker` / `researcher_worker` / `general_worker`
- supervisor 节点的 `RouterDecision` 展示 `reason` + `instructions` 在终端
- worker 节点的 tool_call 照常显示
- FINISH 节点的最终消息显示给用户

### 4. `tests/` — 更新 + 新增

**改动**:
- `tests/test_agent.py`：更新为测试 supervisor graph 结构、worker 子图创建、routing 正确性
- 新增 `tests/test_multi_agent.py`：集成测试
  - mock provider + structured output，验证 supervisor → worker → supervisor 完整路由循环
  - 测试 loop_count 死循环保护
  - 测试 3 种 worker 的正确派发

### 5. 新增 `docs/streaming-probe.md`

- 记录嵌套子图 `astream` 的实际 event 格式（作为调试文档）

## 不改动的文件

`provider.py`, `config.py`, `logger.py`, `bus.py`, `heartbeat.py`, `skill_loader.py`, `builtins.py`, `sandbox_tools.py`, `base.py`, `cli.py`, `monitor.py` — 全部不变

## 实现步骤

| 步骤 | 内容 | 预计耗时 |
|------|------|------|
| 1 | **探测流式格式**: 写临时脚本，编译嵌套子图，打印 `astream` event 的 raw payload | 10min |
| 2 | **`context.py`**: 给 `AgentState` 加 `next_worker` + `loop_count` | 2min |
| 3 | **`agent.py`**: `RouterDecision` → `create_worker_subgraph()` → supervisor 节点 → `create_supervisor_graph()` → 更新入口 | 核心 |
| 4 | **`main.py`**: 基于步骤 1 的探测结果，更新事件处理逻辑 | 20min |
| 5 | **测试**: 更新 `test_agent.py` + 新增 `test_multi_agent.py` | 30min |
| 6 | **全量验收**: `pytest tests/ -v` + 4 个手动场景 | 10min |

## 验收入口

### 自动化验收
1. `pytest tests/ -v` — 全部通过，51+ 个测试无回归
2. `python3 -m py_compile` — 所有 .py 文件通过
3. `grep -r "CyberClaw\|cyberclaw"` — 零残留

### 功能验收（手动）
1. `omniclaw run` 正常启动 REPL
2. "帮我写一个 hello.py 文件" → supervisor 展示 `reason` + `instructions` → coder 执行 → supervisor 回复
3. "查一下 office 目录有什么文件" → researcher 只读分析 → 返回结果
4. "计算 1+1" → general 调用 calculator → 返回结果
5. 普通闲聊 → supervisor 直接 FINISH，不经过 worker
6. 连续 3 次让 Coder 执行一个必然失败的任务 → loop_count 触发，强制中断并报错

### 新增测试覆盖
- `test_multi_agent.py`: supervisor routing 正确性、worker 子图创建、完整路由循环、loop_count 保护
