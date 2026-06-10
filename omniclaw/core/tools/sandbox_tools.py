import os
import shlex
import subprocess
from .base import omniclaw_tool, make_error
from .command_policy import RiskLevel, evaluate_command
from ..config import OFFICE_DIR
import platform

SYS_OS = platform.system()

def _get_safe_path(relative_path: str) -> str:
    if not isinstance(relative_path, str):
        raise PermissionError("越权拦截：路径必须是字符串。")
    if os.path.isabs(relative_path):
        raise PermissionError(f"越权拦截：禁止使用绝对路径 '{relative_path}'。")

    base_dir = os.path.realpath(OFFICE_DIR)
    target_path = os.path.realpath(os.path.join(base_dir, relative_path))
    try:
        is_within_office = os.path.commonpath([base_dir, target_path]) == base_dir
    except ValueError:
        is_within_office = False

    if not is_within_office:
        raise PermissionError(f"越权拦截：你试图访问沙盒外的路径 '{relative_path}'！你只能在 office 工位内活动。")

    return target_path

@omniclaw_tool
def list_office_files(sub_dir: str = "") -> str:
    """
    查看你的 office 工位里有哪些文件和文件夹。
    如果 sub_dir 为空，则查看工位根目录。
    """
    try:
        target_dir = _get_safe_path(sub_dir)
        if not os.path.exists(target_dir):
            return f"目录不存在：{sub_dir}"

        items = os.listdir(target_dir)
        if not items:
            return f"[{sub_dir if sub_dir else 'office 根目录'}] 是空的。"

        result = []
        for item in items:
            item_path = os.path.join(target_dir, item)
            item_type = "📁" if os.path.isdir(item_path) else "📄"
            result.append(f"{item_type} {item}")

        return "\n".join(result)
    except PermissionError as e:
        return make_error("permission", str(e))
    except Exception as e:
        return make_error("execution_error", str(e))

@omniclaw_tool
def read_office_file(filepath: str) -> str:
    """
    读取 office 工位里指定文件的内容。
    filepath 参数应该是相对于 office 的路径，例如 "test.py" 或 "skills/my_skill.py"。
    """
    try:
        target_path = _get_safe_path(filepath)
        if not os.path.exists(target_path):
            return f"文件不存在：{filepath}"

        with open(target_path, "r", encoding="utf-8") as f:
            content = f.read()
            if len(content) > 10000:
                return content[:10000] + "\n\n...[内容过长，已被安全截断]..."
            return content
    except PermissionError as e:
        return make_error("permission", str(e))
    except FileNotFoundError:
        return make_error("not_found", f"文件不存在：{filepath}")
    except Exception as e:
        return make_error("execution_error", str(e))

@omniclaw_tool
def write_office_file(filepath: str, content: str, mode: str = "w") -> str:
    """
    在 office 工位里操作文件内容。

    参数说明:
    - filepath: 相对路径，例如 "spider.py" 或 "docs/readme.md"。
    - content: 要写入的具体文本或代码内容。
    - mode: 写入模式。
        - "w" (默认): 【覆盖/新建】模式。如果文件已存在，将彻底清空原内容并写入新内容！
        - "a": 【追加】模式。保留原内容，将新内容追加到文件最末尾（常用于写日志或在文件末尾新增函数）。

    ⚠️ 智能体操作规范：
    1. 如果你要修改一个长文件中间的某几行，目前最安全的做法是：读取原文件，在你的内存中完成替换，然后用 "w" 模式把【完整的最新代码】重写进去。
    2. 重命名、覆盖和删除属于高风险操作。当前版本会阻断 Shell 中的 `mv`、`cp`、`rm` 等命令，等待后续真人审批或回收站工具。
    3. 禁止编写 与 跳出office工位 相关的任何语言脚本！
    """
    try:
        target_path = _get_safe_path(filepath)

        if mode not in ["w", "a"]:
             return "❌ 错误：mode 参数必须是 'w' (覆盖) 或 'a' (追加)。"

        os.makedirs(os.path.dirname(target_path), exist_ok=True)

        with open(target_path, mode, encoding="utf-8") as f:
            if mode == "a" and not content.startswith("\n"):
                f.write("\n" + content)
            else:
                f.write(content)

        action = "覆盖/新建" if mode == "w" else "追加"
        return f" ● 成功以 {action} 模式写入文件：{filepath} (共 {len(content)} 字符)"
    except PermissionError as e:
        return make_error("permission", str(e))
    except Exception as e:
        return make_error("execution_error", str(e))


@omniclaw_tool
def execute_office_shell(command: str) -> str:
    """
    在 office 工位中执行 Shell 命令。

    ⚠️ 【极其重要的环境限制】：
    1. 当前策略只开放少量可直接执行的简单命令；不在允许列表中的平台命令会被拒绝。
    2. 当前只允许经过策略校验的简单命令，并使用参数数组执行，不支持管道、重定向、变量展开、通配符或解释器包装。
    3. 禁止使用 cd 命令跳出当前目录，你的活动范围仅限 office。
    4. [无状态警告] 每次执行都是独立的终端进程！需要进入子目录请使用“命令链”或相对路径。
    5. 删除、覆盖、Git 清理等命令在真人审批上线前会被安全阻断。
    """
    try:
        decision = evaluate_command(command, OFFICE_DIR)
        if decision.level == RiskLevel.DENY:
            return make_error("permission",
                f"权限拒绝：{decision.reason}\n"
                f"规则：{decision.matched_rule}\n"
                f"命令哈希：{decision.command_hash}"
            )
        if decision.level == RiskLevel.REQUIRE_CONFIRM:
            return make_error("permission",
                f"高风险命令尚未执行：{decision.reason}\n"
                "当前版本尚未启用真人审批流程，因此该命令被安全阻断。\n"
                f"规则：{decision.matched_rule}\n"
                f"命令哈希：{decision.command_hash}"
            )

        result = subprocess.run(
            shlex.split(decision.normalized_command, posix=os.name != "nt"),
            shell=False,
            cwd=OFFICE_DIR,
            capture_output=True,
            encoding='utf-8',
            errors='replace',
            timeout=60
        )

        output = f" ● 当前系统: {SYS_OS}\n"
        output += f" ● 执行命令: `{decision.normalized_command}`\n"
        output += f" ● 退出码 (Exit Code): {result.returncode}\n"

        stdout = result.stdout.strip()
        stderr = result.stderr.strip()

        if result.returncode != 0 and ("prompt" in stderr.lower() or "y/n" in stdout.lower()):
            output += "\n💡 系统提示：命令可能由于交互式等待而失败。请重试并添加 -y 参数！"

        if stdout:
            output += f"\n[STDOUT]\n{stdout[-2000:] if len(stdout) > 2000 else stdout}"
        if stderr:
            output += f"\n[STDERR]\n{stderr[-2000:] if len(stderr) > 2000 else stderr}"

        if not stdout and not stderr:
            if result.returncode == 0:
                output += "\n(静默执行完毕：无终端输出)"
            else:
                output += "\n(异常退出：Exit Code 非 0，无错误日志输出)"

        return output

    except subprocess.TimeoutExpired:
        return make_error("timeout", "命令执行超时（60s）被熔断！请检查是否有阻塞式交互。")
    except Exception as e:
        return make_error("execution_error", str(e))
