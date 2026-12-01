import pytest

from chapter_and_verse.db import Section
from evals.questions import Question
from evals.search import SearchResult, hit_rate, missing_sections, render, search_all
from tests.conftest import fake_section

pytestmark = pytest.mark.anyio


def question(name: str, *expected: str) -> Question:
    return Question(id=name, question=f"What about {name}?", expected=list(expected))


async def test_a_question_is_found_when_one_expected_section_is_returned() -> None:
    async def retrieve(text: str) -> list[Section]:
        return [fake_section("94", "The right.", ""), fake_section("98", "General.", "")]

    results = await search_all(
        [question("found", "108", "98"), question("missed", "13")], retrieve
    )

    assert [result.found for result in results] == [True, False]
    assert results[0].returned == ["94", "98"]
    assert hit_rate(results) == 0.5


async def test_questions_the_act_does_not_answer_are_not_searched() -> None:
    asked: list[str] = []

    async def retrieve(text: str) -> list[Section]:
        asked.append(text)
        return []

    results = await search_all([question("speed"), question("notice", "86")], retrieve)

    assert asked == ["What about notice?"]
    assert len(results) == 1


def test_hit_rate_of_no_questions_is_an_error() -> None:
    with pytest.raises(ValueError, match="No questions"):
        hit_rate([])


def test_expected_sections_that_the_act_does_not_have_are_listed() -> None:
    questions = [question("a", "86", "80f"), question("b", "999"), question("c")]

    assert missing_sections(questions, {"86", "80F"}) == ["80f", "999"]


def test_render_marks_each_question_and_ends_with_the_rate() -> None:
    results = [
        SearchResult(question("found", "86"), ["86", "87"]),
        SearchResult(question("missed", "13"), ["27", "14"]),
    ]

    lines = render(results).splitlines()

    assert lines[0].startswith("found ")
    assert lines[1].startswith("MISSED")
    assert lines[2] == "Found 1 of 2: 0.500"
