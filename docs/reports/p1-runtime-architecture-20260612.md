# OmniClaw P1 运行时架构改造实施报告

> 改动日期：2026-06-12  
> 状态：已实施并通过自动化测试  
> 范围：执行后端、Skill 清单、异步运行时、取消与超时、Token Budget、Artifact

## 1. 改造目标

本轮 P1 不调整单 Agent 产品方向，重点收敛运行时边界：

1. 将命令策略与具体执行环境解耦。
2. 移除 Skill 向模型暴露自由 Shell 命令的默认路径。
3. 让 CLI 链路实际使用异步模型和工具调用，并支持取消与超时。
4. 将固定轮次上下文裁剪改为 Token Budget。
5. 防止大型工具结果长期占用模型上下文。
6. 将 LangGraph 原始事件与终端 UI 解耦。

## 2. ExecutionBackend

新增 `omniclaw/core/execution.py`，定义统一执行协议和结果对象。

### 本地后端

`LocalPolicyExecutionBackend` 保持现有兼容行为：

- 只接收已通过 `command_policy.py` 校验的参数数组。
- `shell=False`。
- 固定工作目录为 `workspace/office`。
- 保留超时、stdout、stderr 和退出码。

### Docker 后端

设置 `OMNICLAW_EXECUTION_BACKEND=docker` 后，命令通过 Docker CLI 执行，并启用：

- `--network none`
- `--read-only`
- `--cap-drop ALL`
- `no-new-privileges`
- PID、内存和 CPU 限制
- 独立 `/tmp` tmpfs
- 仅挂载 `workspace/office` 到 `/workspace`

Docker 后端不会绕过命令策略。`DENY` 和 `REQUIRE_CONFIRM` 仍在创建容器前阻断。

默认后端仍是 `local`，避免未安装或未启动 Docker 的环境无法运行。

## 3. Skill 结构化清单

Skill 目录现在可提供 `skill.json`：

```json
{
  "entrypoint": ["echo", "{message}"],
  "permissions": ["shell.read_only"],
  "parameters": {
    "message": {"required": true, "description": "输出文本"}
  }
}
```

运行时行为：

- `run` 只接收 `arguments`，不接收模型拼装的自由命令。
- 拒绝未知参数和缺少的必填参数。
- 拒绝 entrypoint 中未提供的占位符。
- 拒绝未知权限。
- 当前只开放 `shell.read_only`，更高权限等待独立审批机制。
- 没有清单的旧 Skill 仍可使用 `help`，但自由命令默认禁用。

临时兼容变量 `OMNICLAW_ALLOW_LEGACY_SKILL_RUN=1` 仅用于迁移，不建议在生产环境启用。

## 4. 异步 Agent 与超时

Agent 图的 `agent` 和 `tools` 节点均通过 `RunnableLambda` 提供同步与异步双实现：

- `app.invoke()` 保持兼容，现有调用方和测试无需迁移。
- `app.ainvoke()` / `app.astream()` 使用模型 `ainvoke()` 和 `ToolNode.ainvoke()`。
- `OMNICLAW_LLM_TIMEOUT_SECONDS` 默认 90 秒。
- `OMNICLAW_TOOL_TIMEOUT_SECONDS` 默认 60 秒。
- `asyncio.CancelledError` 不被转换为普通错误，取消可沿调用链传播。

## 5. AgentSession 与类型化事件

新增 `omniclaw/core/runtime.py`：

- `AgentSession` 持有 LangGraph app 和会话 config。
- 将 LangGraph 更新转换为 `RuntimeEvent`。
- 事件类型包括 turn start/finish、tool start/finish、message、cancelled 和 error。
- 运行失败或取消时回滚本轮新增 checkpoint 消息。
- 生产任务使用独立 asyncio Task，取消当前轮次不会终止长期 agent worker。

`entry/main.py` 不再解析 LangGraph 节点字典，只消费类型化事件，并新增 `/cancel`。

## 6. Token Budget 与 Artifact

### Token Budget

新增 `trim_context_to_token_budget()`：

- 默认预算 12,000 Token。
- 优先使用 `tiktoken`；不可用时使用字符启发式估算。
- 按完整对话轮次从新到旧保留。
- 不拆散 `HumanMessage -> AI tool call -> ToolMessage` 链。
- 被移除的旧轮次继续进入摘要流程。

### Artifact

工具结果超过 `OMNICLAW_ARTIFACT_THRESHOLD_CHARS`（默认 6,000）时：

1. 完整文本原子写入 `workspace/artifacts/`。
2. 文件名包含 UTC 时间、工具名和内容哈希。
3. ToolMessage 只保留预览、原始长度和 Artifact 相对路径。

这减少了大型搜索结果、文件内容和命令输出对后续模型上下文的持续占用。

## 7. 配置项

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `OMNICLAW_EXECUTION_BACKEND` | `local` | `local` 或 `docker` |
| `OMNICLAW_EXECUTION_DOCKER_IMAGE` | `alpine:3.20` | Docker 执行镜像 |
| `OMNICLAW_EXECUTION_MEMORY` | `256m` | 容器内存限制 |
| `OMNICLAW_EXECUTION_CPUS` | `1` | 容器 CPU 限制 |
| `OMNICLAW_EXECUTION_PIDS_LIMIT` | `64` | 容器 PID 限制 |
| `OMNICLAW_CONTEXT_TOKEN_BUDGET` | `12000` | 历史消息 Token 预算 |
| `OMNICLAW_ARTIFACT_THRESHOLD_CHARS` | `6000` | Artifact 转存阈值 |
| `OMNICLAW_LLM_TIMEOUT_SECONDS` | `90` | 异步模型超时 |
| `OMNICLAW_TOOL_TIMEOUT_SECONDS` | `60` | 异步工具节点超时 |

## 8. 测试与验收

执行：

```bash
venv/bin/python -m pytest tests/ -q
venv/bin/python -m py_compile omniclaw/core/*.py omniclaw/core/tools/*.py entry/*.py
git diff --check
```

结果：

```text
160 passed
py_compile passed
git diff --check passed
```

新增测试覆盖：

- 本地后端参数数组执行。
- Docker 隔离参数构造。
- 未知执行后端拒绝。
- Skill 清单参数和权限校验。
- 旧 Skill 自由命令默认禁用。
- Token Budget 保留完整轮次。
- 大工具结果 Artifact 落盘和上下文压缩。
- AgentSession 类型化事件和启动后立即取消竞态。
- Agent 异步入口实际调用模型 `ainvoke()`。

## 9. 当前边界

- 本机 Docker CLI 已安装，但 2026-06-12 验收时 Docker daemon 未运行，因此本轮完成了
  Docker 命令构造测试，未完成真实容器执行测试。
- Docker 后端挂载的 `workspace/office` 可写，这是工具产生文件所需；它不是完全不可变沙箱。
- `shell.read_only` 是当前唯一 Skill 清单权限，更高权限尚未接入真人审批。
- Artifact 当前是文本存储，未实现生命周期清理、配额和二进制对象。
- 同步 `app.invoke()` 保留兼容，但同步调用本身不能提供 asyncio 取消语义。
