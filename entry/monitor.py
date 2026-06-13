import time
import json
import os
from collections import deque
from datetime import datetime

from rich.console import Console
from rich.theme import Theme
from rich.panel import Panel
from rich.text import Text
from rich.align import Align
from rich import box
from rich.layout import Layout
from rich.live import Live

from omniclaw.core.thread_store import (
    DEFAULT_THREAD_ID,
    load_current_thread_id,
)
from omniclaw.core.runtime_status import is_runtime_online

omni_theme = Theme({
    "info": "dim cyan",
    "warning": "color(141)",
    "error": "bold red",
    "llm_input": "dim white",
    "tool_call": "bold yellow",
    "tool_result": "bold green",
    "ai_message": "bold bright_magenta",
    "timestamp": "dim white"
})

console = Console(theme=omni_theme)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
default_thread_id = os.getenv("OMNICLAW_THREAD_ID", DEFAULT_THREAD_ID)

class DashboardState:
    def __init__(self):
        self.events = deque(maxlen=40)  # 左侧事件流，保留最后40条
        self.active_tool = "等待指令..."
        self.active_tool_args = "{}"
        self.latest_result = "暂无结果"
        self.system_status = "等待主程序状态..."
        self.last_update_ts = ""
        self.runtime_online = False

state = DashboardState()


def _log_file_for_thread(current_thread_id: str) -> str:
    return os.path.join(
        PROJECT_ROOT,
        "logs",
        f"{current_thread_id}.jsonl",
    )


def _reset_dashboard_state() -> None:
    global state
    state = DashboardState()


def _sync_runtime_status(current_thread_id: str) -> None:
    if is_runtime_online(current_thread_id):
        if not state.runtime_online:
            state.runtime_online = True
            state.active_tool = "等待指令..."
            state.active_tool_args = "{}"
            state.system_status = "在线，等待指令"
            state.latest_result = "主程序运行中"
        return
    if state.runtime_online:
        state.events.append(
            "[warning]● 未检测到 OmniClaw 主进程[/warning]"
        )
    state.runtime_online = False
    state.active_tool = "未运行"
    state.active_tool_args = "{}"
    state.system_status = "主程序已退出"
    state.latest_result = "日志监听仍在运行，等待 OmniClaw 再次启动"


def _visible_events(terminal_height: int | None = None):
    height = terminal_height or console.size.height
    max_visible = max(1, height - 7)
    return list(state.events)[-max_visible:]


def make_layout() -> Layout:
    layout = Layout(name="root")
    layout.split(
        Layout(name="header", size=3),
        Layout(name="main", ratio=1)
    )
    layout["main"].split_row(
        Layout(name="left", ratio=6),
        Layout(name="right", ratio=4)
    )
    layout["right"].split_column(
        Layout(name="top_right", ratio=1),
        Layout(name="bottom_right", ratio=1)
    )
    return layout

def generate_header() -> Panel:
    grid = Text(justify="center")
    grid.append("👾 OmniClaw Live Dashboard ", style="bold color(141)")
    if state.last_update_ts:
        grid.append(f"| 最后更新: {state.last_update_ts}", style="dim white")
    return Panel(grid, style="color(141)", box=box.ROUNDED)

def generate_left_panel() -> Panel:
    content = Text()
    for ev in _visible_events():
        # 使用 Text.from_markup 解析字符串里的富文本标签
        content.append(Text.from_markup(ev + "\n"))

    return Panel(
        Align.left(content, vertical="bottom"),
        title="[bold white]✦ Event Stream (事件流)[/bold white]",
        border_style="cyan",
        box=box.ROUNDED
    )

def generate_top_right() -> Panel:
    content = Text()
    content.append(f"当前执行工具: ", style="bold white")
    content.append(f"{state.active_tool}\n\n", style="bold color(141)")
    content.append("传入参数:\n", style="dim white")
    content.append(f"{state.active_tool_args}", style="color(141)")
    
    return Panel(
        content,
        title="[bold white]✦ Active Intention (当前意图)[/bold white]",
        border_style="color(141)",
        box=box.ROUNDED
    )

def generate_bottom_right() -> Panel:
    content = Text()
    content.append("系统底层状态: ", style="bold white")
    content.append(f"{state.system_status}\n\n", style="warning")
    content.append("最新环境回传:\n", style="dim white")
    content.append(f"{state.latest_result}", style="cyan")
    
    return Panel(
        content,
        title="[bold white]✦ Environment (环境反馈)[/bold white]",
        border_style="cyan",
        box=box.ROUNDED
    )

def update_layout(layout: Layout):
    layout["header"].update(generate_header())
    layout["left"].update(generate_left_panel())
    layout["top_right"].update(generate_top_right())
    layout["bottom_right"].update(generate_bottom_right())

def tail_f(filepath, should_stop=None):
    should_stop = should_stop or (lambda: False)
    if not os.path.exists(filepath):
        state.events.append("[warning]⏳ 等待日志文件生成...[/warning]")
        while not os.path.exists(filepath):
            if should_stop():
                return
            time.sleep(0.5)
            yield None
    if should_stop():
        return

    # 使用同一个文件游标完成历史回放和实时跟随，避免回放期间新增的日志被跳过。
    with open(filepath, 'rb') as f:
        f.seek(0, 2)
        initial_end = f.tell()
        read_start = max(0, initial_end - 50000)
        f.seek(read_start)
        raw = f.read(initial_end - read_start).decode('utf-8', errors='replace')
        for line in raw.splitlines()[-50:]:
            if should_stop():
                return
            yield line

        state.events.append("[dim cyan]✦ 日志监听已连接，等待主程序事件...[/dim cyan]")
        f.seek(initial_end)

        # Follow 模式：500ms 轮询，避免 10Hz 忙等待
        while True:
            if should_stop():
                return
            where = f.tell()
            line = f.readline()
            if not line:
                time.sleep(0.5)
                f.seek(where)
                yield None
            else:
                yield line.decode('utf-8', errors='replace')

def process_event(line: str):
    try:
        data = json.loads(line.strip())
        event = data.get("event")
        ts_str = data.get("ts", "")
        try:
            if ts_str.endswith('Z'): ts_str = ts_str[:-1] + '+00:00'
            dt_local = datetime.fromisoformat(ts_str).astimezone()
            ts = dt_local.strftime("%H:%M:%S")
        except:
            ts = ts_str.split("T")[-1][:8]

        state.last_update_ts = ts
        prefix = f"[dim white][{ts}][/dim white] "

        if event == "llm_input":
            count = data.get("message_count", 0)
            msg = f"{prefix}[dim cyan]🧠 神经元唤醒：发送了 {count} 条上下文记忆...[/dim cyan]"
            state.events.append(msg)
            state.active_tool = "模型思考中..."
            state.active_tool_args = "{}"
            state.system_status = "思考中 (Thinking)"

        elif event == "tool_call":
            tool_name = data.get("tool", "unknown")
            args_dict = data.get("args", {})
            args_str = json.dumps(args_dict, ensure_ascii=False, indent=2)
            
            msg = f"{prefix}[bold color(141)]● 意图决断:[/bold color(141)] 使用工具 {tool_name}"
            state.events.append(msg)
            
            state.active_tool = tool_name
            state.active_tool_args = args_str
            state.system_status = f"执行工具中: {tool_name}"
            state.latest_result = "等待执行结果..."

        elif event == "tool_result":
            tool_name = data.get("tool", "unknown")
            result = data.get("result_summary", "")
            
            msg = f"{prefix}[bold cyan]● 环境回传:[/bold cyan] {tool_name} 执行完毕。"
            state.events.append(msg)
            
            display_result = result[:500] + "\n...[截断]..." if len(result) > 500 else result
            state.latest_result = display_result
            state.system_status = "空闲/分析结果中"

        elif event == "system_action":
            action = data.get("content", "")
            msg = f"{prefix}[warning]✦ 底层状态机:[/warning] {action}"
            state.events.append(msg)
            state.system_status = action
            
        elif event == "ai_message":
            msg = f"{prefix}[bold bright_magenta]💬 OmniClaw:[/bold bright_magenta] 完成思考并回复了消息"
            state.events.append(msg)
            state.active_tool = "等待指令..."
            state.active_tool_args = "{}"
            state.system_status = "休眠中 (Listening)"
            state.latest_result = "AI 已回复，等待你的新指令"

        elif event == "runtime_started":
            state.runtime_online = True
            state.events.append(
                f"{prefix}[bold green]● OmniClaw 主程序已启动[/bold green]"
            )
            state.active_tool = "等待指令..."
            state.active_tool_args = "{}"
            state.system_status = "在线，等待指令"
            state.latest_result = "主程序运行中"

        elif event == "runtime_stopped":
            state.runtime_online = False
            state.events.append(
                f"{prefix}[warning]● OmniClaw 主程序已退出[/warning]"
            )
            state.active_tool = "未运行"
            state.active_tool_args = "{}"
            state.system_status = "主程序已退出"
            state.latest_result = "日志监听仍在运行，等待 OmniClaw 再次启动"

    except Exception:
        pass

def main():
    try:
        console.clear()
        layout = make_layout()

        # 使用 alternate screen 保证退出后恢复原终端状态
        with Live(layout, refresh_per_second=10, screen=True):
            current_thread_id = load_current_thread_id(default_thread_id)
            while True:
                log_file = _log_file_for_thread(current_thread_id)

                def thread_changed():
                    return (
                        load_current_thread_id(default_thread_id)
                        != current_thread_id
                    )

                for line in tail_f(log_file, should_stop=thread_changed):
                    if line:
                        process_event(line)
                    _sync_runtime_status(current_thread_id)
                    update_layout(layout)

                current_thread_id = load_current_thread_id(default_thread_id)
                _reset_dashboard_state()
                update_layout(layout)
                
    except KeyboardInterrupt:
        console.print("\n[warning]✦ 监控网络已断开。[/warning]")

if __name__ == "__main__":
    main()
