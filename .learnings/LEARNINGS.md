## [LRN-20260609-001] best_practice

**Priority**: critical
**Status**: resolved
**Area**: infra

### 内容
Docker 镜像中的应用代码是构建时快照。本地完成安全修复后，如果继续运行旧镜像，容器仍会执行旧版危险逻辑。安全改动不能只验证本地测试，必须重建镜像并在容器内验证实际代码和阻断行为。

### 建议修复
涉及执行器、权限或命令策略的变更完成后，固定执行镜像重建，并在无持久卷的临时容器中验证危险操作不会启动子进程。

### 元数据
- Source: task_review
- Pattern-Key: docker-image-runtime-drift

---

## [LRN-20260609-002] best_practice

**Priority**: high
**Status**: resolved
**Area**: infra

### 内容
定时任务到期事件不能伪装成普通用户文本后再次交给 LLM 路由。模型可能不返回严格路由 JSON，导致已成功创建的提醒在触发时落入错误兜底回复。

### 建议修复
heartbeat 应发送带内部元数据的结构化消息；Supervisor 识别该元数据后确定性输出提醒内容并结束流程。普通用户文本即使伪造旧的系统标记，也不能命中内部事件分支。

### 元数据
- Source: task_review
- Pattern-Key: structured-internal-events-bypass-llm-routing

---

## [LRN-20260609-003] best_practice

**Priority**: high
**Status**: resolved
**Area**: infra

### 内容
开发用 Dockerfile 如果先复制源码再执行带依赖解析的 `pip install .`，任何源码修改都会使依赖层失效。配合 `--no-cache-dir` 时，还会重复下载完整依赖树，导致小改动后的构建耗时数分钟。

### 建议修复
先复制依赖声明并使用 BuildKit pip cache 安装依赖，再复制源码并通过 `pip install --no-deps --no-build-isolation .` 安装项目。开发运行时将源码目录只读挂载进容器，使普通 Python 代码修改只需重启进程，不必重建镜像。

### 元数据
- Source: task_review
- See Also: LRN-20260609-001
- Pattern-Key: docker-python-dependency-layer-cache

---

## [LRN-20260609-004] best_practice

**Priority**: critical
**Status**: resolved
**Area**: infra

### 内容
Docker Compose 挂载 `/app/entry` 和 `/app/omniclaw` 后，直接执行镜像构建时安装的 console script 仍可能优先从 site-packages 加载旧 wheel。仅检查挂载文件存在不能证明真实 CLI 在运行最新源码，会造成“代码已修复但容器行为完全没变”的假象。

### 建议修复
开发 Compose 显式设置 `PYTHONPATH=/app`，并使用 `python -m entry.cli run` 从项目目录启动。端到端验证前在同一容器入口下打印关键模块的 `__file__`，确认路径位于 `/app`，再测试真实 API 和交互输出。

### 元数据
- Source: task_review
- See Also: LRN-20260609-001, LRN-20260609-003
- Pattern-Key: docker-console-script-bypasses-bind-mounted-source

---

## [LRN-20260609-004] best_practice

**Priority**: high
**Status**: resolved
**Area**: tools

### 内容
`prompt_toolkit.patch_stdout()` 会缓存没有换行的 stdout 内容。逐 token 使用原生 `print(..., end="")` 时，文本可能直到换行才出现，提示符重绘还可能造成内容丢失，并把原始 ANSI 控制序列显示成 `?[0m`。

### 建议修复
交互式 prompt 运行期间，流式 token 应通过 `print_formatted_text(ANSI(...), end="", flush=True)` 输出，让 prompt_toolkit 负责终端暂停、重绘和 ANSI 解析；不要把逐 token raw stdout 与 `patch_stdout` 混用。

### 元数据
- Source: task_review
- Pattern-Key: prompt-toolkit-streaming-output-channel

---

## [LRN-20260610-001] best_practice

**Priority**: high
**Status**: resolved
**Area**: tools

### 内容
Agent 工厂函数接受 `tools` 参数不代表自定义工具已经生效。只断言图能够成功创建，会漏掉“参数被接收但没有加入任何实际工具集合”的假契约。

### 建议修复
工具注入测试必须检查传给模型 `bind_tools` 的真实工具名称，并增加至少一个自定义工具调用测试；对重复工具名应采用明确的失败策略。

### 元数据
- Source: task_review
- Pattern-Key: verify-custom-tools-reach-model-binding

---
