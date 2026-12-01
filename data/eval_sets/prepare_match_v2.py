"""Prepare the second, independent matching relevance pool (matching_v2) for human grading.

    python data/eval_sets/prepare_match_v2.py \
        data/eval_sets/matching_v2.raw.pool.jsonl data/eval_sets/matching_v1.jsonl \
        data/eval_sets/matching_v1.pool.jsonl

Input: the raw output of `python -m app.cli export-match-pool` run with the updated ranking,
the reviewed v1 relevance set (read only, for its query ids) and the v1 pool (read only, to
mark postings that were already graded once). Output, next to the raw pool:

- matching_v2.pool.jsonl: one line per resume with the same query id as in v1 (r1-r5 keep
  their meaning), candidates shuffled, each marked `in_original`, and no grades, drafts,
  scores, ranks or retrieval sources.
- matching_v2.summary.json: counts only (no text, no ids of resumes).

Neither v1 file is modified. The script refuses to write if any check fails.
"""

import json
import sys
from pathlib import Path

ALLOWED_CANDIDATE_KEYS = {"posting_id", "title", "location", "skills", "description", "in_original"}
FORBIDDEN = {"score", "scores", "rank", "ranking", "components", "source", "sources", "method"}


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    raw_path, v1_labels_path, v1_pool_path = (Path(a) for a in sys.argv[1:4])
    raw = read_jsonl(raw_path)
    v1_labels = read_jsonl(v1_labels_path)
    v1_pool = read_jsonl(v1_pool_path)

    qid_of = {row["resume_id"]: row["query_id"] for row in v1_labels}
    v1_ids = {row["resume_id"]: {str(c["posting_id"]) for c in row["candidates"]} for row in v1_pool}
    problems: list[str] = []

    if {r["resume_id"] for r in raw} != set(qid_of):
        problems.append("the raw pool does not cover exactly the five v1 resumes")
    if len(raw) != len(qid_of):
        problems.append(f"expected {len(qid_of)} resumes, found {len(raw)}")

    out, summary = [], {"queries": [], "totals": {}}
    for q in raw:
        rid = q["resume_id"]
        qid = qid_of.get(rid)
        ids = [str(c["posting_id"]) for c in q["candidates"]]
        if len(ids) != len(set(ids)):
            problems.append(f"{qid}: duplicate posting ids")
        for c in q["candidates"]:
            extra = set(c) - (ALLOWED_CANDIDATE_KEYS - {"in_original"})
            if extra:
                problems.append(f"{qid}: unexpected candidate fields {sorted(extra)}")
            if not (c.get("title") and c.get("description")):
                problems.append(f"{qid}: posting {c['posting_id']} has no title or text")
        if FORBIDDEN & set(q):
            problems.append(f"{qid}: score-like fields {sorted(FORBIDDEN & set(q))}")
        if q.get("grades"):
            problems.append(f"{qid}: the raw pool already holds grades")
        original = v1_ids.get(rid, set())
        candidates = [
            {k: c[k] for k in ("posting_id", "title", "location", "skills", "description")}
            | {"in_original": str(c["posting_id"]) in original}
            for c in q["candidates"]
        ]
        # Shown in title order: unrelated to the ranking (a random shuffle can still
        # correlate with it by chance), and similar roles sit together for consistent grading.
        candidates.sort(key=lambda c: (c["title"].casefold(), c["posting_id"]))
        out.append(
            {
                "query_id": qid,
                "resume_id": rid,
                "resume": {"skills": q["resume"]["skills"], "sections": q["resume"]["sections"]},
                "candidates": candidates,
                "grades": {},
                "labelled_by": None,
                "labelled_at": None,
            }
        )
        shared = sum(c["in_original"] for c in candidates)
        summary["queries"].append(
            {"query_id": qid, "postings": len(candidates), "in_original": shared, "new": len(candidates) - shared}
        )

    out.sort(key=lambda q: q["query_id"])
    summary["queries"].sort(key=lambda q: q["query_id"])
    if [q["query_id"] for q in out] != sorted(qid_of.values()):
        problems.append("query ids do not match v1")
    if problems:
        raise SystemExit("Not written:\n- " + "\n- ".join(problems))

    totals = summary["totals"]
    totals["postings"] = sum(q["postings"] for q in summary["queries"])
    totals["in_original"] = sum(q["in_original"] for q in summary["queries"])
    totals["new"] = totals["postings"] - totals["in_original"]
    pool_out = raw_path.with_name("matching_v2.pool.jsonl")
    pool_out.write_text(
        "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in out), encoding="utf-8"
    )
    raw_path.with_name("matching_v2.summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))
    print(f"Wrote {pool_out}")


if __name__ == "__main__":
    main()
