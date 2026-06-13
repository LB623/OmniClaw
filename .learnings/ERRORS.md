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
