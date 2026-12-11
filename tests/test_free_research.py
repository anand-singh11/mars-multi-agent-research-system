"""Tests for public research API adapters without network access."""

import httpx

from mars import free_research


def test_search_arxiv_parses_title_summary_and_url(monkeypatch):
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>https://arxiv.org/abs/2601.01234</id>
        <title>  AI and Employment </title>
        <summary>Evidence from recent research.</summary>
      </entry>
    </feed>"""

    def handler(request):
        assert request.url.params["max_results"] == "3"
        return httpx.Response(200, text=xml)

    monkeypatch.setattr(
        free_research,
        "_client",
        lambda: httpx.Client(transport=httpx.MockTransport(handler)),
    )

    results = free_research.search_arxiv("AI and employment")

    assert results == [{
        "title": "AI and Employment",
        "url": "https://arxiv.org/abs/2601.01234",
        "content": "Evidence from recent research.",
        "provider": "arXiv",
    }]


def test_search_crossref_uses_public_metadata_and_strips_abstract_markup(monkeypatch):
    def handler(request):
        assert request.url.params["rows"] == "3"
        return httpx.Response(
            200,
            json={
                "message": {
                    "items": [{
                        "title": ["AI and Employment"],
                        "DOI": "10.1234/example",
                        "URL": "https://doi.org/10.1234/example",
                        "abstract": "<jats:p>Study <b>findings</b>.</jats:p>",
                    }]
                }
            },
        )

    monkeypatch.setattr(
        free_research,
        "_client",
        lambda: httpx.Client(transport=httpx.MockTransport(handler)),
    )

    results = free_research.search_crossref("AI and employment")

    assert results[0]["url"] == "https://doi.org/10.1234/example"
    assert results[0]["content"] == "Study findings."
    assert results[0]["provider"] == "Crossref"
