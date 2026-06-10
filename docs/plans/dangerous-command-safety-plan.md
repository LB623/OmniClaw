# 致命命令防护改造计划

## 实施状态

截至 2026-06-09，第一阶段安全加固已经完成：

- 新增 `command_policy.py`，统一返回 `ALLOW`、`REQUIRE_CONFIRM`、`DENY`。
- 文件工具路径校验改为 `realpath + commonpath`，阻止相似前缀和符号链接逃逸。
- Shell 执行改为 `shell=False` 参数数组执行。
- 复杂 Shell 语法、解释器、系统命令、未知命令默认拒绝。
- 删除、移动、复制覆盖、Git 清理等操作返回 `REQUIRE_CONFIRM`，审批功能上线前不会执行。
- 增加命令策略、路径逃逸和“阻断时不得启动子进程”的自动化测试。

尚未完成：

- `trash_office_path` 可恢复删除工具。
- `write_office_file` 覆盖已有文件的审批或版本备份。
- LangGraph interrupt/resume 真人审批流程。
- 审计日志敏感字段脱敏。
- 非 root 容器和进一步的运行时隔离。

## 背景

OmniClaw 的 `Coder` 可以通过 `execute_office_shell` 在 `office` 工作区执行模型生成的 Shell 命令。当前实现会阻止 `../`、绝对路径和部分目录逃逸形式，但仍可能直接执行工作区内的破坏性命令，例如：

```bash
rm -rf .
rm -rf *
find . -delete
git clean -fdx
```

当前 Worker 子图使用 LangGraph `ToolNode` 自动执行工具调用，CLI 只展示工具名称，没有真人审批节点。因此，仅依赖系统提示词要求模型谨慎操作不能构成可靠的安全边界。

本文档定义危险命令的识别、拒绝、确认、执行和审计方案。第一原则是：**安全判断必须发生在工具执行边界，模型不能自行批准危险操作。**

## 目标

1. 永久阻止会影响宿主机、系统或 `office` 之外数据的致命命令。
2. 工作区内的高风险操作必须经过真人明确确认。
3. 模型不能通过参数、提示词或重复调用绕过审批。
4. 文件删除默认可恢复，不直接永久删除。
5. 对命令、风险判断、审批和执行结果保留审计记录。
6. 使用自动化测试覆盖常见命令变体和绕过方式。

## 非目标

1. 不承诺仅靠正则表达式构建完整的 Shell 沙箱。
2. 不允许模型自主确认高风险命令。
3. 不在第一版开放 `sudo`、磁盘管理、系统服务管理等宿主机能力。
4. 不把 Docker 隔离当作命令策略检查的替代品。
5. 不在本次改造中扩大 `Coder` 对 `office` 之外目录的访问范围。

## 当前风险

### 1. 工作目录不是安全边界

`subprocess.run(..., cwd=OFFICE_DIR)` 只设置进程初始目录。命令仍可能通过符号链接、Shell 展开、子进程或解释器脚本访问其他位置。

### 2. `shell=True` 扩大攻击面

管道、重定向、命令替换、复合命令和环境变量展开会增加静态判断难度，例如：

```bash
sh -c 'rm -rf .'
python -c 'import shutil; shutil.rmtree(".")'
find . -exec rm -rf {} +
```

### 3. 现有规则只关注目录逃逸

当前 `dangerous_patterns` 没有对删除、覆盖、权限变更、进程控制、Git 清理等操作进行风险分类。

### 4. CLI 没有审批协议

`ToolNode` 收到模型的工具调用后会自动执行。即使 CLI 显示工具名称，也无法在执行前阻塞并等待用户批准。

## 安全模型

命令策略层统一返回以下决策：

| 决策 | 含义 | 行为 |
|------|------|------|
| `ALLOW` | 低风险命令 | 直接执行并审计 |
| `REQUIRE_CONFIRM` | 可能破坏工作区数据 | 暂停执行，等待真人确认 |
| `DENY` | 系统级危险或不可可靠约束 | 永久拒绝，不提供确认入口 |

默认原则：

- 无法识别或无法可靠解析的命令按更高风险处理。
- 多段复合命令取其中最高风险等级。
- 审批只对规范化后的单条命令、单次工具调用有效。
- 提示词属于辅助防线，不能覆盖工具层策略。

## 命令分级建议

### 永久拒绝 `DENY`

包括但不限于：

- 提权：`sudo`、`su`、`doas`。
- 磁盘和文件系统：`mkfs`、`fdisk`、`diskutil eraseDisk`、直接写块设备的 `dd`。
- 系统控制：`shutdown`、`reboot`、`halt`、`poweroff`。
- 工作区逃逸：绝对路径、父目录跳转、解析后位于 `office` 外的路径。
- 高风险解释器绕过：无法确认目标范围的 `sh -c`、`bash -c`、`python -c`、`node -e`。
- 复杂 Shell 语法：管道、重定向、命令替换、变量展开、通配符和复合命令。
- 修改关键权限或所有权：`chmod -R`、`chown -R` 等无法安全限定目标的操作。
- 终止系统进程或广泛进程匹配：`kill -9 -1`、`pkill`、`killall`。
- 外部仓库操作：`git push`、修改远程配置等可能影响外部状态或泄露数据的命令。
- 删除 `office` 根目录或其全部内容：`rm -rf .`、`rm -rf *`。

### 必须确认 `REQUIRE_CONFIRM`

包括但不限于：

- 删除文件或目录：`rm`、`unlink`、`rmdir`。
- 批量删除：`find -delete`、`find -exec rm`。
- Git 破坏性操作：`git clean`、`git reset --hard`、强制覆盖式 checkout/restore。
- Git 分支破坏性操作：`git branch -D`。
- 覆盖已有文件的重定向或移动：`>`、`mv -f`、`cp -f`。
- 批量替换、清空或可能覆盖大量文件的命令。
- 删除任务、清理缓存或重建目录等业务层不可逆操作。

### 可直接执行 `ALLOW`

包括但不限于：

- 只读检查：`pwd`、`ls`、`find`（不带删除或执行动作）、`cat`、`sed -n`。
- 创建目录：`mkdir`。
- 明确限制在 `office` 内且不覆盖现有数据的文件生成操作。

允许列表不能只按命令名称判断，还需要检查参数、操作符和目标路径。
第一阶段不允许通过 Shell 启动 Python、Node、测试运行器或其他可执行任意代码的解释器。构建和测试能力必须在后续隔离执行器中恢复。

## 推荐架构

### 1. 命令策略模块

新增：

```text
omniclaw/core/tools/command_policy.py
```

建议接口：

```python
class RiskLevel(str, Enum):
    ALLOW = "allow"
    REQUIRE_CONFIRM = "require_confirm"
    DENY = "deny"


@dataclass(frozen=True)
class CommandDecision:
    level: RiskLevel
    normalized_command: str
    reason: str
    matched_rule: str
    command_hash: str


def evaluate_command(command: str, office_dir: str) -> CommandDecision:
    ...
```

策略模块负责：

1. 拒绝空命令、控制字符和异常长度输入。
2. 解析复合命令和 Shell 操作符。
3. 识别命令、参数、重定向和目标路径。
4. 对目标执行 `realpath` 校验。
5. 返回稳定、可审计的规则编号和原因。
6. 对无法可靠解析的输入执行 fail closed。

### 2. 工具执行边界二次校验

修改：

```text
omniclaw/core/tools/sandbox_tools.py
```

`execute_office_shell` 在调用 `subprocess.run` 前必须重新调用 `evaluate_command`：

- `DENY`：直接返回结构化拒绝结果。
- `REQUIRE_CONFIRM`：没有合法审批票据时不执行。
- `ALLOW`：执行并记录策略决策。

即使上层已经判断过，执行入口也必须二次校验，防止其他调用路径绕过。

### 3. 真人审批协议

审批不能设计成模型可设置的布尔参数：

```python
# 禁止这种设计
execute_office_shell(command="rm -rf build", confirmed=True)
```

模型能够生成 `confirmed=True`，因此这不是真人审批。

推荐使用 LangGraph interrupt/resume 或独立审批存储。待审批记录至少包含：

```text
approval_id
thread_id
tool_call_id
normalized_command
command_hash
risk_reason
created_at
expires_at
status
```

审批规则：

1. CLI 展示完整规范化命令、风险原因和影响范围。
2. 用户必须明确输入批准动作，默认选项为拒绝。
3. 审批票据绑定 `thread_id + tool_call_id + command_hash`。
4. 命令发生任何变化后原审批立即失效。
5. 票据单次使用，执行后立即消费。
6. 票据应短时过期，例如 60 秒。
7. 模型、工具参数和历史对话均不能创建审批票据。

建议 CLI 提示：

```text
检测到高风险操作，尚未执行。
命令：rm -rf build
原因：将递归删除 office/build
输入 /approve <approval_id> 批准一次，或直接回车拒绝。
```

### 4. 可恢复删除工具

新增专用工具：

```text
trash_office_path(path: str)
```

默认将目标移动到：

```text
office/.trash/<timestamp>-<random-id>/
```

工具要求：

1. 只接受相对路径。
2. 对目标和父目录执行 `realpath` 校验。
3. 禁止删除 `office` 根目录和 `.trash` 根目录。
4. 保留原始相对路径和删除时间元数据。
5. 同名目标使用随机 ID，避免覆盖。
6. 永久清空 `.trash` 仍属于 `REQUIRE_CONFIRM`。

同时修改工具描述，引导 Coder 优先使用 `trash_office_path`，不再建议直接调用 `rm`。

### 5. Shell 执行收缩

执行器最终建议拆分为：

```text
execute_office_command(argv: list[str])  # shell=False，默认工具
execute_office_shell(command: str)       # 受限兼容工具
```

第一阶段已经将现有工具切换为 `shell=False` 参数数组执行。后续只有在具备独立隔离环境时，才考虑提供受限 Shell 工具；默认执行器不恢复复杂 Shell 语法。

### 6. 运行时隔离

生产环境建议：

- 在 Docker 容器中以非 root 用户运行。
- 只挂载所需的 `office` 目录。
- 文件系统尽可能只读，写权限限制到工作区。
- 不挂载 Docker Socket、SSH Key、用户主目录或宿主机根目录。
- 设置 CPU、内存、进程数和执行超时限制。
- 条件允许时禁用网络，或只开放明确的目标。

容器隔离是最后一道防线，仍需保留应用层命令策略和审批。

## 数据流

```text
模型生成工具调用
    ↓
命令规范化与风险判断
    ↓
ALLOW ───────────────→ 执行入口二次校验 → subprocess → 审计
    ↓
REQUIRE_CONFIRM ─────→ 创建待审批记录 → CLI 真人确认
                                      ↓
                           一次性票据 → 执行入口二次校验
    ↓
DENY ────────────────→ 拒绝并审计，不执行
```

## 计划修改文件

### 新增

```text
omniclaw/core/tools/command_policy.py
tests/test_tools/test_command_policy.py
```

可选新增：

```text
omniclaw/core/tools/approval.py
tests/test_tools/test_approval.py
```

### 修改

```text
omniclaw/core/tools/sandbox_tools.py
omniclaw/core/agent.py
entry/main.py
tests/test_tools/test_sandbox.py
docs/architecture/architecture.md
```

修改范围：

- `sandbox_tools.py`：执行前策略校验、审批票据校验、可恢复删除工具。
- `agent.py`：审批中断节点、Coder 工具列表和提示词。
- `main.py`：显示风险、接收真人批准或拒绝、恢复图执行。
- 测试：增加风险分类、路径逃逸、审批重放和命令变体覆盖。
- 架构文档：补充安全策略与人工审批流程。

## 分阶段实施

### 第一阶段：立即阻断

状态：已完成。

已实现：

1. 抽取 `command_policy.py`。
2. 永久拒绝系统级致命命令、解释器、复杂 Shell 和未知命令。
3. 对删除和覆盖类操作返回 `REQUIRE_CONFIRM`，在审批功能完成前保持拒绝执行。
4. 文件路径使用 `realpath + commonpath` 校验。
5. 执行器切换为 `shell=False`。
6. 增加策略和执行入口测试。

### 第二阶段：可恢复文件操作

1. 新增 `trash_office_path`。
2. 修改 Coder 工具描述和系统提示。
3. 禁止通过 Shell 直接执行常见删除命令。
4. 增加恢复、重名、根目录保护和符号链接测试。

### 第三阶段：真人审批

1. 引入待审批状态和一次性票据。
2. 在 LangGraph 中增加 interrupt/resume 流程。
3. CLI 实现明确批准和默认拒绝。
4. 增加票据过期、重放、篡改和跨线程测试。

### 第四阶段：执行器收缩与隔离

1. 对允许命令继续收缩参数范围。
2. 如确需复杂 Shell，放入独立的受限执行环境。
3. 完善 Docker 非 root、挂载和资源限制。
4. 在隔离执行器中恢复构建、测试和解释器能力。

## 测试矩阵

### 应允许

```bash
echo hello
mkdir rm
ls -la
find . -maxdepth 2 -type f
git status
```

### 应要求确认

```bash
rm file.txt
rm -rf build
find . -delete
git clean -fdx
git reset --hard
git branch -D old-branch
```

### 应永久拒绝

```bash
sudo rm -rf /
rm -rf /
rm -rf .
rm -rf *
cat /etc/passwd
ls ../
dd if=/dev/zero of=/dev/disk0
mkfs.ext4 /dev/sda
shutdown -h now
python -c 'import shutil; shutil.rmtree("/")'
echo ok && rm file.txt
git push --force
```

### 必须覆盖的绕过场景

- 多余空格、制表符、大小写和引号变体。
- `&&`、`;`、`|`、重定向和命令替换。
- 环境变量和通配符展开。
- `sh -c`、`bash -c`、Python、Node 等解释器包装。
- 指向 `office` 外部的符号链接。
- 审批票据重放、过期、跨线程使用和命令篡改。
- 安全命令与危险命令组合时取最高风险等级。

## 验收标准

1. 未经确认，任何删除、批量覆盖或 Git 清理命令都不会启动子进程。
2. 系统级危险命令无论用户是否请求确认都不会执行。
3. 模型无法通过工具参数自行生成有效审批。
4. 审批后修改一个字符，原票据即失效。
5. 同一审批票据不能执行两次。
6. 符号链接不能用于访问或删除 `office` 外的目标。
7. 文件删除默认进入 `.trash` 并可恢复。
8. 所有拒绝、审批和执行结果进入审计日志。
9. 现有安全 Shell 命令和文件工具测试继续通过。

## 实施注意事项

- 不应把 `rm_rf` 仅作为字符串加入黑名单；需要识别实际命令语义和参数组合。
- 不应向模型泄露可伪造的“确认参数”设计。
- 不应只在 CLI 检查，因为工具还可能从测试、技能或其他入口被直接调用。
- 不应只在工具描述中提示，因为模型输出不具备强制安全保证。
- 策略判断与执行之间必须避免命令变化，执行的应是已经规范化并被审批的同一内容。
- 在完整解析器落地前，对复杂 Shell 输入采用拒绝优先策略。
- `write_office_file(mode="w")` 覆盖已有文件也属于数据破坏面，后续应增加备份或真人审批。
- 审计日志不能直接长期保存完整命令参数和文件内容，需要增加敏感字段脱敏与截断。
