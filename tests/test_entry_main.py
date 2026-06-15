from prompt_toolkit.formatted_text import ANSI

from entry.main import _render_markdown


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
