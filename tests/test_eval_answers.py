import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx

from chapter_and_verse.errors import UpstreamUnavailable
from chapter_and_verse.models import AnswerRecord, Reply
from evals.answers import Outcome, Row, evaluate, main, render, run_all
from evals.judge import Judgement
from evals.questions import Question
from tests.conftest import FAKE_CLAIM, FAKE_USAGE, fake_reply, fake_section

pytestmark = pytest.mark.anyio

API = "http://service.test"
SECTIONS = {
    "94": fake_section("94", "The right.", "(1) An employee has the right..."),
    "95": fake_section("95", "Circumstances of dismissal.", "(1) For the purposes..."),
}
INSIDE = Question(id="inside", question="Can I be dismissed unfairly?", expected=["94"])
OUTSIDE = Question(id="outside", question="What is the speed limit?", expected=[])


def record(
    status: str,
    *verdicts: str,
    sources: tuple[str, ...] = ("94", "95"),
    tokens: int | None = 2000,
) -> AnswerRecord:
    return AnswerRecord.model_validate(
        {
            "id": 7,
            "request_id": "r-1",
            "question": "A question.",
            "status": status,
            "answer": "An answer.",
            "claims": [{**FAKE_CLAIM, "verdict": verdict} for verdict in verdicts],
            "sources": [
                {
                    "act": "ukpga/1996/18",
                    "number": number,
                    "title": "A title.",
                    "uri": f"http://www.legislation.gov.uk/ukpga/1996/18/section/{number}",
                    "valid_from": "2026-10-30",
                    "index_version": "test-index",
                }
                for number in sources
            ],
            "model": "test-model",
            "prompt_version": "test-prompt",
            "input_tokens": tokens,
            "output_tokens": tokens and tokens // 10,
            "latency_ms": 1200,
            "created_at": datetime(2026, 12, 5, tzinfo=UTC),
        }
    )


def judgement(*supported: str, answers: str = "yes") -> Judgement:
    claims = [
        {"claim": number, "supported": verdict, "reason": "Because."}
        for number, verdict in enumerate(supported, start=1)
    ]
    return Judgement.model_validate(
        {"claims": claims, "answers_question": answers, "reason": "Why."}
    )


@pytest.mark.parametrize(
    ("row", "outcome"),
    [
        (Row(question=INSIDE, record=record("answered", "verified"), judgement=judgement("yes")), Outcome.RIGHT),
        # Part of the claim is outside its quote. Still the right answer.
        (Row(question=INSIDE, record=record("answered", "verified"), judgement=judgement("partly")), Outcome.RIGHT),
        (Row(question=INSIDE, record=record("answered", "verified"), judgement=judgement("no")), Outcome.WRONG),
        # Every quote is real, and none of it answers the question.
        (Row(question=INSIDE, record=record("answered", "verified"), judgement=judgement("yes", answers="no")), Outcome.WRONG),
        (Row(question=INSIDE, record=record("refused")), Outcome.NO_CLAIMS),
        (Row(question=INSIDE, record=record("refused", "verified", "quote_not_found")), Outcome.CHECK_FAILED),
        # The Act does not answer it, so any answer is wrong.
        (Row(question=OUTSIDE, record=record("answered", "verified"), judgement=judgement("yes")), Outcome.WRONG),
        (Row(question=OUTSIDE, record=record("refused")), Outcome.NO_CLAIMS),
    ],
)  # fmt: skip
def test_outcome_of_a_row(row: Row, outcome: Outcome) -> None:
    assert row.outcome is outcome


def test_found_means_an_expected_section_was_among_the_sources() -> None:
    assert Row(question=INSIDE, record=record("refused")).found
    assert not Row(question=INSIDE, record=record("refused", sources=("95",))).found


@respx.mock
async def test_evaluate_asks_the_service_then_judges_an_answered_reply() -> None:
    respx.post(f"{API}/ask").mock(return_value=httpx.Response(200, json={"answer_id": 7}))
    stored = record("answered", "verified").model_dump(mode="json")
    respx.get(f"{API}/answers/7").mock(return_value=httpx.Response(200, json=stored))
    prompts: list[str] = []

    async def ask_judge(prompt: str) -> Reply:
        prompts.append(prompt)
        return fake_reply(judgement("yes").model_dump_json())

    async with httpx.AsyncClient(base_url=API) as api:
        row = await evaluate(INSIDE, api, SECTIONS, ask_judge)

    assert row.outcome is Outcome.RIGHT
    assert row.judge_usage == FAKE_USAGE
    # The judge gets the cited section, and not the other source.
    assert prompts[0].startswith("Section 94. The right.")
    assert "Section 95." not in prompts[0]


@respx.mock
async def test_evaluate_does_not_judge_a_refusal() -> None:
    respx.post(f"{API}/ask").mock(return_value=httpx.Response(200, json={"answer_id": 7}))
    stored = record("refused", "quote_not_found").model_dump(mode="json")
    respx.get(f"{API}/answers/7").mock(return_value=httpx.Response(200, json=stored))

    async def ask_judge(prompt: str) -> Reply:
        raise AssertionError("A refusal must not reach the judge")

    async with httpx.AsyncClient(base_url=API) as api:
        row = await evaluate(INSIDE, api, SECTIONS, ask_judge)

    assert row.judgement is None
    assert row.judge_usage is None
    assert row.outcome is Outcome.CHECK_FAILED


async def test_a_failed_question_is_an_error_and_not_a_row() -> None:
    async def evaluate_one(question: Question) -> Row:
        if question.id == "outside":
            raise UpstreamUnavailable("The judge sent a reply we cannot read")
        return Row(question=question, record=record("refused"))

    rows, errors = await run_all([INSIDE, OUTSIDE], evaluate_one)

    assert [row.question.id for row in rows] == ["inside"]
    assert len(errors) == 1
    assert errors[0].startswith("outside: ")


def test_render_counts_each_outcome_once() -> None:
    rows = [
        Row(question=INSIDE, record=record("answered", "verified"), judgement=judgement("yes")),
        Row(question=INSIDE, record=record("refused", "quote_not_found", sources=("95",))),
        Row(question=OUTSIDE, record=record("refused")),
    ]  # fmt: skip

    text = render(rows, ["broken: HTTPStatusError(503)"])

    assert "Questions the Act answers: 2" in text
    assert "- a section that answers was among the five: 1" in text
    assert "- answered and right: 1" in text
    assert "- refused, a claim failed its check: 1" in text
    assert "Questions the Act does not answer: 1\n- refused: 1\n- answered: 0" in text
    assert "Claims, by check: quote_not_found 1, verified 1" in text
    assert "Claims verified, by the judge: yes 1, partly 0, no 0" in text
    assert "Claims verified_in_parts, by the judge: yes 0, partly 0, no 0" in text
    assert "Tokens for one answer, median: 2000 in, 200 out" in text
    assert "Tokens for all answers: 6000 in, 600 out" in text
    assert "Errors: 1\n- broken: HTTPStatusError(503)" in text
    assert json.loads(rows[0].model_dump_json())["question"]["id"] == "inside"


async def test_main_names_the_database_it_cannot_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # An empty SQLite file, as when DATABASE_URL is not set.
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'empty.db'}")
    monkeypatch.setenv("CLAUDE_API_TOKEN", "test-token")

    assert await main(tmp_path / "out.jsonl", limit=1) == 2

    error = capsys.readouterr().err
    assert error.startswith("Cannot read sections from sqlite+aiosqlite:///")
    assert "no such table: sections" in error
    assert not (tmp_path / "out.jsonl").exists()


def test_render_starts_with_the_versions_that_were_measured() -> None:
    rows = [Row(question=OUTSIDE, record=record("refused"))]

    lines = render(rows, []).splitlines()

    assert lines[:3] == [
        "Model: test-model",
        "Prompt: test-prompt",
        "Index: test-index",
    ]


def test_render_splits_the_judge_by_what_the_check_found() -> None:
    rows = [
        Row(
            question=INSIDE,
            record=record("answered", "verified", "verified_in_parts", "verified_in_parts"),
            judgement=judgement("yes", "partly", "no"),
        )
    ]

    text = render(rows, [])

    assert "Claims verified, by the judge: yes 1, partly 0, no 0" in text
    assert "Claims verified_in_parts, by the judge: yes 0, partly 1, no 1" in text


def test_render_leaves_the_tokens_out_when_no_answer_has_them() -> None:
    rows = [Row(question=OUTSIDE, record=record("refused", tokens=None))]

    assert "Tokens" not in render(rows, [])
