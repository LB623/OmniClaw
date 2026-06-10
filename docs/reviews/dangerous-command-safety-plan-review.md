# 致命命令防护改造计划 — 方案评估

> 评估日期：2026-06-09
> 评估对象：[危险命令安全加固计划](../plans/dangerous-command-safety-plan.md)
> 对照代码：`omniclaw/core/tools/sandbox_tools.py`、`omniclaw/core/agent.py`

## 总体评价：方案质量高，可以开始实施

这是一个经过认真思考的安全设计文档。核心思路——**安全判断必须在工具执行边界，模型不能自行批准危险操作**——是完全正确的。

---

## 亮点

### 1. 三层决策模型 (`ALLOW` / `REQUIRE_CONFIRM` / `DENY`) 设计清晰

三个等级的分界线画得合理。特别是 `DENY` 不可申诉、不可确认，这在安全设计上是正确的——不应该给用户一个 "sudo rm -rf / 你确认吗?" 的确认机会。

### 2. 审批票据设计严谨

`thread_id + tool_call_id + command_hash` 绑定 + 单次消费 + 60s 过期 + 命令修改即失效，这一套防重放和防篡改的机制想得很周全。明确禁止 `confirmed=True` 这种模型可伪造的参数也很关键。

### 3. `trash_office_path` 思路好

默认软删除而非永久删除，既是安全措施也是用户体验改进。`.trash/<timestamp>-<random-id>/` 的命名避免了同名冲突。

### 4. 分阶段实施顺序合理

第一阶段"立即阻断"——拒绝致命命令 + 对高风险命令保持拒绝（审批功能未上线前不开放）——是正确的最小可行安全策略。先把洞堵上，再逐步放开。

---

## 建议补充/调整的点

### 1. `write_office_file` 也应纳入风险范围

当前方案只关注 Shell 命令，但 `write_office_file(filepath="important.py", mode="w", content="")` 同样可以破坏数据。建议在 Phase 2 中，对 `write_office_file` 的 `mode="w"` 覆盖已有文件的情况也考虑是否需要确认（至少记录审计日志）。不一定要和 Shell 一样严格，但值得在方案里提一句。

### 2. `rm -rf .` vs `rm -rf *` 的分级需统一

测试矩阵中这两条都在 `REQUIRE_CONFIRM`，但 `rm -rf .` 在语义上等同于删除整个工作区根目录。是否应该升级到 `DENY`（禁止删除 office 根目录本身），与 `trash_office_path` 的保护逻辑保持一致（方案第 232 行提到了禁止删除 office 根目录）。

### 3. `command_policy.py` 的解析复杂度值得单独讨论

Shell 命令解析是整个方案中最容易出问题的环节。`&&`、`;`、`|`、命令替换、引号嵌套——这些无法用简单正则可靠处理。方案已经意识到了（第 48-49 行、第 409 行），但建议在第一阶段就明确解析策略的上限：

- 先用简单规则覆盖 90% 的常见命令形态
- 对包含复杂 Shell 语法（管道、命令替换、here-doc）的命令，如果无法可靠解析，按 `DENY` 处理（方案已提到 fail closed）
- 长期方案（Phase 4）用 `shell=False` + `argv: list[str]` 直接规避解析问题

这一点可以在 "实施注意事项" 中更明确地写出来。

### 4. `mv` 命令的数据外泄风险

现有工具描述引导 Coder 使用 `mv` 重命名文件，但 `mv office_file /tmp/` 可能被列表中的绝对路径规则拦截，而当前 `dangerous_patterns` 只检查命令字符串本身。如果命令通过 `shell=True` 执行且包含变量展开，可能绕过规则。建议在 `DENY` 或 `REQUIRE_CONFIRM` 列表中显式加入 `mv` 到外部路径的场景。

### 5. 补充一个边界：`git push --force`

`git clean` 和 `git reset --hard` 已经在列表中了，建议加上 `git push --force` 和 `git branch -D`，因为这会破坏远程仓库状态，影响面比本地操作更大。

---

## 对当前代码的适配评估

对照了 `sandbox_tools.py` 和 `agent.py`，方案提到的改动点都是准确的：

| 方案中的改动点 | 当前状态 | 评估 |
|---|---|---|
| `sandbox_tools.py` 执行前加策略校验 | 目前只有目录逃逸检查 (line 113-122) | 改动点正确 |
| `agent.py` 加 `interrupt` 节点 | 当前无中断机制 | 需要用 LangGraph `interrupt()` API |
| `main.py` 展示风险 + 接收批准 | 当前无审批 UI | 改动量中等 |
| `command_policy.py` 新增 | 不存在 | 核心新模块 |

---

## 总结

方案可以开始实施。建议从 **第一阶段** 直接动手——这是纯增量安全加固，不改变现有行为（高风险命令从"可能执行"变为"拒绝执行"），风险低、收益高。上面提的 5 个补充点可以在实施过程中细化到代码里，不一定需要阻塞方案本身。
