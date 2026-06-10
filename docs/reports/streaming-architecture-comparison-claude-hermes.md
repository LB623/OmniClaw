# Claude Code / Hermes 流式架构对比分析

## 问题

Claude Code 和 Hermes Agent 都能实现流畅的逐 token 流式输出，为什么 OmniClaw 做不到？

## 核心结论

本质区别在三个层面：**终端渲染模型**、**事件源复杂度**、**协议层设计**。Claude Code 和 Hermes 从第一天就用的是为流式渲染设计的架构；OmniClaw 继承了两样为**非流式场景**设计的东西，试图强行缝合。

---

## 1. 终端渲染模型：Ink (React Virtual DOM) vs prompt_toolkit (procedural)

### Claude Code / Hermes TUI：Ink (React for terminal)

```
token 到达 → React setState → Virtual DOM diff → 只重绘变化的部分
```

Ink 是 React 的终端渲染器，底层用 Yoga (CSS Flexbox) 布局 + ANSI escape codes。关键特性：

- **Virtual DOM reconciliation**：知道哪些字符变了、哪些没变，只发送最小 ANSI 差异
- **组件化**：`StreamingMarkdown`、`ToolTrail`、`Spinner` 各自独立更新
- **高频更新友好**：React Compiler 优化 re-render，即使每秒 60 帧也不会闪烁

### OmniClaw：prompt_toolkit (procedural)

```
token 到达 → print → patch_stdout 缓冲 → 暂停整个 prompt UI →
打印内容 → 恢复整个 prompt UI → 下次 spinner tick (80ms) → 
get_app().invalidate() → 全屏重绘 → 覆盖刚打印的内容
```

三个组件竞争终端控制权：

| 组件 | 行为 | 冲突 |
|------|------|------|
| `patch_stdout()` | 捕获 stdout，暂停 UI，打印，恢复 UI | 缓冲无换行的输出 |
| spinner redraw (80ms) | `get_app().invalidate()` 全屏重绘 | 覆盖正在输出的 token |
| streaming token writer | `print(token, end="")` 逐字写入 | 被前两者反复打断 |

**这就是 OmniClaw 事故报告中「正常回答只显示句尾」的直接原因**——token 已经生成了，但随后到来的 spinner 重绘把它覆盖了。

---

## 2. 事件源：单一 SSE vs LangGraph 多源事件图

### Claude Code / Hermes：单一 LLM 输出流

```
API SSE stream → 一条线 → 渲染到终端

只有 1 个 LLM 调用产生用户可见输出
不需要过滤——所有到达前端的 token 都应该显示
```

Claude Code 直接消费 Anthropic Messages API 的 SSE 原始事件。事件类型清晰：

- `content_block_delta` → 逐 token 文本
- `content_block_start` (tool_use) → 工具调用开始
- `content_block_stop` → 块结束，触发工具执行
- `message_delta` / `message_stop` → 流结束

**工具调用中检测**（mid-stream tool detection）：`content_block_stop` 到达时立即执行工具，**不等待 `message_stop`**。这是 Claude Code 感觉快的关键——模型还在生成后续内容，工具已经在执行。

### OmniClaw：LangGraph 多源事件图

```
LangGraph astream(["updates", "messages"], subgraphs=True)
→ 3 个不同 LLM 调用点的 token 全部混在一起

LLM 调用点：
├── Supervisor 路由 (agent.py:542)     → 路由 JSON，不可显示
├── 上下文摘要 (agent.py:474)          → 压缩文本，不可显示
└── Worker agent (agent.py:288)        → 部分可显示
    ├── 第1轮：工具调用参数            → 不可显示
    └── 第2轮：最终自然语言回答        → 需要显示
```

OmniClaw 必须从三个维度同时区分：

1. **namespace**：顶层图 (Supervisor) vs 子图 (Worker)
2. **node metadata**：`agent`、`tools`、`supervisor` 等节点标签
3. **content type**：路由指令、工具调用参数、过渡文本、最终回答

而且不同 Provider（Aliyun/DeepSeek/GLM/Anthropic）的 chunk 格式各不相同——这不是简单的 if/else，是跨格式的编译器级别过滤。

---

## 3. 协议层设计

### Claude Code

```
Anthropic SSE → 原始事件处理 → Ink React 组件
```

最简洁的方案——扁平事件流，消费者就是渲染器。没有中间层转换。

### Hermes TUI：JSON-RPC 2.0 分离架构

```
┌─────────────────────────┐   JSON-RPC 2.0    ┌───────────────────────┐
│  Node.js Frontend (Ink) │◄──── stdio ──────►│  Python Backend        │
│                         │                    │                       │
│  • StreamingMd          │  message.delta     │  • AIAgent            │
│  • StreamingAssistant   │  tool.start        │  • Gateway Server     │
│  • ToolTrail             │  tool.result       │  • ThreadPoolExecutor │
│  • LiveTodoPanel        │                    │                       │
└─────────────────────────┘                    └───────────────────────┘
```

核心设计原则：**Python 做 AI 逻辑，Node.js 做渲染。前端永远不需要过滤——后端只推送应该显示的内容。**

关键特性：

- `message.delta` → 逐 token 文本推送
- `tool.start` / `tool.result` → 工具执行状态追踪
- 慢操作（`session.resume`、`skills.manage`）放到 `ThreadPoolExecutor`，不阻塞 UI
- `print()` 重定向到 stderr，stdout 保持协议通道纯净
- `StreamingMd` 组件在**最后一个稳定的 markdown 块边界**处切分内容——只对 in-flight 尾部重新分词，避免每次 token 到达都全量重解析

### OmniClaw

```
LangGraph events → main.py 手动过滤 → raw ANSI print → patch_stdout → Terminal
                  └── 所有 token 都推送 ──┘  └── 自己判断哪些能显示 ──┘
```

后端（LangGraph）把图中**所有** LLM 调用的 token 都推给前端，前端自己去判断哪些能显示。这是根本的设计方向错误——`messages` 模式是为调试/可观测性设计的，不是为终端用户展示设计的。

---

## 对比总表

| 维度 | Claude Code | Hermes TUI | OmniClaw |
|------|-------------|------------|----------|
| **语言** | TypeScript | Node.js + Python | Python |
| **终端 UI** | Ink (React Virtual DOM) | Ink (React Virtual DOM) | prompt_toolkit (procedural) |
| **事件协议** | Anthropic SSE | 自研 JSON-RPC 2.0 | LangGraph `astream()` |
| **LLM 调用数** | 1 | 1 | 3+（Supervisor + 摘要 + Worker） |
| **是否需要 token 过滤** | 否 | 否（后端只推送可见 token） | **是（从 3 个源中手工过滤）** |
| **消息去重** | 不需要 | 不需要 | 需要（`updates` 和 `messages` 两个通道） |
| **终端重绘策略** | Virtual DOM diff | Virtual DOM diff | 全屏 `invalidate()` |
| **工具调用检测** | 流中检测（不等 message_stop） | 事件驱动 | 等节点完成后批量处理 |

---

## 对 OmniClaw 流式输出的启示

如果要实现流式输出，参考 Hermes 的分离模型是最可行的路径：

1. **放弃 LangGraph 的 `messages` 模式**——它不是为终端展示设计的
2. **在 Worker agent 内部做 `astream`**，通过消息总线（`bus.py`）只推送用户可见 token
3. **将流式 token 的消费和渲染与 prompt_toolkit 的 prompt 循环解耦**——参考 Hermes TUI 的 JSON-RPC 独立通道
4. **不要用 `patch_stdout` + `print` 做流式渲染**——要么换 Ink，要么在 prompt_toolkit 中使用 `run_in_terminal()` 隔离输出区域

核心原则：**让产生 token 的人负责判断什么是「用户可见的」，让渲染 token 的人负责「怎么展示」，两者之间用最简单的协议连接。** 不要把 LangGraph 的内部事件暴露出图边界。
