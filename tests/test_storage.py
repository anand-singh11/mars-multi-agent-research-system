"""Tests for persisted run history and memory isolation."""

from mars.storage import ResearchStore


def test_memory_returns_only_completed_records_in_same_scope(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'research.sqlite'}"
    store = ResearchStore(database_url)
    common = {
        "report": "Evidence-backed report [S1].",
        "sources": [{"id": "S1", "url": "https://example.org"}],
        "trace": {"task_success": True},
    }

    store.save_run(
        run_id="run-completed",
        scope="browser-a",
        task="AI and jobs",
        status="completed",
        **common,
    )
    store.save_run(
        run_id="run-failed",
        scope="browser-a",
        task="Failed task",
        status="failed",
        **common,
    )
    store.save_run(
        run_id="run-other-scope",
        scope="browser-b",
        task="Private other task",
        status="completed",
        **common,
    )

    memories = store.recent_memory("browser-a")

    assert [memory["task"] for memory in memories] == ["AI and jobs"]
    assert memories[0]["sources"] == common["sources"]
    assert store.recent_memory("browser-b")[0]["task"] == "Private other task"
    store.close()
