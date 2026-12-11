"""Deterministic provenance checks for report citations."""

import re
from urllib.parse import urlparse

_CITATION_PATTERN = re.compile(r"\[(S\d+)\]")


def verify_citations(report: str, sources: list[dict]) -> dict:
    """Check that inline source IDs resolve to URLs in the collected source list."""
    source_by_id = {source.get("id"): source for source in sources if source.get("id")}
    cited_ids = sorted(set(_CITATION_PATTERN.findall(report)), key=lambda value: int(value[1:]))
    unknown_ids = [source_id for source_id in cited_ids if source_id not in source_by_id]
    invalid_sources = [
        source_id
        for source_id in cited_ids
        if source_id in source_by_id
        and not _is_http_url(source_by_id[source_id].get("url", ""))
    ]
    return {
        "passed": bool(cited_ids) and not unknown_ids and not invalid_sources,
        "citation_count": len(cited_ids),
        "cited_source_ids": cited_ids,
        "unknown_source_ids": unknown_ids,
        "invalid_source_urls": invalid_sources,
        "source_count": len(sources),
        "scope": "Citation IDs and URL provenance only; factual claim accuracy is not verified.",
    }


def _is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
