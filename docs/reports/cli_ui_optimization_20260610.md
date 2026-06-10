# OmniClaw CLI 界面优化记录 (2026-06-10)

## 概述
本次优化主要针对 OmniClaw 的主终端界面（`entry/main.py`）以及日志监控面板（`entry/monitor.py`）进行了深度的 UX/UI 体验升级，旨在打造一个更具现代感、无干扰且支持 Markdown 渲染的高级极客工作台。

## 核心改动

### 1. 监控面板 (Monitor) 升级为 Live Dashboard
**文件**: `entry/monitor.py`
- **重构渲染引擎**: 将原本单纯使用 `print()` 无限滚动的日志输出，重构为基于 `Rich.Layout` 和 `Rich.Live` 的多面板静态仪表盘。
  - **Event Stream (左侧)**: 滚动显示最近 50 条核心事件流。
  - **Active Intention (右上)**: 独立提取当前正在执行的 Tool Call 及其 JSON 参数，避免混杂在日志堆中。
  - **Environment (右下)**: 显示最新的工具执行结果或系统级底层状态。
- **修复历史预加载**: 使用 `f.readlines()` 和指针复位修复了 Python `tail -f` 实现中因迭代器 read-ahead buffer 导致文件 EOF 无法实时刷新新日志的 Bug。
- **动态 Thread 匹配**: 修复了硬编码的日志文件名，改为与 `main.py` 同步通过 `OMNICLAW_THREAD_ID` 环境变量读取正确的 `.jsonl` 日志文件。
- **补全消息捕捉**: 添加了对 `ai_message` 事件的捕获，使得大模型的日常回复也能在面板左侧事件流中体现。

### 2. Markdown 深度渲染与语法高亮
**文件**: `entry/main.py`
- 引入了 `Rich` 库的 `Markdown` 组件，替代原本单纯靠 `\n` 和空格实现的平铺排版格式。
- **解决渲染引擎冲突**: 通过 `Console(force_terminal=True, color_system="truecolor").capture()` 在内存中截获带有 ANSI 颜色代码的 Markdown 字符串，再由 `prompt_toolkit` 原生解析 ANSI 输出。成功在不破坏终端下沉输入栏（Bottom Toolbar）的前提下，实现了**表格渲染**、**代码块语法高亮**和**加粗/列表排版**。

### 3. 沉浸式工具动画 (折叠 Tool Call)
**文件**: `entry/main.py`
- 移除了原本工具被调用时刷屏的突兀大字提示 `● Tool Call: xxx`。
- **重构逻辑**: 工具触发时，仅依赖底部的 Spinner 动画 (`Executing Tool: xxx...`) 提供执行反馈；工具执行完毕时（Node 结束），主屏幕才会输出一行极简的灰色记录 `[✓] 🔧 完成调用: xxx`。
- **成效**: 大幅缩减了连续工具调用对终端屏幕空间的霸占，将读者的视觉焦点归还给核心对话流。

### 4. 增强型多行输入框 (Multiline Input)
**文件**: `entry/main.py`
- 为 `prompt_toolkit` 输入会话开启了 `multiline=True`。
- **自定义键位映射 (KeyBindings)**: 
  - `Enter` (`Return`): 直接提交当前输入发送。
  - `Esc` + `Enter` (或终端自带的 `Alt/Option+Enter`): 在输入框内部手动换行。
- **智能粘贴**: 支持直接从剪贴板粘贴携带多行回车的长篇报错日志或代码段，`prompt_toolkit` Bracketed Paste 机制会自动吸收，不再会因遇到 `\n` 导致文本被阶段性意外发送。
- 气泡渲染补全: 优化了终端气泡渲染算法，确保多行输入内容的每一行都平滑包裹在深灰色气泡背景中，维持统一的聊天 UI 风格。

### 5. 极简终端色彩体系重构 (Minimalist Color Palette)
**文件**: `entry/main.py`, `entry/cli.py`, `omniclaw/core/agent.py`
- **消除高饱和霓虹色**: 将原有的赛博朋克风（亮紫色+高亮青色）全面清洗，重构为由“纯白、银灰与苹果强调蓝”主导的现代极客风格。
- **启动画面克制改造**: 
  - 去除了冗余的每日提示语（Quotes）与花哨的加载前缀。
  - 动态读取并展示当前的配置状态（如 `Active Model: other / deepseek-v4-flash`）。
  - 巨大的 ASCII Logo 转化为纯白配色，强化视觉冲击。
- **配置向导同步 (`omniclaw config`)**:
  - `questionary` 交互问卷移除了紫青色，改用 `Apple Accent Blue` (#5ac8fa) 作为选择态与指针高亮色。
  - 补充了目前最新的主流模型厂商选项：DeepSeek, MiniMax, Moonshot (月之暗面), SiliconFlow (硅基流动)。
- **全局状态提示降噪**:
  - 后台事件流（如 `● 正在更新上下文记忆...`）被置为暗灰色，彻底剥离对核心问答流的视觉干扰。
  - 底部加载状态（Spinner）移除了不必要的外星人图标，并将计时器与文本配色与极简方案对齐。
