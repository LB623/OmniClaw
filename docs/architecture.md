# OmniClaw Architecture

## Overview

OmniClaw is a tool-augmented AI agent with a REPL interface. The current architecture is a single-agent LangGraph StateGraph. The planned evolution is toward a Supervisor-Worker multi-agent system.

## Current Architecture (v1 — Single Agent)

### Agent Graph

```
START → [agent] ──(has tool_calls?)──→ [tools] → [agent]
              \                            /
               └──────(no)──→ END ←───────┘
```

Two nodes, one conditional edge:

1. **agent** — The core "brain" node. Receives the full message history, runs it through the LLM (with bound tools), and returns either a text response or tool call requests.
2. **tools** — Executes tool calls via LangGraph's `ToolNode`, returns results back to `agent`.

The `tools_condition` function (LangGraph prebuilt) routes: tool calls → `tools`, plain text → `END`.

### AgentState

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]  # LangGraph reducer
    summary: str                                           # Compressed context
```

The `add_messages` reducer auto-appends messages and deduplicates by ID.

### Context Window Management

- Messages are grouped into "turns" (one `HumanMessage` → next `HumanMessage`)
- When `total_turns >= trigger_turns` (default 40), the oldest turns are discarded
- Discarded turns are summarized via LLM into a <150 char summary stored in `state["summary"]`
- Old messages are physically removed from LangGraph state via `RemoveMessage`

### Tool System

12 built-in tools organized into categories:

| Category | Tools |
|----------|-------|
| **Sandbox I/O** | `list_office_files`, `read_office_file`, `write_office_file`, `execute_office_shell` |
| **Memory** | `save_user_profile` |
| **Task Scheduling** | `schedule_task`, `list_scheduled_tasks`, `delete_scheduled_task`, `modify_scheduled_task` |
| **Utility** | `calculator`, `get_current_time` |
| **System** | `get_system_model_info` |

**External Skills**: Lazily loaded from `workspace/office/skills/` directories. Each skill has a `SKILL.md` with metadata. Skills follow a two-phase pattern: `mode='help'` (read manual) → `mode='run'` (execute).

### Sandbox Security

All file I/O and shell execution is confined to `workspace/office/`. Shell commands are filtered against 5 dangerous patterns:
- `..` (parent traversal)
- Absolute paths (`/` on Unix, `\` and `C:` on Windows)
- Home directory shortcuts (`~`)

### LLM Provider Layer

Factory pattern in `provider.py` supports:
- OpenAI-compatible (OpenAI, Alibaba, Tencent, Zhipu.AI, custom)
- Anthropic
- Ollama (local)

Selection is via `DEFAULT_PROVIDER` + `DEFAULT_MODEL` env vars.

### Persistence & Logging

- **SQLite Checkpointing**: LangGraph state is persisted via `langgraph-checkpoint-sqlite` with `AsyncSqliteSaver`. Enables conversation continuity across REPL restarts.
- **JSONL Audit Logger**: Singleton + background daemon thread. Logs events: `llm_input`, `tool_call`, `tool_result`, `ai_message`. Viewable via `omniclaw monitor`.

### REPL (entry/main.py)

- `prompt_toolkit`-based async REPL
- User input → `asyncio.Queue` → agent worker → `app.astream()` streaming
- Background heartbeat coroutine checks scheduled tasks every 10s
- Live spinner with tool call visualization

---

## Planned Architecture (v2 — Supervisor-Worker Multi-Agent)

```
User Input → Supervisor ──decides──→ Coder Worker ──result──┐
                ↑                    (sandbox tools)         │
                │                    Researcher Worker ──────┤
                │                    (read/search tools)     │
                │                    General Worker ─────────┘
                │                    (calc/memory/skills)
                └──────── results → decide: delegate again or respond → END
```

### Design Principles

1. **Supervisor as Router**: The supervisor is a dedicated agent that interprets user intent and delegates to the appropriate worker. It does not execute tools directly — it manages workflow.
2. **Workers as Specialized Agents**: Each worker is a self-contained agent loop (agent + tools). A worker receives a task, executes it (possibly with multiple tool calls), and returns a result.
3. **Tool Partitioning**: Tools are assigned to the worker best suited for them, reducing the tool selection space for each agent.

### Workers

| Worker | Assigned Tools | Responsibility |
|--------|---------------|----------------|
| **Coder** | `execute_office_shell`, `write_office_file`, `read_office_file`, `list_office_files` | Write/run code, file operations |
| **Researcher** | `read_office_file`, `list_office_files` | Read files, gather information |
| **General** | `calculator`, `get_current_time`, `save_user_profile`, task scheduling, dynamic skills | Calculations, memory, reminders |

### Implementation Plan

1. Partition tools into worker-specific sets
2. Create a worker subgraph factory (reuse the single-agent pattern)
3. Build the supervisor node with routing logic
4. Wire into a parent StateGraph with supervisor → workers → supervisor routing
5. Update REPL streaming to handle multi-node output

---

## Key Design Decisions

- **LangGraph over custom loop**: Leverages LangGraph's built-in checkpointing, streaming, and state management. These would require significant reimplementation.
- **Supervisor-Worker over Peer-to-Peer**: Clear routing semantics, easier to debug, better interview narrative.
- **Tool partitioning over shared tools**: Reduces the tool selection space for each worker, improving reliability.
- **Python 3.11+**: Modern type hints and performance improvements.
