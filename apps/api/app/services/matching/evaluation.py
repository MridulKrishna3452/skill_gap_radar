"""Matching evaluation: nDCG@k on a graded relevance set.

Relevance set format (JSONL, one query per line):

    {"query_id": "r1", "resume_id": "<uuid>",
     "grades": {"<posting id>": 3, "<posting id>": 0, ...},
     "labelled_by": "...", "labelled_at": "2026-11-23"}

Grades: 3 a strong fit, 2 a reasonable fit, 1 a weak fit, 0 not relevant. Postings without a
grade count as 0. nDCG uses the exponential gain (2^grade - 1) / log2(rank + 1), and the ideal
ordering is computed from all graded postings of the query.
"""

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass
class RelevanceQuery:
    query_id: str
    resume_id: str
    grades: dict[int, int]


def dcg(gains: Sequence[int], k: int) -> float:
    return float(sum((2.0**g - 1) / math.log2(i + 2) for i, g in enumerate(gains[:k])))


def ndcg_at_k(ranked_ids: Sequence[int], grades: dict[int, int], k: int = 10) -> float:
    ideal = dcg(sorted(grades.values(), reverse=True), k)
    if ideal == 0:
        return 0.0
    return dcg([grades.get(pid, 0) for pid in ranked_ids], k) / ideal


def load_relevance_set(path: Path) -> list[RelevanceQuery]:
    out: list[RelevanceQuery] = []
    seen: set[str] = set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        raw = json.loads(line)
        qid = str(raw["query_id"])
        if qid in seen:
            raise ValueError(f"{path.name} line {n}: duplicate query id {qid}")
        seen.add(qid)
        grades = {int(k): int(v) for k, v in raw["grades"].items()}
        if any(g not in (0, 1, 2, 3) for g in grades.values()):
            raise ValueError(f"{path.name} line {n}: grades must be 0-3")
        out.append(RelevanceQuery(qid, str(raw["resume_id"]), grades))
    return out
