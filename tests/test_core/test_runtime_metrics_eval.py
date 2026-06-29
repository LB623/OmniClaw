from unittest.mock import MagicMock

from langchain_core.messages import AIMessage, HumanMessage

from omniclaw.core.context import ContextEnvelope
from evals.e2e_task_success import evaluate_e2e_task_success
from evals.long_context_task_success import evaluate_long_context_task_success
from evals.runtime_metrics import evaluate_runtime_metrics


METRICS = evaluate_runtime_metrics()
E2E_METRICS = evaluate_e2e_task_success()
LONG_CONTEXT_METRICS = evaluate_long_context_task_success()


def test_runtime_metrics_support_context_budget_claims():
    context = METRICS["context_budget"]

    assert context["samples"] == 8
    assert context["budget_compliance_rate_pct"] == 100
    assert context["tool_chain_integrity_rate_pct"] == 100
    assert context["mean_token_savings_pct"] >= 60
    assert context["min_token_savings_pct"] >= 45


def test_runtime_metrics_cover_near_one_million_token_window():
    near_window = METRICS["near_window_context"]

    assert near_window["samples"] == 4
    assert near_window["model_context_window"] == 1_000_000
    assert near_window["configured_history_budget"] == 800_000
    assert near_window["effective_history_budget"] == 800_000
    assert near_window["trigger_correct_rate_pct"] == 100
    assert near_window["history_budget_compliance_rate_pct"] == 100
    assert near_window["model_window_compliance_rate_pct"] == 100
    assert near_window["tool_chain_integrity_rate_pct"] == 100
    assert near_window["cases"][0]["compression_triggered"] is False
    assert all(
        case["compression_triggered"]
        for case in near_window["cases"][1:]
    )


def test_runtime_metrics_support_tool_budget_and_protocol_claims():
    tool_budget = METRICS["tool_budget"]
    protocol_guard = METRICS["protocol_guard"]

    assert tool_budget["pass_rate_pct"] == 100
    assert tool_budget["charged_units_after_blocked_batch"] == 4
    assert tool_budget["blocked_batch_extra_charged_units"] == 0
    assert tool_budget["new_turn_phase"] == "normal"
    assert protocol_guard["detection_rate_pct"] == 100
    assert protocol_guard["false_positive_rate_pct"] == 0


def test_e2e_task_success_metrics_define_complex_task_claim_scope():
    summary = E2E_METRICS["summary"]
    metadata = E2E_METRICS["metadata"]
    cases = {item["case_id"]: item for item in E2E_METRICS["results"]}

    assert metadata["model_under_test"] == "scripted_oracle"
    assert metadata["live_llm_calls"] == 0
    assert "does not measure live model answer quality" in metadata["claim_scope"]
    assert summary["tasks"] == 5
    assert summary["task_success_rate_pct"] == 100
    assert summary["criteria_pass_rate_pct"] == 100
    assert cases["duplicate_fetch_control"]["criteria"]["expected_block_markers"]
    assert cases["tool_failure_recovery"]["criteria"]["expected_error_markers"]
    assert cases["fetch_budget_exhaustion"]["criteria"]["expected_block_markers"]


def test_long_context_task_success_metrics_define_recall_claim_scope():
    summary = LONG_CONTEXT_METRICS["summary"]
    metadata = LONG_CONTEXT_METRICS["metadata"]
    cases = {item["case_id"]: item for item in LONG_CONTEXT_METRICS["results"]}

    assert metadata["model_under_test"] == "rubric_oracle_from_compressed_input"
    assert metadata["live_llm_calls"] == 0
    assert "does not measure live model generation quality" in metadata["claim_scope"]
    assert summary["tasks"] == 5
    assert summary["task_success_rate_pct"] == 100
    assert summary["source_visibility_rate_pct"] == 100
    assert summary["model_window_compliance_rate_pct"] == 100
    assert summary["tool_chain_integrity_rate_pct"] == 100
    assert summary["criteria_pass_rate_pct"] == 100
    assert cases["early_fact_recall"]["compression_triggered"] is False
    assert cases["task_continuation"]["compression_triggered"] is True
    assert cases["prior_tool_result_reuse"]["criteria"]["required_source_terms_visible"]
    assert cases["profile_adherence"]["criteria"]["forbidden_answer_terms"]


def test_live_metrics_runs_only_two_near_window_cases(monkeypatch):
    import evals.live_api_metrics as live

    llm = MagicMock()
    llm.invoke.side_effect = [
        AIMessage(
            content='{"ok":true,"canary":"NW-1-7"}',
            usage_metadata={
                "input_tokens": 740000,
                "output_tokens": 10,
                "total_tokens": 740010,
            },
        ),
        AIMessage(
            content='{"ok":true,"canary":"NW-2-7"}',
            usage_metadata={
                "input_tokens": 710000,
                "output_tokens": 10,
                "total_tokens": 710010,
            },
        ),
    ]
    envelope = ContextEnvelope(
        total_budget=1_000_000,
        configured_history_budget=800_000,
        system_tokens=3000,
        tool_schema_tokens=7000,
        output_reserve_tokens=100_000,
        safety_margin_tokens=50_000,
        history_budget=800_000,
    )
    monkeypatch.setattr(live, "load_dotenv", lambda: None)
    monkeypatch.setattr(live, "get_provider", lambda **kwargs: llm)
    monkeypatch.setattr(live, "near_window_envelope", lambda: envelope)
    monkeypatch.setattr(
        live,
        "near_window_pressure_cases",
        lambda: [
            [HumanMessage(content="case-0")],
            [HumanMessage(content="case-1 NW-1-7")],
            [HumanMessage(content="case-2 NW-2-7")],
        ],
    )
    monkeypatch.setattr(
        live,
        "evaluate_near_window_context",
        lambda: {"cases": [
            {"target_raw_tokens": 700000},
            {"target_raw_tokens": 850000},
            {"target_raw_tokens": 950000},
        ]},
    )

    result = live.run_live_api_metrics()

    assert result["metadata"]["api_calls"] == 2
    assert result["live_api"]["success_rate_pct"] == 100
    assert result["live_api"]["canary_recall_rate_pct"] == 100
    assert [item["actual_input_tokens"] for item in result["results"]] == [
        740000,
        710000,
    ]


def test_live_e2e_task_success_uses_configured_model_with_fixture_tools(
    monkeypatch,
):
    import evals.live_e2e_task_success as live_e2e

    class FakeLLM:
        def __init__(self):
            self.calls = 0

        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "read_office_file",
                            "args": {"filepath": "market.md"},
                            "id": "read-market",
                        },
                        {
                            "name": "read_office_file",
                            "args": {"filepath": "metric.md"},
                            "id": "read-metric",
                        },
                        {
                            "name": "calculator",
                            "args": {
                                "expression": "(2982 - 2100) / 2100 * 100",
                            },
                            "id": "calc-growth",
                        },
                    ],
                    usage_metadata={
                        "input_tokens": 100,
                        "output_tokens": 0,
                        "total_tokens": 100,
                    },
                )
            return AIMessage(
                content=(
                    "结论：Alpha 保留率 78%，Beta 保留率 84%；"
                    "增长率为 42%。"
                ),
                usage_metadata={
                    "input_tokens": 120,
                    "output_tokens": 12,
                    "total_tokens": 132,
                },
            )

    fake_llm = FakeLLM()
    monkeypatch.setenv("OMNICLAW_LIVE_E2E_TASK_LIMIT", "1")
    monkeypatch.setattr(live_e2e, "load_dotenv", lambda: None)
    monkeypatch.setattr(live_e2e, "get_provider", lambda **kwargs: fake_llm)

    result = live_e2e.run_live_e2e_task_success()

    assert result["metadata"]["tasks"] == 1
    assert result["metadata"]["live_llm_calls"] == 2
    assert result["summary"]["task_success_rate_pct"] == 100
    assert result["summary"]["criteria_pass_rate_pct"] == 100
    assert result["results"][0]["executed_tools"] == [
        "calculator",
        "read_office_file",
    ]


def test_live_long_context_task_success_uses_compressed_fixture_inputs(
    monkeypatch,
):
    import evals.live_long_context_task_success as live_long
    from evals.long_context_task_success import LongContextTaskCase

    class FakeLLM:
        def invoke(self, messages):
            assert "【压缩后的对话历史】" in messages[-1].content
            return AIMessage(
                content="部署端口是 8765；提交信息格式是中文 Conventional Commit。",
                usage_metadata={
                    "input_tokens": 100,
                    "output_tokens": 12,
                    "total_tokens": 112,
                },
            )

    fake_case = LongContextTaskCase(
        case_id="early_fact_recall",
        category="history_fact_recall",
        description="长对话后召回早期明确约定",
        target_raw_tokens=700000,
        early_messages=[],
        final_prompt="",
        summary="",
        profile="",
        required_source_terms=("8765", "中文 Conventional Commit"),
        required_answer_terms=("8765", "中文 Conventional Commit"),
        answer="",
    )
    monkeypatch.setenv("OMNICLAW_LIVE_LONG_CONTEXT_TASK_LIMIT", "1")
    monkeypatch.setattr(live_long, "load_dotenv", lambda: None)
    monkeypatch.setattr(live_long, "get_provider", lambda **kwargs: FakeLLM())
    monkeypatch.setattr(
        live_long,
        "build_long_context_case_inputs",
        lambda: [{
            "case": fake_case,
            "model_messages": [
                HumanMessage(content="system"),
                HumanMessage(
                    content=(
                        "【压缩后的对话历史】部署端口 8765；"
                        "提交信息格式 中文 Conventional Commit。"
                    ),
                ),
            ],
            "available_text": (
                "部署端口 8765；提交信息格式 中文 Conventional Commit。"
            ),
        }],
    )

    result = live_long.run_live_long_context_task_success()

    assert result["metadata"]["tasks"] == 1
    assert result["metadata"]["live_llm_calls"] == 1
    assert result["summary"]["task_success_rate_pct"] == 100
    assert result["summary"]["criteria_pass_rate_pct"] == 100
    assert result["results"][0]["actual_input_tokens"] == 100
