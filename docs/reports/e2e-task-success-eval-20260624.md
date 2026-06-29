# OmniClaw 复杂任务成功率评测基线

> 日期：2026-06-24
> 类型：确定性 e2e 评测 + 真实 LLM 小样本 smoke
> 确定性脚本：`venv/bin/python -m evals.e2e_task_success`
> 真实 LLM 脚本：`venv/bin/python -m evals.live_e2e_task_success`

## 1. 评测目的

此前 `evals.runtime_metrics` 证明的是上下文预算、工具协议链、预算拦截和协议泄漏
检测等运行时正确性，不能表述为复杂任务回答成功率。

本评测新增 e2e 任务成功率 harness，用固定任务、工具 fixture 和规则判定来定义复杂
任务成功率口径。它分为两层：

- 确定性基线：使用 `scripted_oracle`，验证 OmniClaw 本地运行时、工具执行、预算拦截
  和判定标准本身是否稳定；
- 真实 LLM smoke：使用当前 `.env` 中的 `deepseek/deepseek-v4-flash`，验证真实模型在
  固定 fixture 任务上能否完成工具调用、失败恢复和最终回答。

## 2. 任务集

当前包含 5 类任务：

| 任务 | 验证点 |
| --- | --- |
| `multi_file_synthesis` | 多文件读取、计算与最终事实归纳 |
| `duplicate_fetch_control` | 重复 HTTPS 抓取被拦截后，基于已有证据收敛 |
| `cross_turn_constraint` | 跨轮约束保持，不输出禁止措辞 |
| `tool_failure_recovery` | 工具失败后改用备用证据，并说明限制 |
| `fetch_budget_exhaustion` | HTTPS 次数预算耗尽后标注未确认事项 |

每个任务按以下规则判定：

- 最终答案必须包含关键事实；
- 必要工具必须实际执行；
- 禁止措辞不能出现在最终答案；
- 预期预算拦截 marker 必须出现；
- 预期工具异常 marker 必须出现。

## 3. 确定性基线结果

```json
{
  "model_under_test": "scripted_oracle",
  "live_llm_calls": 0,
  "tasks": 5,
  "passed_tasks": 5,
  "task_success_rate_pct": 100.0,
  "criteria_total": 25,
  "criteria_passed": 25,
  "criteria_pass_rate_pct": 100.0
}
```

测试命令：

```bash
venv/bin/python -m pytest tests/test_core/test_runtime_metrics_eval.py -q
```

结果：`5 passed in 2.83s`

## 4. 真实 LLM Smoke 结果

命令：

```bash
venv/bin/python -m evals.live_e2e_task_success
```

当前结果：

```json
{
  "provider": "deepseek",
  "model": "deepseek-v4-flash",
  "live_llm_calls": 14,
  "tasks": 5,
  "passed_tasks": 5,
  "task_success_rate_pct": 100.0,
  "criteria_total": 45,
  "criteria_passed": 45,
  "criteria_pass_rate_pct": 100.0
}
```

真实 LLM smoke 的 5 个任务全部通过：

- 多文件读取 + 计算 + 归纳；
- 重复 HTTPS URL 被预算层拦截后收敛；
- 跨轮约束保持并基于 fixture 文件回答；
- 主文件读取失败后改用备用文件，并说明限制；
- 第 4 次 HTTPS 抓取因预算耗尽被拦截后，标注未确认事项。

本脚本额外检查：

- 非预期预算拦截不能出现；
- 非预期工具异常不能出现；
- 模型输出不能泄漏 DSML / tool protocol 标记；
- 运行时不能抛异常。

## 5. 可安全引用的表述

可以写：

> 补充复杂任务 e2e 评测 harness，覆盖多文件综合、跨轮约束保持、工具失败恢复、
> 重复抓取拦截和预算耗尽收敛 5 类任务；在脚本化模型基线下，5/5 任务与 25/25
> 判定项通过，用于固定任务成功率口径和回归验证运行时链路。

可以写：

> 在同一任务集上接入真实 `deepseek-v4-flash` smoke 验证，14 次真实 LLM 调用完成
> 5/5 个固定 fixture 复杂任务，45/45 个规则判定项通过。

不建议写：

> 复杂任务真实回答成功率 100%，可泛化到开放任务。

原因：当前真实 LLM 评测是 5 个固定 fixture 任务的小样本 smoke，证明当前模型在该
固定任务集上通过，不证明开放复杂任务或生产场景的泛化成功率。

## 6. 后续扩展方案

若要得到更强的真实复杂任务成功率，需要继续扩展任务集，并记录：

- provider / model / temperature；
- 每个任务是否通过规则判定；
- 必要工具调用是否发生；
- 失败样例和人工复核结论；
- 至少固定 20-50 个任务后再报告更有代表性的 success rate。
