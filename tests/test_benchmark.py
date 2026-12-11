"""Tests for benchmark aggregation with deterministic mocked run records."""

from mars.benchmark import aggregate_benchmark


def test_aggregate_benchmark_reports_completion_tools_tokens_latency_and_retries():
    records = [
        {
            "strategy": "single-agent",
            "task_success": True,
            "metrics": {
                "duration_ms": 100,
                "input_tokens": 20,
                "output_tokens": 30,
                "retry_count": 1,
                "events": [
                    {"kind": "tool", "status": "succeeded"},
                    {"kind": "tool", "status": "failed"},
                ],
            },
        },
        {
            "strategy": "multi-agent",
            "task_success": False,
            "metrics": {
                "duration_ms": 200,
                "input_tokens": 40,
                "output_tokens": 50,
                "retry_count": 2,
                "events": [{"kind": "tool", "status": "succeeded"}],
            },
        },
    ]

    result = aggregate_benchmark(records)

    assert result["summary"]["single-agent"] == {
        "runs": 1,
        "task_completion_rate": 1.0,
        "tool_call_success_rate": 0.5,
        "input_tokens": 20,
        "output_tokens": 30,
        "mean_latency_ms": 100,
        "retry_count": 1,
        "critique_approval_rate": None,
    }
    assert result["summary"]["multi-agent"]["task_completion_rate"] == 0.0
    assert result["summary"]["multi-agent"]["tool_call_success_rate"] == 1.0


def test_live_benchmark_executes_both_paths_without_external_calls(monkeypatch):
    from mars import agents
    from mars import app as graph
    from mars.benchmark import run_live_benchmark

    research_inputs = []

    def fake_researcher(input_dict):
        research_inputs.append(input_dict)
        return {
            "output": "[S1] Collected evidence.",
            "sources": [{"id": "S1", "url": "https://example.org/source"}],
            "tool_events": [],
            "discovered_tools": [],
        }

    monkeypatch.setattr(
        agents,
        "create_researcher_agent",
        lambda: fake_researcher,
    )
    monkeypatch.setattr(
        agents,
        "create_writer_chain",
        lambda: lambda state, trace: (
            "This report includes supported discussion and evidence [S1]."
        ),
    )
    monkeypatch.setattr(
        graph,
        "stream",
        lambda state, config: iter([
            {
                "writer": {
                    "draft": "This report includes supported discussion and evidence [S1].",
                    "revision_number": 1,
                }
            },
            {"critiquer": {"critique_notes": "APPROVED", "next_step": "END"}},
        ]),
    )

    result = run_live_benchmark(tasks=("Mock topic",))

    assert [item["_raw_evidence"] for item in research_inputs] == [True, False]
    assert result["summary"]["single-agent"]["task_completion_rate"] == 1.0
    assert result["summary"]["multi-agent"]["task_completion_rate"] == 1.0
