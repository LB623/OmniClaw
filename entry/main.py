import os
import random
import signal
import sys
import time
import asyncio
from contextlib import asynccontextmanager
from langchain_core.messages import HumanMessage

from prompt_toolkit import PromptSession, print_formatted_text
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.styles import Style
from prompt_toolkit.application import in_terminal
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.completion import Completer, Completion

from rich.console import Console
from rich.console import Group
from rich.live import Live
from rich.markdown import Markdown
from rich.padding import Padding
from rich.text import Text
from rich.theme import Theme

rich_theme = Theme({
    "markdown.code": "bold cyan",
    "markdown.code_block": "dim cyan",
})
rich_console = Console(theme=rich_theme, force_terminal=True, color_system="truecolor")


_ACTION_WORDS = (
    "Thinking...",
    "Working...",
    "Beep boop...",
    "Eating bugs...",
    "Charging battery...",
    "Brewing coffee...",
    "Blinking lights...",
    "Polishing pixels...",
    "Scanning matrix...",
    "Warming up circuits...",
    "Syncing data...",
    "Pinging server...",
)
_SPINNER_FRAMES = ('⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏')


@asynccontextmanager
async def _cancel_current_turn_on_sigint(cancel_turn):
    """Map Ctrl+C to turn cancellation while Rich owns the terminal."""
    loop = asyncio.get_running_loop()
    previous_handler = signal.getsignal(signal.SIGINT)
    installed = False

    def request_cancel() -> None:
        loop.create_task(cancel_turn())

    try:
        loop.add_signal_handler(signal.SIGINT, request_cancel)
        installed = True
    except (NotImplementedError, RuntimeError, ValueError):
        pass
    try:
        yield
    finally:
        if installed:
            loop.remove_signal_handler(signal.SIGINT)
            signal.signal(signal.SIGINT, previous_handler)


class _BusyIndicator:
    def __init__(self, view):
        self.view = view

    def __rich__(self):
        elapsed, message = self.view.busy_status()
        frame = _SPINNER_FRAMES[int(elapsed * 12) % len(_SPINNER_FRAMES)]
        return Text.assemble(
            (frame, "dim"),
            (f" {message}", "dim"),
            (f" [{elapsed:.1f}s]", "bright_blue"),
        )


class _StreamingTurnView:
    """Build one persistent Rich transcript from runtime stream events."""

    def __init__(self, *, clock=time.monotonic, shuffle=random.shuffle):
        self.blocks: list[dict[str, str | bool]] = []
        self.current_message_index: int | None = None
        self.clock = clock
        self.started_at = clock()
        self.action_words = list(_ACTION_WORDS)
        shuffle(self.action_words)
        self.busy = True

    def busy_status(self) -> tuple[float, str]:
        elapsed = max(0.0, self.clock() - self.started_at)
        running_tool = next(
            (
                str(block["name"])
                for block in reversed(self.blocks)
                if block.get("kind") == "tool"
                and block.get("status") == "running"
            ),
            None,
        )
        if running_tool is not None:
            return elapsed, f"Executing Tool: {running_tool}..."
        index = int(elapsed) % len(self.action_words)
        return elapsed, self.action_words[index]

    def apply(self, event) -> None:
        if event.type == RuntimeEventType.MESSAGE_STARTED:
            self.blocks.append({"kind": "message", "content": ""})
            self.current_message_index = len(self.blocks) - 1
            self.busy = False
        elif event.type == RuntimeEventType.MESSAGE_DELTA:
            if self.current_message_index is None:
                self.blocks.append({"kind": "message", "content": ""})
                self.current_message_index = len(self.blocks) - 1
            block = self.blocks[self.current_message_index]
            block["content"] = str(block["content"]) + event.data["content"]
            self.busy = False
        elif event.type == RuntimeEventType.MESSAGE_RESET:
            if self.current_message_index is not None:
                self.blocks[self.current_message_index]["content"] = ""
        elif event.type == RuntimeEventType.MESSAGE_FINISHED:
            self.current_message_index = None
        elif event.type == RuntimeEventType.MESSAGE:
            self.blocks.append({
                "kind": "message",
                "content": event.data["content"],
            })
            self.current_message_index = None
            self.busy = False
        elif event.type == RuntimeEventType.TOOL_STARTED:
            self.blocks.append({
                "kind": "tool",
                "name": event.data["name"],
                "status": "running",
                "blocked": False,
            })
            self.busy = True
        elif event.type == RuntimeEventType.TOOL_FINISHED:
            index = next(
                (
                    block_index
                    for block_index, block in enumerate(self.blocks)
                    if block.get("kind") == "tool"
                    and block.get("name") == event.data["name"]
                    and block.get("status") == "running"
                ),
                None,
            )
            if index is None:
                self.blocks.append({
                    "kind": "tool",
                    "name": event.data["name"],
                    "status": "running",
                    "blocked": False,
                })
                index = len(self.blocks) - 1
            block = self.blocks[index]
            block["status"] = (
                "blocked"
                if event.data.get("blocked")
                else "success"
                if event.data.get("success", True)
                else "failed"
            )
            block["count"] = str(event.data.get("count", 1))
            self.busy = True
        elif event.type == RuntimeEventType.TURN_CANCELLED:
            self.blocks.append({"kind": "notice", "content": "已取消当前任务"})
            self.busy = False
        elif event.type == RuntimeEventType.ERROR:
            self.blocks.append({
                "kind": "error",
                "content": event.data["error"],
            })
            self.busy = False
        elif event.type == RuntimeEventType.TURN_FINISHED:
            self.busy = False

    def renderable(self):
        renderables = [Padding(Text("✦ OmniClaw", style="bold"), (0, 0, 0, 2))]
        for block in self.blocks:
            kind = block["kind"]
            if kind == "message":
                content = str(block.get("content", ""))
                if content:
                    renderables.append(Padding(
                        Markdown(content, code_theme="ansi_dark", hyperlinks=False),
                        (0, 0, 0, 4),
                    ))
            elif kind == "tool":
                name = str(block["name"])
                status = block["status"]
                if status == "running":
                    text = Text(f"🔧 正在调用: {name}", style="dim")
                elif status == "blocked":
                    count = int(str(block.get("count", "1")))
                    suffix = f" ×{count}" if count > 1 else ""
                    text = Text(f"🔒 预算拦截: {name}{suffix}", style="yellow")
                elif status == "success":
                    text = Text(f"✓ 调用成功: {name}", style="dim")
                else:
                    text = Text(f"✗ 调用失败: {name}", style="yellow")
                renderables.append(Padding(text, (0, 0, 0, 4)))
            elif kind == "notice":
                renderables.append(Padding(
                    Text(f"[ {block['content']} ]", style="yellow"),
                    (0, 0, 0, 4),
                ))
            elif kind == "error":
                renderables.append(Padding(
                    Text(f"[ 引擎异常: {block['content']} ]", style="red"),
                    (0, 0, 0, 4),
                ))
        if self.busy:
            renderables.append(Padding(
                _BusyIndicator(self),
                (0, 0, 0, 4),
            ))
        return Group(*renderables)

from omniclaw.core.agent import create_agent_app
from omniclaw.core.config import (
    ensure_workspace,
    load_context_token_budget,
    parse_context_token_budget,
)
from omniclaw.core.bus import task_queue
from omniclaw.core.heartbeat import pacemaker_loop
from omniclaw.core.logger import audit_logger
from omniclaw.core.runtime import AgentSession, RuntimeEventType
from omniclaw.core.runtime_status import (
    clear_runtime_status,
    write_runtime_status,
)
from omniclaw.core.thread_store import (
    DEFAULT_THREAD_ID,
    create_new_thread_id,
    load_current_thread_id,
)


class _ManualLoopContext:
    async def __aenter__(self):
        return None

    async def __aexit__(self, exc_type, exc, traceback):
        return False

def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')

def type_line(text: str, delay: float = 0.008):
    for ch in text:
        print(ch, end='', flush=True)
        time.sleep(delay)
    print()

def cprint(text="", end="\n"):
    print_formatted_text(ANSI(str(text)), end=end)


def _render_markdown(content: str) -> str:
    """渲染为 prompt_toolkit 可处理的 ANSI，禁用不兼容的 OSC 8 链接。"""
    md = Markdown(
        content,
        code_theme="ansi_dark",
        hyperlinks=False,
    )
    with rich_console.capture() as capture:
        rich_console.print(Padding(md, (0, 0, 0, 4)))
    return capture.get()


def print_banner(provider: str, model: str):
    clear_screen()

    CYAN = '\033[38;5;51m'
    PURPLE = '\033[38;5;141m'
    SILVER = '\033[38;5;250m'
    DIM = '\033[2m'
    BOLD = '\033[1m'
    RESET = '\033[0m'
    WHITE = '\033[37m'

    logo = f"""{WHITE}{BOLD}
  ██████╗ ███╗   ███╗███╗   ██╗██╗
 ██╔═══██╗████╗ ████║████╗  ██║██║
 ██║   ██║██╔████╔██║██╔██╗ ██║██║
 ██║   ██║██║╚██╔╝██║██║╚██╗██║██║
 ╚██████╔╝██║ ╚═╝ ██║██║ ╚████║██║
  ╚═════╝ ╚═╝     ╚═╝╚═╝  ╚═══╝╚═╝

  ██████╗██╗      █████╗ ██╗    ██╗
 ██╔════╝██║     ██╔══██╗██║    ██║
 ██║     ██║     ███████║██║ █╗ ██║
 ██║     ██║     ██╔══██║██║███╗██║
 ╚██████╗███████╗██║  ██║╚███╔███╔╝
  ╚═════╝╚══════╝╚═╝  ╚═╝ ╚══╝╚══╝
{RESET}"""

    cprint(logo)
    cprint(f"  {SILVER}Welcome to OmniClaw.\n  Ready to assist.  ( Active Model: {provider} / {model} ){RESET}\n")


async def async_main():
    from dotenv import load_dotenv
    env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    load_dotenv(env_path)

    ensure_workspace()

    current_provider = os.getenv("DEFAULT_PROVIDER", "aliyun")
    current_model = os.getenv("DEFAULT_MODEL", "glm-5")

    print_banner(current_provider, current_model)

    async with _ManualLoopContext():
        app = create_agent_app(provider_name=current_provider, model_name=current_model)

        # 持久化当前线程指针；新线程使用唯一 ID 隔离 checkpoint 对话状态。
        default_thread_id = os.getenv("OMNICLAW_THREAD_ID", DEFAULT_THREAD_ID)
        thread_id = load_current_thread_id(default_thread_id)
        startup_context_token_budget = load_context_token_budget()
        config = {
            "configurable": {
                "thread_id": thread_id,
                "context_token_budget": startup_context_token_budget,
            },
            "recursion_limit": 30,
        }
        agent_session = AgentSession(app, config)
        worker_busy = asyncio.Event()
        write_runtime_status(thread_id)
        audit_logger.log_event(
            thread_id=thread_id,
            event="runtime_started",
        )

        prompt_message = ANSI("  \033[38;5;75m❯\033[0m ")
        placeholder_text = ANSI("\033[3m\033[38;5;242minput...\033[0m")

        async def agent_worker():
            while True:
                user_input = await task_queue.get()
                worker_busy.set()
                if isinstance(user_input, str) and user_input.lower() in ["/exit", "/quit"]:
                    worker_busy.clear()
                    task_queue.task_done()
                    break

                try:
                    view = _StreamingTurnView()
                    async with _cancel_current_turn_on_sigint(
                        agent_session.cancel
                    ):
                        async with in_terminal():
                            with Live(
                                view.renderable(),
                                console=rich_console,
                                refresh_per_second=20,
                                transient=False,
                                vertical_overflow="visible",
                            ) as live:
                                async for event in agent_session.stream(user_input):
                                    view.apply(event)
                                    live.update(view.renderable(), refresh=False)
                                live.refresh()
                except Exception as exc:
                    async with in_terminal():
                        cprint(
                            "  \033[31m[ ⚠️ 会话异常 : "
                            f"{exc} ]\033[0m"
                        )
                worker_busy.clear()
                task_queue.task_done()

        async def user_input_loop():
            nonlocal config, agent_session

            custom_style = Style.from_dict({
                'bottom-toolbar': 'bg:default fg:default noreverse',
                'completion-menu.completion': 'bg:#2b2b2b fg:#5ac8fa',
                'completion-menu.completion.current': 'bg:#5ac8fa fg:#1e1e1e bold',
                'completion-menu.meta.completion': 'bg:#2b2b2b fg:#808080',
                'completion-menu.meta.completion.current': 'bg:#5ac8fa fg:#333333',
            })
            
            bindings = KeyBindings()
            @bindings.add('backspace')
            def _(event):
                b = event.current_buffer
                if b.selection_state:
                    b.delete_selection()
                elif b.cursor_position > 0:
                    b.delete_before_cursor(1)
                
                # 强制触发补全 (解决 prompt_toolkit 退格时吞掉菜单的 bug)
                import re
                text = b.document.text_before_cursor
                match = re.search(r'\S+$', text)
                if match and match.group(0).startswith('/'):
                    b.start_completion(select_first=False)

            @bindings.add('enter')
            def _(event):
                event.current_buffer.validate_and_handle()
                
            @bindings.add('escape', 'enter')
            def _(event):
                event.current_buffer.insert_text('\n')
                
            import re
            class SlashCommandCompleter(Completer):
                def __init__(self):
                    self.commands = {
                        '/clear': '清空屏幕 (保留上下文)',
                        '/cancel': '取消当前正在执行的任务',
                        '/new': '创建空白记忆的新线程',
                        '/token-budget': '查看或修改上下文 Token 预算',
                        '/exit': '保存记忆并休眠退出',
                        '/help': '查看所有可用快捷命令'
                    }

                def get_completions(self, document, complete_event):
                    text = document.text_before_cursor
                    # 精准提取光标前正在输入的连续字符（比如 "/ex"）
                    match = re.search(r'\S+$', text)
                    if not match:
                        return
                        
                    current_word = match.group(0)
                    if not current_word.startswith('/'):
                        return
                        
                    current_word = current_word.lower()
                    for cmd, desc in self.commands.items():
                        if cmd.startswith(current_word):
                            yield Completion(
                                cmd,
                                start_position=-len(current_word),
                                display_meta=desc
                            )

            slash_completer = SlashCommandCompleter()

            prompt_session = PromptSession(
                style=custom_style,
                erase_when_done=True,
                reserve_space_for_menu=len(slash_completer.commands),
                key_bindings=bindings,
                multiline=True,
                completer=slash_completer,
                complete_while_typing=True
            )

            while True:
                try:
                    user_input = await prompt_session.prompt_async(
                        prompt_message,
                        placeholder=placeholder_text,
                    )

                    user_input = user_input.strip()
                    if not user_input:
                        continue

                    # 本地命令拦截
                    if user_input.startswith("/"):
                        command_name, _, command_argument = user_input.partition(
                            " "
                        )
                        if command_name.lower() == "/token-budget":
                            cmd = command_name.lower()
                            cmd_arg = command_argument.strip().lower()
                        else:
                            cmd = user_input.lower()
                            cmd_arg = ""
                        if cmd in ["/exit", "/quit"]:
                            cprint("  \033[38;5;141m✦ 记忆已固化，OmniClaw 进入休眠。\033[0m")
                            await task_queue.put("/exit")
                            break
                        elif cmd == "/clear":
                            clear_screen()
                            print_banner(current_provider, current_model)
                            continue
                        elif cmd == "/cancel":
                            cancelled = await agent_session.cancel()
                            if not cancelled:
                                cprint("  \033[38;5;242m✦ 当前没有运行中的任务。\033[0m\n")
                            continue
                        elif cmd == "/token-budget":
                            if not cmd_arg:
                                current_budget = config["configurable"][
                                    "context_token_budget"
                                ]
                                cprint(
                                    "  \033[38;5;250m✦ 当前上下文 Token 预算: "
                                    f"{current_budget}\033[0m\n"
                                )
                                continue
                            if (
                                worker_busy.is_set()
                                or agent_session.is_running
                                or not task_queue.empty()
                            ):
                                cprint(
                                    "  \033[38;5;214m✦ 当前仍有任务执行或排队，"
                                    "请完成或取消后再修改上下文 Token 预算。\033[0m\n"
                                )
                                continue
                            if cmd_arg == "reset":
                                new_budget = startup_context_token_budget
                            else:
                                try:
                                    new_budget = parse_context_token_budget(cmd_arg)
                                except ValueError as exc:
                                    cprint(
                                        f"  \033[38;5;161m✦ {exc}"
                                        " 用法: /token-budget <正整数|reset>。"
                                        "\033[0m\n"
                                    )
                                    continue
                            config["configurable"][
                                "context_token_budget"
                            ] = new_budget
                            audit_logger.log_event(
                                thread_id=config["configurable"]["thread_id"],
                                event="context_token_budget_changed",
                                token_budget=new_budget,
                            )
                            cprint(
                                "  \033[38;5;141m✦ 上下文 Token 预算已设置为 "
                                f"{new_budget}，从下一轮开始生效。\033[0m\n"
                            )
                            continue
                        elif cmd == "/new":
                            if (
                                worker_busy.is_set()
                                or agent_session.is_running
                                or not task_queue.empty()
                            ):
                                cprint("  \033[38;5;214m✦ 当前仍有任务执行或排队，请完成或取消后再创建新线程。\033[0m\n")
                                continue

                            old_thread_id = config["configurable"]["thread_id"]
                            audit_logger.log_event(
                                thread_id=old_thread_id,
                                event="runtime_stopped",
                                reason="new_thread",
                            )
                            thread_id = create_new_thread_id()
                            config = {
                                "configurable": {
                                    "thread_id": thread_id,
                                    "context_token_budget": config[
                                        "configurable"
                                    ]["context_token_budget"],
                                },
                                "recursion_limit": 30,
                            }
                            agent_session = AgentSession(app, config)
                            write_runtime_status(thread_id)
                            audit_logger.log_event(
                                thread_id=thread_id,
                                event="runtime_started",
                            )
                            cprint(
                                "  \033[38;5;141m✦ 已创建空白记忆的新线程。"
                                "长期用户画像、文件和定时任务保持不变。\033[0m\n"
                            )
                            continue
                        elif cmd == "/help":
                            cprint("  \033[38;5;250m✦ 可用快捷命令:\033[0m")
                            cprint("    \033[38;5;75m/clear\033[0m : 清空当前屏幕显示 (不清除记忆上下文)")
                            cprint("    \033[38;5;75m/cancel\033[0m: 取消当前正在执行的任务；流式输出期间可按 Ctrl+C")
                            cprint("    \033[38;5;75m/new  \033[0m : 创建空白对话记忆的新线程")
                            cprint("    \033[38;5;75m/token-budget\033[0m: 查看当前上下文 Token 预算")
                            cprint("    \033[38;5;75m/token-budget <正整数|reset>\033[0m: 修改或重置预算")
                            cprint("    \033[38;5;75m/exit \033[0m : 保存记忆并退出程序")
                            cprint("    \033[38;5;75m/help \033[0m : 显示此帮助信息\n")
                            continue
                        else:
                            cprint(f"  \033[38;5;161m✦ 未知命令: {cmd}。输入 /help 查看可用命令。\033[0m\n")
                            continue

                    # 针对多行输入的显示优化
                    lines = user_input.split('\n')
                    if len(lines) > 1:
                        cprint(f"\033[48;2;38;38;38m\033[38;5;255m  ❯ {lines[0]}\033[0m")
                        for line in lines[1:]:
                            cprint(f"\033[48;2;38;38;38m\033[38;5;255m    {line}\033[0m")
                        cprint("")
                    else:
                        padded_bubble = f"  ❯ {user_input}    "
                        cprint(f"\033[48;2;38;38;38m\033[38;5;255m{padded_bubble}\033[0m\n")

                    await task_queue.put(user_input)

                except (KeyboardInterrupt, EOFError):
                    cprint("\n  \033[38;5;141m✦ 强制中断，OmniClaw 进入休眠。\033[0m")
                    await task_queue.put("/exit")
                    break
        worker = asyncio.create_task(agent_worker())
        heartbeat_worker = asyncio.create_task(pacemaker_loop(task_queue))
        await user_input_loop()
        await task_queue.join()
        worker.cancel()
        heartbeat_worker.cancel()
        current_thread_id = config["configurable"]["thread_id"]
        audit_logger.log_event(
            thread_id=current_thread_id,
            event="runtime_stopped",
            reason="exit",
        )

def main():
    try:
        asyncio.run(async_main())
    finally:
        clear_runtime_status()
        audit_logger.shutdown()

if __name__ == "__main__":
    main()
