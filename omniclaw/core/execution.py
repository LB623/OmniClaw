import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable, Protocol, Sequence


@dataclass(frozen=True)
class ExecutionResult:
    backend: str
    returncode: int
    stdout: str
    stderr: str


class ExecutionBackend(Protocol):
    name: str

    def execute(
        self,
        argv: Sequence[str],
        *,
        cwd: str,
        timeout: int,
    ) -> ExecutionResult:
        ...


Runner = Callable[..., subprocess.CompletedProcess]


class LocalPolicyExecutionBackend:
    """执行已通过命令策略校验的参数数组，不经过 Shell。"""

    name = "local"

    def __init__(self, runner: Runner = subprocess.run):
        self._runner = runner

    def execute(
        self,
        argv: Sequence[str],
        *,
        cwd: str,
        timeout: int,
    ) -> ExecutionResult:
        result = self._runner(
            list(argv),
            shell=False,
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return ExecutionResult(
            backend=self.name,
            returncode=result.returncode,
            stdout=result.stdout or "",
            stderr=result.stderr or "",
        )


class DockerExecutionBackend:
    """在受限 Docker 容器内执行已通过策略校验的命令。"""

    name = "docker"

    def __init__(
        self,
        *,
        runner: Runner = subprocess.run,
        image: str | None = None,
    ):
        self._runner = runner
        self._image = image or os.getenv(
            "OMNICLAW_EXECUTION_DOCKER_IMAGE",
            "alpine:3.20",
        )

    def execute(
        self,
        argv: Sequence[str],
        *,
        cwd: str,
        timeout: int,
    ) -> ExecutionResult:
        docker = shutil.which("docker")
        if docker is None:
            raise RuntimeError("已选择 Docker 执行后端，但系统未安装 docker CLI。")

        command = [
            docker,
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            os.getenv("OMNICLAW_EXECUTION_PIDS_LIMIT", "64"),
            "--memory",
            os.getenv("OMNICLAW_EXECUTION_MEMORY", "256m"),
            "--cpus",
            os.getenv("OMNICLAW_EXECUTION_CPUS", "1"),
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--mount",
            f"type=bind,src={os.path.realpath(cwd)},dst=/workspace",
            "--workdir",
            "/workspace",
            self._image,
            *argv,
        ]
        result = self._runner(
            command,
            shell=False,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return ExecutionResult(
            backend=self.name,
            returncode=result.returncode,
            stdout=result.stdout or "",
            stderr=result.stderr or "",
        )


class DockerPythonExecutionBackend:
    """在只读、禁网、非 root 的 Docker 容器中运行单个 Python 文件。"""

    name = "docker-python"

    def __init__(
        self,
        *,
        runner: Runner = subprocess.run,
        image: str | None = None,
    ):
        self._runner = runner
        self._image = image or os.getenv(
            "OMNICLAW_PYTHON_DOCKER_IMAGE",
            "python:3.11-slim",
        )

    def execute(
        self,
        argv: Sequence[str],
        *,
        cwd: str,
        timeout: int,
    ) -> ExecutionResult:
        if len(argv) != 1:
            raise ValueError("Python 执行后端只接受一个脚本相对路径。")

        docker = shutil.which("docker")
        if docker is None:
            raise RuntimeError("系统未安装 docker CLI，无法运行 Python 文件。")

        command = [
            docker,
            "run",
            "--rm",
            "--pull",
            "never",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            os.getenv("OMNICLAW_PYTHON_PIDS_LIMIT", "32"),
            "--memory",
            os.getenv("OMNICLAW_PYTHON_MEMORY", "128m"),
            "--cpus",
            os.getenv("OMNICLAW_PYTHON_CPUS", "0.5"),
            "--user",
            os.getenv("OMNICLAW_PYTHON_CONTAINER_USER", "65534:65534"),
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=32m",
            "--mount",
            (
                f"type=bind,src={os.path.realpath(cwd)},"
                "dst=/workspace,readonly"
            ),
            "--workdir",
            "/workspace",
            self._image,
            "python",
            "-B",
            "--",
            argv[0],
        ]
        result = self._runner(
            command,
            shell=False,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return ExecutionResult(
            backend=self.name,
            returncode=result.returncode,
            stdout=result.stdout or "",
            stderr=result.stderr or "",
        )


def get_execution_backend(
    name: str | None = None,
    *,
    runner: Runner = subprocess.run,
) -> ExecutionBackend:
    backend_name = (name or os.getenv(
        "OMNICLAW_EXECUTION_BACKEND",
        "local",
    )).strip().lower()
    if backend_name == "local":
        return LocalPolicyExecutionBackend(runner=runner)
    if backend_name == "docker":
        return DockerExecutionBackend(runner=runner)
    raise ValueError(
        f"未知执行后端 `{backend_name}`，可选值为 local、docker。"
    )
