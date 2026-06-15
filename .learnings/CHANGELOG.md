{"ts":"2026-06-09","action":"add","id":"LRN-20260609-001","file":"LEARNINGS.md","summary":"记录安全修复必须重建并验证 Docker 镜像"}
{"ts":"2026-06-09","action":"add","id":"LRN-20260609-002","file":"LEARNINGS.md","summary":"记录定时内部事件应绕过 LLM 路由"}
{"ts":"2026-06-09T19:16:17+08:00","action":"add","type":"learning","id":"LRN-20260609-003","summary":"分离 Docker Python 依赖层并挂载源码，避免每次改代码重复下载依赖"}
{"ts":"2026-06-09T20:07:00+08:00","action":"add","type":"learning","id":"LRN-20260609-004","summary":"Compose 开发入口必须确认从挂载目录加载源码，而不是运行旧 wheel"}
{"ts":"2026-06-09T19:24:00+08:00","action":"add","type":"learning","id":"LRN-20260609-004","summary":"prompt_toolkit 流式 token 应走 formatted output，避免 stdout 缓冲和 ANSI 泄漏"}
{"ts":"2026-06-10","action":"add","type":"learning","id":"LRN-20260610-001","summary":"自定义工具测试必须验证工具真实进入模型 bind_tools"}
{"ts":"2026-06-11","action":"add","type":"learning","id":"LRN-20260611-001","summary":"README 的 Provider 支持范围必须对照 CLI、Provider 工厂和依赖声明"}
{"ts":"2026-06-11","action":"add","type":"learning","id":"LRN-20260611-002","summary":"Agent 项目 README 应在首页前半部分突出上下文、安全和扩展机制"}
{"ts":"2026-06-12T15:23:48+08:00","action":"add","type":"learning","id":"LRN-20260612-001","summary":"Event 调度应先清除信号再查询截止时间，避免丢失唤醒"}
{"ts":"2026-06-12T15:31:58+08:00","action":"add","type":"learning","id":"LRN-20260612-002","summary":"命名兼容 Provider 必须隔离 Base URL，避免全局变量跨厂商污染"}
{"ts":"2026-06-12T15:52:00+08:00","action":"add","type":"error","id":"ERR-20260612-001","summary":"项目 Shell 和 venv 均未安装 pytest，测试入口需显式定位"}
{"ts":"2026-06-12T16:02:00+08:00","action":"resolve","type":"error","id":"ERR-20260612-001","summary":"通过 venv Python 模块入口安装 pytest 并完成全量测试"}
{"ts":"2026-06-12T16:12:00+08:00","action":"add","type":"learning","id":"LRN-20260612-003","summary":"异步 producer 暴露取消前必须先进入运行态，避免结束哨兵丢失"}
{"ts":"2026-06-13T19:42:32+08:00","action":"add","type":"learning","id":"LRN-20260613-001","summary":"写文件型动态 Skill 应使用说明模式调用内置文件工具"}
{"ts":"2026-06-13T20:00:00+08:00","action":"add","type":"learning","id":"LRN-20260613-002","summary":"SSRF 防护应仅对域名解析结果兼容 Clash Fake-IP 网段"}
{"ts":"2026-06-13T20:30:00+08:00","action":"add","type":"learning","id":"LRN-20260613-003","summary":"工具预算耗尽后应完全禁用工具并拦截内部协议泄漏"}
{"ts":"2026-06-13T20:40:00+08:00","action":"add","type":"learning","id":"LRN-20260613-004","summary":"强制最终回答前必须压平工具历史，不能只靠提示词阻止协议泄漏"}
{"ts":"2026-06-13T19:55:10+08:00","action":"add","type":"learning","id":"LRN-20260613-003","summary":"prompt_toolkit 补全菜单必须预留终端布局高度"}
{"ts":"2026-06-13T20:33:23+08:00","action":"add","type":"learning","id":"LRN-20260613-005","summary":"终端监控应显示最新事件并保持历史回放到实时跟随的游标连续"}
{"ts":"2026-06-13T20:39:11+08:00","action":"add","type":"learning","id":"LRN-20260613-006","summary":"新对话应通过唯一 thread_id 隔离 checkpoint 并保留线程外状态"}
{"ts":"2026-06-13T20:43:20+08:00","action":"add","type":"learning","id":"LRN-20260613-007","summary":"长运行监控器应动态跟随当前线程指针并重置界面状态"}
{"ts":"2026-06-13T20:49:00+08:00","action":"add","type":"learning","id":"LRN-20260613-008","summary":"监控界面必须区分日志监听健康与主程序在线状态"}
{"ts":"2026-06-15T09:39:43+08:00","action":"add","type":"learning","id":"LRN-20260615-001","summary":"可恢复删除必须同时校验目标路径和回收站写入边界"}
{"ts":"2026-06-15T10:02:55+08:00","action":"add","type":"learning","id":"LRN-20260615-002","summary":"容器镜像准备应与用户代码执行超时分离"}
{"ts":"2026-06-15T18:00:00+08:00","action":"add","type":"error","id":"ERR-20260615-001","summary":"沙箱默认权限阻止写入 Git refs，需通过受控权限完成分支创建"}
{"ts":"2026-06-15T18:00:00+08:00","action":"resolve","type":"error","id":"ERR-20260615-001","summary":"受控权限重试后成功创建发布分支"}
