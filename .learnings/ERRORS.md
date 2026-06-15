# Errors

## [ERR-20260612-001] 项目测试解释器未安装 pytest

**Priority**: medium
**Status**: resolved
**Area**: infra

### 摘要
仓库根目录的 Shell 没有全局 `pytest`，项目 `venv/bin/python` 也未安装 pytest。

### 错误信息
```text
zsh: command not found: pytest
/Users/liuwenhao/Desktop/OmniClaw/venv/bin/python: No module named pytest
```

### 上下文
- 命令：`pytest -q ...`
- 回退命令：`venv/bin/python -m pytest --version`
- 环境：Python 3.11.9

### 建议修复
使用 `venv/bin/python -m pip install pytest` 安装测试依赖，再通过
`venv/bin/python -m pytest` 执行。不要直接调用已携带旧目录 shebang 的 `venv/bin/pip`。

### 元数据
- Reproducible: yes
- See Also: none

---

## [ERR-20260615-001] 沙箱权限阻止创建 Git 分支

**Priority**: medium
**Status**: resolved
**Area**: infra

### 摘要
工作区允许修改项目文件，但默认权限不能写入 `.git/refs`，导致创建发布分支失败。

### 错误信息
```text
fatal: cannot lock ref 'refs/heads/codex/runtime-safety-governance':
unable to create directory for .git/refs/heads/codex/runtime-safety-governance
```

### 上下文
- 命令：`git switch -c codex/runtime-safety-governance`
- 环境：Codex workspace-write 沙箱，项目文件可写但 Git 元数据受限

### 建议修复
确认分支名称和操作范围后，通过受控权限执行 Git 元数据写入，不要改用手工创建
`.git/refs` 或其他绕过方式。

### 元数据
- Reproducible: yes
- See Also: none

---
