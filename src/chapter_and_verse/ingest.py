"""Load one Act into the database: its sections, and a vector for each chunk of text.

Usage: python -m chapter_and_verse.ingest ukpga/1996/18
       python -m chapter_and_verse.ingest ukpga/1996/18 --file act.xml
"""

import argparse
import asyncio
import hashlib
from pathlib import Path

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from chapter_and_verse.config import DatabaseSettings
from chapter_and_verse.db import Chunk, Section
from chapter_and_verse.embeddings import Embedder, FastEmbedder
from chapter_and_verse.legislation import Provision, fetch_act, parse_sections

# About 300 tokens of legal text, under the model's limit of 512.
MAX_WORDS = 200


def chunk_lines(lines: list[str], max_words: int = MAX_WORDS) -> list[str]:
    # Whole lines only, as many as fit. A line longer than the limit is a chunk of its own.
    chunks: list[str] = []
    current: list[str] = []
    words = 0
    for line in lines:
        count = len(line.split())
        if current and words + count > max_words:
            chunks.append("\n".join(current))
            current, words = [], 0
        current.append(line)
        words += count
    if current:
        chunks.append("\n".join(current))
    return chunks


def index_version(model: str, passages: list[str]) -> str:
    # Changes when the text, the way it is split, or the embedding model changes.
    digest = hashlib.sha256(model.encode())
    for passage in passages:
        digest.update(b"\0" + passage.encode())
    return digest.hexdigest()[:12]


async def store(
    session: AsyncSession, act: str, provisions: list[Provision], embedder: Embedder
) -> tuple[int, str]:
    # Replaces the Act in one transaction, so a reader never sees half of it.
    old = select(Section.id).where(Section.act == act)
    await session.execute(delete(Chunk).where(Chunk.section_id.in_(old)))
    await session.execute(delete(Section).where(Section.act == act))
    split = [(p, chunk_lines(p.text.split("\n"))) for p in provisions]
    # The title goes in front, so a chunk from the middle of a section keeps its subject.
    passages = [[f"{p.title}\n{text}" for text in texts] for p, texts in split]
    version = index_version(embedder.name, [one for each in passages for one in each])
    for (provision, texts), embedded in zip(split, passages, strict=True):
        vectors = embedder.passages(embedded)
        section = Section(
            act=provision.act,
            number=provision.number,
            title=provision.title,
            text=provision.text,
            uri=provision.uri,
            valid_from=provision.valid_from,
            index_version=version,
        )
        section.chunks = [
            Chunk(position=position, text=text, embedding=vector)
            for position, (text, vector) in enumerate(zip(texts, vectors, strict=True))
        ]
        session.add(section)
    await session.commit()
    return sum(len(texts) for _, texts in split), version


async def read_act(act: str, file: Path | None) -> bytes:
    # A saved copy gives the same text every time. legislation.gov.uk gives the latest.
    if file is not None:
        return file.read_bytes()
    async with httpx.AsyncClient(timeout=60) as client:
        return await fetch_act(client, act)


async def ingest(act: str, file: Path | None) -> None:
    provisions = parse_sections(await read_act(act, file), act)
    engine = create_async_engine(DatabaseSettings().database_url)
    try:
        async with async_sessionmaker(engine)() as session:
            chunks, version = await store(session, act, provisions, FastEmbedder())
    finally:
        await engine.dispose()
    print(f"{act}: {len(provisions)} sections, {chunks} chunks, index {version}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("act", help="type/year/number, for example ukpga/1996/18")
    parser.add_argument(
        "--file",
        type=Path,
        help="read the Act from this XML file, not from legislation.gov.uk",
    )
    args = parser.parse_args()
    asyncio.run(ingest(args.act, args.file))


if __name__ == "__main__":
    main()
