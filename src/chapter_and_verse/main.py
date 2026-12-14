import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
import structlog
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from structlog.typing import FilteringBoundLogger

from chapter_and_verse.config import get_settings
from chapter_and_verse.db import Answer, get_session
from chapter_and_verse.embeddings import FastEmbedder
from chapter_and_verse.errors import register_error_handlers
from chapter_and_verse.limits import enforce_daily_limit
from chapter_and_verse.llm import (
    PROMPT_VERSION,
    Answerer,
    build_prompt,
    get_answerer,
    parse_draft,
    write_answer,
)
from chapter_and_verse.middleware import add_request_id
from chapter_and_verse.models import (
    AnswerRecord,
    AskRequest,
    AskResponse,
    ErrorResponse,
    HealthResponse,
    Source,
    Status,
)
from chapter_and_verse.retrieval import Retriever, get_retriever
from chapter_and_verse.verify import all_verified, verify

logger: FilteringBoundLogger = structlog.get_logger()


def configure_logging() -> None:
    # One JSON object per line, with a level and a UTC timestamp.
    structlog.configure(
        processors=[
            # Adds the request_id that middleware.py binds.
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ]
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    configure_logging()
    # One database pool and one HTTP client for the whole process, closed on shutdown.
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    # Values stay loaded after commit. A hidden reload query would fail under asyncio.
    app.state.sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    # The embedding model, about 130 MB in memory. Loaded once, before the first request.
    app.state.embedder = FastEmbedder()
    try:
        async with httpx.AsyncClient(
            timeout=settings.claude_timeout_seconds,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=5),
        ) as client:
            app.state.http_client = client
            yield
    finally:
        await engine.dispose()


app = FastAPI(
    title="Chapter and Verse",
    description="Question answering for UK legislation, with a citation for every claim.",
    lifespan=lifespan,
)
register_error_handlers(app)
app.middleware("http")(add_request_id)


@app.get("/health")
def health() -> HealthResponse:
    # This becomes a Kubernetes probe, so it stays cheap and logs nothing.
    return HealthResponse(status="ok")


@app.post(
    "/ask",
    dependencies=[Depends(enforce_daily_limit)],
    responses={
        429: {"model": ErrorResponse, "description": "The daily limit is reached."},
        503: {"model": ErrorResponse, "description": "An upstream service failed."},
    },
)
async def ask(
    request: AskRequest,
    retrieve: Annotated[Retriever, Depends(get_retriever)],
    answer: Annotated[Answerer, Depends(get_answerer)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AskResponse:
    start = time.perf_counter()
    # The question is user input, so only its length is logged.
    try:
        sections = await retrieve(request.question)
        reply = await answer(build_prompt(request.question, sections))
        claims = parse_draft(reply.text)
    except Exception:
        logger.warning(
            "ask",
            outcome="error",
            question_length=len(request.question),
            latency_ms=elapsed_ms(start),
        )
        raise
    # The check uses the same sections the model was given.
    checked = verify(claims, sections)
    status = Status.ANSWERED if all_verified(checked) else Status.REFUSED
    # A refused reply repeats none of the claims. The log keeps what each check found.
    shown = checked if status is Status.ANSWERED else []
    latency_ms = elapsed_ms(start)
    logger.info(
        "ask",
        outcome="ok",
        status=status,
        question_length=len(request.question),
        sections=[section.number for section in sections],
        verdicts=[claim.verdict for claim in checked],
        latency_ms=latency_ms,
    )
    text = write_answer(shown)
    sources = [Source.model_validate(section) for section in sections]
    # Only successful answers are stored. A failed call is in the log with its request ID.
    row = Answer(
        request_id=structlog.contextvars.get_contextvars()["request_id"],
        question=request.question,
        status=status,
        answer=text,
        # All of them, not only the ones shown: the record says why a reply refused.
        claims=[claim.model_dump(mode="json") for claim in checked],
        sources=[source.model_dump(mode="json") for source in sources],
        # As the reply names it, not as CLAUDE_MODEL does.
        model=reply.usage.model,
        prompt_version=PROMPT_VERSION,
        input_tokens=reply.usage.input_tokens,
        output_tokens=reply.usage.output_tokens,
        latency_ms=latency_ms,
    )
    session.add(row)
    await session.commit()
    return AskResponse(
        answer_id=row.id,
        status=status,
        answer=text,
        claims=shown,
        sources=sources,
        latency_ms=latency_ms,
    )


@app.get(
    "/answers/{answer_id}",
    responses={404: {"model": ErrorResponse, "description": "No answer with this ID."}},
)
async def get_answer(
    answer_id: int, session: Annotated[AsyncSession, Depends(get_session)]
) -> AnswerRecord:
    row = await session.get(Answer, answer_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Answer not found.")
    return AnswerRecord.model_validate(row)


def elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
