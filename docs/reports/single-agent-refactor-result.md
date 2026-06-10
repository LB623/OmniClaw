# OmniClaw 单 Agent 架构改造实施结果

**实施日期**：2026-06-10
**基线代码**：commit `a5b6b63` (命令安全策略落地与鲁棒性加固)
**改造方案**：`docs/plans/single-agent-refactor-plan.md`

## 实施结果：成功

所有 5 个阶段已按计划完成，122 个自动化测试全部通过。

## 改动文件清单

### 核心代码

| 文件 | 改动类型 | 说明 |
|------|---------|------|
| `omniclaw/core/context.py` | 修改 | 从 AgentState 删除 `next_worker` 和 `loop_count` |
| `omniclaw/core/agent.py` | 重写 | 删除 Supervisor-Worker 全部代码（RouterDecision、Worker 子图、路由逻辑），新增单 Agent 图、统一工具注册、AGENT_SYSTEM_PROMPT |
| `entry/main.py` | 重写 | 删除 Supervisor/Worker 节点处理，简化为仅处理 `agent` + `tools`，新增消息去重、recursion_limit |

### 测试

| 文件 | 改动类型 | 说明 |
|------|---------|------|
| `tests/test_agent.py` | 重写 | 改为单 Agent 图结构测试（agent+tools 节点验证、自定义工具绑定验证、重名工具拒绝） |
| `tests/test_multi_agent.py` | 删除 | 多 Agent 测试的语义已被替代 |
| `tests/test_single_agent.py` | 新增 | 27 个测试：心跳检测、批量删除拒绝、多步工具调用、统一工具注册、上下文修剪 |

### 文档

| 文件 | 改动类型 | 说明 |
|------|---------|------|
| `docs/architecture/architecture.md` | 重写 | 当前架构改为 v3 Single Agent Tool Loop |
| `README.md` | 重写 | 项目描述、架构概览、项目结构、使用示例更新 |
| `docs/plans/supervisor-worker-plan.md` | 标记 | 顶部增加历史方案状态说明 |
| `docs/plans/single-agent-refactor-plan.md` | 修改 | 实施状态改为已完成 |
| `docs/reports/single-agent-refactor-result.md` | 新增 | 本文件 |

## 删除的代码

- `RouterDecision` Pydantic model
- `WORKER_TOOL_GROUPS` 工具分组字典
- `WORKER_SYSTEM_PROMPTS` 三个 Worker 提示词
- `_CODER_INTENT_PATTERNS` 和 `_RESEARCHER_INTENT_PATTERNS` 正则回退
- `_fallback_worker_for_user_text()` 意图路由函数
- `_parse_supervisor_response()` JSON 解析函数
- `create_worker_subgraph()` Worker 子图工厂
- `supervisor_node()` Supervisor 节点
- `route_after_supervisor()` 路由函数
- 所有 Worker 子图注册和回环边
- `AgentState.next_worker` 和 `AgentState.loop_count` 字段
- REPL 中的 Supervisor/Coder/Researcher/General 节点事件处理

## 保留并强化的能力

- 定时任务到期提醒（元数据识别，直接输出）
- 批量删除前置拒绝（模型调用前阻断）
- 上下文滑动窗口 + LLM 摘要
- 用户画像注入
- SQLite Checkpoint 持久化
- JSONL 审计日志
- 命令安全策略（command_policy.py）
- 路径安全校验（realpath + commonpath）
- Provider 重试/超时默认值

## 测试结果

```
122 passed, 0 failed, 1 warning in 1.65s
```

### 覆盖维度

- 图结构：单 agent + tools，无 supervisor/worker 残留
- 工具注册：默认工具、自定义工具绑定、重名拒绝
- Heartbeat：元数据识别、不调用模型直出
- 安全：批量删除检测变体、拒绝+确认绕过、单文件删除不误拦
- 工具循环：单工具调用、双工具调用、无工具对话
- 上下文修剪：tool call/result 配对保留、低于阈值不变

## 已知限制

1. 未执行旧 Checkpoint 数据迁移脚本 — 使用新 `thread_id` 隔离，旧数据保留在 `state.sqlite3`
2. 未对多模型进行真实 API 工具选择准确率对比 — 在当前 mock 测试中工具调用路径验证通过
3. Web Search (Bocha) 接入尚未实施 — 接入方式已简化为统一工具注册

## 遗留任务

- [ ] 真实 API 功能测试（多个模型、多种任务场景）
- [ ] Bocha Web Search 接入（注册到统一工具集）
- [ ] 真人审批协议实现
- [ ] 可恢复删除（trash）实现
