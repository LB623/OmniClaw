import os

import pytest

from omniclaw.core.tools.command_policy import RiskLevel, evaluate_command


@pytest.fixture
def office_dir(temp_workspace):
    return os.path.join(temp_workspace, "office")


@pytest.mark.parametrize(
    "command",
    [
        "echo hello",
        "pwd",
        "ls -la",
        "find . -maxdepth 2 -type f",
        "mkdir build",
        "git status",
    ],
)
def test_allows_restricted_command_subset(command, office_dir):
    decision = evaluate_command(command, office_dir)

    assert decision.level == RiskLevel.ALLOW
    assert decision.command_hash


@pytest.mark.parametrize(
    "command",
    [
        "rm file.txt",
        "rm -rf build",
        "mv old.txt new.txt",
        "cp source.txt target.txt",
        "find . -delete",
        "git clean -fdx",
        "git reset --hard",
        "git branch -D old-branch",
    ],
)
def test_requires_confirmation_for_destructive_workspace_commands(command, office_dir):
    decision = evaluate_command(command, office_dir)

    assert decision.level == RiskLevel.REQUIRE_CONFIRM


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf .",
        "rm -rf ./.",
        "rm -rf *",
        "sudo rm -rf /",
        "cat /etc/passwd",
        "ls ../",
        "echo ok && rm file.txt",
        "echo $(cat secret.txt)",
        "python -c 'print(1)'",
        "bash -c 'echo hello'",
        "git push --force",
        "curl https://example.com",
        "find -L . -type f",
        "rg --pre 'cat secret.txt' pattern .",
        "git diff --output=diff.txt",
        "git show --ext-diff",
        "head --files0-from=outside-link",
    ],
)
def test_denies_system_escape_and_unsupported_commands(command, office_dir):
    decision = evaluate_command(command, office_dir)

    assert decision.level == RiskLevel.DENY


def test_denies_path_through_symlink(office_dir, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, os.path.join(office_dir, "outside-link"))

    decision = evaluate_command("cat outside-link/secret.txt", office_dir)

    assert decision.level == RiskLevel.DENY
    assert decision.matched_rule == "path.outside_office"


def test_denies_path_embedded_in_option(office_dir, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    os.symlink(outside, os.path.join(office_dir, "outside-link"))

    decision = evaluate_command("head --files0-from=outside-link", office_dir)

    assert decision.level == RiskLevel.DENY


def test_command_hash_is_stable_for_equivalent_spacing(office_dir):
    first = evaluate_command("echo   hello", office_dir)
    second = evaluate_command("echo hello", office_dir)

    assert first.normalized_command == second.normalized_command
    assert first.command_hash == second.command_hash
