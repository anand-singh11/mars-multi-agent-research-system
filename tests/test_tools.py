# tests/test_tools.py
"""
Tests for the _call_llm helper and researcher node.

These use unittest.mock.patch to avoid any real API calls.
"""

from unittest.mock import MagicMock, patch

import pytest


def _reload_agents():
    """Reload agents module with all external calls patched out."""
    import importlib

    import mars.agents
    importlib.reload(mars.agents)
    return mars.agents


# ── _call_llm interface tests ─────────────────────────────────────────────────

def test_call_llm_invoke():
    with patch("mars.agents.ChatGroq"), patch("mars.agents.TavilySearch"), patch("mars.agents.load_dotenv"):
        agents = _reload_agents()

    class Dummy:
        def invoke(self, arg):
            return "invoked" + str(arg)

    assert agents._call_llm(Dummy(), "x") == "invokedx"


def test_call_llm_run():
    with patch("mars.agents.ChatGroq"), patch("mars.agents.TavilySearch"), patch("mars.agents.load_dotenv"):
        agents = _reload_agents()

    class Dummy:
        def run(self, arg):
            return "run" + str(arg)

    assert agents._call_llm(Dummy(), "x") == "runx"


def test_call_llm_callable():
    with patch("mars.agents.ChatGroq"), patch("mars.agents.TavilySearch"), patch("mars.agents.load_dotenv"):
        agents = _reload_agents()

    assert agents._call_llm(lambda x: "call" + str(x), "x") == "callx"


# ── Researcher node test ──────────────────────────────────────────────────────

def test_researcher_with_mocked_tavily_and_llm():
    """Researcher should return a dict with 'output' key using mocked tools."""
    with patch.dict("os.environ", {"GROQ_API_KEY": "test", "TAVILY_API_KEY": "test"}):
        import mars.agents as agents

    mock_tavily = MagicMock()
    mock_tavily.invoke.return_value = {
        "results": [
            {"title": "Test Article", "url": "http://example.com", "content": "Example content"}
        ]
    }
    with patch.object(agents, "firecrawl_search", side_effect=RuntimeError("MCP offline")), \
         patch.object(agents, "tavily_tool", mock_tavily), \
         patch.object(agents, "search_arxiv", return_value=[]), \
         patch.object(agents, "search_crossref", return_value=[]), \
         patch.object(
             agents,
             "_call_llm",
             return_value=MagicMock(content="• Key finding 1\n• Key finding 2"),
         ):
        researcher = agents.create_researcher_agent()
        out = researcher({"input": "test query"})

    assert "output" in out
    assert isinstance(out["output"], str)
    assert len(out["output"]) > 0
    assert out["sources"][0]["url"] == "http://example.com"
    assert any(event["provider"] == "Tavily" for event in out["tool_events"])


def test_researcher_discovers_and_calls_firecrawl_search():
    with patch.dict("os.environ", {"GROQ_API_KEY": "test", "TAVILY_API_KEY": "test"}):
        import mars.agents

    mcp_result = {
        "available_tools": [
            {"name": "firecrawl_search", "description": "Search the web"},
            {"name": "firecrawl_scrape", "description": "Scrape a URL"},
        ],
        "tool_call": {
            "name": "firecrawl_search",
            "arguments": {"query": "test query", "limit": 5},
            "status": "succeeded",
            "latency_ms": 12.5,
            "retry_count": 0,
        },
        "result": {
            "results": [
                {
                    "title": "Firecrawl result",
                    "url": "https://example.org/article",
                    "description": "Grounded snippet",
                }
            ]
        },
    }

    with patch("mars.agents.firecrawl_search", return_value=mcp_result) as mock_firecrawl, \
         patch("mars.agents.search_arxiv", return_value=[]), \
         patch("mars.agents.search_crossref", return_value=[]), \
         patch.object(
             mars.agents,
             "_call_llm",
             return_value=MagicMock(content="Finding [S1]."),
         ), \
         patch.object(mars.agents, "tavily_tool") as mock_tavily:
        researcher = mars.agents.create_researcher_agent()
        result = researcher({"input": "test query"})

    mock_firecrawl.assert_called_once_with("test query")
    mock_tavily.invoke.assert_not_called()
    assert result["sources"][0]["url"] == "https://example.org/article"
    assert result["tool_events"][0]["provider"] == "Firecrawl MCP"


def test_researcher_can_return_raw_cited_evidence_without_an_llm_call():
    with patch.dict("os.environ", {"GROQ_API_KEY": "test", "TAVILY_API_KEY": "test"}):
        import mars.agents

    mcp_result = {
        "available_tools": [],
        "tool_call": {
            "name": "firecrawl_search",
            "arguments": {"query": "test query"},
            "status": "succeeded",
            "latency_ms": 1.0,
            "retry_count": 0,
        },
        "result": {
            "results": [{
                "title": "Source title",
                "url": "https://example.org/source",
                "content": "Evidence content",
            }]
        },
    }

    with patch("mars.agents.firecrawl_search", return_value=mcp_result), \
         patch("mars.agents.search_arxiv", return_value=[]), \
         patch("mars.agents.search_crossref", return_value=[]), \
         patch("mars.agents._call_llm") as call_llm:
        result = mars.agents.create_researcher_agent()({
            "input": "test query",
            "_raw_evidence": True,
        })

    call_llm.assert_not_called()
    assert "[S1] Source title" in result["output"]
    assert result["sources"][0]["url"] == "https://example.org/source"


def test_researcher_uses_free_sources_when_tavily_is_not_configured():
    with patch.dict("os.environ", {"GROQ_API_KEY": "test", "TAVILY_API_KEY": "test"}):
        import mars.agents

    scholarly_result = {
        "title": "Open scholarly result",
        "url": "https://example.org/paper",
        "content": "Public abstract evidence",
        "provider": "arXiv",
    }

    with patch("mars.agents.firecrawl_search", side_effect=RuntimeError("MCP offline")), \
         patch("mars.agents.tavily_tool", None), \
         patch("mars.agents.search_arxiv", return_value=[scholarly_result]), \
         patch("mars.agents.search_crossref", return_value=[]), \
         patch(
             "mars.agents._call_llm",
             return_value=MagicMock(content="Finding supported by [S1]."),
         ):
        result = mars.agents.create_researcher_agent()({"input": "test query"})

    assert result["sources"][0]["provider"] == "arXiv"
    assert any(event["status"] == "skipped" for event in result["tool_events"])


def test_mcp_search_arguments_follow_discovered_schema():
    from mars.mcp_tools import _search_arguments

    tool = {
        "name": "firecrawl_search",
        "inputSchema": {
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer"},
                "lang": {"type": "string"},
            }
        },
    }

    assert _search_arguments(tool, "AI jobs") == {
        "query": "AI jobs",
        "limit": 5,
        "lang": "en",
    }


def test_researcher_does_not_report_success_when_search_fails():
    with patch.dict("os.environ", {"GROQ_API_KEY": "test", "TAVILY_API_KEY": "test"}):
        import mars.agents

    with patch.object(mars.agents, "firecrawl_search", side_effect=RuntimeError("MCP offline")), \
         patch.object(mars.agents, "tavily_tool") as mock_tavily:
        mock_tavily.invoke.side_effect = RuntimeError("search unavailable")
        researcher = mars.agents.create_researcher_agent()

        with pytest.raises(RuntimeError, match="Research failed"):
            researcher({"input": "test query"})
