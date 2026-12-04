"""Deterministic Cowork score tests use synthetic source-backed requirements."""

import pytest

from app.models import CoworkRequirement
from app.services.cowork import calculate_cowork_match_score, digest


def requirement(key: str, fit: str, importance: str = "required") -> CoworkRequirement:
    excerpt = f"Synthetic source for {key}"
    return CoworkRequirement(
        session_id="00000000-0000-0000-0000-000000000001",
        skill_id=None,
        key=key,
        label=key,
        importance=importance,
        fit=fit,
        source_field="description",
        source_excerpt=excerpt,
        source_start=0,
        source_end=len(excerpt),
        source_hash=digest(excerpt),
        extractor_version="test",
    )


def test_all_supported_requirements_score_one_hundred() -> None:
    result = calculate_cowork_match_score(
        [requirement(str(i), "supported") for i in range(3)],
        has_valid_resume_evidence=True,
    )
    assert result["score"] == 100.0
    assert result["reason"] is None
    assert result["requirements_evaluated"] == 3
    assert result["supported_count"] == 3


def test_mixed_classifications_use_existing_importance_weights() -> None:
    result = calculate_cowork_match_score(
        [
            requirement("supported-required", "supported", "required"),
            requirement("related-nice", "related", "nice_to_have"),
            requirement("missing-unspecified", "missing", "unspecified"),
        ],
        has_valid_resume_evidence=True,
    )
    # Existing matcher weights: 1.0, 0.4 and 0.7; classification values: 1, .5, 0.
    assert result["score"] == 57.14
    assert result["supported_count"] == 1
    assert result["related_count"] == 1
    assert result["missing_count"] == 1


def test_all_missing_requirements_score_zero_when_resume_has_valid_evidence() -> None:
    result = calculate_cowork_match_score(
        [requirement(str(i), "missing") for i in range(3)],
        has_valid_resume_evidence=True,
    )
    assert result["score"] == 0.0
    assert result["missing_count"] == 3


@pytest.mark.parametrize("count", [0, 1, 2])
def test_fewer_than_three_valid_requirements_has_no_score(count: int) -> None:
    result = calculate_cowork_match_score(
        [requirement(str(i), "supported") for i in range(count)],
        has_valid_resume_evidence=True,
    )
    assert result["score"] is None
    assert result["reason"] == "insufficient_requirements"


def test_no_valid_resume_evidence_has_no_score() -> None:
    result = calculate_cowork_match_score(
        [requirement(str(i), "missing") for i in range(3)],
        has_valid_resume_evidence=False,
    )
    assert result["score"] is None
    assert result["reason"] == "no_resume_evidence"


def test_unanchored_job_requirement_is_excluded_from_score() -> None:
    invalid = requirement("invalid", "supported")
    invalid.source_excerpt = None
    result = calculate_cowork_match_score(
        [requirement("one", "supported"), requirement("two", "supported"), invalid],
        has_valid_resume_evidence=True,
    )
    assert result["score"] is None
    assert result["reason"] == "insufficient_requirements"
    assert result["requirements_evaluated"] == 2


def test_duplicate_requirement_keys_count_once() -> None:
    result = calculate_cowork_match_score(
        [
            requirement("same", "supported"),
            requirement("same", "missing"),
            requirement("other", "supported"),
        ],
        has_valid_resume_evidence=True,
    )
    assert result["requirements_evaluated"] == 2
    assert result["score"] is None
    assert result["reason"] == "insufficient_requirements"
