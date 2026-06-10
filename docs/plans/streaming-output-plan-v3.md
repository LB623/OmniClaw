# OmniClaw 流式输出方案 v3 — 绕过 prompt_toolkit

**日期**：2026-06-10
**背景**：[v2 方案](streaming-output-plan-v2.md)（agent 内部 astream + asyncio.Queue + prompt_toolkit 渲染）已验证后端通道可行，但终端渲染层被 `patch_stdout` 阻断。
**相关分析**：[流式输出根因分析](../reports/streaming-output-root-cause-analysis.md)

## 已验证的结论

**`patch_stdout` 和逐 token 流式输出本质互斥。** v2 方案试过三种渲染方式：

| 方式 | 表现 | 原因 |
|------|------|------|
| `print_formatted_text(ANSI(token), end="", flush=True)` | 前面 token 被覆盖，只剩尾部 | 每次 flush 触发 PT UI 暂停/恢复周期，早到的 token 被后续重绘覆盖 |
| `print_formatted_text(ANSI("\r\033[K" + buffer), end="", flush=True)` | 堆叠重复，每次输出一行 | `patch_stdout` 不支持 `\r`，每个 `flush` 被当作新行追加 |
| `os.write(1, ...)` | **未实测即被回滚** | 绕过了 `patch_stdout`，理论上 `\r\033[K` 可由终端原生处理 |

**后端通道已验证**：`stream_token_queue` + `astream` 聚合 + `ainvoke` 回退均正常，19 tokens 在 50ms 内全部到达。

## 三个可选方向

### 方案 A：`os.write(1, ...)` 直写终端 fd（5 分钟，优先试）

在 v2 后端基础上，渲染层完全不经过 prompt_toolkit：

```python
# consume_streaming_tokens 中
buffer += event["content"]
line = f"\r\033[K  \033[38;5;141m❯\033[0m \033[38;5;250m{buffer}\033[0m"
os.write(1, line.encode("utf-8"))
# on done: os.write(1, b"\n")
```

**原理**：`patch_stdout` 替换了 `sys.stdout` 对象，但 fd 1 仍然指向真实终端。`os.write(1, ...)` 是系统调用，完全绕过 Python 层的 stdout 包装，终端直接接收 ANSI 控制序列。

**优势**：
- 改动最小：后端代码不变（`agent_node` async + `stream_token_queue` 保持），只改渲染层
- 终端原生 `\r` 行为，不受 PT 干扰

**风险**：
- prompt_toolkit UI 重绘（如 `get_app().invalidate()`）可能擦除 `os.write` 的内容
- 但首 token 到达后 spinner 已停，`invalidate()` 不会主动触发
- 多行响应时 `\r\033[K` 仅更新最后一行，前面行不变（可接受）

### 方案 B：Rich Live + asyncio 输入（2-3 小时）

放弃 prompt_toolkit，用 Rich 做终端渲染：

```python
from rich.console import Console
from rich.live import Live
from rich.text import Text
import asyncio

console = Console()

async def main():
    with Live(Text(""), console=console, refresh_per_second=20) as live:
        # 后台异步消费 stream_token_queue
        async def consume():
            buffer = ""
            async for event in stream_token_queue:
                if event["type"] == "token":
                    buffer += event["content"]
                    live.update(Text(f"  ❯ {buffer}", style="dim"))
                elif event["type"] == "done":
                    break

        # 输入用 asyncio.to_thread (input 是阻塞的)
        while True:
            user_input = await asyncio.to_thread(input, "  ❯ ")
            # 提交到 agent_worker...
```

**优势**：
- Rich 的 `Live` 组件原生支持区域刷新，无 PT 竞态
- 无需 `patch_stdout`，无 `os.write` hack
- 终端输出更美观（Rich 的颜色/样式系统）

**代价**：
- 丢失 prompt_toolkit 的历史记录（↑↓ 浏览）、自动补全、快捷键
- 需要重新处理 Ctrl+C、异常恢复等边界情况
- 整体 REPL 体验降级

### 方案 C：Textual（太重，不推荐）

Textual 是 Rich 作者的终端 UI 框架，类似 React/Ink 的组件化模型，天然支持流式更新。但要重写整个 REPL 界面，对 OmniClaw 来说过度。

## 推荐路径

**先试方案 A**（5 分钟，`os.write(1, ...)` 一行改动）。如果终端表现正常，直接上线。不成就走方案 B（Rich Live），投入 2-3 小时重写 REPL 渲染层。

两个方案都不动 Agent 核心逻辑（`agent.py` 的 `astream` + `stream_token_queue` 已验证通过）。
