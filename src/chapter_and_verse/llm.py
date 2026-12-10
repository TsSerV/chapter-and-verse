import hashlib
import json
from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from typing import Annotated, Any

import httpx
from fastapi import Depends, Request
from pydantic import ValidationError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from chapter_and_verse.config import Settings, get_settings
from chapter_and_verse.db import Section
from chapter_and_verse.errors import UpstreamUnavailable
from chapter_and_verse.models import Claim, Draft, Reply, Usage

MESSAGES_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 4096
# Lists in the Act carry letters such as (a), and the verifier counts them as words.
SYSTEM_PROMPT = (
    "You answer questions about UK legislation, using only the sections given in the "
    "message. Answer as a list of claims. Each claim has three parts. text: one short, "
    "plain statement. section: the number of the section it comes from, as in its "
    "heading, for example 94 or 43B. quote: at least five words copied exactly from "
    "that section, in one unbroken run, that say what the claim says. Keep paragraph "
    "letters such as (a) or (ii) where they fall inside the run. To quote one item of "
    "a list, take the words from that item only, not the words that open the list. "
    "If the sections do not answer the question, return no claims."
)
# How each section and the question are laid out in the message.
SECTION_LAYOUT = "Section {number}. {title}\n{text}"
QUESTION_LAYOUT = "Question: {question}"
# The reply must be JSON of this shape. Claude builds it under the schema, so it parses.
DRAFT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "section": {"type": "string"},
                    "quote": {"type": "string"},
                },
                "required": ["text", "section", "quote"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}
CANNOT_ANSWER = "I cannot answer this from the sections of the Act that I found."

# Takes a prompt, returns the reply with the model and tokens behind it. The endpoint
# depends on this, not on Claude.
Answerer = Callable[[str], Awaitable[Reply]]


def fingerprint(*parts: object) -> str:
    # Sorted keys, so the same schema always gives the same text.
    text = json.dumps(parts, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


# Changes when the prompt, its layout or the reply's schema changes.
PROMPT_VERSION = fingerprint(
    SYSTEM_PROMPT, SECTION_LAYOUT, QUESTION_LAYOUT, DRAFT_SCHEMA
)


def build_prompt(question: str, sections: list[Section]) -> str:
    # The sections first, the question last, where the model reads it best.
    parts = [
        SECTION_LAYOUT.format(number=s.number, title=s.title, text=s.text)
        for s in sections
    ]
    return "\n\n".join([*parts, QUESTION_LAYOUT.format(question=question)])


async def ask_claude(
    prompt: str, settings: Settings, client: httpx.AsyncClient
) -> Reply:
    return await call_claude(
        client,
        settings,
        model=settings.claude_model,
        system=SYSTEM_PROMPT,
        schema=DRAFT_SCHEMA,
        prompt=prompt,
    )


async def call_claude(
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    model: str,
    system: str,
    schema: dict[str, Any],
    prompt: str,
    max_tokens: int = MAX_TOKENS,
    fallbacks: bool = False,
) -> Reply:
    # One request. The reply is JSON text of the shape the schema gives.
    headers = {
        "x-api-key": settings.claude_api_token.get_secret_value(),
        "anthropic-version": ANTHROPIC_VERSION,
    }
    body: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "output_config": {"format": {"type": "json_schema", "schema": schema}},
        "messages": [{"role": "user", "content": prompt}],
    }
    if fallbacks:
        # If the model declines the request, the API runs it again on another model.
        headers["anthropic-beta"] = FALLBACK_BETA
        body["fallbacks"] = "default"
    try:
        response = await _post_to_claude(client, headers, body)
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise UpstreamUnavailable(
            f"Claude returned {exc.response.status_code}"
        ) from exc
    except httpx.RequestError as exc:
        # Timeouts and connection failures, after the last attempt.
        raise UpstreamUnavailable(f"Claude request failed: {exc!r}") from exc

    return read_reply(response)


# A request that got no response is retried. An error status is not.
@retry(
    retry=retry_if_exception_type(httpx.RequestError),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, max=4),
    reraise=True,  # raise the last httpx error, not tenacity's RetryError
)
async def _post_to_claude(
    client: httpx.AsyncClient, headers: dict[str, str], body: dict[str, Any]
) -> httpx.Response:
    return await client.post(MESSAGES_URL, headers=headers, json=body)


def read_reply(response: httpx.Response) -> Reply:
    try:
        data: dict[str, Any] = response.json()
        blocks: list[dict[str, Any]] = data["content"]
        texts = [str(b["text"]) for b in blocks if b.get("type") == "text"]
        # The model and tokens of the attempt that wrote the reply. After a fallback,
        # a declined attempt is only in usage.iterations, under its own model.
        usage = Usage.model_validate({**data["usage"], "model": data["model"]})
    except (ValueError, KeyError, TypeError) as exc:
        # A ValidationError is a ValueError.
        raise UpstreamUnavailable("Claude sent a response we cannot read") from exc

    # A refusal or an empty reply has no text block.
    if not texts:
        raise UpstreamUnavailable(
            f"No text in reply, stop_reason={data.get('stop_reason')}"
        )
    return Reply(text="".join(texts), usage=usage)


def parse_draft(text: str) -> list[Claim]:
    try:
        return Draft.model_validate_json(text).claims
    except ValidationError as exc:
        # Cut off at max_tokens, or a model that does not follow the schema.
        raise UpstreamUnavailable("The model sent claims we cannot read") from exc


def write_answer(claims: Sequence[Claim]) -> str:
    # Sequence, so a list of a Claim subclass is accepted too.
    if not claims:
        return CANNOT_ANSWER
    return " ".join(f"{claim.text} [s. {claim.section}]" for claim in claims)


def get_http_client(request: Request) -> httpx.AsyncClient:
    # Created once in the app lifespan, see main.py.
    client: httpx.AsyncClient = request.app.state.http_client
    return client


def get_answerer(
    settings: Annotated[Settings, Depends(get_settings)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> Answerer:
    return partial(ask_claude, settings=settings, client=client)
