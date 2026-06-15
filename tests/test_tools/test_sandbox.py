"""
Tests for sandbox tools: file listing, reading, writing, and shell execution.
"""
import os
import json
import socket
from email.message import Message
from unittest.mock import MagicMock, patch

import pytest
from omniclaw.core.tools.sandbox_tools import (
    _get_safe_path,
    list_office_files,
    read_office_file,
    write_office_file,
    trash_office_path,
    run_python_file,
    fetch_https_text,
    execute_office_shell,
)
from omniclaw.core.execution import ExecutionResult


class TestGetSafePath:
    def test_normal_relative_path(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        # Override OFFICE_DIR for this test
        original = st.OFFICE_DIR
        st.OFFICE_DIR = office

        result = _get_safe_path("test.py")
        assert result == os.path.realpath(os.path.join(office, "test.py"))
        st.OFFICE_DIR = original

    def test_blocks_parent_traversal(self):
        with pytest.raises(PermissionError, match="越权"):
            _get_safe_path("../../etc/passwd")

    def test_blocks_absolute_path(self):
        with pytest.raises(PermissionError, match="越权"):
            _get_safe_path("/etc/passwd")

    def test_blocks_similar_prefix_path(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        sibling = os.path.join(temp_workspace, "office-evil")
        os.makedirs(sibling)
        st.OFFICE_DIR = office

        with pytest.raises(PermissionError, match="越权"):
            _get_safe_path("../office-evil/secret.txt")

    def test_blocks_symlink_to_outside_directory(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        outside = os.path.join(temp_workspace, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(office, "outside-link"))
        st.OFFICE_DIR = office

        with pytest.raises(PermissionError, match="越权"):
            _get_safe_path("outside-link/secret.txt")


class TestListOfficeFiles:
    def test_lists_files_and_dirs(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office

        # Create test files
        os.makedirs(os.path.join(office, "subdir"), exist_ok=True)
        open(os.path.join(office, "test.py"), "w").close()

        result = list_office_files.invoke({})
        assert "test.py" in result
        assert "subdir" in result

    def test_empty_directory(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        # Clear office
        for f in os.listdir(office):
            p = os.path.join(office, f)
            if os.path.isdir(p):
                os.rmdir(p)
            else:
                os.unlink(p)
        st.OFFICE_DIR = office

        result = list_office_files.invoke({})
        assert "空的" in result


class TestReadOfficeFile:
    def test_reads_file_content(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office

        with open(os.path.join(office, "hello.txt"), "w") as f:
            f.write("Hello, OmniClaw!")

        result = read_office_file.invoke({"filepath": "hello.txt"})
        assert "Hello, OmniClaw!" in result

    def test_nonexistent_file(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        result = read_office_file.invoke({"filepath": "does_not_exist.txt"})
        assert "不存在" in result

    @pytest.mark.parametrize(
        "filepath",
        [
            "artifacts/result.txt",
            "./artifacts/result.txt",
            "../artifacts/result.txt",
            "workspace/artifacts/result.txt",
        ],
    )
    def test_rejects_internal_artifact_reference(
        self,
        temp_workspace,
        filepath,
    ):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        result = read_office_file.invoke({"filepath": filepath})

        assert result.startswith("[ERROR|validation]")
        assert "系统内部归档" in result
        assert "不能使用 read_office_file" in result
        assert "缩小原始查询范围" in result

    def test_rejects_read_through_symlink(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        outside = os.path.join(temp_workspace, "outside.txt")
        with open(outside, "w") as f:
            f.write("secret")
        os.symlink(outside, os.path.join(office, "outside-link.txt"))
        st.OFFICE_DIR = office

        result = read_office_file.invoke({"filepath": "outside-link.txt"})

        assert "越权拦截" in result
        assert "secret" not in result


class TestWriteOfficeFile:
    def test_write_mode_creates_file(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office

        result = write_office_file.invoke({
            "filepath": "new.py",
            "content": "print('hello')"
        })
        assert "成功" in result

        with open(os.path.join(office, "new.py")) as f:
            assert f.read() == "print('hello')"

    def test_append_mode(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office

        with open(os.path.join(office, "log.txt"), "w") as f:
            f.write("line1")

        write_office_file.invoke({
            "filepath": "log.txt",
            "content": "line2",
            "mode": "a"
        })

        with open(os.path.join(office, "log.txt")) as f:
            content = f.read()
        assert "line1" in content
        assert "line2" in content

    def test_overwrite_creates_backup(self, temp_workspace, monkeypatch):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        backup_dir = os.path.join(temp_workspace, "backups", "office")
        st.OFFICE_DIR = office
        monkeypatch.setattr(st, "FILE_BACKUP_DIR", backup_dir)

        target = os.path.join(office, "important.txt")
        with open(target, "w") as file:
            file.write("original")

        result = write_office_file.invoke({
            "filepath": "important.txt",
            "content": "replacement",
            "mode": "w",
        })

        assert "原文件备份" in result
        assert open(target).read() == "replacement"
        backups = list(os.scandir(backup_dir))
        assert len(backups) == 1
        assert open(backups[0].path).read() == "original"

    def test_atomic_replace_failure_preserves_original(self, temp_workspace, monkeypatch):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office
        monkeypatch.setattr(
            st,
            "FILE_BACKUP_DIR",
            os.path.join(temp_workspace, "backups", "office"),
        )

        target = os.path.join(office, "important.txt")
        with open(target, "w") as file:
            file.write("original")

        with patch(
            "omniclaw.core.tools.sandbox_tools.os.replace",
            side_effect=OSError("replace failed"),
        ):
            result = write_office_file.invoke({
                "filepath": "important.txt",
                "content": "replacement",
            })

        assert result.startswith("[ERROR|execution_error]")
        assert open(target).read() == "original"

    def test_rejects_write_over_size_limit(self, temp_workspace, monkeypatch):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")
        monkeypatch.setenv("OMNICLAW_MAX_WRITE_BYTES", "5")

        result = write_office_file.invoke({
            "filepath": "large.txt",
            "content": "123456",
        })

        assert result.startswith("[ERROR|validation]")
        assert not os.path.exists(os.path.join(st.OFFICE_DIR, "large.txt"))

    def test_invalid_mode_rejected(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        result = write_office_file.invoke({
            "filepath": "test.txt",
            "content": "data",
            "mode": "x"
        })
        assert "错误" in result

    def test_rejects_write_through_symlinked_directory(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        outside = os.path.join(temp_workspace, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(office, "outside-link"))
        st.OFFICE_DIR = office

        result = write_office_file.invoke({
            "filepath": "outside-link/created.txt",
            "content": "should not be written",
        })

        assert "越权拦截" in result
        assert not os.path.exists(os.path.join(outside, "created.txt"))


class TestTrashOfficePath:
    def test_moves_file_to_recoverable_trash(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office

        original_path = os.path.join(office, "reports", "result.md")
        os.makedirs(os.path.dirname(original_path))
        with open(original_path, "w", encoding="utf-8") as file:
            file.write("important result")

        result = trash_office_path.invoke({"path": "reports/result.md"})

        assert "已移入可恢复回收站" in result
        assert not os.path.exists(original_path)
        entries = os.listdir(os.path.join(office, ".trash"))
        assert len(entries) == 1
        trash_entry = os.path.join(office, ".trash", entries[0])
        stored_path = os.path.join(
            trash_entry,
            "files",
            "reports",
            "result.md",
        )
        assert open(stored_path, encoding="utf-8").read() == "important result"
        with open(
            os.path.join(trash_entry, "metadata.json"),
            encoding="utf-8",
        ) as file:
            metadata = json.load(file)
        assert metadata["original_path"] == "reports/result.md"
        assert metadata["stored_path"] == "files/reports/result.md"
        assert metadata["type"] == "file"
        assert metadata["trash_id"] == entries[0]

    def test_rejects_directory(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office
        os.makedirs(os.path.join(office, "reports"))

        result = trash_office_path.invoke({"path": "reports"})

        assert result.startswith("[ERROR|validation]")
        assert os.path.isdir(os.path.join(office, "reports"))

    @pytest.mark.parametrize("path", ["", ".", ".trash", ".trash/item.txt"])
    def test_rejects_protected_targets(self, temp_workspace, path):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        result = trash_office_path.invoke({"path": path})

        assert result.startswith(("[ERROR|validation]", "[ERROR|permission]"))

    def test_rejects_symlink_file(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office
        target = os.path.join(office, "target.txt")
        with open(target, "w", encoding="utf-8") as file:
            file.write("keep")
        os.symlink(target, os.path.join(office, "link.txt"))

        result = trash_office_path.invoke({"path": "link.txt"})

        assert result.startswith("[ERROR|permission]")
        assert os.path.exists(target)
        assert os.path.islink(os.path.join(office, "link.txt"))

    def test_rejects_path_through_symlinked_directory(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        outside = os.path.join(temp_workspace, "outside")
        os.makedirs(outside)
        outside_file = os.path.join(outside, "secret.txt")
        with open(outside_file, "w", encoding="utf-8") as file:
            file.write("secret")
        os.symlink(outside, os.path.join(office, "outside-link"))
        st.OFFICE_DIR = office

        result = trash_office_path.invoke({
            "path": "outside-link/secret.txt",
        })

        assert result.startswith("[ERROR|permission]")
        assert os.path.exists(outside_file)

    def test_rejects_symlinked_trash_root(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        outside = os.path.join(temp_workspace, "outside-trash")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(office, ".trash"))
        st.OFFICE_DIR = office
        original_path = os.path.join(office, "important.txt")
        with open(original_path, "w", encoding="utf-8") as file:
            file.write("keep")

        result = trash_office_path.invoke({"path": "important.txt"})

        assert result.startswith("[ERROR|permission]")
        assert os.path.exists(original_path)
        assert not os.listdir(outside)

    def test_metadata_failure_restores_original(
        self,
        temp_workspace,
    ):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office
        original_path = os.path.join(office, "important.txt")
        with open(original_path, "w", encoding="utf-8") as file:
            file.write("keep")

        with patch(
            "omniclaw.core.tools.sandbox_tools._atomic_write_text",
            side_effect=OSError("metadata failed"),
        ):
            result = trash_office_path.invoke({"path": "important.txt"})

        assert result.startswith("[ERROR|execution_error]")
        assert open(original_path, encoding="utf-8").read() == "keep"
        trash_root = os.path.join(office, ".trash")
        assert not os.path.exists(trash_root) or not os.listdir(trash_root)


class TestRunPythonFile:
    def test_executes_file_with_docker_backend(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office
        script_path = os.path.join(office, "tuple_practice.py")
        with open(script_path, "w", encoding="utf-8") as file:
            file.write("print('hello')")

        with patch(
            "omniclaw.core.tools.sandbox_tools."
            "DockerPythonExecutionBackend"
        ) as backend_type:
            backend_type.return_value.execute.return_value = ExecutionResult(
                backend="docker-python",
                returncode=0,
                stdout="hello\n",
                stderr="",
            )
            result = run_python_file.invoke({
                "filepath": "tuple_practice.py",
            })

        assert "执行后端：docker-python" in result
        assert "[STDOUT]\nhello" in result
        backend_type.return_value.execute.assert_called_once_with(
            ["tuple_practice.py"],
            cwd=office,
            timeout=15,
        )

    def test_nonzero_exit_returns_structured_error(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office
        with open(
            os.path.join(office, "broken.py"),
            "w",
            encoding="utf-8",
        ) as file:
            file.write("raise RuntimeError('boom')")

        with patch(
            "omniclaw.core.tools.sandbox_tools."
            "DockerPythonExecutionBackend"
        ) as backend_type:
            backend_type.return_value.execute.return_value = ExecutionResult(
                backend="docker-python",
                returncode=1,
                stdout="",
                stderr="RuntimeError: boom",
            )
            result = run_python_file.invoke({"filepath": "broken.py"})

        assert result.startswith("[ERROR|execution_error]")
        assert "退出码：1" in result
        assert "RuntimeError: boom" in result

    @pytest.mark.parametrize(
        "filepath",
        ["", ".", "notes.txt", "../outside.py", "/tmp/outside.py"],
    )
    def test_rejects_invalid_paths(self, temp_workspace, filepath):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        result = run_python_file.invoke({"filepath": filepath})

        assert result.startswith(("[ERROR|validation]", "[ERROR|permission]"))

    def test_rejects_symlink_file(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office
        target = os.path.join(office, "target.py")
        with open(target, "w", encoding="utf-8") as file:
            file.write("print('keep')")
        os.symlink(target, os.path.join(office, "link.py"))

        result = run_python_file.invoke({"filepath": "link.py"})

        assert result.startswith("[ERROR|permission]")

    def test_reports_docker_unavailable_without_simulation(
        self,
        temp_workspace,
    ):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office
        with open(
            os.path.join(office, "demo.py"),
            "w",
            encoding="utf-8",
        ) as file:
            file.write("print('real output')")

        with patch(
            "omniclaw.core.tools.sandbox_tools."
            "DockerPythonExecutionBackend"
        ) as backend_type:
            backend_type.return_value.execute.side_effect = RuntimeError(
                "Docker daemon 不可用"
            )
            result = run_python_file.invoke({"filepath": "demo.py"})

        assert result.startswith("[ERROR|execution_error]")
        assert "Docker daemon 不可用" in result
        assert "real output" not in result


class TestExecuteOfficeShell:
    def test_safe_command_executes(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office

        result = execute_office_shell.invoke({"command": "echo hello"})
        assert "hello" in result
        assert "退出码" in result

    def test_safe_command_uses_argument_array_without_shell(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        with patch("omniclaw.core.tools.sandbox_tools.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "hello"
            run.return_value.stderr = ""
            execute_office_shell.invoke({"command": "echo hello"})

        args, kwargs = run.call_args
        assert args[0] == ["echo", "hello"]
        assert kwargs["shell"] is False

    def test_blocks_dangerous_parent_traversal(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        result = execute_office_shell.invoke({"command": "ls ../"})
        assert "权限拒绝" in result

    def test_blocks_absolute_path(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        result = execute_office_shell.invoke({"command": "cat /etc/passwd"})
        assert "权限拒绝" in result

    @pytest.mark.parametrize(
        "command",
        [
            "rm file.txt",
            "rm -rf build",
            "find . -delete",
            "git reset --hard",
        ],
    )
    def test_confirmation_required_command_never_starts_subprocess(
        self,
        temp_workspace,
        command,
    ):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        with patch("omniclaw.core.tools.sandbox_tools.subprocess.run") as run:
            result = execute_office_shell.invoke({"command": command})

        run.assert_not_called()
        assert "尚未执行" in result

    @pytest.mark.parametrize(
        "command",
        [
            "rm -rf .",
            "echo ok && rm file.txt",
            "python -c 'print(1)'",
            "git push --force",
        ],
    )
    def test_denied_command_never_starts_subprocess(
        self,
        temp_workspace,
        command,
    ):
        import omniclaw.core.tools.sandbox_tools as st
        st.OFFICE_DIR = os.path.join(temp_workspace, "office")

        with patch("omniclaw.core.tools.sandbox_tools.subprocess.run") as run:
            result = execute_office_shell.invoke({"command": command})

        run.assert_not_called()
        assert "权限拒绝" in result


class _FakeHTTPSResponse:
    def __init__(
        self,
        body: bytes,
        *,
        content_type: str = "text/plain; charset=utf-8",
        url: str = "https://example.com/skill.md",
    ):
        self._body = body
        self._url = url
        self.headers = Message()
        self.headers["Content-Type"] = content_type

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self, limit: int) -> bytes:
        return self._body[:limit]

    def geturl(self) -> str:
        return self._url


class TestFetchHttpsText:
    @staticmethod
    def _public_dns(*args, **kwargs):
        return [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("93.184.216.34", 443),
            )
        ]

    @pytest.mark.parametrize(
        "url",
        [
            "http://example.com/skill.md",
            "https://localhost/skill.md",
            "https://127.0.0.1/skill.md",
            "https://10.0.0.1/skill.md",
            "https://198.18.0.45/skill.md",
            "https://example.com:8443/skill.md",
            "https://user:pass@example.com/skill.md",
        ],
    )
    def test_rejects_non_public_or_nonstandard_urls(self, url):
        result = fetch_https_text.invoke({"url": url})

        assert result.startswith("[ERROR|validation]")

    def test_fetches_public_text(self):
        response = _FakeHTTPSResponse(
            b"---\nname: remote-skill\ndescription: test\n---\n",
        )
        opener = MagicMock()
        opener.open.return_value = response

        with (
            patch(
                "omniclaw.core.tools.sandbox_tools.socket.getaddrinfo",
                side_effect=self._public_dns,
            ),
            patch(
                "omniclaw.core.tools.sandbox_tools.urllib.request.build_opener",
                return_value=opener,
            ),
        ):
            result = fetch_https_text.invoke({
                "url": "https://example.com/skill.md",
            })

        assert "外部不可信文本" in result
        assert "name: remote-skill" in result
        request = opener.open.call_args.args[0]
        assert request.full_url == "https://example.com/skill.md"

    def test_percent_encodes_unicode_query(self):
        response = _FakeHTTPSResponse(
            b'{"items":[]}',
            content_type="application/json",
            url=(
                "https://example.com/search?"
                "q=%E4%B8%AD%E5%9B%BD"
            ),
        )
        opener = MagicMock()
        opener.open.return_value = response

        with (
            patch(
                "omniclaw.core.tools.sandbox_tools.socket.getaddrinfo",
                side_effect=self._public_dns,
            ),
            patch(
                "omniclaw.core.tools.sandbox_tools.urllib.request.build_opener",
                return_value=opener,
            ),
        ):
            result = fetch_https_text.invoke({
                "url": "https://example.com/search?q=中国",
            })

        assert not result.startswith("[ERROR|")
        request = opener.open.call_args.args[0]
        assert request.full_url.endswith(
            "q=%E4%B8%AD%E5%9B%BD",
        )

    def test_allows_proxy_fake_ip_only_for_domain_names(self):
        response = _FakeHTTPSResponse(b"proxy text")
        opener = MagicMock()
        opener.open.return_value = response
        fake_ip_dns = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("198.18.0.45", 443),
            )
        ]

        with (
            patch(
                "omniclaw.core.tools.sandbox_tools.socket.getaddrinfo",
                return_value=fake_ip_dns,
            ),
            patch(
                "omniclaw.core.tools.sandbox_tools.urllib.request.build_opener",
                return_value=opener,
            ),
        ):
            result = fetch_https_text.invoke({
                "url": "https://skills.example.com/skill.md",
            })

        assert "proxy text" in result

    def test_rejects_binary_response(self):
        response = _FakeHTTPSResponse(
            b"\x89PNG",
            content_type="image/png",
        )
        opener = MagicMock()
        opener.open.return_value = response

        with (
            patch(
                "omniclaw.core.tools.sandbox_tools.socket.getaddrinfo",
                side_effect=self._public_dns,
            ),
            patch(
                "omniclaw.core.tools.sandbox_tools.urllib.request.build_opener",
                return_value=opener,
            ),
        ):
            result = fetch_https_text.invoke({
                "url": "https://example.com/image.png",
            })

        assert result.startswith("[ERROR|validation]")
        assert "image/png" in result

    def test_rejects_oversized_response(self, monkeypatch):
        monkeypatch.setenv("OMNICLAW_MAX_FETCH_BYTES", "4")
        response = _FakeHTTPSResponse(b"12345")
        opener = MagicMock()
        opener.open.return_value = response

        with (
            patch(
                "omniclaw.core.tools.sandbox_tools.socket.getaddrinfo",
                side_effect=self._public_dns,
            ),
            patch(
                "omniclaw.core.tools.sandbox_tools.urllib.request.build_opener",
                return_value=opener,
            ),
        ):
            result = fetch_https_text.invoke({
                "url": "https://example.com/large.txt",
            })

        assert result.startswith("[ERROR|validation]")
        assert "超过 4 字节限制" in result
