# OmniClaw 流式输出实施计划与风险

## 背景

OmniClaw 当前在 `entry/main.py` 中通过：

```python
app.astream(inputs, config=config, stream_mode="updates")
```

消费 LangGraph 事件。

`updates` 模式只会在图节点完成后返回状态更新。Worker 内部的模型调用虽然使用异步
`ainvoke()`，但仍需等待模型生成完整消息后才会返回，因此用户在回答生成期间只能看到
spinner，无法看到逐 token 输出。

当前运行环境中的 LangGraph `1.0.2` 支持同时订阅 `updates` 和 `messages`：

- `updates`：保留节点状态、路由结果和工具调用提示。
- `messages`：接收模型逐 token 输出及对应元数据。

## 目标

1. Worker 生成最终自然语言回答时，首个 token 到达后立即显示。
2. 保留现有 Supervisor 路由、工具调用提示、spinner 和 checkpoint 行为。
3. 不显示 Supervisor 路由 JSON、上下文摘要或其他内部模型输出。
4. 不重复打印已经流式显示过的完整回答。
5. 模型或兼容 API 不支持流式输出时，仍能显示完整回答。
6. 网络或模型调用异常时，终端保持可读，并给出明确错误。

## 非目标

1. 不修改 Supervisor-Worker 架构。
2. 不修改 Agent 状态结构或 SQLite checkpoint。
3. 不更换模型 Provider、模型名称或 API 配置。
4. 不修改工具执行逻辑和危险命令安全策略。
5. 不在第一版实现 Web UI、SSE 或 WebSocket 输出。
6. 不流式显示模型内部推理内容。

## 实施方案

### 1. 同时订阅两类 LangGraph 事件

将 REPL 的图事件订阅调整为：

```python
app.astream(
    inputs,
    config=config,
    stream_mode=["updates", "messages"],
    subgraphs=True,
)
```

开启 `subgraphs=True` 是因为实际回答由 `coder`、`researcher`、`general` Worker
子图中的模型产生。顶层图默认不会完整暴露子图内部事件。

多模式加子图输出的事件结构与当前单一 `updates` 模式不同，因此入口层需要先对事件进行
解包，再分别处理 `updates` 和 `messages`。

### 2. 保留现有 `updates` 处理

`updates` 继续负责：

- Supervisor 路由状态。
- Worker 工具调用提示。
- 工具节点完成状态。
- 不支持流式模型的完整消息回退。

现有业务状态、图节点和 Worker 调用方式保持不变，避免为了终端展示改动 Agent 核心逻辑。

### 3. 过滤可见 token

`messages` 模式会捕获图中所有 LLM 调用，不能无条件打印。入口层必须结合子图 namespace
和事件 metadata，只允许满足以下条件的 token：

1. 事件来自 `coder`、`researcher` 或 `general` Worker。
2. 事件来自 Worker 的 `agent` 节点，而不是 Supervisor 或上下文摘要调用。
3. token 包含用户可见文本。
4. token 不属于工具调用参数、函数调用块或模型内部推理字段。
5. token 内容不是 `[Supervisor ...]` 路由消息。

禁止显示：

- Supervisor 路由 JSON。
- `[Supervisor → worker]` 内部路由消息。
- 上下文压缩摘要。
- 工具名、工具参数的 token 片段。
- `reasoning_content` 或其他内部推理字段。

### 4. 终端输出状态

每轮请求维护局部状态，例如：

- `stream_started`：是否已经输出首个可见 token。
- `streamed_text`：本轮已经输出的文本，用于回退和去重。
- `streamed_message_ids`：如果 Provider 提供稳定消息 ID，用于事件去重。
- `pending_tool_call`：当前模型轮次是否正在生成工具调用。

首个可见 token 到达时：

1. 停止 spinner。
2. 输出回答前缀 `❯`。
3. 逐 token 写入终端并立即 flush。

流式结束时：

1. 补齐 ANSI reset。
2. 保证结尾存在换行。
3. 清理本轮流式状态。

### 5. 工具调用与最终回答区分

Worker 可能经历以下循环：

```text
模型决定调用工具
→ 工具执行
→ 模型读取工具结果
→ 模型生成最终回答
```

第一轮模型输出可能只有工具调用，也可能包含不应直接展示的过渡文本。因此：

- 检测到 tool-call chunk 时，不把该轮标记为用户最终回答。
- 工具调用仍由 `updates` 显示现有 Tool Call 提示。
- 工具完成后的 Worker 文本轮才作为主要流式回答。
- 如果 Provider 在工具调用前输出少量普通文本，需要避免与最终回答拼接成错误内容。

### 6. 完整消息回退与防重复

收到 Worker 的完整 `updates` 消息时：

- 本轮没有输出过可见 token：按当前逻辑打印完整消息。
- 本轮已流式输出，并且完整消息与累计流式文本一致：不再打印。
- 本轮只输出了部分文本后发生流中断：根据异常类型保留已有文本并提示中断，不静默重复整段。
- Provider 只返回单个完整 chunk：该 chunk仍按流式路径打印一次。

去重不能只依赖消息 ID，因为部分 OpenAI 兼容 Provider 不提供稳定 ID。实现时应同时参考：

- 是否已开始流式输出。
- 累计文本与完整消息的规范化比较。
- 当前 Worker 和当前模型轮次。

### 7. 兼容不同内容格式

不同 Provider 的 `chunk.content` 可能是：

- 普通字符串。
- 内容块列表。
- 空字符串。
- 只包含工具调用或附加字段的 chunk。

入口层应使用一个小型文本提取函数统一处理，未知内容块应忽略或进入完整消息回退，不能把
Python 对象表示直接打印到终端。

## 计划改动范围

### `entry/main.py`

- 调整 `app.astream()` 的订阅模式。
- 增加多模式与子图事件解包。
- 增加 Worker token 过滤。
- 增加流式终端渲染状态。
- 增加完整消息回退与防重复处理。
- 保留现有 spinner、路由和工具调用输出。

### 测试文件

优先新增独立测试文件，例如：

```text
tests/test_entry/test_streaming_output.py
```

如果当前测试目录结构不适合，再将少量测试放入最接近 REPL 入口行为的现有测试文件。

测试应通过构造事件验证渲染逻辑，不调用真实模型 API。

## 测试计划

### 单元测试

1. Worker 普通文本 chunk 可以按顺序输出。
2. Supervisor token 不会显示。
3. 上下文摘要 token 不会显示。
4. 工具调用 chunk 不会被当作自然语言回答。
5. 工具执行后的最终 Worker 回答可以流式显示。
6. 已流式显示的回答不会被完整 `updates` 消息重复打印。
7. 没有 `messages` token 时，完整消息回退正常。
8. 字符串和内容块列表都能正确提取文本。
9. 空 chunk 和未知内容块不会产生异常。
10. 流式异常后终端会换行并显示错误。

### 回归测试

运行现有测试集，重点确认：

- Supervisor 路由没有变化。
- Worker 工具循环没有变化。
- 危险命令拒绝逻辑没有变化。
- checkpoint 对话恢复没有变化。
- 普通无工具回答只显示一次。

### 手工验收

至少验证以下场景：

1. 简单问答：首个 token 明显早于完整回答出现。
2. 长回答：文本持续输出，不长时间停留在 spinner。
3. 工具调用：先显示 Tool Call，完成后流式显示最终结论。
4. 安全拒绝：拒绝文本只显示一次。
5. Provider 异常：已输出内容保留，错误提示不与正文粘连。
6. 连续多轮：上一轮状态不会污染下一轮。

## 风险矩阵

| 风险 | 等级 | 影响 | 控制措施 |
|------|------|------|----------|
| 流式 token 与完整消息重复显示 | 中 | 同一回答打印两次 | 每轮维护流式状态，完整消息进入去重判断 |
| Supervisor 或摘要内容泄露 | 中 | 暴露内部路由、提示或上下文摘要 | 同时按 namespace、节点 metadata 和内容类型过滤 |
| 工具调用轮被误认为最终回答 | 中 | 输出不完整或混入过渡文本 | 识别 tool-call chunk，仅展示工具后的最终文本轮 |
| 不同 Provider 的 chunk 格式不一致 | 中低 | 丢字、对象被错误打印或抛异常 | 统一文本提取函数，保留完整消息回退 |
| OpenAI 兼容 API 不支持真正流式 | 中低 | 仍需等待完整回答 | 自动使用 `updates` 完整消息回退 |
| `prompt_toolkit` 与逐 token 输出冲突 | 低 | toolbar、颜色或光标错位 | 首 token 前停止 spinner，统一前缀、reset 和换行 |
| 网络中断导致半段回答 | 低 | 用户只看到部分内容 | 保留已输出文本并追加明确中断提示 |
| 子图事件结构随 LangGraph 版本变化 | 中低 | 事件解包失效 | 将解包集中在辅助函数并用构造事件测试覆盖 |
| 流式状态跨轮残留 | 低 | 下一轮前缀、去重或换行异常 | 状态限定在单次队列任务内，并在 `finally` 清理 |
| 现有未提交代码改动发生冲突 | 中低 | 合并时覆盖用户工作 | 第一版仅修改入口与新增测试，不回退其他文件 |

## 风险边界

该改动整体属于中低风险，原因是主要改动位于 REPL 展示层，不改变图状态、模型决策和工具
执行。但输出过滤必须严格：LangGraph 的 `messages` 模式会捕获图内多个 LLM 调用，如果
只按“存在文本”判断，会产生内部信息泄露和重复输出。

实现时最重要的三个约束是：

1. 只显示 Worker 用户可见文本。
2. 工具调用中间轮与最终回答必须区分。
3. 流式结果和完整消息必须保证只显示一次。

## 回退方案

如果上线后出现 Provider 兼容或终端显示问题，可以将 `entry/main.py` 恢复为仅消费：

```python
stream_mode="updates"
```

由于计划不修改 Agent 状态、Worker 图和 checkpoint，回退只涉及入口展示逻辑，不需要迁移
数据或调整 `.env`。

## 验收标准

满足以下条件后视为完成：

1. 简单长回答可以逐 token 显示。
2. 首 token 到达后 spinner 停止。
3. 工具调用后的最终回答可以流式显示。
4. Supervisor、摘要和工具参数不出现在用户终端。
5. 每轮最终回答只显示一次。
6. 不支持流式的模型仍能输出完整回答。
7. 现有测试通过，新增流式测试通过。
8. Git 差异不包含计划范围外的文件改动。
