from langchain_core.messages import ToolMessage

import omniclaw.core.artifact_store as artifact_store


def test_large_tool_result_is_saved_and_compacted(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    monkeypatch.setattr(artifact_store, "ARTIFACTS_DIR", str(artifacts))
    monkeypatch.setattr(artifact_store, "WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setenv("OMNICLAW_ARTIFACT_THRESHOLD_CHARS", "100")
    message = ToolMessage(
        content="x" * 500,
        tool_call_id="call-1",
        name="reader",
    )

    compacted = artifact_store.compact_tool_messages([message])

    assert len(compacted[0].content) < 500
    assert "完整内容已保存到内部归档" in compacted[0].content
    assert "不能使用 read_office_file" in compacted[0].content
    assert "缩小原始查询范围" in compacted[0].content
    assert "不要尝试读取该内部归档" in compacted[0].content
    files = list(artifacts.iterdir())
    assert len(files) == 1
    assert files[0].read_text() == "x" * 500


def test_small_tool_result_stays_inline(monkeypatch):
    monkeypatch.setenv("OMNICLAW_ARTIFACT_THRESHOLD_CHARS", "100")
    message = ToolMessage(content="ok", tool_call_id="call-1")

    compacted = artifact_store.compact_tool_messages([message])

    assert compacted[0] is message
