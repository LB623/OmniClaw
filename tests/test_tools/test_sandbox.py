"""
Tests for sandbox tools: file listing, reading, writing, and shell execution.
"""
import os
import tempfile
from unittest.mock import patch, MagicMock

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
        assert result == os.path.join(office, "test.py")
        st.OFFICE_DIR = original

    def test_blocks_parent_traversal(self):
        with pytest.raises(PermissionError, match="越权"):
            _get_safe_path("../../etc/passwd")

    def test_blocks_absolute_path(self):
        with pytest.raises(PermissionError, match="越权"):
            _get_safe_path("/etc/passwd")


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


class TestExecuteOfficeShell:
    def test_safe_command_executes(self, temp_workspace):
        import omniclaw.core.tools.sandbox_tools as st
        office = os.path.join(temp_workspace, "office")
        st.OFFICE_DIR = office

        result = execute_office_shell.invoke({"command": "echo hello"})
        assert "hello" in result
        assert "退出码" in result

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
