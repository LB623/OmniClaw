import random
from rich.console import Console
from rich.text import Text

console = Console(force_terminal=True, color_system="truecolor")

logo_lines = [
    "  ██████╗ ███╗   ███╗███╗   ██╗██╗",
    " ██╔═══██╗████╗ ████║████╗  ██║██║",
    " ██║   ██║██╔████╔██║██╔██╗ ██║██║",
    " ██║   ██║██║╚██╔╝██║██║╚██╗██║██║",
    " ╚██████╔╝██║ ╚═╝ ██║██║ ╚████║██║",
    "  ╚═════╝ ╚═╝     ╚═╝╚═╝  ╚═══╝╚═╝",
    "",
    "  ██████╗██╗      █████╗ ██╗    ██╗",
    " ██╔════╝██║     ██╔══██╗██║    ██║",
    " ██║     ██║     ███████║██║ █╗ ██║",
    " ██║     ██║     ██╔══██║██║███╗██║",
    " ╚██████╗███████╗██║  ██║╚███╔███╔╝",
    "  ╚═════╝╚══════╝╚═╝  ╚═╝ ╚══╝╚══╝"
]

def render_gradient_logo():
    t = Text()
    # Gradient from magenta (#ff00ff) to cyan (#00ffff)
    colors = [
        "#ff00ff", "#df00ff", "#bf00ff", "#9f00ff", "#7f00ff",
        "#5f00ff", "#5f00ff",
        "#3f00ff", "#1f00ff", "#007fff", "#00bfff", "#00dfff", "#00ffff"
    ]
    for i, line in enumerate(logo_lines):
        color = colors[min(i, len(colors)-1)]
        t.append(line + "\n", style=f"bold {color}")
    return t

def render_white_logo():
    t = Text()
    for line in logo_lines:
        t.append(line + "\n", style="bold white")
    return t

def render_green_logo():
    t = Text()
    for line in logo_lines:
        t.append(line + "\n", style="bold bright_green")
    return t

print("\n" + "="*50)
console.print("[bold cyan]▶ 方案 1: 赛博朋克与渐变霓虹 (Cyberpunk Neon)[/bold cyan]")
print("="*50 + "\n")

console.print(render_gradient_logo())
console.print("  [bold magenta][ SYSTEM INITIALIZED ][/bold magenta] [dim]:: OMNICLAW CORE v4.0[/dim]")
console.print("  [bold cyan][ CONNECTION SECURE ][/bold cyan]  [dim]:: Neural Network Online[/dim]\n")
console.print("  [dim italic]\"sudo make me a sandwich.\"[/dim italic]\n")
console.print("  [bold green]●[/bold green] [dim]OmniClaw 终端已就绪。输入指令开始，或 /exit 退出。[/dim]\n")
console.print("  [bold #8d52ff]❯[/bold #8d52ff] [dim italic]input...[/dim italic]\n")


print("\n" + "="*50)
console.print("[bold cyan]▶ 方案 2: 极简苹果风 (Minimalist Clean)[/bold cyan]")
print("="*50 + "\n")

console.print(render_white_logo())
console.print("  [dim]Welcome to OmniClaw.\n  Ready to assist.[/dim]\n")
console.print("  [bold bright_blue]❯[/bold bright_blue] [dim italic]input...[/dim italic]\n")


print("\n" + "="*50)
console.print("[bold cyan]▶ 方案 3: 硬核黑客终端 (Hacker Matrix)[/bold cyan]")
print("="*50 + "\n")

console.print(render_green_logo())
console.print("  [dim green][*] Loading Neural Core...     \\[ OK ][/dim green]")
console.print("  [dim green][*] Mounting Office Sandbox... \\[ OK ][/dim green]")
console.print("  [dim green][*] Establishing Uplink...     \\[ OK ][/dim green]\n")
console.print("  [bold green]OmniClaw v4.0. System Ready. Type /exit to abort.[/bold green]\n")
console.print("  [bold bright_green]omniclaw@local:~#[/bold bright_green] [dim italic]input...[/dim italic]\n")
