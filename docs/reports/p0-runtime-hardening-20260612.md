# OmniClaw P0 运行时加固实施报告

> 改动日期：2026-06-12  
> 状态：已实施并通过自动化测试  
> 范围：SQLite 定时任务、Provider 契约、计算器安全、审计日志刷盘、文件覆盖保护

## 1. 改造目标

本轮针对代码审查中确认的 P0 问题进行修复，目标不是增加新 Agent 或扩大工具数量，而是修复
运行时的一致性、安全性和可靠性：

1. 将定时任务从 JSON 文件迁移到 SQLite 事务存储。
2. 使用最近任务动态等待和 Event 唤醒，移除固定频率轮询。
3. 统一 Provider 配置契约，修复配置向导与 Provider 工厂不一致。
4. 移除计算器中的 `eval()`。
5. 保证审计日志在正常关闭时完成刷盘。
6. 防止文件覆盖过程造成无备份数据丢失或半写文件。

## 2. SQLite 定时任务调度

### 2.1 原有问题

旧实现使用 `workspace/tasks.json` 保存任务，并由 Heartbeat 每 10 秒执行一次完整扫描。

该实现存在以下问题：

- `read_tasks()` 和 `write_tasks()` 分别加锁，但“读取、修改、写入”不是一个事务。
- Heartbeat 与任务增删改并发时可能发生最后写入覆盖，导致任务丢失。
- 没有任务时仍然固定唤醒，未来任务很远时也持续扫描。
- 任务刚创建后最多需要等待一个轮询周期。
- 到期领取、删除或重复任务重排不是原子操作。

### 2.2 新存储结构

新增独立数据库：

```text
workspace/tasks.sqlite3
```

主要表：

```sql
scheduled_tasks(
    id,
    target_time,
    description,
    repeat,
    repeat_count,
    created_at,
    updated_at
)
```

同时创建：

- `idx_scheduled_tasks_target_time`：用于查询最近任务和到期任务。
- `task_store_metadata`：记录旧数据迁移状态。
- WAL 日志模式和 5 秒 busy timeout。

任务数据库与 LangGraph 的 `state.sqlite3` 分离，避免调度业务表与 Checkpoint 内部表耦合。

### 2.3 事务边界

创建、修改、删除以及到期任务领取均使用：

```sql
BEGIN IMMEDIATE
```

`claim_due_tasks()` 在同一个事务中完成：

1. 查询所有已到期任务。
2. 删除一次性任务。
3. 重排周期任务并递减有限次数。
4. 查询下一条最近任务。
5. 提交事务。

同一任务不会被连续领取两次。并发创建也不会再通过整文件覆盖丢失其他任务。

### 2.4 动态等待与 Event 唤醒

Heartbeat 不再固定每 10 秒轮询，而是：

```text
清除 wakeup Event
    -> 事务领取到期任务
    -> 查询下一条任务时间
    -> 无任务：无限等待 Event
    -> 有任务：等待 Event 或精确截止时间
```

任务创建、修改和删除成功后调用线程安全的：

```python
loop.call_soon_threadsafe(event.set)
```

这允许同步 LangChain 工具从工作线程唤醒 asyncio 调度器。

Event 必须在查询数据库前清除。否则任务可能恰好在“查询后、清除前”发生变化，造成唤醒信号丢失。

### 2.5 周期任务策略

支持：

- `hourly`
- `daily`
- `weekly`
- `monthly`

如果程序停机期间错过多个周期，恢复后只触发一次，再将任务推进到第一个未来时间，避免启动时产生
大量补发提醒。

### 2.6 旧数据迁移

首次初始化 `tasks.sqlite3` 时：

1. 读取旧 `workspace/tasks.json`。
2. 校验任务 ID、时间和重复参数。
3. 使用 `INSERT OR IGNORE` 导入。
4. 写入迁移标记，保证迁移幂等。

旧 JSON 文件不会被自动删除，可作为人工回退依据。

## 3. Provider 统一契约

### 3.1 原有问题

CLI 配置向导列出了 DeepSeek、MiniMax、Moonshot 和 SiliconFlow，但 `get_provider()` 没有接纳这些
Provider 名称，配置探测会直接返回“不支持的模型提供商”。

此外，所有 OpenAI-compatible Provider 共用 `OPENAI_API_BASE`。如果环境中该变量指向 DeepSeek，
程序临时创建 MiniMax Provider 时也可能错误连接到 DeepSeek。

### 3.2 Provider Registry

新增统一的 `PROVIDER_REGISTRY`，每个 Provider 声明：

- Provider 名称。
- 协议类型：OpenAI-compatible、Anthropic 或 Ollama。
- API Key 环境变量。
- 专属 Base URL 环境变量。
- 默认官方 Base URL。

CLI 选项、启动前校验和 Provider 工厂均读取该注册表，不再维护三份独立名单。

### 3.3 Base URL 隔离

命名 Provider 使用独立变量：

```text
ALIYUN_BASE_URL
DEEPSEEK_BASE_URL
MINIMAX_BASE_URL
MOONSHOT_BASE_URL
SILICONFLOW_BASE_URL
TENCENT_BASE_URL
ZAI_BASE_URL
```

兼容策略：

- 当前 `DEFAULT_PROVIDER` 对应的命名 Provider 可以回退读取旧 `OPENAI_API_BASE`。
- 其他 Provider 不读取该全局值，避免跨厂商污染。
- `DEFAULT_PROVIDER=other` 时仍要求显式配置 `OPENAI_API_BASE`。

## 4. AST 白名单计算器

### 4.1 原有问题

旧计算器使用：

```python
eval(expression, {"__builtins__": {}}, {})
```

清空 `__builtins__` 不能构成可靠沙箱。表达式仍可访问 Python 对象模型，例如：

```python
().__class__.__base__.__subclasses__()
```

### 4.2 新实现

新增：

```text
omniclaw/core/tools/safe_math.py
```

表达式先通过 `ast.parse(..., mode="eval")` 解析，仅允许：

- 整数和浮点数。
- 括号。
- `+`、`-`、`*`、`/`、`//`、`%`、`**`。
- 一元正号和负号。

明确拒绝：

- 名称和变量。
- 函数调用。
- 属性访问。
- 列表、字典和其他容器。
- 导入与 Python 对象链。

资源限制：

- 表达式长度最多 256 字符。
- AST 节点最多 64 个。
- 整数结果最多 4096 bit。
- 指数绝对值最多 1000。
- 拒绝无穷大和 NaN。

## 5. 审计日志可靠关闭

### 5.1 原有问题

旧实现调用：

```python
queue.Queue.join(timeout=...)
```

标准库 `Queue.join()` 不接受 `timeout` 参数。该异常被捕获后忽略，因此程序退出时并不保证日志已写盘。

### 5.2 新关闭协议

新实现使用以下顺序：

1. 通过锁将 Logger 标记为关闭，拒绝新事件。
2. 将停止哨兵排到已有事件之后。
3. 写线程顺序处理全部已入队事件。
4. 每条 JSONL 写入后执行 `flush()`。
5. 主线程通过 `Thread.join(timeout=...)` 等待写线程结束。

`shutdown()` 支持重复调用，并返回是否在超时内完成关闭。

## 6. 文件覆盖保护

### 6.1 原有问题

旧 `write_office_file(mode="w")` 直接打开目标文件覆盖：

- 写入过程中异常可能留下空文件或半写文件。
- 已有文件没有备份。
- 没有最终文件大小限制。
- 并行工具调用可能同时覆盖同一目标。

### 6.2 新写入流程

写入流程改为：

```text
路径沙盒校验
    -> 获取进程内写锁
    -> 校验目标类型
    -> 计算最终 UTF-8 字节数
    -> 覆盖时备份原文件
    -> 同目录创建临时文件
    -> write + flush + fsync
    -> os.replace 原子替换
```

备份目录：

```text
workspace/backups/office/
```

备份保留原文件权限和时间元数据，并使用时间戳与随机后缀避免重名。

默认最大文件大小：

```text
OMNICLAW_MAX_WRITE_BYTES=1000000
```

如果写入超过限制，工具返回 `validation` 错误，目标文件不会发生变化。

如果 `os.replace()` 失败，临时文件会被清理，原文件保持不变。

## 7. 文件改动

### 核心代码

| 文件 | 变更 |
| --- | --- |
| `omniclaw/core/config.py` | 增加任务数据库和文件备份目录 |
| `omniclaw/core/task_store.py` | JSON 存储重构为 SQLite 事务存储和 Event 通知 |
| `omniclaw/core/heartbeat.py` | 固定轮询改为最近截止时间动态等待 |
| `omniclaw/core/provider.py` | 新增统一 Provider Registry 和 URL 隔离 |
| `omniclaw/core/logger.py` | 重构日志线程生命周期和可靠刷盘 |
| `omniclaw/core/tools/safe_math.py` | 新增 AST 白名单计算器 |
| `omniclaw/core/tools/builtins.py` | 接入安全计算器和 SQLite 任务接口 |
| `omniclaw/core/tools/sandbox_tools.py` | 增加写入限长、备份和原子替换 |
| `entry/cli.py` | 配置向导和启动校验改为读取 Provider Registry |
| `entry/main.py` | 使用无固定轮询参数的新 Heartbeat |

### 测试

新增或更新测试覆盖：

- Provider 注册与 Base URL 隔离。
- Python 对象链、函数调用和超大指数拒绝。
- 日志 50 条及 100 条事件关闭刷盘。
- Logger 重复关闭和关闭后拒绝新事件。
- SQLite 旧数据幂等迁移。
- 并发创建 20 条任务不丢失。
- 到期任务原子领取。
- 无任务等待时 Event 唤醒。
- 更早任务修改后立即打断旧截止时间。
- 覆盖写入自动备份。
- 原子替换失败时原文件不变。
- 超过文件大小限制时拒绝写入。

## 8. 验证结果

执行：

```bash
python3 -m pytest tests -q
python3 -m compileall -q omniclaw entry tests
git diff --check
```

结果：

```text
147 passed, 1 warning
compileall passed
git diff --check passed
```

额外运行时验证：

- Event 唤醒实测约 1.2ms。
- SQLite 包含 `scheduled_tasks`、`task_store_metadata` 和到期时间索引。
- SQLite journal mode 为 WAL。
- DeepSeek、MiniMax、Moonshot 和 SiliconFlow 分别使用自身默认 URL。
- Python 对象链表达式被计算器拒绝。
- 覆盖文件后新内容正确，备份中保留原内容。
- Logger 连续写入 100 条事件后关闭，JSONL 中保留全部 100 条。

现有 LangGraph 依赖产生一条弃用警告：

```text
LangGraphDeprecatedSinceV10: AgentStatePydantic has been moved to langchain.agents
```

该警告来自依赖内部，不影响本轮功能。

`pip check` 还检测到当前全局 Python 环境中的 OpenTelemetry 和 Streamlit 版本冲突。这些包不属于
OmniClaw 的直接依赖，本轮未修改全局环境。

## 9. 当前边界

本轮没有实现以下能力：

- LangGraph interrupt/resume 真人审批。
- 操作系统或容器级 Shell 隔离。
- 远程或多进程 Scheduler 协调。
- 文件备份自动清理和恢复命令。
- 时区感知任务格式；当前任务仍使用本地 naive datetime 字符串。

这些项目应作为后续独立改造处理，不能将当前应用层保护描述为完整系统沙箱。
