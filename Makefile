check:
	uv run ruff check src tests migrations serving evals
	uv run mypy src serving evals
	uv run pytest

# Asks the running service every question in evals/ and judges the answers.
# Calls Claude, so it costs money. Needs the service, DATABASE_URL and CLAUDE_API_TOKEN.
eval-answers:
	uv run python -m evals.answers --out notes/eval-answers.jsonl
