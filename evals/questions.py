"""The evaluation set: questions, and the sections a right answer rests on."""

from pathlib import Path

from pydantic import BaseModel, Field

QUESTIONS = Path(__file__).parent / "questions.jsonl"


class Question(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9-]+$")
    question: str = Field(min_length=3)
    # Section numbers. Finding one of them counts. Empty when the Act has no answer.
    expected: list[str]

    @property
    def answerable(self) -> bool:
        return bool(self.expected)


def load_questions(path: Path = QUESTIONS) -> list[Question]:
    lines = path.read_text().splitlines()
    questions = [Question.model_validate_json(line) for line in lines if line.strip()]
    ids = [question.id for question in questions]
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        raise ValueError(f"Question ids used more than once: {', '.join(repeated)}")
    return questions
