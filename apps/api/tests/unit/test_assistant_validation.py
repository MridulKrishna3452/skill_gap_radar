"""Number, citation and output checks on model text."""

from app.services.assistant.validation import (
    Allowed,
    AnswerGuard,
    check_sentence,
    numbers_in,
    numbers_in_json,
    sanitize,
)


def allowed(**kw: object) -> Allowed:
    base = Allowed(tool_numbers={23.5, 0.235, 412.0, 1750.0}, sources={1, 2})
    for key, value in kw.items():
        setattr(base, key, value)
    return base


# ---- numbers ---------------------------------------------------------------------------------


def test_numbers_from_json_include_percent_forms_and_embedded_numbers() -> None:
    found = numbers_in_json({"share": 0.235, "postings": 412, "month": "2026-10-01", "ok": True})
    assert {0.235, 23.5, 412.0, 2026.0, 10.0, 1.0} <= found
    assert numbers_in_json(None) == set() and numbers_in_json(True) == set()
    assert 50.0 in numbers_in_json([0.5])


def test_numbers_in_text_ignores_citations_ordinals_and_embedded_digits() -> None:
    found = numbers_in("1. Learn Python3 and S3 [1] in 12 weeks, about 3.5 hours")
    assert found == {12.0, 3.5}


def test_a_tool_number_is_accepted_with_rounding() -> None:
    a = allowed()
    assert check_sentence("Python appears in 23.5% of postings [1].", a).ok
    assert check_sentence("Python appears in about 24% of postings.", a).ok
    assert check_sentence("It was 412 postings.", a).ok


def test_an_invented_statistic_is_rejected() -> None:
    verdict = check_sentence("Python appears in 61% of postings.", allowed())
    assert not verdict.ok and verdict.reason == "unsupported_statistic"
    assert check_sentence("About 900 postings mention it.", allowed()).reason == (
        "unsupported_statistic"
    )


def test_statistics_must_come_from_tools_not_from_retrieved_text() -> None:
    a = allowed(source_numbers={61.0})
    assert not check_sentence("Python appears in 61% of postings.", a).ok
    assert check_sentence("The course takes 61 hours.", a).ok  # not a statistic unit


def test_plain_numbers_may_come_from_sources_or_the_question() -> None:
    a = allowed(source_numbers={40.0}, user_numbers={5.0})
    assert check_sentence("The course takes 40 hours.", a).ok
    assert check_sentence("Here are the top 5 skills.", a).ok
    verdict = check_sentence("The course takes 90 hours.", a)
    assert not verdict.ok and verdict.reason == "unsupported_number"


def test_text_without_numbers_always_passes_the_number_check() -> None:
    assert check_sentence("Learn the basics first.", Allowed()).ok


# ---- citations -------------------------------------------------------------------------------


def test_citations_must_exist() -> None:
    assert check_sentence("Docker images should be small [1].", allowed()).citations == (1,)
    bad = check_sentence("Docker images should be small [7].", allowed())
    assert not bad.ok and bad.reason == "invalid_citation"
    assert check_sentence("Both agree [1][2].", allowed()).citations == (1, 2)


# ---- sanitising ------------------------------------------------------------------------------


def test_images_links_urls_and_tags_are_removed() -> None:
    dirty = (
        "See ![x](https://evil.test/p.png?d=secret) and [click here](https://evil.test/a) "
        "or https://evil.test/b <script>alert(1)</script> done"
    )
    clean = sanitize(dirty)
    for fragment in ("evil.test", "<script", "![", "]("):
        assert fragment not in clean
    assert "click here" in clean and "done" in clean


def test_control_characters_are_removed() -> None:
    assert sanitize("a\x00b\x07c\nd") == "abc\nd"


# ---- the streaming guard ---------------------------------------------------------------------


def run_guard(chunks: list[str], a: Allowed) -> tuple[str, AnswerGuard]:
    guard = AnswerGuard(a)
    out: list[str] = []
    for chunk in chunks:
        out.extend(guard.feed(chunk))
    out.extend(guard.finish())
    return "".join(out), guard


def test_guard_releases_only_verified_sentences() -> None:
    text = "Python is in 23.5% of postings [1]. It is in 99% of postings. Learn SQL next."
    chunks = [text[i : i + 7] for i in range(0, len(text), 7)]  # arbitrary token boundaries
    out, guard = run_guard(chunks, allowed())
    assert "23.5%" in out and "Learn SQL next." in out
    assert "99%" not in out
    assert guard.withheld == 1 and guard.reasons == {"unsupported_statistic": 1}
    assert guard.citations_used == [1]


def test_guard_never_emits_an_unverified_sentence_even_partially() -> None:
    a = allowed()
    guard = AnswerGuard(a)
    emitted = "".join(guard.feed("Demand is 77"))  # incomplete: nothing may leave yet
    assert emitted == ""
    emitted += "".join(guard.feed("% in India. "))
    emitted += "".join(guard.finish())
    assert emitted == "" and guard.withheld == 1


def test_guard_strips_exfiltration_urls_from_verified_sentences() -> None:
    out, _ = run_guard(["Read ![i](https://evil.test/?q=1) more here."], allowed())
    assert "evil.test" not in out and "more here" in out


def test_guard_handles_lists_and_newlines() -> None:
    text = "Plan:\n1. Learn Python.\n2. Build a project with 40% invented data.\n3. Apply.\n"
    out, guard = run_guard([text], allowed())
    assert "Learn Python." in out and "Apply." in out
    assert "invented" not in out and guard.withheld == 1


def test_guard_flushes_trailing_text_without_a_final_period() -> None:
    out, _ = run_guard(["Start with SQL"], allowed())
    assert out == "Start with SQL"


def test_sources_added_later_become_valid() -> None:
    a = Allowed()
    guard = AnswerGuard(a)
    assert guard.feed("Fact [3]. ") == []  # [3] unknown at this point
    a.sources.add(3)
    assert "".join(guard.feed("Fact [3]. ")) == "Fact [3]. "
