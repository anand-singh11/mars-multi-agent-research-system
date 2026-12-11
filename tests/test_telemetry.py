"""Tests for tool and model run metric aggregation."""

from mars.telemetry import RunTrace


def test_skipped_optional_tools_do_not_reduce_tool_success_rate():
    trace = RunTrace()
    trace.add_event({"kind": "tool", "status": "succeeded"})
    trace.add_event({"kind": "tool", "status": "skipped"})
    trace.add_event({"kind": "tool", "status": "failed"})

    metrics = trace.summary()

    assert metrics["tool_calls"] == 2
    assert metrics["tool_success_rate"] == 0.5
