# 流式输出失败根因分析

## 摘要

OmniClaw 多次尝试加入流式输出，每次都以严重的终端显示 bug 或内部信息泄露告终。这不是单一缺陷，而是 **五个互锁的架构冲突** 叠加作用的结果：修复其中任何一个，其余四个就会制造新的故障。本文深入分析每一个根因及其相互作用。

## 当前架构概要

### Agent 图中的 LLM 调用点

当前 Supervisor-Worker 架构中存在 **至少 3 个 LLM 调用点**：

| 调用点 | 位置 (`agent.py`) | 用途 | 是否用户可见 |
|--------|-------------------|------|-------------|
| Supervisor 路由 | `:542` `llm.invoke(supervisor_msgs)` | 输出路由 JSON 决定 coder/researcher/general | 否 |
| 上下文摘要 | `:474` `llm.invoke(summary_prompt)` | 压缩旧对话为摘要文本 | 否 |
| Worker agent | `:288` `llm_with_tools.ainvoke(msgs_for_llm)` | 实际执行任务、调用工具、生成回答 | **是** |

### 当前流式消费方式

`entry/main.py:196-200` 使用 `app.astream(stream_mode="updates")`，只在图节点完成后返回状态更新。Worker 内部的 `ainvoke()` 等待模型生成完整消息后才返回，因此用户只能看到 spinner。

目标切换为 `stream_mode=["updates", "messages"]` 并启用 `subgraphs=True`，使 Worker 子图内的模型调用能逐 token 输出。

---

## 根因 1：LangGraph `messages` 模式会泄露图中所有 LLM 调用

**本质**：`messages` 流模式为调试/可观测性设计，不是为终端用户展示设计。

### 问题

打开 `subgraphs=True` + `stream_mode="messages"` 后，以上 3 个 LLM 调用点产生的 **所有 token 都推送到入口层**：

- Supervisor 的路由 JSON：`{"next_worker": "general", "reason": "...", "instructions": "..."}`
- 上下文摘要的文本（从 `trim_context_messages` 触发）
- Worker 内部的工具调用 JSON
- Worker 的最终自然语言回答

### 为什么过滤失败

streaming plan 要求按 namespace 过滤。实际困难：

1. **LangGraph 子图事件的 namespace tuple 结构是版本敏感的**。`langgraph>=0.1.0` 的范围很宽，不同版本的 namespace 结构和 metadata 标签不同。
2. **同一个 Worker 内部的工具调用轮和最终回答轮共享 namespace**，无法仅用 namespace 区分。
3. **Supervisor 在顶层图（非子图）调用 LLM**，其 `messages` 事件的 `langgraph_node` 可能是 `supervisor` 或 `__start__` 等，与其他事件的区分逻辑需要明确的分支处理。
4. **不同 Provider 的 chunk metadata 格式不同**，过滤条件很容易出现边界情况。

### 实际表现

- 用户看到 Supervisor 内部路由 JSON 片段
- 上下文摘要文本混入回答
- 一次失败的 filter 过后换一种模型输出格式，filter 就被绕过

---

## 根因 2：prompt_toolkit 终端模型与逐 token 输出的本质冲突

**本质**：prompt_toolkit 是全屏 UI 框架，逐 token 流是行式输出——两者争夺终端控制权。

### 当前终端栈

```
patch_stdout() context manager (main.py:333)
├── spinner redraw loop: 每 80ms 调用 get_app().invalidate() (main.py:296-302)
├── PromptSession.prompt_async() (main.py:308)
└── bottom_toolbar 实时更新 (main.py:150-164)
```

### 三个竞争组件

| 组件 | 行为 | 与流式输出的冲突 |
|------|------|-----------------|
| `patch_stdout()` | 捕获 stdout，暂停 prompt UI，打印内容，恢复 UI | 缓冲无换行的输出，逐 token 写入可能直到换行才出现 |
| spinner redraw (80ms) | `get_app().invalidate()` 触发全终端重绘 | 正在流式输出的文本被擦除→重画→覆盖 |
| streaming token writer | `print(token, end="")` 逐字写入 | 被前两者反复打断和覆盖 |

### 已知后果（来自事故报告及 LEARNINGS.md）

- **LRN-20260609-004**：`patch_stdout()` 缓存无换行的 stdout 内容，逐 token 使用原生 `print(..., end="")` 时，文本直到换行才出现。prompt 重绘造成内容丢失，原始 ANSI 控制序列显示成 `?[0m`。
- **事故报告第 2 节**：「正常回答只显示句尾，例如'正常回复。'或'了。'」——终端重绘覆盖前面的 token。
- 建议的修复（`print_formatted_text(ANSI(...), end="", flush=True)`）只解决了输出通道问题，没有解决 spinner 重绘循环和 `patch_stdout` 的竞态。

### 根本矛盾

`patch_stdout` 的设计假设是「输出是成块的、一次性完成的」；spinner 的设计假设是「在等待期间持续重绘动画」；流式输出需要「持续写入而不被覆盖」。三者互斥。

---

## 根因 3：完整消息与流式 token 来自两个独立事件通道

**本质**：同一条 Worker 回答会从 `messages` 和 `updates` 两个独立通道各到达一次。

### 问题

```python
app.astream(inputs, stream_mode=["updates", "messages"], subgraphs=True)
```

- **`messages` 通道**：逐 token 到达（如果 Provider 真正支持流式）
- **`updates` 通道**：Worker 节点完成时，完整消息一次性到达

### 去重难题

streaming plan 提出了去重逻辑。实际实现时面临：

1. **部分 OpenAI 兼容代理不提供稳定消息 ID**（`chunk.id` 为 `None`），无法用 ID 去重。
2. **阿里云/智谱等代理的 chunk 格式不同**：有的返回真正的逐个 token，有的把完整消息塞进第一个 chunk。
3. **`chunk.content` 可能是字符串、内容块列表、或空字符串**，需要统一文本提取函数。
4. **去重太松** → 同一回答打印两次。**去重太严** → 某些情况下回答被完全跳过。

### Provider 兼容矩阵

| Provider | 真正流式 | chunk.id 稳定 | chunk.content 格式 |
|----------|---------|--------------|-------------------|
| OpenAI 原生 | ✅ | ✅ | string |
| Anthropic 原生 | ✅ | ✅ | content blocks |
| 阿里云 DashScope (OpenAI 兼容) | 不稳定 | 不稳定 | string / list |
| 智谱 GLM (OpenAI 兼容) | 不稳定 | 不稳定 | string |
| Ollama | ✅ | 取决于版本 | string |

---

## 根因 4：Worker 子图内部工具调用循环产生多层事件

**本质**：Worker 的 `agent → tools → agent → ...` 循环中，每次 LLM 重调用都产生新的 token 流。

### 事件时序

以 Coder 执行一个 python 脚本为例：

```
事件序列 (stream_mode=["updates", "messages"], subgraphs=True):

  1. [messages] Supervisor LLM 调用 → 路由 JSON token
  2. [updates]  supervisor 节点完成 → 路由决策
  
  3. [messages] Worker agent 第1次 LLM 调用 → "Let me run..." + tool_call token
  4. [updates]  coder agent 节点 → tool_call 消息
  5. [updates]  coder tools 节点 → ToolMessage
  
  6. [messages] Worker agent 第2次 LLM 调用 → 最终回答 token
  7. [updates]  coder agent 节点 → 完整最终回答
```

### 困难

1. **事件 3 中的 tool_call token 不应展示给用户**，但不同 Provider 以不同格式呈现 tool calls（OpenAI 的 `tool_call_chunks`、Anthropic 的 `content_block` 类型切换、其他兼容代理可能有不同行为）。
2. **事件 3 中 tool_call 之前的文本**（如 "Let me run this command to check..."）是过渡文本，不应该被展示，但 token 级别无法判断它是不是最终回答的前缀。
3. **事件 6 才是应该展示的最终回答**，但从 `messages` 事件的 metadata 无法直接区分「这是第 2 次 LLM 调用」和「这是第 1 次 LLM 调用」。

---

## 根因 5：流式失败时 checkpoint 污染难以恢复

**本质**：子图内部消息的写入和回滚与顶层图的消息管理不一致。

### 当前回滚逻辑 (`main.py:90-106`)

```python
snapshot = await app.aget_state(config)
removals = [
    RemoveMessage(id=message.id)
    for message in snapshot.values.get("messages", [])
    if message.id and message.id not in existing_message_ids
]
await app.aupdate_state(config, {"messages": removals, ...})
```

### 问题

1. 当使用 `subgraphs=True` 流式时，Worker 子图内部的 AIMessage 和 ToolMessage 已经写入 checkpoint。
2. 子图内部消息的 ID 在不同 LangGraph 版本中规则不同。
3. 部分删除中间消息后，Worker 子图的状态结构可能被破坏，导致下一次调用状态不一致。
4. 回滚通过 `aupdate_state` 更新的是**顶层 state**，子图内部的状态变化可能已经被编译进图的拓扑结构。

---

## 为什么每次尝试都「看起来很严重」？

### 级联效应

```
尝试 A: 加上 stream_mode="messages" → 根因1 爆发（Supervisor 内幕泄露到终端）
尝试 B: 加上 namespace 过滤      → 根因4 爆发（工具调用 token 泄露）+ 根因2（终端截断）
尝试 C: 修复终端输出方式          → 根因3 爆发（回答重复打印）+ 根因1 边界情况（摘要泄露）
尝试 D: 修复去重逻辑              → 根因5 爆发（流中断后 checkpoint 损坏）
```

此外，Docker 开发环境（事故报告中根因第 4 条）使得每次修改后容器可能仍运行旧代码，这进一步让每次调试尝试都变得不可预测。

### 根本矛盾

**LangGraph 的 `messages` 流模式是为可观测性/调试设计的，不是为终端用户展示设计的。** 它暴露图中**所有** LLM 调用。在 Supervisor-Worker 多级嵌套架构中，要将其降级为「只展示 Worker 的用户可见文本」，过滤复杂度需要：

- namespace 路由（区分顶层 vs 子图，区分不同 Worker）
- token 级别的 tool_call 检测（跨 5+ 种 Provider 格式）
- 跨 chunk 的文本累积与完整消息去重
- 区分内部文本（过渡、摘要、路由）与用户可见文本

同时，**prompt_toolkit 是全屏 UI 渲染框架，它的渲染循环与逐 token 流本质上是两个争夺屏幕控制权的竞态进程。**

这两个系统本就没有被设计成一起工作。每次尝试都是在强行缝合两个互相排斥的模型，所以新的 bug 总会出现在下一个层面。

---

## 可行的解决方向

不修改代码，仅从架构层面指出可能的解决路径：

### 方向 A：放弃 LangGraph `messages` 模式 → 在 Worker 层实现流式

核心思路：不在入口层订阅 `messages` 事件，而是在 Worker agent 内部将 `llm.ainvoke()` 替换为 `llm.astream()`，把流式 token 通过 `asyncio.Queue`（可以利用现有的 `bus.py` 消息总线）推送到入口层。

**优势**：
- 完全避开 Supervisor 和摘要的 token 泄露问题
- 不需要 namespace 过滤
- token 来源明确（只有 Worker agent 的输出）

**代价**：
- 需要在 `AgentState` 或独立通道中增加流式 token 传输
- Worker 的 `astream` 与 LangGraph 的图编译可能有交互问题
- 工具调用轮的 token 仍需处理

### 方向 B：放弃 prompt_toolkit 的 spinner 模型 → 改为纯流式终端

核心思路：将 spinner 改为在流式输出期间完全不重绘，或使用 `prompt_toolkit` 的 `run_in_terminal()` 来隔离流式输出区域。

**优势**：
- 解决终端控制权竞争

**代价**：
- 需要重新设计整个终端 UI 布局
- 工具调用提示、错误显示等都需要在新模型中重新实现

### 方向 C：使用 LangGraph 的 `astream_events()` API

LangGraph 提供了比 `astream()` 更细粒度的 `astream_events()` API，事件类型包括 `on_chat_model_stream` 等，自带 `tags` 和 `metadata` 用于过滤。

**优势**：
- 事件类型更丰富，过滤更精确
- 可能提供更稳定的跨版本接口

**代价**：
- API 稳定性不保证（LangGraph 仍在快速迭代）
- 底层仍需要处理同样的去重和终端竞争问题

### 方向 D：两步走——先在 Worker 外实现，再嵌入

核心思路：先脱离 LangGraph 的流式机制，单独验证「Worker LLM 的 token 能否完整、不重复地渲染到终端」。通过一个最小原型来处理 Provider 兼容和终端重绘问题，验证通过后再集成到完整的图机制中。

---

## 结论

OmniClaw 的流式输出不是「少写了几行代码」的问题，是两个设计目标相互排斥的系统（LangGraph 全图流式 × prompt_toolkit 全屏渲染）之间的架构冲突。每次尝试只暴露了冲突的一个层面，修复后冲突在下一个层面再次爆发。

最可能的成功路径是 **放弃 LangGraph 的全图 `messages` 流**，改为在 Worker 内部做流式，通过独立通道（消息总线）把 token 推到入口层，只展示 Worker 的用户可见文本。这样可以绕过根因 1、3、4，集中精力解决根因 2（终端竞争）和根因 5（异常恢复）。
