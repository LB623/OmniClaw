# 可恢复上下文归档与预算包络实施报告

> 日期：2026-06-22
> 范围：准确预算包络、压缩观测、可恢复归档基础
> 未启用：Snip、类型化 Microcompact、自动归档召回、Autocompact

## 1. 问题

原实现只对历史消息执行 12K Token 裁剪，系统提示词、工具 schema、输出预留
和安全余量没有进入统一包络。旧消息生成摘要后直接通过 `RemoveMessage` 从活动
状态移除，缺少可验证的原始消息归档。

## 2. 实现

运行时现在区分两个预算：

- `OMNICLAW_CONTEXT_TOKEN_BUDGET`：历史消息上限，默认 12,000；保持
  `/token-budget` 的既有语义。
- `OMNICLAW_MODEL_CONTEXT_WINDOW`：完整模型窗口，默认 65,536。

有效历史预算计算为：

```text
min(
  configured_history_budget,
  model_context_window
  - system_prompt_tokens
  - tool_schema_tokens
  - output_reserve_tokens
  - safety_margin_tokens
)
```

每次模型调用前记录 `context_projection` 审计事件，包括原始和投影历史 Token、
工具 schema、输出预留、安全余量、摘要耗时、丢弃消息数量和预算合规状态。

新增 SQLite 表 `context_archive_segments`。被折叠消息必须具有稳定消息 ID，完整
序列化内容在活动状态删除前写入归档，并保存消息范围、摘要、Token 数和 SHA256。
归档失败时不执行删除。同一线程的相同消息段按 SHA256 去重。

## 3. 兼容边界

- 不修改 Provider、工具安全策略和工具预算。
- `/token-budget` 仍然只修改当前进程的历史消息预算。
- 不修改现有 `agent_threads.state_json` 数据结构。
- 大型工具结果仍由 Artifact 机制保存原文；上下文归档保存其活动消息描述。

## 4. 验证

覆盖以下行为：

- 固定请求成本被正确扣除；
- 环境配置非法时回退默认值；
- 无 ID 消息进入状态时获得稳定 ID；
- 归档消息可以完整反序列化；
- 重复归档不会生成重复段；
- 旧轮次归档成功后才从活动状态移除；
- 现有单 Agent、上下文预算和运行时指标测试保持通过。

最终回归：`python3 -m pytest -q`，`270 passed in 2.67s`。确定性运行时
评测保持 8/8 上下文预算合规、工具调用链完整率 100%，平均 Token 节省
95.09%。`git diff --check` 通过。
