"""The prepared learning-resource candidates stay valid and honest.

These are *candidates*: nothing here approves anything. The file is the input of
docs/resources/import_catalog.py, which an admin runs.
"""

import json
from pathlib import Path

import pytest

from app.api.v1.learning_schemas import ResourceCreateIn

ROOT = Path(__file__).resolve().parents[4]
CANDIDATES = ROOT / "docs" / "resources" / "candidate-resources.json"
SKILLS = Path(__file__).resolve().parents[2] / "app" / "seed" / "data" / "skills.json"


@pytest.fixture(scope="module")
def rows() -> list[dict[str, object]]:
    data = json.loads(CANDIDATES.read_text(encoding="utf-8"))
    return list(data["resources"])


def test_every_candidate_is_valid_for_the_admin_api(rows: list[dict[str, object]]) -> None:
    assert len(rows) == 17
    for row in rows:
        ResourceCreateIn(**row)  # the real schema the API uses


def test_urls_are_unique_https_and_titles_are_unique(rows: list[dict[str, object]]) -> None:
    urls = [str(r["canonical_url"]) for r in rows]
    assert len(set(urls)) == len(urls) and all(u.startswith("https://") for u in urls)
    titles = [str(r["title"]) for r in rows]
    assert len(set(titles)) == len(titles)


def test_skill_tags_exist_in_the_taxonomy(rows: list[dict[str, object]]) -> None:
    known = {s["slug"] for s in json.loads(SKILLS.read_text(encoding="utf-8"))["skills"]}
    for row in rows:
        assert set(row["skill_slugs"]) <= known, row["title"]  # type: ignore[call-overload]


def test_nothing_unsupported_is_claimed(rows: list[dict[str, object]]) -> None:
    for row in rows:
        # No hours or prices: the pages do not state them and they must not be invented.
        assert "estimated_hours" not in row and "cost_amount" not in row, row["title"]
        assert row["pricing_status"] == "free" and row["description"], row["title"]
    by_title = {str(r["title"]): r for r in rows}
    # Library pages are tagged with the library, not with the broad language skill.
    for title in ("10 minutes to pandas", "NumPy: the absolute basics for beginners"):
        assert "python" not in by_title[title]["skill_slugs"]  # type: ignore[operator]
    assert by_title["FastAPI Tutorial - User Guide"]["skill_slugs"] == ["fastapi", "rest-api"]
    # Difficulty only where the page itself signals an introduction; hubs and books stay unset.
    for title in ("Redis quick starts", "scikit-learn User Guide", "The Rust Programming Language"):
        assert "difficulty" not in by_title[title], title
