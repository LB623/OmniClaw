import subprocess
from unittest.mock import Mock, patch

from omniclaw.core.execution import (
    DockerExecutionBackend,
    LocalPolicyExecutionBackend,
    get_execution_backend,
)


def _completed(stdout="ok", stderr="", returncode=0):
    return subprocess.CompletedProcess(
        args=[],
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def test_local_backend_uses_argument_array_without_shell(tmp_path):
    runner = Mock(return_value=_completed())
    backend = LocalPolicyExecutionBackend(runner=runner)

    result = backend.execute(["echo", "hello"], cwd=str(tmp_path), timeout=5)

    assert result.backend == "local"
    args, kwargs = runner.call_args
    assert args[0] == ["echo", "hello"]
    assert kwargs["shell"] is False


def test_docker_backend_applies_isolation_flags(tmp_path):
    runner = Mock(return_value=_completed())
    backend = DockerExecutionBackend(runner=runner, image="alpine:test")

    with patch(
        "omniclaw.core.execution.shutil.which",
        return_value="/usr/local/bin/docker",
    ):
        result = backend.execute(["ls", "."], cwd=str(tmp_path), timeout=5)

    command = runner.call_args.args[0]
    assert result.backend == "docker"
    assert "--network" in command and "none" in command
    assert "--read-only" in command
    assert "--cap-drop" in command and "ALL" in command
    assert "no-new-privileges" in command
    assert "alpine:test" in command
    assert command[-2:] == ["ls", "."]


def test_unknown_backend_is_rejected():
    try:
        get_execution_backend("unknown")
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "未知执行后端" in str(exc)
