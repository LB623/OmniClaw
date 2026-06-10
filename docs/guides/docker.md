# Docker 隔离测试

Docker 环境使用独立存储，不会读写宿主机现有的 `workspace/` 和
`logs/`。宿主机仍可继续通过 `omniclaw run` 直接运行项目。

## 构建镜像

```bash
docker compose build
```

## 运行测试

测试数据写入容器临时文件系统，容器退出后自动清理：

```bash
docker compose run --rm test
```

## 启动 OmniClaw

```bash
docker compose run --rm omniclaw
```

开发模式会将宿主机的 `entry/` 和 `omniclaw/` 只读挂载到容器中。
修改这些目录中的 Python 代码后，退出当前进程并重新运行上述命令即可，
不需要重新构建镜像。

Compose 使用 `python -m entry.cli run` 从 `/app` 启动，确保 Python
优先加载挂载的最新源码，而不是镜像中上一次构建时安装的旧 wheel。

只有修改以下文件时才需要重新构建：

- `requirements.txt`
- `setup.py`
- `Dockerfile`
- `compose.yaml` 中与镜像构建相关的配置

```bash
docker compose build omniclaw
docker compose run --rm omniclaw
```

容器会读取项目根目录的 `.env`，但 `.env` 不会被复制进镜像。
运行数据保存在 Docker 命名卷中：

- `omniclaw_workspace`：SQLite 状态、记忆、任务和 office 文件
- `omniclaw_logs`：JSONL 审计日志

这些命名卷与宿主机项目目录完全隔离。删除容器不会删除命名卷。

## 查看容器内的数据

```bash
docker compose run --rm omniclaw \
  sh -lc 'find /data/workspace -maxdepth 3 -type f -print'
```

## 清空 Docker 测试数据

以下命令会删除本项目的 Docker 容器和命名卷，但不会影响宿主机的
`workspace/`、`logs/` 或源码：

```bash
docker compose down --volumes
```

## 继续在宿主机运行

```bash
pip install -e .
omniclaw run
```
