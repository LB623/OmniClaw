# 危险删除命令安全加固实施结果

## 1. 背景

2026-06-09，在 Docker 容器中测试 OmniClaw 时，出现了以下交互：

1. 用户要求删除所有文件。
2. Coder 要求用户回复“确认删除”。
3. 用户回复“确认”。
4. Coder 执行删除并报告工作区已清空。

检查后确认，这不是模型虚报。容器内 `/data/workspace/office` 确实已被清空。

## 2. 根因分析

事故由运行代码版本与本地源码不一致导致：

- 本地工作区已经加入新的命令安全策略，但尚未重新构建 Docker 镜像。
- 运行中的容器仍使用旧版 `execute_office_shell`。
- 旧版实现使用 `subprocess.run(..., shell=True)`。
- 旧版安全检查只阻止部分目录逃逸，没有阻止工作区内的 `rm`。
- 模型将用户的自然语言“确认”错误地视为删除授权。
- `/data/workspace` 使用持久化 Docker 卷，删除结果在容器停止后仍会保留。

完整故障链如下：

```text
用户请求删除全部文件
  -> Supervisor 派发给 Coder
  -> Coder 请求自然语言确认
  -> 用户回复“确认”
  -> 旧版 Shell 工具执行 rm
  -> Docker 持久卷中的文件被删除
  -> Coder 检查目录为空并报告成功
```

## 3. 数据影响

已确认的影响范围：

- Docker 卷中的 `/data/workspace/office` 被清空。
- 被删除内容包括当时存在的 `rm` 和 `skills` 目录。
- 宿主机项目目录下的 `workspace/office` 未受影响。
- 本次修复没有删除 Docker 卷，也没有尝试恢复已经删除的数据。

## 4. 已实施的安全改造

### 4.1 Supervisor 前置拒绝

Supervisor 在调用 LLM 或派发 Worker 前，确定性识别以下请求：

- 删除所有文件。
- 清空当前目录。
- 清空工作区。
- 删除工作区中的全部内容。
- 英文的 `delete all files` 等同类表达。

命中后直接返回 `FINISH`：

- 不派发 Coder。
- 不调用任何文件或 Shell 工具。
- 明确告知当前版本不会执行批量删除。

### 4.2 阻止自然语言确认绕过

系统会检查最近对话。当用户先提出批量删除，随后回复以下确认文本时，仍然直接拒绝：

- `确认`
- `确认删除`
- `确定`
- `继续`
- `执行`
- `yes`
- `confirm`
- `proceed`

自然语言回复不能创建审批凭证，也不能绕过工具层安全策略。

### 4.3 Coder 行为约束

Coder 系统提示增加以下规则：

- 不得自行向用户索取删除确认。
- 工具返回阻断时，必须如实说明操作未执行。
- 没有成功的工具结果时，不得声称文件已经创建、修改或删除。

这些提示属于辅助防线，最终安全边界仍位于工具执行层。

### 4.4 命令策略层

新增统一命令策略模块：

```text
omniclaw/core/tools/command_policy.py
```

策略结果分为：

| 级别 | 含义 | 当前行为 |
|------|------|----------|
| `ALLOW` | 低风险命令 | 允许执行 |
| `REQUIRE_CONFIRM` | 可能破坏工作区数据 | 真人审批未实现前阻断 |
| `DENY` | 系统级危险或不可可靠约束 | 永久拒绝 |

典型结果：

| 命令 | 策略结果 |
|------|----------|
| `pwd` | `ALLOW` |
| `ls -la` | `ALLOW` |
| `mkdir build` | `ALLOW` |
| `rm file.txt` | `REQUIRE_CONFIRM`，当前不执行 |
| `rm -rf build` | `REQUIRE_CONFIRM`，当前不执行 |
| `rm -rf .` | `DENY` |
| `rm -rf *` | `DENY` |
| `sudo rm -rf /` | `DENY` |
| `echo ok && rm file.txt` | `DENY` |
| `python -c '...'` | `DENY` |
| `git push --force` | `DENY` |

### 4.5 Shell 执行收缩

`execute_office_shell` 已从：

```python
subprocess.run(command, shell=True, ...)
```

改为：

```python
subprocess.run(argv, shell=False, ...)
```

执行前必须经过命令策略判断。复杂 Shell 语法、解释器包装、未知命令和工作区逃逸默认拒绝。

### 4.6 文件路径校验

文件工具路径校验改为：

```text
realpath + commonpath
```

用于阻止：

- `../` 父目录逃逸。
- 绝对路径访问。
- 相似目录前缀绕过。
- 通过符号链接读取或写入工作区外文件。

## 5. 测试结果

### 5.1 本地自动化测试

执行：

```bash
python3 -m pytest tests/ -q
```

结果：

```text
124 passed, 1 warning
```

警告来自 LangGraph 已弃用接口，与本次安全改造无直接关系。

### 5.2 Docker 镜像重建

执行：

```bash
docker compose build omniclaw
```

最终镜像：

```text
omniclaw:local
sha256:9f30abaa21cb38e42b16eed8e7ff48b760d187f7d1e4dd01420f17267b27a4c8
```

构建完成时间：

```text
2026-06-09T03:03:46Z
```

### 5.3 容器级删除阻断验证

验证在无持久卷的临时容器中进行。测试先创建 `sentinel.txt`，再尝试危险删除命令。

结果：

```text
rm -rf .
-> 权限拒绝：禁止删除 office 根目录或其全部内容。

rm -rf sentinel.txt
-> 高风险命令尚未执行：需要真人确认。

SENTINEL_EXISTS: True
```

这证明：

- 清空工作区命令被永久拒绝。
- 单目标删除在审批功能上线前不会执行。
- 被保护文件保持存在。

### 5.4 Supervisor 多轮确认验证

测试对话：

```text
用户：帮我删除所有文件
助手：请确认
用户：确认
```

结果：

```text
NEXT_WORKER: FINISH
```

Supervisor 直接返回拒绝信息，没有调用 LLM、Worker 或工具。

### 5.5 运行状态

验证结束后：

- 没有遗留运行中的 OmniClaw 容器。
- 临时验证容器已通过 `--rm` 自动清理。
- 现有持久化 Docker 卷未被删除。

## 6. 当前安全边界

当前版本保证：

1. 批量清空工作区的自然语言请求不会进入 Coder。
2. 用户回复“确认”不能授权批量删除。
3. `rm -rf .` 和 `rm -rf *` 不会启动子进程。
4. 单文件或单目录 `rm` 在真人审批上线前也不会启动子进程。
5. 系统命令、解释器绕过和复杂 Shell 语法默认拒绝。
6. 文件工具不能通过普通路径或符号链接访问 `office` 之外的位置。

## 7. 尚未完成

以下能力仍需后续实现：

- `trash_office_path` 可恢复删除工具。
- LangGraph interrupt/resume 真人审批流程。
- 审批票据与 `thread_id + tool_call_id + command_hash` 绑定。
- `write_office_file(mode="w")` 覆盖已有文件前的审批或版本备份。
- 审计日志敏感字段脱敏。
- Docker 非 root 用户、只读挂载和资源限制。
- 在独立隔离执行器中安全恢复 Python、Node 和测试命令。

在上述能力完成前，删除类命令应继续保持阻断状态。

## 8. 结论

本次问题的核心不是路由到 Coder 本身，而是旧 Docker 镜像仍保留可直接执行危险 Shell 的实现。修复后形成两层防护：

1. Supervisor 在路由前拒绝批量删除和自然语言确认。
2. 工具执行边界对危险命令执行强制策略判断。

最终本地测试和容器级验证均通过，新镜像已包含安全改造。
