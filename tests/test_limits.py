from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.testing import capture_logs

from chapter_and_verse.config import Settings
from chapter_and_verse.db import Answer
from chapter_and_verse.llm import get_answerer
from chapter_and_verse.main import app
from chapter_and_verse.models import Reply
from tests.conftest import fake_answer

pytestmark = pytest.mark.anyio

QUESTION = {"question": "Can I be dismissed unfairly?"}


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    # Async, so a test can also write to the database through test_db.
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_ask_has_no_limit_unless_one_is_set(client: httpx.AsyncClient) -> None:
    for _ in range(3):
        assert (await client.post("/ask", json=QUESTION)).status_code == 200


async def test_ask_replies_429_once_the_daily_limit_is_reached(
    client: httpx.AsyncClient, test_settings: Settings
) -> None:
    test_settings.ask_daily_limit = 2
    calls: list[str] = []

    async def spy(prompt: str) -> Reply:
        calls.append(prompt)
        return await fake_answer(prompt)

    app.dependency_overrides[get_answerer] = lambda: spy

    assert (await client.post("/ask", json=QUESTION)).status_code == 200
    assert (await client.post("/ask", json=QUESTION)).status_code == 200
    with capture_logs() as logs:
        response = await client.post("/ask", json=QUESTION)

    assert response.status_code == 429
    assert response.json() == {
        "detail": "The daily limit of questions is reached. Try again tomorrow."
    }
    # Seconds to the next UTC midnight, when the count starts again.
    assert 0 < int(response.headers["Retry-After"]) <= 86400
    # The third question never reached Claude.
    assert len(calls) == 2
    # The same event as every other /ask, so one query finds them all.
    assert {"event": "ask", "outcome": "limited", "limit": 2, "log_level": "warning"} in logs


async def test_answers_from_yesterday_do_not_count(
    client: httpx.AsyncClient,
    test_settings: Settings,
    test_db: async_sessionmaker[AsyncSession],
) -> None:
    test_settings.ask_daily_limit = 1
    async with test_db() as session:
        session.add(
            Answer(
                request_id="yesterday",
                question="An old question",
                answer="An old answer",
                model="test-model",
                latency_ms=1,
                created_at=datetime.now(UTC) - timedelta(days=1),
            )
        )
        await session.commit()

    assert (await client.post("/ask", json=QUESTION)).status_code == 200
    assert (await client.post("/ask", json=QUESTION)).status_code == 429
