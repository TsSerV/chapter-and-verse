import math
from datetime import UTC, datetime, timedelta
from typing import Annotated

import structlog
from fastapi import Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.typing import FilteringBoundLogger

from chapter_and_verse.config import Settings, get_settings
from chapter_and_verse.db import Answer, get_session

logger: FilteringBoundLogger = structlog.get_logger()


async def enforce_daily_limit(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    # Every answer is a paid call to Claude, so a public service needs a ceiling.
    limit = settings.ask_daily_limit
    if limit is None:
        return
    now = datetime.now(UTC)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # Counted in the database, so the limit holds across pods and restarts.
    stored = await session.scalar(
        select(func.count()).select_from(Answer).where(Answer.created_at >= midnight)
    )
    # Requests that arrive together can pass the limit by a few. It is a ceiling on cost.
    if (stored or 0) >= limit:
        logger.warning("ask", outcome="limited", limit=limit)
        seconds_left = math.ceil((midnight + timedelta(days=1) - now).total_seconds())
        raise HTTPException(
            status_code=429,
            detail="The daily limit of questions is reached. Try again tomorrow.",
            headers={"Retry-After": str(seconds_left)},
        )
