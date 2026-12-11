"""Small, bounded clients for public scholarly metadata APIs."""

import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable

import httpx

from mars.retries import retry_call

ARXIV_API_URL = "https://export.arxiv.org/api/query"
CROSSREF_API_URL = "https://api.crossref.org/works"
_ARXIV_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _client() -> httpx.Client:
    return httpx.Client(timeout=12.0, follow_redirects=True)


def search_arxiv(
    query: str,
    limit: int = 3,
    on_retry: Callable[[Exception, int, float], None] | None = None,
) -> list[dict]:
    """Search arXiv abstracts and return bounded results with canonical URLs."""
    limit = min(max(int(limit), 1), 5)
    with _client() as client:
        response = retry_call(
            lambda: _get(
                client,
                ARXIV_API_URL,
                params={
                    "search_query": f"all:{query}",
                    "start": 0,
                    "max_results": limit,
                    "sortBy": "relevance",
                },
            ),
            on_retry=on_retry,
        )

    root = ET.fromstring(response.text)
    entries = []
    for entry in root.findall("atom:entry", _ARXIV_NS):
        title = " ".join(
            (entry.findtext("atom:title", default="", namespaces=_ARXIV_NS)).split()
        )
        summary = " ".join(
            (entry.findtext("atom:summary", default="", namespaces=_ARXIV_NS)).split()
        )
        link = entry.find("atom:id", _ARXIV_NS)
        if title and link is not None and link.text:
            entries.append({
                "title": title,
                "url": link.text.strip(),
                "content": summary,
                "provider": "arXiv",
            })
        if len(entries) >= limit:
            break
    return entries


def search_crossref(
    query: str,
    limit: int = 3,
    on_retry: Callable[[Exception, int, float], None] | None = None,
) -> list[dict]:
    """Search Crossref's public works API for publication metadata."""
    limit = min(max(int(limit), 1), 5)
    params = {
        "query.bibliographic": query,
        "rows": limit,
        "select": "DOI,title,URL,author,published,container-title,abstract",
    }
    headers = {"User-Agent": "MARSResearchAssistant/1.0"}
    mailto = os.environ.get("CROSSREF_MAILTO")
    if mailto:
        headers["User-Agent"] += f" (mailto:{mailto})"

    with _client() as client:
        response = retry_call(
            lambda: _get(client, CROSSREF_API_URL, params=params, headers=headers),
            on_retry=on_retry,
        )

    works = response.json().get("message", {}).get("items", [])
    entries = []
    for work in works[:limit]:
        title = (work.get("title") or [""])[0].strip()
        url = work.get("URL") or (
            f"https://doi.org/{work['DOI']}" if work.get("DOI") else ""
        )
        if not title or not url:
            continue
        abstract = re.sub(r"<[^>]+>", " ", work.get("abstract", ""))
        abstract = re.sub(r"\s+([.,;:!?])", r"\1", abstract)
        entries.append({
            "title": title,
            "url": url,
            "content": " ".join(abstract.split()),
            "provider": "Crossref",
        })
    return entries


def _get(client: httpx.Client, url: str, **kwargs) -> httpx.Response:
    response = client.get(url, **kwargs)
    response.raise_for_status()
    return response
