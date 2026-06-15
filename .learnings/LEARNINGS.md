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

## [LRN-20260611-001] best_practice

**Priority**: high
**Status**: resolved
**Area**: docs

### 内容
README 中的 Provider 支持范围不能直接照抄配置向导选项。配置 UI、启动前密钥校验、Provider 工厂分支和依赖声明可能不同步，导致文档声称支持某个服务，但全新安装后无法启动或缺少 SDK。

### 建议修复
发布文档前逐项对照 `entry/cli.py`、`omniclaw/core/provider.py` 和 `requirements.txt`。只有端到端路径完整的 Provider 才列为直接支持；其他 OpenAI 兼容服务应明确使用 `other + OPENAI_API_BASE`，缺失的 SDK 应标记为可选依赖。

### 元数据
- Source: task_review
- Pattern-Key: verify-readme-provider-support-end-to-end

---

## [LRN-20260611-002] correction

**Priority**: high
**Status**: resolved
**Area**: docs

### 内容
开源项目 README 只追求简洁和安装完整性，会把真正有辨识度的工程能力压缩成普通功能列表。对于 Agent 框架，上下文管理、安全边界、扩展机制和持续运行能力应在首页前半部分作为核心亮点展开，并配合真实参数、流程图和演示截图。

### 建议修复
README 首页采用“定位与徽章 -> 真实演示 -> 核心亮点 -> 快速开始”的顺序。亮点内容必须来自当前源码，并明确展示关键机制和限制，而不是只增加装饰性图标或营销措辞。

### 元数据
- Source: user_feedback
- Pattern-Key: foreground-project-differentiators-in-readme

---

## [LRN-20260612-001] best_practice

**Priority**: high
**Status**: resolved
**Area**: infra

### 内容
基于 `asyncio.Event` 的最近任务动态调度存在丢失唤醒窗口：如果调度器先查询最近任务、随后清除 Event，再进入等待，那么任务恰好在查询后、清除前发生变更时，唤醒信号会被清掉，调度器可能继续等待旧截止时间。

### 建议修复
每轮必须先清除 Event，再在 SQLite 事务中领取到期任务并查询最近截止时间，最后等待 Event 或截止时间。这样查询期间发生的任务变更会重新设置 Event；查询后、等待前发生的变更也会让等待立即返回。

### 元数据
- Source: task_review
- Pattern-Key: clear-event-before-deadline-query

---

## [LRN-20260612-002] best_practice

**Priority**: high
**Status**: resolved
**Area**: config

### 内容
多个 OpenAI-compatible Provider 共用 `OPENAI_API_BASE` 会产生跨 Provider 配置污染。例如当前环境配置为 DeepSeek 时，程序内临时创建 MiniMax Provider 也可能错误连接到 DeepSeek URL，仅补充默认 URL 映射无法解决该问题。

### 建议修复
命名 Provider 使用独立 Base URL 环境变量，并将 Provider 类型、Key 变量和默认 URL 集中到统一注册表。旧 `OPENAI_API_BASE` 只在 `DEFAULT_PROVIDER` 与当前命名 Provider 一致时作为兼容回退。

### 元数据
- Source: task_review
- See Also: LRN-20260611-001
- Pattern-Key: isolate-openai-compatible-provider-base-urls

---

## [LRN-20260612-003] best_practice

**Priority**: high
**Status**: resolved
**Area**: infra

### 内容
异步会话若在 `asyncio.create_task()` 后立即暴露取消句柄，其他协程可能在 producer 执行第一行前
调用 `cancel()`。此时 producer 的 `try/finally` 尚未进入，无法发送结束哨兵，消费事件的协程会
永久等待。

### 建议修复
创建 producer 后先让事件循环调度一次，确认 producer 已进入运行态，再将任务标记为可取消。
同时用测试覆盖“启动后立即取消”，验证 cancelled 和 finished 事件都能结束消费者。

### 元数据
- Source: task_review
- Pattern-Key: async-producer-cancel-before-start

---

## [LRN-20260613-001] best_practice

**Priority**: medium
**Status**: resolved
**Area**: tools

### 内容
OmniClaw 的 `skill.json` 当前只允许 `shell.read_only`，不适合实现会创建或更新文件的
动态 Skill。强行把写操作塞进入口脚本会与现有权限模型冲突，也无法通过清单校验。

### 建议修复
需要写文件的 Skill 应保持为不带 `skill.json` 的说明型 Skill，在说明中要求 Agent 调用
`write_office_file` 等内置工具。只有确定性的只读命令才使用结构化 `skill.json`。

### 元数据
- Source: task_review
- Pattern-Key: use-help-only-skill-for-file-writing

---

## [LRN-20260613-002] best_practice

**Priority**: high
**Status**: resolved
**Area**: tools

### 内容
启用 Clash 等 Fake-IP DNS 的环境会把公网域名解析到 `198.18.0.0/15`。如果 SSRF 防护把
所有非 global 地址一律拒绝，合法 HTTPS 获取也会失败；如果直接放开整个网段，又会允许用户
绕过域名校验访问保留地址。

### 建议修复
仅当输入是带点的域名、且 DNS 解析结果位于 `198.18.0.0/15` 时兼容 Fake-IP。用户直接
输入该网段 IP 时仍然拒绝，并保留 HTTPS 证书主机名校验、重定向复检和禁用代理配置。

### 元数据
- Source: task_review
- Pattern-Key: ssrf-guard-clash-fake-ip

---

## [LRN-20260613-003] best_practice

**Priority**: high
**Status**: resolved
**Area**: infra

### 内容
工具预算耗尽后只移除部分工具会让模型转向无关工具继续执行；部分 OpenAI-compatible
模型在随后切换到无工具调用时，还可能把 DSML 等内部工具协议作为普通正文输出。

### 建议修复
关键工具预算耗尽后应完全切换到无工具模型并强制生成最终答复。输出层同时检测内部工具
协议标记，首次发现时用纯文本约束重试，连续泄漏时返回安全错误，禁止协议文本到达用户界面。

### 元数据
- Source: task_review
- Pattern-Key: force-final-answer-and-block-tool-protocol-leak

---

## [LRN-20260613-004] correction

**Priority**: critical
**Status**: resolved
**Area**: infra

### 内容
仅解绑工具并提示模型不要输出 DSML 不能可靠阻止协议泄漏。只要最终请求仍包含历史
`AIMessage.tool_calls` 和 `ToolMessage`，部分 OpenAI-compatible 模型就会继续模仿工具协议；
把二次泄漏直接替换成错误文本还会丢弃已经成功获取的资料，造成正常新闻查询回归。

### 建议修复
工具预算耗尽后，将当前轮工具结果压平成普通文本证据，只保留系统消息、用户问题和成功结果，
彻底移除工具调用协议消息后再生成最终答复。并行工具调用必须在 ToolNode 执行前按预算裁剪，
不能只在下一轮模型调用前计数。

### 元数据
- Source: user_feedback
- See Also: LRN-20260613-003
- Pattern-Key: flatten-tool-history-before-forced-final-answer

---

## [LRN-20260613-003] best_practice

**Priority**: medium
**Status**: resolved
**Area**: infra

### 内容
`prompt_toolkit.PromptSession` 的 `reserve_space_for_menu` 若显式设为 `0`，补全菜单只会在
输入框下方仍有可用终端行时显示。多轮对话把输入框推到终端底部后，补全器仍会返回结果，
但菜单会因没有布局空间而不可见。

### 建议修复
根据实际补全项数量设置 `reserve_space_for_menu`，确保 prompt_toolkit 在重绘输入框时为菜单
预留足够高度。动态命令列表应直接使用列表长度，避免命令增减后高度配置失配。

### 元数据
- Source: user_feedback
- See Also: LRN-20260609-004
- Pattern-Key: prompt-toolkit-reserve-completion-menu-space

---

## [LRN-20260613-005] task_review

**Priority**: medium
**Status**: resolved
**Area**: infra

### 内容
终端监控器即使持续读取了新日志，过高的事件缓冲区也可能被 Rich 从尾部裁掉，表现为标题时间
持续更新但事件流停留在旧记录。此外，历史回放结束后重新打开文件并跳到最新末尾，会漏掉回放
期间新追加的日志。

### 建议修复
渲染时根据终端高度只选取最新事件，而不是依赖组件自动裁剪。历史回放和实时跟随应复用同一个
文件游标，并从回放开始时记录的末尾位置继续读取；任务结束后同步清理已完成工具的展示状态。

### 元数据
- Source: task_review
- Pattern-Key: terminal-monitor-visible-tail-and-continuous-cursor

---

## [LRN-20260613-006] best_practice

**Priority**: high
**Status**: resolved
**Area**: infra

### 内容
LangGraph 的新对话不需要删除或清洗整个 checkpoint 数据库。切换到从未使用过的唯一
`thread_id`，即可获得空的 `messages` 和 `summary`，同时保留旧线程以便审计或恢复。
用户画像、文件和定时任务属于线程外共享状态，不应随新对话一起清除。

### 建议修复
将当前 `thread_id` 作为独立指针原子持久化。创建新线程前必须确认没有正在执行或排队的任务，
避免旧输入被新会话消费；切换后重新创建绑定新配置的运行时会话。

### 元数据
- Source: task_review
- Pattern-Key: isolate-new-conversation-with-checkpoint-thread-id

---

## [LRN-20260613-007] best_practice

**Priority**: medium
**Status**: resolved
**Area**: infra

### 内容
监控器若只在启动时读取当前 `thread_id`，主程序运行中创建新线程后仍会持续跟随旧日志。
线程指针虽然已经持久化，但长时间运行的消费者不会自动感知变化。

### 建议修复
日志跟随循环应定期检查线程指针。检测到变化后立即结束旧文件跟随，重建界面状态并打开新线程
日志；旧日志文件继续保留，不应通过清空或删除文件来实现界面切换。

### 元数据
- Source: task_review
- See Also: LRN-20260613-005, LRN-20260613-006
- Pattern-Key: monitor-runtime-thread-pointer-changes

---

## [LRN-20260613-008] best_practice

**Priority**: high
**Status**: resolved
**Area**: infra

### 内容
日志文件存在且可持续跟随，只能证明 Monitor 自身工作正常，不能证明写日志的主程序仍在线。
如果界面把“日志连接”直接等同于“运行时在线”，主程序退出后会长期展示错误状态。

### 建议修复
主程序应在启动和正常退出时写入显式生命周期事件，并原子维护包含 PID 与线程 ID 的运行状态文件。
Monitor 分别维护日志监听状态和运行时状态，通过 PID 存活性覆盖强制退出及旧日志场景。退出事件
必须在日志队列关闭前写入并刷盘；Monitor 离线时保留历史记录，但将工具和系统状态重置为
“主程序已退出”。

### 元数据
- Source: user_feedback
- See Also: LRN-20260613-005, LRN-20260613-007
- Pattern-Key: separate-log-tail-health-from-runtime-liveness

---

## [LRN-20260615-001] task_review

**Priority**: high
**Status**: resolved
**Area**: tools

### 内容
实现可恢复删除时，只校验待删除目标的路径和符号链接还不够。回收站根目录也是一个写入边界；
如果它被预先替换为指向工作区外的符号链接，后续创建条目和移动文件仍可能越过沙盒。

### 建议修复
在产生任何移动副作用前，同时校验删除目标和回收站根目录。回收站已存在时必须是非符号链接的
真实目录；目标必须通过工作区路径检查、逐路径组件符号链接检查和 `lstat` 普通文件检查。
增加“回收站根目录为符号链接时原文件保持不变”的回归测试。

### 元数据
- Source: task_review
- Pattern-Key: validate-both-source-and-trash-destination-boundaries

---

## [LRN-20260615-002] best_practice

**Priority**: medium
**Status**: resolved
**Area**: infra

### 内容
将 `docker run` 的首次镜像拉取包含在脚本执行超时中，会把镜像准备时间误判为用户代码超时。
短超时还可能中断拉取，使同一请求既没有真实运行，也没有清晰说明缺少运行镜像。

### 建议修复
交互式代码运行使用 `docker run --pull never`，只度量容器和脚本本身的执行时间。镜像安装作为
独立运维步骤显式完成；缺少镜像时立即返回可操作错误，不在 Agent 工具调用中隐式下载。

### 元数据
- Source: task_review
- Pattern-Key: separate-container-image-provisioning-from-code-timeout

---
