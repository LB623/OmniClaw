import os
import sys
import time
import asyncio
import random
from langchain_core.messages import HumanMessage, RemoveMessage, ToolMessage, AIMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from prompt_toolkit import PromptSession, print_formatted_text
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.styles import Style
from prompt_toolkit.application import get_app
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.completion import Completer, Completion

from rich.console import Console
from rich.markdown import Markdown
from rich.padding import Padding
from rich.theme import Theme

rich_theme = Theme({
    "markdown.code": "bold cyan",
    "markdown.code_block": "dim cyan",
})
rich_console = Console(theme=rich_theme, force_terminal=True, color_system="truecolor")

from omniclaw.core.agent import create_agent_app
from omniclaw.core.config import DB_PATH
from omniclaw.core.config import ensure_workspace
from omniclaw.core.bus import task_queue
from omniclaw.core.heartbeat import pacemaker_loop

def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')

def type_line(text: str, delay: float = 0.008):
    for ch in text:
        print(ch, end='', flush=True)
        time.sleep(delay)
    print()

def cprint(text="", end="\n"):
    print_formatted_text(ANSI(str(text)), end=end)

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


async def rollback_failed_turn(app, config, existing_message_ids: set[str]) -> None:
    """移除失败调用写入 checkpoint 的本轮消息，避免污染后续对话。"""
    snapshot = await app.aget_state(config)
    removals = [
        RemoveMessage(id=message.id)
        for message in snapshot.values.get("messages", [])
        if message.id and message.id not in existing_message_ids
    ]
    if removals:
        await app.aupdate_state(
            config,
            {"messages": removals},
        )


async def async_main():
    from dotenv import load_dotenv
    env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    load_dotenv(env_path)

    ensure_workspace()

    current_provider = os.getenv("DEFAULT_PROVIDER", "aliyun")
    current_model = os.getenv("DEFAULT_MODEL", "glm-5")

    print_banner(current_provider, current_model)

    async with AsyncSqliteSaver.from_conn_string(DB_PATH) as memory:
        app = create_agent_app(provider_name=current_provider, model_name=current_model, checkpointer=memory)

        class SpinnerState:
            action_words = [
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
                "Pinging server..."
            ]
            current_words = []
            is_spinning = False
            start_time = 0
            frames = ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏']
            is_tool_calling = False
            tool_msg = ""

        spinner = SpinnerState()
        redraw_event = asyncio.Event()

        # 单 Agent 架构使用新线程 ID，避免加载旧 Supervisor-Worker 状态
        thread_id = os.getenv("OMNICLAW_THREAD_ID", "local_geek_master_v4_single_agent")
        config = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": 30,
        }


        def get_bottom_toolbar():
            if not spinner.is_spinning:
                return ANSI("")

            elapsed = time.time() - spinner.start_time
            if spinner.is_tool_calling:
                display_msg = spinner.tool_msg
            else:
                idx_word = int(elapsed) % len(spinner.current_words)
                display_msg = f"{spinner.current_words[idx_word]}"

            idx_frame = int(elapsed * 12) % len(spinner.frames)
            frame = spinner.frames[idx_frame]

            return ANSI(f"  \033[38;5;250m{frame} {display_msg}\033[0m \033[38;5;75m[{elapsed:.1f}s]\033[0m")

        prompt_message = ANSI("  \033[38;5;75m❯\033[0m ")
        placeholder_text = ANSI("\033[3m\033[38;5;242minput...\033[0m")

        async def agent_worker():
            while True:
                user_input = await task_queue.get()
                if isinstance(user_input, str) and user_input.lower() in ["/exit", "/quit"]:
                    task_queue.task_done()
                    break

                spinner.current_words = spinner.action_words.copy()
                random.shuffle(spinner.current_words)

                spinner.start_time = time.time()
                spinner.is_spinning = True
                spinner.is_tool_calling = False
                redraw_event.set()

                input_message = (
                    user_input
                    if isinstance(user_input, HumanMessage)
                    else HumanMessage(content=str(user_input))
                )
                inputs = {"messages": [input_message]}
                state_before = await app.aget_state(config)
                existing_message_ids = {
                    message.id
                    for message in state_before.values.get("messages", [])
                    if message.id
                }

                # 记录本轮已展示的 message ID，避免重复输出
                shown_message_ids: set = set()

                try:
                    async for event in app.astream(
                        inputs,
                        config=config,
                        stream_mode="updates",
                    ):
                        for node_name, node_data in event.items():
                            if node_name == "agent":
                                msgs = node_data.get("messages", [])
                                if not msgs:
                                    continue

                                # 检查是否有 tool calls
                                has_tool_calls = False
                                for msg in msgs:
                                    if hasattr(msg, "tool_calls") and msg.tool_calls:
                                        has_tool_calls = True
                                        for tc in msg.tool_calls:
                                            spinner.is_tool_calling = True
                                            spinner.tool_msg = f"Executing Tool: {tc['name']}..."
                                            # 我们不再在这里刷屏打印，只让底部的 Spinner 动态显示
                                            # 等待 tools 节点执行完毕后，统一打印一行灰色折叠提示

                                if has_tool_calls:
                                    continue

                                # 无 tool_calls → 最终文本回复，仅展示未展示过的
                                final_texts = []
                                for msg in msgs:
                                    msg_id = getattr(msg, "id", None)
                                    if msg_id and msg_id in shown_message_ids:
                                        continue
                                    if hasattr(msg, "content") and msg.content:
                                        content = msg.content
                                        # 跳过内部标记消息
                                        if isinstance(content, str) and "[Supervisor" in content:
                                            continue
                                        final_texts.append(content)
                                        if msg_id:
                                            shown_message_ids.add(msg_id)

                                if final_texts:
                                    spinner.is_spinning = False
                                    redraw_event.clear()
                                    for text in final_texts:
                                        content = str(text).strip()
                                        if content:
                                            cprint("  \033[1m✦ OmniClaw\033[0m")
                                            md = Markdown(content, code_theme="ansi_dark")
                                            with rich_console.capture() as capture:
                                                rich_console.print(Padding(md, (0, 0, 0, 4)))
                                            rendered_text = capture.get()
                                            cprint(rendered_text, end="")
                                            cprint("")

                            elif node_name == "tools":
                                spinner.is_tool_calling = False
                                msgs = node_data.get("messages", [])
                                for msg in msgs:
                                    name = getattr(msg, "name", None)
                                    if name:
                                        cprint(f"  \033[38;5;242m[✓] 🔧 完成调用: {name}\033[0m")
                                cprint("")

                except Exception as e:
                    spinner.is_spinning = False
                    redraw_event.clear()
                    try:
                        await rollback_failed_turn(
                            app,
                            config,
                            existing_message_ids,
                        )
                    except Exception:
                        pass
                    cprint(f"  \033[31m[ ⚠️ 引擎异常 : {e} ]\033[0m")

                spinner.is_spinning = False
                redraw_event.clear()
                cprint()
                task_queue.task_done()

        async def user_input_loop():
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
                        '/exit': '保存记忆并休眠退出',
                        '/quit': '保存记忆并休眠退出',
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

            session = PromptSession(
                bottom_toolbar=get_bottom_toolbar,
                style=custom_style,
                erase_when_done=True,
                reserve_space_for_menu=0,
                key_bindings=bindings,
                multiline=True,
                completer=slash_completer,
                complete_while_typing=True
            )

            async def redraw_timer():
                while True:
                    await redraw_event.wait()
                    while spinner.is_spinning:
                        try:
                            get_app().invalidate()
                        except Exception:
                            pass
                        await asyncio.sleep(0.08)

            redraw_task = asyncio.create_task(redraw_timer())

            while True:
                try:
                    user_input = await session.prompt_async(
                        prompt_message,
                        placeholder=placeholder_text,
                    )

                    user_input = user_input.strip()
                    if not user_input:
                        continue

                    # 本地命令拦截
                    if user_input.startswith("/"):
                        cmd = user_input.lower()
                        if cmd in ["/exit", "/quit"]:
                            cprint("  \033[38;5;141m✦ 记忆已固化，OmniClaw 进入休眠。\033[0m")
                            await task_queue.put("/exit")
                            break
                        elif cmd == "/clear":
                            clear_screen()
                            print_banner(current_provider, current_model)
                            continue
                        elif cmd == "/help":
                            cprint("  \033[38;5;250m✦ 可用快捷命令:\033[0m")
                            cprint("    \033[38;5;75m/clear\033[0m : 清空当前屏幕显示 (不清除记忆上下文)")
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

            redraw_task.cancel()

        with patch_stdout():
            worker = asyncio.create_task(agent_worker())
            heartbeat_worker = asyncio.create_task(pacemaker_loop(task_queue, check_interval=10))
            await user_input_loop()
            await task_queue.join()
            worker.cancel()
            heartbeat_worker.cancel()

def main():
    asyncio.run(async_main())

if __name__ == "__main__":
    main()
