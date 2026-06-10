"""
Tests for sandbox tools: file listing, reading, writing, and shell execution.
"""
import os
from unittest.mock import patch

import pytest
from omniclaw.core.tools.sandbox_tools import (
    _get_safe_path,
    list_office_files,
    read_office_file,
    write_office_file,
    execute_office_shell,
)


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
