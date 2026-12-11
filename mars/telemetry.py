"""In-memory trace and aggregate metrics for one workflow execution."""

import os
import threading
import time
import uuid


class RunTrace:
    """Collect non-secret agent, model, and tool events for one run."""

    def __init__(self):
        self.run_id = str(uuid.uuid4())
        self.started_at = time.time()
        self._events = []
        self._lock = threading.Lock()

    def add_event(self, event: dict) -> None:
        with self._lock:
            self._events.append(dict(event))

    def record_llm(
        self,
        agent: str,
        status: str,
        latency_ms: float,
        retry_count: int,
        input_tokens: int = 0,
        output_tokens: int = 0,
        error: str | None = None,
    ) -> None:
        self.add_event({
            "kind": "llm",
            "agent": agent,
            "status": status,
            "latency_ms": round(latency_ms, 2),
            "retry_count": retry_count,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "error": sanitize_error(error) if error else None,
        })

    @property
    def events(self) -> list[dict]:
        with self._lock:
            return [dict(event) for event in self._events]

    def summary(self, task_success: bool = False) -> dict:
        events = self.events
        tool_events = [
            event
            for event in events
            if event.get("kind") == "tool"
            and event.get("status") in {"succeeded", "failed"}
        ]
        llm_events = [event for event in events if event.get("kind") == "llm"]
        return {
            "run_id": self.run_id,
            "duration_ms": round((time.time() - self.started_at) * 1000, 2),
            "task_success": bool(task_success),
            "tool_calls": len(tool_events),
            "tool_success_rate": (
                sum(event.get("status") == "succeeded" for event in tool_events)
                / len(tool_events)
                if tool_events else 0.0
            ),
            "llm_calls": len(llm_events),
            "llm_success_rate": (
                sum(event.get("status") == "succeeded" for event in llm_events)
                / len(llm_events)
                if llm_events else 0.0
            ),
            "retry_count": sum(event.get("retry_count", 0) for event in events),
            "input_tokens": sum(event.get("input_tokens", 0) for event in llm_events),
            "output_tokens": sum(event.get("output_tokens", 0) for event in llm_events),
            "events": events,
        }


def sanitize_error(error: str | None) -> str | None:
    if error is None:
        return None
    message = str(error)
    for key in ("GROQ_API_KEY", "TAVILY_API_KEY", "FIRECRAWL_API_KEY", "DATABASE_URL"):
        secret = os.environ.get(key)
        if secret:
            message = message.replace(secret, "[REDACTED]")
    return message
