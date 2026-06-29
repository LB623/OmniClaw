# OmniClaw 运行时指标评测报告

> 后续近 1M 上下文评测见
> [near-window-context-eval-20260622.md](near-window-context-eval-20260622.md)。
> 本文的 12K 数据保留为极限压缩历史基线。

> 日期：2026-06-16
> 类型：确定性本地评测，不调用真实 LLM
> 确定性脚本：`python3 -m evals.runtime_metrics`
> 真实 API 脚本：`python3 -m evals.live_api_metrics`
> 回归测试：`python3 -m pytest tests/test_core/test_runtime_metrics_eval.py -q`

## 1. 评测边界

确定性评测验证 OmniClaw 本地运行时能力：

- 12K Token Budget 下的上下文裁剪效果；
- `HumanMessage -> AIMessage(tool_calls) -> ToolMessage` 工具协议链完整性；
- 工具预算拦截是否错误计费；
- 预算拦截是否污染下一用户轮次；
- DSML/tool protocol 标记是否能被检测。

真实 API 评测在确定性裁剪后，将 8 个超预算样本各重复 3 轮发送给
`.env` 中的 `deepseek/deepseek-v4-flash`，要求模型只返回短 JSON，用于验证：

- 压缩后的真实消息序列可被 API 接收；
- 多次调用不输出 DSML、tool_calls、invoke 或 XML 工具协议标记。

本评测不衡量真实模型任务完成质量，也不应被表述为“真实长对话任务成功率”。

## 2. 当前结果

```json
{
  "context_budget": {
    "samples": 8,
    "budget_compliance_rate_pct": 100.0,
    "tool_chain_integrity_rate_pct": 100.0,
    "mean_raw_tokens": 185016.88,
    "mean_trimmed_tokens": 7668.25,
    "mean_token_savings_pct": 95.09,
    "min_token_savings_pct": 90.92
  },
  "tool_budget": {
    "assertions": 7,
    "passed_assertions": 7,
    "pass_rate_pct": 100.0,
    "charged_units_after_blocked_batch": 4,
    "expected_units_from_executed_calls": 4,
    "blocked_batch_extra_charged_units": 0,
    "new_turn_phase": "normal"
  },
  "protocol_guard": {
    "leak_samples": 4,
    "detected_leak_samples": 4,
    "detection_rate_pct": 100.0,
    "clean_samples": 3,
    "false_positive_samples": 0,
    "false_positive_rate_pct": 0.0
  }
}
```

## 3. 真实 API 多轮结果

```json
{
  "provider": "deepseek",
  "model": "deepseek-v4-flash",
  "repeats": 3,
  "samples_per_repeat": 8,
  "api_calls": 24,
  "successful_calls": 24,
  "failed_calls": 0,
  "success_rate_pct": 100.0,
  "protocol_clean_rate_pct": 100.0,
  "mean_latency_ms": 1403.53,
  "max_latency_ms": 1861.79
}
```

真实 API 输入 token 范围：`5,200` 到 `11,200`，均低于 12K 预算。

> 注意：第一次在受限沙箱内运行时，24 次调用均返回 `APIConnectionError`。
> 放开网络权限后，同一脚本 24 次真实 API 调用全部通过。

## 4. 可安全引用的简历表述

可以写：

> 设计并实现基于 Token Budget 的上下文压缩评测集，在 8 个超预算长对话压力样本中，12K token 预算合规率 100%，平均输入 token 节省 95.09%，工具调用协议链完整率 100%；使用真实 DeepSeek API 重复 3 轮验证压缩后消息序列，24/24 次调用成功且未出现工具协议泄漏。

可以写：

> 为工具预算与协议泄漏治理补充确定性评测：预算拦截计费、跨轮隔离、DSML/tool protocol 标记检测均通过回归测试。

不建议写：

> 长对话真实任务成功率从 65% 提升到 95%+。

原因：当前评测只覆盖运行时上下文预算和协议完整性，不覆盖真实 LLM 多任务完成质量。
