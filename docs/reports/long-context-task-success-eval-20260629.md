# OmniClaw 长上下文任务成功率评测

> 日期：2026-06-29
> 类型：确定性长上下文任务评测 + 真实 LLM smoke 入口
> 确定性脚本：`python3 -m evals.long_context_task_success`
> 真实 LLM 脚本：`python3 -m evals.live_long_context_task_success`

## 1. 评测目的

此前 `evals.runtime_metrics` 主要证明上下文预算、1M 窗口合规和工具调用链
完整性。这些是运行时正确性指标，但不能直接表述为“长上下文任务成功率”。

本评测新增面向任务结果的长上下文固定样本集：先构造 700K-1.1M Token 的
多轮 Agent 历史，再执行上下文裁剪和摘要/画像注入，最后检查压缩后的模型输入
是否仍保留完成任务所需的信息，并用规则判定任务是否通过。

## 2. 任务集

当前包含 5 类长上下文任务：

| 任务 | 原始 Token | 验证点 |
| --- | ---: | --- |
| `early_fact_recall` | 700,603 | 长对话后召回早期端口和提交格式约定 |
| `prior_tool_result_reuse` | 850,653 | 复用早期工具结果完成留存对比和增长率归纳 |
| `cross_turn_constraint` | 950,584 | 长对话后保持中文、不过度承诺、说明样本范围 |
| `task_continuation` | 1,100,584 | 继续早期未完成排查任务，定位下一步检查文件 |
| `profile_adherence` | 850,584 | 遵循长期画像组织面试回答，并区分 smoke 与泛化成功率 |

样本不是单条长文本，而是多轮 LangChain 消息轨迹。填充轮次交替包含普通 AI
回复和 `HumanMessage -> AIMessage(tool_calls) -> ToolMessage` 工具调用链，
用于同时压测历史事实保留、工具结果复用、跨轮约束保持和工具协议完整性。

## 3. 确定性结果

命令：

```bash
python3 -m evals.long_context_task_success
```

结果摘要：

```json
{
  "tasks": 5,
  "passed_tasks": 5,
  "task_success_rate_pct": 100.0,
  "source_visibility_rate_pct": 100.0,
  "compression_trigger_correct_rate_pct": 100.0,
  "model_window_compliance_rate_pct": 100.0,
  "tool_chain_integrity_rate_pct": 100.0,
  "criteria_total": 35,
  "criteria_passed": 35,
  "criteria_pass_rate_pct": 100.0
}
```

逐项结果：

| 任务 | 压缩后历史 | 完整请求估算 | 是否触发压缩 | 是否通过 |
| --- | ---: | ---: | :---: | :---: |
| `early_fact_recall` | 700,603 | 850,980 | 否 | 是 |
| `prior_tool_result_reuse` | 744,165 | 894,567 | 是 | 是 |
| `cross_turn_constraint` | 712,884 | 863,312 | 是 | 是 |
| `task_continuation` | 687,797 | 838,187 | 是 | 是 |
| `profile_adherence` | 744,164 | 894,607 | 是 | 是 |

## 4. 真实 LLM Smoke 入口

真实模型评测入口已补充：

```bash
python3 -m evals.live_long_context_task_success
```

该脚本复用同一批压缩后的长上下文样本，调用当前 `.env` 中配置的
`DEFAULT_PROVIDER` 和 `DEFAULT_MODEL`，再用同一套规则判定真实模型回答是否命中
关键事实、是否遵守约束、是否泄漏工具协议标记。

当前执行记录：

- 最终规则口径下，真实 `deepseek-v4-flash` 在余额耗尽前完成 3 个任务，3/3
  任务通过，15/15 判定项通过；
- 第 4、5 个任务因 provider 返回 `402 Insufficient Balance` 未完成，因此不能把
  当前 live smoke 表述为完整 5/5；
- 已完成的 3 类 live 任务覆盖早期事实召回、早期工具结果复用和跨轮约束保持；
- 完整 5 任务 live 指标需要补足 API 余额后重新运行同一命令生成。

可选控制项：

- `OMNICLAW_LIVE_LONG_CONTEXT_TASK_LIMIT`：限制真实 LLM 任务数量，默认 5；
- `OMNICLAW_LIVE_LONG_CONTEXT_MAX_TOKENS`：限制单次输出 token，默认 512。

## 5. 可安全引用的表述

可以写：

> 构建 700K-1.1M Token 长上下文任务评测集，覆盖历史事实召回、早期工具结果
> 复用、跨轮约束保持、长任务续做和长期画像遵循 5 类固定任务；在离线确定性
> 评测中 5/5 任务、35/35 判定项通过，压缩触发、1M 窗口合规和工具调用链
> 完整率均为 100%。

如果真实 LLM smoke 跑通后，可以补充：

> 在同一固定长上下文样本集上接入真实模型 smoke，统计真实模型的长上下文任务
> 成功率和关键事实召回率。

当前可保守补充：

> 真实 `deepseek-v4-flash` smoke 在余额耗尽前完成 3/3 个固定长上下文任务，
> 覆盖早期事实召回、早期工具结果复用和跨轮约束保持，15/15 个规则判定项通过；
> 完整 5 任务 live 指标需补足 API 余额后重跑。

不建议直接写：

> 真实开放任务长上下文成功率 100%。

原因：当前确定性结果证明的是固定样本下压缩后信息可见性、任务判定口径和运行时
不变量；真实 LLM smoke 仍是固定 fixture 小样本，不代表开放生产任务泛化准确率。
