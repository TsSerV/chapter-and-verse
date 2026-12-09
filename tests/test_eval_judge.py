import json

import pytest

from chapter_and_verse.errors import UpstreamUnavailable
from chapter_and_verse.models import Claim, Reply
from evals.judge import (
    JUDGEMENT_SCHEMA,
    ClaimJudgement,
    Judgement,
    Support,
    build_judge_prompt,
    judge,
    parse_judgement,
)
from tests.conftest import FAKE_USAGE, fake_reply, fake_section

pytestmark = pytest.mark.anyio

SECTION = fake_section(
    "94", "The right.", "(1) An employee has the right not to be unfairly dismissed."
)
CLAIMS = [
    Claim(text="You have a right.", section="94", quote="has the right not to be"),
    Claim(text="It needs two years.", section="94", quote="not to be unfairly dismissed"),
]


def reply(*verdicts: str, answers: str = "yes") -> str:
    claims = [
        {"claim": number, "supported": verdict, "reason": "Because."}
        for number, verdict in enumerate(verdicts, start=1)
    ]
    return json.dumps({"claims": claims, "answers_question": answers, "reason": "Why."})


def test_prompt_has_the_sections_then_the_question_then_numbered_claims() -> None:
    prompt = build_judge_prompt("Can I be dismissed?", CLAIMS, [SECTION])

    assert prompt.startswith("Section 94. The right.\n(1) An employee has the right")
    assert "\n\nQuestion: Can I be dismissed?\n\nClaim 1. You have a right.\n" in prompt
    assert prompt.endswith(
        'Claim 2. It needs two years.\nCites section 94. Quote: "not to be unfairly dismissed"'
    )


def test_schema_has_the_fields_of_the_models() -> None:
    # The schema is written by hand, so this fails when a model gains or loses a field.
    claims = JUDGEMENT_SCHEMA["properties"]["claims"]["items"]

    assert set(JUDGEMENT_SCHEMA["properties"]) == set(Judgement.model_fields)
    assert set(JUDGEMENT_SCHEMA["required"]) == set(Judgement.model_fields)
    assert set(claims["properties"]) == set(ClaimJudgement.model_fields)
    assert claims["properties"]["supported"]["enum"] == [s.value for s in Support]


def test_parse_judgement_reads_a_verdict_for_each_claim() -> None:
    judgement = parse_judgement(reply("yes", "no", answers="partly"), claims=2)

    assert [j.supported for j in judgement.claims] == [Support.YES, Support.NO]
    assert judgement.answers_question is Support.PARTLY


def test_parse_judgement_reads_a_verdict_in_any_capitals() -> None:
    judgement = parse_judgement(reply("Yes", "PARTLY", answers="No"), claims=2)

    assert [j.supported for j in judgement.claims] == [Support.YES, Support.PARTLY]
    assert judgement.answers_question is Support.NO


@pytest.mark.parametrize(
    "text",
    [
        "The claims look fine.",
        # A verdict that is not one of the three.
        reply("maybe"),
        # One verdict for two claims.
        reply("yes"),
        # The same claim judged twice.
        json.dumps(
            {
                "claims": [
                    {"claim": 1, "supported": "yes", "reason": "a"},
                    {"claim": 1, "supported": "no", "reason": "b"},
                ],
                "answers_question": "yes",
                "reason": "c",
            }
        ),
    ],
)
def test_parse_judgement_rejects_a_reply_it_cannot_count(text: str) -> None:
    with pytest.raises(UpstreamUnavailable):
        parse_judgement(text, claims=2)


async def test_judge_sends_the_prompt_and_returns_the_judgement_and_usage() -> None:
    prompts: list[str] = []

    async def ask(prompt: str) -> Reply:
        prompts.append(prompt)
        return fake_reply(reply("yes", "partly"))

    judgement, usage = await judge("Can I be dismissed?", CLAIMS, [SECTION], ask)

    assert "Question: Can I be dismissed?" in prompts[0]
    assert [j.supported for j in judgement.claims] == [Support.YES, Support.PARTLY]
    assert usage == FAKE_USAGE
