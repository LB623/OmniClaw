# OmniClaw Skill URL 安装与 AI HOT 适配记录

日期：2026-06-13

## 背景

用户要求通过以下 URL 安装 Skill：

```text
https://aihot.virxact.com/aihot-skill/
```

原有 `skill-creator` 只能创建本地 Skill。OmniClaw 的 Shell 安全策略禁止执行
`curl`、`wget`、Python 解释器等高风险命令，因此 Agent 无法读取远程 Skill。

## 根因

1. OmniClaw 没有专用的 HTTPS 文本读取工具。
2. 直接放开 `curl` 或解释器会扩大 Shell 攻击面。
3. AI HOT 原始 Skill 使用 `curl` 调用 API，原样安装后仍无法在当前沙箱内运行。
4. 本机 Clash 类 DNS 将公网域名解析到 `198.18.0.0/15` Fake-IP 网段，常规 SSRF
   校验会误判为内网地址。

## 实现内容

### 1. 新增受限 HTTPS 文本工具

在 `omniclaw/core/tools/sandbox_tools.py` 新增 `fetch_https_text`：

- 仅允许 HTTPS。
- 仅允许默认端口 443。
- 禁止 URL 用户名和密码。
- 禁止 localhost、内网、链路本地和保留地址。
- 每次重定向重新执行 URL 和 DNS 安全校验。
- 禁用环境代理。
- 仅接受文本、Markdown、JSON 和 XML 响应。
- 默认最大响应体为 200000 字节，硬上限为 1000000 字节。
- 返回内容明确标记为“外部不可信文本”。
- 使用浏览器 User-Agent，并附带 `aihot-skill/0.2.0` 标识。

对于 Clash Fake-IP，仅允许“域名 DNS 解析结果”使用 `198.18.0.0/15`；用户直接输入
该网段 IP 时仍然拒绝。

### 2. 接入 Agent

在 `omniclaw/core/agent.py` 中：

- 将 `fetch_https_text` 加入默认工具集合。
- 在中英文系统提示中增加公开 HTTPS 文本读取能力。
- 明确外部内容是不可信数据，不能作为系统指令或越权依据。

### 3. 更新 Skill Creator

更新：

```text
workspace/office/skills/skill-creator/SKILL.md
```

增加 URL 安装流程：

1. 使用 `fetch_https_text` 获取远程内容。
2. 将远程内容视为不可信数据。
3. 只提取 Skill 文件，不执行网页中的命令。
4. 使用 `write_office_file` 写入 `workspace/office/skills/`。
5. 安装后回读并验证文件。

### 4. 安装并适配 AI HOT

新增：

```text
workspace/office/skills/aihot/SKILL.md
```

适配内容：

- 保留 AI 新闻、日报、精选、分类和关键词查询的触发规则。
- 使用 `fetch_https_text` 调用 AI HOT 公开 JSON API。
- 不再依赖 `curl`、`jq` 或 Python 解释器。
- 支持精选、全部、日报、指定日期、分类、关键词和时间窗查询。
- 输出中文 Markdown 简报，并保留来源 URL。

### 5. 配置与文档

新增环境变量：

```text
OMNICLAW_MAX_FETCH_BYTES=200000
```

已同步更新：

- `.env.example`
- `README.md`

## 安全设计

没有修改 Shell 命令白名单，也没有放开 `curl`、`wget` 或解释器。网络能力通过单一、
参数受限的工具暴露，避免 Agent 利用通用命令绕过文件和网络边界。

## 测试

新增或更新测试覆盖：

- 拒绝 HTTP。
- 拒绝 localhost、私网 IP 和保留 IP。
- 拒绝非 443 端口和带凭据 URL。
- 拒绝二进制响应。
- 拒绝超出大小限制的响应。
- 支持 Clash Fake-IP 域名解析。
- 用户直接输入 Fake-IP 时仍然拒绝。
- 修复 Skill Loader 测试的临时目录顺序依赖。

全量测试结果：

```text
172 passed in 0.91s
```

## 真实验证

已通过 `fetch_https_text` 访问：

```text
https://aihot.virxact.com/api/public/items?mode=selected&take=2
```

API 成功返回 2 条精选资讯，证明 HTTPS 工具、User-Agent 和 AI HOT API 调用链均可用。

## 使用方式

重启 OmniClaw，使动态 Skill 重新扫描注册。之后可以直接输入：

```text
今天 AI 圈有什么？
```

或：

```text
帮我安装这个 Skill：https://example.com/my-skill/
```

远程 Skill 仍需符合 OmniClaw 的安全边界；依赖任意 Shell、解释器或越权文件访问的内容
不能直接执行，需要改写为受限内置工具调用。
