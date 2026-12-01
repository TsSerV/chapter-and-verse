"""Measure the search: is a section that answers the question among those it returns.

Usage: python -m evals.search --min-hit-rate 0.8
"""

import argparse
import asyncio
import sys
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from chapter_and_verse.config import DatabaseSettings
from chapter_and_verse.db import Section
from chapter_and_verse.embeddings import FastEmbedder
from chapter_and_verse.retrieval import Retriever, get_retriever
from evals.questions import Question, load_questions


@dataclass(frozen=True)
class SearchResult:
    question: Question
    returned: list[str]

    @property
    def found(self) -> bool:
        return any(number in self.returned for number in self.question.expected)


async def search_all(
    questions: list[Question], retrieve: Retriever
) -> list[SearchResult]:
    # Only questions the Act answers. The others have no section to find.
    results = []
    for question in questions:
        if question.answerable:
            sections = await retrieve(question.question)
            results.append(SearchResult(question, [s.number for s in sections]))
    return results


def hit_rate(results: list[SearchResult]) -> float:
    if not results:
        raise ValueError("No questions to measure")
    return sum(result.found for result in results) / len(results)


def missing_sections(questions: list[Question], known: set[str]) -> list[str]:
    # A typing mistake in the set would count as a miss of the search for ever.
    expected = {number for question in questions for number in question.expected}
    return sorted(expected - known)


def render(results: list[SearchResult]) -> str:
    lines = [
        f"{'found' if result.found else 'MISSED':6}  {result.question.id:30}"
        f"  expected {', '.join(result.question.expected):14}"
        f"  returned {', '.join(result.returned)}"
        for result in results
    ]
    found = sum(result.found for result in results)
    lines.append(f"Found {found} of {len(results)}: {hit_rate(results):.3f}")
    return "\n".join(lines)


async def run(session: AsyncSession, min_hit_rate: float) -> int:
    questions = load_questions()
    known = set(await session.scalars(select(Section.number)))
    if not known:
        print("No sections in the database. Load the Act first.", file=sys.stderr)
        return 2
    if missing := missing_sections(questions, known):
        print(f"Expected sections not in the Act: {', '.join(missing)}", file=sys.stderr)
        return 2
    # The same search the service runs for /ask.
    results = await search_all(questions, get_retriever(session, FastEmbedder()))
    print(render(results))
    if hit_rate(results) < min_hit_rate:
        print(f"Below the minimum of {min_hit_rate:.3f}", file=sys.stderr)
        return 1
    return 0


async def main(min_hit_rate: float) -> int:
    engine = create_async_engine(DatabaseSettings().database_url)
    try:
        async with async_sessionmaker(engine)() as session:
            return await run(session, min_hit_rate)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--min-hit-rate",
        type=float,
        default=0.0,
        help="exit with 1 when the share of questions found is below this",
    )
    sys.exit(asyncio.run(main(parser.parse_args().min_hit_rate)))
