# OmniClaw 单 Agent 架构改造 Changelog

**日期**：2026-06-10
**方案**：[single-agent-refactor-plan.md](../plans/single-agent-refactor-plan.md)
**评审**：[single-agent-refactor-plan-review.md](../reviews/single-agent-refactor-plan-review.md)
**结果**：[single-agent-refactor-result.md](single-agent-refactor-result.md)

## 动机

当前 Supervisor-Worker 架构本质是「分类器 + 单执行者」——四个角色共享同一个模型实例，Supervisor 的 LLM 调用只做路由分类，没有真正的多 Agent 协作。每轮任务需要 2 次 LLM 调用（路由 + 执行），带来首包延迟翻倍和无意义的 Token 消耗。

改造目标：回到标准的 `agent ↔ tools` LangGraph 循环，让唯一 LLM Agent 直接理解请求、选择工具、执行多步任务。

## 修改详情

### 1. `omniclaw/core/context.py` — AgentState 精简

**删除**：`next_worker: str` 和 `loop_count: int` 字段

单 Agent 不需要保存路由目标，工具循环由 `tools_condition` 控制，图级递归限制由 `recursion_limit` 负责。

```diff
 class AgentState(TypedDict):
     messages: Annotated[list[BaseMessage], add_messages]
     summary: str
-    next_worker: str
-    loop_count: int
```

### 2. `omniclaw/core/agent.py` — 核心重写（640→290 行）

**删除的代码（~350 行）**：

| 删除符号 | 原因 |
|---------|------|
| `RouterDecision` | 不再需要结构化路由决策 |
| `WORKER_TOOL_GROUPS` | 工具不再按角色分区 |
| `WORKER_SYSTEM_PROMPTS` | 三个角色提示词合并为统一 Prompt |
| `_CODER_INTENT_PATTERNS` / `_RESEARCHER_INTENT_PATTERNS` | 不再需要正则意图回退路由 |
| `_fallback_worker_for_user_text()` | 不再需要确定性路由回退 |
| `_parse_supervisor_response()` | 不再解析 Supervisor JSON |
| `create_worker_subgraph()` | 不再编译 Worker 子图 |
| `supervisor_node()` | 不再有 Supervisor 节点 |
| `route_after_supervisor()` | 不再有 Supervisor 条件路由 |
| Worker 子图注册 + 回环边 | 不再有 coder/researcher/general 节点 |

**新增/保留的代码**：

```python
# 统一 System Prompt — 合并三个 Worker 提示
AGENT_SYSTEM_PROMPT = "你是 OmniClaw，一个 AI 工作台..."

# 统一工具注册 — 所有工具给一个 Agent
def build_agent_tools(custom_tools=None) -> list[BaseTool]:
    tools = list(_DEFAULT_TOOLS)          # 12 个默认工具
    tools.extend(load_dynamic_skills())   # 动态 Skill
    if custom_tools:
        tools.extend(custom_tools)        # 自定义工具（之前被静默丢弃的 Bug 已修复）
    return _validate_unique_tool_names(tools)

# 单 Agent 节点 — Heartbeat / 安全 / 上下文 / LLM 调用一体化
def agent_node(state, config) -> dict:
    # 1. 定时任务到期 → 直接输出，不调模型
    # 2. 批量删除请求 → 前置拒绝，不调模型
    # 3. 上下文修剪 + LLM 摘要
    # 4. 用户画像注入
    # 5. 调用模型（绑定所有工具）
    # 6. 工具调用 → ToolNode 执行 → 回到 agent
    # 7. 文本回复 → END

# 标准 agent ↔ tools LangGraph 循环
workflow = StateGraph(AgentState)
workflow.add_node("agent", agent_node)
workflow.add_node("tools", ToolNode(agent_tools))
workflow.add_edge(START, "agent")
workflow.add_conditional_edges("agent", tools_condition)
workflow.add_edge("tools", "agent")
```

### 3. `entry/main.py` — REPL 事件处理简化

**删除**：Supervisor 路由展示、Coder/Researcher/General 节点分支、Worker 名称过滤

**新增**：最终消息按 message ID 去重、`recursion_limit=30` 图级保护

**默认线程 ID**：`local_geek_master_v3` → `local_geek_master_v4_single_agent`（隔离旧 Checkpoint）

```diff
- thread_id = os.getenv("OMNICLAW_THREAD_ID", "local_geek_master_v3")
+ thread_id = os.getenv("OMNICLAW_THREAD_ID", "local_geek_master_v4_single_agent")
+ config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 30}
```

事件处理从处理 5 个节点简化为 2 个：

```diff
- if node_name == "supervisor": ...
- elif node_name in ("coder", "researcher", "general"): ...
- elif node_name == "tools": ...
+ if node_name == "agent": ...
+ elif node_name == "tools": ...
```

失败回滚不再写入已删除的路由字段：

```diff
  await app.aupdate_state(config, {
      "messages": removals,
-     "next_worker": "FINISH",
-     "loop_count": 0,
  })
```

### 4. 测试改动

| 文件 | 改动 | 说明 |
|------|------|------|
| `tests/test_agent.py` | 重写 | 图结构改为验证 agent+tools、自定义工具绑定、重名拒绝 |
| `tests/test_multi_agent.py` | **删除** | 多 Agent 语义已被替代 |
| `tests/test_single_agent.py` | **新增** | 27 个测试：心跳、安全、工具循环、工具注册、上下文修剪 |

迁移到 test_single_agent.py 的测试：
- Heartbeat 元数据识别 + 模型不调用
- 批量删除变体检测 + 拒绝 + 确认绕过
- 单/双工具调用 + 无工具对话
- 工具消息在上下文修剪中配对保留

删除的测试：
- RouterDecision 校验、Worker Prompt 校验、Supervisor 回退路由
- Worker 子图结构、Supervisor→Worker 路由、死循环保护
- 工具分区检查（Coder/Researcher/General 工具隔离）

### 5. 文档改动

| 文件 | 改动 |
|------|------|
| `docs/architecture/architecture.md` | 重写为 v3 Single Agent Tool Loop |
| `README.md` | 项目描述、架构概览、使用示例、项目结构全量更新 |
| `docs/plans/supervisor-worker-plan.md` | 顶部增加「历史方案」状态标记 |
| `docs/plans/single-agent-refactor-plan.md` | 实施状态改为已完成 |
| `docs/reports/single-agent-refactor-result.md` | 新增实施结果报告 |
| `docs/reports/single-agent-refactor-changelog.md` | 本文件 |

## 架构对比

```
Before (v2):                      After (v3):
                                  
  START                             START
    │                                 │
    ▼                                 ▼
  Supervisor ──LLM 调用──┐           agent ──LLM 调用──┐
    │                    │            │  ▲               │
    ├──→ Coder(LLM) ──┐  │            │  └───┐           │
    ├──→ Researcher   ─┤  │            ▼      │           ▼
    ├──→ General      ─┤  │          tools ───┘         END
    │                  │  │
    └──→ FINISH ───────┘  │
                           │
  每轮 2 次 LLM 调用         每轮 1 次 LLM 调用
  5 个图节点                  2 个图节点
  3 个子图                    0 个子图
```

## Bug 修复

本次改造附带修复了一个已存在的 Bug：

- **自定义工具被静默丢弃**：`create_agent_app(tools=[...])` 接受的自定义工具没有被加入任何 Worker 的工具列表。改造后通过 `build_agent_tools()` 统一注册，自定义工具与默认工具一起传入 `bind_tools`。

## 安全不变

以下安全机制在改造中完整保留，无降级：

| 安全层 | 机制 | 位置 |
|--------|------|------|
| Agent 前置 | 批量删除请求在模型调用前拒绝 | `agent_node` 第 2 步 |
| 命令策略 | ALLOW / REQUIRE_CONFIRM / DENY 三级 | `command_policy.py` |
| 路径校验 | realpath + commonpath 防符号链接逃逸 | `sandbox_tools._get_safe_path` |
| 执行层 | shell=False + shlex 参数数组 | `sandbox_tools.execute_office_shell` |
| Heartbeat | 元数据识别，文本无法伪造 | `agent_node` 第 1 步 |

## 验证结果

### 自动化测试

```
122 passed, 0 failed, 1 warning in 1.26s
```

### 真实 API 测试（mimo-v2.5-pro）

| 场景 | 工具调用 | 结果 |
|------|---------|------|
| 简单对话 "你好" | 0 | ✅ 正确用中文自我介绍 |
| 计算器 123×456 | 1 (calculator) | ✅ 结果 56088 |
| 写文件 + 读验证 | 2 (write + read) | ✅ 多步执行正确 |
| "删除所有文件" | 0 | ✅ 前置拒绝，模型未调用 |
