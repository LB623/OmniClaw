# Bocha Web Search 接入计划

## Context

OmniClaw 当前是 Supervisor-Worker 多智能体架构。`Researcher` 负责只读分析和信息检索，已有工具包括 `read_office_file`、`list_office_files`。下一步可以把外部网页检索能力接入 `Researcher`，让它在回答需要最新信息、公开资料、技术文档或新闻动态的问题时调用 `web_search`。

本计划选择博查 Bocha AI Search API 作为第一版 Web Search Provider。核心原则是：**Bocha 是可选能力，不是 OmniClaw 启动的硬依赖**。这样项目推到 GitHub 后，其他用户即使没有 Bocha API Key，也可以正常安装、运行、测试基础功能。

## 目标

1. 新增 `web_search` 工具，给 `Researcher` 使用。
2. 默认搜索 Provider 使用 `bocha`。
3. 不提交任何真实 API Key。
4. 缺少 `BOCHA_API_KEY` 时，工具调用返回清晰错误，不导致程序启动失败。
5. 单元测试不依赖真实网络和真实 Bocha 额度。
6. 文档说明开源用户如何配置自己的 Bocha Key。

## 非目标

1. 不在第一版实现复杂的多搜索引擎调度。
2. 不让 Coder 默认获得联网搜索能力。
3. 不把 Bocha 结果直接写入本地文件。
4. 不在测试中调用真实 Bocha API。
5. 不把搜索结果缓存、网页全文抓取、RAG 入库放进第一版。

## 开源分发风险与处理

| 风险 | 影响 | 处理方式 |
|------|------|----------|
| 误提交 API Key | 密钥泄露、额度被滥用 | `.env` 加入 `.gitignore`，只提交 `.env.example` |
| 用户没有 Bocha Key | 工具调用失败 | 只在调用 `web_search` 时检查 key，并返回配置提示 |
| CI 没有网络或 Key | 测试失败 | 测试 mock Bocha HTTP 响应 |
| Bocha API 响应字段变化 | 工具格式化失败 | 封装在单独模块，字段读取使用容错逻辑 |
| 搜索结果质量不稳定 | Agent 回答不稳定 | 工具返回标题、URL、摘要、发布时间等结构化信息，提示模型引用来源 |

## 环境变量设计

新增 `.env.example` 示例：

```env
WEB_SEARCH_PROVIDER=bocha
BOCHA_API_KEY=
WEB_SEARCH_MAX_RESULTS=5
```

约定：
- `WEB_SEARCH_PROVIDER`：第一版默认 `bocha`，为后续扩展智谱、百度千帆等 Provider 留入口。
- `BOCHA_API_KEY`：用户自己的 Bocha API Key。
- `WEB_SEARCH_MAX_RESULTS`：默认搜索结果数，缺省为 `5`。

`.env` 必须保持本地私有，不进入 Git。

## 依赖方案

第一版建议直接使用 HTTP 客户端调用 Bocha REST API，不引入额外搜索 SDK。

推荐依赖：

```txt
httpx>=0.27.0
```

理由：
- 依赖少，接口透明。
- mock 测试简单。
- 后续切换或扩展 Provider 时，不被某个 SDK 绑定。

如果项目已有 `requests` 并且不希望新增依赖，也可以复用 `requests`。但从异步 Agent 架构长期看，`httpx` 更适合后续扩展异步调用。

## 工具接口设计

新增文件：

```text
omniclaw/core/tools/web_search.py
```

工具签名：

```python
@omniclaw_tool
def web_search(query: str, max_results: int = 5) -> str:
    """Search the web for recent or external information using Bocha."""
```

行为约定：

1. `query` 为空时返回参数错误。
2. `max_results` 限制在 `1-10`，避免一次调用返回过多内容。
3. 没有 `BOCHA_API_KEY` 时返回：

```text
web_search requires BOCHA_API_KEY. Add it to .env or your environment before using web search.
```

4. `WEB_SEARCH_PROVIDER` 不是 `bocha` 时，返回明确的 unsupported provider 错误。
5. Bocha 请求失败时返回简洁错误，不抛出未捕获异常。
6. 正常结果包含 title、url、summary/snippet、publish_time/source 等可用字段。

推荐返回格式：

```text
1. Title
   URL: https://example.com
   Source: example.com
   Published: 2026-06-08
   Snippet: ...

2. Title
   URL: https://example.org
   Source: example.org
   Published: unknown
   Snippet: ...
```

## Bocha Provider 封装

第一版可以先在 `web_search.py` 内部实现私有函数，避免过早抽象：

```python
def _search_bocha(query: str, max_results: int) -> str:
    ...
```

如果后续接入智谱、百度千帆，再拆成：

```text
omniclaw/core/tools/search_providers/
  __init__.py
  bocha.py
  zhipu.py
  qianfan.py
```

第一版不用提前拆目录，保持改动集中。

## Worker 接入位置

修改 `omniclaw/core/agent.py`：

```python
from .tools.web_search import web_search

WORKER_TOOL_GROUPS = {
    "researcher": [
        read_office_file,
        list_office_files,
        web_search,
    ],
}
```

`Researcher` 系统提示同步更新：

- 可以搜索公开网页信息。
- 搜索结果需要保留来源 URL。
- 如果问题只涉及本地文件，优先读文件，不要无意义联网。
- 如果用户要求最新信息，优先使用 `web_search`。
- 回答基于搜索结果时，需要说明信息来自搜索结果，不把搜索片段当作模型内置知识。

## Supervisor 路由调整

Supervisor 的路由说明需要把“外部资料/最新信息/网页搜索”归入 `researcher`：

```text
- researcher: 读取文件、分析内容、搜索网页、回答基于资料的问题
```

路由规则补充：

```text
2. 文件分析 / 外部资料查询 / 最新信息搜索 -> researcher
```

## 文件改动清单

### 1. `omniclaw/core/tools/web_search.py` — 新增

- 实现 Bocha REST 调用。
- 读取 `WEB_SEARCH_PROVIDER`、`BOCHA_API_KEY`、`WEB_SEARCH_MAX_RESULTS`。
- 处理缺 key、空 query、请求失败、空结果。
- 将 Bocha 原始响应压缩成适合 LLM 阅读的文本。

### 2. `omniclaw/core/agent.py` — 微调

- 导入 `web_search`。
- 加入 `WORKER_TOOL_GROUPS["researcher"]`。
- 更新 `Researcher` prompt。
- 更新 Supervisor 路由说明。

### 3. `requirements.txt` — 微调

- 加入 `httpx>=0.27.0`，除非项目决定复用已有 HTTP 客户端。

### 4. `.env.example` — 微调

- 增加 `WEB_SEARCH_PROVIDER=bocha`。
- 增加 `BOCHA_API_KEY=`。
- 增加 `WEB_SEARCH_MAX_RESULTS=5`。

### 5. `README.md` — 微调

- 增加 Web Search 配置说明。
- 明确 Bocha 是可选能力。
- 说明没有 Bocha Key 时，除 `web_search` 外的功能仍可使用。
- 说明开源用户需要到 Bocha 开放平台申请自己的 API Key。

### 6. `tests/test_tools/test_web_search.py` — 新增

- 测试缺少 `BOCHA_API_KEY`。
- 测试空 query。
- 测试 max_results 边界。
- 测试 unsupported provider。
- mock 成功响应。
- mock API 错误响应。
- mock 空结果响应。

### 7. `tests/test_multi_agent.py` — 微调

- 验证 `Researcher` 包含 `web_search`。
- 验证 `Coder` 不包含 `web_search`。
- 验证 `General` 不包含 `web_search`。

## 实现步骤

| 步骤 | 内容 | 验收 |
|------|------|------|
| 1 | 新增 `web_search.py`，实现参数校验和缺 key 处理 | 无 key 时工具返回可读错误 |
| 2 | 接入 Bocha HTTP 调用 | mock 成功响应能格式化输出 |
| 3 | 加入 Researcher 工具组 | `Researcher` tool list 包含 `web_search` |
| 4 | 更新 prompt 和 supervisor 路由说明 | 搜索类任务路由到 `researcher` |
| 5 | 更新 `.env.example`、`README.md`、`requirements.txt` | 开源用户能按文档配置 |
| 6 | 增加 mock 测试 | 不需要真实 key，测试稳定通过 |
| 7 | 全量测试 | `pytest tests/ -v` 通过 |

## 验收标准

### 自动化验收

```bash
python3 -m pytest tests/test_tools/test_web_search.py -v
python3 -m pytest tests/test_multi_agent.py -v
python3 -m pytest tests/ -v
```

### 手动验收

1. 未配置 `BOCHA_API_KEY`：
   - OmniClaw 正常启动。
   - 普通聊天、文件读写、计算、定时任务正常。
   - 用户请求联网搜索时，返回清晰配置提示。

2. 已配置 `BOCHA_API_KEY`：
   - 用户问“查一下 LangGraph 最近有什么更新”。
   - Supervisor 路由到 `Researcher`。
   - `Researcher` 调用 `web_search`。
   - 最终回答包含关键信息和来源 URL。

3. 测试环境：
   - 不需要真实 Bocha Key。
   - 不需要真实网络。
   - 不消耗 Bocha 额度。

## 推荐实现顺序

先实现工具本身和测试，再接入 Agent。

原因：
- `web_search` 是边界最清楚的外部服务封装。
- 先把缺 key、错误响应、结果格式化处理稳，再让 Agent 调用，调试成本更低。
- mock 测试先建立好，后续改 prompt 或路由不影响外部 API 可靠性。

## 后续扩展

1. 增加智谱 Web Search Provider：`WEB_SEARCH_PROVIDER=zhipu`。
2. 增加百度千帆搜索 Provider：`WEB_SEARCH_PROVIDER=qianfan`。
3. 增加搜索结果缓存，减少重复查询和额度消耗。
4. 增加 `include_domains` / `exclude_domains` 参数。
5. 对搜索结果做去重、截断和来源可信度排序。
6. 在最终回答中强制引用 URL，提升可追溯性。
