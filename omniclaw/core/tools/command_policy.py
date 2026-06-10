import hashlib
import os
import re
import shlex
from dataclasses import dataclass
from enum import Enum
from typing import Iterable


class RiskLevel(str, Enum):
    ALLOW = "allow"
    REQUIRE_CONFIRM = "require_confirm"
    DENY = "deny"


@dataclass(frozen=True)
class CommandDecision:
    level: RiskLevel
    normalized_command: str
    reason: str
    matched_rule: str
    command_hash: str


_MAX_COMMAND_LENGTH = 4096
_CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WINDOWS_ABSOLUTE_PATTERN = re.compile(r"^[a-zA-Z]:[\\/]")
_SHELL_SYNTAX_PATTERN = re.compile(r"[;&|<>`$*?\[\]{}\n\r]")

_SYSTEM_COMMANDS = {
    "chown",
    "diskutil",
    "doas",
    "fdisk",
    "halt",
    "kill",
    "killall",
    "launchctl",
    "mkfs",
    "mount",
    "pkill",
    "poweroff",
    "reboot",
    "shutdown",
    "su",
    "sudo",
    "systemctl",
    "umount",
}

_INTERPRETER_COMMANDS = {
    "bash",
    "dash",
    "env",
    "node",
    "perl",
    "php",
    "python",
    "python3",
    "ruby",
    "sh",
    "xargs",
    "zsh",
}

_DESTRUCTIVE_COMMANDS = {
    "cp",
    "install",
    "mv",
    "rm",
    "rmdir",
    "truncate",
    "unlink",
}

_READ_ONLY_COMMANDS = {
    "cat",
    "echo",
    "find",
    "grep",
    "head",
    "ls",
    "pwd",
    "rg",
    "tail",
    "wc",
}

_LOW_RISK_WRITE_COMMANDS = {
    "mkdir",
    "touch",
}

_GIT_READ_ONLY_SUBCOMMANDS = {
    "diff",
    "log",
    "show",
    "status",
}

_FIND_DANGEROUS_ACTIONS = {
    "-delete",
    "-exec",
    "-execdir",
    "-fls",
    "-fprint",
    "-fprint0",
    "-fprintf",
    "-ok",
    "-okdir",
}

_READ_COMMAND_DANGEROUS_OPTIONS = {
    "--exclude-from",
    "--files0-from",
    "--ignore-file",
    "--include-from",
    "--pre",
    "--pre-glob",
    "-f",
}

_GIT_DANGEROUS_OPTIONS = {
    "--ext-diff",
    "--output",
    "--textconv",
}


def _decision(
    level: RiskLevel,
    normalized_command: str,
    reason: str,
    matched_rule: str,
) -> CommandDecision:
    command_hash = hashlib.sha256(normalized_command.encode("utf-8")).hexdigest()
    return CommandDecision(
        level=level,
        normalized_command=normalized_command,
        reason=reason,
        matched_rule=matched_rule,
        command_hash=command_hash,
    )


def _is_within_office(path: str, office_dir: str) -> bool:
    base_dir = os.path.realpath(office_dir)
    target_path = os.path.realpath(os.path.join(base_dir, path))
    try:
        return os.path.commonpath([base_dir, target_path]) == base_dir
    except ValueError:
        return False


def _contains_external_path(arguments: Iterable[str], office_dir: str) -> bool:
    for argument in arguments:
        if not argument or argument == "-":
            continue
        path_candidate = argument
        if argument.startswith("-"):
            if "=" not in argument:
                continue
            _, path_candidate = argument.split("=", 1)
            if not path_candidate:
                continue
        if (
            os.path.isabs(path_candidate)
            or _WINDOWS_ABSOLUTE_PATTERN.match(path_candidate)
            or path_candidate == "~"
            or path_candidate.startswith("~/")
            or path_candidate.startswith("~\\")
        ):
            return True

        path_parts = re.split(r"[\\/]+", path_candidate)
        if ".." in path_parts:
            return True

        candidate = os.path.join(office_dir, path_candidate)
        if (
            os.path.lexists(candidate)
            or "/" in path_candidate
            or "\\" in path_candidate
            or path_candidate.startswith(".")
        ) and not _is_within_office(path_candidate, office_dir):
            return True
    return False


def _targets_office_root(arguments: Iterable[str], office_dir: str) -> bool:
    base_dir = os.path.realpath(office_dir)
    targets = [argument for argument in arguments if argument and not argument.startswith("-")]
    for target in targets:
        if target in {"*", "./*", ".\\*"}:
            return True
        if os.path.realpath(os.path.join(base_dir, target)) == base_dir:
            return True
    return False


def evaluate_command(command: str, office_dir: str) -> CommandDecision:
    raw_command = command.strip()
    if not raw_command:
        return _decision(RiskLevel.DENY, "", "命令不能为空。", "input.empty")
    if len(raw_command) > _MAX_COMMAND_LENGTH:
        return _decision(
            RiskLevel.DENY,
            raw_command,
            "命令长度超过安全限制。",
            "input.too_long",
        )
    if _CONTROL_CHAR_PATTERN.search(raw_command):
        return _decision(
            RiskLevel.DENY,
            raw_command,
            "命令包含控制字符。",
            "input.control_character",
        )

    try:
        tokens = shlex.split(raw_command, posix=os.name != "nt")
    except ValueError:
        return _decision(
            RiskLevel.DENY,
            raw_command,
            "命令引号或转义格式无法可靠解析。",
            "syntax.parse_error",
        )

    if not tokens:
        return _decision(RiskLevel.DENY, "", "命令不能为空。", "input.empty")

    normalized_command = shlex.join(tokens)
    executable_token = tokens[0]
    executable = os.path.basename(executable_token).lower()
    if executable.endswith(".exe"):
        executable = executable[:-4]

    if executable_token != os.path.basename(executable_token):
        return _decision(
            RiskLevel.DENY,
            normalized_command,
            "禁止通过路径直接调用可执行文件。",
            "executable.path",
        )

    if _SHELL_SYNTAX_PATTERN.search(raw_command):
        return _decision(
            RiskLevel.DENY,
            normalized_command,
            "第一阶段禁止管道、重定向、变量展开、通配符和其他复杂 Shell 语法。",
            "syntax.complex_shell",
        )

    arguments = tokens[1:]
    if _contains_external_path(arguments, office_dir):
        return _decision(
            RiskLevel.DENY,
            normalized_command,
            "命令包含 office 工作区之外的路径。",
            "path.outside_office",
        )

    if executable in _SYSTEM_COMMANDS or executable == "dd":
        return _decision(
            RiskLevel.DENY,
            normalized_command,
            f"系统级命令 {executable} 不允许执行。",
            "command.system",
        )

    if executable in _INTERPRETER_COMMANDS:
        return _decision(
            RiskLevel.DENY,
            normalized_command,
            f"解释器命令 {executable} 可绕过静态策略，第一阶段不允许执行。",
            "command.interpreter",
        )

    if executable in _DESTRUCTIVE_COMMANDS:
        if executable in {"rm", "rmdir", "unlink"} and _targets_office_root(
            arguments,
            office_dir,
        ):
            return _decision(
                RiskLevel.DENY,
                normalized_command,
                "禁止删除 office 根目录或其全部内容。",
                "destructive.office_root",
            )
        return _decision(
            RiskLevel.REQUIRE_CONFIRM,
            normalized_command,
            f"{executable} 可能删除或覆盖工作区数据，需要真人确认。",
            "destructive.confirmation_required",
        )

    if executable == "git":
        if not arguments:
            return _decision(
                RiskLevel.ALLOW,
                normalized_command,
                "Git 信息查询命令。",
                "git.read_only",
            )
        subcommand = arguments[0].lower()
        option_names = {argument.split("=", 1)[0].lower() for argument in arguments[1:]}
        if option_names & _GIT_DANGEROUS_OPTIONS:
            return _decision(
                RiskLevel.DENY,
                normalized_command,
                "Git 命令包含写文件或调用外部程序的高风险选项。",
                "git.dangerous_option",
            )
        if subcommand in _GIT_READ_ONLY_SUBCOMMANDS:
            return _decision(
                RiskLevel.ALLOW,
                normalized_command,
                "Git 只读命令。",
                "git.read_only",
            )
        if subcommand in {"clean", "reset", "restore", "checkout", "branch"}:
            return _decision(
                RiskLevel.REQUIRE_CONFIRM,
                normalized_command,
                f"git {subcommand} 可能修改或删除仓库数据，需要真人确认。",
                "git.confirmation_required",
            )
        if subcommand in {"push", "remote"}:
            return _decision(
                RiskLevel.DENY,
                normalized_command,
                f"git {subcommand} 可能影响外部仓库或泄露数据。",
                "git.remote_operation",
            )
        return _decision(
            RiskLevel.DENY,
            normalized_command,
            f"Git 子命令 {subcommand} 不在第一阶段允许列表中。",
            "git.unsupported",
        )

    if executable == "find":
        lowered_arguments = {argument.lower() for argument in arguments}
        if "-l" in lowered_arguments or "-follow" in lowered_arguments:
            return _decision(
                RiskLevel.DENY,
                normalized_command,
                "find 不允许跟随符号链接。",
                "find.symlink_follow",
            )
        if lowered_arguments & _FIND_DANGEROUS_ACTIONS:
            return _decision(
                RiskLevel.REQUIRE_CONFIRM,
                normalized_command,
                "find 命令包含写入、删除或执行动作，需要真人确认。",
                "find.destructive_action",
            )
        return _decision(
            RiskLevel.ALLOW,
            normalized_command,
            "find 命令未包含写入、删除或执行动作。",
            "command.read_only",
        )

    if executable in _READ_ONLY_COMMANDS:
        option_names = {argument.split("=", 1)[0].lower() for argument in arguments}
        if option_names & _READ_COMMAND_DANGEROUS_OPTIONS:
            return _decision(
                RiskLevel.DENY,
                normalized_command,
                f"{executable} 命令包含读取配置文件或执行外部程序的高风险选项。",
                "command.dangerous_option",
            )
        return _decision(
            RiskLevel.ALLOW,
            normalized_command,
            "命令属于受限只读允许列表。",
            "command.read_only",
        )

    if executable in _LOW_RISK_WRITE_COMMANDS:
        return _decision(
            RiskLevel.ALLOW,
            normalized_command,
            "命令属于低风险工作区写入允许列表。",
            "command.low_risk_write",
        )

    return _decision(
        RiskLevel.DENY,
        normalized_command,
        f"命令 {executable} 不在第一阶段允许列表中。",
        "command.unsupported",
    )
