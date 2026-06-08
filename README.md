# OmniClaw

A multi-agent AI terminal built with LangGraph. Designed as a personal research platform for agent architecture exploration.

## Features

- **Agent Loop** — LangGraph-powered StateGraph with tool-calling and SQLite checkpoint persistence
- **12 Built-in Tools** — calculator, time, user profile memory, file I/O, shell execution, task scheduling
- **Sandbox** — path-traversal-protected file system and shell execution within a restricted workspace
- **Lazy Skill Loader** — external skills as first-class tools with help/run two-phase execution
- **Async REPL** — prompt_toolkit-based terminal with live spinner, tool call visualization, and real-time audit logging
- **Multi-Provider** — supports OpenAI-compatible, Anthropic, and Ollama backends
- **Scheduled Tasks** — background heartbeat loop for one-shot and recurring reminders
- **Context Management** — turn-based sliding window with automatic summarization

## Quick Start

```bash
# Install
pip install -e .

# Configure
omniclaw config

# Run
omniclaw run

# Monitor (in another terminal)
omniclaw monitor
```

## Project Structure

```
OmniClaw/
├── omniclaw/core/          # Core agent + tool system
│   ├── agent.py            # Agent graph definition
│   ├── context.py          # AgentState + context trimming
│   ├── provider.py         # LLM provider factory
│   ├── skill_loader.py     # Lazy external skill loading
│   ├── heartbeat.py        # Scheduled task pacemaker
│   ├── logger.py           # JSONL audit logger
│   └── tools/
│       ├── base.py         # Tool base classes
│       ├── builtins.py     # 12 built-in tools
│       └── sandbox_tools.py # File I/O + shell sandbox
├── entry/                  # CLI + REPL
│   ├── cli.py              # Typer CLI
│   ├── main.py             # Async REPL loop
│   └── monitor.py          # Live log viewer
├── tests/                  # pytest test suite
└── docs/                   # Architecture + guides
```

## Architecture

See [docs/architecture.md](docs/architecture.md) for the full system design.

## License

MIT
