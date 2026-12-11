"""Opt-in live comparison of one-call and multi-agent report generation."""

import time

from mars.evidence import verify_citations
from mars.telemetry import RunTrace, sanitize_error

BENCHMARK_TASKS = (
    "How is generative AI changing employment and job tasks?",
    "What are the main challenges to integrating renewable energy into power grids?",
)


def run_live_benchmark(tasks: tuple[str, ...] = BENCHMARK_TASKS) -> dict:
    """Run comparable research tasks through single-call and multi-agent paths."""
    from mars import agents
    from mars import app as research_graph

    records = []
    for task in tasks:
        for strategy in ("single-agent", "multi-agent"):
            trace = RunTrace()
            started = time.perf_counter()
            result = {
                "task": task,
                "strategy": strategy,
                "task_success": False,
                "evidence_check": None,
                "workflow_approved": None,
                "error": None,
            }
            try:
                research = agents.create_researcher_agent()({
                    "input": task,
                    "_trace": trace,
                    "_raw_evidence": strategy == "single-agent",
                })
                state = {
                    "main_task": task,
                    "research_findings": [research["output"]],
                    "research_sources": research.get("sources", []),
                    "tool_events": research.get("tool_events", []),
                    "available_tools": research.get("discovered_tools", []),
                    "prior_context": "",
                    "draft": "",
                    "critique_notes": "",
                    "revision_number": 0,
                    "next_step": "",
                    "current_sub_task": "",
                }

                if strategy == "single-agent":
                    report = agents.create_writer_chain()(state, trace=trace)
                    result["task_success"] = len(report.strip()) > 50
                else:
                    full_state = dict(state)
                    completed = False
                    for delta in research_graph.stream(
                        state,
                        config={
                            "recursion_limit": 15,
                            "configurable": {"trace": trace},
                        },
                    ):
                        for output in delta.values():
                            for key, value in output.items():
                                if key in {
                                    "research_findings",
                                    "research_sources",
                                    "tool_events",
                                } and isinstance(value, list):
                                    full_state[key].extend(value)
                                else:
                                    full_state[key] = value
                    completed = True
                    report = full_state.get("draft", "")
                    result["task_success"] = (
                        completed
                        and len(report.strip()) > 50
                    )
                    result["workflow_approved"] = (
                        full_state.get("critique_notes", "").strip().upper()
                        == "APPROVED"
                    )

                evidence_check = verify_citations(
                    report, state.get("research_sources", [])
                )
                result["evidence_check"] = evidence_check
                result["task_success"] = (
                    result["task_success"] and evidence_check["passed"]
                )
            except Exception as error:
                result["error"] = sanitize_error(str(error))

            result["metrics"] = trace.summary(
                task_success=result["task_success"]
            )
            result["metrics"]["duration_ms"] = round(
                (time.perf_counter() - started) * 1000, 2
            )
            records.append(result)

    return aggregate_benchmark(records)


def aggregate_benchmark(records: list[dict]) -> dict:
    """Aggregate per-run results without hiding failed or missing measurements."""
    summary = {}
    for strategy in ("single-agent", "multi-agent"):
        selected = [
            record for record in records if record["strategy"] == strategy
        ]
        completed = sum(record["task_success"] for record in selected)
        tool_events = [
            event
            for record in selected
            for event in record["metrics"]["events"]
            if event.get("kind") == "tool"
            and event.get("status") in {"succeeded", "failed"}
        ]
        approvals = [
            record.get("workflow_approved")
            for record in selected
            if record.get("workflow_approved") is not None
        ]
        summary[strategy] = {
            "runs": len(selected),
            "task_completion_rate": completed / len(selected) if selected else 0.0,
            "tool_call_success_rate": (
                sum(event.get("status") == "succeeded" for event in tool_events)
                / len(tool_events)
                if tool_events
                else 0.0
            ),
            "input_tokens": sum(
                record["metrics"]["input_tokens"] for record in selected
            ),
            "output_tokens": sum(
                record["metrics"]["output_tokens"] for record in selected
            ),
            "mean_latency_ms": (
                round(
                    sum(record["metrics"]["duration_ms"] for record in selected)
                    / len(selected),
                    2,
                )
                if selected
                else 0.0
            ),
            "retry_count": sum(
                record["metrics"]["retry_count"] for record in selected
            ),
            "critique_approval_rate": (
                sum(approval is True for approval in approvals) / len(approvals)
                if approvals else None
            ),
        }
    return {"summary": summary, "runs": records}
