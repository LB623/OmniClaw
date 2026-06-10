# OmniClaw 框架完善计划

## Context

上轮代码审查识别了 10 个框架层面的改进点。本轮聚焦其中 5 个高/中优先级、改动可控的项目，核心目标是 **流式输出**，与刚刚完成的 CLI UI 优化直接衔接。

## 实施范围（本轮 5 项）

### 1. 流式输出 (P0 - 体验提升最大)

**问题**：`agent.py:367` 使用 `llm_with_tools.invoke()` 同步阻塞，用户必须等完整生成才能看到回复。

**方案**：将 main.py 的 stream 模式从 `astream(stream_mode="updates")` 切换为 `astream_events(version="v2")`，直接捕获 `on_chat_model_stream` 事件实现 token 级流式输出。

**修改文件**：

- `entry/main.py`：重写 `agent_worker` 中的事件循环
  - `app.astream()` → `app.astream_events(version="v2")`
  - 监听 `on_chat_model_stream` → 累积 token → 实时 Rich Markdown 渲染
  - 监听 `on_tool_start` / `on_tool_end` → 更新 Spinner 状态
  - 去重逻辑从 `shown_message_ids` 改为基于 run_id 的 tracking

- `omniclaw/core/agent.py`：`agent_node` 改为 `async`
  - `llm_with_tools.invoke()` → `llm_with_tools.ainvoke()`（astream_events 内部处理流式）
  - 摘要部分已用 `llm.invoke()`，保持异步一致性改为 `llm.ainvoke()`

**关键技术细节**：
- `astream_events` 对 tool_calls 是逐步累积的（每个 chunk 可能只包含 tool_call 片段），需要判断完整 tool_call 后才转发给 ToolNode
- AI 文本回复同样逐步累积，需要用 Rich `Live` 或增量 Markdown 渲染
- 需要处理 run_id 来区分不同轮次的 stream 事件

### 2. Provider URL 映射补全 (P1 - 4 行改动)

**问题**：`cli.py` 新增的 deepseek/minimax/moonshot/siliconflow 在 `provider.py` 的 `COMPATIBLE_BASE_URLS` 中缺失，依赖用户手动配置 `OPENAI_API_BASE`。

**方案**：在 `COMPATIBLE_BASE_URLS` 字典中补齐 4 个 provider 的默认 base_url。

**修改文件**：
- `omniclaw/core/provider.py`：在 `COMPATIBLE_BASE_URLS` 添加：
  ```python
  "deepseek": "https://api.deepseek.com/v1",
  "moonshot": "https://api.moonshot.cn/v1",
  "siliconflow": "https://api.siliconflow.cn/v1",
  "minimax": "https://api.minimax.chat/v1",
  ```

### 3. 工具错误结构化 (P1 - 提升 Agent 决策质量)

**问题**：所有工具错误以纯字符串返回，Agent 无法可靠区分"权限拒绝"、"文件不存在"、"超时"等不同失败类型。

**方案**：在 `tools/base.py` 定义 `ToolResult` 模型，改造 sandbox 工具在异常路径返回结构化结果。不对成功路径的返回值做大改，保持向后兼容。

**修改文件**：
- `omniclaw/core/tools/base.py`：新增 `ToolResult` Pydantic 模型
- `omniclaw/core/tools/sandbox_tools.py`：异常路径返回 `ToolResult` 序列化字符串
- `omniclaw/core/tools/builtins.py`：`schedule_task`、`delete_scheduled_task` 等异常路径同步改造

**ToolResult 设计**：
```python
class ToolResult(BaseModel):
    success: bool
    error_type: Literal["permission", "not_found", "timeout", "validation", "execution_error"] | None = None
    content: str
```

### 4. 摘要模型分离 (P1 - 节省主模型 Token)

**问题**：`agent.py:319` 上下文摘要使用主 LLM，摘要是简单的文本融合任务，无需消耗主力模型。

**方案**：在 `create_agent_app` 中新增 `summary_model_name` 参数（默认 `"gpt-4o-mini"`），用独立的小模型做摘要。

**修改文件**：
- `omniclaw/core/agent.py`：`create_agent_app` 签名新增 `summary_model_name`，摘要调用使用独立模型
- `entry/main.py`：透传 `summary_model_name` 参数

### 5. OmniClawBaseTool 清理 (P2 - 消除死代码)

**问题**：`tools/base.py` 定义了 `OmniClawBaseTool` 抽象类但无任何工具使用。两条路：推广或删除。

**方案**：删除 `OmniClawBaseTool`，保留 `omniclaw_tool = tool` 别名。当前所有工具都用 `@omniclaw_tool` 装饰器，基类无实际价值，保留只会误导贡献者。

**修改文件**：
- `omniclaw/core/tools/base.py`：删除 `OmniClawBaseTool` 类定义，保留 `omniclaw_tool`

## 不改的内容（留到后续）

- 工具执行取消（需要 asyncio 信号机制，与流式输出耦合度高）
- 高风险命令审批流程（需要 LangGraph interrupt + UI 交互，设计面大）
- 大内容引用模式（依赖工具结构化改造完成后推进）
- 集成测试补充（流式输出稳定后再写）
- Agent 异常重试

## 验证方式

1. `python -m entry.main` 启动，发送一条需要工具调用的请求，确认：
   - AI 文本回复逐 token 出现（不再等完整结果）
   - 工具执行时 Spinner 动态提示正确
   - 最终 Markdown 渲染正常
2. `python -m entry.cli config` 进入配置向导：
   - 选择 deepseek/minimax/moonshot/siliconflow → 确认启动后模型正常调用
3. 发送一条触发沙盒权限拒绝的指令 → 确认错误信息包含 `error_type`
4. 长对话超过 12 轮触发上下文压缩 → 确认摘要功能正常
5. 运行现有测试 `pytest tests/ -v` → 全部通过
