{"ts":"2026-06-09","action":"add","id":"LRN-20260609-001","file":"LEARNINGS.md","summary":"记录安全修复必须重建并验证 Docker 镜像"}
{"ts":"2026-06-09","action":"add","id":"LRN-20260609-002","file":"LEARNINGS.md","summary":"记录定时内部事件应绕过 LLM 路由"}
{"ts":"2026-06-09T19:16:17+08:00","action":"add","type":"learning","id":"LRN-20260609-003","summary":"分离 Docker Python 依赖层并挂载源码，避免每次改代码重复下载依赖"}
{"ts":"2026-06-09T20:07:00+08:00","action":"add","type":"learning","id":"LRN-20260609-004","summary":"Compose 开发入口必须确认从挂载目录加载源码，而不是运行旧 wheel"}
{"ts":"2026-06-09T19:24:00+08:00","action":"add","type":"learning","id":"LRN-20260609-004","summary":"prompt_toolkit 流式 token 应走 formatted output，避免 stdout 缓冲和 ANSI 泄漏"}
{"ts":"2026-06-10","action":"add","type":"learning","id":"LRN-20260610-001","summary":"自定义工具测试必须验证工具真实进入模型 bind_tools"}
