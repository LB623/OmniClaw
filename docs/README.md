# OmniClaw 文档索引

本目录按文档用途分类。新增文档应放入对应分类，避免计划、实施结果和
使用指南混在同一层级。

## 架构

- [系统架构](architecture/architecture.md)：核心模块、运行流程和数据存储设计。

## 使用指南

- [Docker 开发与隔离测试](guides/docker.md)：镜像构建、源码挂载、运行测试和数据卷管理。

## 实施计划

- [历史流式输出实施计划（旧 LangGraph 架构）](plans/streaming-output-plan.md)
- [Supervisor-Worker 改造计划](plans/supervisor-worker-plan.md)
- [单 Agent 架构改造计划](plans/single-agent-refactor-plan.md)
- [Bocha Web Search 接入计划](plans/web-search-bocha-plan.md)
- [危险命令安全加固计划](plans/dangerous-command-safety-plan.md)
- [真人审批功能实施计划](plans/human-approval-plan.md)

## 方案评审

- [危险命令安全加固方案评审](reviews/dangerous-command-safety-plan-review.md)

## 实施报告

- [危险命令安全加固实施结果](reports/dangerous-command-safety-implementation-result.md)
- [P0 运行时加固实施报告](reports/p0-runtime-hardening-20260612.md)：SQLite 动态调度、Provider、计算器、日志和文件写入加固。
- [P1 运行时架构改造实施报告](reports/p1-runtime-architecture-20260612.md)：执行后端、Skill 清单、异步取消、Token Budget 和 Artifact。
- [工具预算运行时修复报告（2026-06-15）](reports/tool-budget-runtime-fix-20260615.md)：实际执行计费、预算拦截收尾、当前轮证据隔离和终端合并提示。
- [运行时指标评测报告（2026-06-16）](reports/runtime-metrics-eval-20260616.md)：上下文压缩、工具预算和协议泄漏检测的确定性指标。
- [手写 Agent Loop 重构报告（2026-06-16）](reports/manual-agent-loop-refactor-20260616.md)：移除 LangGraph 图执行、ToolNode 和 checkpoint 依赖，改为项目内显式 loop 与 SQLite state store。
- [全链流式输出实施报告（2026-06-22）](reports/full-chain-streaming-20260622.md)：模型 chunk、手写 loop、类型化事件与 Rich Live 终端渲染。
- [可恢复上下文归档与预算包络实施报告（2026-06-22）](reports/context-envelope-archive-20260622.md)：模型窗口硬包络、压缩观测、归档后移除与恢复验证。
- [近 1M 上下文压力评测（2026-06-22）](reports/near-window-context-eval-20260622.md)：700K–1.1M 本地压力样本与两次真实 DeepSeek API 验证。
- [长上下文任务成功率评测（2026-06-29）](reports/long-context-task-success-eval-20260629.md)：700K–1.1M 固定任务样本，验证历史事实召回、工具结果复用、跨轮约束保持和长期画像遵循。

## 故障复盘

- [Docker 旧代码与 REPL 输出异常复盘](incidents/docker-cli-stale-code-and-repl-output-incident.md)

## 分类约定

| 目录 | 用途 |
| --- | --- |
| `architecture/` | 当前系统架构和长期设计说明 |
| `guides/` | 可直接执行的安装、开发和运维指南 |
| `plans/` | 尚未实施或用于指导实施的技术方案 |
| `reviews/` | 对计划或实现方案的独立评审 |
| `reports/` | 已完成工作的实施结果和验收记录 |
| `incidents/` | 故障时间线、根因、修复和防复发措施 |

文档从计划进入实施后，不应直接覆盖原计划。实施结果应单独写入
`reports/`；出现用户可见故障时，应在 `incidents/` 中补充复盘。
