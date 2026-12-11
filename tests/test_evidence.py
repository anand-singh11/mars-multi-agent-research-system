"""Tests for deterministic citation provenance verification."""

from mars.evidence import verify_citations


def test_verify_citations_passes_when_ids_resolve_to_http_sources():
    result = verify_citations(
        "Employment changes are uneven [S1].",
        [{"id": "S1", "url": "https://example.org/study"}],
    )

    assert result["passed"] is True
    assert result["cited_source_ids"] == ["S1"]
    assert result["unknown_source_ids"] == []


def test_verify_citations_fails_missing_unknown_or_invalid_citations():
    missing = verify_citations("A report without citations.", [])
    unknown = verify_citations("Claim [S2].", [{"id": "S1", "url": "https://example.org"}])
    invalid = verify_citations("Claim [S1].", [{"id": "S1", "url": "javascript:alert(1)"}])

    assert not missing["passed"]
    assert unknown["unknown_source_ids"] == ["S2"]
    assert not unknown["passed"]
    assert invalid["invalid_source_urls"] == ["S1"]
    assert not invalid["passed"]
