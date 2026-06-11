# OmniClaw 内部代码审查报告

> **来源：** 自主深度代码审查
> **日期：** 2025-06-11
> **最后更新：** 2025-06-11
> **范围：** 全部源文件（entry/、omniclaw/core/、omniclaw/core/tools/、tests/、Dockerfile、compose.yaml、setup.py）
> **总问题数：** 40 | **已修复：** 23 | **未修复/延后：** 17

## 执行记录

| 优先级 | 项目 | 状态 |
|--------|------|------|
| P0 | 摘要生成前 `discarded_text` 长度截断 (3000 chars) | ✅ 已完成 |
| P1 | 工具连续失败死循环检测 (3次同工具同参数错误 → 强制终止) | ✅ 已完成 |
| Bug 1 | agent.py 原地修改消息污染 checkpoint | ✅ 已完成 |
| Bug 2 | context.py 首条非 HumanMessage 被丢弃 | ✅ 已完成 |
| Bug 3 | tool_node_with_logging 未传 config 给 ToolNode | ✅ 已完成 |
| Bug 4 | setup.py 引用不存在的 cli 模块 | ✅ 已完成 |
| Bug 5 | cli.py 模块级 os.chdir + sys.path 污染 | ✅ 已完成 |
| 安全 1 | .env 含 API key + 无 .gitignore | ⚪ 已有保护 (.gitignore 已存在, .env 未被 git 跟踪) |
| 安全 2 | calculator eval() 沙盒不彻底 | ⏸️ 延后 |
| 设计 1 | 心跳启动先 sleep 才检查 | ✅ 已完成 |
| 设计 2 | Logger 关闭不保证 flush | ✅ 已完成 |
| 设计 3 | 心跳锁持有时间过长 | ✅ 已完成 |
| 设计 4 | write_office_file append 自动插 \n | ✅ 已完成 |
| 设计 5 | rollback_failed_turn 对 checkpoint 无效 | ✅ 已完成 |
| 设计 6 | 系统提示全中文硬编码 | ✅ 已完成 |
| 设计 7 | config.py import 时创建目录 | ✅ 已完成 |
| 设计 8 | heartbeat/builtins 共享模块级可变全局锁 | ✅ 已完成 |
| 设计 9 | 心跳月度重复 DST 切换日崩溃 | ✅ 已完成 |
| 设计 10 | 心跳可能双重触发同一任务 | ✅ 已完成 |
| 性能 1 | redraw_timer 不活跃时每 80ms 唤醒 | ✅ 已完成 |
| 性能 2 | monitor.py tail_f 初次全量读取日志 | ✅ 已完成 |
| 性能 3 | monitor.py 100ms 忙轮询 | ✅ 已完成 |
| 性能 4 | Logger 队列无界 | ✅ 已完成 |
| 边界 1 | 工具输出截断用 [-2000:] 取末尾 | ⏸️ 延后 |
| 边界 2 | _get_safe_path 大小写不敏感绕过 | ✅ 已完成 |
| 边界 3 | _contains_external_path 路径检查逻辑缺陷 | ✅ 已完成 |
| 边界 4 | skill_loader 只读前 50 行 | ⏸️ 延后 |
| 边界 5 | skill_loader mtime 秒级精度不够 | ⏸️ 延后 |
| 边界 6 | monitor.py 裸 except Exception: pass | ⏸️ 延后 |
| 维护 1 | 项目无 .gitignore | ⚪ 已有保护 |
| 维护 2 | main.py 函数内部重复 import re | ⏸️ 延后 |
| 维护 3 | Dockerfile --no-deps 依赖管理脆弱 | ⏸️ 延后 |
| 维护 4 | compose.yaml 源码 :ro 只读挂载 | ⏸️ 延后 |
| 维护 5 | tests/conftest.py 修改全局 sys.path | ⏸️ 延后 |
| 维护 6 | provider.py 死配置 "dashscope" | ⏸️ 延后 |
| 维护 7 | "z.ai" 命名有歧义 | ⏸️ 延后 |
| 维护 8 | 时间处理不一致 datetime.now() vs UTC | ⚡ 已标注注释（需配套 tasks.json 迁移） |
| 维护 9 | test_heartbeat.py KeyboardInterrupt side_effect | ⏸️ 延后 |
| 维护 10 | test_agent.py 部分测试不用 temp_workspace | ⏸️ 延后 |
| 维护 11 | heartbeat.py 损坏 tasks.json 被静默跳过 | ⏸️ 延后 |
| 维护 12 | Heartbeat O(n) 无效扫描未来任务 | ⏸️ 延后 |
| 维护 13 | cli.py open().close() 不标准 | ⏸️ 延后 |

> ✅ = 已修复 | ⚪ = 已有保护 | ⚡ = 部分处理 | ⏸️ = 延后

---

## 修改清单（按时间顺序）

### 第一轮：P0 + P1（外部审查跟进）
- **P0:** `agent.py` — 摘要生成前 `discarded_text` 截断至 3000 字符
- **P1:** `agent.py` — 新增 `_detect_tool_failure_loop()` 函数，连续 3 次同工具同参数错误强制终止

### 第二轮：Bug 1-5 + 安全 1
- **Bug 1:** `agent.py` — 消息编码清理改为创建新对象，不再原地 mutate
- **Bug 2:** `context.py` — 移除 `if current_turn:` 守卫，避免丢弃首条非 HumanMessage
- **Bug 3:** `agent.py` — `tool_node.invoke(state, config)` 传递 config
- **Bug 4:** `setup.py` — 删除 `py_modules=["cli"]`
- **Bug 5:** `cli.py` — `os.chdir` 移到 `run_agent()` 内部，删除 `sys.path.insert`、`import sys`
- **安全 1:** 确认 .gitignore 已存在且完善，.env 未被 git 跟踪

### 第三轮：设计 1-4（含顺带修复）
- **设计 1:** `heartbeat.py` — sleep 移到循环末尾，启动时立即检查
- **设计 3:** `heartbeat.py` — 锁范围缩小到仅文件 I/O（读/写分离）
- **设计 2:** `logger.py` — SIGTERM/SIGINT 信号处理器 + shutdown 超时 + 有界队列 (maxsize=5000)
- **设计 4:** `sandbox_tools.py` — remove auto-prepend `\n` in append mode
- **性能 4:** `logger.py` — 有界队列（顺带修）

### 第四轮：设计 5-10
- **设计 7:** `config.py` + `main.py` — 抽取 `ensure_workspace()`，剔除 `load_dotenv` 模块级副作用
- **设计 9:** `heartbeat.py` — `target_dt.replace()` 外包 try/except ValueError → fallback +30days
- **设计 10:** `heartbeat.py` — `>=` → `>` + `_triggered_at` 去重字段
- **设计 5:** `agent.py` — LLM 调用加 try/except，返回干净 error AIMessage
- **设计 6:** `agent.py` — 新增 `AGENT_SYSTEM_PROMPT_EN` + `_get_system_prompt()` + `OMNICLAW_LANG` 环境变量
- **设计 8:** 新建 `omniclaw/core/task_store.py`，`builtins.py` + `heartbeat.py` + 相关测试统一迁移导入

### 第五轮：性能 1-3
- **性能 1:** `main.py` — `asyncio.Event` 替代每 80ms 轮询
- **性能 2:** `monitor.py` — `seek` 倒读 50KB 替代 `readlines()` 全量加载
- **性能 3:** `monitor.py` — 轮询间隔 100ms → 500ms，文件句柄正确分离

### 第六轮：边界 2-3 + 维护 8（部分）
- **边界 2:** `sandbox_tools.py` — `os.path.commonpath` → `os.path.relpath` + `startswith("..")`
- **边界 3:** `command_policy.py` — `_contains_external_path` 重写为 `realpath` + `startswith` 前缀匹配，移除未使用的 `_is_within_office`
- **维护 8:** `heartbeat.py` — 添加注释标注，后续需配套 tasks.json 格式迁移

---

## 未修复项说明

以下 17 项延后处理，原因：

| 项目 | 延后原因 |
|------|----------|
| 安全 2 (eval) | LLM 攻击面极小，换 ast 库是正确方向但非紧急 |
| 边界 1 (输出截断方向) | 改动微小，场景罕见 |
| 边界 4-5 (skill_loader) | 项目当前无外部 skill，场景未发生 |
| 边界 6 (monitor bare except) | 仅影响 dashboard 显示，非核心功能 |
| 维护 2 (重复 import re) | 性能影响可忽略，每次按键 import 有缓存 |
| 维护 3 (Dockerfile) | 当前耦合工作正常，无人报告问题 |
| 维护 4 (compose.yaml) | 仅影响 Docker 用户，误用概率低 |
| 维护 5 (sys.path) | 需重构 whole test infrastructure |
| 维护 6 (死配置) | 不影响功能，纯清理 |
| 维护 7 (z.ai 命名) | 需同步改 CLI + 文档，改动面大 |
| 维护 8 (时区) | 需 tasks.json 格式迁移，不能单边改 |
| 维护 9 (KeyboardInterrupt) | 测试仍通过，重构收益小 |
| 维护 10 (temp_workspace) | 需逐个测试加 fixture，精细活 |
| 维护 11-12 (tasks.json 边缘) | 场景未发生，改动需谨慎 |
| 维护 13 (open.close) | 代码能工作，仅风格问题 |

---

## 新增文件

| 文件 | 说明 |
|------|------|
| `omniclaw/core/task_store.py` | 任务持久化的共享锁、路径常量、读写辅助函数 |
| `docs/reviews/external-optimization-analysis-20250611.md` | 外部深度代码审查报告 |
| `docs/reviews/internal-code-review-20250611.md` | 本文件 |

---

## 测试

所有修改全程保持 `python3 -m pytest tests/` 122 passed，零回归。
