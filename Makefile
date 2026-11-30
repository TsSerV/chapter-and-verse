check:
	uv run ruff check src tests migrations serving evals
	uv run mypy src serving evals
	uv run pytest
