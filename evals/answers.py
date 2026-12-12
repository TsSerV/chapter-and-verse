"""Ask the running service every question in the set, and judge what it answers.

Usage: python -m evals.answers --out notes/eval-answers.jsonl [--limit 3]

Needs the service on API_URL with the Act loaded, DATABASE_URL for the same database,
and CLAUDE_API_TOKEN for the judge.
"""

import argparse
import asyncio
import statistics
import sys
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from enum import StrEnum
from pathlib import Path

import httpx
from pydantic import BaseModel
from sqlalchemy import make_url, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from chapter_and_verse.config import Settings
from chapter_and_verse.db import Section
from chapter_and_verse.errors import UpstreamUnavailable
from chapter_and_verse.llm import Answerer, call_claude
from chapter_and_verse.models import AnswerRecord, Reply, Status, Usage, Verdict
from evals.judge import JUDGE_PROMPT, JUDGEMENT_SCHEMA, Judgement, Support, judge
from evals.questions import Question, load_questions

# The judge thinks before it replies, and its thinking counts toward the limit.
JUDGE_MAX_TOKENS = 16000
# Questions in flight at once. Enough to finish in minutes, few enough for any rate limit.
CONCURRENCY = 4


class EvalSettings(Settings):
    api_url: str = "http://127.0.0.1:8000"
    # Not the model that answers, so no model marks its own work.
    judge_model: str = "claude-opus-5-5"


class Outcome(StrEnum):
    RIGHT = "answered and right"
    WRONG = "answered and wrong"
    NO_CLAIMS = "refused, no claims"
    CHECK_FAILED = "refused, a claim failed its check"


class Row(BaseModel):
    question: Question
    record: AnswerRecord
    # Only an answered reply is judged. A refusal shows the reader no claims.
    judgement: Judgement | None = None
    # The model that judged and its tokens. The record has the same for the answer.
    judge_usage: Usage | None = None

    @property
    def found(self) -> bool:
        numbers = {source.number for source in self.record.sources}
        return any(number in numbers for number in self.question.expected)

    @property
    def outcome(self) -> Outcome:
        if self.record.status is not Status.ANSWERED:
            return Outcome.CHECK_FAILED if self.record.claims else Outcome.NO_CLAIMS
        # An answer to a question the Act does not answer is wrong, whatever it says.
        if self.judgement is None or not self.question.answerable:
            return Outcome.WRONG
        verdicts = [j.supported for j in self.judgement.claims]
        if Support.NO in [self.judgement.answers_question, *verdicts]:
            return Outcome.WRONG
        return Outcome.RIGHT


Evaluate = Callable[[Question], Awaitable[Row]]


async def ask(api: httpx.AsyncClient, question: Question) -> AnswerRecord:
    # Through the real endpoint, then the stored record: it keeps the claims of a refusal.
    asked = await api.post("/ask", json={"question": question.question})
    asked.raise_for_status()
    stored = await api.get(f"/answers/{asked.json()['answer_id']}")
    stored.raise_for_status()
    return AnswerRecord.model_validate(stored.json())


async def evaluate(
    question: Question,
    api: httpx.AsyncClient,
    sections: dict[str, Section],
    ask_judge: Answerer,
) -> Row:
    record = await ask(api, question)
    if record.status is not Status.ANSWERED:
        return Row(question=question, record=record)
    # The judge reads the sections the claims cite, each once.
    numbers = dict.fromkeys(claim.section.strip() for claim in record.claims)
    cited = [sections[number] for number in numbers]
    judgement, usage = await judge(question.question, record.claims, cited, ask_judge)
    return Row(
        question=question, record=record, judgement=judgement, judge_usage=usage
    )


async def run_all(
    questions: list[Question], evaluate_one: Evaluate
) -> tuple[list[Row], list[str]]:
    semaphore = asyncio.Semaphore(CONCURRENCY)

    async def one(question: Question) -> Row | str:
        async with semaphore:
            try:
                return await evaluate_one(question)
            except (httpx.HTTPError, UpstreamUnavailable) as exc:
                # A failed request is not an answer. It is listed, and counted nowhere.
                return f"{question.id}: {exc!r}"

    results = await asyncio.gather(*(one(question) for question in questions))
    rows = [result for result in results if isinstance(result, Row)]
    return rows, [result for result in results if isinstance(result, str)]


def versions(rows: list[Row]) -> list[str]:
    # What the run measured. Two values in one line mean the run mixed versions.
    def seen(values: Iterable[str]) -> str:
        return ", ".join(sorted(set(values))) or "none"

    records = [row.record for row in rows]
    return [
        "Model: " + seen(r.model for r in records),
        "Prompt: " + seen(r.prompt_version or "unknown" for r in records),
        "Index: " + seen(s.index_version for r in records for s in r.sources),
    ]


def support_by_check(rows: list[Row]) -> dict[Verdict, Counter[Support]]:
    # Does the judge trust a quote that skips words as much as an unbroken one?
    counts: dict[Verdict, Counter[Support]] = {
        Verdict.VERIFIED: Counter(),
        Verdict.VERIFIED_IN_PARTS: Counter(),
    }
    for row in rows:
        if row.judgement is not None:
            for j in row.judgement.claims:
                # The judge numbers the claims from 1, in the order of the record.
                counts[row.record.claims[j.claim - 1].verdict][j.supported] += 1
    return counts


def render(rows: list[Row], errors: list[str]) -> str:
    inside = [row for row in rows if row.question.answerable]
    outside = [row for row in rows if not row.question.answerable]
    by_outcome = Counter(row.outcome for row in inside)
    refused_outside = sum(row.record.status is Status.REFUSED for row in outside)
    verdicts = Counter(claim.verdict for row in rows for claim in row.record.claims)
    lines = [
        *versions(rows),
        f"Questions the Act answers: {len(inside)}",
        f"- a section that answers was among the five: {sum(r.found for r in inside)}",
        *(f"- {outcome}: {by_outcome[outcome]}" for outcome in Outcome),
        f"Questions the Act does not answer: {len(outside)}",
        f"- refused: {refused_outside}",
        f"- answered: {len(outside) - refused_outside}",
        "Claims, by check: "
        + ", ".join(f"{v} {n}" for v, n in sorted(verdicts.items())),
        *(
            f"Claims {check}, by the judge: "
            + ", ".join(f"{s} {support[s]}" for s in Support)
            for check, support in support_by_check(rows).items()
        ),
    ]
    used = [
        (row.record.input_tokens, row.record.output_tokens)
        for row in rows
        if row.record.input_tokens is not None and row.record.output_tokens is not None
    ]
    if used:
        # The answering model only. The judge's tokens are not counted here.
        sent, received = zip(*used, strict=True)
        lines.append(
            f"Tokens for one answer, median: {statistics.median(sent):.0f} in, "
            f"{statistics.median(received):.0f} out"
        )
        lines.append(f"Tokens for all answers: {sum(sent)} in, {sum(received)} out")
    if rows:
        median = statistics.median(row.record.latency_ms for row in rows)
        lines.append(f"Median time to answer: {median / 1000:.1f} s")
    lines += [f"Errors: {len(errors)}", *(f"- {error}" for error in errors)]
    lines += ["", *(f"{row.outcome:34} {row.question.id}" for row in rows)]
    return "\n".join(lines)


async def load_sections(url: str) -> dict[str, Section]:
    engine = create_async_engine(url)
    try:
        async with async_sessionmaker(engine)() as session:
            found = await session.scalars(select(Section))
            return {section.number: section for section in found}
    finally:
        await engine.dispose()


async def main(out: Path, limit: int | None) -> int:
    settings = EvalSettings()
    where = make_url(settings.database_url).render_as_string(hide_password=True)
    try:
        sections = await load_sections(settings.database_url)
    except DBAPIError as exc:
        # Usually DATABASE_URL is not set, and the default is an empty SQLite file.
        print(f"Cannot read sections from {where}: {exc.orig}", file=sys.stderr)
        return 2
    if not sections:
        print(f"No sections in {where}. Load the Act first.", file=sys.stderr)
        return 2
    async with (
        httpx.AsyncClient(base_url=settings.api_url, timeout=120) as api,
        httpx.AsyncClient(timeout=180) as claude,
    ):

        async def ask_judge(prompt: str) -> Reply:
            return await call_claude(
                claude,
                settings,
                model=settings.judge_model,
                system=JUDGE_PROMPT,
                schema=JUDGEMENT_SCHEMA,
                prompt=prompt,
                max_tokens=JUDGE_MAX_TOKENS,
                fallbacks=True,
            )

        async def evaluate_one(question: Question) -> Row:
            return await evaluate(question, api, sections, ask_judge)

        rows, errors = await run_all(load_questions()[:limit], evaluate_one)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(row.model_dump_json() + "\n" for row in rows))
    print(render(rows, errors))
    return 1 if errors else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("notes/eval-answers.jsonl"))
    parser.add_argument("--limit", type=int, help="only the first questions of the set")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.out, args.limit)))
