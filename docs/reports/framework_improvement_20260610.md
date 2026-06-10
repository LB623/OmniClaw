# OmniClaw 框架完善报告

> 日期：2026-06-10
> 范围：Provider 映射补全、工具错误结构化、死代码清理

## 一、Provider URL 映射补全

**文件**：`omniclaw/core/provider.py`

**问题**：CLI 配置向导已支持 deepseek/minimax/moonshot/siliconflow 厂商选择，但 provider.py 的 `COMPATIBLE_BASE_URLS` 字典中缺失对应映射，用户需手动配置 `OPENAI_API_BASE` 环境变量。

**变更**：补齐 4 个厂商的默认 API 地址：

| Provider | Base URL |
|----------|----------|
| deepseek | `https://api.deepseek.com/v1` |
| minimax | `https://api.minimax.chat/v1` |
| moonshot | `https://api.moonshot.cn/v1` |
| siliconflow | `https://api.siliconflow.cn/v1` |

同时按字母序重排了整个字典，消除新增条目随意插入的痕迹。

## 二、工具错误结构化

**文件**：
- `omniclaw/core/tools/base.py` — 新增 `ToolResult` 模型 + `make_error()` 工厂函数
- `omniclaw/core/tools/sandbox_tools.py` — 异常路径改造
- `omniclaw/core/tools/builtins.py` — 异常路径改造

**问题**：所有工具错误以纯字符串返回，Agent 无法可靠区分"权限拒绝"、"文件不存在"、"超时"等不同失败类型，容易做出错误的重试决策。

**设计**：

```python
class ToolResult(BaseModel):
    success: bool
    content: str
    error_type: Literal["permission", "not_found", "timeout", "validation", "execution_error"] | None

def make_error(error_type: str, message: str) -> str:
    return f"[ERROR|{error_type}] {message}"
```

- `make_error()` 返回纯字符串，对 LangChain 工具接口零侵入
- Agent 通过 `[ERROR|type]` 前缀即可区分错误类型
- 成功路径的返回值完全不改动，保持向后兼容

**沙箱工具 (sandbox_tools.py) 错误分类**：

| 场景 | error_type | 示例 |
|------|-----------|------|
| `_get_safe_path` 路径越权 | permission | `越权拦截：禁止使用绝对路径 '/etc/passwd'` |
| command_policy DENY | permission | `权限拒绝：命令不在允许列表中` |
| command_policy REQUIRE_CONFIRM | permission | `高风险命令尚未执行：rm 需要真人确认` |
| 文件不存在 | not_found | `文件不存在：missing.txt` |
| subprocess 超时 | timeout | `命令执行超时（60s）被熔断` |
| 其他运行时异常 | execution_error | `[Errno 28] No space left on device` |

**内置工具 (builtins.py) 错误分类**：

| 场景 | error_type | 示例 |
|------|-----------|------|
| 表达式非法 | validation | `计算出错，请检查表达式格式` |
| 时间格式错误 | validation | `设定失败：时间格式错误` |
| 时间早于当前 | validation | `设定失败：target_time 必须晚于当前时间` |
| 任务/文件不存在 | not_found | `删除失败：未找到 ID 为 xxx 的任务` |
| 文件读写异常 | execution_error | `写入任务队列异常` |

## 三、删除 OmniClawBaseTool 死代码

**文件**：`omniclaw/core/tools/base.py`

**问题**：`OmniClawBaseTool` 抽象类定义了 `_run` / `_arun` 接口，但实际所有工具都使用 `@omniclaw_tool` 装饰器，该类从未被继承使用。保留只会误导后续贡献者。

**变更**：移除 `OmniClawBaseTool` 类定义及相关 import (`ABC`, `abstractmethod`, `BaseTool`)，保留 `omniclaw_tool = tool` 别名。

## 影响范围

- **provider.py**：新增 4 行映射，无破坏性变更
- **base.py**：删除 10 行死代码，新增 20 行 `ToolResult` + `make_error`
- **sandbox_tools.py**：17 处错误返回路径改为 `make_error()`
- **builtins.py**：12 处错误返回路径改为 `make_error()`，1 处 import 修正

## 验证

```
pytest tests/ -v — 122 passed, 0 failed
```

所有现有测试无需修改，错误字符串仍包含原有关键词（"权限拒绝"、"计算出错"等），向后兼容。
