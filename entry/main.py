import os
import sys
import time
import asyncio
import random
from langchain_core.messages import HumanMessage, RemoveMessage, ToolMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from prompt_toolkit import PromptSession, print_formatted_text
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.styles import Style
from prompt_toolkit.application import get_app

from omniclaw.core.agent import create_agent_app
from omniclaw.core.config import DB_PATH
from omniclaw.core.bus import task_queue
from omniclaw.core.heartbeat import pacemaker_loop

def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')

def type_line(text: str, delay: float = 0.008):
    for ch in text:
        print(ch, end='', flush=True)
        time.sleep(delay)
    print()

def print_banner():
    clear_screen()

    CYAN = '\033[38;5;51m'
    PURPLE = '\033[38;5;141m'
    SILVER = '\033[38;5;250m'
    DIM = '\033[2m'
    BOLD = '\033[1m'
    RESET = '\033[0m'
    WHITE = '\033[37m'

    logo = f"""{CYAN}{BOLD}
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

    sub_title = f"{WHITE}{BOLD} 👾 Welcome to the {PURPLE}{BOLD}OmniClaw{RESET}{WHITE}{BOLD} !  {RESET}"

    quotes = [
        "It works on my machine.",
        "It compiles! Ship it.",
        "Git commit, push, pray.",
        "There's no place like 127.0.0.1.",
        "sudo make me a sandwich.",
        "Works fine in dev.",
        "May the source be with you.",
        "Ctrl+C, Ctrl+V, Deploy.",
        "Hello, World."
    ]
    quote = random.choice(quotes)
    meta = f" {SILVER}✦{RESET} {CYAN}{quote}{RESET}"

    tip = (
        f"{PURPLE} ✦ {RESET}"
        f"{SILVER}{PURPLE}{BOLD}OmniClaw{RESET} 已完成启动。输入命令开始，输入 {PURPLE}/exit{RESET}{SILVER} 退出。{RESET}\n"
    )

    print(logo)
    print(sub_title)
    print()
    time.sleep(0.12)
    print(meta)
    print()
    type_line(tip, delay=0.004)


def cprint(text="", end="\n"):
    print_formatted_text(ANSI(str(text)), end=end)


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
            {
                "messages": removals,
                "next_worker": "FINISH",
                "loop_count": 0,
            },
        )


async def async_main():
    print_banner()

    from dotenv import load_dotenv
    env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    load_dotenv(env_path)

    current_provider = os.getenv("DEFAULT_PROVIDER", "aliyun")
    current_model = os.getenv("DEFAULT_MODEL", "glm-5")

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

        thread_id = os.getenv("OMNICLAW_THREAD_ID", "local_geek_master_v3")
        config = {"configurable": {"thread_id": thread_id}}


        def get_bottom_toolbar():
            if not spinner.is_spinning:
                return ANSI("")

            elapsed = time.time() - spinner.start_time
            if spinner.is_tool_calling:
                display_msg = spinner.tool_msg
            else:
                idx_word = int(elapsed) % len(spinner.current_words)
                display_msg = f"👾 {spinner.current_words[idx_word]}"

            idx_frame = int(elapsed * 12) % len(spinner.frames)
            frame = spinner.frames[idx_frame]

            return ANSI(f"  \033[38;5;51m{frame}\033[0m \033[38;5;250m{display_msg}\033[0m \033[38;5;141m[{elapsed:.1f}s]\033[0m")

        prompt_message = ANSI("  \033[38;5;51m❯\033[0m ")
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
                try:
                    async for event in app.astream(
                        inputs,
                        config=config,
                        stream_mode="updates",
                    ):
                        for node_name, node_data in event.items():
                            if node_name == "supervisor":
                                msgs = node_data.get("messages", [])
                                if not msgs:
                                    continue

                                # Check for direct response from supervisor (fallback/error only)
                                direct_msgs = [m for m in msgs
                                    if hasattr(m, "content") and m.content
                                    and "[Supervisor" not in str(m.content)]
                                if direct_msgs:
                                    spinner.is_spinning = False
                                    for dm in direct_msgs:
                                        cprint(f"  \033[38;5;141m❯\033[0m \033[38;5;250m{dm.content.strip()}\033[0m")
                                    continue

                                # Routing spinner
                                last_msg = msgs[-1]
                                content = getattr(last_msg, "content", "")
                                if content and "[Supervisor" in str(content):
                                    if "FINISH" in str(content):
                                        spinner.is_spinning = False
                                    else:
                                        if "coder" in str(content):
                                            spinner.tool_msg = "Supervisor → Coder"
                                        elif "researcher" in str(content):
                                            spinner.tool_msg = "Supervisor → Researcher"
                                        elif "general" in str(content):
                                            spinner.tool_msg = "Supervisor → General"
                                        spinner.is_tool_calling = True

                            elif node_name in ("coder", "researcher", "general"):
                                msgs = node_data.get("messages", [])
                                if not msgs:
                                    continue

                                # Check all recent messages for tool calls
                                has_tool_calls = False
                                for msg in msgs:
                                    if hasattr(msg, "tool_calls") and msg.tool_calls:
                                        has_tool_calls = True
                                        for tc in msg.tool_calls:
                                            spinner.is_tool_calling = True
                                            spinner.tool_msg = f"[{node_name}] {tc['name']}..."
                                            cprint(f"  ●\033[38;5;51m [{node_name}] Tool Call: \033[0m{tc['name']}")
                                            cprint('')

                                # Show final text response (skip supervisor routing messages)
                                if not has_tool_calls:
                                    user_visible = [m for m in msgs
                                        if hasattr(m, "content") and m.content
                                        and "[Supervisor" not in str(m.content)]
                                    if user_visible:
                                        last_msg = user_visible[-1]
                                        spinner.is_spinning = False

                                        lines = last_msg.content.strip().split('\n')
                                        if lines:
                                            formatted_out = f"  \033[38;5;141m❯\033[0m \033[38;5;250m{lines[0]}"
                                            for line in lines[1:]:
                                                formatted_out += f"\n    {line}"
                                            formatted_out += "\033[0m"
                                            cprint(formatted_out)

                            elif node_name == "tools":
                                spinner.is_tool_calling = False

                except Exception as e:
                    spinner.is_spinning = False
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
                cprint()
                task_queue.task_done()

        async def user_input_loop():
            custom_style = Style.from_dict({
                'bottom-toolbar': 'bg:default fg:default noreverse',
            })
            session = PromptSession(
                bottom_toolbar=get_bottom_toolbar,
                style=custom_style,
                erase_when_done=True,
                reserve_space_for_menu=0
            )

            async def redraw_timer():
                while True:
                    if spinner.is_spinning:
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


                    padded_bubble = f"  ❯ {user_input}    "
                    cprint(f"\033[48;2;38;38;38m\033[38;5;255m{padded_bubble}\033[0m\n")

                    await task_queue.put(user_input)
                    if user_input.lower() in ["/exit", "/quit"]:
                        cprint("  \033[38;5;141m✦ 记忆已固化，OmniClaw 进入休眠。\033[0m")
                        break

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
