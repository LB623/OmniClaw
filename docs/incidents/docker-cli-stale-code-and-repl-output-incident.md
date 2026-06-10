# Docker 旧代码与 REPL 输出异常复盘

## 摘要

2026 年 6 月 9 日，Docker 环境中的 OmniClaw 出现多类用户可见异常：

- 输入“你好”时返回固定兜底文案：
  `抱歉，我暂时无法处理这个请求，请稍后再试。`
- 正常回答只显示句尾，例如“正常回复。”或“了。”。
- 时间查询虽然调用工具成功，但终端显示内容不完整。
- 修改宿主机源码后重新运行容器，行为仍像旧版本。

故障不是单一缺陷造成的，而是 Supervisor 降级策略、终端输出方式、
持久会话状态和 Docker 开发入口共同作用的结果。处理中还遇到 MiMo
兼容 API 的瞬时 TLS/连接异常，但该外部故障不是固定兜底文案的根因。

## 影响

- 简单问候和追问可能被误判为系统无法处理。
- 模型已经生成的完整回答可能被终端重绘覆盖，只留下部分文本。
- 开发者以为容器正在运行最新源码，实际 CLI 仍从 site-packages 加载旧 wheel。
- 失败请求可能在 LangGraph checkpoint 中留下孤立消息，影响后续路由。
- 单元测试和事件级探测通过，但真实 Docker CLI 仍可能失败。

## 时间线

### 19:41 左右：用户报告严重异常

用户连续输入“你好”“为什么”“？？？”时，分别出现固定兜底文案、
与上下文无关的时间回复和残缺文本。

### 初步诊断

审计日志显示 Supervisor 多次记录：

```text
Supervisor routed to FINISH: 无法解析输出，安全回退
```

代码中的解析失败分支会直接生成固定文案，因此简单对话在模型未返回
严格 JSON 时被错误终止。

### 真实事件流探测

使用当前 `.env` 配置的真实 MiMo API 和完整 Agent 图捕获事件后确认：

- Supervisor 在最小提示下可以返回合法 JSON。
- General Worker 的 token 内容完整。
- 工具调用 `get_current_time` 正常执行。
- Prompt Toolkit 输入框重绘会覆盖正在输出的 token。

### Docker 入口根因确认

虽然 Compose 已将 `entry/` 和 `omniclaw/` 挂载到 `/app`，但服务默认
执行镜像构建时安装的 `omniclaw` console script。该入口优先从
site-packages 加载旧 wheel，因此真实 CLI 一直运行旧代码。

通过检查模块路径确认差异：

```text
/app/entry/main.py
/app/omniclaw/core/agent.py
```

在修正 Compose 入口前，`python -c` 探测会加载挂载源码，而 console
script 仍可能加载旧 wheel。这造成了“探测代码已更新、真实 CLI 未更新”的
误判。

### 最终验证

修正入口并恢复 API 连通后，真实 Docker CLI 成功返回：

```text
❯ 完整测试通过
❯ 现在是 2026年6月9日 晚上8点05分42秒（星期二）。
```

完整测试套件最终结果：

```text
141 passed
```

## 根因分析

### 1. Supervisor 解析失败产生假错误

Supervisor 依赖模型返回严格 JSON。旧逻辑在 JSON 解析失败且文本中没有
Worker 名称时，直接选择 `FINISH` 并输出固定错误文案。

这不是 API 请求失败，而是路由响应格式不稳定时的不合理降级策略。

### 2. Prompt Toolkit 重绘覆盖回答

CLI 同时运行 `prompt_async()`、spinner 重绘和流式 token 输出。
`patch_stdout()` 会在每次底层 write 后恢复输入框，导致回答文本被多次
擦除和重画。用户最终只能看到回答的一部分。

### 3. 固定 thread 的 checkpoint 已被污染

旧 thread `local_geek_master` 中存在：

- 连续的孤立 `HumanMessage`
- 旧版 Supervisor 路由消息
- 固定 fallback 回复

失败调用会先写入用户消息，再在模型异常时退出。若不回滚本轮新增消息，
后续请求会继承不完整状态。

### 4. Docker console script 加载旧 wheel

源码 bind mount 只保证文件存在于 `/app`，不保证 Python console script
优先加载这些文件。镜像中的 `/usr/local/bin/omniclaw` 由安装后的包生成，
可能从 site-packages 导入构建时源码。

这是本次最关键的开发环境问题，也是前几次修改看似无效的主要原因。

### 5. 外部 API 存在瞬时连接异常

完整图探测期间出现：

```text
SSL: UNEXPECTED_EOF_WHILE_READING
openai.APIConnectionError: Connection error.
```

MiMo API 后续恢复，最小真实调用返回 `API正常`。该问题需要重试和状态回滚，
但不能用固定业务兜底文案伪装成正常模型回复。

## 修复内容

### Supervisor 路由

- 将 `_parse_supervisor_response()` 提升为可测试函数。
- 支持字符串和 OpenAI-compatible 内容块。
- JSON 无法解析时，根据最新用户输入确定性选择：
  - `coder`
  - `researcher`
  - `general`
- 简单对话默认派发给 `general`，不再生成固定假错误。

### 上下文和 checkpoint

- 将上下文压缩阈值从 40 轮提前到 12 轮，保留最近 6 轮。
- 摘要 API 失败时使用本地确定性摘要，避免当前请求被阻断。
- API 调用失败后移除本轮新增 checkpoint 消息。
- 默认 thread 升级为 `local_geek_master_v3`，隔离旧损坏状态。

### 终端输出

- 一轮输入提交后等待当前回答结束，再显示下一次输入提示。
- 不再直接逐 token 写入 Prompt Toolkit 管理的终端区域。
- 收集 Worker 文本后，以完整回答块输出。
- 使用 `run_in_terminal()` 暂停 prompt 应用后打印回答。
- 移除与 `run_in_terminal()` 冲突的全局 `patch_stdout()`。

### API 容错

- OpenAI-compatible Provider 默认设置：

```python
max_retries = 4
timeout = 60
```

- 连接失败时显示真实引擎异常，不返回虚假的业务回答。

### Docker 开发入口

Compose 增加：

```yaml
environment:
  PYTHONPATH: /app
command: ["python", "-m", "entry.cli", "run"]
```

该入口确保开发容器从 bind mount 的 `/app` 加载最新源码。

## 验证

### 自动测试

最终运行：

```bash
docker compose run --rm test python -m pytest tests/ -q
```

结果：

```text
141 passed
```

新增或强化的测试覆盖：

- Supervisor 非标准输出的确定性降级。
- coder、researcher、general 的本地意图分类。
- OpenAI-compatible Provider 的超时和重试参数。
- 当前回答完成前不进入下一次 prompt。
- 完整多行回答只渲染一次。
- `run_in_terminal()` 输出路径。
- API 失败后的 checkpoint 消息回滚。

### 真实 API

最小 MiMo API 探测：

```text
API正常
```

### 真实 Docker CLI

验证了两条完整链路：

1. Supervisor → General → 普通文本回答。
2. Supervisor → General → `get_current_time` → 最终回答。

两条路径都输出完整文本，未出现旧 fallback 或句尾残缺。

### 运行代码路径

容器内确认：

```text
/app/entry/main.py
/app/omniclaw/core/agent.py
```

## 验证缺口复盘

前一轮验证只证明了：

- 单元测试通过。
- 真实 API 能产生流式事件。
- `/app` 中存在新源码。

但没有证明：

- `docker compose run --rm omniclaw` 的 console script 实际加载新源码。
- 完整 Prompt Toolkit 终端中回答不会被重绘覆盖。
- 固定 checkpoint thread 不包含旧版污染状态。
- API 失败后不会遗留半轮消息。

因此，事件级成功被错误地当成了用户体验成功。

## 防复发检查清单

修改 CLI、Agent 图、Docker 或流式输出后，必须完成以下检查：

1. 运行完整测试套件。
2. 执行 `git diff --check`。
3. 在真实运行入口中打印关键模块 `__file__`。
4. 使用与用户相同的命令启动：

   ```bash
   docker compose run --rm omniclaw
   ```

5. 至少验证一条普通对话路径。
6. 至少验证一条工具调用路径。
7. 检查终端最终可见文本，不只检查日志或事件。
8. 检查 checkpoint 末尾消息是否形成完整轮次。
9. API 失败后再次检查是否遗留孤立用户消息。
10. 不把 HTTP 成功、事件产生或测试通过单独视为端到端成功。

## 结论

本次事故的核心不是模型能力，而是运行入口与验证对象不一致：
开发者检查的是挂载源码和事件流，用户实际运行的是旧 wheel 和完整终端。

后续 Docker 开发验证必须以真实 Compose 入口、真实 API、真实 checkpoint
和最终终端可见结果为准。
