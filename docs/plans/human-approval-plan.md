# 真人审批功能实施计划

## 文档状态

- 编写日期：2026-06-11
- 当前状态：待实施
- 适用架构：当前单 Agent `agent -> tools -> agent` LangGraph
- 第一版范围：`execute_office_shell` 中被判定为 `REQUIRE_CONFIRM` 的单个高风险命令
- 依赖能力：LangGraph 1.0.2、SQLite Checkpoint、现有 `command_policy.py`

本文档将现有危险命令安全计划中的“第三阶段：真人审批”展开为可直接实施的代码方案。
现有 `ALLOW / REQUIRE_CONFIRM / DENY` 风险分类继续作为唯一策略来源，不重新实现一套审批规则。

## 一、当前状态与问题

当前代码已经完成风险识别和安全阻断：

1. `command_policy.py` 对命令返回 `ALLOW`、`REQUIRE_CONFIRM` 或 `DENY`。
2. `sandbox_tools.py` 对 `REQUIRE_CONFIRM` 直接返回“尚未执行”。
3. `agent.py` 使用通用 `ToolNode` 自动执行模型生成的工具调用。
4. `entry/main.py` 只能提交普通聊天消息，没有审批命令和恢复 Graph 的入口。
5. SQLite Checkpoint 已经启用，但当前只用于消息和摘要持久化。

因此，现状是“识别后永久阻断”，而不是“识别后暂停，等待真人批准，再恢复执行”。

直接让用户在普通聊天中回复“确认”不能解决这个问题。普通消息会再次进入模型，模型可能错误关联
历史操作、重新生成不同命令或重复使用旧确认。可靠审批必须由程序绑定具体线程、工具调用和命令哈希，
并通过 LangGraph `Command(resume=...)` 恢复，而不是由模型解释自然语言。

## 二、目标

1. 高风险命令在执行前暂停 LangGraph，并向 CLI 返回结构化审批请求。
2. 用户可以明确批准或拒绝当前待审批操作。
3. 批准仅对指定线程、指定工具调用、指定命令内容生效一次。
4. 命令在审批前后发生任何变化时，执行必须失败。
5. 拒绝、超时、重放、跨线程使用和非法恢复都不能启动子进程。
6. `DENY` 命令永久拒绝，不提供审批入口。
7. 进程重启后，可以从 SQLite Checkpoint 恢复仍然有效的待审批操作。
8. 审批请求、决定和最终执行结果全部进入审计日志。
9. 不破坏低风险工具、普通聊天、上下文摘要、Heartbeat 和现有流式输出。

## 三、非目标

第一版不处理以下能力：

1. 不允许审批系统级 `DENY` 命令。
2. 不为模型暴露 `confirmed=True`、`approval_id` 或审批票据参数。
3. 不支持一次批准多个高风险工具调用。
4. 不实现远程网页、手机推送或多人审批。
5. 不把审批扩展到所有写操作；`write_office_file` 覆盖审批作为后续阶段。
6. 不依赖模型判断命令是否危险。
7. 不扩大 Shell 允许列表，不开放解释器、管道、重定向和工作区外路径。

## 四、核心安全原则

### 4.1 普通聊天不是审批凭证

“确认”“继续”“好的”等普通文本只能作为聊天内容，不能直接解除工具层阻断。

第一版只接受 CLI 控制命令：

```text
/approve <approval_id>
/reject <approval_id>
```

这些命令由 `entry/main.py` 本地解析，不发送给模型。用户仍然可以使用“批准”这个交互意图，
但必须在系统明确展示待执行命令后，通过结构化审批通道提交。

### 4.2 模型不能创建审批

模型可见的工具 Schema 保持：

```python
execute_office_shell(command: str)
```

禁止改成：

```python
execute_office_shell(command: str, confirmed: bool = False)
```

审批决定只能由 CLI 构造 `Command(resume=...)`，模型、历史消息和工具参数均不能生成有效批准。

### 4.3 审批绑定不可变操作

审批请求必须绑定：

```text
thread_id
tool_call_id
tool_name
normalized_command
command_hash
created_at
expires_at
```

恢复执行时必须重新运行 `evaluate_command()`，并逐项比较：

- 风险级别仍为 `REQUIRE_CONFIRM`
- 规范化命令完全一致
- SHA256 命令哈希完全一致
- 当前 `thread_id` 与请求一致
- `tool_call_id` 与请求一致
- 当前时间未超过 `expires_at`

任何一项不一致都按拒绝处理。

### 4.4 中断前禁止副作用

LangGraph 节点在 `resume` 时会从节点开头重新运行，因此调用 `interrupt()` 之前不能执行命令、
写文件或调用其他有副作用的工具。否则恢复时可能重复执行中断前的动作。

为解决该问题，工具流程必须拆成三个节点：

```text
prepare_tools -> approval_gate -> execute_tools
```

`prepare_tools` 只分析并保存执行计划，不执行任何工具；`approval_gate` 只处理中断和恢复；
`execute_tools` 只在审批完成后执行计划。

### 4.5 单次消费与默认拒绝

- 每个审批请求只允许恢复一次。
- 直接回车不会批准。
- 输入错误 ID 不会批准。
- 超时自动按拒绝恢复 Graph。
- Graph 已经继续后，重复提交旧 `approval_id` 不得再次执行。
- CLI 崩溃或无法确认状态时保持暂停或拒绝，不能推测为批准。

## 五、目标架构

### 5.1 LangGraph 节点

当前：

```text
START -> agent -> tools -> agent -> END
```

目标：

```text
START
  |
  v
agent
  |
  | 无工具调用
  +------------------------------> END
  |
  | 有工具调用
  v
prepare_tools
  |
  | 无待审批项
  +------------------------------> execute_tools
  |
  | 恰好一个 REQUIRE_CONFIRM
  v
approval_gate -- interrupt --> SQLite Checkpoint
  |                                  |
  | <------- Command(resume=...) ----+
  v
execute_tools
  |
  v
agent
```

节点职责：

| 节点 | 职责 | 是否允许副作用 |
| --- | --- | --- |
| `agent` | 调用模型并生成工具调用 | 否 |
| `prepare_tools` | 解析工具调用、执行风险预检查、生成稳定执行计划 | 否 |
| `approval_gate` | 发出 `interrupt()`、校验恢复决定、记录审批审计 | 否 |
| `execute_tools` | 二次校验并执行允许或已批准的工具 | 是 |

### 5.2 为什么替换通用 ToolNode

现有 `ToolNode` 收到 AIMessage 后会直接执行工具，无法保证在高风险调用前插入审批边界。
第一版应改为仓库自己的工具执行节点，统一负责：

1. 根据工具名称找到 `BaseTool`。
2. 保留原始 `tool_call_id`。
3. 对 Shell 工具执行策略预检查。
4. 生成正确配对的 `ToolMessage`。
5. 捕获工具异常并生成结构化错误。
6. 记录现有 `tool_result` 审计事件。

不能在 `ToolNode` 已经执行后再询问用户，那只属于事后通知。

## 六、数据模型

新增 `omniclaw/core/approval.py`，集中定义审批对象和校验函数。

建议使用可 JSON 序列化的 `TypedDict`，避免在 SQLite Checkpoint 中保存不可序列化对象：

```python
class PlannedToolCall(TypedDict):
    tool_call_id: str
    tool_name: str
    args: dict
    risk_level: str
    normalized_command: str | None
    command_hash: str | None
    risk_reason: str | None
    matched_rule: str | None


class ApprovalRequest(TypedDict):
    approval_id: str
    thread_id: str
    tool_call_id: str
    tool_name: str
    normalized_command: str
    command_hash: str
    risk_reason: str
    matched_rule: str
    created_at: str
    expires_at: str
    status: str


class ApprovalResume(TypedDict):
    approval_id: str
    decision: str
    thread_id: str
    tool_call_id: str
    command_hash: str
    decided_at: str
```

`decision` 只允许：

```text
approve
reject
```

`approval_id` 是关联 ID，不是秘密令牌。建议由稳定字段计算，避免节点恢复时随机生成不同 ID：

```text
apr_<sha256(thread_id + tool_call_id + command_hash + created_at) 前 16 位>
```

真正的安全边界是 Graph 当前存在对应中断，并且恢复数据与 checkpoint 中保存的请求完全匹配。

### 6.1 AgentState 扩展

修改 `omniclaw/core/context.py`：

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    summary: str
    tool_plan: list[PlannedToolCall]
    pending_approval: ApprovalRequest | None
    approval_result: ApprovalResume | None
```

`tool_plan`、`pending_approval` 和 `approval_result` 使用覆盖语义，不使用消息 reducer。
每次工具执行结束后必须显式清理为 `[]` 或 `None`，避免旧审批污染后续轮次。

## 七、详细执行流程

### 7.1 生成执行计划

`prepare_tools` 从最后一条 AIMessage 读取 `tool_calls`：

1. 校验工具名是否存在于当前工具注册表。
2. 非 Shell 工具暂记为 `ALLOW`。
3. `execute_office_shell` 调用 `evaluate_command(command, OFFICE_DIR)`。
4. `ALLOW` 保存规范化命令和哈希，等待 `execute_tools` 执行。
5. `DENY` 保存拒绝原因，后续生成拒绝 `ToolMessage`。
6. `REQUIRE_CONFIRM` 生成 `ApprovalRequest`。

如果同一条 AIMessage 包含两个或更多 `REQUIRE_CONFIRM` 调用，第一版不得批量批准。系统应：

1. 不执行该批次中的任何工具。
2. 为相关工具调用返回结构化 `ToolMessage`。
3. 告知模型每次只提交一个高风险操作。

这样可以避免“批准一个命令时顺带执行另一条命令”的授权扩大问题。

### 7.2 发出中断

`approval_gate` 从 `AgentState.pending_approval` 读取稳定请求：

```python
resume_value = interrupt({
    "type": "approval_required",
    "request": pending_approval,
})
```

中断数据只能包含用户需要查看的信息，不包含内部密钥。`interrupt()` 发生前记录
`approval_requested` 审计事件，但不得执行任何工具。

恢复后：

1. 校验 `resume_value` 类型和必需字段。
2. 校验 `approval_id`、`thread_id`、`tool_call_id` 和 `command_hash`。
3. 校验有效期。
4. 将结果写入 `approval_result`。
5. 对非法、过期或缺失数据统一生成拒绝结果。

### 7.3 执行工具

`execute_tools` 按原始工具调用顺序处理执行计划：

- `DENY`：生成权限拒绝 `ToolMessage`。
- `ALLOW`：执行工具。
- `REQUIRE_CONFIRM + reject`：生成“用户已拒绝，未执行” `ToolMessage`。
- `REQUIRE_CONFIRM + approve`：执行前再次调用命令策略并校验哈希，然后执行。

Shell 实现需要拆分为：

```python
def execute_office_shell(command: str) -> str:
    # 模型可调用的公开工具；直接调用时仍然 fail closed。


def run_approved_office_shell(
    command: str,
    expected_command_hash: str,
) -> str:
    # 仅供 execute_tools 内部调用，不注册为模型工具。
```

内部执行函数仍需：

1. 重新调用 `evaluate_command()`。
2. 拒绝所有 `DENY` 和 `ALLOW`/`REQUIRE_CONFIRM` 级别异常变化。
3. 比较规范化命令和 `expected_command_hash`。
4. 使用 `shell=False` 与参数数组执行。
5. 保留超时、输出截断和结构化错误处理。

不能仅因为 `approval_result.decision == "approve"` 就跳过策略二次校验。

## 八、CLI 交互协议

### 8.1 展示格式

CLI 收到 `__interrupt__` 后停止 Spinner，并展示：

```text
检测到高风险操作，命令尚未执行

审批 ID：apr_8f31c2d91bc70a42
工具：execute_office_shell
命令：rm -rf build
风险：rm 可能删除或覆盖工作区数据
规则：destructive.confirmation_required
有效期：300 秒

输入 /approve apr_8f31c2d91bc70a42 批准一次
输入 /reject apr_8f31c2d91bc70a42 拒绝
```

不得只显示“是否继续”，必须显示完整规范化命令、风险原因和审批 ID。

### 8.2 本地命令

扩展 Slash Command：

| 命令 | 行为 |
| --- | --- |
| `/approve <id>` | 批准当前匹配的待审批操作 |
| `/reject <id>` | 拒绝当前匹配的待审批操作 |
| `/pending` | 重新显示当前待审批详情 |
| `/help` | 显示审批命令帮助 |

这些命令由 CLI 本地消费，不创建 `HumanMessage`。

### 8.3 队列与并发

当前聊天和 Heartbeat 共用 `task_queue`。审批期间如果继续向同一 thread 提交新消息，可能覆盖或干扰
暂停状态。因此新增独立的：

```python
approval_queue: asyncio.Queue
```

建议工作方式：

1. `agent_worker` 正常从 `task_queue` 获取一次聊天输入。
2. Graph 中断后，当前 `agent_worker` 暂停读取新任务，改为等待 `approval_queue`。
3. `user_input_loop` 在存在待审批请求时，只接受审批命令、帮助和退出。
4. Heartbeat 仍可写入 `task_queue`，但要等审批完成后再处理。
5. `/exit` 在审批模式下必须同时唤醒审批等待，避免进程退出死锁。

不要让两个协程同时调用同一个 `PromptSession.prompt_async()`。

### 8.4 恢复 Graph

批准：

```python
await app.astream(
    Command(
        resume={
            "approval_id": approval_id,
            "decision": "approve",
            "thread_id": thread_id,
            "tool_call_id": tool_call_id,
            "command_hash": command_hash,
            "decided_at": utc_now,
        }
    ),
    config=config,
    stream_mode="updates",
)
```

拒绝使用相同结构，将 `decision` 改为 `reject`。

Graph 恢复后必须继续消费后续 `execute_tools -> agent` 事件，最终向用户输出真实工具结果和最终回复。

### 8.5 超时与重启恢复

新增可选环境变量：

```text
OMNICLAW_APPROVAL_TTL_SECONDS=300
```

- 新变量：控制审批请求有效期。
- 默认值：300 秒。
- 可选配置：未设置时使用默认值，不影响现有 `.env`。
- 不替代命令执行本身的 60 秒超时。

CLI 使用 `asyncio.wait_for()` 等待审批。超时后自动用 `reject` 恢复 Graph，并生成
“审批已过期，命令未执行”的工具结果。

程序启动时调用 `app.aget_state(config)` 检查 `snapshot.tasks` 和 `pending_approval`：

- 存在未过期中断：重新显示审批请求。
- 已过期：自动按拒绝恢复。
- 状态不完整：保持 fail closed，记录审计并提示用户开启新 thread 或清理损坏状态。

## 九、审计事件

至少新增以下事件：

| 事件 | 关键字段 |
| --- | --- |
| `approval_requested` | approval_id、thread_id、tool_call_id、command_hash、rule、expires_at |
| `approval_approved` | approval_id、decided_at |
| `approval_rejected` | approval_id、decided_at、reason |
| `approval_expired` | approval_id、expires_at |
| `approval_invalid` | approval_id、validation_error |
| `approved_tool_started` | approval_id、command_hash |
| `approved_tool_finished` | approval_id、exit_code、result_summary |

日志中不得保存 API Key、环境变量值或工作区文件正文。完整命令是否写入日志沿用现有审计策略；
至少必须记录稳定命令哈希和规则名。

## 十、计划修改文件

### 10.1 新增

```text
omniclaw/core/approval.py
tests/test_core/test_approval.py
```

职责：

- `approval.py`：数据结构、审批 ID、时间处理、恢复数据校验。
- `test_approval.py`：纯函数级绑定、过期、篡改和非法输入测试。

### 10.2 修改

```text
omniclaw/core/context.py
omniclaw/core/agent.py
omniclaw/core/bus.py
omniclaw/core/tools/sandbox_tools.py
entry/main.py
tests/test_agent.py
tests/test_single_agent.py
tests/test_tools/test_sandbox.py
README.md
docs/architecture/architecture.md
docs/reports/dangerous-command-safety-implementation-result.md
```

具体修改：

| 文件 | 修改内容 |
| --- | --- |
| `context.py` | 增加执行计划和审批状态字段 |
| `agent.py` | 用 `prepare_tools / approval_gate / execute_tools` 替换直接 `ToolNode` |
| `bus.py` | 增加独立 `approval_queue` 和审批响应类型 |
| `sandbox_tools.py` | 拆分公开工具与内部已批准执行函数 |
| `main.py` | 处理中断事件、审批命令、超时、恢复和启动检查 |
| 测试文件 | 增加 Graph 中断恢复和执行边界测试 |
| README/架构文档 | 将“尚未实现”更新为实际使用说明 |
| 实施报告 | 实施完成后新增一节，不覆盖本计划中的预期描述 |

实施完成后应另建独立报告，例如：

```text
docs/reports/human-approval-implementation-result.md
```

## 十一、实施顺序

### 阶段 1：审批纯数据层

1. 新增审批数据结构。
2. 实现 UTC 时间、TTL、稳定审批 ID 和恢复数据校验。
3. 完成纯函数单元测试。

验收条件：

- 篡改任意绑定字段都会校验失败。
- 过期请求不能批准。
- 非法 decision 不能通过。

### 阶段 2：Shell 执行边界拆分

1. 保留公开工具对 `REQUIRE_CONFIRM` 的 fail-closed 行为。
2. 新增不暴露给模型的内部执行函数。
3. 执行前重新计算策略和哈希。
4. 保持现有 `shell=False`、工作目录、超时和输出格式。

验收条件：

- 直接调用公开工具仍不能执行高风险命令。
- 只有内部执行函数在哈希匹配时可以执行。
- 命令变化一个字符即拒绝。

### 阶段 3：LangGraph 审批节点

1. 扩展 `AgentState`。
2. 实现 `prepare_tools`。
3. 实现 `approval_gate` 和 `interrupt()`。
4. 实现 `execute_tools`。
5. 保持工具消息与 `tool_call_id` 正确配对。

验收条件：

- `ALLOW` 工具不触发审批。
- `DENY` 工具不出现批准入口。
- `REQUIRE_CONFIRM` 在任何子进程启动前中断。
- `Command(resume=reject)` 后 Graph 可以正常生成最终回复。
- `Command(resume=approve)` 后命令只执行一次。

### 阶段 4：CLI 协议

1. 增加审批队列和本地 Slash Command。
2. 解析 `__interrupt__` 事件并展示结构化请求。
3. 实现批准、拒绝、超时和退出流程。
4. 启动时恢复未完成审批。
5. 调整 Spinner 和工具完成提示。

验收条件：

- 普通“确认”不会被发送为批准。
- 错误审批 ID 不会恢复 Graph。
- 审批等待期间不会并发调用 `PromptSession`。
- `/exit` 不会因 worker 正在等待审批而卡死。

### 阶段 5：审计、文档与回归

1. 增加全部审批审计事件。
2. 更新 README、架构文档和 `.env` 示例说明。
3. 编写独立实施结果报告。
4. 运行完整测试和真实 CLI 验收。

## 十二、测试矩阵

### 12.1 审批数据测试

| 场景 | 预期 |
| --- | --- |
| 正确 ID、线程、调用 ID、哈希且未过期 | 校验通过 |
| approval_id 错误 | 拒绝 |
| thread_id 错误 | 拒绝 |
| tool_call_id 错误 | 拒绝 |
| command_hash 错误 | 拒绝 |
| decision 非 approve/reject | 拒绝 |
| decided_at 晚于 expires_at | 拒绝 |
| 缺少字段或类型错误 | 拒绝 |

### 12.2 命令执行测试

| 命令 | 行为 |
| --- | --- |
| `ls` | 直接执行 |
| `rm file.txt` | 中断并等待审批 |
| `rm -rf build` | 中断并等待审批 |
| `find . -delete` | 中断并等待审批 |
| `git reset --hard` | 中断并等待审批 |
| `rm -rf .` | 永久拒绝，不可审批 |
| `python -c ...` | 永久拒绝，不可审批 |
| `git push --force` | 永久拒绝，不可审批 |

### 12.3 Graph 测试

1. 中断前 `subprocess.run` 调用次数为 0。
2. 拒绝后调用次数仍为 0。
3. 批准后调用次数恰好为 1。
4. 对同一中断重复 resume 不会执行第二次。
5. 恢复时篡改命令哈希不会执行。
6. 跨 thread resume 不会执行。
7. 审批过期不会执行。
8. 两个高风险工具调用在同一 AIMessage 中时全部不执行。
9. 一个低风险和一个高风险调用同时出现时，中断前两者都不执行。
10. 审批完成后 ToolMessage 与原始 `tool_call_id` 匹配。
11. Checkpoint 重启恢复后仍可拒绝或批准未过期请求。

第 9 条用于验证“中断前无副作用”，防止低风险工具在节点恢复时重复执行。

### 12.4 CLI 测试

1. `__interrupt__` 正确渲染命令、风险、规则、ID 和有效期。
2. `/approve <正确 ID>` 构造结构化 `Command(resume=...)`。
3. `/approve <错误 ID>` 不调用 Graph。
4. `/reject <正确 ID>` 恢复并返回未执行结果。
5. 普通输入“确认”不会转换为批准。
6. `/pending` 可重新显示请求。
7. 超时自动拒绝。
8. 等待审批时 `/exit` 可以正常结束。
9. Heartbeat 任务在审批完成前不会进入同一 Graph。

### 12.5 回归测试

必须继续通过：

```bash
python3 -m pytest -q
```

重点检查：

- 普通问答只输出一次最终回复。
- 自定义工具仍能注册和调用。
- 上下文摘要不删除未配对的 ToolMessage。
- Checkpoint 回滚不破坏待审批状态。
- Heartbeat、任务队列和退出流程正常。

## 十三、Checkpoint 与兼容性

新增状态字段后，建议将默认 thread ID 从：

```text
local_geek_master_v4_single_agent
```

升级为：

```text
local_geek_master_v5_human_approval
```

原因：

1. 避免旧 checkpoint 缺少审批字段时产生难以复现的状态。
2. 防止历史中未配对工具消息进入新 Graph。
3. 保留旧会话数据用于回滚和问题排查。

不删除现有 `state.sqlite3`。如果确认 TypedDict 新字段对旧状态完全兼容，也应保留新 thread ID，
因为 Graph 节点拓扑已经变化，隔离旧执行位置更稳妥。

## 十四、异常与恢复策略

| 异常 | 处理 |
| --- | --- |
| CLI 在审批期间退出 | Checkpoint 保留中断，重启后重新显示 |
| 审批已过期 | 自动拒绝并恢复 Graph |
| 审批状态字段缺失 | fail closed，不执行 |
| 命令策略结果发生变化 | 拒绝旧审批，要求重新生成工具调用 |
| 审批后子进程执行失败 | 返回真实 ToolMessage，不重复请求同一审批 |
| 审计写入失败 | 不应自动放行；记录本地错误并保持命令未执行或明确报告 |
| SQLite checkpoint 异常 | 不执行高风险命令，输出引擎错误 |
| 多个高风险调用同批出现 | 全部不执行，要求拆分 |

审批流程发生异常时，回滚逻辑不能删除已经持久化的待审批状态后再默认继续执行。
需要单独区分“模型调用失败轮次”和“合法中断轮次”，合法 `interrupt` 不是异常。

## 十五、验收标准

功能只有同时满足以下条件才算完成：

1. `rm file.txt` 会显示明确审批请求，审批前文件仍存在。
2. `/reject <id>` 后文件仍存在，Agent 明确说明未执行。
3. `/approve <id>` 后只执行展示过的同一条规范化命令。
4. 修改命令、哈希、线程或调用 ID 后不能使用旧审批。
5. 重复批准同一 ID 不会再次执行。
6. `DENY` 命令永远没有批准路径。
7. 普通聊天中的“确认”不会授权高风险工具。
8. 中断前任何工具都没有产生副作用。
9. 进程重启后可以恢复待审批状态，过期审批不会执行。
10. 审计日志可以串联请求、决定和执行结果。
11. 完整自动化测试通过。
12. 使用真实 CLI 至少完成一次批准、拒绝、超时和重启恢复验收。

## 十六、回滚方案

如果审批功能上线后出现状态恢复或重复执行风险：

1. 将 Graph 临时切回当前 `agent -> tools` 拓扑。
2. 保留 `command_policy.py` 和公开 Shell 工具的 `REQUIRE_CONFIRM` 固定阻断。
3. 移除 CLI 的 `/approve` 路由，避免产生无法消费的 resume。
4. 将默认 thread ID 切回新的隔离版本，不复用可能停在审批节点的 thread。
5. 保留审计日志和 SQLite 文件用于分析，不直接删除。

回滚后的安全状态是“高风险命令全部阻断”，不能降级为“高风险命令直接执行”。

## 十七、后续扩展

第一版稳定后再按以下顺序扩展：

1. `write_office_file(mode="w")` 覆盖已存在文件前审批。
2. `delete_scheduled_task` 等业务层删除操作审批。
3. 可恢复删除 `trash_office_path`，降低永久删除的审批频率。
4. 审批中心或远程 UI。
5. 多个高风险调用的逐项审批，而不是批量批准。
6. 更细粒度影响预览，例如删除文件数量、覆盖目标和 Git 变更摘要。

后续工具必须复用统一审批协议，不能各自增加可由模型填写的确认布尔参数。
