import json
from pathlib import Path

from articlex.extract import _classify

FIXTURE = Path(__file__).parent / "fixtures" / "sifted_obfuscated_snapshot.json"


def test_actual_scrambled_sifted_body_is_not_full():
    snapshot = json.loads(FIXTURE.read_text())
    body = snapshot["article"]["markdown"]
    completeness, warnings, count = _classify(body, body, min_words=180)
    assert count >= 180
    assert completeness != "full"
    assert "obfuscated_article_body" in warnings


def test_legacy_evidence_policy_revalidates_body():
    from articlex.evidence import EvidencePolicy
    from articlex.models import EvidenceSnapshot

    snapshot = EvidenceSnapshot.from_dict(json.loads(FIXTURE.read_text()))
    assert not EvidencePolicy(min_words=180, third_party=False, providers=frozenset()).allows(
        snapshot
    )


def test_legacy_result_cache_revalidates_body(tmp_path):
    from dataclasses import asdict

    from articlex.cache import CachePolicy, ResultCache
    from articlex.models import EvidenceSnapshot
    from articlex.service import _result_from_evidence

    snapshot = EvidenceSnapshot.from_dict(json.loads(FIXTURE.read_text()))
    result = _result_from_evidence(snapshot, snapshot.input_url)
    policy = CachePolicy(min_words=180, third_party=False, providers=())
    cache = ResultCache(tmp_path)
    path = cache._path(snapshot.input_url, policy)
    path.write_text(
        json.dumps({"cache_version": 3, "policy": asdict(policy), "result": result.to_dict()})
    )
    assert cache.load(snapshot.input_url, policy) is None


def test_positive_article_controls_remain_full():
    from articlex.extract import extract_html

    ordinary = extract_html(
        (FIXTURE.parent / "full_article.html").read_text(),
        source_url="https://example.com/article",
        min_words=180,
    )
    assert ordinary.completeness == "full"
    # Foreign-language text without a corruption signature is not classified
    # by English vocabulary; legitimate technical/code examples are preserved.
    foreign = (
        "Le gouvernement a présenté les nouvelles mesures concernant "
        "la recherche et les entreprises européennes. "
        * 30
    )
    assert _classify(foreign, foreign, min_words=180)[0] == "full"
    english = (
        "The research team published the results with detailed evidence "
        "about the model and its limitations. "
        * 30
    )
    example = english + '\n\n```html\n<h xfht="wffjo://invalid.example">\n```'
    assert _classify(example, example, min_words=180)[0] == "full"


def test_obfuscated_body_cannot_be_archived(tmp_path):
    import pytest

    from articlex.errors import RetrievalError
    from articlex.evidence import EvidenceArchive
    from articlex.models import EvidenceSnapshot
    from articlex.service import _result_from_evidence

    snapshot = EvidenceSnapshot.from_dict(json.loads(FIXTURE.read_text()))
    result = _result_from_evidence(snapshot, snapshot.input_url)
    archive = EvidenceArchive(tmp_path, now=lambda: "2026-10-13T03:00:00Z")
    with pytest.raises(RetrievalError, match="obfuscated"):
        archive.store(result)
