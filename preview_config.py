import questionary
from prompt_toolkit.styles import Style
from rich.console import Console
from rich.panel import Panel

console = Console()

def print_panel():
    console.print(Panel(
        "Welcome to OmniClaw.\n[dim]请完成模型配置，密钥将被安全固化在本地。[/dim]",
        title="[bold white]OmniClaw Config[/bold white]",
        border_style="white"
    ))

choices = [
    "openai", 
    "anthropic", 
    "deepseek (openai compatible)", 
    "minimax (openai compatible)",
    "other"
]

# 方案 1：纯粹黑白灰
style_1 = Style([
    ('qmark', 'fg:#808080'),
    ('question', 'fg:#ffffff bold'),
    ('answer', 'fg:#ffffff bold'),
    ('pointer', 'fg:#ffffff bold'),
    ('highlighted', 'fg:#ffffff bold'),
    ('selected', 'fg:#ffffff'),
    ('instruction', 'fg:#808080 dim'),
])

# 方案 2：苹果强调蓝
style_2 = Style([
    ('qmark', 'fg:#808080'),
    ('question', 'fg:#5ac8fa bold'),
    ('answer', 'fg:#5ac8fa bold'),
    ('pointer', 'fg:#5ac8fa bold'),
    ('highlighted', 'fg:#5ac8fa bold'),
    ('selected', 'fg:#5ac8fa'),
    ('instruction', 'fg:#808080 dim'),
])

# 方案 3：深空银灰
style_3 = Style([
    ('qmark', 'fg:#cccccc'),
    ('question', 'fg:#aaaaaa bold'),
    ('answer', 'fg:#ffffff bold'),
    ('pointer', 'fg:#ffffff bold'),
    ('highlighted', 'fg:#ffffff bold'),
    ('selected', 'fg:#ffffff'),
    ('instruction', 'fg:#808080 dim'),
])

print("\n" + "="*60)
console.print("[bold cyan]▶ 方案 1: 纯粹黑白灰 (Monochrome)[/bold cyan]")
print("="*60)
print_panel()
questionary.select("选择你的模型提供商 (Provider):", choices=choices, style=style_1, instruction="(按上下键体验效果，回车确认)").ask()

print("\n" + "="*60)
console.print("[bold cyan]▶ 方案 2: 苹果强调蓝 (Apple Accent Blue)[/bold cyan]")
print("="*60)
print_panel()
questionary.select("选择你的模型提供商 (Provider):", choices=choices, style=style_2, instruction="(按上下键体验效果，回车确认)").ask()

print("\n" + "="*60)
console.print("[bold cyan]▶ 方案 3: 深空银灰 (Space Silver)[/bold cyan]")
print("="*60)
print_panel()
questionary.select("选择你的模型提供商 (Provider):", choices=choices, style=style_3, instruction="(按上下键体验效果，回车确认)").ask()
