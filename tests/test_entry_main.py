import asyncio
import signal
from unittest.mock import AsyncMock, patch

from prompt_toolkit.formatted_text import ANSI

from entry.main import (
    _ACTION_WORDS,
    _StreamingTurnView,
    _cancel_current_turn_on_sigint,
    _render_markdown,
)
from omniclaw.core.runtime import RuntimeEvent, RuntimeEventType


def test_render_markdown_uses_visible_url_without_osc8_sequence():
    rendered = _render_markdown(
        "[查看原文](https://example.com/news)"
    )

    assert "查看原文" in rendered
    assert "https://example.com/news" in rendered
    assert "\x1b]8;" not in rendered

    parsed_text = "".join(
        text
        for _, text in ANSI(rendered).__pt_formatted_text__()
    )
    assert "查看原文 (https://example.com/news)" in parsed_text


def test_streaming_turn_view_keeps_message_and_tool_blocks_in_order():
    view = _StreamingTurnView()
    events = [
        RuntimeEvent(RuntimeEventType.MESSAGE_STARTED),
        RuntimeEvent(RuntimeEventType.MESSAGE_DELTA, {"content": "先计算"}),
        RuntimeEvent(RuntimeEventType.MESSAGE_FINISHED),
        RuntimeEvent(RuntimeEventType.TOOL_STARTED, {"name": "calculator"}),
        RuntimeEvent(RuntimeEventType.TOOL_FINISHED, {
            "name": "calculator",
            "success": True,
        }),
        RuntimeEvent(RuntimeEventType.MESSAGE_STARTED),
        RuntimeEvent(RuntimeEventType.MESSAGE_DELTA, {"content": "结果是 2"}),
        RuntimeEvent(RuntimeEventType.MESSAGE_FINISHED),
        RuntimeEvent(RuntimeEventType.TURN_FINISHED),
    ]

    for event in events:
        view.apply(event)

    assert [block["kind"] for block in view.blocks] == [
        "message",
        "tool",
        "message",
    ]
    assert view.blocks[0]["content"] == "先计算"
    assert view.blocks[1]["status"] == "success"
    assert view.blocks[2]["content"] == "结果是 2"
    assert view.busy is False


def test_streaming_turn_view_reset_replaces_protocol_output():
    view = _StreamingTurnView()
    view.apply(RuntimeEvent(RuntimeEventType.MESSAGE_STARTED))
    view.apply(RuntimeEvent(
        RuntimeEventType.MESSAGE_DELTA,
        {"content": "<tool_call>"},
    ))
    view.apply(RuntimeEvent(RuntimeEventType.MESSAGE_RESET))
    view.apply(RuntimeEvent(
        RuntimeEventType.MESSAGE_DELTA,
        {"content": "恢复后的回答"},
    ))

    assert view.blocks == [{
        "kind": "message",
        "content": "恢复后的回答",
    }]


def test_streaming_turn_view_matches_parallel_tool_results_by_name():
    view = _StreamingTurnView()
    view.apply(RuntimeEvent(
        RuntimeEventType.TOOL_STARTED,
        {"name": "first"},
    ))
    view.apply(RuntimeEvent(
        RuntimeEventType.TOOL_STARTED,
        {"name": "second"},
    ))
    view.apply(RuntimeEvent(
        RuntimeEventType.TOOL_FINISHED,
        {"name": "first", "success": True},
    ))
    view.apply(RuntimeEvent(
        RuntimeEventType.TOOL_FINISHED,
        {"name": "second", "success": False},
    ))

    assert [block["status"] for block in view.blocks] == [
        "success",
        "failed",
    ]


def test_ctrl_c_handler_cancels_only_current_turn_and_restores_signal():
    async def run():
        loop = asyncio.get_running_loop()
        cancel_turn = AsyncMock(return_value=True)
        with (
            patch.object(loop, "add_signal_handler") as add_handler,
            patch.object(loop, "remove_signal_handler") as remove_handler,
            patch("entry.main.signal.getsignal", return_value=signal.SIG_DFL),
            patch("entry.main.signal.signal") as restore_signal,
        ):
            async with _cancel_current_turn_on_sigint(cancel_turn):
                callback = add_handler.call_args.args[1]
                callback()
                await asyncio.sleep(0)

        cancel_turn.assert_awaited_once()
        remove_handler.assert_called_once_with(signal.SIGINT)
        restore_signal.assert_called_once_with(signal.SIGINT, signal.SIG_DFL)

    asyncio.run(run())


def test_streaming_turn_view_rotates_original_prompts_and_reports_elapsed_time():
    now = [100.0]
    view = _StreamingTurnView(
        clock=lambda: now[0],
        shuffle=lambda words: None,
    )

    assert view.busy_status() == (0.0, _ACTION_WORDS[0])
    now[0] = 102.34
    elapsed, message = view.busy_status()

    assert round(elapsed, 2) == 2.34
    assert message == _ACTION_WORDS[2]


def test_streaming_turn_view_shuffles_prompts_for_each_turn():
    view = _StreamingTurnView(
        clock=lambda: 0.0,
        shuffle=lambda words: words.reverse(),
    )

    assert view.action_words == list(reversed(_ACTION_WORDS))


def test_streaming_turn_view_uses_tool_name_while_tool_is_running():
    now = [10.0]
    view = _StreamingTurnView(
        clock=lambda: now[0],
        shuffle=lambda words: None,
    )
    view.apply(RuntimeEvent(
        RuntimeEventType.TOOL_STARTED,
        {"name": "calculator"},
    ))
    now[0] = 11.5

    assert view.busy_status() == (
        1.5,
        "Executing Tool: calculator...",
    )
