# 全链流式输出实施报告（2026-06-22）

## 目标

在不改变工具安全、Token Budget、Provider 配置和 SQLite state 格式的前提下，
将模型生成、Agent loop、运行时事件和 CLI 渲染接成一条真正的流式链路：

```text
Provider astream
  -> AIMessageChunk
  -> ManualAgentApp agent_stream
  -> AgentSession RuntimeEvent
  -> Rich Live transcript
```

## 实现

### 模型与 Agent

`omniclaw/core/agent.py` 的异步 Agent 路径使用 `BaseChatModel.astream()` 消费
模型 chunk。每个文本 chunk 立即写入当前 Agent step 的局部 stream writer，同时
使用 `AIMessageChunk.__add__()` 聚合完整消息。节点结束后，完整 `AIMessage` 继续进入：

- 工具调用识别和执行循环；
- JSONL 审计日志；
- SQLite 线程状态；
- 后续多轮上下文。

上下文摘要仍使用独立的 `ainvoke()`，不会进入用户可见事件流。工具调用参数仅参与
完整消息聚合，不作为文本 delta 输出。

### 手写运行时

`ManualAgentApp.astream()` 为每个 Agent step 创建独立 `asyncio.Queue` 和 stream
writer。局部队列具有以下性质：

- 不使用跨线程全局 token 队列；
- Agent step 结束后自动关闭；
- 取消 generator 时同时取消模型 task；
- 只有完整节点更新会触发 SQLite 持久化，半段输出不会污染状态。

### 运行时事件

`AgentSession` 新增以下事件：

| 事件 | 含义 |
| --- | --- |
| `MESSAGE_STARTED` | 当前模型文本段开始 |
| `MESSAGE_DELTA` | 用户可见文本增量 |
| `MESSAGE_RESET` | 丢弃当前未固化文本，例如协议恢复 |
| `MESSAGE_FINISHED` | 当前文本段完成 |

原有 `MESSAGE` 继续作为早期拒绝、定时提醒或非流式应用实现的完整消息回退。
如果已经收到 delta，节点完成时只发 `MESSAGE_FINISHED`，不会再次发送完整 `MESSAGE`。

工具链的可见顺序为：

```text
MESSAGE_STARTED / DELTA / FINISHED
-> TOOL_STARTED
-> TOOL_FINISHED
-> MESSAGE_STARTED / DELTA / FINISHED
```

### 协议恢复与异常

模型错误输出 DSML 或 `<tool_call>` 文本时，运行时先发 `MESSAGE_RESET`，再流式
生成恢复答案。恢复仍然失败时，第二次 reset 后输出固定错误说明。

模型已经输出部分文本后发生异常时，同样 reset 半段文本，并把持久化消息和 CLI
显示统一为 `引擎内部错误，请重试`，避免屏幕内容与会话状态不一致。

### CLI 渲染

旧实现同时运行 `patch_stdout()`、spinner 全屏重绘和逐 token 写入，曾导致文本覆盖、
只显示句尾和 ANSI 控制字符异常。

新实现使用 `prompt_toolkit.application.in_terminal()` 暂停输入区，再由 `Rich Live`
独占当前回答区域。`_StreamingTurnView` 按事件保存消息块、工具块和错误块，最终输出是
一份持久 transcript，而不是重复打印完整回答。

## 兼容与边界

- LangChain Provider 原生实现 `astream()` 时逐 chunk 输出。
- 只实现非流式调用的 `BaseChatModel` 由 LangChain 默认 `astream()` 回退为单个 chunk。
- CLI 只显示 `chunk.content` 中的文本块，不显示 tool call arguments。
- 同一模型轮在工具调用前生成的普通文本会作为执行过程说明显示；这是全链可见语义。
- `/cancel` 和异常回滚继续由 `AgentSession` 管理；Rich 独占输出区域时使用 `Ctrl+C`
  只取消当前 turn，结束后恢复原 SIGINT 处理；未完成 Agent step 不持久化。

## 验证

确定性测试覆盖：

1. 模型 chunk 在完整节点更新之前到达；
2. 多个 delta 正确聚合；
3. 流式回答不再由完整 `MESSAGE` 重复输出；
4. 工具前文本、工具事件和最终回答顺序正确；
5. 协议恢复 reset；
6. 半段流异常 reset；
7. 多工具状态按名称匹配；
8. 取消与回滚保持有效；
9. Markdown 链接不产生 OSC 8 控制序列。

全量回归结果：

```text
260 passed in 1.46s
```

真实 API 最小端到端验证使用当前默认配置
`deepseek/deepseek-v4-flash`，结果如下：

```text
首个 MESSAGE_DELTA：4.549s
delta 数量：6
流式累计字符：9
最终消息与流式累计文本一致：是
重复完整 MESSAGE：否
最终事件为 TURN_FINISHED：是
```

确定性测试覆盖全部已注册 Provider 的公共 LangChain 接口，但真实 API 只验证了当前
DeepSeek 配置，不代表每个第三方 OpenAI-compatible 服务都提供相同的 token 粒度。
真实首 token 延迟仍由所选 Provider、模型和网络决定。
