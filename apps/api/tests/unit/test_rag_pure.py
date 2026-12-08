"""Chunking and rank fusion."""

import pytest

from app.services.rag.chunking import MAX_WORDS, OVERLAP_WORDS, chunk_text
from app.services.rag.fusion import reciprocal_rank_fusion


def words(n: int, prefix: str = "w") -> str:
    return " ".join(f"{prefix}{i}" for i in range(n))


def test_short_text_is_one_chunk_and_empty_text_is_none() -> None:
    assert chunk_text("Learn Python basics.") == ["Learn Python basics."]
    assert chunk_text("   \n\t ") == []


def test_long_text_is_split_within_the_limit_and_loses_nothing() -> None:
    text = ". ".join(words(25, f"s{i}x") for i in range(40)) + "."
    chunks = chunk_text(text)
    assert len(chunks) > 1
    assert all(len(c.split()) <= MAX_WORDS for c in chunks)
    original = set(text.replace(".", "").split())
    assert original <= {w.strip(".") for c in chunks for w in c.split()}


def test_consecutive_chunks_overlap() -> None:
    chunks = chunk_text(". ".join(words(20, f"p{i}x") for i in range(30)) + ".")
    first_tail = set(chunks[0].split()[-OVERLAP_WORDS:])
    assert first_tail & set(chunks[1].split())


def test_a_sentence_longer_than_a_chunk_is_cut_by_words() -> None:
    chunks = chunk_text(words(500))
    assert len(chunks) >= 3 and all(len(c.split()) <= MAX_WORDS for c in chunks)
    assert chunk_text(words(500)) == chunks  # deterministic


def test_bad_limits_are_rejected() -> None:
    with pytest.raises(ValueError):
        chunk_text("x", max_words=10, overlap=10)


def test_fusion_rewards_agreement_over_a_single_first_place() -> None:
    fused = reciprocal_rank_fusion([["a", "b"], ["c", "b"]])
    order = [item for item, _ in fused]
    assert order[0] == "b"  # second in both lists beats first in only one
    assert set(order) == {"a", "b", "c"}


def test_fusion_scores_follow_the_formula() -> None:
    fused = dict(reciprocal_rank_fusion([["x"], ["y", "x"]], k=60))
    assert fused["x"] == pytest.approx(1 / 61 + 1 / 62)
    assert fused["y"] == pytest.approx(1 / 61)


def test_fusion_ties_are_deterministic_and_duplicates_count_once() -> None:
    assert [i for i, _ in reciprocal_rank_fusion([["a"], ["b"]])] == ["a", "b"]
    fused = dict(reciprocal_rank_fusion([["a", "a", "a"]]))
    assert fused["a"] == pytest.approx(1 / 61)
    assert reciprocal_rank_fusion([]) == [] and reciprocal_rank_fusion([[], []]) == []
