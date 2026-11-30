from pathlib import Path

import pytest
from pydantic import ValidationError

from evals.questions import load_questions


def test_the_set_has_questions_with_and_without_an_answer() -> None:
    questions = load_questions()

    assert len(questions) == 50
    # Ten questions the Act does not answer. A refusal is the right reply to them.
    assert sum(question.answerable for question in questions) == 40
    assert questions[0].expected == ["86"]


def test_blank_lines_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "questions.jsonl"
    path.write_text('{"id": "a", "question": "Why?", "expected": []}\n\n')

    assert [question.id for question in load_questions(path)] == ["a"]


def test_an_id_used_twice_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "questions.jsonl"
    line = '{"id": "a", "question": "Why?", "expected": ["1"]}\n'
    path.write_text(line + line)

    with pytest.raises(ValueError, match="more than once: a"):
        load_questions(path)


def test_a_line_without_expected_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "questions.jsonl"
    path.write_text('{"id": "a", "question": "Why?"}\n')

    with pytest.raises(ValidationError):
        load_questions(path)
