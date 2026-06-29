# 手写 Agent Loop 重构报告（2026-06-16）

## 背景

OmniClaw 已经收敛为单 Agent 架构，运行时复杂度主要来自工具预算、安全拦截、上下文压缩、协议恢复、取消回滚和终端事件渲染。原 LangGraph 图只承担 `agent -> tools -> agent` 两阶段循环，实际控制逻辑已大多位于项目代码内。

本次重构目标是移除 Agent 运行时对 LangGraph 图执行、`ToolNode` 和 LangGraph checkpoint 的依赖，改为项目内手写 loop，以便后续在人类审批、工具执行前拦截、事件流和状态恢复上拥有明确控制点。

## 已完成改动

1. `omniclaw/core/agent.py`
   - 新增 `ManualAgentApp`，提供 `invoke`、`ainvoke`、`astream`、`aget_state`、`aupdate_state` 兼容接口。
   - 新增 `_SqliteAgentStateStore`，使用 `state.sqlite3.manual` 按 `thread_id` 持久化 `messages` 与 `summary`。
   - 用手写 `agent_step -> tool_step -> agent_step` 循环替代 `StateGraph.compile()`。
   - 用显式 `ToolExecutor` 替代 `ToolNode`，工具执行前保留重复 URL 拦截、预算拦截和审计日志。
   - 保留 LangChain message、tool 和 provider 抽象，降低迁移风险。

2. `omniclaw/core/context.py`
   - 移除 `add_messages` reducer 注解，状态合并改由 `ManualAgentApp` 负责。

3. `entry/main.py`
   - 移除 `AsyncSqliteSaver` 入口依赖，CLI 直接创建手写 Agent app。

4. `requirements.txt`
   - 移除 `langgraph` 与 `langgraph-checkpoint-sqlite` 运行时依赖。

5. 文档与测试
   - 更新 README 和当前架构文档，改为描述手写 Agent Loop 与 SQLite State Store。
   - 调整 thread store 测试，不再构造临时 LangGraph checkpoint 图。

## 验收结果

```bash
venv/bin/python -m pytest -q
```

结果：`242 passed in 1.52s`

```bash
venv/bin/python -c "<manual AgentSession.stream runtime check>"
```

结果：

```text
['turn_started', 'tool_started', 'tool_finished', 'message', 'turn_finished']
结果是 42
```

该验证覆盖手写 app、异步 loop、工具执行、运行时事件输出和 SQLite 状态读取。

## 当前边界

- 历史 `docs/plans/` 和旧实施报告中仍保留 LangGraph 相关描述，因为它们是当时的设计记录，不代表当前实现。
- `create_agent_app(checkpointer=...)` 参数仍保留兼容，但手写 loop 不再使用传入 checkpointer。
- 后续若实现真人审批，应优先接入 `ToolExecutor` 的执行前阶段，而不是在工具结果返回后处理。
